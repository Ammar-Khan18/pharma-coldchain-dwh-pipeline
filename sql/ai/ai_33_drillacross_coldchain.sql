-- =====================================================================
-- ai_33_drillacross_coldchain.sql — COLD CHAIN, reduced to the shared grain,
-- and the batch-level risk flag the decision rules depend on.
-- File: sql/ai/ai_33_drillacross_coldchain.sql
--
-- Shared grain: DurableMedicineKey x WarehouseKey x DateKey.
--
-- WHAT "LOT" MEANS HERE. eet's "LotKey" is ier."DimBatch"."BatchKey" (see
-- sql/eet/eet_31_fact_sensor_reading.sql line 85: COALESCE(lot."BatchKey", -1)
-- AS "LotKey"). So the cold-chain risk flag is raised on a PRODUCTION BATCH,
-- and ier."FactInventorySnapshot"."BatchKey" is what it joins to. There is no
-- DimLot in either mart.
--
-- THE FLAG (config/ai_thresholds.yaml, section 5)
--   A batch is COLD-CHAIN FLAGGED on a day when, inside the trailing
--   coldchain_flag_window_days, it either
--     * saw an excursion at or above coldchain_flag_min_severity (Major), or
--     * accumulated more than coldchain_flag_degree_minutes (120 degC-min)
--       outside range,
--   and it is a QUARANTINE CANDIDATE at quarantine_candidate_min_severity
--   (Critical).
--
-- Stock in an UNINSTRUMENTED zone is deliberately NOT flagged -- there is no
-- evidence either way -- but it is counted and published as its own KPI,
-- because unmonitored cold-chain stock is itself a compliance exposure. Only
-- 24 of 84 storage zones are instrumented (28.6 %).
--
-- Rebuilt every run. Idempotent.
-- =====================================================================

-- --- thermal exposure, summed to the grain ------------------------------
CREATE OR REPLACE TABLE stg._ai_da_thermal AS
SELECT v."DurableMedicineKey",
       v."WarehouseKey",
       v."DateKey",
       sum(v."ReadingsCount")        AS "ReadingsCount",
       sum(v."ReadingsOutOfRange")   AS "ReadingsOutOfRange",
       sum(v."MinutesOutOfRange")    AS "MinutesOutOfRange",
       sum(v."DegreeMinutes")        AS "DegreeMinutes",
       sum(v."DoorOpenCount")        AS "DoorOpenCount",
       min(v."MinTempC")             AS "MinTempC",
       max(v."MaxTempC")             AS "MaxTempC",
       max(v."PeakDeviationC")       AS "PeakDeviationC"
FROM ai.v_fact_thermal_hourly v
WHERE v."DateKey" <> -1 AND v."WarehouseKey" > 0
GROUP BY 1, 2, 3;

-- --- excursion episodes, by the day the episode STARTED -----------------
CREATE OR REPLACE TABLE stg._ai_da_excursion AS
SELECT v."DurableMedicineKey",
       v."WarehouseKey",
       v."EpisodeStartDateKey"                      AS "DateKey",
       count(*)                                     AS "Excursions",
       count(DISTINCT v."LotKey")                   AS "BatchesWithExcursion",
       count(*) FILTER (WHERE v."SeverityBand" = 'Minor')     AS "ExcursionsMinor",
       count(*) FILTER (WHERE v."SeverityBand" = 'Major')     AS "ExcursionsMajor",
       count(*) FILTER (WHERE v."SeverityBand" = 'Critical')  AS "ExcursionsCritical",
       sum(v."DurationMinutes")                     AS "ExcursionMinutes",
       sum(v."DegreeMinutes_Episode")               AS "ExcursionDegreeMinutes",
       max(v."PeakDeviationC")                      AS "MaxPeakDeviationC"
FROM ai.v_fact_excursion v
WHERE v."EpisodeStartDateKey" <> -1 AND v."WarehouseKey" > 0
GROUP BY 1, 2, 3;

-- --- monitoring coverage ------------------------------------------------
CREATE OR REPLACE TABLE stg._ai_da_monitoring AS
SELECT v."DurableMedicineKey",
       v."WarehouseKey",
       v."DateKey",
       count(DISTINCT v."LotKey")   AS "BatchesMonitored",
       count(DISTINCT v."DeviceKey") AS "DevicesReporting",
       sum(v."ReadingsCount")       AS "MonitoringReadings"
FROM ai.v_fact_lot_monitoring v
WHERE v."DateKey" <> -1 AND v."WarehouseKey" > 0
GROUP BY 1, 2, 3;

-- --- the batch-day risk flag -------------------------------------------
-- A cross join of (batch, day) against the excursions inside the trailing
-- window. Restricted to the spine's day window and to batches that actually
-- hold stock, so it stays bounded.
CREATE OR REPLACE TABLE stg._ai_batch_risk_day AS
WITH thr AS (
    SELECT coldchain_flag_window_days      AS win,
           coldchain_flag_degree_minutes   AS dm_limit,
           coldchain_flag_min_severity     AS min_sev,
           quarantine_candidate_min_severity AS q_sev
    FROM stg._ai_thresholds
),
sev_rank AS (
    -- Minor < Major < Critical, so a configured band can be compared with >=
    SELECT 'Minor' AS band, 1 AS rk
    UNION ALL SELECT 'Major', 2
    UNION ALL SELECT 'Critical', 3
),
batch_days AS (
    SELECT DISTINCT "BatchKey", "DateKey" FROM stg._ai_stock_batch_day
),
episodes AS (
    SELECT e."LotKey" AS "BatchKey",
           d."FullDate"            AS episode_date,
           COALESCE(sr.rk, 0)      AS sev_rk,
           e."DegreeMinutes_Episode" AS dm
    FROM ai.v_fact_excursion e
    JOIN ai."DimDate" d ON d."DateKey" = e."EpisodeStartDateKey"
    LEFT JOIN sev_rank sr ON sr.band = e."SeverityBand"
    WHERE e."LotKey" <> -1 AND e."EpisodeStartDateKey" <> -1
)
SELECT bd."BatchKey",
       bd."DateKey",
       count(ep."BatchKey")                                     AS "ExcursionsInWindow",
       COALESCE(max(ep.sev_rk), 0)                              AS "MaxSeverityRank",
       COALESCE(sum(ep.dm), 0)                                  AS "DegreeMinutesInWindow",
       -- flagged: severity at or above the configured band, OR enough
       -- cumulative degree-minutes
       (COALESCE(max(ep.sev_rk), 0)
            >= (SELECT COALESCE(max(rk), 2) FROM sev_rank, thr
                WHERE sev_rank.band = thr.min_sev)
        OR COALESCE(sum(ep.dm), 0) > (SELECT dm_limit FROM thr))  AS "ColdChainFlagged",
       (COALESCE(max(ep.sev_rk), 0)
            >= (SELECT COALESCE(max(rk), 3) FROM sev_rank, thr
                WHERE sev_rank.band = thr.q_sev))                AS "QuarantineCandidate"
FROM batch_days bd
JOIN ai."DimDate" d ON d."DateKey" = bd."DateKey"
LEFT JOIN episodes ep
       ON ep."BatchKey" = bd."BatchKey"
      AND ep.episode_date <= d."FullDate"
      AND ep.episode_date > d."FullDate" - CAST((SELECT win FROM thr) AS INTEGER)
GROUP BY 1, 2;

-- --- roll the batch flag up to the shared grain -------------------------
CREATE OR REPLACE TABLE stg._ai_da_coldchain_stock AS
SELECT s."DurableMedicineKey",
       s."WarehouseKey",
       s."DateKey",
       sum(CASE WHEN r."ColdChainFlagged"    THEN s."OnHandPacks"    ELSE 0 END)
           AS "ColdChainFlaggedPacks",
       sum(CASE WHEN r."ColdChainFlagged"    THEN s."ValueAtCostUSD" ELSE 0 END)
           AS "ColdChainFlaggedValueUSD",
       sum(CASE WHEN r."QuarantineCandidate" THEN s."OnHandPacks"    ELSE 0 END)
           AS "QuarantineCandidatePacks",
       sum(CASE WHEN r."QuarantineCandidate" THEN s."ValueAtCostUSD" ELSE 0 END)
           AS "QuarantineCandidateValueUSD",
       count(DISTINCT CASE WHEN r."ColdChainFlagged" THEN s."BatchKey" END)
           AS "ColdChainFlaggedBatches"
FROM stg._ai_stock_batch_day s
LEFT JOIN stg._ai_batch_risk_day r
       ON r."BatchKey" = s."BatchKey" AND r."DateKey" = s."DateKey"
GROUP BY 1, 2, 3;

-- --- stock in zones nobody is watching ----------------------------------
-- Not flagged (no evidence), but counted: see the header.
CREATE OR REPLACE TABLE stg._ai_da_unmonitored AS
WITH instrumented AS (
    SELECT DISTINCT "StorageZoneID" FROM eet."DimZone" WHERE "ZoneKey" <> -1
)
SELECT v."DurableMedicineKey",
       v."WarehouseKey",
       v."SnapshotDateKey"           AS "DateKey",
       sum(v."ClosingQuantityPacks") AS "UnmonitoredZonePacks",
       sum(v."ValueAtCostUSD")       AS "UnmonitoredZoneValueUSD"
FROM ai.v_fact_inventory_snapshot v
JOIN ier."DimStorageZone" z ON z."StorageZoneKey" = v."StorageZoneKey"
WHERE v."SnapshotDateKey" <> -1 AND v."WarehouseKey" > 0
  AND z."StorageZoneID" NOT IN (SELECT "StorageZoneID" FROM instrumented)
GROUP BY 1, 2, 3;
