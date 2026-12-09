"""
eet_ingest_iot  —  one-shot batch load of 07_iot_streaming_data.csv.

The 293k historical readings are too many to fake through the stream path,
and they aren't streaming data anyway. This DAG loads them through the
normal batch COPY path (ingest_api.ingest_file), with the ods.iot_readings
audit columns stamped correctly (ingest_path='batch', source_ts from
EventTimestampUTC) so the stream path only carries the refresh deltas.

Run once at setup:
    python ~/pipeline/ingestion/seed_landing.py phase3     # copies 07 into landing/
    airflow dags trigger eet_ingest_iot

After that, every month adds ~8k rows via eet_stream_ingest.
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg2
from airflow.sdk import Asset, Connection, Variable, dag, get_current_context, task

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "ingestion") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "ingestion"))
from ingest_api import ingest_file  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ida_dag_utils import pipeline_run_failure  # noqa: E402

DAG_ID = "eet_ingest_iot"
PHASE  = "P3_EET"
EET_ODS_ASSET = Asset(name="eet_ods_loaded", uri="eet://ods/phase3")

default_args = {
    "owner": "ida", "retries": 1, "retry_delay": timedelta(minutes=1),
    "on_failure_callback": pipeline_run_failure,
    "execution_timeout": timedelta(minutes=60),       # 293k COPY
}


def _pg_dsn() -> str:
    c = Connection.get("ida_postgres")
    return (f"host={c.host} port={c.port or 5432} dbname={c.schema} "
            f"user={c.login} password={c.password}")


def _var(k: str, fb: str) -> str:
    try:
        v = Variable.get(k)
        return v or fb
    except Exception:
        return fb


@dag(
    dag_id=DAG_ID, start_date=datetime(2026, 12, 1),
    schedule=None, catchup=False, default_args=default_args,
    tags=["phase3", "eet", "ingest", "baseline"],
)
def eet_ingest_iot():

    @task
    def load_07() -> dict:
        ctx = get_current_context()
        etl_batch_id = "eet_" + datetime.now().strftime("%Y%m%dT%H%M%S")
        landing = Path(_var("LANDING_DIR", str(Path.home() / "pipeline" / "landing")))
        candidates = sorted(landing.glob("07_iot_streaming_data*.csv"))
        if not candidates:
            raise FileNotFoundError(
                f"no 07_iot_streaming_data*.csv in {landing}; "
                f"run ingestion/seed_landing.py phase3 first")
        results = []
        for p in candidates:
            r = ingest_file(str(p), etl_batch_id=etl_batch_id, dsn=_pg_dsn(),
                            archive_dir=_var("ARCHIVE_DIR",
                                             str(Path.home() / "pipeline" / "archive")),
                            dag_id=DAG_ID, task_id=ctx["ti"].task_id)
            results.append(r)
        return {"etl_batch_id": etl_batch_id, "files": results}

    @task(outlets=[EET_ODS_ASSET])
    def signal_ods_ready(result: dict) -> None:
        print(f"[eet_ingest_iot] baseline load complete; emitting Asset. {result}")

    r = load_07()
    signal_ods_ready(r)


eet_ingest_iot()
