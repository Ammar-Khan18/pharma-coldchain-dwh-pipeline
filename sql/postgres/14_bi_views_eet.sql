-- =====================================================================
-- 14_bi_views_eet.sql — Power BI views over mart_eet.
-- Idempotent (DROP + CREATE). Re-applied by publish_mart.py on each publish.
-- =====================================================================

-- ---------- v_eet_shipment_otif (extends FactShipmentLine) ----------
DROP VIEW IF EXISTS mart_eet.v_eet_shipment_otif CASCADE;
CREATE VIEW mart_eet.v_eet_shipment_otif AS
SELECT
    s.*,
    CASE WHEN s."OnTimeCount" = 1 THEN 'Y' ELSE 'N' END AS "OTIF_OnTime_Computed",
    CASE WHEN s."InFullCount" = 1 THEN 'Y' ELSE 'N' END AS "OTIF_InFull_Computed",
    CASE WHEN s."OTIFCount"   = 1 THEN 'Y' ELSE 'N' END AS "OTIF_Overall_Computed",
    ROUND((s."FreightCostUSD" / NULLIF(s."DistanceMiles", 0))::numeric, 4) AS "FreightCostPerMileUSD"
FROM mart_ier."FactShipmentLine" s;

-- ---------- v_eet_excursion_zone ----------
DROP VIEW IF EXISTS mart_eet.v_eet_excursion_zone CASCADE;
CREATE VIEW mart_eet.v_eet_excursion_zone AS
SELECT
    a.*,
    d."FullDate"
FROM mart_eet.agg_excursion_heatmap_zone a
JOIN mart_eet."DimDate" d ON d."DateKey" = a."DateKey";

-- ---------- v_eet_excursion_vehicle ----------
DROP VIEW IF EXISTS mart_eet.v_eet_excursion_vehicle CASCADE;
CREATE VIEW mart_eet.v_eet_excursion_vehicle AS
SELECT
    a.*,
    d."FullDate"
FROM mart_eet.agg_excursion_heatmap_vehicle a
JOIN mart_eet."DimDate" d ON d."DateKey" = a."DateKey";

-- ---------- v_eet_carrier_otif ----------
DROP VIEW IF EXISTS mart_eet.v_eet_carrier_otif CASCADE;
CREATE VIEW mart_eet.v_eet_carrier_otif AS
SELECT * FROM mart_eet.agg_carrier_otif_month;

-- ---------- v_eet_lot_trace ----------
DROP VIEW IF EXISTS mart_eet.v_eet_lot_trace CASCADE;
CREATE VIEW mart_eet.v_eet_lot_trace AS
SELECT
    l."LotKey",
    l."WarehouseLotID",
    l.avg_mkt_c,
    l.total_minutes_out,
    l.excursion_count,
    l.critical_episodes,
    l.status,
    b."MedicineID",
    m."MedName" AS medicine_name,
    b."ProductionBatchID",
    b."ExpiryDate"
FROM mart_eet.agg_lot_cold_chain_status l
LEFT JOIN mart_eet."DimBatch"    b ON b."BatchKey"   = l."LotKey"
LEFT JOIN mart_eet."DimMedicine" m ON m."MedicineID" = b."MedicineID";

-- ---------- v_eet_kpi_latest ----------
DROP VIEW IF EXISTS mart_eet.v_eet_kpi_latest CASCADE;
CREATE VIEW mart_eet.v_eet_kpi_latest AS
SELECT
    (SELECT max("FullDate") FROM mart_eet."DimDate"
      WHERE "DateKey" IN (SELECT "ReadingDateKey" FROM mart_eet."FactSensorReading")
    )                                                            AS readings_as_of,
    (SELECT count(*)           FROM mart_eet."FactSensorReading") AS reading_rows,
    (SELECT count(*)           FROM mart_eet."FactExcursion")     AS excursion_episodes,
    (SELECT sum("MinutesOutOfRange")
       FROM mart_eet."FactThermalExposureHourly")                 AS minutes_out_of_range_total,
    (SELECT round(sum(CASE WHEN "OTIF_Overall_Computed" = 'Y' THEN 1 ELSE 0 END) * 100.0
                  / NULLIF(count(*), 0), 2)
       FROM mart_eet.v_eet_shipment_otif)                         AS otif_pct,
    (SELECT round(avg(avg_latency_sec)::NUMERIC, 2)
       FROM meta.stream_log WHERE mart = 'eet')                   AS stream_avg_latency_sec,
    (SELECT round(sum(events_inserted)::NUMERIC, 0)
       FROM meta.stream_log WHERE mart = 'eet')                   AS stream_events_total;

-- ---------- v_eet_recall_impact (Phase-4 preview) ----------
DROP VIEW IF EXISTS mart_eet.v_eet_recall_impact CASCADE;
CREATE VIEW mart_eet.v_eet_recall_impact AS
SELECT
    e."ExcursionKey",
    e."LotKey",
    l."ProductionBatchID",
    e."SeverityBand",
    e."EpisodeStartTimestamp",
    e."EpisodeEndTimestamp",
    (SELECT count(*)
       FROM ods.pharmacy_sales ps
      WHERE ps."ProductionBatchID" = l."ProductionBatchID")  AS packs_dispensed_from_lot
FROM mart_eet."FactExcursion" e
LEFT JOIN mart_eet."DimBatch" l ON l."BatchKey" = e."LotKey";

GRANT SELECT ON ALL TABLES IN SCHEMA mart_eet TO bi_reader;
