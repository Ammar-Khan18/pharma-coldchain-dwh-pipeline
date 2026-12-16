"""
ai_master  —  Milestone 5: the master orchestrated workflow (decision D8).

One trigger drives a whole AI refresh end to end:

    validate_conf                 refuses to run without a period
      -> run_ai_generate          the 7-thread generator, period mode
      -> [wait_sdi, wait_ier, wait_eet]   period-aware, reschedule-mode sensors
      -> join                     trigger_rule="none_failed_min_one_success"
      -> run_ai_transform         waits for completion
      -> [run_ai_query, run_ai_storage_metrics]
      -> check_sla
      -> finish                   meta.dag_run_log + meta.pipeline_run

    airflow dags trigger ai_master --conf '{"period":"2026-06",
        "scenarios":["demand_spike","shipment_delay"],"bad_rows":5}'

See docs/ai_master_dag.mmd for the picture.

WHY THESE SENSORS AND NOT THE OBVIOUS ONES
  * Not AssetAll / asset scheduling. An Airflow Asset event carries no
    business period, so an event from the WRONG month satisfies the
    condition and ai_transform integrates a month that is not there yet.
    These sensors tie the period in through the generated FILE NAMES in
    meta.batch_log (sdi, ier) and the published readings (eet), then require
    a <mart>_transform SUCCESS that started after that data was loaded --
    see _sensor() for the exact rules.
  * Not a deferrable ExternalTaskSensor. It needs the triggerer, and more
    importantly it matches on logical_date, which again is not the period.
  * mode="reschedule", not "poke". Poke mode holds its worker slot for the
    whole wait. ai_transform needs the duckdb_writer pool, which has exactly
    one slot, so a poking sensor can deadlock the very thing it waits for.

BRANCH-JOINS
  Milestone 4's eet_refresh advertised a skip flag that silently did nothing,
  because a bare branch with two downstreams simply skips the one not chosen
  and the join never fires. The fixed pattern is used throughout here:
  path >> [a, b] and [a, b] >> next with
  trigger_rule="none_failed_min_one_success".

SLA -- TWO MECHANISMS, DELIBERATELY
  1. DeadlineAlert on the DAG (Airflow 3.3.2 does support it; verified in
     Phase 0). It fires through the triggerer, which the start routine now
     starts.
  2. The check_sla task, which reads config/ai_sla.yaml and writes
     meta.sla_log. It works whether or not a triggerer is running, and
     meta.sla_log is what Grafana can actually read -- Airflow's own metadata
     DB here is SQLite.
  Airflow's `sla=` and `sla_miss_callback=` are NOT used: the signature still
  accepts them, but Airflow's own source marks them "DEPRECATED - The SLA
  feature is removed in Airflow 3.0".
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

import yaml
from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator
from airflow.sdk import Param, dag, get_current_context, task

REPO_ROOT = Path(__file__).resolve().parents[1]
for sub in ("generator", "dags"):
    if str(REPO_ROOT / sub) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT / sub))

import ai_generate as AIGEN                      # noqa: E402
from ida_dag_utils import (                      # noqa: E402
    default_args_m5, log_dag_run, write_sla,
)

DAG_ID = "ai_master"
SLA_FILE = REPO_ROOT / "config" / "ai_sla.yaml"

# Shared default_args, extending what every other DAG in the project already
# carries. The three callbacks are what populate meta.task_event_log, so
# retries become visible in Postgres and not just in the Airflow UI.
default_args = default_args_m5()   # shared retry/backoff/callbacks, dags/ida_dag_utils.py


def _sla_cfg() -> dict:
    if SLA_FILE.exists():
        with open(SLA_FILE, encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    return {}


def _deadline():
    """The DeadlineAlert for this DAG, or None if this Airflow cannot do it.

    Phase 0 confirmed airflow.sdk.definitions.deadline exports DeadlineAlert,
    DeadlineReference and AsyncCallback on 3.3.2, and that DAG.__init__ takes a
    `deadline`. It is still guarded: the DAG must keep parsing on an Airflow
    that drops or renames any of them, because a DAG that fails to import is
    invisible, which is worse than a missing alert.
    """
    try:
        from airflow.sdk.definitions.deadline import (
            AsyncCallback, DeadlineAlert, DeadlineReference,
        )
    except Exception as e:                                  # noqa: BLE001
        print(f"[ai_master] DeadlineAlert unavailable ({e}); "
              f"check_sla is the only SLA mechanism this run")
        return None
    secs = (_sla_cfg().get("dag", {}).get(DAG_ID, {}) or {}).get(
        "deadline_alert_sec", 1200)
    return DeadlineAlert(
        reference=DeadlineReference.DAGRUN_QUEUED_AT,
        interval=timedelta(seconds=int(secs)),
        callback=AsyncCallback(sla_breach_callback),
    )


async def sla_breach_callback(*args, **kwargs) -> None:
    """Called by the triggerer when the DAG blows its deadline. Writes one
    meta.sla_log row so the miss is in Postgres, where Grafana can see it.

    It MUST be `async def`: AsyncCallback.verify_callable() rejects a plain
    function with "Provided callback ... is not awaitable." The psycopg2 write
    is blocking, so it goes through asyncio.to_thread rather than stalling the
    triggerer's event loop.
    """
    import asyncio
    secs = (_sla_cfg().get("dag", {}).get(DAG_ID, {}) or {}).get(
        "deadline_alert_sec", 1200)
    try:
        await asyncio.to_thread(
            write_sla,
            [("dag", DAG_ID, float(secs), None, True, "ai", None,
              "DeadlineAlert fired (DAGRUN_QUEUED_AT + interval)")])
        print(f"[ai_master] SLA breach recorded: deadline {secs}s exceeded")
    except Exception as e:                                  # noqa: BLE001
        print(f"[ai_master] could not record SLA breach: {e}")


@dag(
    dag_id=DAG_ID,
    start_date=datetime(2026, 12, 1),
    schedule=None,
    catchup=False,
    default_args=default_args,
    deadline=_deadline(),
    params={
        "period": Param("", type="string",
                        description="Business month to refresh, YYYY-MM. REQUIRED."),
        "scenarios": Param([], type="array",
                           description="Any of: " + ", ".join(sorted(AIGEN.SCENARIOS))),
        "bad_rows": Param(5, type="integer", minimum=0,
                          description="Deliberately invalid rows, spread over the files"),
        "seconds_per_day": Param(0.5, type="number",
                                 description="Wall seconds per simulated business day"),
        "stream_seconds": Param(60, type="integer", minimum=1),
        "excursions": Param(3, type="integer", minimum=0),
        "sensor_timeout_min": Param(30, type="integer", minimum=1),
        # Rehearsal switches, both OFF by default. They exist so the retry and
        # SLA panels in Grafana show real rows from a real run, without
        # editing config/ai_sla.yaml or the code for the rehearsal.
        "simulate_transient_failure": Param(
            False, type="boolean",
            description="Fail validate_conf on its FIRST try only, so the "
                        "retry policy (default_args_m5) is exercised and "
                        "meta.task_event_log gets a real UP_FOR_RETRY row"),
        "sla_breach_rehearsal": Param(
            False, type="boolean",
            description="Apply config/ai_sla.yaml's rehearsal_breach override "
                        "for this run only (same as enabled: true there)"),
    },
    tags=["phase4", "ai", "master", "orchestration"],
)
def ai_master():

    # -----------------------------------------------------------------
    @task
    def validate_conf() -> dict:
        """Refuse to run without a period, and refuse an unknown scenario.

        A master DAG that defaults its period silently refreshes the wrong
        month, which is far harder to notice than a failed first task.
        """
        ctx = get_current_context()
        p = ctx["params"]
        if p.get("simulate_transient_failure") and ctx["ti"].try_number <= 1:
            # A deliberate, clearly labelled transient failure: the retry
            # that follows succeeds, which is exactly what the retry panel
            # and meta.task_event_log are meant to show.
            raise RuntimeError(
                "simulate_transient_failure: deliberate first-try failure "
                "(rehearsal); the retry will succeed")
        period = str(p.get("period") or "").strip()
        if not period:
            raise ValueError(
                "ai_master needs a period: "
                "--conf '{\"period\": \"2026-06\"}'. It will not guess one.")
        try:
            y, m = (int(x) for x in period.split("-"))
            if not (2023 <= y <= 2030 and 1 <= m <= 12):
                raise ValueError
        except Exception:
            raise ValueError(f"period {period!r} is not a valid YYYY-MM month")
        scen = list(p.get("scenarios") or [])
        AIGEN._check_scenarios(scen)               # raises on an unknown name
        cfg = {"period": period, "scenarios": scen,
               "bad_rows": int(p["bad_rows"]),
               "seconds_per_day": float(p["seconds_per_day"]),
               "stream_seconds": int(p["stream_seconds"]),
               "excursions": int(p["excursions"]),
               "sensor_timeout_min": int(p["sensor_timeout_min"])}
        print(f"validate_conf: {cfg}")
        return cfg

    # -----------------------------------------------------------------
    # retries=0, deliberately (problem M31). The generator is not idempotent:
    # a try that dies AFTER writing its files (a WSL crash did exactly this in
    # the first rehearsal) leaves them in the landing zone, the file watcher
    # ingests them, and a retry would write and ingest the period a second
    # time. A failed generation needs a person, not a silent second load.
    @task(retries=0)
    def run_ai_generate(cfg: dict) -> dict:
        """The seven-thread generator, period mode. Writes to the real landing
        zone and stream folder, then the done-markers."""
        g = AIGEN.AiGenerator(
            cfg["period"], bad_rows=cfg["bad_rows"], scenarios=cfg["scenarios"],
            seconds_per_day=cfg["seconds_per_day"],
            stream_seconds=cfg["stream_seconds"], excursions=cfg["excursions"],
            run_id="aimaster_" + datetime.now().strftime("%Y%m%dT%H%M%S"))
        from datetime import timezone
        gen_started = datetime.now(timezone.utc)
        results = g.run_period()
        gen_finished = datetime.now(timezone.utc)
        failed = {t: r.error for t, r in results.items() if r.error}
        if failed:
            raise RuntimeError(f"generator threads failed: {failed}")
        summary = {t: r.rows_generated for t, r in sorted(results.items())}
        # The batch files this run wrote (basename only). The sensors wait for
        # exactly these names in meta.batch_log, which is how a period is tied
        # to an ingest: the file name carries it (..._gen_2026-06.csv).
        # Built from the period, exactly as generate.py / ier_generate.py name
        # them; T01/T05/T06 report only the stem in source_file.
        files = sorted(f"{AIGEN.THREAD_SOURCE[t]}__gen_{cfg['period']}.csv"
                       for t, r in results.items()
                       if t in ("T01", "T02", "T03", "T04", "T05", "T06")
                       and r.files_written)
        print(f"run_ai_generate: {summary}; batch files: {files}")
        return {"period": cfg["period"], "rows": summary,
                "total_rows": sum(summary.values()), "files": files,
                "generated_started_at": gen_started.isoformat(),
                "generated_finished_at": gen_finished.isoformat(),
                "sensor_timeout_min": cfg["sensor_timeout_min"]}

    # -----------------------------------------------------------------
    def _wait_for(mart: str):
        """A period-aware, reschedule-mode sensor on one mart's transform."""

        @task.sensor(task_id=f"wait_{mart}", mode="reschedule",
                     poke_interval=30, timeout=60 * 60, soft_fail=False)
        def _sensor(info: dict):
            """Period-aware readiness of one mart, from what the pipeline
            itself records -- never from recency alone.

            The mart transforms do not know which period they integrated (they
            are Asset-triggered by their ingest and log refresh_label
            'transform'), so the period is tied in through the FILE NAMES:

              sdi / ier  every batch file this ai_generate run wrote for the
                         mart (e.g. 05_pharmacy_sales_data__gen_2026-06.csv)
                         is in meta.batch_log as SUCCESS, loaded after the
                         generator started; AND a <mart>_transform SUCCESS
                         that STARTED after the last of those loads finished
                         (so it read them all).
              eet        an eet_transform SUCCESS that started after the
                         generator finished (eet_transform only runs on the
                         stream's end-of-period marker, written last), AND the
                         published mart_eet.FactSensorReading holds readings
                         dated in the period.
            """
            import psycopg2
            from airflow.sdk import Connection
            c = Connection.get("ida_postgres")
            dsn = (f"host={c.host} port={c.port or 5432} dbname={c.schema} "
                   f"user={c.login} password={c.password}")
            period = info["period"]
            y, m = (int(x) for x in period.split("-"))
            first_key = y * 10000 + m * 100 + 1
            next_key = (y + (m // 12)) * 10000 + ((m % 12) + 1) * 100 + 1
            prefixes = {"sdi": ("01_", "05_", "06_"), "ier": ("02_", "03_", "04_")}
            with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
                if mart in prefixes:
                    expected = [f for f in info.get("files", [])
                                if f.startswith(prefixes[mart])]
                    if not expected:
                        print(f"wait_{mart}: generator wrote no {mart} files for "
                              f"{period}; nothing to wait for")
                        return True
                    cur.execute(
                        "SELECT source_file, max(finished_at) FROM meta.batch_log "
                        "WHERE dag_id = %s AND status = 'SUCCESS' "
                        "  AND source_file = ANY(%s) AND finished_at >= %s "
                        "GROUP BY source_file",
                        (f"{mart}_ingest", expected, info["generated_started_at"]))
                    loaded = dict(cur.fetchall())
                    missing = [f for f in expected if f not in loaded]
                    if missing:
                        print(f"wait_{mart}: {len(loaded)}/{len(expected)} {period} "
                              f"files ingested; waiting for {missing}")
                        return False
                    last_load = max(loaded.values())
                    cur.execute(
                        "SELECT etl_batch_id, finished_at FROM meta.pipeline_run "
                        "WHERE dag_id = %s AND status = 'SUCCESS' AND started_at >= %s "
                        "ORDER BY finished_at DESC LIMIT 1",
                        (f"{mart}_transform", last_load))
                else:                                   # eet
                    cur.execute(
                        "SELECT etl_batch_id, finished_at FROM meta.pipeline_run "
                        "WHERE dag_id = 'eet_transform' AND status = 'SUCCESS' "
                        "  AND started_at >= %s "
                        "  AND EXISTS (SELECT 1 FROM mart_eet.\"FactSensorReading\" "
                        "              WHERE \"ReadingDateKey\" >= %s "
                        "                AND \"ReadingDateKey\" < %s) "
                        "ORDER BY finished_at DESC LIMIT 1",
                        (info["generated_finished_at"], first_key, next_key))
                row = cur.fetchone()
            if row:
                print(f"wait_{mart}: {mart}_transform succeeded for {period} "
                      f"({row[0]} at {row[1]})")
                return True
            print(f"wait_{mart}: {period} loaded; no {mart}_transform has "
                  f"finished on it yet")
            return False

        return _sensor

    # -----------------------------------------------------------------
    @task(trigger_rule="none_failed_min_one_success")
    def join_marts(info: dict) -> dict:
        """All three marts are at the requested period. The explicit join is
        what makes the branch pattern safe (see the module docstring)."""
        print(f"join_marts: sdi, ier and eet are all at {info['period']}")
        return info

    # -----------------------------------------------------------------
    @task(trigger_rule="none_failed_min_one_success")
    def check_sla(info: dict) -> dict:
        """Compare this run against config/ai_sla.yaml and write meta.sla_log.

        Never raises on a breach: a breached SLA is a recorded fact, not a
        pipeline failure. It raises only if it cannot write the table at all.
        """
        import psycopg2
        from airflow.sdk import Connection
        ctx = get_current_context()
        dag_run = ctx["dag_run"]
        cfg = _sla_cfg()
        period = info["period"]
        rows = []

        # (a) whole-DAG duration
        budget = (cfg.get("dag", {}).get(DAG_ID, {}) or {}).get("max_run_sec")
        started = getattr(dag_run, "start_date", None)
        if budget and started:
            actual = (datetime.now(started.tzinfo) - started).total_seconds()
            rows.append(("dag", DAG_ID, float(budget), round(actual, 3),
                         actual > float(budget), "ai", period, None))

        # (b) per-task durations, from the rows the callbacks just wrote
        c = Connection.get("ida_postgres")
        dsn = (f"host={c.host} port={c.port or 5432} dbname={c.schema} "
               f"user={c.login} password={c.password}")
        with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
            for target, spec in (cfg.get("task") or {}).items():
                d_id, _, t_id = target.partition(".")
                cur.execute(
                    "SELECT max(duration_sec) FROM meta.task_event_log "
                    "WHERE dag_id = %s AND task_id = %s AND run_id = %s",
                    (d_id, t_id, getattr(dag_run, "run_id", None)))
                got = cur.fetchone()[0]
                if got is None:
                    continue
                thr = float(spec["max_sec"])
                rows.append(("task", target, thr, float(got),
                             float(got) > thr, "ai", period, None))

            # (c) data freshness per source, measured from the END of the
            # period that was asked for -- the simulated calendar ends in 2026
            # while the machine clock does not, so wall_clock would breach
            # every threshold on every run and teach nothing.
            fcfg = cfg.get("freshness") or {}
            breach = dict(cfg.get("rehearsal_breach") or {})
            if ctx["params"].get("sla_breach_rehearsal"):
                breach["enabled"] = True
            y, m = (int(x) for x in period.split("-"))
            period_end = (datetime(y + (m // 12), (m % 12) + 1, 1)
                          - timedelta(days=1))
            grace = float(fcfg.get("grace_hours", 0)) * 3600.0
            for src, spec in (fcfg.get("sources") or {}).items():
                schema, _, table = src.partition(".")
                col = spec["date_column"]
                # The column name cannot be a bind parameter, so it is
                # interpolated from the config file -- which is ours, not user
                # input. pg_input_is_valid keeps the five bad '2026-13-40'
                # dates in ods.pharmacy_sales from winning max().
                cur.execute(
                    'SELECT max(CAST("%s" AS date)) FROM %s.%s '
                    'WHERE pg_input_is_valid("%s"::text, \'date\')'
                    % (col, schema, table, col))
                newest = cur.fetchone()[0]
                if newest is None:
                    continue
                age = (period_end.date() - newest).total_seconds() + grace
                thr_h = float(spec["max_age_hours"])
                note = None
                if (breach.get("enabled") and breach.get("scope") == "freshness"
                        and breach.get("target") == src):
                    thr_h = float(breach["max_age_hours"])
                    note = breach.get("note")
                rows.append(("freshness", src, thr_h * 3600.0, round(age, 3),
                             age > thr_h * 3600.0, "ai", period, note))

        n = write_sla(rows)
        breached = [r[1] for r in rows if r[4]]
        print(f"check_sla: wrote {n} rows; breached={breached or 'none'}")
        return {**info, "sla_rows": n, "sla_breached": breached}

    # -----------------------------------------------------------------
    @task(trigger_rule="none_failed_min_one_success")
    def finish(info: dict) -> None:
        """Record the run in meta.dag_run_log and meta.pipeline_run."""
        ctx = get_current_context()
        dag_run = ctx["dag_run"]
        started = getattr(dag_run, "start_date", None)
        ended = datetime.now(started.tzinfo) if started else None
        log_dag_run(DAG_ID, getattr(dag_run, "run_id", None), "SUCCESS",
                    started_at=started, ended_at=ended, mart="ai",
                    period=info.get("period"))
        print(f"ai_master finished for {info.get('period')}: "
              f"{info.get('total_rows')} rows generated, "
              f"{info.get('sla_rows')} SLA checks, "
              f"breached={info.get('sla_breached') or 'none'}")

    # -----------------------------------------------------------------
    # Downstream DAGs. wait_for_completion=True on the transform: ai_query and
    # ai_storage_metrics read what it publishes, so starting them early would
    # benchmark the previous period.
    run_transform = TriggerDagRunOperator(
        task_id="run_ai_transform",
        trigger_dag_id="ai_transform",
        conf={"period": "{{ params.period }}",
              "refresh_label": "aimaster_{{ params.period }}"},
        wait_for_completion=True,
        poke_interval=30,
        allowed_states=["success"],
        failed_states=["failed"],
        reset_dag_run=True,
        trigger_rule="none_failed_min_one_success",
    )
    run_query = TriggerDagRunOperator(
        task_id="run_ai_query",
        trigger_dag_id="ai_query",
        conf={"period": "{{ params.period }}"},
        wait_for_completion=True, poke_interval=20, reset_dag_run=True,
    )
    run_storage = TriggerDagRunOperator(
        task_id="run_ai_storage_metrics",
        trigger_dag_id="ai_storage_metrics",
        conf={"period": "{{ params.period }}"},
        wait_for_completion=True, poke_interval=20, reset_dag_run=True,
    )

    cfg = validate_conf()
    gen = run_ai_generate(cfg)
    sensors = [_wait_for(m)(gen) for m in ("sdi", "ier", "eet")]
    joined = join_marts(gen)

    gen >> sensors
    sensors >> joined
    joined >> run_transform
    run_transform >> [run_query, run_storage]

    sla = check_sla(joined)
    [run_query, run_storage] >> sla
    finish(sla)


ai_master()
