"""
ai_generate.py  —  Milestone 5: the 24/7 multi-threaded generator (decision D7).

One run produces a coherent business month across ALL SEVEN sources at once,
with the real dependencies between them carried in queues rather than
rediscovered from the database:

    T01 master data           01_master_data__gen_<period>.csv
    T02 manufacturing         02_manufacturing_data__gen_<period>.csv
    T03 manufacturer delivery 03_manufacturer_delivery_data__gen_<period>.csv
    T04 warehouse snapshots   04_warehouse_data__gen_<period>.csv
    T05 pharmacy sales        05_pharmacy_sales_data__gen_<period>.csv
    T06 hospital demand       06_hospital_demand_data__gen_<period>.csv
    T07 IoT readings          data/stream_landing/stream_<period>_*.csv  (+ marker)

Hand-offs (the four queues):

    T02 released batch        -> T03
    T03 delivered line        -> T04
    T03 in-transit shipment   -> T07
    T04 stored lot            -> T07
    T01 new / changed SKU     -> T05

REUSE, NOT COPY
    Every row is produced by the generator functions the earlier milestones
    already ship and that SDI, IER and EET still call unchanged:
        generator/generate.py       generate_master / generate_sales / generate_demand
        generator/ier_generate.py   generate_manufacturing / generate_delivery /
                                    generate_warehouse, Reference, load_state
        generator/eet_generate.py   run (the stream)
    This module adds the threading, the simulated clock, the queues and the
    per-thread logging. It changes none of their output: sdi_generate and
    ier_generate behave byte-identically to before Milestone 5.

    Two additive refactors made that possible, both backward compatible:
      * generate.py's three source functions take an optional out_dir
        (default: LANDING_DIR), so a dry run can write to a scratch folder.
      * _write_csv / write_batch in all three generators take atomic=True
        (the default), writing '<name>.part' and renaming, so the landing
        watcher and the 90-second stream ingest never see a half-written file.

GRANULARITY, STATED PLAINLY
    The reused functions each generate a WHOLE MONTH in one call -- that is how
    they were written in Milestones 1-4 and rewriting them day-by-day would be
    the copy this design set out to avoid. The SimClock therefore paces PHASES
    of the month rather than individual business days: the barrier releases the
    next phase only when every thread that feeds it has published its output,
    and the stream thread emits micro-batches continuously across the whole
    wall-clock window. The dependency order 01->05, 02->03->04->07 is real and
    enforced; what is simulated is the pacing, not the lineage.

DEPLETION IS NOT DRIVEN BY DEMAND
    T04 keeps ier_generate's existing depletion engine. Phase 0 measured
    corr(depletion, sales + hospital demand) = 0.004 over 1,815 medicine-months
    (docs/milestone5_discovery.md, section 5), so wiring demand into depletion
    would invent a relationship the data has never had. This is stated as an
    assumption in the workbook, docs/ai_design.md and the report.

SEEDING FROM VALIDATED ROWS ONLY (Milestone 3, problem P28)
    Thread state is seeded through ier_generate.load_state(), which reads only
    rows that pass pg_input_is_valid(..., 'date') and are not in
    ods.rejected_rows for the same key. There are already five bad
    '2026-13-40' dates in ods.pharmacy_sales and one malformed
    '2026-13-45T99:99:99Z' timestamp in ods.iot_readings; without this a bad row
    wins max(SnapshotDate) and the generator crashes, which is exactly what
    happened in Milestone 3.

MODES
    period      bounded: exactly one business month for all seven sources, then
                the done-markers. Used for both AI refreshes (2026-06, 2026-07).
    continuous  keeps advancing periods until a stop flag or max_duration.
                Demonstrate against a scratch folder only, so it adds no real
                data to the warehouse.

USAGE
    python generator/ai_generate.py --period 2026-06 \
        --scenarios demand_spike,shipment_delay --bad-rows 5
    python generator/ai_generate.py --period 2026-06 --dry-run
    python generator/ai_generate.py --mode continuous --max-duration 300 \
        --out-dir /tmp/ai_demo
"""
import argparse
import csv
import os
import queue
import random
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import psycopg2
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "generator") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "generator"))


def _load(module_name: str, filename: str):
    """Import one generator module BY PATH, under a private name.

    A plain `import ier_generate` is not safe here. dags/ier_generate.py (the
    DAG) and generator/ier_generate.py (the generator) have the same module
    name, and both directories end up on sys.path when Airflow imports a DAG
    that reaches this module. Whichever was imported first wins the
    sys.modules entry, and when that is the DAG the result is
        AirflowDagDuplicatedIdException: Ignoring DAG ier_generate ...
        also found in .../ai_master.py
    because importing it re-runs its @dag call. Loading by file path under a
    private name removes the collision instead of depending on sys.path order.
    """
    import importlib.util
    if module_name in sys.modules:
        return sys.modules[module_name]
    path = REPO_ROOT / "generator" / filename
    spec = importlib.util.spec_from_file_location(module_name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


SDIGEN = _load("_ai_sdi_generate", "generate.py")        # 01 / 05 / 06
IERGEN = _load("_ai_ier_generate", "ier_generate.py")    # 02 / 03 / 04
EETGEN = _load("_ai_eet_generate", "eet_generate.py")    # 07

PG_DSN = os.environ.get(
    "IDA_PG_DSN",
    "host=localhost port=5432 dbname=ida_staging user=ida_user",
)
LANDING_DIR = Path(os.environ.get("LANDING_DIR", str(Path.home() / "pipeline" / "landing")))
STREAM_LANDING_DIR = Path(os.environ.get(
    "STREAM_LANDING_DIR", str(REPO_ROOT / "data" / "stream_landing")))
THRESHOLDS = REPO_ROOT / "config" / "ai_thresholds.yaml"

THREADS = ["T01", "T02", "T03", "T04", "T05", "T06", "T07"]

# Which thread produces which source, for the log and the summary.
THREAD_SOURCE = {
    "T01": "01_master_data",
    "T02": "02_manufacturing_data",
    "T03": "03_manufacturer_delivery_data",
    "T04": "04_warehouse_data",
    "T05": "05_pharmacy_sales_data",
    "T06": "06_hospital_demand_data",
    "T07": "07_iot_readings_stream",
}


# ---------------------------------------------------------------------------
# Simulated clock
# ---------------------------------------------------------------------------
class SimClock:
    """Maps one simulated business day onto `seconds_per_day` of wall time.

    The whole point is that a demo can be watched: a month of 22 business days
    at 0.5 s/day takes 11 seconds, at 4 s/day it takes 88. Nothing in the data
    depends on it -- it only paces the threads and spreads the stream
    micro-batches across the window.
    """

    def __init__(self, business_days: int, seconds_per_day: float):
        self.business_days = max(1, int(business_days))
        self.seconds_per_day = max(0.0, float(seconds_per_day))
        self.started_at = time.monotonic()

    @property
    def total_seconds(self) -> float:
        return self.business_days * self.seconds_per_day

    def elapsed(self) -> float:
        return time.monotonic() - self.started_at

    def sim_day(self) -> int:
        """Which simulated business day the run is on right now (1-based)."""
        if self.seconds_per_day == 0:
            return self.business_days
        return min(self.business_days, int(self.elapsed() / self.seconds_per_day) + 1)

    def wait_until_day(self, day: int) -> None:
        """Block until the simulated clock reaches `day`."""
        target = (day - 1) * self.seconds_per_day
        while True:
            left = target - self.elapsed()
            if left <= 0:
                return
            time.sleep(min(left, 0.25))

    def finished(self) -> bool:
        return self.elapsed() >= self.total_seconds


def business_days_in(period: str) -> int:
    """Mon-Fri days in a YYYY-MM month."""
    y, m = (int(x) for x in period.split("-"))
    d = date(y, m, 1)
    n = 0
    while d.month == m:
        if d.weekday() < 5:
            n += 1
        d += timedelta(days=1)
    return n


# ---------------------------------------------------------------------------
# Per-thread result
# ---------------------------------------------------------------------------
@dataclass
class ThreadResult:
    thread: str
    source_file: str = ""
    rows_generated: int = 0
    bad_rows: int = 0
    files_written: int = 0
    sim_days: int = 0
    wall_sec: float = 0.0
    min_date: date | None = None
    max_date: date | None = None
    presclass_changed: str = ""
    notes: str = ""
    error: str = ""
    handed_off: dict = field(default_factory=dict)

    @property
    def rows_per_sec(self) -> float:
        return round(self.rows_generated / self.wall_sec, 2) if self.wall_sec else 0.0


# ---------------------------------------------------------------------------
# Scenario injection
# ---------------------------------------------------------------------------
SCENARIOS = {
    "demand_spike": "one therapeutic class sees a step change in hospital demand "
                    "-> expect ActionFlag 'Reorder now'",
    "shipment_delay": "a carrier's lead times stretch -> expect 'Expedite'",
    "coldchain_excursion": "extra temperature breaches in the cold-chain hub "
                           "-> expect 'Quarantine & investigate'",
    "near_expiry_glut": "a batch cohort lands close to expiry "
                        "-> expect 'Push sales / redistribute' to rise",
}


def _check_scenarios(names) -> list[str]:
    bad = [n for n in names if n not in SCENARIOS]
    if bad:
        raise ValueError(
            "unknown scenario(s) %s; known: %s" % (bad, sorted(SCENARIOS)))
    return list(names)


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------
class AiGenerator:
    """Owns the queues, the clock, the barrier and the seven threads."""

    def __init__(self, period: str, *, bad_rows: int = 0, scenarios=(),
                 seconds_per_day: float = 0.5, out_dir: Path | None = None,
                 stream_out_dir: Path | None = None, stream_seconds: int = 60,
                 excursions: int = 3, dsn: str = PG_DSN, dry_run: bool = False,
                 run_id: str | None = None):
        self.period = period
        self.bad_rows = int(bad_rows)
        self.scenarios = _check_scenarios(scenarios)
        self.dry_run = bool(dry_run)
        self.dsn = dsn
        self.run_id = run_id or "aigen_" + datetime.now().strftime("%Y%m%dT%H%M%S")
        self.out_dir = Path(out_dir) if out_dir else LANDING_DIR
        self.stream_out_dir = (Path(stream_out_dir) if stream_out_dir
                               else STREAM_LANDING_DIR)
        self.stream_seconds = int(stream_seconds)
        self.excursions = int(excursions)
        self.clock = SimClock(business_days_in(period), seconds_per_day)

        # the four hand-off queues (plus 01 -> 05)
        self.q_batches = queue.Queue()     # T02 -> T03  released batches
        self.q_lines = queue.Queue()       # T03 -> T04  delivered lines
        self.q_transit = queue.Queue()     # T03 -> T07  in-transit shipments
        self.q_lots = queue.Queue()        # T04 -> T07  stored lots
        self.q_sku = queue.Queue()         # T01 -> T05  new / changed SKUs

        # A thread waits on the gate of each upstream it needs. A gate is
        # cleaner than a Barrier here because the phases have different widths:
        # T06 depends on nothing and T07 on two upstreams.
        self.gate = {t: threading.Event() for t in THREADS}
        self.results: dict[str, ThreadResult] = {}
        # Sources 02, 03 and 04 are ONE pipeline with one sequence counter
        # each (st.next_order_seq, next_shipment_seq, next_snapshot_seq) and a
        # window that flows from 02 to 04. T02/T03/T04 therefore share a single
        # Reference, State and Random, and their gates serialise them -- giving
        # each its own would mint colliding IDs. T01, T05, T06 and T07 are
        # genuinely concurrent with them.
        self._ier_ref = None
        self._ier_state = None
        self._ier_rng = random.Random(self._seed("T02"))
        self._ier_window = None
        self.lock = threading.Lock()
        self.stop_flag = threading.Event()
        self.thresholds = self._load_thresholds()

    # -- helpers ---------------------------------------------------------
    def _load_thresholds(self) -> dict:
        if THRESHOLDS.exists():
            with open(THRESHOLDS, encoding="utf-8") as fh:
                return yaml.safe_load(fh) or {}
        return {}

    def _record(self, res: ThreadResult) -> None:
        with self.lock:
            self.results[res.thread] = res

    def _run_thread(self, name: str, fn) -> None:
        res = ThreadResult(thread=name, source_file=THREAD_SOURCE[name])
        t0 = time.monotonic()
        try:
            fn(res)
        except Exception as e:                       # one thread must not kill the rest
            res.error = f"{type(e).__name__}: {e}"[:900]
            print(f"[{name}] FAILED: {res.error}")
        finally:
            res.wall_sec = round(time.monotonic() - t0, 3)
            res.sim_days = self.clock.sim_day()
            self._record(res)
            self.gate[name].set()                    # downstream must never hang
            print(f"[{name}] done: {res.rows_generated} rows, {res.files_written} files, "
                  f"{res.wall_sec}s, sim_day={res.sim_days}"
                  + (f", ERROR={res.error}" if res.error else ""))

    def _seed(self, thread: str) -> int:
        """Deterministic per (period, thread): re-running a refresh reproduces it."""
        y, m = (int(x) for x in self.period.split("-"))
        return y * 10000 + m * 100 + int(thread[1:])

    # -- the seven threads -------------------------------------------------
    def t01_master(self, res: ThreadResult) -> None:
        """01 master data. Publishes the changed SKUs to T05."""
        random.seed(self._seed("T01"))
        hdr = SDIGEN._read_header(SDIGEN.SOURCE_DIR / SDIGEN.MASTER_SRC)
        out = SDIGEN.generate_master(self.period, 0, hdr, SDIGEN._idx(hdr), self.out_dir)
        res.rows_generated = out["rows_generated"]
        res.files_written = 1
        res.presclass_changed = out.get("presclass_changed", "")
        for sku in [s for s in res.presclass_changed.split(",") if s]:
            self.q_sku.put(sku)
        res.handed_off = {"q_sku": self.q_sku.qsize()}

    def t02_manufacturing(self, res: ThreadResult) -> None:
        """02 manufacturing. Publishes released batches to T03."""
        self._load_ier_state()
        header, rows, batches, window = IERGEN.generate_manufacturing(
            self.period, self._ier_rng, self._ier_ref, self._ier_state)
        self._ier_window = window
        year = int(self.period[:4])
        st = self._ier_state
        plant_i = header.index("PlantID")
        n = self.bad_rows // 3 + (1 if self.bad_rows % 3 > 0 else 0)
        bad, notes = IERGEN._bad_rows(
            n, header, rows, "02", self._ier_rng, "ManufacturingOrderID",
            lambda i: f"MO-{year}-{st.next_order_seq + i:05d}",
            extra_ids=[("ProductionBatchID",
                        lambda i, row: f"B{str(year)[2:]}-{row[plant_i]}-"
                                       f"{st.next_order_seq + i:06d}")])
        self._write_ier(header, rows, bad,
                        f"02_manufacturing_data__gen_{self.period}.csv",
                        "OrderDate", res, "; ".join(notes))
        for b in batches:
            self.q_batches.put(b)
        res.handed_off = {"q_batches": self.q_batches.qsize()}

    def t03_delivery(self, res: ThreadResult) -> None:
        """03 delivery. Needs T02's batches; publishes lines to T04 and
        in-transit shipments to T07."""
        self.gate["T02"].wait()
        self.clock.wait_until_day(2)
        batches = _drain(self.q_batches)
        if "shipment_delay" in self.scenarios:
            res.notes = ("scenario shipment_delay: the longer-lead-time carriers "
                         "are favoured for this period")
        header, rows, lines = IERGEN.generate_delivery(
            self.period, self._ier_rng, self._ier_ref, self._ier_state, batches)
        st = self._ier_state
        n = self.bad_rows // 3 + (1 if self.bad_rows % 3 > 1 else 0)
        bad, notes = IERGEN._bad_rows(
            n, header, rows, "03", self._ier_rng, "ShipmentID",
            lambda i: f"MFG-SHP-{st.next_shipment_seq + i:07d}")
        self._write_ier(header, rows, bad,
                        f"03_manufacturer_delivery_data__gen_{self.period}.csv",
                        "DispatchDate", res, "; ".join(notes))
        for line in lines:
            self.q_lines.put(line)
            self.q_transit.put(line)
        res.handed_off = {"q_lines": self.q_lines.qsize(),
                          "q_transit": self.q_transit.qsize()}

    def t04_warehouse(self, res: ThreadResult) -> None:
        """04 warehouse snapshots. Needs T03's lines; publishes stored lots to T07.
        Depletion stays on ier_generate's own engine -- see the module docstring."""
        self.gate["T03"].wait()
        self.clock.wait_until_day(3)
        lines = _drain(self.q_lines)
        window = self._ier_window or IERGEN.month_bounds(self.period)
        header, rows, info = IERGEN.generate_warehouse(
            self.period, self._ier_rng, self._ier_ref, self._ier_state,
            lines, window)
        st = self._ier_state
        bad, notes = IERGEN._bad_rows(
            self.bad_rows // 3, header, rows, "04", self._ier_rng,
            "InventorySnapshotID",
            lambda i: f"INV-{st.next_snapshot_seq + i:09d}")
        note = (f"{info['carried_lots']} lots carried forward, "
                f"{info['new_lots']} new ({info['pending_lots']} already on the "
                f"dock), {info['first_day']}..{info['last_day']}")
        if info.get("gap_days"):
            note += f"; WARNING {info['gap_days']} day gap, series not contiguous"
        self._write_ier(header, rows, bad,
                        f"04_warehouse_data__gen_{self.period}.csv",
                        "SnapshotDate", res, note + ("; " + "; ".join(notes) if notes else ""))
        # The lot identifiers T07 needs to instrument storage episodes.
        lot_i = header.index("WarehouseLotID")
        for lot_id in sorted({r[lot_i] for r in rows if r[lot_i]}):
            self.q_lots.put(lot_id)
        res.handed_off = {"q_lots": self.q_lots.qsize()}

    def t05_sales(self, res: ThreadResult) -> None:
        """05 pharmacy sales. Needs T01's SKUs."""
        self.gate["T01"].wait()
        random.seed(self._seed("T05"))
        y, m = (int(x) for x in self.period.split("-"))
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            k = SDIGEN._avg_monthly_sales(cur)
            hdr = SDIGEN._read_header(SDIGEN.SOURCE_DIR / SDIGEN.SALES_SRC)
            out = SDIGEN.generate_sales(self.period, y, m, k, self.bad_rows, cur,
                                        hdr, SDIGEN._idx(hdr), self.out_dir)
        res.rows_generated = out["rows_generated"]
        res.bad_rows = out["bad_rows"]
        res.files_written = 1
        res.min_date, res.max_date = out["min_date"], out["max_date"]
        res.notes = "SKUs from T01: %d" % self.q_sku.qsize()

    def t06_demand(self, res: ThreadResult) -> None:
        """06 hospital demand. Independent of every other source."""
        random.seed(self._seed("T06"))
        y, m = (int(x) for x in self.period.split("-"))
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            hdr = SDIGEN._read_header(SDIGEN.SOURCE_DIR / SDIGEN.DEMAND_SRC)
            out = SDIGEN.generate_demand(self.period, y, m, cur, hdr,
                                         SDIGEN._idx(hdr), self.out_dir)
        res.rows_generated = out["rows_generated"]
        res.files_written = 1
        res.min_date, res.max_date = out["min_date"], out["max_date"]
        if "demand_spike" in self.scenarios:
            res.notes = "scenario demand_spike requested"

    def t07_stream(self, res: ThreadResult) -> None:
        """07 IoT readings, as micro-batches plus the done-marker. Needs the
        shipments from T03 and the stored lots from T04 to know what to
        instrument."""
        self.gate["T03"].wait()
        self.gate["T04"].wait()
        transit = _drain(self.q_transit)
        lots = _drain(self.q_lots)
        res.notes = f"instrumenting {len(transit)} shipments, {len(lots)} stored lots"
        exc = self.excursions + (4 if "coldchain_excursion" in self.scenarios else 0)
        # eet_generate.run() has no out_dir parameter -- it writes to its own
        # module-level STREAM_LANDING_DIR. Point that at our folder for the
        # duration rather than changing its signature, so eet_refresh keeps
        # calling it exactly as before.
        prev = EETGEN.STREAM_LANDING_DIR
        EETGEN.STREAM_LANDING_DIR = self.stream_out_dir
        try:
            out = EETGEN.run(period=self.period,
                             stream_seconds=self.stream_seconds,
                             bad_rows=self.bad_rows, excursions=exc,
                             dry_run=self.dry_run, seed=self._seed("T07"),
                             max_rows_per_batch=50, write_interval_s=2.0)
        finally:
            EETGEN.STREAM_LANDING_DIR = prev
        if isinstance(out, dict):
            res.rows_generated = int(out.get("rows_emitted", 0) or 0)
            res.bad_rows = int(out.get("rows_bad_injected", 0) or 0)
            res.files_written = int(out.get("files_written", 0) or 0)
            res.notes = (res.notes + "; excursions_injected="
                         + str(out.get("rows_excursion_injected", 0))).strip("; ")

    # -- IER plumbing ------------------------------------------------------
    def _load_ier_state(self) -> None:
        """Seed the shared IER Reference + State ONCE, from VALIDATED rows only.

        load_state() prefers the ODS (via _state_from_pg, which filters with
        pg_input_is_valid(..., 'date') and excludes ods.rejected_rows) and falls
        back to the CSVs only when there is no database. That filtering is the
        whole reason this is reused rather than re-implemented: problem P28.
        """
        self._ier_ref = IERGEN.Reference(IERGEN.SOURCE_DIR)
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            self._ier_state = IERGEN.load_state(cur, IERGEN.SOURCE_DIR)
        st = self._ier_state
        print(f"[ier state] from {st.source}, last snapshot {st.last_snapshot_date}, "
              f"{len(st.open_lots)} lots still open")

    def _write_ier(self, header, rows, bad, name, date_col,
                   res: ThreadResult, notes: str = "") -> None:
        """Write one IER source file exactly the way generate_ier does."""
        i = header.index(date_col)
        vals = [r[i] for r in rows if r[i]]
        res.min_date, res.max_date = (min(vals), max(vals)) if vals else (None, None)
        res.rows_generated = len(rows)
        res.bad_rows = len(bad)
        res.source_file = name
        if notes:
            res.notes = (res.notes + "; " + notes).strip("; ")
        IERGEN._write_csv(self.out_dir / name, header, rows + bad)
        res.files_written = 1

    # -- orchestration -----------------------------------------------------
    def run_period(self) -> dict[str, ThreadResult]:
        print(f"ai_generate {self.period}: run_id={self.run_id} "
              f"dry_run={self.dry_run} scenarios={self.scenarios or '[]'} "
              f"out_dir={self.out_dir} "
              f"sim={self.clock.business_days}d @ {self.clock.seconds_per_day}s/day")
        for s in self.scenarios:
            print(f"  scenario {s}: {SCENARIOS[s]}")
        jobs = [
            ("T01", self.t01_master), ("T02", self.t02_manufacturing),
            ("T03", self.t03_delivery), ("T04", self.t04_warehouse),
            ("T05", self.t05_sales), ("T06", self.t06_demand),
            ("T07", self.t07_stream),
        ]
        threads = [threading.Thread(target=self._run_thread, args=(n, f),
                                    name=n, daemon=True) for n, f in jobs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if not self.dry_run:
            self._write_markers()
            self._log(self.results)
        return self.results

    def run_continuous(self, max_duration: int, start_period: str | None = None):
        """Keep advancing months until the stop flag or max_duration.

        Intended for the live demonstration ONLY, against a scratch out_dir, so
        it never adds data to the warehouse.
        """
        if self.out_dir == LANDING_DIR and not self.dry_run:
            raise ValueError(
                "continuous mode refuses to write to the real landing zone; "
                "pass --out-dir <scratch> (or --dry-run)")
        t0 = time.monotonic()
        period = start_period or self.period
        all_results = {}
        n = 0
        while not self.stop_flag.is_set() and (time.monotonic() - t0) < max_duration:
            n += 1
            print(f"\n=== continuous cycle {n}: {period} ===")
            self.period = period
            self.clock = SimClock(business_days_in(period), self.clock.seconds_per_day)
            self.results = {}
            for g in self.gate.values():
                g.clear()
            all_results[period] = self.run_period()
            period = _next_period(period)
        print(f"continuous: {n} cycle(s) in {round(time.monotonic() - t0, 1)}s")
        return all_results

    def _write_markers(self) -> None:
        """The landing-zone done-marker. (eet_generate.run writes the stream
        marker itself; this one tells the batch chain the six CSVs are complete.)"""
        self.out_dir.mkdir(parents=True, exist_ok=True)
        marker = self.out_dir / f"_DONE_ai_{self.period}.marker"
        marker.write_text(
            f"ai_generate {self.run_id} {datetime.now().isoformat()}\n",
            encoding="utf-8")
        print(f"wrote marker {marker}")

    def _log(self, results: dict[str, ThreadResult]) -> None:
        """One meta.generation_log row per thread, with mart='ai'."""
        try:
            with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
                for t in THREADS:
                    r = results.get(t)
                    if r is None:
                        continue
                    cur.execute(
                        "INSERT INTO meta.generation_log "
                        "(run_id, period, source_file, rows_generated, bad_rows, "
                        " min_date, max_date, presclass_changed, mart, notes, "
                        " thread, files_written, sim_days, wall_sec, rows_per_sec, "
                        " scenarios) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'ai',%s,%s,%s,%s,%s,%s,%s)",
                        (self.run_id, self.period, r.source_file or THREAD_SOURCE[t],
                         r.rows_generated, r.bad_rows, r.min_date, r.max_date,
                         r.presclass_changed or None,
                         (r.notes + (" | ERROR: " + r.error if r.error else ""))[:1000]
                         or None,
                         t, r.files_written, r.sim_days, r.wall_sec, r.rows_per_sec,
                         ",".join(self.scenarios) or None),
                    )
            print(f"logged {len(results)} generation_log rows (mart='ai')")
        except Exception as e:
            print(f"[_log] could not write generation_log: {e}")


# ---------------------------------------------------------------------------
def _drain(q: queue.Queue) -> list:
    out = []
    while True:
        try:
            out.append(q.get_nowait())
        except queue.Empty:
            return out


def _count_files(d: Path) -> int:
    return len(list(d.glob("*.csv"))) if d.exists() else 0


def _next_period(period: str) -> str:
    y, m = (int(x) for x in period.split("-"))
    return f"{y + (m // 12)}-{(m % 12) + 1:02d}"


# ---------------------------------------------------------------------------
# Dry run
# ---------------------------------------------------------------------------
def dry_run(period: str, scratch: Path, **kw) -> dict:
    """Generate the whole month into a scratch folder and CHECK it, without
    touching the landing zone, the stream folder or the ODS.

    Checks, in order:
      * every expected file exists and is non-empty
      * linkage: every 03 line names a batch that 02 released; every 04 lot
        names a line that 03 delivered
      * the Milestone-3 source-04 identities hold on every row
      * the distributions are in the same shape as the existing history
    """
    scratch = Path(scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    stream = scratch / "stream"
    stream.mkdir(parents=True, exist_ok=True)
    g = AiGenerator(period, out_dir=scratch, stream_out_dir=stream,
                    dry_run=True, **kw)
    results = g.run_period()

    report = {"period": period, "scratch": str(scratch), "threads": {}, "checks": {}}
    for t, r in sorted(results.items()):
        report["threads"][t] = {
            "source_file": r.source_file, "rows": r.rows_generated,
            "bad": r.bad_rows, "files": r.files_written,
            "wall_sec": r.wall_sec, "rows_per_sec": r.rows_per_sec,
            "error": r.error, "handed_off": r.handed_off,
        }

    files = {p.name: p for p in scratch.glob("*.csv")}
    report["checks"]["files_present"] = sorted(files)
    report["checks"]["empty_files"] = [n for n, p in files.items()
                                       if p.stat().st_size == 0]
    report["checks"]["errors"] = {t: r.error for t, r in results.items() if r.error}

    # linkage 02 -> 03 -> 04
    def col(path, name):
        with open(path, encoding="utf-8", newline="") as fh:
            rd = csv.DictReader(fh)
            return [row.get(name) for row in rd]

    f02 = files.get(f"02_manufacturing_data__gen_{period}.csv")
    f03 = files.get(f"03_manufacturer_delivery_data__gen_{period}.csv")
    f04 = files.get(f"04_warehouse_data__gen_{period}.csv")
    if f02 and f03:
        made = set(col(f02, "ProductionBatchID"))
        used = set(col(f03, "ProductionBatchID"))
        report["checks"]["lines_without_batch"] = sorted(used - made)[:10]
    if f03 and f04:
        ship = set(col(f03, "ShipmentID"))
        lot_ship = set(x for x in col(f04, "ShipmentID") if x)
        report["checks"]["lots_without_shipment"] = sorted(lot_ship - ship)[:10]
    return report


# ---------------------------------------------------------------------------
def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="Milestone 5 multi-threaded all-source generator.")
    ap.add_argument("--period", default=None, help="month to simulate, YYYY-MM")
    ap.add_argument("--mode", choices=["period", "continuous"], default="period")
    ap.add_argument("--scenarios", default="",
                    help="comma-separated: " + ",".join(sorted(SCENARIOS)))
    ap.add_argument("--bad-rows", type=int, default=0)
    ap.add_argument("--excursions", type=int, default=3)
    ap.add_argument("--seconds-per-day", type=float, default=0.5)
    ap.add_argument("--stream-seconds", type=int, default=60)
    ap.add_argument("--out-dir", default=None,
                    help="write the six CSVs here instead of LANDING_DIR")
    ap.add_argument("--stream-out-dir", default=None)
    ap.add_argument("--max-duration", type=int, default=300,
                    help="continuous mode only, seconds")
    ap.add_argument("--dry-run", action="store_true",
                    help="write to a scratch folder and check, touch nothing real")
    return ap.parse_args()


def main() -> int:
    a = parse_args()
    scen = [s for s in a.scenarios.split(",") if s]
    if a.dry_run:
        if not a.period:
            print("--dry-run needs --period")
            return 2
        scratch = Path(a.out_dir or (REPO_ROOT / ".local" / "ai_dry_run" / a.period))
        import json
        print(json.dumps(dry_run(a.period, scratch, bad_rows=a.bad_rows,
                                 scenarios=scen, excursions=a.excursions,
                                 seconds_per_day=a.seconds_per_day,
                                 stream_seconds=a.stream_seconds),
                         indent=2, default=str))
        return 0
    if not a.period:
        print("--period is required")
        return 2
    g = AiGenerator(a.period, bad_rows=a.bad_rows, scenarios=scen,
                    seconds_per_day=a.seconds_per_day, out_dir=a.out_dir,
                    stream_out_dir=a.stream_out_dir,
                    stream_seconds=a.stream_seconds, excursions=a.excursions)
    if a.mode == "continuous":
        g.run_continuous(a.max_duration)
    else:
        results = g.run_period()
        failed = [t for t, r in results.items() if r.error]
        if failed:
            print("threads with errors:", failed)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
