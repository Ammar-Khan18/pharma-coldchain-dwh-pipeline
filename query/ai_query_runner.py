"""
ai_query_runner.py  —  Milestone 5 (AI) query layer and benchmark.

The Phase-2/3 query runners compare TWO variants (base vs agg). A fact
constellation adds a third, and that third one is the lesson (decision D10):

    naive         ONE multi-fact join at transaction grain. Each row of one fact
                  is repeated once per matching row of the other, so totals come
                  out INFLATED - the fan-out trap.
    drill_across  each fact aggregated to the shared grain in its own CTE FIRST,
                  then joined. Correct.
    agg           the pre-built ai aggregate the dashboards read. Correct and
                  fastest.

Files: sql/queries/ai_<qid>_<name>_{naive,drill_across,agg}.sql. Every query
scopes itself to the latest day / month in ai.agg_360_medicine_status, so the
benchmark follows the data as refreshes land.

Timing (workbook sheet Query.Layer §4): time.perf_counter() around execute() +
fetchall(); one discarded warm-up run, then three timed runs; the MEDIAN is
logged to meta.query_log with mart='ai', widget=<question id>,
variant IN ('naive','drill_across','agg').

Correctness:
  * drill_across == agg, row for row, using _rows_match() from
    ier_query_runner (FLOAT_TOLERANCE 0.011, M3 lesson P31). A mismatch fails
    the run.
  * naive is EXPECTED to differ. Its headline total is compared with the
    drill-across total and the difference is reported as the fan-out error.
  * cross-mart: the drill-across totals equal the per-mart source totals for
    the same period (sales units vs sdi, on-hand vs ier, readings vs eet).

Public functions (used by dags/ai_query.py):
    verify_variants_match(duck_path)
    fanout_report(duck_path)
    cross_mart_check(duck_path)
    benchmark(duck_path, dsn, batch, timed_reps=3)
    benchmark_partitioned(duck_path, dsn, batch, timed_reps=3)
    run_widgets_once(duck_path, dsn, batch)
    run_injected_failure(duck_path, dsn, batch)

Standalone:
    python query/ai_query_runner.py verify | fanout | cross | benchmark | fail
"""
import os
import statistics
import sys
import time
from pathlib import Path

import duckdb
import psycopg2

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ier_query_runner import _rows_match  # noqa: E402  (0.011 float tolerance)

REPO_ROOT = Path(__file__).resolve().parents[1]
SQL_QUERIES = REPO_ROOT / "sql" / "queries"

# No credentials in a tracked file: the DAG passes the DSN built from the
# Airflow connection; standalone use needs IDA_PG_DSN in the environment.
PG_DSN = os.environ.get("IDA_PG_DSN", "")
DASHBOARD = "AI360"
MART = "ai"
VARIANTS = ("naive", "drill_across", "agg")

# headline = the column whose total the fan-out inflates (0-based index).
QUERIES = [
    {"qid": "q1", "name": "ai_q1_supply_demand", "headline": 1,
     "label": "units sold (packs)",
     "widget": "q1 Demand vs supply per medicine, latest month"},
    {"qid": "q2", "name": "ai_q2_stock_position", "headline": 2,
     "label": "on-hand (packs)",
     "widget": "q2 Stock position per medicine x warehouse, latest day"},
    {"qid": "q3", "name": "ai_q3_coldchain", "headline": 2,
     "label": "excursion episodes",
     "widget": "q3 Cold-chain excursions per warehouse x month"},
    {"qid": "q4", "name": "ai_q4_expiry_velocity", "headline": 2,
     "label": "near-expiry 90d (packs)",
     "widget": "q4 Expiry risk vs sales velocity, latest day"},
    {"qid": "q5", "name": "ai_q5_otif", "headline": 1,
     "label": "shipment lines",
     "widget": "q5 Shipment lines and OTIF per medicine, latest month"},
]


def duckdb_path() -> Path:
    duck_dir = os.environ.get("DUCKDB_DIR", str(Path.home() / "pipeline" / "marts"))
    return Path(duck_dir) / "sdi_mart.duckdb"


def _partitions_dir(duck_path: Path) -> Path:
    return duck_path.parent / "partitions" / "ai" / "fact_inventory_position_360"


def _sql(name: str, variant: str) -> str:
    return (SQL_QUERIES / f"{name}_{variant}.sql").read_text(encoding="utf-8")


def _connect(duck_path: Path | None):
    return duckdb.connect(str(duck_path or duckdb_path()), read_only=True)


def _log_query(dsn: str, row: dict) -> None:
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO meta.query_log "
            "(etl_batch_id, engine, mart, dashboard, widget, query_name, optimized, "
            " variant, duration_ms, rows_returned, status, error_message) "
            "VALUES (%(etl_batch_id)s, 'duckdb', %(mart)s, %(dashboard)s, %(widget)s, "
            "        %(query_name)s, %(optimized)s, %(variant)s, %(duration_ms)s, "
            "        %(rows_returned)s, %(status)s, %(error_message)s)",
            row,
        )


def _timed(con, sql: str) -> tuple[float, int]:
    t0 = time.perf_counter()
    n = len(con.execute(sql).fetchall())          # fetch time included
    return (time.perf_counter() - t0) * 1000, n


def _measure_and_log(con, dsn: str, batch_id: str, widget: str, query_name: str,
                     variant: str, sql: str, timed_reps: int = 3) -> dict:
    """One discarded warm-up, `timed_reps` timed runs, the MEDIAN logged once."""
    status, rows, err, ms = "SUCCESS", 0, None, None
    try:
        _timed(con, sql)                                        # warm-up
        runs = [_timed(con, sql) for _ in range(timed_reps)]
        ms = round(statistics.median(r[0] for r in runs), 3)
        rows = runs[-1][1]
    except Exception as exc:
        status, err = "FAILED", str(exc).splitlines()[0]
    row = {"etl_batch_id": batch_id, "mart": MART, "dashboard": DASHBOARD,
           "widget": widget, "query_name": query_name,
           "optimized": variant != "naive", "variant": variant,
           "duration_ms": ms, "rows_returned": rows,
           "status": status, "error_message": err}
    _log_query(dsn, row)
    return row


# ---------------------------------------------------------------------------
# correctness
# ---------------------------------------------------------------------------
def verify_variants_match(duck_path: Path | None = None) -> dict:
    """drill_across and agg must return IDENTICAL rows for every question."""
    con = _connect(duck_path)
    out = {}
    try:
        for q in QUERIES:
            da = con.execute(_sql(q["name"], "drill_across")).fetchall()
            ag = con.execute(_sql(q["name"], "agg")).fetchall()
            same = _rows_match(da, ag)
            out[q["qid"]] = {"rows": len(da), "identical": same}
            if not same:
                a, b = set(map(repr, da)), set(map(repr, ag))
                out[q["qid"]]["only_in_drill_across"] = sorted(a - b)[:5]
                out[q["qid"]]["only_in_agg"] = sorted(b - a)[:5]
    finally:
        con.close()
    print(f"verify_variants_match: {out}")
    bad = [k for k, v in out.items() if not v["identical"]]
    if bad:
        raise ValueError(f"drill_across and agg disagree for {bad}: {out}")
    return out


def _total(rows: list, idx: int) -> float:
    return float(sum((r[idx] or 0) for r in rows))


def fanout_report(duck_path: Path | None = None) -> dict:
    """The naive variant's headline total next to the correct one.

    The naive join is EXPECTED to be wrong; this is the number that shows how
    wrong, which is the point of the exercise."""
    con = _connect(duck_path)
    out = {}
    try:
        for q in QUERIES:
            nv = con.execute(_sql(q["name"], "naive")).fetchall()
            da = con.execute(_sql(q["name"], "drill_across")).fetchall()
            wrong, right = _total(nv, q["headline"]), _total(da, q["headline"])
            out[q["qid"]] = {
                "measure": q["label"],
                "naive_total": wrong, "correct_total": right,
                "error_pct": round((wrong - right) / right * 100, 1) if right else None,
                "inflation_x": round(wrong / right, 2) if right else None,
                "naive_rows": len(nv), "correct_rows": len(da),
                "row_match": _rows_match(nv, da),
            }
    finally:
        con.close()
    for k, v in out.items():
        print(f"fan-out {k}: {v['measure']}: naive={v['naive_total']:,.0f} "
              f"correct={v['correct_total']:,.0f}  error={v['error_pct']}% "
              f"({v['inflation_x']}x)  rows naive/correct={v['naive_rows']}/{v['correct_rows']}")
    return out


def cross_mart_check(duck_path: Path | None = None) -> dict:
    """Drill-across totals == the per-mart totals for the same period.

    The ai views LEFT JOIN the durable-medicine bridge onto each source fact, so
    a duplicated bridge row would multiply the source silently; these three
    comparisons are what would catch it at query time."""
    con = _connect(duck_path)
    try:
        day = con.execute('SELECT max("DateKey") FROM ai.agg_360_medicine_status').fetchone()[0]
        month = day // 100
        q1 = con.execute(_sql("ai_q1_supply_demand", "drill_across")).fetchall()
        q2 = con.execute(_sql("ai_q2_stock_position", "drill_across")).fetchall()
        checks = {
            "sales_units_vs_sdi": (
                _total(q1, 1),
                float(con.execute(
                    'SELECT coalesce(sum("QuantitySold"),0) FROM sdi."FactPharmacySales" '
                    f'WHERE "DateKey" // 100 = {month}').fetchone()[0])),
            "onhand_vs_ier": (
                _total(q2, 2),
                float(con.execute(
                    'SELECT coalesce(sum("ClosingQuantityPacks"),0) '
                    f'FROM ier."FactInventorySnapshot" WHERE "SnapshotDateKey" = {day}'
                ).fetchone()[0])),
            "readings_vs_eet": (
                float(con.execute(
                    'SELECT count(*) FROM ai.v_fact_sensor_reading '
                    f'WHERE "ReadingDateKey" // 100 = {month}').fetchone()[0]),
                float(con.execute(
                    'SELECT count(*) FROM eet."FactSensorReading" '
                    f'WHERE "ReadingDateKey" // 100 = {month}').fetchone()[0])),
        }
    finally:
        con.close()
    out = {k: {"drill_across": a, "source_mart": b, "equal": abs(a - b) < 0.5}
           for k, (a, b) in checks.items()}
    out["_period"] = {"day": day, "month": month}
    print(f"cross_mart_check: {out}")
    bad = [k for k, v in out.items() if k != "_period" and not v["equal"]]
    if bad:
        raise ValueError(f"drill-across totals do not match the source marts: {bad}: {out}")
    return out


# ---------------------------------------------------------------------------
# benchmark
# ---------------------------------------------------------------------------
def benchmark(duck_path: Path | None = None, dsn: str = PG_DSN,
              batch_id: str = "manual", timed_reps: int = 3) -> dict:
    """Every question x every variant; median ms logged per (question, variant)."""
    con = _connect(duck_path)
    summary = {}
    try:
        for q in QUERIES:
            for v in VARIANTS:
                r = _measure_and_log(con, dsn, batch_id, q["widget"],
                                     f"{q['name']}_{v}", v, _sql(q["name"], v), timed_reps)
                summary[f"{q['qid']}_{v}_ms"] = r["duration_ms"]
            n, d, a = (summary[f"{q['qid']}_{v}_ms"] for v in VARIANTS)
            summary[f"{q['qid']}_naive_vs_agg_x"] = round(n / a, 1) if n and a else None
            summary[f"{q['qid']}_drill_vs_agg_x"] = round(d / a, 1) if d and a else None
    finally:
        con.close()
    print(f"benchmark (mart=ai, median of {timed_reps} after warm-up): {summary}")
    return summary


def benchmark_partitioned(duck_path: Path | None = None, dsn: str = PG_DSN,
                          batch_id: str = "manual", timed_reps: int = 3) -> dict:
    """One month of FactInventoryPosition360: the DuckDB table vs that month's
    Parquet partition. Reported whichever wins (M3: Parquet 3.6x slower on DrvFS)."""
    duck_path = duck_path or duckdb_path()
    con = _connect(duck_path)
    try:
        mdk = con.execute('SELECT max("DateKey") FROM ai."FactInventoryPosition360"').fetchone()[0]
        yr, mo = mdk // 10000, (mdk // 100) % 100
        select = ('SELECT f."WarehouseKey", f."DateKey", sum(f."OnHandPacks") AS on_hand, '
                  'round(sum(f."ValueAtCostUSD"), 2) AS value_usd ')
        table_sql = (select + 'FROM ai."FactInventoryPosition360" f '
                     f'WHERE f."DateKey" // 100 = {yr * 100 + mo} GROUP BY 1, 2 ORDER BY 1, 2')
        one = (_partitions_dir(duck_path) / f"Year={yr}" / f"Month={mo}"
               / "*.parquet").as_posix()
        part_sql = (select + f"FROM read_parquet('{one}', hive_partitioning = true) f "
                    'GROUP BY 1, 2 ORDER BY 1, 2')
        same = _rows_match(con.execute(table_sql).fetchall(),
                           con.execute(part_sql).fetchall())
        w = "Partition benchmark: FactInventoryPosition360, one month"
        t = _measure_and_log(con, dsn, batch_id, w, "ai_p1_position_month_table",
                             "table", table_sql, timed_reps)["duration_ms"]
        p = _measure_and_log(con, dsn, batch_id, w, "ai_p1_position_month_parquet",
                             "parquet", part_sql, timed_reps)["duration_ms"]
    finally:
        con.close()
    out = {"month": f"{yr}-{mo:02d}", "table_ms": t, "parquet_ms": p,
           "parquet_vs_table_x": round(p / t, 2) if t and p else None,
           "results_identical": same}
    print(f"benchmark_partitioned ({out['month']}): table={t}ms parquet={p}ms "
          f"(parquet/table = {out['parquet_vs_table_x']}x), identical={same}")
    if not same:
        raise ValueError(f"table and Parquet partition disagree for {out['month']}")
    return out


def run_widgets_once(duck_path: Path | None = None, dsn: str = PG_DSN,
                     batch_id: str = "manual") -> int:
    """Each agg query once, timed without warm-up, as a dashboard refresh would."""
    con = _connect(duck_path)
    try:
        for q in QUERIES:
            t0 = time.perf_counter()
            status, n, err = "SUCCESS", 0, None
            try:
                n = len(con.execute(_sql(q["name"], "agg")).fetchall())
            except Exception as exc:
                status, err = "FAILED", str(exc).splitlines()[0]
            _log_query(dsn, {"etl_batch_id": batch_id, "mart": MART,
                             "dashboard": DASHBOARD, "widget": q["widget"],
                             "query_name": f"{q['name']}_agg_refresh",
                             "optimized": True, "variant": "agg",
                             "duration_ms": round((time.perf_counter() - t0) * 1000, 3),
                             "rows_returned": n, "status": status, "error_message": err})
    finally:
        con.close()
    print(f"run_widgets_once: refreshed {len(QUERIES)} AI widgets")
    return len(QUERIES)


def run_injected_failure(duck_path: Path | None = None, dsn: str = PG_DSN,
                         batch_id: str = "manual") -> dict:
    """One deliberately broken query, so the error-rate panel is non-zero on demand."""
    con = _connect(duck_path)
    try:
        t0 = time.perf_counter()
        try:
            con.execute('SELECT this_column_does_not_exist '
                        'FROM ai."FactInventoryPosition360" LIMIT 1').fetchall()
            status, err = "SUCCESS", None
        except Exception as exc:
            status, err = "FAILED", str(exc).splitlines()[0]
        row = {"etl_batch_id": batch_id, "mart": MART, "dashboard": DASHBOARD,
               "widget": "Injected failure (test)", "query_name": "ai_q99_injected_error",
               "optimized": False, "variant": "naive",
               "duration_ms": round((time.perf_counter() - t0) * 1000, 3),
               "rows_returned": 0, "status": status, "error_message": err}
        _log_query(dsn, row)
    finally:
        con.close()
    print(f"run_injected_failure: logged {row['status']}")
    return row


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "benchmark"
    if cmd == "verify":
        verify_variants_match()
    elif cmd == "fanout":
        fanout_report()
    elif cmd == "cross":
        cross_mart_check()
    elif cmd == "benchmark":
        if not PG_DSN:
            sys.exit("set IDA_PG_DSN to log to meta.query_log")
        verify_variants_match()
        b = "manual_" + time.strftime("%Y%m%dT%H%M%S")
        benchmark(batch_id=b, dsn=PG_DSN)
        benchmark_partitioned(batch_id=b, dsn=PG_DSN)
    elif cmd == "fail":
        run_injected_failure(batch_id="manual_fail", dsn=PG_DSN)
