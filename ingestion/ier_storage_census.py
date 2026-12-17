"""
ier_storage_census.py  —  Phase 2 (IER) storage metrics.

The Phase-2 twin of storage_metrics.py.

NAMED `..._census`, NOT `ier_storage_metrics`, ON PURPOSE. The Airflow DAG that
runs it is `dags/ier_storage_metrics.py`, and Airflow imports a DAG file as a
top-level module under its own file name. A module called
`ier_storage_metrics` in `ingestion/` would therefore already be in
`sys.modules` as the DAG itself, and `import ier_storage_metrics` inside the DAG
would import the DAG - which is exactly the error this cost:
`AttributeError: module 'ier_storage_metrics' has no attribute 'snapshot'`.
Phase 1 avoided it by accident (`storage_metrics.py` vs `sdi_storage_metrics.py`). It appends one meta.storage_snapshot
row per IER table, tagged mart='ier' (migration
sql/postgres/11_query_storage_ier.sql), so the storage dashboard can show how
the second mart grows next to the first instead of on top of it.

It is a SEPARATE module rather than a parameter on storage_metrics.py on
purpose: Phase 1's census is a graded, working deliverable and the coverage
queries in it are hard-coded per table. Adding Phase 2's tables to it would mean
editing those, and a bug there would silently corrupt the Phase-1 storage chart.
Both modules write to the same table with the same column list; `mart` is what
tells them apart.

What it records:
  * ods.manufacturing / manufacturer_delivery / warehouse  — rows, MB, and the
    date span of the source's own date column (cast safely: the ODS is all TEXT
    and holds the generator's deliberately-invalid rows).
  * Postgres schema mart_ier — rows + MB per published table.
  * DuckDB schema ier — rows per table, plus date coverage for the four facts.
  * The Parquet partition tree for FactInventorySnapshot, as its own 'parquet'
    layer row, so the Parquet-vs-DuckDB footprint comparison in the report has a
    measured number behind it rather than an estimate.
  * A source_domain tag per row (manufacturing / delivery / warehouse /
    conformed / query_layer / observability) for the storage-share-by-source
    view.

Standalone (Ubuntu/WSL, venv active):
    python ~/pipeline/ingestion/ier_storage_census.py
"""
import os
import sys
from pathlib import Path

import duckdb
import psycopg2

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


def duckdb_path() -> Path:
    duck_dir = os.environ.get("DUCKDB_DIR", str(Path.home() / "pipeline" / "marts"))
    return Path(duck_dir) / "sdi_mart.duckdb"


def _domain_for(table: str) -> str:
    """Tag a table with the Phase-2 source domain it belongs to."""
    t = table.lower()
    if t.startswith("agg_"):
        return "query_layer"
    # Delivery is tested FIRST: the ODS table is called manufacturer_delivery, so a
    # "manufactur" test would claim it and 03's rows would be reported under 02.
    # (The first census did exactly that - ods.manufacturing came out at 1,560 rows.)
    if (t in ("manufacturer_delivery",) or "shipment" in t or "delivery" in t
            or t in ("dimcarrier", "dimdeliverystatus")):
        return "delivery"               # 03_manufacturer_delivery_data
    if "manufactur" in t or t in ("dimplant", "dimbatch", "dimmfgstatus"):
        return "manufacturing"          # 02_manufacturing_data
    if ("inventory" in t or "warehouse" in t
            or t in ("dimstoragezone", "diminventorystatus")):
        return "warehouse"              # 04_warehouse_data
    if t in ("dimdate", "dimlocation", "dimmedicine"):
        return "conformed"              # owned by Phase 1, copied in
    if t == "rejected_rows" or t.endswith("_log") or t in ("pipeline_run", "storage_snapshot"):
        return "observability"
    return "other"


# The ODS date column to measure coverage on, per Phase-2 source table.
ODS_DATE_COL = {
    "manufacturing": "BatchReleaseDate",
    "manufacturer_delivery": "DispatchDate",
    "warehouse": "SnapshotDate",
}

# The date role each IER fact is measured along.
FACT_DATE_KEY = {
    "FactManufacturingBatch": "BatchReleaseDateKey",
    "FactShipmentLine": "DispatchDateKey",
    "FactInventoryReceipt": "ReceiptDateKey",
    "FactInventorySnapshot": "SnapshotDateKey",
}


def _coverage_pg(cur, schema: str, table: str):
    """(min_date, max_date, distinct_year_months) for a Postgres table, or NULLs."""
    if schema == "ods" and table in ODS_DATE_COL:
        col = ODS_DATE_COL[table]
        # meta.try_to_date() returns NULL on bad input: the ODS is TEXT and holds
        # the generator's deliberately-invalid dates, so a raw ::date would crash.
        cur.execute(
            f'SELECT min(meta.try_to_date("{col}")), max(meta.try_to_date("{col}")), '
            f'count(DISTINCT CASE WHEN meta.try_to_date("{col}") IS NOT NULL '
            f'THEN substr("{col}", 1, 7) END) FROM {schema}.{table}')
        return cur.fetchone()
    if schema == "mart_ier" and table in FACT_DATE_KEY:
        key = FACT_DATE_KEY[table]
        cur.execute(
            f'SELECT min(d."FullDate"), max(d."FullDate"), '
            f'count(DISTINCT d."Year" * 100 + d."Month") '
            f'FROM {schema}."{table}" f JOIN {schema}."DimDate" d '
            f'ON d."DateKey" = f."{key}" WHERE f."{key}" <> -1')
        return cur.fetchone()
    return (None, None, None)


def _coverage_duck(con, table: str):
    if table in FACT_DATE_KEY:
        key = FACT_DATE_KEY[table]
        return con.execute(
            f'SELECT min(d."FullDate"), max(d."FullDate"), '
            f'count(DISTINCT d."Year" * 100 + d."Month") '
            f'FROM ier."{table}" f JOIN ier."DimDate" d '
            f'ON d."DateKey" = f."{key}" WHERE f."{key}" <> -1').fetchone()
    return (None, None, None)


def snapshot(dsn: str = PG_DSN, duck_path: Path | None = None,
             batch_id: str | None = None) -> int:
    """Collect the IER storage metrics and append them to meta.storage_snapshot.
    Returns rows written."""
    duck_path = duck_path or duckdb_path()
    rows = []   # (layer, source_domain, table_name, row_count, size_mb, min, max, months)

    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        # the same safe text->date cast Phase 1 installs; idempotent
        cur.execute(
            "CREATE OR REPLACE FUNCTION meta.try_to_date(txt text) RETURNS date "
            "LANGUAGE plpgsql IMMUTABLE AS $f$ BEGIN RETURN txt::date; "
            "EXCEPTION WHEN others THEN RETURN NULL; END; $f$;")

    # ---- Postgres: the three Phase-2 ODS tables, and mart_ier -------------
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        for tbl in ODS_DATE_COL:
            cur.execute("SELECT count(*) FROM information_schema.tables "
                        "WHERE table_schema='ods' AND table_name=%s", (tbl,))
            if cur.fetchone()[0] == 0:
                continue
            cur.execute(f"SELECT count(*) FROM ods.{tbl}")
            n = cur.fetchone()[0]
            cur.execute("SELECT pg_total_relation_size(%s)", (f"ods.{tbl}",))
            size_mb = round(cur.fetchone()[0] / 1_048_576, 2)
            mn, mx, dm = _coverage_pg(cur, "ods", tbl)
            rows.append(("ods", _domain_for(tbl), f"ods.{tbl}", n, size_mb, mn, mx, dm))

        cur.execute("SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema='mart_ier' AND table_type='BASE TABLE' "
                    "ORDER BY table_name")
        for (tbl,) in cur.fetchall():
            cur.execute(f'SELECT count(*) FROM mart_ier."{tbl}"')
            n = cur.fetchone()[0]
            cur.execute("SELECT pg_total_relation_size(%s)", (f'mart_ier."{tbl}"',))
            size_mb = round(cur.fetchone()[0] / 1_048_576, 2)
            mn, mx, dm = _coverage_pg(cur, "mart_ier", tbl)
            rows.append(("mart", _domain_for(tbl), f"mart_ier.{tbl}", n, size_mb, mn, mx, dm))

    # ---- DuckDB schema ier ----------------------------------------------
    con = duckdb.connect(str(duck_path), read_only=True)
    try:
        tabs = [r[0] for r in con.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='ier' ORDER BY table_name").fetchall()]
        for tbl in tabs:
            n = con.execute(f'SELECT count(*) FROM ier."{tbl}"').fetchone()[0]
            mn, mx, dm = _coverage_duck(con, tbl)
            rows.append(("duckdb", _domain_for(tbl), f"ier.{tbl}", n, None, mn, mx, dm))
    finally:
        con.close()

    # ---- the Parquet partitions, as their own layer ----------------------
    pdir = Path(duck_path).parent / "partitions" / "ier"
    if pdir.exists():
        files = [f for f in pdir.rglob("*") if f.is_file()]
        total = sum(f.stat().st_size for f in files)
        rows.append(("parquet", "warehouse", "marts/partitions/ier",
                     len(files), round(total / 1_048_576, 2), None, None, None))

    # ---- write ----------------------------------------------------------
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO meta.storage_snapshot "
            "(etl_batch_id, mart, layer, source_domain, table_name, row_count, size_mb, "
            " min_date, max_date, distinct_year_months) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [(batch_id, MART, *r) for r in rows],
        )
    print(f"ier_storage_census: wrote {len(rows)} rows to meta.storage_snapshot "
          f"(mart='{MART}')")
    return len(rows)


if __name__ == "__main__":
    snapshot(batch_id="manual_" + __import__("time").strftime("%Y%m%dT%H%M%S"))
