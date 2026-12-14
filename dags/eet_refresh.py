"""
eet_refresh  —  Phase 3 (EET) one-command refresh for a period.

Chains the three things an EET demo refresh needs, with Airflow Assets
between them so they can also run independently.

    (user triggers)
        |
        v
    ier_generate  (02/03/04 for the period)
        |  Asset: ier_ods_loaded  ->  ier_transform  ->  ier_query/storage
        v
    wait_for_ier  (ExternalTaskSensor over ier_transform)
        |
        v
    eet_stream   (generator/eet_generate.py: write stream_landing files)
        |  files + _DONE_<period>.marker
        v
    eet_stream_ingest runs on its 90 s schedule, drains the files,
    sees the marker, produces Asset eet_stream_complete  ->  eet_transform.

This DAG does NOT skip the IER transform — the IER refresh is an output of
the EET refresh (Decision D7: EET has no separate calendar).
"""
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

from airflow.sdk import Variable, dag, get_current_context, task
from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator
from airflow.providers.standard.operators.empty import EmptyOperator

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ida_dag_utils import pipeline_run_failure  # noqa: E402

DAG_ID = "eet_refresh"
PHASE  = "P3_EET"

default_args = {
    "owner": "ida",
    "retries": 0,
    "on_failure_callback": pipeline_run_failure,
    "execution_timeout": timedelta(minutes=30),
}


@dag(
    dag_id=DAG_ID,
    start_date=datetime(2026, 12, 1),
    schedule=None,
    catchup=False,
    default_args=default_args,
    params={
        "period":          "",
        "bad_rows":        5,
        "excursions":      6,
        "stream_seconds":  90,
        "skip_ier":        False,
    },
    tags=["phase3", "eet", "refresh", "orchestrator"],
)
def eet_refresh():

    @task
    def validate_conf() -> dict:
        ctx = get_current_context()
        conf = (ctx["dag_run"].conf or {})
        period = conf.get("period") or ""
        if not period or len(period) != 7 or period[4] != "-":
            raise ValueError(
                f"eet_refresh needs period=YYYY-MM in --conf; got {conf!r}")
        print(f"[eet_refresh] period={period} bad_rows={conf.get('bad_rows', 5)} "
              f"excursions={conf.get('excursions', 6)} "
              f"stream_seconds={conf.get('stream_seconds', 90)}")
        return conf

    conf = validate_conf()

    @task.branch
    def choose_path(conf: dict) -> str:
        """skip_ier=True (rehearsals) goes straight to the stream simulator."""
        skip = str(conf.get("skip_ier", False)).strip().lower() in ("1", "true", "yes", "y")
        print(f"[eet_refresh] skip_ier={skip}")
        return "skip_ier_task" if skip else "trigger_ier_generate"

    path = choose_path(conf)

    trigger_ier = TriggerDagRunOperator(
        task_id="trigger_ier_generate",
        trigger_dag_id="ier_generate",
        conf={"period": "{{ dag_run.conf.period }}",
              "bad_rows": "{{ dag_run.conf.bad_rows or 2 }}"},
        wait_for_completion=True,
        poke_interval=10,
        deferrable=False,
        allowed_states=["success"],
        failed_states=["failed"],
    )

    skip_ier_task = EmptyOperator(task_id="skip_ier_task")
    # Branch-join: choose_path picks exactly one of {trigger_ier_generate,
    # skip_ier_task}; the other is skipped. run_stream_simulator joins both
    # via none_failed_min_one_success so it runs after either path.

    @task(trigger_rule="none_failed_min_one_success")
    def run_stream_simulator(conf: dict) -> dict:
        """Spawn generator/eet_generate.py in-process (same venv)."""
        REPO_ROOT = Path(__file__).resolve().parents[1]
        if str(REPO_ROOT / "generator") not in sys.path:
            sys.path.insert(0, str(REPO_ROOT / "generator"))
        import eet_generate  # noqa: E402
        return eet_generate.run(
            period=conf["period"],
            stream_seconds=int(conf.get("stream_seconds", 90)),
            bad_rows=int(conf.get("bad_rows", 5)),
            excursions=int(conf.get("excursions", 6)),
            dry_run=False,
            seed=None,
            max_rows_per_batch=300,
            write_interval_s=3.0,
        )

    streamed = run_stream_simulator(conf)
    path >> [trigger_ier, skip_ier_task]
    [trigger_ier, skip_ier_task] >> streamed


eet_refresh()
