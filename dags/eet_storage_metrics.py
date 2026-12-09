"""
eet_storage_metrics  —  Phase 3 storage census for the EET layer.

Measures per-table row count + size for eet.* (DuckDB), mart_eet.* (Postgres)
and the 07 ODS table. Writes to meta.storage_snapshot with mart='eet'. Also
counts the Parquet partition footprint.
"""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg2
from airflow.sdk import Asset, Connection, Variable, dag, task

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "transform"))
import transform_lib as T  # noqa: E402

DAG_ID = "eet_storage_metrics"
EET_MART_ASSET = Asset(name="eet_mart_published", uri="eet://mart/phase3")

default_args = {"owner": "ida", "retries": 1,
                "retry_delay": timedelta(minutes=1),
                "execution_timeout": timedelta(minutes=10)}


def _pg_dsn() -> str:
    c = Connection.get("ida_postgres")
    return (f"host={c.host} port={c.port or 5432} dbname={c.schema} "
            f"user={c.login} password={c.password}")


def _duck_path() -> Path:
    try:
        d = Variable.get("DUCKDB_DIR")
    except Exception:
        d = None
    return Path(d or (Path.home() / "pipeline" / "marts")) / "sdi_mart.duckdb"


@dag(dag_id=DAG_ID, start_date=datetime(2026, 12, 1),
     schedule=[EET_MART_ASSET], catchup=False, default_args=default_args,
     tags=["phase3", "eet", "observability"])
def eet_storage_metrics():

    @task(pool="duckdb_writer")
    def census() -> int:
        """Collect row counts and sizes; write to meta.storage_snapshot."""
        rows = []
        con = T.open_duck(pg_dsn=_pg_dsn(), duck_path=_duck_path())
        try:
            # eet.* tables (DuckDB layer)
            for (t,) in con.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema='eet' AND table_type='BASE TABLE'").fetchall():
                n = con.execute(f'SELECT count(*) FROM eet."{t}"').fetchone()[0]
                rows.append(("duckdb", "eet", t, n, None))
        finally:
            con.close()

        # Postgres mart_eet.* + ods.iot_readings
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute("""
                SELECT table_name FROM information_schema.tables
                 WHERE table_schema='mart_eet' AND table_type='BASE TABLE'
            """)
            for (t,) in cur.fetchall():
                cur.execute(f'SELECT count(*) FROM mart_eet."{t}"')
                n = cur.fetchone()[0]
                cur.execute("SELECT pg_total_relation_size(%s)",
                            (f'mart_eet."{t}"',))
                size_b = cur.fetchone()[0] or 0
                rows.append(("mart", "eet", t, n, size_b / 1_048_576))

            cur.execute("SELECT count(*) FROM ods.iot_readings")
            n = cur.fetchone()[0]
            cur.execute("SELECT pg_total_relation_size('ods.iot_readings')")
            size_b = cur.fetchone()[0] or 0
            rows.append(("ods", "eet", "iot_readings", n, size_b / 1_048_576))

        # Parquet partitions
        part = _duck_path().parent / "partitions" / "eet"
        pq_bytes = sum(p.stat().st_size for p in part.rglob("*.parquet"))
        pq_files = sum(1 for _ in part.rglob("*.parquet"))
        rows.append(("parquet", "eet", f"fact_sensor_reading ({pq_files} files)",
                     None, pq_bytes / 1_048_576))

        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            for layer, src, tbl, cnt, size_mb in rows:
                cur.execute("""
                    INSERT INTO meta.storage_snapshot
                       (layer, source_domain, table_name, row_count, size_mb, mart)
                    VALUES (%s, %s, %s, %s, %s, 'eet')
                """, (layer, src, tbl, cnt, size_mb))
        for r in rows:
            print(f"  {r[0]:<8} {r[2]:<40} rows={r[3]} size_mb={r[4]}")
        return len(rows)

    census()


eet_storage_metrics()
