"""
ier_generate  —  Phase 2 (IER) synthetic data refresh DAG.

Runs generator/ier_generate.py to simulate one new business month of the
inventory / expiry / replenishment chain and drops three LINKED files into
LANDING_DIR, then triggers ier_ingest for them, so the whole IER chain
(ingest -> transform -> query + storage) runs and the mart visibly moves.

    02_manufacturing_data__gen_<period>.csv          new orders / batches
    03_manufacturer_delivery_data__gen_<period>.csv  shipment lines for them
    04_warehouse_data__gen_<period>.csv              daily lot snapshots

New data is APPENDED; history is never replaced. The run is deterministic: the
seed defaults to int(YYYYMM), so re-running a period reproduces it exactly.

This DAG never touches Phase 1. It does not read, write or trigger anything in
the sdi_* chain, and the SDI generator keeps its own DAG.

Trigger it with params:
    period    month to simulate, 'YYYY-MM'  (refresh 1 = 2026-01, refresh 2 = 2026-02)
    bad_rows  add N deliberately invalid rows, spread over the three files
    dry_run   compute and log the expected row counts, write nothing

    airflow dags trigger ier_generate \
        --conf '{"period": "2026-01", "bad_rows": 6, "dry_run": false}'

schedule=None (run on demand, one refresh at a time). retries=2.
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator
from airflow.sdk import Param, dag, get_current_context, task

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "generator") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "generator"))

import ier_generate as IERGEN   # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))   # dags dir, for ida_dag_utils
from ida_dag_utils import pipeline_run_failure  # noqa: E402

DAG_ID = "ier_generate"
default_args = {"owner": "ida", "retries": 2, "retry_delay": timedelta(minutes=1),
                "on_failure_callback": pipeline_run_failure,
                "execution_timeout": timedelta(minutes=20)}


@dag(
    dag_id=DAG_ID,
    start_date=datetime(2026, 12, 1),
    schedule=None,
    catchup=False,
    default_args=default_args,
    params={
        "period": Param("2026-01", type="string",
                        description="Month to simulate, YYYY-MM"),
        "bad_rows": Param(0, type="integer", minimum=0,
                          description="Add N deliberately invalid rows (one per REJECT rule)"),
        "dry_run": Param(False, type="boolean",
                         description="Print the expected row counts only; write nothing"),
        "seed": Param(0, type="integer", minimum=0,
                      description="0 = the deterministic per-period seed int(YYYYMM)"),
    },
    tags=["phase2", "ier", "generator", "oversampling"],
)
def ier_generate():

    @task
    def generate_period() -> dict:
        """Generate one linked month of 02 / 03 / 04 into LANDING_DIR."""
        p = get_current_context()["params"]
        run_id = "iergen_" + datetime.now().strftime("%Y%m%dT%H%M%S")
        results = IERGEN.generate_ier(
            period=p["period"],
            bad_rows=int(p["bad_rows"]),
            dry_run=bool(p["dry_run"]),
            seed=int(p["seed"]) or None,
            run_id=run_id,
        )
        summary = {r["source_file"]: r["rows_generated"] for r in results}
        print(f"generate_period: {summary}")
        return {"files": list(summary), "rows": summary, "dry_run": bool(p["dry_run"])}

    @task.branch
    def ingest_or_stop(info: dict) -> str:
        """A dry run writes no files, so there is nothing to ingest."""
        return "stop_after_dry_run" if info["dry_run"] else "trigger_ier_ingest"

    @task
    def stop_after_dry_run() -> None:
        print("dry run: no files were written, ier_ingest was not triggered")

    # Hand off to the IER chain: ier_ingest scans LANDING_DIR (where the files were
    # just dropped), which cascades ingest -> transform -> query / storage.
    trigger = TriggerDagRunOperator(
        task_id="trigger_ier_ingest",
        trigger_dag_id="ier_ingest",
        conf={"refresh_label": "iergen_{{ params.period }}"},
        wait_for_completion=False,
        reset_dag_run=True,
    )

    info = generate_period()
    branch = ingest_or_stop(info)
    branch >> [trigger, stop_after_dry_run()]


ier_generate()
