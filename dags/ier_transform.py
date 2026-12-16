"""
ier_transform  —  Phase 2 (IER) transform DAG (Postgres ODS -> DuckDB star -> Postgres mart_ier).

Milestone 3. The Phase-2 twin of sdi_transform: same libraries, same
meta.pipeline_run contract, same one-task-per-step shape. It builds the
Inventory / Expiry / Replenishment star in DuckDB schema `ier` out of
ods.manufacturing / ods.manufacturer_delivery / ods.warehouse, tests it, then
publishes it to Postgres schema `mart_ier` for Power BI.

Flow (one task per numbered SQL file in sql/ier/, in dependency order):

    start_run -> validate
      -> extend_dim_date -> extend_dim_location
      -> build_dim_warehouse -> build_dim_storage_zone
      -> build_dim_plant -> build_dim_carrier -> build_dim_batch
      -> build_dim_junk -> copy_conformed_dims
      -> fact_manufacturing_batch -> fact_shipment_line
      -> fact_inventory_receipt -> fact_inventory_snapshot -> fefo_measures
      -> data_tests            (22 of the 25 tests; fails fast)
      -> load_thresholds       (config/ier_thresholds.yaml -> DuckDB)
      -> build_aggregates      (+ test 23 of 25)
      -> export_partitions -> checkpoint_duck
      -> publish_to_mart_ier   (+ test 24 of 25)
      -> sdi_regression        (+ test 25 of 25)
      -> assert_all_tests      (the final gate over all 25)
      -> finish_success / finish_failed

WHY THE ORDER IS WHAT IT IS
  * DimDate must be extended BEFORE any fact is loaded: the expiry dates reach
    into 2029 and a fact row whose date role does not resolve is a broken star.
  * DimLocation before DimWarehouse (LocationKey), DimWarehouse before
    DimStorageZone (the zone -> warehouse outrigger).
  * DimBatch before every fact: it is the only path from packs to money.
  * FactShipmentLine before FactInventorySnapshot: validation rule W5 rejects a
    warehouse lot that has no shipment line to hang off.
  * fefo_measures AFTER the snapshot: it compares lots with each other, and it
    closes FactShipmentLine's fourth milestone, which needs the snapshot rows.
  * load_thresholds AFTER the facts: the stockout-risk threshold is the MEDIAN
    shipment lead time computed from the loaded data, not a typed-in number.

SINGLE WRITER (decision D9)
  Every task that opens DuckDB runs in the Airflow pool `duckdb_writer`, which
  has ONE slot - and so do the DuckDB tasks of sdi_transform. The DuckDB file is
  shared by both phases (one file, two schemas), and DuckDB takes one writer at a
  time; the pool is what stops an IER run and an SDI run from colliding instead
  of leaving it to luck. Create it once with:
      airflow pools set duckdb_writer 1 "single-writer lock for the DuckDB mart file"

WHAT THIS DAG MUST NEVER DO
  It never writes to schema `sdi` except for the two deliberate, INSERT-ONLY
  extensions of the conformed dimensions (ier_20 DimDate, ier_21 DimLocation),
  and it publishes only into `mart_ier` - publish_mart.MARTS will not let it
  point anywhere else.

Automation: scheduled on the Asset ier_ingest produces on success. retries=2.
"""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg2
from airflow.sdk import Asset, Connection, Variable, dag, get_current_context, task

REPO_ROOT = Path(__file__).resolve().parents[1]
for sub in ("transform", "serving"):
    p = str(REPO_ROOT / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

import transform_lib as T   # noqa: E402
import publish_mart         # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))   # dags dir, for ida_dag_utils
from ida_dag_utils import pipeline_run_failure  # noqa: E402

DAG_ID = "ier_transform"
PHASE = "P2_IER"
DUCK_SCHEMA = "ier"
PG_SCHEMA = "mart_ier"
POOL = "duckdb_writer"          # 1 slot: the DuckDB file takes one writer

SEED_DIR = Path(os.environ.get("IDA_SEED_DIR", Path.home() / "pipeline" / "sql" / "seeds"))

IER_ODS_ASSET = Asset(name="ier_ods_loaded", uri="ier://ods/phase2")
IER_MART_ASSET = Asset(name="ier_mart_published", uri="ier://mart/phase2")

default_args = {"owner": "ida", "retries": 2, "retry_delay": timedelta(minutes=1),
                "on_failure_callback": pipeline_run_failure,
                "execution_timeout": timedelta(minutes=45)}   # 112k-row fact + aggregates


# --- runtime helpers (resolved inside tasks) -------------------------------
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


def _partition_dir() -> Path:
    return _duck_path().parent / "partitions" / "ier" / "fact_inventory_snapshot"


def _open(etl_batch_id: str):
    """Open the shared DuckDB mart (Postgres attached read-only), set seed_dir,
    stamp the batch into stg._batch and make sure schema `ier` exists."""
    con = T.open_duck(pg_dsn=_pg_dsn(), duck_path=_duck_path())
    con.execute("SET VARIABLE seed_dir = ?", [str(SEED_DIR)])
    T.stamp_batch(con, etl_batch_id, schema=DUCK_SCHEMA)
    return con


def _run(etl_batch_id: str, sql_file: str) -> None:
    con = _open(etl_batch_id)
    try:
        T.run_sql_file(con, T.SQL_IER / sql_file)
    finally:
        con.close()


def _append_test(con, name: str, passed: bool, detail: str) -> None:
    """Append one row to stg._ier_test_results (the three tests that cannot run
    inside ier_40_tests.sql land here)."""
    con.execute("INSERT INTO stg._ier_test_results VALUES (?, ?, ?)",
                [name, bool(passed), detail])


@dag(
    dag_id=DAG_ID,
    start_date=datetime(2026, 12, 1),
    schedule=[IER_ODS_ASSET],
    catchup=False,
    # One run at a time (problem M33): every ingested file emits an Asset
    # event, and overlapping runs share the stg.* work tables in DuckDB, so
    # one run would test or tag rows another run staged. Queued events wait.
    max_active_runs=1,
    default_args=default_args,
    tags=["phase2", "ier", "transform", "mart"],
)
def ier_transform():

    @task
    def start_run() -> str:
        ctx = get_current_context()
        dag_run = ctx["dag_run"]
        conf = dag_run.conf or {}
        etl_batch_id = "iet_" + datetime.now().strftime("%Y%m%dT%H%M%S")
        refresh_label = conf.get("refresh_label", "transform")
        T.ensure_rejected_table(_pg_dsn())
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

    @task(pool=POOL)
    def validate(etl_batch_id: str) -> dict:
        """Create the star if needed, then validate + clean 02/03/04 and ship the
        rejected rows and the per-rule DQ counts to Postgres."""
        con = _open(etl_batch_id)
        try:
            T.run_sql_file(con, T.SQL_IER / "ier_01_create_schema.sql")
            T.run_sql_file(con, T.SQL_IER / "ier_10_validate.sql")
            recon = con.execute(
                "SELECT source_table, attempted_new, rejected_cnt, clean_cnt "
                "FROM stg._ier_recon ORDER BY source_table").fetchall()
            rejected_n = T.push_rejected(con, _pg_dsn(), staging_table="stg._ier_rejected")
            dq_n = T.push_dq_log(con, _pg_dsn(), staging_table="stg._ier_dq")
        finally:
            con.close()
        result = {"recon": recon, "rejected_rows": rejected_n, "dq_rules_logged": dq_n}
        print(f"validate: {result}")
        return result

    # --- conformed dimensions: extended, never rebuilt ---------------------
    @task(pool=POOL)
    def extend_dim_date(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ier_20_dim_date_extend.sql")
        print("extend_dim_date: sdi.DimDate extended to cover every IER date role")

    @task(pool=POOL)
    def extend_dim_location(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ier_21_dim_location_extend.sql")
        print("extend_dim_location: warehouse cities inserted (existing keys untouched)")

    # --- IER-owned dimensions ---------------------------------------------
    @task(pool=POOL)
    def build_dim_warehouse(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ier_22_dim_warehouse.sql"); print("build_dim_warehouse: done")

    @task(pool=POOL)
    def build_dim_storage_zone(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ier_23_dim_storage_zone.sql"); print("build_dim_storage_zone: done")

    @task(pool=POOL)
    def build_dim_plant(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ier_24_dim_plant.sql"); print("build_dim_plant: done")

    @task(pool=POOL)
    def build_dim_carrier(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ier_25_dim_carrier.sql"); print("build_dim_carrier: done")

    @task(pool=POOL)
    def build_dim_batch(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ier_26_dim_batch.sql"); print("build_dim_batch: traceability spine built")

    @task(pool=POOL)
    def build_dim_junk(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ier_27_dim_junk.sql"); print("build_dim_junk: 3 junk dimensions built")

    @task(pool=POOL)
    def copy_conformed_dims(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ier_28_conformed_copies.sql")
        print("copy_conformed_dims: DimDate / DimMedicine / DimLocation copied sdi -> ier")

    # --- facts -------------------------------------------------------------
    @task(pool=POOL)
    def fact_manufacturing_batch(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ier_31_fact_manufacturing_batch.sql")
        print("fact_manufacturing_batch: appended")

    @task(pool=POOL)
    def fact_shipment_line(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ier_32_fact_shipment_line.sql")
        print("fact_shipment_line: appended (StockedDateKey left open)")

    @task(pool=POOL)
    def fact_inventory_receipt(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ier_33_fact_inventory_receipt.sql")
        print("fact_inventory_receipt: appended")

    @task(pool=POOL)
    def fact_inventory_snapshot(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ier_34_fact_inventory_snapshot.sql")
        print("fact_inventory_snapshot: appended (sparse; FEFO placeholders)")

    @task(pool=POOL)
    def fefo_measures(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ier_35_fefo_measures.sql")
        print("fefo_measures: FEFO measures filled; shipment-line milestone closed")

    # --- tests, thresholds, query layer -----------------------------------
    @task(pool=POOL)
    def data_tests(etl_batch_id: str) -> None:
        """The 22 tests that can run before the query layer exists. Fails fast,
        so nothing is published off a broken star."""
        con = _open(etl_batch_id)
        try:
            T.run_sql_file(con, T.SQL_IER / "ier_40_tests.sql")
            rows = con.execute(
                "SELECT test_name, passed, detail FROM stg._ier_test_results "
                "ORDER BY test_name").fetchall()
        finally:
            con.close()
        for name, passed, detail in rows:
            print(f"  [{'PASS' if passed else 'FAIL'}] {name}: {detail}")
        failed = [r[0] for r in rows if not r[1]]
        if failed:
            raise ValueError(f"IER data tests failed: {failed}")
        print(f"data_tests: all {len(rows)} tests passed")

    @task(pool=POOL)
    def load_thresholds(etl_batch_id: str) -> dict:
        """config/ier_thresholds.yaml -> stg._ier_thresholds (+ the computed
        median-lead-time threshold). Printed in full so the report can quote the
        exact numbers this run used."""
        con = _open(etl_batch_id)
        try:
            vals = T.load_ier_thresholds(con)
        finally:
            con.close()
        for k in sorted(vals):
            print(f"  {k} = {vals[k]}")
        return {k: v for k, v in vals.items()}

    @task(pool=POOL)
    def build_aggregates(etl_batch_id: str) -> None:
        con = _open(etl_batch_id)
        try:
            T.run_sql_file(con, T.SQL_IER / "ier_50_aggregates.sql")
            sizes = con.execute(
                "SELECT table_name, estimated_size FROM duckdb_tables() "
                "WHERE schema_name = 'ier' AND table_name LIKE 'agg%' "
                "ORDER BY table_name").fetchall()
        finally:
            con.close()
        for t, n in sizes:
            print(f"  ier.{t}: ~{n:,} rows")
        print("build_aggregates: 4 aggregates built, dense-spine test appended")

    @task(pool=POOL)
    def export_partitions(etl_batch_id: str) -> dict:
        """Export FactInventorySnapshot to Parquet, partitioned by Year/Month of
        SnapshotDate. Benchmarked honestly in ier_query: on WSL/DrvFS the Phase-1
        equivalent was ~3.5x SLOWER than the indexed DuckDB table, and both
        numbers are published. The partitions are here for selective access and
        for the storage-footprint comparison, not as a speed claim."""
        out = _partition_dir()
        out.parent.mkdir(parents=True, exist_ok=True)
        con = _open(etl_batch_id)
        try:
            con.execute(f"""
                COPY (
                    SELECT f.*, d."Year", d."Month"
                    FROM ier."FactInventorySnapshot" f
                    JOIN ier."DimDate" d ON d."DateKey" = f."SnapshotDateKey"
                ) TO '{out.as_posix()}'
                (FORMAT parquet, PARTITION_BY ("Year", "Month"),
                 OVERWRITE_OR_IGNORE true, COMPRESSION zstd)
            """)
        finally:
            con.close()
        files = sorted(out.rglob("*.parquet"))
        total = sum(f.stat().st_size for f in files)
        print(f"export_partitions: {len(files)} parquet file(s), {total / 1_048_576:.2f} MiB "
              f"under {out}")
        return {"files": len(files), "bytes": total, "path": str(out)}

    @task(pool=POOL)
    def checkpoint_duck(etl_batch_id: str) -> None:
        con = _open(etl_batch_id)
        try:
            con.execute("CHECKPOINT")
        finally:
            con.close()
        print("checkpoint_duck: DuckDB checkpointed")

    # --- publish + the last two tests -------------------------------------
    @task(pool=POOL)
    def publish_to_mart_ier(etl_batch_id: str) -> list:
        """Publish DuckDB `ier` -> Postgres `mart_ier`, then append test 24:
        every table matches its published copy row for row."""
        out = publish_mart.publish(duckdb_path=_duck_path(), pg_dsn=_pg_dsn(),
                                   source_schema=DUCK_SCHEMA, target_schema=PG_SCHEMA)
        for r in out:
            print(f"  published {r['table']:<34} {r['rows']:>10,} rows  {r['seconds']:>7.3f}s")

        con = _open(etl_batch_id)
        try:
            duck_counts = {
                t: con.execute(f'SELECT count(*) FROM {DUCK_SCHEMA}."{t}"').fetchone()[0]
                for (t,) in con.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = ? AND table_type = 'BASE TABLE'",
                    [DUCK_SCHEMA]).fetchall()
            }
            with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
                pg_counts = {}
                for t in duck_counts:
                    cur.execute(f'SELECT count(*) FROM {PG_SCHEMA}."{t}"')
                    pg_counts[t] = cur.fetchone()[0]
            bad = {t: (duck_counts[t], pg_counts.get(t)) for t in duck_counts
                   if duck_counts[t] != pg_counts.get(t)}
            _append_test(
                con, "ier_equals_mart_ier", not bad,
                (f"{len(duck_counts)} tables compared; all row counts match"
                 if not bad else f"mismatched: {bad}"))
        finally:
            con.close()
        print(f"publish_to_mart_ier: {len(out)} tables -> {PG_SCHEMA}")
        return out

    @task(pool=POOL)
    def sdi_regression(etl_batch_id: str) -> dict:
        """Test 25: Phase 1 is untouched.

        Two checks, both read-only against Phase 1:
          * the 19 SDI tests from the most recent sdi_transform run still stand
            (stg._test_results is left in the DuckDB file by that run - this does
            NOT re-run them, and the DAG log says which batch they came from);
          * live, right now: every table in DuckDB schema `sdi` still has the
            same row count as its Postgres `mart` copy.
        The second check is the one that would catch this DAG having written
        somewhere it should not have.
        """
        con = _open(etl_batch_id)
        try:
            try:
                sdi_tests = con.execute(
                    "SELECT test_name, passed, detail FROM stg._test_results "
                    "ORDER BY test_name").fetchall()
            except Exception as exc:                       # never run yet
                sdi_tests = []
                print(f"  stg._test_results not readable ({exc}); "
                      f"run sdi_transform once to populate it")
            sdi_failed = [r[0] for r in sdi_tests if not r[1]]

            sdi_counts = {
                t: con.execute(f'SELECT count(*) FROM sdi."{t}"').fetchone()[0]
                for (t,) in con.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'sdi' AND table_type = 'BASE TABLE'").fetchall()
                if not t.startswith("seed_")
            }
            with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
                mart_counts = {}
                for t in sdi_counts:
                    cur.execute(
                        "SELECT count(*) FROM information_schema.tables "
                        "WHERE table_schema = 'mart' AND table_name = %s", (t,))
                    if cur.fetchone()[0] == 0:
                        mart_counts[t] = None
                        continue
                    cur.execute(f'SELECT count(*) FROM mart."{t}"')
                    mart_counts[t] = cur.fetchone()[0]
            drift = {t: (sdi_counts[t], mart_counts.get(t)) for t in sdi_counts
                     if sdi_counts[t] != mart_counts.get(t)}

            passed = (len(sdi_tests) >= 19 and not sdi_failed and not drift)
            detail = (f"sdi tests found={len(sdi_tests)} failed={len(sdi_failed)}; "
                      f"sdi<->mart tables compared={len(sdi_counts)} "
                      f"drifted={len(drift)}"
                      + (f" {drift}" if drift else ""))
            _append_test(con, "sdi_regression_19_tests", passed, detail)
        finally:
            con.close()
        for name, p, d in sdi_tests:
            print(f"  [SDI {'PASS' if p else 'FAIL'}] {name}: {d}")
        print(f"sdi_regression: {detail}")
        return {"sdi_tests": len(sdi_tests), "failed": sdi_failed, "drift": drift}

    @task(pool=POOL)
    def assert_all_tests(etl_batch_id: str) -> None:
        """The final gate: all 25 tests, including the three appended after
        ier_40 ran. Publishing has already happened by now - which is deliberate:
        mart_ier has to exist before it can be compared with `ier`. A failure
        here fails the run and leaves the mismatch in the log to be read."""
        con = _open(etl_batch_id)
        try:
            rows = con.execute(
                "SELECT test_name, passed, detail FROM stg._ier_test_results "
                "ORDER BY test_name").fetchall()
        finally:
            con.close()
        for name, passed, detail in rows:
            print(f"  [{'PASS' if passed else 'FAIL'}] {name}: {detail}")
        failed = [r[0] for r in rows if not r[1]]
        if failed:
            raise ValueError(f"IER tests failed: {failed}")
        if len(rows) < 25:
            raise ValueError(f"expected 25 IER tests, found {len(rows)}: "
                             f"{[r[0] for r in rows]}")
        print(f"assert_all_tests: all {len(rows)} tests passed")

    # --- run bookkeeping ---------------------------------------------------
    def _close_run(etl_batch_id: str, status: str) -> None:
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            counts = {}
            for t in ("FactManufacturingBatch", "FactShipmentLine",
                      "FactInventoryReceipt", "FactInventorySnapshot"):
                cur.execute(f'SELECT count(*) FROM {PG_SCHEMA}."{t}"')
                counts[t] = cur.fetchone()[0]
            notes = (status.lower() + "; "
                     + ", ".join(f"{PG_SCHEMA}.{t}={n}" for t, n in counts.items()))
            cur.execute(
                "UPDATE meta.pipeline_run SET finished_at = %s, status = %s, notes = %s "
                "WHERE etl_batch_id = %s",
                (datetime.now(timezone.utc), status, notes, etl_batch_id),
            )
        print(f"finish: {status} ({notes})")

    @task(trigger_rule="all_success", outlets=[IER_MART_ASSET])
    def finish_success(etl_batch_id: str) -> None:
        _close_run(etl_batch_id, "SUCCESS")
        print(f"finish_success: producing Asset {IER_MART_ASSET.uri}")

    @task(trigger_rule="one_failed")
    def finish_failed(etl_batch_id: str) -> None:
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE meta.pipeline_run SET finished_at = %s, status = 'FAILED', "
                "notes = 'IER transform failed; see task logs' WHERE etl_batch_id = %s",
                (datetime.now(timezone.utc), etl_batch_id),
            )
        print("finish: FAILED")

    b = start_run()
    steps = [
        validate(b),
        extend_dim_date(b), extend_dim_location(b),
        build_dim_warehouse(b), build_dim_storage_zone(b),
        build_dim_plant(b), build_dim_carrier(b), build_dim_batch(b),
        build_dim_junk(b), copy_conformed_dims(b),
        fact_manufacturing_batch(b), fact_shipment_line(b),
        fact_inventory_receipt(b), fact_inventory_snapshot(b), fefo_measures(b),
        data_tests(b), load_thresholds(b), build_aggregates(b),
        export_partitions(b), checkpoint_duck(b),
        publish_to_mart_ier(b), sdi_regression(b), assert_all_tests(b),
    ]
    ok = finish_success(b)
    bad = finish_failed(b)

    # Strictly sequential: DuckDB is single-writer and every step depends on the
    # one before it (see WHY THE ORDER IS WHAT IT IS in the docstring).
    chain = b
    for s in steps:
        chain >> s
        chain = s
    chain >> ok
    steps >> bad


ier_transform()
