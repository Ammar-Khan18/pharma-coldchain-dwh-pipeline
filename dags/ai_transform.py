"""
ai_transform  —  Milestone 5 (AI constellation) transform DAG.

Runs the 17 numbered files in sql/ai/ against the DuckDB mart, tests the result,
publishes schema `ai` to Postgres `mart_ai`, then checks that nothing it did
moved SDI, IER or EET.

    airflow dags trigger ai_transform --conf '{"period": "2026-06"}'

Normally triggered by ai_master (which passes period + refresh_label), but it
runs fine on its own; it then integrates whatever the three marts hold now.

Same shape as eet_transform: one task per SQL file, every DuckDB-writing task
in the `duckdb_writer` pool (1 slot), one DuckDB connection per task.

ORDER. ai_50_thresholds runs BEFORE ai_20_spine: the spine reads the window
(stg._ai_window) that ai_50 computes. ai_41 (fact_month_360) runs AFTER ai_60
(decision_rules): it rolls up ai."FactInventoryPosition360", which ai_60
creates. This is the dependency order, not the numeric one.

    start_run
    -> load_thresholds -> create_schema -> conformed_copies -> durable_medicine
    -> constellation_views -> window_and_thresholds -> spine
    -> drill_across_demand -> _supply -> _stock -> _coldchain
    -> fact_position_360 -> fact_batch_lifecycle -> recall_bridge
    -> decision_rules -> fact_month_360 -> build_aggregates -> data_tests
    -> export_partitions -> checkpoint -> publish -> parity_mart_ai
    -> regression_sdi_ier_eet -> finish
"""
import sys
from datetime import datetime, timezone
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ida_dag_utils import (  # noqa: E402
    default_args_m5, log_dag_run, log_test_results,
)

DAG_ID = "ai_transform"
PHASE = "P5_AI"
DUCK_SCHEMA = "ai"
PG_SCHEMA = "mart_ai"
POOL = "duckdb_writer"

AI_MART_ASSET = Asset(name="ai_mart_published", uri="ai://mart/phase5")

# The three marts the constellation reads; their DuckDB schema must still equal
# their Postgres copy after an AI run (decision rules: SDI/IER/EET untouched).
UPSTREAM = (("sdi", "mart"), ("ier", "mart_ier"), ("eet", "mart_eet"))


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


def _open(etl_batch_id: str):
    con = T.open_duck(pg_dsn=_pg_dsn(), duck_path=_duck_path())
    T.stamp_batch(con, etl_batch_id, schema=DUCK_SCHEMA)
    return con


def _run(etl_batch_id: str, *sql_files: str, count: str | None = None):
    """Run one or more sql/ai files in a single connection; optionally return
    the row count of one ai table afterwards (for the task log)."""
    con = _open(etl_batch_id)
    try:
        for f in sql_files:
            T.run_sql_file(con, T.SQL_AI / f)
        n = (con.execute(f'SELECT count(*) FROM {count}').fetchone()[0]
             if count else None)
    finally:
        con.close()
    print(f"{', '.join(sql_files)}: ok" + (f"; {count} = {n:,} rows" if count else ""))
    return n


def _base_tables(con, schema: str) -> list[str]:
    return [t for (t,) in con.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = ? AND table_type = 'BASE TABLE' ORDER BY 1",
        [schema]).fetchall()]


@dag(
    dag_id=DAG_ID,
    start_date=datetime(2026, 12, 1),
    schedule=None,
    catchup=False,
    default_args=default_args_m5(),
    tags=["phase4", "ai", "transform", "mart"],
)
def ai_transform():

    @task
    def start_run() -> str:
        """Open the meta.pipeline_run row. The refresh_label carries the period
        ("aimaster_2026-06") so a run can be matched to the month it integrated."""
        dag_run = get_current_context()["dag_run"]
        conf = dag_run.conf or {}
        period = conf.get("period")
        etl_batch_id = "ait_" + datetime.now().strftime("%Y%m%dT%H%M%S")
        label = conf.get("refresh_label") or (f"ai_{period}" if period else "transform")
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO meta.pipeline_run "
                "(etl_batch_id, dag_id, run_id, phase, refresh_label, started_at, status) "
                "VALUES (%s, %s, %s, %s, %s, %s, 'RUNNING')",
                (etl_batch_id, DAG_ID, dag_run.run_id, PHASE, label,
                 datetime.now(timezone.utc)))
        print(f"start_run: etl_batch_id={etl_batch_id} refresh_label={label}")
        return etl_batch_id

    @task(pool=POOL)
    def load_thresholds(etl_batch_id: str) -> dict:
        """config/ai_thresholds.yaml -> stg._ai_thresholds (+ kv, buckets, priority)."""
        con = _open(etl_batch_id)
        try:
            vals = T.load_ai_thresholds(con)
        finally:
            con.close()
        print(f"load_thresholds: {len(vals)} values")
        return {k: v for k, v in vals.items() if not isinstance(v, (list, dict))}

    @task(pool=POOL)
    def create_schema(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ai_01_schema.sql")

    @task(pool=POOL)
    def conformed_copies(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ai_02_conformed_copies.sql")

    @task(pool=POOL)
    def durable_medicine(etl_batch_id: str) -> int:
        return _run(etl_batch_id, "ai_03_dim_medicine_durable.sql",
                    count='ai."DimMedicineDurable"')

    @task(pool=POOL)
    def constellation_views(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ai_10_constellation_views.sql")

    @task(pool=POOL)
    def window_and_thresholds(etl_batch_id: str) -> None:
        """ai_50: the integration window, measured lead time, thresholds in
        force. Must precede the spine, which reads stg._ai_window."""
        _run(etl_batch_id, "ai_50_thresholds.sql")

    @task(pool=POOL)
    def spine(etl_batch_id: str) -> int:
        return _run(etl_batch_id, "ai_20_spine.sql", count='ai."Spine360"')

    @task(pool=POOL)
    def drill_across_demand(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ai_30_drillacross_demand.sql")

    @task(pool=POOL)
    def drill_across_supply(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ai_31_drillacross_supply.sql")

    @task(pool=POOL)
    def drill_across_stock(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ai_32_drillacross_stock.sql")

    @task(pool=POOL)
    def drill_across_coldchain(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ai_33_drillacross_coldchain.sql")

    @task(pool=POOL)
    def fact_position_360(etl_batch_id: str) -> None:
        _run(etl_batch_id, "ai_40_fact_inventory_position_360.sql")

    @task(pool=POOL)
    def fact_month_360(etl_batch_id: str) -> int:
        return _run(etl_batch_id, "ai_41_fact_medicine_month_360.sql",
                    count='ai."FactMedicineMonth360"')

    @task(pool=POOL)
    def fact_batch_lifecycle(etl_batch_id: str) -> int:
        """Accumulating snapshot: rows are updated as later milestones arrive."""
        return _run(etl_batch_id, "ai_42_fact_batch_lifecycle.sql",
                    count='ai."FactBatchLifecycle"')

    @task(pool=POOL)
    def recall_bridge(etl_batch_id: str) -> int:
        return _run(etl_batch_id, "ai_43_bridge_recall_impact.sql",
                    count='ai."BridgeRecallImpact"')

    @task(pool=POOL)
    def decision_rules(etl_batch_id: str) -> dict:
        """ai_60: reorder point, safety stock, days of cover, ActionFlag."""
        con = _open(etl_batch_id)
        try:
            T.run_sql_file(con, T.SQL_AI / "ai_60_decision_rules.sql")
            flags = dict(con.execute(
                'SELECT "ActionFlag", count(*) FROM ai."FactInventoryPosition360" '
                'WHERE "DateKey" = (SELECT max("DateKey") FROM ai."FactInventoryPosition360") '
                'GROUP BY 1 ORDER BY 2 DESC').fetchall())
        finally:
            con.close()
        print(f"decision_rules: ActionFlag on the latest day = {flags}")
        return flags

    @task(pool=POOL)
    def build_aggregates(etl_batch_id: str) -> dict:
        con = _open(etl_batch_id)
        try:
            T.run_sql_file(con, T.SQL_AI / "ai_70_aggregates.sql")
            out = {t: con.execute(f'SELECT count(*) FROM ai."{t}"').fetchone()[0]
                   for t in _base_tables(con, "ai") if t.startswith("agg_")}
        finally:
            con.close()
        print(f"build_aggregates: {out}")
        return out

    @task(pool=POOL)
    def data_tests(etl_batch_id: str) -> dict:
        """The 16 AI tests. Fails the run on any FAIL, so a broken constellation
        is never published. Results also go to meta.test_result_log."""
        con = _open(etl_batch_id)
        try:
            T.run_sql_file(con, T.SQL_AI / "ai_80_tests.sql")
            rows = con.execute(
                "SELECT test_id, test_name, passed, detail FROM stg._ai_test_results "
                "ORDER BY CAST(substr(test_id, 5) AS INTEGER)").fetchall()
        finally:
            con.close()
        failed = []
        for tid, name, passed, detail in rows:
            print(f"  [{'PASS' if passed else 'FAIL'}] {tid:<7} {name}: {detail}")
            if not passed:
                failed.append(tid)
        # AI-T12 / AI-T13 are INFO placeholders in the SQL suite; the real checks
        # run after publish (parity_mart_ai, regression_sdi_ier_eet) and log
        # themselves, so only the other 14 are logged here.
        log_test_results("ai", etl_batch_id, [(t, n, bool(p), d) for t, n, p, d in rows
                                              if t not in ("AI-T12", "AI-T13")])
        if failed:
            raise ValueError(f"AI data tests failed: {failed}")
        print(f"data_tests: {len(rows)}/{len(rows)} pass")
        return {"tests": len(rows), "failed": 0}

    @task(pool=POOL)
    def export_partitions(etl_batch_id: str) -> dict:
        """Monthly Parquet partitions of FactInventoryPosition360 (decision D10),
        for the table-vs-Parquet benchmark in ai_query."""
        out = _duck_path().parent / "partitions" / "ai" / "fact_inventory_position_360"
        out.parent.mkdir(parents=True, exist_ok=True)
        con = _open(etl_batch_id)
        try:
            con.execute(f"""
                COPY (
                    SELECT f.*,
                           (f."DateKey" // 10000)::INTEGER        AS "Year",
                           ((f."DateKey" // 100) % 100)::INTEGER  AS "Month"
                    FROM ai."FactInventoryPosition360" f
                ) TO '{out.as_posix()}'
                (FORMAT parquet, PARTITION_BY ("Year", "Month"),
                 OVERWRITE_OR_IGNORE true, COMPRESSION zstd)
            """)
        finally:
            con.close()
        files = sorted(out.rglob("*.parquet"))
        total = sum(f.stat().st_size for f in files)
        print(f"export_partitions: {len(files)} parquet files, "
              f"{total / 1_048_576:.2f} MiB in {out}")
        return {"files": len(files), "bytes": total, "path": str(out)}

    @task(pool=POOL)
    def checkpoint(etl_batch_id: str) -> None:
        con = _open(etl_batch_id)
        try:
            con.execute("CHECKPOINT")
        finally:
            con.close()
        print("checkpoint: DuckDB checkpointed")

    @task(pool=POOL)
    def publish(etl_batch_id: str) -> int:
        """ai -> mart_ai, then re-apply 17_bi_views_ai.sql (publish_mart does it)."""
        out = publish_mart.publish(
            duckdb_path=_duck_path(), pg_dsn=_pg_dsn(),
            source_schema=DUCK_SCHEMA, target_schema=PG_SCHEMA)
        for r in out:
            print(f"  published {r['table']:<34} {r['rows']:>10,} rows  {r['seconds']:>7.3f}s")
        return len(out)

    @task(pool=POOL, outlets=[AI_MART_ASSET])
    def parity_mart_ai(etl_batch_id: str) -> dict:
        """AI-T12 for real: every ai base table has the same row count in mart_ai."""
        con = _open(etl_batch_id)
        try:
            duck = {t: con.execute(f'SELECT count(*) FROM ai."{t}"').fetchone()[0]
                    for t in _base_tables(con, "ai")}
        finally:
            con.close()
        bad = {}
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            for t, n in duck.items():
                cur.execute("SELECT to_regclass(%s)", (f'{PG_SCHEMA}."{t}"',))
                if cur.fetchone()[0] is None:
                    bad[t] = (n, None)
                    continue
                cur.execute(f'SELECT count(*) FROM {PG_SCHEMA}."{t}"')
                pg_n = cur.fetchone()[0]
                if pg_n != n:
                    bad[t] = (n, pg_n)
        ok = not bad
        log_test_results("ai", etl_batch_id, [(
            "AI-T12", "mart_ai_parity", ok,
            f"tables={len(duck)} mismatched={len(bad)}" + (f" {bad}" if bad else ""))])
        if bad:
            raise ValueError(f"ai != mart_ai: {bad}")
        print(f"parity_mart_ai: ai == mart_ai for all {len(duck)} tables")
        return {"tables": len(duck), "mismatched": 0}

    @task(pool=POOL)
    def regression_sdi_ier_eet(etl_batch_id: str) -> dict:
        """sdi == mart, ier == mart_ier, eet == mart_eet, table by table.
        The AI run only reads those schemas, so any drift is a real defect."""
        con = _open(etl_batch_id)
        drift, checked = {}, 0
        try:
            with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
                for src, tgt in UPSTREAM:
                    for t in _base_tables(con, src):
                        if t.startswith("seed_"):
                            continue
                        cur.execute("SELECT to_regclass(%s)", (f'{tgt}."{t}"',))
                        if cur.fetchone()[0] is None:
                            continue
                        dn = con.execute(f'SELECT count(*) FROM {src}."{t}"').fetchone()[0]
                        cur.execute(f'SELECT count(*) FROM {tgt}."{t}"')
                        pn = cur.fetchone()[0]
                        checked += 1
                        if dn != pn:
                            drift[f"{src}.{t}"] = (dn, pn)
        finally:
            con.close()
        log_test_results("ai", etl_batch_id, [(
            "AI-T13", "upstream_parity_sdi_ier_eet", not drift,
            f"tables_checked={checked} drift={drift or 0}")])
        if drift:
            raise ValueError(f"upstream mart drift after the AI run: {drift}")
        print(f"regression_sdi_ier_eet: {checked} tables, sdi/ier/eet == their marts")
        return {"checked": checked, "drift": 0}

    @task
    def finish(etl_batch_id: str) -> None:
        """Close the pipeline_run row as SUCCESS. Runs only when every task
        before it succeeded (default trigger rule): a failed run is recorded
        by the on_failure_callback instead, so ai_master's sensors can never
        mistake a broken run for a finished one."""
        dag_run = get_current_context()["dag_run"]
        now = datetime.now(timezone.utc)
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE meta.pipeline_run SET finished_at = %s, status = 'SUCCESS' "
                "WHERE etl_batch_id = %s AND status = 'RUNNING'",
                (now, etl_batch_id))
        conf = dag_run.conf or {}
        log_dag_run(DAG_ID, dag_run.run_id, "SUCCESS",
                    started_at=getattr(dag_run, "start_date", None), ended_at=now,
                    tasks_total=25, tasks_succeeded=25, tasks_failed=0,
                    mart="ai", period=conf.get("period"))
        print(f"finish: {etl_batch_id} -> SUCCESS")

    b = start_run()
    chain = [
        load_thresholds(b), create_schema(b), conformed_copies(b), durable_medicine(b),
        constellation_views(b), window_and_thresholds(b), spine(b),
        drill_across_demand(b), drill_across_supply(b), drill_across_stock(b),
        drill_across_coldchain(b), fact_position_360(b),
        fact_batch_lifecycle(b), recall_bridge(b), decision_rules(b),
        # fact_month_360 AFTER decision_rules (problem M35): ai_41 rolls up
        # ai."FactInventoryPosition360", which ai_60 (decision_rules) creates.
        # Before it, ai_41 read the previous run's table and the month fact
        # lagged one refresh behind (no 2026-06 rows after the 2026-06 run).
        fact_month_360(b),
        build_aggregates(b), data_tests(b), export_partitions(b), checkpoint(b),
        publish(b), parity_mart_ai(b), regression_sdi_ier_eet(b), finish(b),
    ]
    for up, down in zip(chain, chain[1:]):
        up >> down


ai_transform()
