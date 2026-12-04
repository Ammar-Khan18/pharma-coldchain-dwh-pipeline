"""
ier_storage_metrics  —  Phase 2 (IER) storage metrics DAG.

Runs ingestion/ier_storage_census.py to append per-table row counts, sizes and
date coverage for the Phase-2 layers (the three IER ODS tables, DuckDB schema
`ier`, Postgres schema `mart_ier`, and the Parquet partition tree) to
meta.storage_snapshot with mart='ier'. The storage dashboard reads it to show
how the second mart grows beside the first and how the footprint is shared
between the three sources.

Schedule: every 6 hours AND after every successful ier_transform (the mart
Asset), via AssetOrTimeSchedule. Phase 1 takes its census hourly; six-hourly is
enough here because the IER baseline only changes on a monthly refresh, and a
census opens the DuckDB file, which is a single-writer resource.
retries=2.
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

from airflow.sdk import Asset, Connection, Variable, dag, task
from airflow.timetables.assets import AssetOrTimeSchedule
from airflow.timetables.trigger import CronTriggerTimetable

REPO_ROOT = Path(__file__).resolve().parents[1]
p = str(REPO_ROOT / "ingestion")
if p not in sys.path:
    sys.path.insert(0, p)

# The census module is deliberately NOT called ier_storage_metrics: Airflow
# imports THIS file as a top-level module of that name, so the import below
# would resolve to this DAG instead of the library. See the note in
# ingestion/ier_storage_census.py.
import ier_storage_census as SM   # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))   # dags dir, for ida_dag_utils
from ida_dag_utils import pipeline_run_failure  # noqa: E402

DAG_ID = "ier_storage_metrics"
POOL = "duckdb_writer"             # the census opens the DuckDB file (D9)
IER_MART_ASSET = Asset(name="ier_mart_published", uri="ier://mart/phase2")

default_args = {"owner": "ida", "retries": 2, "retry_delay": timedelta(minutes=1),
                "on_failure_callback": pipeline_run_failure,
                "execution_timeout": timedelta(minutes=15)}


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
    schedule=AssetOrTimeSchedule(
        timetable=CronTriggerTimetable("15 */6 * * *", timezone="UTC"),
        assets=[IER_MART_ASSET],
    ),
    catchup=False,
    default_args=default_args,
    tags=["phase2", "ier", "storage", "metrics"],
)
def ier_storage_metrics():

    @task(pool=POOL)
    def take_snapshot() -> int:
        batch_id = "iestor_" + datetime.now().strftime("%Y%m%dT%H%M%S")
        n = SM.snapshot(dsn=_pg_dsn(), duck_path=_duck_path(), batch_id=batch_id)
        print(f"take_snapshot: {n} rows (batch {batch_id}, mart=ier)")
        return n

    take_snapshot()


ier_storage_metrics()
