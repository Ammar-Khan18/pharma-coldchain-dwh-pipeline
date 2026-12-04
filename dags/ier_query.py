"""
ier_query  —  Phase 2 (IER) query-layer benchmark DAG.

The Phase-2 twin of sdi_query. ier_transform already builds the aggregates and
the Parquet partitions (they are part of the mart, not of the benchmark), so
this DAG's job is narrower and more honest: prove the optimized queries return
THE SAME ANSWER as the base ones, then measure how much faster they are, and log
every execution to meta.query_log tagged mart='ier'.

Flow:
    start_run -> verify_variants_match -> benchmark -> benchmark_partitioned
              -> simulate_dashboard_refresh -> inject_error_test -> finish_*

    start_run                  apply the meta migration (mart column); open a
                               pipeline_run row.
    verify_variants_match      base vs agg, row for row, for all four widgets.
                               Fails the run if they disagree - a benchmark
                               between two different questions is worthless.
    benchmark                  4 widgets x {base, agg} x 5 reps, each logged.
    benchmark_partitioned      one month of on-hand: indexed DuckDB table vs that
                               month's Parquet partition. Both logged, whichever
                               wins (in Phase 1 Parquet lost by ~3.5x on DrvFS).
    simulate_dashboard_refresh the four agg widgets once, as Power BI would.
    inject_error_test          optional, with conf {"inject_error": true}.

All DuckDB access here is READ-ONLY, but the tasks still take the
`duckdb_writer` pool slot (decision D9): a read-only DuckDB connection cannot be
opened while another process holds the write lock on the file, so queueing is
the difference between a benchmark and a flaky DAG.

Automation: scheduled on the Asset ier_transform produces. retries=2.
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg2
from airflow.sdk import Asset, Connection, Variable, dag, get_current_context, task

REPO_ROOT = Path(__file__).resolve().parents[1]
p = str(REPO_ROOT / "query")
if p not in sys.path:
    sys.path.insert(0, p)

import ier_query_runner as QR   # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))   # dags dir, for ida_dag_utils
from ida_dag_utils import pipeline_run_failure  # noqa: E402

DAG_ID = "ier_query"
PHASE = "P2_IER"
MART = "ier"
POOL = "duckdb_writer"
BENCHMARK_REPS = 5
IER_MART_ASSET = Asset(name="ier_mart_published", uri="ier://mart/phase2")
MIGRATION_SQL = REPO_ROOT / "sql" / "postgres" / "11_query_storage_ier.sql"

default_args = {"owner": "ida", "retries": 2, "retry_delay": timedelta(minutes=1),
                "on_failure_callback": pipeline_run_failure,
                "execution_timeout": timedelta(minutes=45)}   # the base variants are slow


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


@dag(
    dag_id=DAG_ID,
    start_date=datetime(2026, 12, 1),
    schedule=[IER_MART_ASSET],
    catchup=False,
    default_args=default_args,
    tags=["phase2", "ier", "query", "benchmark"],
)
def ier_query():

    @task
    def start_run() -> str:
        ctx = get_current_context()
        dag_run = ctx["dag_run"]
        etl_batch_id = "ieq_" + datetime.now().strftime("%Y%m%dT%H%M%S")
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute(MIGRATION_SQL.read_text(encoding="utf-8"))   # idempotent
            cur.execute(
                "INSERT INTO meta.pipeline_run "
                "(etl_batch_id, dag_id, run_id, phase, refresh_label, started_at, status) "
                "VALUES (%s, %s, %s, %s, 'query', %s, 'RUNNING')",
                (etl_batch_id, DAG_ID, dag_run.run_id, PHASE, datetime.now(timezone.utc)),
            )
        print(f"start_run: etl_batch_id={etl_batch_id}")
        return etl_batch_id

    @task(pool=POOL)
    def verify_variants_match(etl_batch_id: str) -> dict:
        return QR.verify_variants_match(_duck_path())

    @task(pool=POOL)
    def benchmark(etl_batch_id: str) -> dict:
        return QR.benchmark(_duck_path(), _pg_dsn(), etl_batch_id, reps=BENCHMARK_REPS)

    @task(pool=POOL)
    def benchmark_partitioned(etl_batch_id: str) -> dict:
        return QR.benchmark_partitioned(_duck_path(), _pg_dsn(), etl_batch_id,
                                        reps=BENCHMARK_REPS)

    @task(pool=POOL)
    def simulate_dashboard_refresh(etl_batch_id: str) -> int:
        return QR.run_widgets_once(_duck_path(), _pg_dsn(), etl_batch_id)

    @task(pool=POOL)
    def inject_error_test(etl_batch_id: str) -> str:
        """Optional: only runs the failing query when triggered with
        conf {"inject_error": true}; otherwise a no-op."""
        ctx = get_current_context()
        if (ctx["dag_run"].conf or {}).get("inject_error"):
            QR.run_injected_failure(_duck_path(), _pg_dsn(), etl_batch_id)
            return "injected"
        print('inject_error_test: skipped (pass conf {"inject_error": true} to enable)')
        return "skipped"

    def _close_run(etl_batch_id: str, status: str, notes: str) -> None:
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE meta.pipeline_run SET finished_at = %s, status = %s, notes = %s "
                "WHERE etl_batch_id = %s",
                (datetime.now(timezone.utc), status, notes, etl_batch_id))
        print(f"finish: {status} ({notes})")

    @task(trigger_rule="all_success")
    def finish_success(etl_batch_id: str) -> None:
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute("SELECT count(*), count(*) FILTER (WHERE status='FAILED') "
                        "FROM meta.query_log WHERE etl_batch_id=%s AND mart=%s",
                        (etl_batch_id, MART))
            total, failed = cur.fetchone()
        _close_run(etl_batch_id, "SUCCESS", f"query_log rows={total}, failed={failed}")

    @task(trigger_rule="one_failed")
    def finish_failed(etl_batch_id: str) -> None:
        _close_run(etl_batch_id, "FAILED", "IER query layer failed; see task logs")

    b = start_run()
    v = verify_variants_match(b)
    bench = benchmark(b)
    benchp = benchmark_partitioned(b)
    sim = simulate_dashboard_refresh(b)
    inj = inject_error_test(b)
    ok = finish_success(b)
    bad = finish_failed(b)

    b >> v >> bench >> benchp >> sim >> inj >> ok
    [v, bench, benchp, sim, inj] >> bad


ier_query()
