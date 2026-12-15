"""
ida_dag_utils.py  —  shared observability helpers for every DAG in the project.

Observability only: nothing here changes business logic. The DAGs' own
start_run / finish tasks still behave exactly as before; these are safety nets
so what happened is always visible in Postgres, which is the only place Grafana
can read (Airflow's own metadata DB on this install is SQLite).

  pipeline_run_failure   on_failure_callback  -> meta.pipeline_run (FAILED)
  log_task_event(state)  callback factory     -> meta.task_event_log
  log_dag_run(...)       called by finish     -> meta.dag_run_log
  write_sla(...)         called by check_sla  -> meta.sla_log
  phase_for(dag_id)      the P1/P2/P3/P5 label for a dag_id
  log_test_results(...)  called by data_tests -> meta.test_result_log
  default_args_m5()      the shared retry / backoff / callback default_args

Milestone 5 added the last four, plus the P3_EET and P5_AI branches that
phase_for() was missing: the original mapped everything that was not ier to
P1_SDI, so every EET failure was filed under Phase 1.
"""


def default_args_m5(**overrides) -> dict:
    """The Milestone 5 retry policy (decision D8), defined once.

    Two retries with exponential backoff (1 min, then 2, capped at 10), a
    45-minute execution timeout, and the three callbacks that make every task
    attempt -- retries included -- visible in meta.task_event_log and every
    failure visible in meta.pipeline_run. Used by ai_master, ai_transform,
    ai_query and ai_storage_metrics.
    """
    from datetime import timedelta
    args = {
        "owner": "ida",
        "retries": 2,
        "retry_delay": timedelta(minutes=1),
        "retry_exponential_backoff": True,
        "max_retry_delay": timedelta(minutes=10),
        "execution_timeout": timedelta(minutes=45),
        "on_failure_callback": [pipeline_run_failure, log_task_event("FAILED")],
        "on_retry_callback": log_task_event("UP_FOR_RETRY"),
        "on_success_callback": log_task_event("SUCCESS"),
    }
    args.update(overrides)
    return args


def phase_for(dag_id) -> str:
    """The milestone label a dag_id belongs to.

    Milestone 5: ier_* was the only special case, so eet_* and ai_* were both
    being filed as P1_SDI in meta.pipeline_run.
    """
    d = str(dag_id or "")
    if d.startswith("ier"):
        return "P2_IER"
    if d.startswith("eet"):
        return "P3_EET"
    if d.startswith("ai"):
        return "P5_AI"
    return "P1_SDI"


def _pg_dsn() -> str:
    """The Postgres DSN from the ida_postgres Airflow connection.

    Credentials live in the connection, never in the repo.
    """
    from airflow.sdk import Connection
    c = Connection.get("ida_postgres")
    return (f"host={c.host} port={c.port or 5432} dbname={c.schema} "
            f"user={c.login} password={c.password}")


def _mart_for(dag_id) -> str:
    """'sdi' | 'ier' | 'eet' | 'ai', derived from the dag_id prefix."""
    d = str(dag_id or "")
    for m in ("ier", "eet", "ai", "sdi"):
        if d.startswith(m):
            return m
    return "sdi"


def _period_of(context) -> str | None:
    """The business period this run was asked for, if any ({"period": "2026-06"})."""
    dag_run = context.get("dag_run") if hasattr(context, "get") else None
    conf = getattr(dag_run, "conf", None) or {}
    p = conf.get("period")
    return str(p) if p else None


def log_task_event(state: str):
    """Build a callback that records one row per task attempt in
    meta.task_event_log.

    Used as on_success_callback / on_retry_callback / on_failure_callback in a
    DAG's default_args, so every task of every DAG lands in one table that
    Grafana can chart -- retries included, which Airflow's UI shows but no
    Postgres table did before Milestone 5.

    A callback must never raise: a failure to log must not turn a successful
    task into a failed one, nor mask the real exception on a failed one.
    """
    def _cb(context) -> None:
        try:
            ti = context.get("task_instance") or context.get("ti")
            dag_run = context.get("dag_run")
            dag_id = getattr(dag_run, "dag_id", None) or getattr(ti, "dag_id", "unknown")
            run_id = getattr(dag_run, "run_id", None) or getattr(ti, "run_id", None)
            start = getattr(ti, "start_date", None)
            end = getattr(ti, "end_date", None)
            dur = (end - start).total_seconds() if (start and end) else None
            exc = context.get("exception")
            notes = (f"{exc}"[:1000] if exc else None)
            import psycopg2
            with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO meta.task_event_log "
                    "(dag_id, task_id, run_id, try_number, state, started_at, "
                    " ended_at, duration_sec, pool, mart, period, notes) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (dag_id, getattr(ti, "task_id", "unknown"), run_id,
                     getattr(ti, "try_number", None), state, start, end, dur,
                     getattr(ti, "pool", None), _mart_for(dag_id),
                     _period_of(context), notes),
                )
        except Exception as e:
            print(f"[log_task_event:{state}] could not write task_event_log: {e}")
    return _cb


def log_dag_run(dag_id, run_id, state, started_at=None, ended_at=None,
                tasks_total=None, tasks_succeeded=None, tasks_failed=None,
                tasks_retried=None, mart=None, period=None) -> None:
    """One row per finished DAG run in meta.dag_run_log. Called by a finish task."""
    try:
        dur = ((ended_at - started_at).total_seconds()
               if (started_at and ended_at) else None)
        import psycopg2
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO meta.dag_run_log "
                "(dag_id, run_id, state, started_at, ended_at, duration_sec, "
                " tasks_total, tasks_succeeded, tasks_failed, tasks_retried, "
                " mart, period) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (dag_id, run_id) DO UPDATE SET "
                "state = EXCLUDED.state, ended_at = EXCLUDED.ended_at, "
                "duration_sec = EXCLUDED.duration_sec, "
                "tasks_succeeded = EXCLUDED.tasks_succeeded, "
                "tasks_failed = EXCLUDED.tasks_failed, "
                "tasks_retried = EXCLUDED.tasks_retried",
                (dag_id, run_id, state, started_at, ended_at, dur, tasks_total,
                 tasks_succeeded, tasks_failed, tasks_retried,
                 mart or _mart_for(dag_id), period),
            )
    except Exception as e:
        print(f"[log_dag_run] could not write dag_run_log: {e}")


def write_sla(rows) -> int:
    """Insert SLA check results into meta.sla_log.

    `rows` is an iterable of
    (scope, target, threshold_sec, actual_sec, breached, mart, period, notes).
    Returns how many rows were written. Raising here IS allowed -- check_sla is
    a real task, not a callback, and a silent SLA table is worse than a failure.
    """
    rows = list(rows)
    if not rows:
        return 0
    import psycopg2
    from psycopg2.extras import execute_values
    with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
        execute_values(
            cur,
            "INSERT INTO meta.sla_log "
            "(scope, target, threshold_sec, actual_sec, breached, mart, period, notes) "
            "VALUES %s",
            rows,
        )
    return len(rows)


def log_test_results(mart: str, etl_batch_id: str, rows) -> int:
    """Write one meta.test_result_log row per data test, so Grafana can show
    "tests pass % per mart" (Milestone 5). Until now every transform only
    printed its tests into the Airflow task log.

    `rows` is an iterable of (test_id, test_name, status, detail), where status
    is PASS / FAIL / INFO / WARN (a bool is accepted and mapped to PASS/FAIL).
    Creates the table on first use from sql/postgres/19_meta_test_results.sql.
    Observability only: it never raises, so it cannot fail a transform whose
    tests passed.
    """
    try:
        from pathlib import Path
        import psycopg2
        from psycopg2.extras import execute_values
        norm = []
        for test_id, name, status, detail in rows:
            if isinstance(status, bool):
                status = "PASS" if status else "FAIL"
            norm.append((etl_batch_id, mart, test_id, str(name), str(status).upper(),
                         None if detail is None else str(detail)[:2000]))
        if not norm:
            return 0
        ddl = (Path(__file__).resolve().parents[1] / "sql" / "postgres"
               / "19_meta_test_results.sql").read_text(encoding="utf-8")
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute(ddl)
            execute_values(
                cur,
                "INSERT INTO meta.test_result_log "
                "(etl_batch_id, mart, test_id, test_name, status, detail) VALUES %s",
                norm)
        return len(norm)
    except Exception as e:                                   # noqa: BLE001
        print(f"[log_test_results] could not write test_result_log: {e}")
        return 0


def pipeline_run_failure(context) -> None:
    """on_failure_callback for every sdi_* task. Writes/updates one FAILED
    meta.pipeline_run row for the failed DAG run and logs the error."""
    ti = context.get("task_instance") or context.get("ti")
    dag_run = context.get("dag_run")
    exc = context.get("exception")
    dag_id = getattr(dag_run, "dag_id", None) or getattr(ti, "dag_id", "unknown")
    run_id = getattr(dag_run, "run_id", None) or getattr(ti, "run_id", "unknown")
    task_id = getattr(ti, "task_id", "unknown")
    phase = phase_for(dag_id)
    etl_batch_id = f"fail_{dag_id}_{run_id}"[:250]
    notes = f"task '{task_id}' failed: {exc}"[:1000]
    print(f"[on_failure_callback] {dag_id} run={run_id}: {notes}")
    try:
        import psycopg2
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO meta.pipeline_run "
                "(etl_batch_id, dag_id, run_id, phase, refresh_label, started_at, "
                " finished_at, status, notes) "
                "VALUES (%s, %s, %s, %s, 'failure', now(), now(), 'FAILED', %s) "
                "ON CONFLICT (etl_batch_id) DO UPDATE SET "
                "finished_at = now(), status = 'FAILED', notes = EXCLUDED.notes",
                (etl_batch_id, dag_id, run_id, phase, notes),
            )
        print(f"[on_failure_callback] wrote FAILED pipeline_run row '{etl_batch_id}'")
    except Exception as e:                       # never let the callback itself raise
        print(f"[on_failure_callback] could not write pipeline_run: {e}")
