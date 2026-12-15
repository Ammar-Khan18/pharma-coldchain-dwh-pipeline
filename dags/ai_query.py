"""
ai_query  —  Milestone 5 (AI) query-layer benchmark DAG.

ai_transform builds the aggregates and the Parquet partitions; this DAG proves
the answers are right, shows how wrong the naive multi-fact join is, and times
all three variants (decision D10, workbook sheet Query.Layer).

Flow:
    start_run -> verify_variants_match -> fanout_report -> cross_mart_check
              -> benchmark -> benchmark_partitioned -> simulate_dashboard_refresh
              -> inject_error_test -> finish_success | finish_failed

    verify_variants_match      drill_across == agg, row for row, 5 questions
                               (0.011 float tolerance). Fails the run otherwise.
    fanout_report              naive total vs correct total per question; logged
                               to meta.test_result_log as INFO (AI-Q-FANOUT-qN).
    cross_mart_check           drill-across sales / on-hand / readings == the
                               sdi / ier / eet totals for the same period.
    benchmark                  5 questions x {naive, drill_across, agg}; one
                               warm-up + 3 timed runs, median logged with
                               mart='ai' and the variant column.
    benchmark_partitioned      one month of FactInventoryPosition360: table vs
                               its Parquet partition, both logged.
    simulate_dashboard_refresh the five agg queries once, as Power BI would.
    inject_error_test          only with conf {"inject_error": true}.

Triggered by ai_master after ai_transform succeeds (conf {"period": ...}); no
schedule of its own, so one AI refresh produces exactly one benchmark. All
DuckDB access is read-only but still takes the duckdb_writer pool slot: a
read-only connection cannot open while another process holds the write lock.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

import psycopg2
from airflow.sdk import Connection, Variable, dag, get_current_context, task

REPO_ROOT = Path(__file__).resolve().parents[1]
p = str(REPO_ROOT / "query")
if p not in sys.path:
    sys.path.insert(0, p)
import ai_query_runner as QR   # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ida_dag_utils import default_args_m5, log_dag_run, log_test_results  # noqa: E402

DAG_ID = "ai_query"
PHASE = "P5_AI"
MART = "ai"
POOL = "duckdb_writer"
TIMED_REPS = 3
MIGRATION_SQL = REPO_ROOT / "sql" / "postgres" / "18_meta_ai.sql"   # variant column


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
    schedule=None,
    catchup=False,
    default_args=default_args_m5(),
    tags=["phase4", "ai", "query", "benchmark"],
)
def ai_query():

    @task
    def start_run() -> str:
        dag_run = get_current_context()["dag_run"]
        period = (dag_run.conf or {}).get("period")
        etl_batch_id = "aiq_" + datetime.now().strftime("%Y%m%dT%H%M%S")
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute(MIGRATION_SQL.read_text(encoding="utf-8"))   # idempotent
            cur.execute(
                "INSERT INTO meta.pipeline_run "
                "(etl_batch_id, dag_id, run_id, phase, refresh_label, started_at, status) "
                "VALUES (%s, %s, %s, %s, %s, %s, 'RUNNING')",
                (etl_batch_id, DAG_ID, dag_run.run_id, PHASE,
                 f"query_{period}" if period else "query", datetime.now(timezone.utc)))
        print(f"start_run: etl_batch_id={etl_batch_id} period={period}")
        return etl_batch_id

    @task(pool=POOL)
    def verify_variants_match(etl_batch_id: str) -> dict:
        out = QR.verify_variants_match(_duck_path())
        log_test_results(MART, etl_batch_id, [
            (f"AI-Q-MATCH-{k}", "drill_across == agg", True, f"rows={v['rows']}")
            for k, v in out.items()])
        return out

    @task(pool=POOL)
    def fanout_report(etl_batch_id: str) -> dict:
        out = QR.fanout_report(_duck_path())
        log_test_results(MART, etl_batch_id, [
            (f"AI-Q-FANOUT-{k}", "naive multi-fact join fan-out (expected)", "INFO",
             f"{v['measure']}: naive={v['naive_total']:,.0f} correct={v['correct_total']:,.0f} "
             f"error={v['error_pct']}% ({v['inflation_x']}x)")
            for k, v in out.items()])
        return out

    @task(pool=POOL)
    def cross_mart_check(etl_batch_id: str) -> dict:
        try:
            out = QR.cross_mart_check(_duck_path())
        except ValueError as exc:
            log_test_results(MART, etl_batch_id,
                             [("AI-Q-CROSS", "drill-across == source marts", False, str(exc)[:500])])
            raise
        log_test_results(MART, etl_batch_id, [
            (f"AI-Q-CROSS-{k}", "drill-across == source mart", v["equal"],
             f"drill_across={v['drill_across']:,.0f} source={v['source_mart']:,.0f}")
            for k, v in out.items() if k != "_period"])
        return out

    @task(pool=POOL)
    def benchmark(etl_batch_id: str) -> dict:
        return QR.benchmark(_duck_path(), _pg_dsn(), etl_batch_id, timed_reps=TIMED_REPS)

    @task(pool=POOL)
    def benchmark_partitioned(etl_batch_id: str) -> dict:
        return QR.benchmark_partitioned(_duck_path(), _pg_dsn(), etl_batch_id,
                                        timed_reps=TIMED_REPS)

    @task(pool=POOL)
    def simulate_dashboard_refresh(etl_batch_id: str) -> int:
        return QR.run_widgets_once(_duck_path(), _pg_dsn(), etl_batch_id)

    @task(pool=POOL)
    def inject_error_test(etl_batch_id: str) -> str:
        if (get_current_context()["dag_run"].conf or {}).get("inject_error"):
            QR.run_injected_failure(_duck_path(), _pg_dsn(), etl_batch_id)
            return "injected"
        print('inject_error_test: skipped (pass conf {"inject_error": true} to enable)')
        return "skipped"

    def _close_run(etl_batch_id: str, status: str, notes: str) -> None:
        dag_run = get_current_context()["dag_run"]
        now = datetime.now(timezone.utc)
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE meta.pipeline_run SET finished_at = %s, status = %s, notes = %s "
                "WHERE etl_batch_id = %s", (now, status, notes, etl_batch_id))
        log_dag_run(DAG_ID, dag_run.run_id, status,
                    started_at=getattr(dag_run, "start_date", None), ended_at=now,
                    mart=MART, period=(dag_run.conf or {}).get("period"))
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
        _close_run(etl_batch_id, "FAILED", "AI query layer failed; see task logs")

    b = start_run()
    steps = [verify_variants_match(b), fanout_report(b), cross_mart_check(b),
             benchmark(b), benchmark_partitioned(b), simulate_dashboard_refresh(b),
             inject_error_test(b)]
    ok, bad = finish_success(b), finish_failed(b)
    b >> steps[0]
    for up, down in zip(steps, steps[1:]):
        up >> down
    steps[-1] >> ok
    steps >> bad


ai_query()
