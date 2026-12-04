"""
ier_ingest  —  Phase 2 (IER) batch ingestion DAG (raw CSV -> Postgres ODS).

The Phase-2 twin of sdi_ingest. Same shape, same ingestion library
(ingestion/ingest_api.py), same meta.batch_log / meta.pipeline_run contract -
only the sources and the Asset differ:

    02_manufacturing_data*.csv         -> ods.manufacturing
    03_manufacturer_delivery_data*.csv -> ods.manufacturer_delivery
    04_warehouse_data*.csv             -> ods.warehouse

Flow (modular, one responsibility per task):

    start_run  ->  list_files  ->  ingest[ file_1 ]  ->  finish_run
                                   ingest[ file_2 ]  ->  signal_ods_ready
                                   ingest[ file_N ]   (dynamic task mapping)

The landing zone is SHARED with Phase 1. list_files therefore takes only the
files this mart owns and SKIPS everything else with a log line - it never fails
because a Phase-1 file is sitting next to its own. sdi_ingest does the mirror
image, so both DAGs can be pointed at the same directory.

Ingest order matters: 02 feeds 03 feeds 04. The mapped tasks are sorted by file
name, which puts 02 before 03 before 04, and in any case the ODS is append-only
raw storage - the ordering constraints are enforced later, by the validation
rules in sql/ier/ier_10_validate.sql (D3 orphan parent, W5 orphan lot).

Trigger it by hand:
    airflow dags trigger ier_ingest
    airflow dags trigger ier_ingest --conf '{"files": ["04_warehouse_data.csv"]}'
ier_generate and the file-watcher trigger it automatically.

Config / Variables: LANDING_DIR, ARCHIVE_DIR (Airflow Variables); the Postgres
connection `ida_postgres`. Nothing here touches the mart or Phase 1.
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg2
from airflow.sdk import Asset, Connection, Variable, dag, get_current_context, task

# When this ingest run fully succeeds it "produces" this Asset, which is what
# ier_transform is scheduled on - so a good ingest auto-triggers the transform.
# It is a SEPARATE Asset from Phase 1's sdi_ods_loaded: an IER load must never
# trigger the SDI transform, and vice versa.
IER_ODS_ASSET = Asset(name="ier_ods_loaded", uri="ier://ods/phase2")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "ingestion") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "ingestion"))

from ingest_api import files_for_mart, ingest_file  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))   # dags dir, for ida_dag_utils
from ida_dag_utils import pipeline_run_failure  # noqa: E402

DAG_ID = "ier_ingest"
PHASE = "P2_IER"
MART = "ier"


def _pg_dsn() -> str:
    c = Connection.get("ida_postgres")
    return (f"host={c.host} port={c.port or 5432} dbname={c.schema} "
            f"user={c.login} password={c.password}")


def _var(key: str, fallback: str) -> str:
    try:
        val = Variable.get(key)
        return val if val else fallback
    except Exception:
        return fallback


def _landing_dir() -> Path:
    return Path(_var("LANDING_DIR", str(Path.home() / "pipeline" / "landing")))


default_args = {
    "owner": "ida",
    "retries": 2,
    "retry_delay": timedelta(minutes=1),
    "on_failure_callback": pipeline_run_failure,
    "execution_timeout": timedelta(minutes=30),   # guards the 33 MB COPY of 04
}


@dag(
    dag_id=DAG_ID,
    start_date=datetime(2026, 12, 1),
    schedule=None,              # triggered by ier_generate, the watcher, or by hand
    catchup=False,
    default_args=default_args,
    tags=["phase2", "ier", "ingestion", "ods"],
)
def ier_ingest():

    @task
    def start_run() -> str:
        """Mint the etl_batch_id and open the meta.pipeline_run row."""
        ctx = get_current_context()
        dag_run = ctx["dag_run"]
        conf = dag_run.conf or {}
        etl_batch_id = "ier_" + datetime.now().strftime("%Y%m%dT%H%M%S")
        refresh_label = conf.get("refresh_label", "initial")

        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO meta.pipeline_run "
                "(etl_batch_id, dag_id, run_id, phase, refresh_label, started_at, status) "
                "VALUES (%s, %s, %s, %s, %s, %s, 'RUNNING')",
                (etl_batch_id, DAG_ID, dag_run.run_id, PHASE, refresh_label,
                 datetime.now(timezone.utc)),
            )
        print(f"start_run: etl_batch_id={etl_batch_id} refresh={refresh_label}")
        return etl_batch_id

    @task
    def list_files() -> list[str]:
        """The IER files to load: those named in the run conf, else every IER
        *.csv in LANDING_DIR. Files owned by another mart are skipped, not failed."""
        ctx = get_current_context()
        conf = (ctx["dag_run"].conf or {})
        landing = _landing_dir()

        names = conf.get("files")
        if not names and conf.get("file"):
            names = [conf["file"]]

        if names:
            paths = []
            for n in names:
                p = Path(n)
                paths.append(str(p if p.is_absolute() else landing / p.name))
        else:
            paths = [str(p) for p in sorted(landing.glob("*.csv"))]

        mine, other, unknown = files_for_mart(paths, MART)
        if other:
            print(f"list_files: skipping {len(other)} file(s) owned by another mart: "
                  f"{[Path(p).name for p in other]}")
        if unknown:
            print(f"list_files: skipping {len(unknown)} unrecognised file(s): "
                  f"{[Path(p).name for p in unknown]}")
        # 02 -> 03 -> 04 is the dependency order, and sorting by name gives it.
        mine.sort(key=lambda p: Path(p).name)
        print(f"list_files: {len(mine)} file(s) to ingest from {landing}: "
              f"{[Path(p).name for p in mine]}")
        return mine

    @task
    def ingest(path: str, etl_batch_id: str) -> dict:
        """Load one IER file into its ODS table (one mapped task per file)."""
        ctx = get_current_context()
        result = ingest_file(
            path,
            etl_batch_id=etl_batch_id,
            dsn=_pg_dsn(),
            archive_dir=_var("ARCHIVE_DIR", str(Path.home() / "pipeline" / "archive")),
            dag_id=DAG_ID,
            task_id=ctx["ti"].task_id,
        )
        print(f"ingest: {result}")
        return result

    @task(trigger_rule="all_done")
    def finish_run(etl_batch_id: str) -> dict:
        """Close the pipeline_run row from what actually reached meta.batch_log."""
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT status, COALESCE(SUM(rows_loaded), 0) "
                "FROM meta.batch_log WHERE etl_batch_id = %s GROUP BY status",
                (etl_batch_id,),
            )
            by_status = {r[0]: int(r[1]) for r in cur.fetchall()}
            total_rows = sum(by_status.values())
            status = "FAILED" if "FAILED" in by_status else "SUCCESS"
            notes = ("loaded " + ", ".join(f"{k}={v}" for k, v in sorted(by_status.items()))
                     + f"; total rows_loaded={total_rows}") if by_status else "no files"

            cur.execute(
                "UPDATE meta.pipeline_run "
                "SET finished_at = %s, status = %s, notes = %s "
                "WHERE etl_batch_id = %s",
                (datetime.now(timezone.utc), status, notes, etl_batch_id),
            )
        print(f"finish_run: {status} ({notes})")
        return {"etl_batch_id": etl_batch_id, "status": status, "notes": notes}

    @task(outlets=[IER_ODS_ASSET])
    def signal_ods_ready(etl_batch_id: str) -> None:
        """Produce the IER ODS Asset so ier_transform fires. Runs only if every
        ingest task succeeded (default all_success trigger rule)."""
        print(f"signal_ods_ready: IER ODS loaded for {etl_batch_id}; "
              f"updating Asset {IER_ODS_ASSET.uri} -> ier_transform will be triggered.")

    batch_id = start_run()
    files = list_files()
    loaded = ingest.partial(etl_batch_id=batch_id).expand(path=files)
    done = finish_run(batch_id)
    ready = signal_ods_ready(batch_id)

    batch_id >> files
    loaded >> done
    loaded >> ready


ier_ingest()
