"""
eet_transform  —  Phase 3 (EET) transform DAG.

Reads ods.iot_readings + ier's facts/dims, builds `eet` star, publishes to
Postgres `mart_eet`. Triggered by EITHER the EET ODS Asset (first-time
baseline) or the EET stream-complete Asset (every refresh).

Same shape as ier_transform: one task per numbered SQL file in sql/eet/,
one transaction per task, duckdb_writer pool.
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ida_dag_utils import pipeline_run_failure  # noqa: E402

DAG_ID = "eet_transform"
PHASE  = "P3_EET"
DUCK_SCHEMA = "eet"
PG_SCHEMA   = "mart_eet"
POOL = "duckdb_writer"

EET_ODS_ASSET    = Asset(name="eet_ods_loaded",    uri="eet://ods/phase3")
EET_STREAM_ASSET = Asset(name="eet_stream_complete", uri="eet://stream/phase3")
EET_MART_ASSET   = Asset(name="eet_mart_published", uri="eet://mart/phase3")

default_args = {
    "owner": "ida", "retries": 2, "retry_delay": timedelta(minutes=1),
    "on_failure_callback": pipeline_run_failure,
    "execution_timeout": timedelta(minutes=45),
}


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


def _run(etl_batch_id: str, sql_file: str) -> None:
    con = _open(etl_batch_id)
    try:
        T.run_sql_file(con, T.SQL_EET / sql_file)
    finally:
        con.close()


@dag(
    dag_id=DAG_ID,
    start_date=datetime(2026, 12, 1),
    schedule=[EET_ODS_ASSET, EET_STREAM_ASSET],
    catchup=False,
    default_args=default_args,
    tags=["phase3", "eet", "transform", "mart"],
)
def eet_transform():

    @task
    def start_run() -> str:
        ctx = get_current_context()
        dag_run = ctx["dag_run"]
        conf = dag_run.conf or {}
        etl_batch_id = "eet_" + datetime.now().strftime("%Y%m%dT%H%M%S")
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
        print(f"start_run: etl_batch_id={etl_batch_id}")
        return etl_batch_id

    @task(pool=POOL)
    def create_schema(etl_batch_id: str) -> None:
        _run(etl_batch_id, "eet_00_drop_legacy.sql")
        _run(etl_batch_id, "eet_01_schema.sql")
        print("create_schema: eet star schema ready")

    @task(pool=POOL)
    def copy_conformed(etl_batch_id: str) -> None:
        _run(etl_batch_id, "eet_28_conformed_reads.sql")
        print("copy_conformed: DimDate/Medicine/Location/Warehouse/Carrier/Plant/Batch materialised into eet")

    @task(pool=POOL)
    def setup_ods_and_validate(etl_batch_id: str) -> dict:
        con = _open(etl_batch_id)
        try:
            T.setup_eet_ods_views(con)
            T.run_sql_file(con, T.SQL_EET / "eet_10_validate.sql")
            n_new = con.execute("SELECT count(*) FROM stg.eet_new_rows").fetchone()[0]
            n_rej = con.execute("SELECT count(*) FROM stg.eet_rejected").fetchone()[0]
            n_val = con.execute("SELECT count(*) FROM stg.eet_valid_rows").fetchone()[0]
        finally:
            con.close()
        r = {"new_rows": n_new, "rejected": n_rej, "valid": n_val}
        print(f"setup_ods_and_validate: {r}")
        return r

    @task(pool=POOL)
    def build_dims(etl_batch_id: str) -> None:
        con = _open(etl_batch_id)
        try:
            T.setup_eet_ods_views(con)
            T.run_sql_file(con, T.SQL_EET / "eet_20_dims.sql")
        finally:
            con.close()
        print("build_dims: DimZone / DimDevice / DimVehicle extended")

    @task(pool=POOL)
    def load_thresholds(etl_batch_id: str) -> dict:
        con = _open(etl_batch_id)
        try:
            vals = T.load_eet_thresholds(con)
        finally:
            con.close()
        print(f"load_thresholds: {vals}")
        return vals

    @task(pool=POOL)
    def fact_sensor_reading(etl_batch_id: str) -> int:
        con = _open(etl_batch_id)
        try:
            T.setup_eet_ods_views(con)
            T.run_sql_file(con, T.SQL_EET / "eet_31_fact_sensor_reading.sql")
            n = con.execute('SELECT count(*) FROM eet."FactSensorReading"').fetchone()[0]
        finally:
            con.close()
        print(f"fact_sensor_reading: {n} rows total")
        return n

    @task(pool=POOL)
    def fact_thermal_hourly(etl_batch_id: str) -> int:
        con = _open(etl_batch_id)
        try:
            T.run_sql_file(con, T.SQL_EET / "eet_32_fact_thermal_hourly.sql")
            n = con.execute('SELECT count(*) FROM eet."FactThermalExposureHourly"').fetchone()[0]
        finally:
            con.close()
        print(f"fact_thermal_hourly: {n} hour-slots")
        return n

    @task(pool=POOL)
    def fact_excursion(etl_batch_id: str) -> int:
        con = _open(etl_batch_id)
        try:
            T.run_sql_file(con, T.SQL_EET / "eet_33_fact_excursion.sql")
            n = con.execute('SELECT count(*) FROM eet."FactExcursion"').fetchone()[0]
        finally:
            con.close()
        print(f"fact_excursion: {n} episodes")
        return n

    @task(pool=POOL)
    def fact_lot_monitoring(etl_batch_id: str) -> int:
        con = _open(etl_batch_id)
        try:
            T.run_sql_file(con, T.SQL_EET / "eet_34_fact_lot_monitoring.sql")
            n = con.execute('SELECT count(*) FROM eet."FactLotMonitoring"').fetchone()[0]
        finally:
            con.close()
        print(f"fact_lot_monitoring: {n} coverage rows")
        return n

    @task(pool=POOL)
    def data_tests(etl_batch_id: str) -> None:
        con = _open(etl_batch_id)
        try:
            T.setup_eet_ods_views(con)
            T.run_sql_file(con, T.SQL_EET / "eet_40_tests.sql")
            rows = con.execute(
                "SELECT test_id, test_name, actual, expected, status, note "
                "FROM stg.eet_test_results ORDER BY test_id").fetchall()
        finally:
            con.close()
        failed = []
        for tid, name, actual, exp, status, note in rows:
            print(f"  [{status}] {tid} {name}: actual={actual} expected={exp}  {note or ''}")
            if status == "FAIL":
                failed.append(tid)
        if failed:
            raise ValueError(f"EET data tests failed: {failed}")
        print(f"data_tests: {len(rows)} rows, no FAILs")

    @task(pool=POOL)
    def build_aggregates(etl_batch_id: str) -> dict:
        con = _open(etl_batch_id)
        try:
            T.run_sql_file(con, T.SQL_EET / "eet_50_aggregates.sql")
            sizes = con.execute(
                "SELECT table_name, estimated_size FROM duckdb_tables() "
                "WHERE schema_name = 'eet' AND table_name LIKE 'agg%'").fetchall()
        finally:
            con.close()
        out = {t: int(n) for t, n in sizes}
        print(f"build_aggregates: {out}")
        return out

    @task(pool=POOL)
    def export_partitions(etl_batch_id: str) -> dict:
        out = _duck_path().parent / "partitions" / "eet" / "fact_sensor_reading"
        out.parent.mkdir(parents=True, exist_ok=True)
        con = _open(etl_batch_id)
        try:
            con.execute(f"""
                COPY (
                    SELECT f.*, d."Year", d."Month"
                    FROM eet."FactSensorReading" f
                    JOIN eet."DimDate" d ON d."DateKey" = f."ReadingDateKey"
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

    @task(pool=POOL, outlets=[EET_MART_ASSET])
    def publish(etl_batch_id: str) -> list:
        out = publish_mart.publish(
            duckdb_path=_duck_path(), pg_dsn=_pg_dsn(),
            source_schema=DUCK_SCHEMA, target_schema=PG_SCHEMA)
        for r in out:
            print(f"  published {r['table']:<40} {r['rows']:>10,} rows  {r['seconds']:>7.3f}s")
        return out

    @task(pool=POOL)
    def regression_sdi_ier(etl_batch_id: str) -> dict:
        """Check SDI/IER row counts in DuckDB match Postgres mart/mart_ier."""
        con = _open(etl_batch_id)
        try:
            drift = {}
            for src, tgt in (("sdi", "mart"), ("ier", "mart_ier")):
                duck_counts = {t: con.execute(f'SELECT count(*) FROM {src}."{t}"').fetchone()[0]
                               for (t,) in con.execute(
                                   "SELECT table_name FROM information_schema.tables "
                                   "WHERE table_schema = ? AND table_type = 'BASE TABLE'",
                                   [src]).fetchall() if not t.startswith("seed_")}
                with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
                    pg_counts = {}
                    for t in duck_counts:
                        cur.execute("SELECT count(*) FROM information_schema.tables "
                                    "WHERE table_schema = %s AND table_name = %s", (tgt, t))
                        if cur.fetchone()[0] == 0:
                            continue
                        cur.execute(f'SELECT count(*) FROM {tgt}."{t}"')
                        pg_counts[t] = cur.fetchone()[0]
                src_drift = {t: (duck_counts[t], pg_counts.get(t))
                             for t in duck_counts if duck_counts[t] != pg_counts.get(t)}
                if src_drift:
                    drift[src] = src_drift
        finally:
            con.close()
        if drift:
            print(f"WARN: SDI/IER drift detected: {drift}")
        else:
            print("regression_sdi_ier: SDI and IER unchanged by EET")
        return drift

    @task(trigger_rule="all_done")
    def finish(etl_batch_id: str) -> None:
        with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
            cur.execute("""
                UPDATE meta.pipeline_run
                   SET finished_at = %s, status = 'SUCCESS'
                 WHERE etl_batch_id = %s AND status = 'RUNNING'
            """, (datetime.now(timezone.utc), etl_batch_id))
        print(f"finish: {etl_batch_id} closed")

    # Wiring
    b = start_run()
    cs = create_schema(b)
    cc = copy_conformed(b)
    v  = setup_ods_and_validate(b)
    d  = build_dims(b)
    th = load_thresholds(b)
    f1 = fact_sensor_reading(b)
    f2 = fact_thermal_hourly(b)
    f3 = fact_excursion(b)
    f4 = fact_lot_monitoring(b)
    dt = data_tests(b)
    ag = build_aggregates(b)
    ep = export_partitions(b)
    ck = checkpoint(b)
    pb = publish(b)
    rg = regression_sdi_ier(b)
    fn = finish(b)

    cs >> cc >> v >> d >> th >> f1 >> f2 >> f3 >> f4 >> dt >> ag >> ep >> ck >> pb >> rg >> fn


eet_transform()
