"""
ier_generate.py  —  Phase 2 (IER) data oversampling / generator.

Simulates one new business month of the INVENTORY, EXPIRY & REPLENISHMENT chain
so the IER mart and its dashboards visibly move on a refresh. It writes three
LINKED files into LANDING_DIR, in dependency order, because each feeds the next:

    02_manufacturing_data__gen_<period>.csv      new manufacturing orders / batches
    03_manufacturer_delivery_data__gen_<period>.csv  shipment lines for those batches
    04_warehouse_data__gen_<period>.csv          daily warehouse lot snapshots

Method (same philosophy as the Phase-1 generator, see docs/generator_method.md):

  * 02 and 03 are BOOTSTRAP-RESAMPLED from real history for the same month-of-year,
    so the medicine / plant / carrier / warehouse mix and every cost, quantity and
    flag come from a real row. Only identifiers and dates are moved into the new
    period, and every derived field is recomputed so the source identities hold
    (YieldPct, DelayDays, TotalManufacturingCost, OnTime / InFull / OTIF,
    FreightCostPerPack).

  * 04 cannot be resampled: it is a SPARSE DAILY SNAPSHOT whose rows must chain
    (Opening(day) = Closing(previous day) inside a lot) and must satisfy the
    balance identities on every row. It is therefore SIMULATED day by day:
      - every lot still open at the end of the previous period is carried forward
        and keeps drawing down at its own measured trailing rate;
      - every shipment line delivered in the period opens a NEW lot on its
        ActualDeliveryDate (lag 0, exactly as in the baseline) and then runs daily
        until it is depleted or expires;
      - every row is built from the identities, never copied:
            Closing  = Opening + Received + TransferIn + Adjustment
                               - Shipped - TransferOut - Damaged - Expired
            Available + Reserved + Quarantine = Closing
            DaysToExpiry = BatchExpiryDate - SnapshotDate
            NearExpiryFlag = 'Y'  <=>  1 <= DaysToExpiry <= 180
            StockoutFlag   = 'Y'  <=>  Available = 0 AND Closing = 0
            InventoryStatus follows the profiled precedence rule
            (Quarantined > Expired > Depleted > Near expiry > Available)

  * IDs continue the existing sequences read from the ODS (or from the baseline
    CSV before the first ingest), so they never collide:
        MO-<YYYY>-<nnnnn>   with <YYYY> = OrderDate year and a GLOBAL counter
        B<YY>-<PlantID>-<nnnnnn>  same counter, <YY> = OrderDate year
        MFG-SHP-<nnnnnnn>, SSCC18 = 095060010008 + shipment seq + GS1 check digit,
        SEAL-<800000 + shipment seq>, WHLOT-<nnnnnnn>, INV-<nnnnnnnnn>

  * The run is DETERMINISTIC: the seed defaults to int(YYYYMM), so regenerating
    the same period twice produces byte-identical files.

Options:
  --period YYYY-MM   the month to simulate (refresh 1 = 2026-01, refresh 2 = 2026-02)
  --bad-rows N       add N deliberately invalid rows (one per validation rule,
                     spread across the three files) to prove validation rejects them
  --dry-run          compute and print the expected row counts; write nothing,
                     log nothing
  --seed N           override the deterministic per-period seed
  (dsn=None in the Python API runs fully offline: no state read, no logging)

Run (Ubuntu/WSL, venv active):
  python ~/pipeline/generator/ier_generate.py --period 2026-01 --bad-rows 6 --dry-run
Env: SOURCE_DIR (~/pipeline/data), LANDING_DIR (~/pipeline/landing), IDA_PG_DSN.
"""
import argparse
import calendar
import collections
import csv
import os
import random
import statistics
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

try:
    import psycopg2
except ImportError:                                   # --dry-run without a DB
    psycopg2 = None

SOURCE_DIR = Path(os.environ.get("SOURCE_DIR", str(Path.home() / "pipeline" / "data")))
LANDING_DIR = Path(os.environ.get("LANDING_DIR", str(Path.home() / "pipeline" / "landing")))

def _default_pg_dsn() -> str:
    """Postgres DSN from the environment; never from the repo. See
    config/pg_dsn.example. IDA_PG_DSN is honoured if set; otherwise one is
    built from IDA_PG_PASSWORD (required) and optional IDA_PG_HOST / PORT /
    USER / DB. Raises if no password is set, so an unconfigured import
    fails loudly instead of falling back to a hardcoded password."""
    dsn = os.environ.get("IDA_PG_DSN")
    if dsn:
        return dsn
    pw = os.environ.get("IDA_PG_PASSWORD")
    if not pw:
        raise RuntimeError(
            "Set IDA_PG_PASSWORD (or IDA_PG_DSN directly) in the environment "
            "before using this module; see config/pg_dsn.example.")
    return (f"host={os.environ.get('IDA_PG_HOST','localhost')} "
            f"port={os.environ.get('IDA_PG_PORT','5432')} "
            f"dbname={os.environ.get('IDA_PG_DB','ida_staging')} "
            f"user={os.environ.get('IDA_PG_USER','ida_user')} "
            f"password={pw}")


PG_DSN = _default_pg_dsn()

MART = "ier"
MFG_SRC = "02_manufacturing_data.csv"
DELIVERY_SRC = "03_manufacturer_delivery_data.csv"
WAREHOUSE_SRC = "04_warehouse_data.csv"

# Trailing daily-shipment rate (median daily ShippedQuantityPacks / lot's initial
# quantity), profiled over the 964 baseline lots. Deciles p10..p90.
RATE_DECILES = [0.0015, 0.0036, 0.0062, 0.0088, 0.0126, 0.0154, 0.0183, 0.0211, 0.0239]
# Shipped - Picked on a trading day (profiled distribution, truncated at 11).
SHIP_MINUS_PICK = ([0] * 34 + [1] * 27 + [2] * 8 + [3] * 8 + [4] * 7 + [5] * 6
                   + [6] * 5 + [7] * 4 + [8] * 3 + [9] * 2 + [10] * 1 + [11] * 1)
QUARANTINE_DAYS = [1, 2, 3]                 # profiled 310 / 327 / 327 lots
P_CYCLE_COUNT = 0.0348                      # 3,902 / 112,184 rows
P_CYCLE_VARIANCE = 0.62                     # of the rows with the flag set
P_FEFO_N = 0.0357                           # 4,006 / 112,184 (source flag, not derivable)
P_TRANSFER_IN = 347 / 111220
P_TRANSFER_OUT = 681 / 111220
P_ADJUSTMENT = 463 / 111220
P_DAMAGE_DAY = 325 / 111220
P_LATE_DELIVERY = 54 / 999
P_LINE_DAMAGED = 33 / 999
P_LINE_SHORT = 26 / 999
LINES_PER_ORDER = [1] * 200 + [2] * 269 + [3] * 87        # profiled over 556 orders
LATE_REASONS = (["Severe weather"] * 16 + ["Delivery appointment missed"] * 16
                + ["Traffic disruption"] * 11 + ["Carrier capacity delay"] * 8)
WAREHOUSE_CAPACITY = {"WH001": 650000, "WH002": 800000, "WH003": 900000,
                      "WH004": 720000, "WH005": 680000, "WH006": 280000}
AMB_ZONES_PER_WH = 12
COLD_ZONES_WH006 = 12


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _d(s):
    return date.fromisoformat(s) if s else None


def _parsable_date(s):
    try:
        date.fromisoformat(s)
        return True
    except (TypeError, ValueError):
        return False


def _read_csv(path: Path):
    with open(path, encoding="utf-8", newline="") as fh:
        r = csv.reader(fh)
        header = next(r)
        return header, [row for row in r]


def _read_header(path: Path) -> list:
    with open(path, encoding="utf-8", newline="") as fh:
        return next(csv.reader(fh))


def _dicts(header, rows):
    return [dict(zip(header, r)) for r in rows]


def _write_csv(path: Path, header, rows, atomic: bool = True) -> None:
    """Write one CSV.

    atomic=True (Milestone 5) writes to '<name>.part' and renames, so the
    landing-zone watcher and ier_ingest can never pick up a half-written file.
    os.replace is atomic within a filesystem and the temp file is a sibling of
    the target, so it always is.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    target = path.with_suffix(path.suffix + ".part") if atomic else path
    with open(target, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")      # match the source files
        w.writerow(header)
        w.writerows(rows)
    if atomic:
        os.replace(target, path)


def sscc_check_digit(body17: str) -> str:
    """GS1 SSCC-18 check digit: weights 3,1 from the right over the 17 body digits."""
    total = sum(int(ch) * (3 if i % 2 == 0 else 1) for i, ch in enumerate(reversed(body17)))
    return str((10 - total % 10) % 10)


def make_sscc(ship_seq: int) -> str:
    body = "095060010008" + f"{ship_seq:05d}"
    return body + sscc_check_digit(body)


def month_bounds(period: str):
    year, month = (int(x) for x in period.split("-"))
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _money(x, nd=2):
    return f"{round(x, nd):.{nd}f}"


# ---------------------------------------------------------------------------
# reference data, resampled from the real baseline files
# ---------------------------------------------------------------------------
class Reference:
    """Everything the generator resamples from: the real 02 and 03 history."""

    def __init__(self, source_dir: Path):
        self.mfg_header, mfg_rows = _read_csv(source_dir / MFG_SRC)
        self.dlv_header, dlv_rows = _read_csv(source_dir / DELIVERY_SRC)
        self.wh_header = _read_header(source_dir / WAREHOUSE_SRC)
        self.mfg = _dicts(self.mfg_header, mfg_rows)
        self.dlv = _dicts(self.dlv_header, dlv_rows)

        self.mfg_by_month = collections.defaultdict(list)
        for m in self.mfg:
            self.mfg_by_month[m["OrderDate"][5:7]].append(m)
        self.orders_per_month = {mm: len(v) / 3.0 for mm, v in self.mfg_by_month.items()}

        # plant / warehouse / carrier master, straight out of 03
        self.plants = {r["OriginPlantID"]: (r["OriginPlantGLN"], r["OriginPlantName"])
                       for r in self.dlv}
        self.warehouses = {r["DestinationWarehouseID"]:
                           (r["DestinationWarehouseGLN"], r["DestinationWarehouseName"],
                            r["DestinationCity"], r["DestinationState"],
                            r["DestinationCountryCode"]) for r in self.dlv}
        self.carriers = sorted({(r["CarrierID"], r["CarrierName"]) for r in self.dlv})
        self.wh_weights = collections.Counter(r["DestinationWarehouseID"] for r in self.dlv)
        self.carrier_weights = collections.Counter(r["CarrierID"] for r in self.dlv)

        # distance is fixed per (plant, warehouse); the promised lead is fixed per
        # (mode, distance) - both verified single-valued in the baseline
        self.distance = {}
        self.promised_lead = {}
        self.transit_hours = {}
        self.mode_weights = {"Y": collections.Counter(), "N": collections.Counter()}
        for r in self.dlv:
            self.distance[(r["OriginPlantID"], r["DestinationWarehouseID"])] = r["DistanceMiles"]
            key = (r["TransportMode"], r["DistanceMiles"])
            lead = (_d(r["PromisedDeliveryDate"]) - _d(r["DispatchDate"])).days
            self.promised_lead.setdefault(key, lead)
            self.transit_hours.setdefault(key, lead * 24)
            self.mode_weights[r["ColdChainRequiredFlag"]][r["TransportMode"]] += 1
        self.cold_medicines = {r["MedicineID"] for r in self.dlv
                               if r["ColdChainRequiredFlag"] == "Y"}
        self.freight_per_pack = [float(r["FreightCostPerPackUSD"]) for r in self.dlv]
        self.dispatch_lag = [(_d(r["DispatchDate"])
                              - _d(self._release_date(r))).days for r in self.dlv]

    def _release_date(self, line):
        mo = line["ManufacturingOrderID"]
        for m in self.mfg:
            if m["ManufacturingOrderID"] == mo:
                return m["BatchReleaseDate"]
        return line["DispatchDate"]

    def zones(self, warehouse_id: str, cold: bool):
        if cold:
            return [f"WH006-COLD-{i:02d}" for i in range(1, COLD_ZONES_WH006 + 1)]
        return [f"{warehouse_id}-AMB-{i:02d}" for i in range(1, AMB_ZONES_PER_WH + 1)]


def _weighted(rng, counter):
    keys = sorted(counter)
    return rng.choices(keys, weights=[counter[k] for k in keys], k=1)[0]


# ---------------------------------------------------------------------------
# carry-forward state: sequences + the lots still open at the end of history
# ---------------------------------------------------------------------------
class State:
    def __init__(self):
        self.next_order_seq = 1
        self.next_shipment_seq = 1
        self.next_lot_seq = 1
        self.next_snapshot_seq = 1
        self.last_snapshot_date = None
        self.open_lots = []          # dicts: the lot's last snapshot row + 'rate'
        self.pending_lines = []      # 03 lines already delivered but never stocked
        self.source = "unknown"


def _max_seq(rows, col_index, prefix_len):
    """Largest numeric suffix, ignoring rows whose ID is malformed.

    The ODS is append-only and holds the deliberately-invalid rows too (only the
    TRANSFORM layer quarantines them), so the sequence readers must never choke
    on an empty or non-numeric identifier.
    """
    best = 0
    for r in rows:
        tail = r[col_index][prefix_len:]
        if tail.isdigit():
            best = max(best, int(tail))
    return best


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _usable_line(line) -> bool:
    """A delivery line the warehouse could really receive.

    The ODS is append-only, so it holds the deliberately-invalid rows as well;
    only the transform layer quarantines them. The generator must apply the same
    REJECT conditions before it opens a lot, or it would create a warehouse lot
    whose parent shipment line is rejected (an orphan, breaking rule W5).
    """
    return bool(line.get("ShipmentID") and line.get("ShipmentLineNumber")
                and line.get("MedicineID") and line.get("ProductionBatchID")
                and line.get("BatchExpiryDate")
                and _parsable_date(line.get("ActualDeliveryDate", ""))
                and _parsable_date(line.get("DispatchDate", ""))
                and _int(line.get("ShippedQuantityPacks")) > 0
                and _int(line.get("ReceivedQuantityPacks")) > 0)


def _state_from_csv(source_dir: Path) -> State:
    st = State()
    st.source = "baseline CSV files"
    mfg_header, mfg_rows = _read_csv(source_dir / MFG_SRC)
    mi = {n: i for i, n in enumerate(mfg_header)}
    st.next_order_seq = _max_seq(mfg_rows, mi["ManufacturingOrderID"], 8) + 1

    dlv_header, dlv_rows = _read_csv(source_dir / DELIVERY_SRC)
    di = {n: i for i, n in enumerate(dlv_header)}
    st.next_shipment_seq = _max_seq(dlv_rows, di["ShipmentID"], 8) + 1

    wh_header, wh_rows = _read_csv(source_dir / WAREHOUSE_SRC)
    wi = {n: i for i, n in enumerate(wh_header)}
    st.next_lot_seq = _max_seq(wh_rows, wi["WarehouseLotID"], 6) + 1
    st.next_snapshot_seq = _max_seq(wh_rows, wi["InventorySnapshotID"], 4) + 1
    dates = [r[wi["SnapshotDate"]] for r in wh_rows if _parsable_date(r[wi["SnapshotDate"]])]
    st.last_snapshot_date = _d(max(dates))

    last, ship_hist = {}, collections.defaultdict(list)
    cutoff = (st.last_snapshot_date - timedelta(days=28)).isoformat()
    for r in wh_rows:
        lot = r[wi["WarehouseLotID"]]
        d = r[wi["SnapshotDate"]]
        if not _parsable_date(d):
            continue
        if lot not in last or d > last[lot][wi["SnapshotDate"]]:
            last[lot] = r
        if d >= cutoff:
            ship_hist[lot].append(_int(r[wi["ShippedQuantityPacks"]]))
    for lot, r in last.items():
        if _int(r[wi["ClosingQuantityPacks"]]) <= 0:
            continue
        # "Still open" means the lot is open ON THE LAST DAY OF HISTORY. One baseline
        # lot (WHLOT-0000781) simply stops in 2024 with 42 packs left: carrying it
        # forward would leave a 14-month gap in a series that must be contiguous.
        if r[wi["SnapshotDate"]] != st.last_snapshot_date.isoformat():
            continue
        row = dict(zip(wh_header, r))
        ships = [s for s in ship_hist.get(lot, []) if s > 0]
        row["_rate_packs"] = statistics.median(ships) if ships else None
        st.open_lots.append(row)
    st.open_lots.sort(key=lambda x: x["WarehouseLotID"])

    # Delivery lines that already arrived but have never been stocked. The baseline
    # 03 file runs to 2026-01-27 while 04 stops at 2025-12-31, so 35 lines are waiting
    # on the dock: the first IER refresh must open their lots, or the chain breaks.
    stocked = {(r[wi["InboundShipmentID"]], r[wi["InboundShipmentLineNumber"]])
               for r in wh_rows}
    expiry = {}
    for r in mfg_rows:
        expiry[r[mi["ProductionBatchID"]]] = r[mi["ExpiryDate"]]
    for r in dlv_rows:
        line = dict(zip(dlv_header, r))
        if (line["ShipmentID"], line["ShipmentLineNumber"]) in stocked:
            continue
        if not _parsable_date(line["ActualDeliveryDate"]):
            continue
        if _d(line["ActualDeliveryDate"]) <= st.last_snapshot_date:
            continue
        line["BatchExpiryDate"] = expiry.get(line["ProductionBatchID"], "")
        if _usable_line(line):
            st.pending_lines.append(line)
    st.pending_lines.sort(key=lambda x: (x["ActualDeliveryDate"], x["ShipmentID"],
                                         int(x["ShipmentLineNumber"])))
    return st


# The ODS is append-only and keeps the deliberately bad rows of earlier refreshes
# (e.g. SnapshotDate '2026-13-45', rule W3). Carry-forward state must be built
# from rows that PASSED validation only: in the 2026-02 rehearsal the month-13
# row won max("SnapshotDate") and the generator crashed (problem P28); a bad row
# that copies a real lot id would also be carried forward as an "open lot".
# Rows are good if their dates parse and they are not in ods.rejected_rows
# (matched on natural key + the ingest batch that loaded them, as in
# sql/ier/ier_10_validate.sql). ID SEQUENCES still read every row, so new ids
# never collide with a rejected one.
def _good(table: str, key_sql: str, date_cols: tuple) -> str:
    valid = " AND ".join(f"pg_input_is_valid(t.\"{c}\", 'date')" for c in date_cols)
    return (f"(SELECT t.* FROM {table} t WHERE {valid} "
            f"AND NOT EXISTS (SELECT 1 FROM ods.rejected_rows r "
            f"WHERE r.source_table = '{table}' AND r.natural_key = {key_sql} "
            f"AND r.raw_row->>'etl_batch_id' = t.etl_batch_id))")


GOOD_WH = _good("ods.warehouse", "coalesce(t.\"InventorySnapshotID\", '')",
                ("SnapshotDate", "BatchExpiryDate"))
GOOD_DLV = _good("ods.manufacturer_delivery",
                 "coalesce(t.\"ShipmentID\", '') || '#' || "
                 "coalesce(CASE WHEN t.\"ShipmentLineNumber\" ~ '^[0-9]+$' "
                 "THEN CAST(CAST(t.\"ShipmentLineNumber\" AS INT) AS TEXT) END, '')",
                 ("ActualDeliveryDate",))
GOOD_MFG = _good("ods.manufacturing", "coalesce(t.\"ManufacturingOrderID\", '')",
                 ("ExpiryDate",))


def _state_from_pg(cur) -> State:
    """Read the sequences and the still-open lots from the ODS (append-only).
    Sequences come from every row; lots, dates and pending lines only from rows
    that passed validation (see GOOD_WH above)."""
    st = State()
    st.source = "ods.manufacturing / ods.manufacturer_delivery / ods.warehouse"
    cur.execute('SELECT max(CAST(substr("ManufacturingOrderID", 9) AS BIGINT)) '
                'FROM ods.manufacturing '
                "WHERE \"ManufacturingOrderID\" ~ '^MO-[0-9]{4}-[0-9]+$'")
    st.next_order_seq = (cur.fetchone()[0] or 0) + 1
    cur.execute('SELECT max(CAST(substr("ShipmentID", 9) AS BIGINT)) '
                'FROM ods.manufacturer_delivery '
                "WHERE \"ShipmentID\" ~ '^MFG-SHP-[0-9]+$'")
    st.next_shipment_seq = (cur.fetchone()[0] or 0) + 1
    cur.execute('SELECT max(CAST(substr("WarehouseLotID", 7) AS BIGINT)) '
                "       FILTER (WHERE \"WarehouseLotID\" ~ '^WHLOT-[0-9]+$'), "
                '       max(CAST(substr("InventorySnapshotID", 5) AS BIGINT)) '
                "       FILTER (WHERE \"InventorySnapshotID\" ~ '^INV-[0-9]+$') "
                'FROM ods.warehouse')
    lot_mx, inv_mx = cur.fetchone()
    cur.execute(f'SELECT max(CAST("SnapshotDate" AS DATE))::text FROM {GOOD_WH} g')
    last_date = cur.fetchone()[0]
    st.next_lot_seq = (lot_mx or 0) + 1
    st.next_snapshot_seq = (inv_mx or 0) + 1
    st.last_snapshot_date = _d(last_date) if last_date else None
    if st.last_snapshot_date is None:
        return st

    cur.execute(
        f'WITH good AS {GOOD_WH}, '
        'last AS ('
        '  SELECT "WarehouseLotID", max("SnapshotDate") AS d '
        '  FROM good GROUP BY 1), '
        'rate AS ('
        '  SELECT "WarehouseLotID", '
        '         percentile_cont(0.5) WITHIN GROUP (ORDER BY CAST("ShippedQuantityPacks" AS INT)) AS r '
        '  FROM good '
        '  WHERE "SnapshotDate" >= %s AND CAST("ShippedQuantityPacks" AS INT) > 0 '
        '  GROUP BY 1) '
        'SELECT w.*, rate.r FROM good w '
        'JOIN last ON last."WarehouseLotID" = w."WarehouseLotID" AND last.d = w."SnapshotDate" '
        'LEFT JOIN rate ON rate."WarehouseLotID" = w."WarehouseLotID" '
        'WHERE CAST(w."ClosingQuantityPacks" AS INT) > 0 '
        'ORDER BY w."WarehouseLotID"',
        ((st.last_snapshot_date - timedelta(days=28)).isoformat(),))
    cols = [c.name for c in cur.description]
    for rec in cur.fetchall():
        row = dict(zip(cols, rec))
        row["_rate_packs"] = float(row.pop("r")) if row.get("r") is not None else None
        st.open_lots.append(row)

    cur.execute(
        'SELECT d.*, m."ExpiryDate" AS "BatchExpiryDate" '
        f'FROM {GOOD_DLV} d '
        # one row per batch: the ODS is append-only and keeps rejected rows, so a
        # plain join here fanned every pending line out into two lots (P24).
        'JOIN (SELECT "ProductionBatchID", max("ExpiryDate") AS "ExpiryDate" '
        f'      FROM {GOOD_MFG} gm '
        '      WHERE "ManufacturingOrderID" IS NOT NULL '
        '        AND length("ManufacturingOrderID") > 0 '
        '      GROUP BY 1) m ON m."ProductionBatchID" = d."ProductionBatchID" '
        'WHERE d."ActualDeliveryDate" > %s '
        '  AND NOT EXISTS (SELECT 1 FROM ods.warehouse w '
        '                  WHERE w."InboundShipmentID" = d."ShipmentID" '
        '                    AND w."InboundShipmentLineNumber" = d."ShipmentLineNumber") '
        'ORDER BY d."ActualDeliveryDate", d."ShipmentID", d."ShipmentLineNumber"',
        (st.last_snapshot_date.isoformat(),))
    cols = [c.name for c in cur.description]
    st.pending_lines = [ln for ln in (dict(zip(cols, rec)) for rec in cur.fetchall())
                        if _usable_line(ln)]
    return st


def load_state(cur, source_dir: Path) -> State:
    """Prefer the ODS (it has the previous refresh); fall back to the CSVs."""
    if cur is not None:
        populated = False
        try:
            cur.execute("SELECT to_regclass('ods.warehouse')")
            if cur.fetchone()[0] is not None:
                cur.execute("SELECT count(*) FROM ods.warehouse")
                populated = cur.fetchone()[0] > 0
        except Exception as exc:                   # noqa: BLE001 - fall back cleanly
            print(f"  state: ODS unreadable ({exc}); falling back to the baseline CSVs")
        else:
            if populated:
                # Deliberately NOT inside the try: once the ODS is known to hold
                # warehouse history, a failure reading the sequences must stop the
                # run. Falling back to the CSVs here would silently regenerate a
                # month the ODS already has (problem P25).
                return _state_from_pg(cur)
            cur.connection.rollback()
    return _state_from_csv(source_dir)


# ---------------------------------------------------------------------------
# 02  manufacturing
# ---------------------------------------------------------------------------
def generate_manufacturing(period, rng, ref: Reference, st: State):
    start, end = month_bounds(period)
    mm = f"{start.month:02d}"
    target = max(1, round(ref.orders_per_month.get(mm, 15.6)))
    pool = ref.mfg_by_month.get(mm) or ref.mfg
    header = ref.mfg_header
    rows, batches = [], []
    for _ in range(target):
        t = rng.choice(pool)
        seq = st.next_order_seq
        st.next_order_seq += 1
        order_date = start + timedelta(days=rng.randrange((end - start).days + 1))
        t_order = _d(t["OrderDate"])
        shift = lambda col: (order_date + (_d(t[col]) - t_order)).isoformat()  # noqa: E731
        r = dict(t)
        r["ManufacturingOrderID"] = f"MO-{order_date.year}-{seq:05d}"
        r["ProductionBatchID"] = f"B{order_date.strftime('%y')}-{t['PlantID']}-{seq:06d}"
        r["OrderDate"] = order_date.isoformat()
        for col in ("PlannedStartDate", "PlannedCompletionDate", "ActualStartDate",
                    "ActualCompletionDate", "QualitySampleDate", "BatchReleaseDate",
                    "ExpiryDate"):
            r[col] = shift(col)
        r["RecordCreatedTimestampUTC"] = (
            (_d(r["BatchReleaseDate"]) + timedelta(days=1)).isoformat()
            + "T" + t["RecordCreatedTimestampUTC"][11:])
        rows.append([r[c] for c in header])
        batches.append(r)
    return header, rows, batches, (start, end)


# ---------------------------------------------------------------------------
# 03  delivery
# ---------------------------------------------------------------------------
def generate_delivery(period, rng, ref: Reference, st: State, batches):
    header = ref.dlv_header
    lines = []
    for b in batches:
        if b["BatchStatus"] != "Released":
            continue
        released = int(b["ReleasedQuantityPacks"])
        if released <= 0:
            continue
        n_lines = rng.choice(LINES_PER_ORDER)
        cold = b["MedicineID"] in ref.cold_medicines
        warehouse = "WH006" if cold else _weighted(rng, ref.wh_weights)
        carrier_id = _weighted(rng, ref.carrier_weights)
        carrier_name = dict(ref.carriers)[carrier_id]
        mode = _weighted(rng, ref.mode_weights["Y" if cold else "N"])
        plant = b["PlantID"]
        distance = ref.distance.get((plant, warehouse), "900")
        lead = ref.promised_lead.get((mode, distance))
        if lead is None:
            lead = ref.promised_lead.get(("Road", distance), 2)
        dispatch = _d(b["BatchReleaseDate"]) + timedelta(days=rng.choice(ref.dispatch_lag))
        promised = dispatch + timedelta(days=lead)
        late = rng.random() < P_LATE_DELIVERY
        actual = promised + timedelta(days=rng.randint(1, 4) if late else 0)

        # split the released packs across the lines (near-even, as in the baseline)
        shares = [rng.uniform(0.85, 1.15) for _ in range(n_lines)]
        total = sum(shares)
        qtys = [max(1, int(released * s / total)) for s in shares]
        qtys[-1] += released - sum(qtys)          # the split is exact, like the baseline
        for qty in qtys:
            damaged = rng.randint(5, 130) if rng.random() < P_LINE_DAMAGED else 0
            short = rng.randint(5, 80) if rng.random() < P_LINE_SHORT else 0
            damaged = min(damaged, max(0, qty - short - 1))
            received = qty - short - damaged if damaged else qty - short
            per_pack = rng.choice(ref.freight_per_pack)
            freight = round(per_pack * qty, 2)
            on_time = "Y" if actual <= promised else "N"
            in_full = "Y" if (short == 0 and damaged == 0) else "N"
            if damaged:
                reason = "Handling damage"
            elif short:
                reason = "Quantity shortage"
            elif on_time == "N":
                reason = rng.choice(LATE_REASONS)
            else:
                reason = "None"
            lines.append({
                "ShipmentID": None, "ShipmentLineNumber": None, "SSCC18": None,
                "ManufacturingOrderID": b["ManufacturingOrderID"],
                "ProductionBatchID": b["ProductionBatchID"],
                "MedicineID": b["MedicineID"], "GTIN14": b["GTIN14"],
                "OriginPlantID": plant,
                "OriginPlantGLN": ref.plants[plant][0],
                "OriginPlantName": ref.plants[plant][1],
                "DestinationWarehouseID": warehouse,
                "DestinationWarehouseGLN": ref.warehouses[warehouse][0],
                "DestinationWarehouseName": ref.warehouses[warehouse][1],
                "DestinationCity": ref.warehouses[warehouse][2],
                "DestinationState": ref.warehouses[warehouse][3],
                "DestinationCountryCode": ref.warehouses[warehouse][4],
                "CarrierID": carrier_id, "CarrierName": carrier_name,
                "TransportMode": mode,
                "ColdChainRequiredFlag": "Y" if cold else "N",
                "DispatchDate": dispatch.isoformat(),
                "PromisedDeliveryDate": promised.isoformat(),
                "ActualDeliveryDate": actual.isoformat(),
                "ShipmentStatus": "Delivered",
                "ShippedQuantityPacks": str(qty),
                "ReceivedQuantityPacks": str(received),
                "DamagedQuantityPacks": str(damaged),
                "ShortQuantityPacks": str(short),
                "DistanceMiles": distance,
                "TransitHours": str((actual - dispatch).days * 24),
                "OnTimeDeliveryFlag": on_time,
                "InFullDeliveryFlag": in_full,
                "OTIFFlag": "Y" if (on_time == "Y" and in_full == "Y") else "N",
                "FreightCostUSD": _money(freight),
                "FreightCostPerPackUSD": _money(freight / qty, 4),
                "SealNumber": None,
                "TemperatureMonitoringRequiredFlag": "Y" if cold else "N",
                "TemperatureExcursionFlag": "N",
                "ProofOfDeliveryFlag": "Y",
                "DeliveryExceptionReason": reason,
                "EPCISEventType": "ShippingEvent / ReceivingEvent",
                "SourceSystem": "TMS_EPCIS_GATEWAY",
                "BatchExpiryDate": b["ExpiryDate"],
            })

    # Group lines into shipments: one shipment = same plant -> same warehouse, same
    # carrier, same dispatch and delivery date (exactly how the baseline groups, where
    # a shipment can carry lines from DIFFERENT manufacturing orders). Max 3 lines.
    groups = collections.defaultdict(list)
    for ln in lines:
        groups[(ln["OriginPlantID"], ln["DestinationWarehouseID"], ln["CarrierID"],
                ln["DispatchDate"], ln["ActualDeliveryDate"])].append(ln)
    for key in sorted(groups):
        bucket = groups[key]
        for i in range(0, len(bucket), 3):
            seq = st.next_shipment_seq
            st.next_shipment_seq += 1
            for n, ln in enumerate(bucket[i:i + 3], start=1):
                ln["ShipmentID"] = f"MFG-SHP-{seq:07d}"
                ln["ShipmentLineNumber"] = str(n)
                ln["SSCC18"] = make_sscc(seq)
                ln["SealNumber"] = f"SEAL-{800000 + seq:08d}"

    lines.sort(key=lambda x: (x["ShipmentID"], int(x["ShipmentLineNumber"])))
    rows = [[ln[c] for c in header] for ln in lines]   # BatchExpiryDate is not a 03 column
    return header, rows, lines


# ---------------------------------------------------------------------------
# 04  warehouse daily snapshot  (simulated, not resampled)
# ---------------------------------------------------------------------------
class Lot:
    """One warehouse lot being simulated day by day."""

    def __init__(self, fields, remaining, rate_packs, quarantine_left, receipt_day=None,
                 receipt_line=None):
        self.f = fields                    # the constant descriptors of the lot
        self.remaining = remaining
        self.rate = max(1, int(round(rate_packs)))
        self.quarantine_left = quarantine_left
        self.receipt_day = receipt_day
        self.receipt_line = receipt_line
        self.closed = False

    @property
    def expiry(self):
        return _d(self.f["BatchExpiryDate"])


def _status(quarantine, closing, dte):
    if quarantine > 0:
        return "Quarantined"
    if closing == 0:
        return "Expired" if dte <= 0 else "Depleted"
    if 1 <= dte <= 180:
        return "Near expiry"
    return "Available"


def _blank_row(header):
    return {c: "" for c in header}


def generate_warehouse(period, rng, ref: Reference, st: State, lines, window):
    header = ref.wh_header
    start, end = window
    first_day = start
    if st.last_snapshot_date and st.last_snapshot_date >= start:
        first_day = st.last_snapshot_date + timedelta(days=1)
    gap_days = 0
    if st.last_snapshot_date and st.last_snapshot_date + timedelta(days=1) < start:
        gap_days = (start - st.last_snapshot_date).days - 1

    lots = []
    # (a) carry forward every lot still holding stock at the end of history
    for row in st.open_lots:
        remaining = int(row["ClosingQuantityPacks"])
        rate = row.get("_rate_packs")
        if not rate:
            rate = max(1, remaining * rng.choice(RATE_DECILES))
        quarantine_left = 1 if int(row["QuarantineQuantityPacks"]) > 0 else 0
        fields = {c: row[c] for c in header}
        lots.append(Lot(fields, remaining, rate, quarantine_left))

    # (b) open a new lot for every line delivered inside the window - both the lines
    #     generated above AND the lines that were already on the dock from an earlier
    #     refresh (a batch released late in month M arrives in month M+1)
    new_lot_count = 0
    pending_used = 0
    # one lot per delivery line, whatever the input hands us: FactInventorySnapshot
    # is tested for a strict 1:1 lot <-> shipment line mapping (P24).
    seen_lines = set()
    for ln in list(st.pending_lines) + lines:
        if not _usable_line(ln):
            continue
        key = (ln["ShipmentID"], str(ln["ShipmentLineNumber"]))
        if key in seen_lines:
            continue
        delivered = _d(ln["ActualDeliveryDate"])
        if not (first_day <= delivered <= end):
            continue
        received = int(ln["ReceivedQuantityPacks"])
        if received <= 0:
            continue
        cold = ln["ColdChainRequiredFlag"] == "Y"
        warehouse = ln["DestinationWarehouseID"]
        zone = rng.choice(ref.zones(warehouse, cold))
        capacity = min(15700, max(4300, int(round(received * rng.uniform(1.05, 1.40) / 100)) * 100))
        capacity = max(capacity, int(round(received / 100 + 1)) * 100)
        fields = _blank_row(header)
        fields.update({
            "WarehouseLotID": f"WHLOT-{st.next_lot_seq:07d}",
            "InboundShipmentID": ln["ShipmentID"],
            "InboundShipmentLineNumber": ln["ShipmentLineNumber"],
            "ProductionBatchID": ln["ProductionBatchID"],
            "MedicineID": ln["MedicineID"], "GTIN14": ln["GTIN14"],
            "WarehouseID": warehouse,
            "WarehouseGLN": ln["DestinationWarehouseGLN"],
            "WarehouseName": ln["DestinationWarehouseName"],
            "StorageZoneID": zone,
            "StorageCondition": "2-8 C" if cold else "15-25 C",
            "BatchExpiryDate": ln["BatchExpiryDate"],
            "AllocatedBinCapacityPacks": str(capacity),
            "WarehouseTotalCapacityPacks": str(WAREHOUSE_CAPACITY[warehouse]),
            "SourceSystem": "WMS_DAILY_SNAPSHOT",
        })
        st.next_lot_seq += 1
        new_lot_count += 1
        seen_lines.add(key)
        pending_used += ln in st.pending_lines
        lots.append(Lot(fields, 0, max(1, received * rng.choice(RATE_DECILES)),
                        rng.choice(QUARANTINE_DAYS), receipt_day=delivered, receipt_line=ln))

    rows = []
    day = first_day
    while day <= end:
        for lot in lots:
            if lot.closed:
                continue
            if lot.receipt_day and day < lot.receipt_day:
                continue
            row = _step(lot, day, rng, header, st)
            if row is not None:
                rows.append([row[c] for c in header])
        day += timedelta(days=1)
    return header, rows, {"new_lots": new_lot_count,
                          "pending_lots": pending_used,
                          "carried_lots": len(st.open_lots),
                          "gap_days": gap_days,
                          "first_day": first_day, "last_day": end}


def _step(lot: Lot, day: date, rng, header, st: State):
    f = lot.f
    dte = (lot.expiry - day).days
    row = dict(f)
    row["InventorySnapshotID"] = f"INV-{st.next_snapshot_seq:09d}"
    row["SnapshotDate"] = day.isoformat()
    row["DaysToExpiry"] = str(dte)
    for col in ("OpeningQuantityPacks", "ReceivedQuantityPacks", "PutawayQuantityPacks",
                "QuarantineQuantityPacks", "AvailableQuantityPacks", "ReservedQuantityPacks",
                "PickedQuantityPacks", "ShippedQuantityPacks", "TransferInQuantityPacks",
                "TransferOutQuantityPacks", "DamagedQuantityPacks", "ExpiredQuantityPacks",
                "AdjustmentQuantityPacks", "ClosingQuantityPacks", "CycleCountVariancePacks"):
        row[col] = "0"
    row["DockToStockHours"] = ""
    row["OrderPickingAccuracyPct"] = ""
    cycle = rng.random() < P_CYCLE_COUNT
    row["CycleCountPerformedFlag"] = "Y" if cycle else "N"
    row["CycleCountVariancePacks"] = str(rng.choice([-3, -2, -1, 1, 2])) \
        if (cycle and rng.random() < P_CYCLE_VARIANCE) else "0"
    row["FEFOComplianceFlag"] = "N" if rng.random() < P_FEFO_N else "Y"

    if lot.receipt_day == day:                                   # ---- receipt day
        received = int(lot.receipt_line["ReceivedQuantityPacks"])
        damaged = int(received * rng.uniform(0.0, 0.0031))
        putaway = received - damaged
        row["OpeningQuantityPacks"] = "0"
        row["ReceivedQuantityPacks"] = str(received)
        row["PutawayQuantityPacks"] = str(putaway)
        row["QuarantineQuantityPacks"] = str(putaway)
        row["DamagedQuantityPacks"] = str(damaged)
        row["ClosingQuantityPacks"] = str(putaway)
        row["DockToStockHours"] = f"{rng.uniform(2.0, 12.0):.1f}"
        row["WarehouseActivityStatus"] = "Receive and putaway"
        quarantine, closing, available = putaway, putaway, 0
        lot.remaining = putaway
        lot.quarantine_left -= 1
    elif lot.quarantine_left > 0:                                # ---- still in QA hold
        opening = lot.remaining
        row["OpeningQuantityPacks"] = str(opening)
        row["QuarantineQuantityPacks"] = str(opening)
        row["ClosingQuantityPacks"] = str(opening)
        row["WarehouseActivityStatus"] = "Cycle count" if cycle else "Storage monitoring"
        quarantine, closing, available = opening, opening, 0
        lot.quarantine_left -= 1
    elif dte <= 0:                                               # ---- written off to expiry
        opening = lot.remaining
        row["OpeningQuantityPacks"] = str(opening)
        row["ExpiredQuantityPacks"] = str(opening)
        row["ClosingQuantityPacks"] = "0"
        row["WarehouseActivityStatus"] = "Expiry disposal pending"
        quarantine, closing, available = 0, 0, 0
        lot.remaining = 0
        lot.closed = True
    else:                                                        # ---- a trading day
        opening = lot.remaining
        ship = max(1, int(round(lot.rate * rng.uniform(0.5, 1.6))))
        transfer_in = rng.randint(1, 99) if rng.random() < P_TRANSFER_IN else 0
        transfer_out = rng.randint(1, 187) if rng.random() < P_TRANSFER_OUT else 0
        adjust = rng.choice([-2, -1, 1, 2]) if rng.random() < P_ADJUSTMENT else 0
        damaged = rng.randint(1, 38) if rng.random() < P_DAMAGE_DAY else 0
        outflow = ship + transfer_out + damaged
        if outflow + lot.rate >= opening + transfer_in + adjust:
            # last day of the lot: everything remaining ships out
            ship, transfer_in, transfer_out, adjust, damaged = opening, 0, 0, 0, 0
            closing, picked, reserved, available = 0, 0, 0, 0
            lot.closed = True
        else:
            closing = opening + transfer_in + adjust - ship - transfer_out - damaged
            picked = max(0, ship - rng.choice(SHIP_MINUS_PICK))
            reserved = min(closing, max(0, int(round(closing * rng.gauss(0.100, 0.030)))))
            available = closing - reserved
        row["OpeningQuantityPacks"] = str(opening)
        row["ShippedQuantityPacks"] = str(ship)
        row["PickedQuantityPacks"] = str(picked if not lot.closed else 0)
        row["TransferInQuantityPacks"] = str(transfer_in)
        row["TransferOutQuantityPacks"] = str(transfer_out)
        row["AdjustmentQuantityPacks"] = str(adjust)
        row["DamagedQuantityPacks"] = str(damaged)
        row["ClosingQuantityPacks"] = str(closing)
        row["ReservedQuantityPacks"] = str(reserved)
        row["AvailableQuantityPacks"] = str(available)
        row["OrderPickingAccuracyPct"] = f"{rng.uniform(97.5, 100.0):.2f}"
        row["WarehouseActivityStatus"] = "Pick and dispatch"
        quarantine = 0
        lot.remaining = closing

    row["AvailableQuantityPacks"] = str(available)
    row["ReservedQuantityPacks"] = row.get("ReservedQuantityPacks", "0")
    row["QuarantineQuantityPacks"] = str(quarantine)
    row["NearExpiryFlag"] = "Y" if 1 <= dte <= 180 else "N"
    row["StockoutFlag"] = "Y" if (available == 0 and closing == 0) else "N"
    row["InventoryStatus"] = _status(quarantine, closing, dte)
    st.next_snapshot_seq += 1
    return row


# ---------------------------------------------------------------------------
# deliberately invalid rows  (one per validation rule)
# ---------------------------------------------------------------------------
BAD_SPECS = [
    ("02", "ManufacturingOrderID", "", "B1 empty ManufacturingOrderID"),
    ("03", "ShipmentID", "", "D1 empty ShipmentID"),
    ("04", "SnapshotDate", "2026-13-45", "W3 unparseable SnapshotDate"),
    ("02", "OrderDate", "2026-02-31", "B4 unparseable OrderDate"),
    ("03", "ShippedQuantityPacks", "0", "D6 zero shipped quantity"),
    ("04", "ClosingQuantityPacks", "-5", "W6 negative closing quantity"),
    ("02", "PlannedQuantityPacks", "-100", "B5 negative planned quantity"),
    ("03", "MedicineID", "", "D4 empty MedicineID"),
    ("04", "DaysToExpiry", "99999", "W9 DaysToExpiry <> Expiry - SnapshotDate"),
    ("02", "GTIN14", "12", "B7 GTIN14 is not 14 digits"),
    ("03", "ActualDeliveryDate", "2000-01-01", "D5 delivery before dispatch"),
    ("04", "AvailableQuantityPacks", "999999", "W8 Available + Reserved + Quarantine <> Closing"),
]


def _bad_rows(n, header, good_rows, file_tag, rng, id_col, id_maker, extra_ids=()):
    """n invalid rows for one file, each breaking exactly one REJECT rule.

    A bad row is a copy of a real generated row with one field corrupted, so it
    looks exactly like the real thing to the ingestion layer. Every *key* it
    carries must still be fresh: the ODS is append-only and keeps rejected rows
    too, so a bad row that reused a business key would leave two ODS rows with
    the same key for ever. `extra_ids` is a list of (column, maker) pairs for the
    secondary keys a copy would otherwise duplicate - for 02 that is
    ProductionBatchID, which `_state_from_pg` joins on (problem P24).
    """
    if not n or not good_rows:
        return [], []
    idx = {c: i for i, c in enumerate(header)}
    specs = [s for s in BAD_SPECS if s[0] == file_tag]
    out, notes = [], []
    for i in range(n):
        tag, field, value, note = specs[i % len(specs)]
        row = list(rng.choice(good_rows))
        row[idx[id_col]] = id_maker(i)
        for col, maker in extra_ids:
            row[idx[col]] = maker(i, row)
        row[idx[field]] = value
        out.append(row)
        notes.append(note)
    return out, notes


# ---------------------------------------------------------------------------
# orchestration
# ---------------------------------------------------------------------------
def _log_generation(cur, run_id, period, result):
    cur.execute(
        "INSERT INTO meta.generation_log "
        "(run_id, period, mart, source_file, rows_generated, bad_rows, min_date, max_date, notes) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (run_id, period, MART, result["source_file"], result["rows_generated"],
         result["bad_rows"], result["min_date"], result["max_date"], result.get("notes")),
    )


def generate_ier(period, bad_rows=0, run_id=None, dsn=PG_DSN, seed=None, dry_run=False,
                 source_dir=None, landing_dir=None):
    source_dir = Path(source_dir) if source_dir else SOURCE_DIR
    landing_dir = Path(landing_dir) if landing_dir else LANDING_DIR
    year, month = (int(x) for x in period.split("-"))
    if seed is None:
        seed = year * 100 + month                 # deterministic per period
    rng = random.Random(seed)
    run_id = run_id or "iergen_" + datetime.now().strftime("%Y%m%dT%H%M%S")

    conn = cur = None
    if psycopg2 is not None and dsn:          # dsn=None -> run fully offline
        try:
            conn = psycopg2.connect(dsn)
            cur = conn.cursor()
        except Exception as exc:                  # noqa: BLE001
            if not dry_run:
                raise
            print(f"  (dry-run) no database: {exc}")

    ref = Reference(source_dir)
    st = load_state(cur, source_dir)
    print(f"generate_ier {period}: seed={seed}, state from {st.source}, "
          f"last snapshot {st.last_snapshot_date}, {len(st.open_lots)} lots still open "
          f"(run {run_id})")

    mfg_header, mfg_rows, batches, window = generate_manufacturing(period, rng, ref, st)
    dlv_header, dlv_rows, lines = generate_delivery(period, rng, ref, st, batches)
    wh_header, wh_rows, wh_info = generate_warehouse(period, rng, ref, st, lines, window)
    if wh_info["gap_days"]:
        print(f"  WARNING: {wh_info['gap_days']} calendar days between the last snapshot "
              f"and {period}; the lot series will not be contiguous across the gap")

    plant_i = mfg_header.index("PlantID")
    bad_mfg, n_mfg = _bad_rows(bad_rows // 3 + (1 if bad_rows % 3 > 0 else 0), mfg_header,
                               mfg_rows, "02", rng, "ManufacturingOrderID",
                               lambda i: f"MO-{year}-{st.next_order_seq + i:05d}",
                               extra_ids=[("ProductionBatchID",
                                           lambda i, row: f"B{str(year)[2:]}-"
                                                          f"{row[plant_i]}-"
                                                          f"{st.next_order_seq + i:06d}")])
    bad_dlv, n_dlv = _bad_rows(bad_rows // 3 + (1 if bad_rows % 3 > 1 else 0), dlv_header,
                               dlv_rows, "03", rng, "ShipmentID",
                               lambda i: f"MFG-SHP-{st.next_shipment_seq + i:07d}")
    bad_wh, n_wh = _bad_rows(bad_rows // 3, wh_header, wh_rows, "04", rng,
                             "InventorySnapshotID",
                             lambda i: f"INV-{st.next_snapshot_seq + i:09d}")

    def span(rows, header, col):
        i = header.index(col)
        vals = [r[i] for r in rows if r[i]]
        return (min(vals), max(vals)) if vals else (None, None)

    results = [
        {"source_file": f"02_manufacturing_data__gen_{period}.csv", "header": mfg_header,
         "rows": mfg_rows, "bad": bad_mfg, "date_col": "OrderDate",
         "notes": "; ".join(n_mfg) or None},
        {"source_file": f"03_manufacturer_delivery_data__gen_{period}.csv", "header": dlv_header,
         "rows": dlv_rows, "bad": bad_dlv, "date_col": "DispatchDate",
         "notes": "; ".join(n_dlv) or None},
        {"source_file": f"04_warehouse_data__gen_{period}.csv", "header": wh_header,
         "rows": wh_rows, "bad": bad_wh, "date_col": "SnapshotDate",
         "notes": (f"{wh_info['carried_lots']} lots carried forward, "
                   f"{wh_info['new_lots']} new lots "
                   f"({wh_info['pending_lots']} from lines already on the dock), "
                   f"{wh_info['first_day']}..{wh_info['last_day']}"
                   + ("; " + "; ".join(n_wh) if n_wh else ""))},
    ]
    for res in results:
        lo, hi = span(res["rows"], res["header"], res["date_col"])
        res["rows_generated"] = len(res["rows"])
        res["bad_rows"] = len(res["bad"])
        res["min_date"], res["max_date"] = lo, hi

    if dry_run:
        print(f"  DRY RUN - nothing written to {landing_dir}, nothing logged")
        for res in results:
            print(f"    {res['source_file']}: {res['rows_generated']} rows "
                  f"(+{res['bad_rows']} bad)  {res['min_date']} .. {res['max_date']}")
        print(f"    lots: {wh_info['carried_lots']} carried forward + "
              f"{wh_info['new_lots']} new ({wh_info['pending_lots']} were already on the dock)")
        if conn:
            conn.rollback()
            conn.close()
        return results

    for res in results:
        _write_csv(landing_dir / res["source_file"], res["header"], res["rows"] + res["bad"])
        print(f"  wrote {res['source_file']}: {res['rows_generated']} rows "
              f"(+{res['bad_rows']} bad) -> {landing_dir}")
    if cur is not None:
        for res in results:
            _log_generation(cur, run_id, period, res)
        conn.commit()
        conn.close()
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser(
        description="Generate one new month of linked IER source data (02 -> 03 -> 04).")
    ap.add_argument("--period", required=True, help="month to simulate, YYYY-MM")
    ap.add_argument("--bad-rows", type=int, default=0,
                    help="add N deliberately invalid rows, spread across the three files")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the expected row counts; write nothing, log nothing")
    ap.add_argument("--seed", type=int, default=None,
                    help="override the deterministic per-period seed (default int(YYYYMM))")
    a = ap.parse_args()
    generate_ier(a.period, bad_rows=a.bad_rows, seed=a.seed, dry_run=a.dry_run)
