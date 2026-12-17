"""
ier_query_runner.py  —  Phase 2 (IER) query layer and benchmark.

The Phase-2 twin of query_runner.py: it runs the four IER dashboard widget
queries on the DuckDB mart, times every execution in milliseconds, and writes
one row per execution to meta.query_log tagged mart='ier' (migration
sql/postgres/11_query_storage_ier.sql), so a Phase-2 benchmark can never be
mixed into a Phase-1 chart.

Each widget has two variants that MUST return the same rows:
    base   sql/queries/ier_<name>_base.sql   — scans the facts
    agg    sql/queries/ier_<name>_agg.sql    — reads the pre-aggregates
and i1 additionally runs against the Parquet partitions for a single month
(logged as i1_on_hand_month_partitioned).

Both variants read their thresholds from stg._ier_thresholds, the table loaded
from config/ier_thresholds.yaml, so "at risk" means the same thing in the
before and the after query. verify_variants_match() asserts the two really do
return identical rows - a benchmark between two queries that answer different
questions would be worthless, and that is an easy mistake to make by accident.

A note on the Parquet comparison, kept deliberately honest (the Phase-1
finding): on WSL/DrvFS the partitioned read came out ~3.5x SLOWER than the
indexed DuckDB table. Both numbers are logged and both are published. Parquet
here buys selective access and a smaller on-disk footprint, not speed.

Public functions (used by dags/ier_query.py):
    verify_variants_match(duck_path)                 base == agg, row for row
    benchmark(duck_path, dsn, batch, reps=5)         every widget, both variants
    benchmark_partitioned(duck_path, dsn, batch)     one month: table vs Parquet
    run_widgets_once(duck_path, dsn, batch)          the agg widgets once
    run_injected_failure(duck_path, dsn, batch)      one deliberately failing query

Standalone:
    python query/ier_query_runner.py benchmark
"""
import os
import sys
import time
from pathlib import Path

import duckdb
import psycopg2

REPO_ROOT = Path(__file__).resolve().parents[1]
SQL_QUERIES = REPO_ROOT / "sql" / "queries"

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
DASHBOARD = "IER"
MART = "ier"

# The four IER widgets, in dashboard display order; one per pre-aggregate.
QUERIES = [
    {"name": "ier_i1_stock_cover_status",
     "widget": "Stock cover and status by warehouse"},
    {"name": "ier_i2_near_expiry_value",
     "widget": "Packs and value near expiry"},
    {"name": "ier_i3_fefo_compliance",
     "widget": "FEFO compliance: source vs computed"},
    {"name": "ier_i4_supply_pipeline",
     "widget": "Replenishment pipeline by month"},
]


def duckdb_path() -> Path:
    duck_dir = os.environ.get("DUCKDB_DIR", str(Path.home() / "pipeline" / "marts"))
    return Path(duck_dir) / "sdi_mart.duckdb"


def _partitions_dir(duck_path: Path) -> Path:
    return duck_path.parent / "partitions" / "ier" / "fact_inventory_snapshot"


def _sql(name: str, variant: str) -> str:
    return (SQL_QUERIES / f"{name}_{variant}.sql").read_text(encoding="utf-8")


def _log_query(dsn: str, row: dict) -> None:
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO meta.query_log "
            "(etl_batch_id, engine, mart, dashboard, widget, query_name, optimized, "
            " duration_ms, rows_returned, status, error_message) "
            "VALUES (%(etl_batch_id)s, 'duckdb', %(mart)s, %(dashboard)s, %(widget)s, "
            "        %(query_name)s, %(optimized)s, %(duration_ms)s, %(rows_returned)s, "
            "        %(status)s, %(error_message)s)",
            row,
        )


def _time_and_log(con, dsn: str, batch_id: str, widget: str, query_name: str,
                  sql: str, optimized: bool) -> dict:
    """Execute one SQL string once, time it in ms, log it to meta.query_log."""
    t0 = time.perf_counter()
    status, rows, err = "SUCCESS", 0, None
    try:
        rows = len(con.execute(sql).fetchall())
    except Exception as exc:
        status, err = "FAILED", str(exc).splitlines()[0]
    row = {
        "etl_batch_id": batch_id, "mart": MART, "dashboard": DASHBOARD,
        "widget": widget, "query_name": query_name, "optimized": optimized,
        "duration_ms": round((time.perf_counter() - t0) * 1000, 3),
        "rows_returned": rows, "status": status, "error_message": err,
    }
    _log_query(dsn, row)
    return row


def run_query(con, dsn: str, batch_id: str, spec: dict, variant: str) -> dict:
    return _time_and_log(con, dsn, batch_id, spec["widget"],
                         f"{spec['name']}_{variant}", _sql(spec["name"], variant),
                         optimized=(variant != "base"))


# ---------------------------------------------------------------------------
# tasks
# ---------------------------------------------------------------------------
# Floating-point columns (DOUBLE averages / ratios) may differ in the last printed
# digit between the two variants: the base query averages depletion with a
# self-join, the aggregate with a window function, and the different summation
# order can move a value across a .xx5 rounding boundary (seen on refresh 2026-01:
# avg_days_of_cover 397.73 vs 397.72). Keys, counts and DECIMAL money columns must
# still match exactly; only Python floats get this tolerance.
FLOAT_TOLERANCE = 0.011


def _row_key(row: tuple) -> tuple:
    """Sort key built from the non-float columns, so two rows that differ only in
    float noise still line up when the two result sets are paired."""
    return tuple(repr(v) for v in row if not isinstance(v, float))


def _rows_match(base: list, agg: list) -> bool:
    if len(base) != len(agg):
        return False
    for b, a in zip(sorted(base, key=_row_key), sorted(agg, key=_row_key)):
        if len(b) != len(a):
            return False
        for x, y in zip(b, a):
            if isinstance(x, float) and isinstance(y, float):
                if abs(x - y) > FLOAT_TOLERANCE:
                    return False
            elif x != y:
                return False
    return True


def verify_variants_match(duck_path: Path | None = None) -> dict:
    """Assert base and agg return IDENTICAL rows for every widget.

    Without this the benchmark is meaningless: the fastest way to make a
    pre-aggregate look good is to have it answer a smaller question. Compared as
    sorted lists of tuples, so column order and row order are both held to.
    """
    con = duckdb.connect(str(duck_path or duckdb_path()), read_only=True)
    out = {}
    try:
        for spec in QUERIES:
            base = con.execute(_sql(spec["name"], "base")).fetchall()
            agg = con.execute(_sql(spec["name"], "agg")).fetchall()
            same = _rows_match(base, agg)
            out[spec["name"]] = {"rows": len(base), "identical": same}
            if not same:
                b, a = set(map(repr, base)), set(map(repr, agg))
                out[spec["name"]]["only_in_base"] = sorted(b - a)[:5]
                out[spec["name"]]["only_in_agg"] = sorted(a - b)[:5]
    finally:
        con.close()
    bad = [k for k, v in out.items() if not v["identical"]]
    print(f"verify_variants_match: {out}")
    if bad:
        raise ValueError(f"base and agg variants disagree for {bad}: {out}")
    return out


def benchmark(duck_path: Path | None = None, dsn: str = PG_DSN,
              batch_id: str = "manual", reps: int = 5) -> dict:
    """Run every widget in both variants, `reps` times each, logging all."""
    con = duckdb.connect(str(duck_path or duckdb_path()), read_only=True)
    summary = {}
    try:
        for spec in QUERIES:
            for variant in ("base", "agg"):
                times = [run_query(con, dsn, batch_id, spec, variant)["duration_ms"]
                         for _ in range(reps)]
                summary[f"{spec['name']}_{variant}"] = round(sum(times) / len(times), 3)
            b = summary[f"{spec['name']}_base"]
            a = summary[f"{spec['name']}_agg"]
            summary[f"{spec['name']}_speedup"] = round(b / a, 2) if a else None
    finally:
        con.close()
    print(f"benchmark (mart=ier): {reps} reps each; avg ms = {summary}")
    return summary


def benchmark_partitioned(duck_path: Path | None = None, dsn: str = PG_DSN,
                          batch_id: str = "manual", reps: int = 5) -> dict:
    """Time the SAME single-month on-hand query twice: once against the indexed
    DuckDB fact (filtered to that month) and once against that month's Parquet
    partition. Both results are logged, whichever wins."""
    duck_path = duck_path or duckdb_path()
    con = duckdb.connect(str(duck_path), read_only=True)
    try:
        mdk = con.execute(
            'SELECT max("SnapshotDateKey") FROM ier."FactInventorySnapshot"').fetchone()[0]
        yr, mo = mdk // 10000, (mdk // 100) % 100

        base_sql = (
            'SELECT f."WarehouseKey", f."SnapshotDateKey", '
            '       sum(f."ClosingQuantityPacks") AS on_hand_packs, '
            '       round(sum(f."ValueAtCostUSD"), 2) AS value_at_cost_usd '
            'FROM ier."FactInventorySnapshot" f '
            f'WHERE f."SnapshotDateKey" BETWEEN {yr * 10000 + mo * 100 + 1} '
            f'                              AND {yr * 10000 + mo * 100 + 31} '
            'GROUP BY 1, 2 ORDER BY 1, 2')
        base_t = [_time_and_log(con, dsn, batch_id, QUERIES[0]["widget"],
                                "i1_on_hand_month_base", base_sql,
                                optimized=False)["duration_ms"]
                  for _ in range(reps)]

        # Point straight at the month's partition directory. Reading the
        # recursive glob and filtering instead would open every partition's
        # footer - that is a different (much slower) query, not a fair one.
        one = (_partitions_dir(duck_path) / f"Year={yr}" / f"Month={mo}"
               / "*.parquet").as_posix()
        part_sql = (
            'SELECT f."WarehouseKey", f."SnapshotDateKey", '
            '       sum(f."ClosingQuantityPacks") AS on_hand_packs, '
            '       round(sum(f."ValueAtCostUSD"), 2) AS value_at_cost_usd '
            f"FROM read_parquet('{one}', hive_partitioning = true) f "
            'GROUP BY 1, 2 ORDER BY 1, 2')
        part_t = [_time_and_log(con, dsn, batch_id, QUERIES[0]["widget"],
                                "i1_on_hand_month_partitioned", part_sql,
                                optimized=True)["duration_ms"]
                  for _ in range(reps)]
    finally:
        con.close()
    out = {"month": f"{yr}-{mo:02d}",
           "i1_on_hand_month_base": round(sum(base_t) / len(base_t), 3),
           "i1_on_hand_month_partitioned": round(sum(part_t) / len(part_t), 3)}
    out["parquet_vs_table"] = (round(out["i1_on_hand_month_partitioned"]
                                     / out["i1_on_hand_month_base"], 2)
                               if out["i1_on_hand_month_base"] else None)
    print(f"benchmark_partitioned ({out['month']}): "
          f"table={out['i1_on_hand_month_base']}ms "
          f"partition={out['i1_on_hand_month_partitioned']}ms "
          f"(parquet/table = {out['parquet_vs_table']}x)")
    return out


def run_widgets_once(duck_path: Path | None = None, dsn: str = PG_DSN,
                     batch_id: str = "manual") -> int:
    """Run each agg widget once, as a dashboard refresh would."""
    con = duckdb.connect(str(duck_path or duckdb_path()), read_only=True)
    try:
        for spec in QUERIES:
            run_query(con, dsn, batch_id, spec, variant="agg")
    finally:
        con.close()
    print(f"run_widgets_once: refreshed {len(QUERIES)} IER widgets")
    return len(QUERIES)


def run_injected_failure(duck_path: Path | None = None, dsn: str = PG_DSN,
                         batch_id: str = "manual") -> dict:
    """One deliberately broken query, so the error-rate panel is non-zero on demand."""
    con = duckdb.connect(str(duck_path or duckdb_path()), read_only=True)
    try:
        row = _time_and_log(
            con, dsn, batch_id, "Injected failure (test)", "i99_injected_error",
            'SELECT this_column_does_not_exist FROM ier."FactInventorySnapshot" LIMIT 1',
            optimized=False)
    finally:
        con.close()
    print(f"run_injected_failure: logged {row['status']}")
    return row


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "benchmark"
    if cmd == "verify":
        verify_variants_match()
    elif cmd == "benchmark":
        verify_variants_match()
        b = "manual_" + time.strftime("%Y%m%dT%H%M%S")
        benchmark(batch_id=b)
        benchmark_partitioned(batch_id=b)
    elif cmd == "fail":
        run_injected_failure(batch_id="manual_fail")
