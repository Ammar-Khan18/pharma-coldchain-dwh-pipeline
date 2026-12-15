-- =====================================================================
-- ai_43_bridge_recall_impact.sql — fact 14, the recall bridge.
-- File: sql/ai/ai_43_bridge_recall_impact.sql
--
-- Grain: excursion episode x batch x warehouse x pharmacy x sale day.
-- Type:  FACTLESS FACT (a coverage bridge). It records that a relationship
--        EXISTS: this cold-chain episode touched this batch, and packs from
--        that batch were sold at this pharmacy on this day. The packs and the
--        money are carried as additive measures so the exposure can be totalled,
--        but the row's reason for existing is the link itself.
--
-- THE QUESTION IT ANSWERS, which no single mart can:
--   "A Major excursion was found on batch X. Which pharmacies dispensed packs
--    from that batch after it happened, how many, and what is it worth?"
--   07 knows the excursion. 02/03/04 know the batch. 05 knows the pharmacy.
--   Only the constellation joins all three -- and only because conformance fix
--   F1 put "ProductionBatchID" on the sales fact.
--
-- WHY "AFTER IT HAPPENED". A sale that completed BEFORE the episode started is
-- not exposed by it, so the join is restricted to sale dates on or after the
-- episode start. Sales of the same batch before the episode are counted
-- separately as "PriorSalePacks" on the episode summary, because a recall
-- investigation wants both numbers and must not confuse them.
--
-- Rebuilt every run. Idempotent.
-- =====================================================================
CREATE OR REPLACE TABLE ai."BridgeRecallImpact" AS
WITH episodes AS (
    SELECT e."ExcursionKey",
           e."LotKey"            AS "BatchKey",   -- eet's LotKey IS ier's BatchKey
           e."MedicineKey"       AS "ExcursionMedicineKey",
           e."WarehouseKey",
           e."ZoneKey", e."VehicleKey", e."CarrierKey", e."DeviceKey",
           e."SeverityKey", e."SeverityBand", e."BreachKindKey",
           e."EpisodeStartDateKey", e."EpisodeEndDateKey",
           e."EpisodeStartTimestamp", e."EpisodeEndTimestamp",
           e."DurationMinutes", e."DegreeMinutes_Episode", e."PeakDeviationC",
           e."AlertedFlag"
    FROM eet."FactExcursion" e
    WHERE e."LotKey" <> -1
      AND e."SeverityBand" IN (
            SELECT coldchain_flag_min_severity FROM stg._ai_thresholds
            UNION ALL
            SELECT quarantine_candidate_min_severity FROM stg._ai_thresholds)
),
batch AS (
    SELECT b."BatchKey", b."ProductionBatchID", b."MedicineID",
           b."ExpiryDate", b."BatchStatus",
           COALESCE(dmd."DurableMedicineKey", -1) AS "DurableMedicineKey"
    FROM ier."DimBatch" b
    LEFT JOIN ai."DimMedicineDurable" dmd ON dmd."MedicineID" = b."MedicineID"
),
sales AS (
    SELECT s."ProductionBatchID", s."DateKey", s."PharmacyKey", s."MedicineKey",
           sum(s."QuantitySold")  AS packs,
           sum(s."NetSales")      AS net_sales,
           count(*)               AS txns
    FROM sdi."FactPharmacySales" s
    WHERE s."ProductionBatchID" IS NOT NULL AND s."DateKey" <> -1
    GROUP BY 1, 2, 3, 4
)
SELECT
    ep."ExcursionKey",
    b."BatchKey",
    b."ProductionBatchID",
    b."DurableMedicineKey",
    sa."MedicineKey"                AS "SaleMedicineKey",
    ep."ExcursionMedicineKey",
    ep."WarehouseKey",
    sa."PharmacyKey",
    sa."DateKey"                    AS "SaleDateKey",
    ep."EpisodeStartDateKey",
    ep."EpisodeEndDateKey",
    ep."SeverityKey", ep."SeverityBand", ep."BreachKindKey",
    ep."ZoneKey", ep."VehicleKey", ep."CarrierKey", ep."DeviceKey",
    ep."DurationMinutes", ep."DegreeMinutes_Episode", ep."PeakDeviationC",
    ep."AlertedFlag",
    b."ExpiryDate", b."BatchStatus",
    -- additive exposure measures
    sa.packs                        AS "ExposedPacks",
    sa.net_sales                    AS "ExposedNetSalesUSD",
    sa.txns                         AS "ExposedTransactions",
    -- how long after the episode the pack went out of the door
    datediff('day', ds."FullDate", dsale."FullDate")::INTEGER AS "DaysAfterEpisode",
    1 AS "LinkCount"                -- the factless fact's count: rows ARE the fact
FROM episodes ep
JOIN batch b   ON b."BatchKey" = ep."BatchKey"
JOIN sales sa  ON sa."ProductionBatchID" = b."ProductionBatchID"
LEFT JOIN ai."DimDate" ds    ON ds."DateKey" = ep."EpisodeStartDateKey"
LEFT JOIN ai."DimDate" dsale ON dsale."DateKey" = sa."DateKey"
WHERE sa."DateKey" >= ep."EpisodeStartDateKey";

-- One row per episode, for the recall screen. Built as a VIEW and then
-- materialised as a TABLE of the same shape: serving/publish_mart.py copies
-- BASE TABLEs only, so a view here would never reach Power BI.
-- One row per episode, for the recall screen: the headline numbers plus the
-- sales that happened BEFORE the episode, which are NOT exposure and are kept
-- apart on purpose.
CREATE OR REPLACE VIEW ai.v_recall_episode_summary AS
WITH after AS (
    SELECT "ExcursionKey", "BatchKey", "ProductionBatchID", "DurableMedicineKey",
           "WarehouseKey", "SeverityBand", "EpisodeStartDateKey",
           count(DISTINCT "PharmacyKey") AS "PharmaciesAffected",
           count(DISTINCT "SaleDateKey") AS "SaleDaysAffected",
           sum("ExposedPacks")           AS "ExposedPacks",
           sum("ExposedNetSalesUSD")     AS "ExposedNetSalesUSD",
           sum("ExposedTransactions")    AS "ExposedTransactions",
           min("DaysAfterEpisode")       AS "FirstSaleDaysAfterEpisode",
           max("DaysAfterEpisode")       AS "LastSaleDaysAfterEpisode"
    FROM ai."BridgeRecallImpact"
    GROUP BY 1, 2, 3, 4, 5, 6, 7
),
before AS (
    SELECT e."ExcursionKey", sum(s."QuantitySold") AS "PriorSalePacks"
    FROM eet."FactExcursion" e
    JOIN ier."DimBatch" b ON b."BatchKey" = e."LotKey"
    JOIN sdi."FactPharmacySales" s
      ON s."ProductionBatchID" = b."ProductionBatchID"
     AND s."DateKey" < e."EpisodeStartDateKey"
    WHERE e."LotKey" <> -1
    GROUP BY 1
)
SELECT a.*,
       COALESCE(bf."PriorSalePacks", 0) AS "PriorSalePacks",
       l."CurrentOnHandPacks"           AS "StillInStockPacks",
       l."LifecycleStage"
FROM after a
LEFT JOIN before bf ON bf."ExcursionKey" = a."ExcursionKey"
LEFT JOIN ai."FactBatchLifecycle" l ON l."BatchKey" = a."BatchKey";

CREATE OR REPLACE TABLE ai.recall_episode_summary AS
SELECT * FROM ai.v_recall_episode_summary;
