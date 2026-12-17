"""
storage_metrics.py  —  Phase 1 storage metrics (WBS 2.4.3).

Writes one meta.storage_snapshot row per table, so the "storage" dashboard can
show how big each layer is and how storage is shared across the source domains
(01 master / 05 sales / 06 hospital demand) over time.

What it records:
  * Postgres schemas ods, meta, mart — row count and size in MB
    (pg_total_relation_size) per table.
  * DuckDB schema sdi — row count per table, plus the DuckDB file size.
  * Date coverage (min date, max date, distinct year-months) for the fact tables
    and the ODS sales/demand tables.
  * A source_domain tag on every row (master / sales / hospital_demand /
    conformed / observability) for the storage-share-by-source view.

Standalone (Ubuntu/WSL, venv active):
    python ~/pipeline/ingestion/storage_metrics.py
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


def duckdb_path() -> Path:
    duck_dir = os.environ.get("DUCKDB_DIR", str(Path.home() / "pipeline" / "marts"))
    return Path(duck_dir) / "sdi_mart.duckdb"


def _domain_for(table: str) -> str:
    """Tag a table with the source domain it belongs to (Excel PascalCase model)."""
    t = table.lower()
    if "master" in t or t == "dimmedicine":
        return "master"
    if "hospital" in t or "demand" in t:          # FactHospitalDemand, DimHospital, agg_hospital_*
        return "hospital_demand"
    if "sales" in t or "pharmacy" in t or "channel" in t or "top_bottom" in t:
        return "sales"                             # FactPharmacySales, DimPharmacy, agg_channel_*, agg_top_bottom_*
    if t in ("dimdate", "dimlocation"):
        return "conformed"
    if t.startswith("seed_"):
        return "reference"
    if t == "rejected_rows" or t.endswith("_log") or t in ("pipeline_run", "storage_snapshot"):
        return "observability"
    return "other"


# Date-coverage queries keyed by (layer, table). Each returns (min_date, max_date, distinct_months).
def _coverage_pg(cur, schema: str, table: str):
    # ODS holds raw text, including deliberately-invalid dates from the generator's
    # bad rows, so cast with meta.try_to_date() (NULL on bad input) — never a raw ::date.
    if (schema, table) == ("ods", "pharmacy_sales"):
        cur.execute('SELECT min(meta.try_to_date("SalesDate")), max(meta.try_to_date("SalesDate")), '
                    'count(DISTINCT CASE WHEN meta.try_to_date("SalesDate") IS NOT NULL '
                    'THEN substr("SalesDate",1,7) END) FROM ods.pharmacy_sales')
    elif (schema, table) == ("ods", "hospital_demand"):
        cur.execute('SELECT min(meta.try_to_date("DemandMonth")), max(meta.try_to_date("DemandMonth")), '
                    'count(DISTINCT CASE WHEN meta.try_to_date("DemandMonth") IS NOT NULL '
                    'THEN substr("DemandMonth",1,7) END) FROM ods.hospital_demand')
    elif (schema, table) == ("mart", "FactPharmacySales"):
        cur.execute('SELECT min(d."FullDate"), max(d."FullDate"), count(DISTINCT d."Year"*100+d."Month") '
                    'FROM mart."FactPharmacySales" f JOIN mart."DimDate" d ON d."DateKey"=f."DateKey" '
                    'WHERE f."DateKey" <> -1')
    elif (schema, table) == ("mart", "FactHospitalDemand"):
        cur.execute('SELECT min(d."FullDate"), max(d."FullDate"), count(DISTINCT d."Year"*100+d."Month") '
                    'FROM mart."FactHospitalDemand" f JOIN mart."DimDate" d ON d."DateKey"=f."DateKey" '
                    'WHERE f."DateKey" <> -1')
    else:
        return (None, None, None)
    return cur.fetchone()


def _coverage_duck(con, table: str):
    if table == "FactPharmacySales":
        return con.execute(
            'SELECT min(d."FullDate"), max(d."FullDate"), count(DISTINCT d."Year"*100+d."Month") '
            'FROM sdi."FactPharmacySales" f JOIN sdi."DimDate" d ON d."DateKey"=f."DateKey" '
            'WHERE f."DateKey" <> -1').fetchone()
    if table == "FactHospitalDemand":
        return con.execute(
            'SELECT min(d."FullDate"), max(d."FullDate"), count(DISTINCT d."Year"*100+d."Month") '
            'FROM sdi."FactHospitalDemand" f JOIN sdi."DimDate" d ON d."DateKey"=f."DateKey" '
            'WHERE f."DateKey" <> -1').fetchone()
    return (None, None, None)


def snapshot(dsn: str = PG_DSN, duck_path: Path | None = None, batch_id: str | None = None) -> int:
    """Collect storage metrics and append them to meta.storage_snapshot. Returns rows written."""
    duck_path = duck_path or duckdb_path()
    rows = []   # (layer, source_domain, table_name, row_count, size_mb, min_date, max_date, distinct_months)

    # A safe text->date cast (returns NULL on bad input) so ODS date coverage
    # never crashes on the generator's deliberately-invalid bad-row dates.
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "CREATE OR REPLACE FUNCTION meta.try_to_date(txt text) RETURNS date "
            "LANGUAGE plpgsql IMMUTABLE AS $f$ BEGIN RETURN txt::date; "
            "EXCEPTION WHEN others THEN RETURN NULL; END; $f$;")

    # ---- Postgres schemas ods, meta, mart --------------------------------
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        for schema in ("ods", "meta", "mart"):
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema=%s AND table_type='BASE TABLE' ORDER BY table_name", (schema,))
            for (tbl,) in cur.fetchall():
                cur.execute(f'SELECT count(*) FROM {schema}."{tbl}"')
                n = cur.fetchone()[0]
                cur.execute("SELECT pg_total_relation_size(%s)", (f'{schema}."{tbl}"',))
                size_mb = round(cur.fetchone()[0] / 1_048_576, 2)
                mn, mx, dm = _coverage_pg(cur, schema, tbl)
                rows.append((schema, _domain_for(tbl), f"{schema}.{tbl}", n, size_mb, mn, mx, dm))

    # ---- DuckDB schema sdi ----------------------------------------------
    con = duckdb.connect(str(duck_path), read_only=True)
    try:
        sdi_tabs = [r[0] for r in con.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='sdi' ORDER BY table_name").fetchall()]
        for tbl in sdi_tabs:
            n = con.execute(f'SELECT count(*) FROM sdi."{tbl}"').fetchone()[0]
            mn, mx, dm = _coverage_duck(con, tbl)
            rows.append(("duckdb", _domain_for(tbl), f"sdi.{tbl}", n, None, mn, mx, dm))
    finally:
        con.close()
    # the DuckDB file size, as one summary row
    file_mb = round(os.path.getsize(duck_path) / 1_048_576, 2)
    rows.append(("duckdb", "duckdb_file", Path(duck_path).name, None, file_mb, None, None, None))

    # the Parquet partition folder size, as one summary row (query-layer optimisation)
    pdir = Path(duck_path).parent / "partitions"
    if pdir.exists():
        total = sum(f.stat().st_size for f in pdir.rglob("*") if f.is_file())
        rows.append(("duckdb", "partitions", "marts/partitions",
                     None, round(total / 1_048_576, 2), None, None, None))

    # ---- write ----------------------------------------------------------
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO meta.storage_snapshot "
            "(etl_batch_id, layer, source_domain, table_name, row_count, size_mb, "
            " min_date, max_date, distinct_year_months) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [(batch_id, *r) for r in rows],
        )
    print(f"storage_metrics: wrote {len(rows)} rows to meta.storage_snapshot")
    return len(rows)


if __name__ == "__main__":
    snapshot(batch_id="manual_" + __import__("time").strftime("%Y%m%dT%H%M%S"))
