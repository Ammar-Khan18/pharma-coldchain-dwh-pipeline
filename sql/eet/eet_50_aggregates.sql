-- =====================================================================
-- eet_50_aggregates.sql  —  the four EET aggregates (idempotent).
--
-- agg_excursion_heatmap_zone     — Page 1 (zone x hour heatmap)
-- agg_excursion_heatmap_vehicle  — Page 2 (vehicle x hour heatmap)
-- agg_carrier_otif_month         — Page 3 (carrier OTIF scorecard)
-- agg_lot_cold_chain_status      — Page 4 (traceability page)
-- =====================================================================

-- ------- agg_excursion_heatmap_zone -----------------------------------
CREATE OR REPLACE TABLE eet.agg_excursion_heatmap_zone AS
SELECT
    h."DateKey",
    h."HourOfDay",
    h."ZoneKey",
    z."ZoneNaturalKey",
    z."WarehouseID",
    z."ZoneType",
    sum(h."ReadingsCount")       AS readings,
    sum(h."ReadingsOutOfRange")  AS readings_out_of_range,
    sum(h."MinutesOutOfRange")   AS minutes_out_of_range,
    sum(h."DegreeMinutes")       AS degree_minutes,
    max(h."PeakDeviationC")      AS peak_deviation_c,
    avg(h."AvgTempC")            AS avg_temp_c
FROM eet."FactThermalExposureHourly" h
JOIN eet."DimZone" z USING ("ZoneKey")
WHERE z."ZoneKey" <> -1
GROUP BY 1, 2, 3, 4, 5, 6;

-- ------- agg_excursion_heatmap_vehicle --------------------------------
CREATE OR REPLACE TABLE eet.agg_excursion_heatmap_vehicle AS
SELECT
    h."DateKey",
    h."HourOfDay",
    h."VehicleKey",
    v."ShipmentID",
    v."CarrierID",
    v."TransportMode",
    sum(h."ReadingsCount")       AS readings,
    sum(h."ReadingsOutOfRange")  AS readings_out_of_range,
    sum(h."MinutesOutOfRange")   AS minutes_out_of_range,
    sum(h."DegreeMinutes")       AS degree_minutes,
    max(h."PeakDeviationC")      AS peak_deviation_c,
    avg(h."AvgTempC")            AS avg_temp_c
FROM eet."FactThermalExposureHourly" h
JOIN eet."DimVehicle" v USING ("VehicleKey")
WHERE v."VehicleKey" NOT IN (-1, -2)
GROUP BY 1, 2, 3, 4, 5, 6;

-- ------- agg_carrier_otif_month ---------------------------------------
-- Uses IER's FactShipmentLine since 03 is already modelled there.
-- Reads ier.* in the same DuckDB file (read-only join is fine).
CREATE OR REPLACE TABLE eet.agg_carrier_otif_month AS
WITH ship AS (
    SELECT
        c."CarrierID",
        c."CarrierName",
        strftime(strptime(CAST(s."DispatchDateKey" AS VARCHAR), '%Y%m%d'), '%Y-%m') AS ym,
        CASE WHEN s."OnTimeCount" = 1 THEN 'Y' ELSE 'N' END AS ontime_calc,
        CASE WHEN s."InFullCount" = 1 THEN 'Y' ELSE 'N' END AS infull_calc,
        CASE WHEN s."OTIFCount"   = 1 THEN 'Y' ELSE 'N' END AS otif_calc,
        s."FreightCostUSD",
        s."ShippedQuantityPacks",
        s."DistanceMiles"
    FROM ier."FactShipmentLine" s
    JOIN ier."DimCarrier" c ON c."CarrierKey" = s."CarrierKey"
)
SELECT
    ym AS year_month,
    "CarrierID",
    "CarrierName",
    count(*)                                                  AS shipments,
    sum(CASE WHEN ontime_calc = 'Y' THEN 1 ELSE 0 END) * 100.0
      / NULLIF(count(*), 0)                                   AS on_time_pct,
    sum(CASE WHEN infull_calc = 'Y' THEN 1 ELSE 0 END) * 100.0
      / NULLIF(count(*), 0)                                   AS in_full_pct,
    sum(CASE WHEN ontime_calc = 'Y' AND infull_calc = 'Y' THEN 1 ELSE 0 END) * 100.0
      / NULLIF(count(*), 0)                                   AS otif_pct,
    sum("FreightCostUSD")                                     AS total_freight_cost_usd,
    sum("FreightCostUSD") / NULLIF(sum("ShippedQuantityPacks"), 0)
                                                              AS cost_per_pack,
    sum("FreightCostUSD") / NULLIF(sum("DistanceMiles"), 0)
                                                              AS cost_per_mile
FROM ship
GROUP BY ym, "CarrierID", "CarrierName";

-- ------- agg_lot_cold_chain_status ------------------------------------
CREATE OR REPLACE TABLE eet.agg_lot_cold_chain_status AS
WITH per_lot AS (
    SELECT
        h."LotKey",
        sum(h."MinutesOutOfRange") AS total_minutes_out,
        sum(h."ReadingsOutOfRange") AS total_readings_out,
        sum(h."ReadingsCount")      AS total_readings,
        avg(h."MKT_C")              AS avg_mkt_c,
        max(h."PeakDeviationC")     AS peak_deviation,
        count(DISTINCT h."DateKey") AS days_monitored
    FROM eet."FactThermalExposureHourly" h
    WHERE h."LotKey" <> -1
    GROUP BY h."LotKey"
),
episodes AS (
    SELECT "LotKey", count(*) AS excursion_count,
           sum(CASE WHEN "SeverityBand" = 'Critical' THEN 1 ELSE 0 END) crit_cnt
    FROM eet."FactExcursion"
    WHERE "LotKey" <> -1
    GROUP BY "LotKey"
)
SELECT
    p."LotKey",
    b."ProductionBatchID" AS "WarehouseLotID",  -- lot grain is ProductionBatchID in this build
    p.total_minutes_out,
    p.total_readings_out,
    p.total_readings,
    coalesce(p.avg_mkt_c, 0)         AS avg_mkt_c,
    p.peak_deviation,
    coalesce(e.excursion_count, 0)   AS excursion_count,
    coalesce(e.crit_cnt, 0)          AS critical_episodes,
    CASE WHEN coalesce(e.crit_cnt, 0) > 0
              OR p.total_minutes_out > 120
         THEN 'Quarantine candidate'
         WHEN coalesce(e.excursion_count, 0) > 0
              OR p.total_minutes_out > 15
         THEN 'At risk'
         ELSE 'Compliant' END AS status
FROM per_lot p
LEFT JOIN episodes e USING ("LotKey")
LEFT JOIN eet."DimBatch" b ON b."BatchKey" = p."LotKey";
