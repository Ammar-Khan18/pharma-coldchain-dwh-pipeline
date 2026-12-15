"""
ai_storage_metrics  —  Milestone 5 storage census for the AI layer.

Writes meta.storage_snapshot rows tagged mart='ai':
    duckdb   every ai.* base table (row count), plus the whole DuckDB file size
    mart     every mart_ai.* base table (row count + pg_total_relation_size)
    parquet  the FactInventoryPosition360 monthly partitions (file count + MiB)
    <layer>  one '(schema total)' row per Postgres schema the pipeline owns
             (ods, meta, mart, mart_ier, mart_eet, mart_ai), so the unified
             observability dashboard can compare every layer on one panel.

Triggered by ai_master after ai_transform (conf {"period": ...}); no schedule
of its own. DuckDB is opened read-only, inside the duckdb_writer pool.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import psycopg2
from airflow.sdk import Connection, Variable, dag, get_current_context, task

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ida_dag_utils import default_args_m5, log_dag_run  # noqa: E402

DAG_ID = "ai_storage_metrics"
MART = "ai"
MiB = 1_048_576
# Postgres schema -> storage_snapshot.layer for its '(schema total)' row.
PG_SCHEMAS = {"ods": "ods", "meta": "meta", "mart": "mart", "mart_ier": "mart",
              "mart_eet": "mart", "mart_ai": "mart"}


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


@dag(dag_id=DAG_ID, start_date=datetime(2026, 12, 1), schedule=None,
     catchup=False, default_args=default_args_m5(),
     tags=["phase4", "ai", "observability"])
def ai_storage_metrics():

    @task(pool="duckdb_writer")
    def census() -> int:
        rows = []   # (layer, source_domain, table_name, row_count, size_mb)
        duck = _duck_path()
        con = duckdb.connect(str(duck), read_only=True)
        try:
            for (t,) in con.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema='ai' AND table_type='BASE TABLE' ORDER BY 1").fetchall():
                n = con.execute(f'SELECT count(*) FROM ai."{t}"').fetchone()[0]
                rows.append(("duckdb", "ai", t, n, None))
        finally:
            con.close()
        rows.append(("duckdb", "all", "(sdi_mart.duckdb file)", None,
                     duck.stat().st_size / MiB))

        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute("SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema='mart_ai' AND table_type='BASE TABLE' ORDER BY 1")
            for (t,) in cur.fetchall():
                cur.execute(f'SELECT count(*), pg_total_relation_size(\'mart_ai."{t}"\') '
                            f'FROM mart_ai."{t}"')
                n, size_b = cur.fetchone()
                rows.append(("mart", "ai", t, n, (size_b or 0) / MiB))

            cur.execute("""
                SELECT n.nspname, sum(c.reltuples)::bigint,
                       sum(pg_total_relation_size(c.oid))
                FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE c.relkind IN ('r', 'p') AND n.nspname = ANY(%s)
                GROUP BY 1 ORDER BY 1""", (list(PG_SCHEMAS),))
            for schema, est_rows, size_b in cur.fetchall():
                rows.append((PG_SCHEMAS[schema], schema, "(schema total)",
                             max(est_rows or 0, 0), (size_b or 0) / MiB))

        part = duck.parent / "partitions" / "ai"
        files = list(part.rglob("*.parquet")) if part.exists() else []
        rows.append(("parquet", "ai",
                      f"fact_inventory_position_360 ({len(files)} files)", None,
                      sum(f.stat().st_size for f in files) / MiB))

        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            for layer, src, tbl, cnt, size_mb in rows:
                cur.execute(
                    "INSERT INTO meta.storage_snapshot "
                    "(layer, source_domain, table_name, row_count, size_mb, mart) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (layer, src, tbl, cnt, size_mb, MART))
        for r in rows:
            size = f"{r[4]:.2f}" if r[4] is not None else "-"
            print(f"  {r[0]:<8} {r[1]:<9} {r[2]:<44} rows={r[3]} size_mb={size}")
        return len(rows)

    @task
    def finish(n: int) -> None:
        dag_run = get_current_context()["dag_run"]
        log_dag_run(DAG_ID, dag_run.run_id, "SUCCESS",
                    started_at=getattr(dag_run, "start_date", None),
                    ended_at=datetime.now(timezone.utc), mart=MART,
                    period=(dag_run.conf or {}).get("period"))
        print(f"finish: {n} storage_snapshot rows written")

    finish(census())


ai_storage_metrics()
