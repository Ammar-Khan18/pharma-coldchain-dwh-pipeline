"""
eet_query  —  Phase 3 (EET) query benchmark DAG.

Runs each business query in BASE (fact-scan) and AGG (pre-aggregate)
variants, verifies the row-level match (with the IER float tolerance so
rounding doesn't fail the demo), logs timings to meta.query_log.
"""
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg2
from airflow.sdk import Asset, Connection, Variable, dag, task

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "transform"))
import transform_lib as T  # noqa: E402

DAG_ID = "eet_query"
PHASE  = "P3_EET"
EET_MART_ASSET = Asset(name="eet_mart_published", uri="eet://mart/phase3")

default_args = {"owner": "ida", "retries": 1,
                "retry_delay": timedelta(minutes=1),
                "execution_timeout": timedelta(minutes=10)}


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


# Four business widgets, each with a base + agg variant.
WIDGETS = [
    {
        "id": "e1_excursion_minutes_zone_month",
        "name": "Excursion minutes per zone per month",
        "base": """
            SELECT z."WarehouseID", z."StorageZoneID",
                   d."Year", d."Month",
                   sum(CASE WHEN f."BreachFlag_Computed" = 'Y' THEN 1 ELSE 0 END) breach_cnt,
                   count(*) readings
              FROM eet."FactSensorReading" f
              JOIN eet."DimDate" d ON d."DateKey" = f."ReadingDateKey"
              JOIN eet."DimZone" z ON z."ZoneKey" = f."ZoneKey"
             WHERE z."ZoneKey" <> -1
             GROUP BY z."WarehouseID", z."StorageZoneID", d."Year", d."Month"
             ORDER BY 1,2,3,4
        """,
        "agg": """
            SELECT z."WarehouseID", z."StorageZoneID",
                   d."Year", d."Month",
                   sum(a.readings_out_of_range) breach_cnt,
                   sum(a.readings) readings
              FROM eet.agg_excursion_heatmap_zone a
              JOIN eet."DimDate" d ON d."DateKey" = a."DateKey"
              JOIN eet."DimZone" z ON z."ZoneKey" = a."ZoneKey"
             GROUP BY z."WarehouseID", z."StorageZoneID", d."Year", d."Month"
             ORDER BY 1,2,3,4
        """,
    },
    {
        "id": "e2_carrier_otif_month",
        "name": "Carrier OTIF% per month",
        "base": """
            SELECT c."CarrierID",
                   strftime(strptime(CAST(s."DispatchDateKey" AS VARCHAR), '%Y%m%d'), '%Y-%m') ym,
                   sum(s."OTIFCount")*100.0/count(*) otif
              FROM ier."FactShipmentLine" s
              JOIN ier."DimCarrier" c ON c."CarrierKey" = s."CarrierKey"
             GROUP BY 1,2
             ORDER BY 1,2
        """,
        "agg": """
            SELECT "CarrierID", year_month ym, otif_pct otif
              FROM eet.agg_carrier_otif_month
             ORDER BY "CarrierID", year_month
        """,
    },
    {
        "id": "e3_lot_status",
        "name": "Lot cold-chain status",
        "base": """
            SELECT h."LotKey",
                   sum(h."MinutesOutOfRange") total_min_out,
                   (SELECT count(*) FROM eet."FactExcursion" e WHERE e."LotKey" = h."LotKey") episodes
              FROM eet."FactThermalExposureHourly" h
             WHERE h."LotKey" <> -1
             GROUP BY h."LotKey"
             ORDER BY h."LotKey" LIMIT 100
        """,
        "agg": """
            SELECT "LotKey", total_minutes_out total_min_out, excursion_count episodes
              FROM eet.agg_lot_cold_chain_status
             ORDER BY "LotKey" LIMIT 100
        """,
    },
    {
        "id": "e4_vehicle_excursion_day",
        "name": "Excursion minutes per vehicle per day",
        "base": """
            SELECT v."ShipmentID", d."FullDate",
                   sum(CASE WHEN f."BreachFlag_Computed"='Y' THEN 1 ELSE 0 END) breaches
              FROM eet."FactSensorReading" f
              JOIN eet."DimDate" d ON d."DateKey" = f."ReadingDateKey"
              JOIN eet."DimVehicle" v ON v."VehicleKey" = f."VehicleKey"
             WHERE v."VehicleKey" NOT IN (-1,-2)
             GROUP BY 1,2
             ORDER BY 1,2 LIMIT 200
        """,
        "agg": """
            SELECT v."ShipmentID", d."FullDate",
                   sum(a.readings_out_of_range) breaches
              FROM eet.agg_excursion_heatmap_vehicle a
              JOIN eet."DimDate" d ON d."DateKey" = a."DateKey"
              JOIN eet."DimVehicle" v ON v."VehicleKey" = a."VehicleKey"
             GROUP BY 1,2 ORDER BY 1,2 LIMIT 200
        """,
    },
    {
        # WBS 5.4.3 - batch traceability lookup: per production batch, the
        # cold-chain verdict a QA user needs before release/recall.  BASE
        # rebuilds it from the hourly + excursion facts; AGG reads the
        # pre-computed lot status table.  The full journey (release ->
        # dispatch -> delivery -> receipt -> excursions) is served by
        # mart_eet.v_eet_batch_journey / sql/queries/eet_e5_batch_traceability.sql.
        "id": "e5_batch_traceability",
        "name": "Batch traceability lookup (cold-chain verdict per batch)",
        "base": """
            WITH h AS (
                SELECT "LotKey", sum("MinutesOutOfRange") mins
                  FROM eet."FactThermalExposureHourly"
                 WHERE "LotKey" <> -1
                 GROUP BY 1),
            e AS (
                SELECT "LotKey", count(*) n,
                       sum(CASE WHEN "SeverityBand" = 'Critical' THEN 1 ELSE 0 END) crit
                  FROM eet."FactExcursion"
                 WHERE "LotKey" <> -1
                 GROUP BY 1)
            SELECT b."ProductionBatchID",
                   coalesce(e.n, 0)    excursions,
                   coalesce(e.crit, 0) critical,
                   CAST(h.mins AS DOUBLE) minutes_out,
                   CASE WHEN coalesce(e.crit, 0) > 0 OR h.mins > 120 THEN 'Quarantine candidate'
                        WHEN coalesce(e.n, 0) > 0 OR h.mins > 15     THEN 'At risk'
                        ELSE 'Compliant' END status
              FROM h
              LEFT JOIN e USING ("LotKey")
              JOIN eet."DimBatch" b ON b."BatchKey" = h."LotKey"
             ORDER BY 1
        """,
        "agg": """
            SELECT "WarehouseLotID", excursion_count, critical_episodes,
                   CAST(total_minutes_out AS DOUBLE), status
              FROM eet.agg_lot_cold_chain_status
             WHERE "WarehouseLotID" IS NOT NULL
             ORDER BY 1
        """,
    },
]


def _timed(con, sql: str) -> tuple[int, float, list]:
    t0 = time.time()
    rows = con.execute(sql).fetchall()
    return len(rows), (time.time() - t0) * 1000, rows


def _match(a: list, b: list, tol: float = 0.011) -> bool:
    if len(a) != len(b):
        return False
    for ra, rb in zip(a, b):
        if len(ra) != len(rb):
            return False
        for xa, xb in zip(ra, rb):
            if isinstance(xa, float) or isinstance(xb, float):
                try:
                    if abs(float(xa or 0) - float(xb or 0)) > tol:
                        return False
                except Exception:
                    if xa != xb:
                        return False
            elif xa != xb:
                return False
    return True


@dag(
    dag_id=DAG_ID, start_date=datetime(2026, 12, 1),
    schedule=[EET_MART_ASSET], catchup=False, default_args=default_args,
    tags=["phase3", "eet", "query"],
)
def eet_query():

    @task(pool="duckdb_writer")
    def run_widgets() -> list:
        con = T.open_duck(pg_dsn=_pg_dsn(), duck_path=_duck_path())
        try:
            results = []
            for w in WIDGETS:
                base_rows, base_ms, base_data = _timed(con, w["base"])
                agg_rows,  agg_ms,  agg_data  = _timed(con, w["agg"])
                ok = _match(base_data, agg_data)
                print(f"  {w['id']:<35} base {base_ms:7.1f} ms ({base_rows} rows)  "
                      f"agg {agg_ms:7.1f} ms ({agg_rows} rows)  match={ok}")
                results.append({"id": w["id"], "base_ms": base_ms,
                                "agg_ms": agg_ms, "base_rows": base_rows,
                                "agg_rows": agg_rows, "match": ok})
            # Log to Postgres meta.query_log (mart='eet')
            with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
                for r in results:
                    cur.execute("""
                        INSERT INTO meta.query_log
                           (mart, widget, optimized, duration_ms, rows_returned, status)
                        VALUES ('eet', %s, FALSE, %s, %s, 'SUCCESS'),
                               ('eet', %s, TRUE,  %s, %s, 'SUCCESS')
                    """, (r["id"], r["base_ms"], r["base_rows"],
                          r["id"], r["agg_ms"],  r["agg_rows"]))
        finally:
            con.close()
        bad = [r["id"] for r in results if not r["match"]]
        if bad:
            raise ValueError(f"base/agg disagreement on widgets: {bad}")
        return results

    run_widgets()


eet_query()
