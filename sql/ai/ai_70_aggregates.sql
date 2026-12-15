-- =====================================================================
-- ai_70_aggregates.sql — the five aggregates (design section 8.1).
-- File: sql/ai/ai_70_aggregates.sql
--
-- These are what the dashboards and Power BI read. ai."FactInventoryPosition360"
-- is half a million rows at day grain; no BI tool should scan it to draw a card.
-- Each aggregate is small, pre-joined to the attributes its page needs, and
-- published to Postgres as mart_ai for bi_reader.
--
-- They are DERIVED, never independently computed: every one reads fact 11, 12,
-- 13 or the bridge, so an aggregate cannot drift away from the fact it
-- summarises. Test AI-T10 re-derives two of them from the facts and compares.
--
-- Rebuilt every run. Idempotent.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. agg_360_medicine_status — the as-of position. ONE ROW PER
--    (durable medicine, warehouse) on the latest day in the window.
--    This is the Overview page and the Action List.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE ai.agg_360_medicine_status AS
SELECT
    p."DateKey", p."FullDate",
    p."DurableMedicineKey", m."MedicineID", m."MedName", m."TherapeuticClass",
    m."DiseaseCategory", m."ColdChainFlag", m."ControlledMedFlag",
    m."CurrentPresClass",
    p."WarehouseKey", w."WarehouseID", w."WarehouseName", w."ColdChainCapableFlag", w."ColdZoneCount",
    p."OnHandPacks", p."AvailableForDecision", p."QuarantinePacks",
    p."InTransitPacks", p."ValueAtCostUSD",
    p."AvgDailyDemand30", p."Demand30Packs", p."DaysObserved30",
    p."DemandStdDev90", p."SafetyStockPacks", p."ReorderPointPacks",
    p."DaysOfCover", p."DaysOfCoverWithInbound", p."NetworkMaxDaysOfCover",
    p."SuggestedReorderPacks", p."ProjectedStockoutDate",
    p."NearExpiry30Packs", p."NearExpiry90Packs", p."NearExpiry90ValueUSD",
    p."MinDaysToExpiry", p."ExpiryWasteRiskPacks", p."FEFOCompliancePct",
    p."ColdChainFlaggedPacks", p."ColdChainFlaggedValueUSD",
    p."QuarantineCandidatePacks", p."QuarantineCandidateValueUSD",
    p."UnmonitoredZonePacks", p."UnmonitoredZoneValueUSD",
    p."IsStockoutFlag", p."IsBelowReorderPointFlag", p."IsOverstockFlag",
    p."IsExpiryRiskFlag", p."IsColdChainQuarantineFlag",
    p."HasEnoughHistoryFlag", p."IsCarriedFlag",
    p."ActionFlag", p."ActionReason",
    -- the money each action is about, so a card can show value and not just a count
    CASE p."ActionFlag"
        WHEN 'Quarantine & investigate' THEN p."QuarantineCandidateValueUSD"
        WHEN 'Push sales / redistribute' THEN p."NearExpiry90ValueUSD"
        WHEN 'Reduce orders'            THEN p."ValueAtCostUSD"
        ELSE p."ValueAtCostUSD"
    END AS "ActionValueUSD",
    ap.seq AS "ActionPriority"
FROM ai."FactInventoryPosition360" p
JOIN ai."DimMedicineDurable" m ON m."DurableMedicineKey" = p."DurableMedicineKey"
LEFT JOIN ai."DimWarehouse" w  ON w."WarehouseKey" = p."WarehouseKey"
LEFT JOIN stg._ai_action_priority ap ON ap.flag = p."ActionFlag"
WHERE p."DateKey" = (SELECT max_date_key FROM stg._ai_window);

-- ---------------------------------------------------------------------
-- 2. agg_supply_demand_month — the balance, by month.
--    Carries the supply/demand coherence indicator, which is a FINDING and not
--    a KPI: 02/03/04 and 05/06 come from independently written generators.
--    Phase 0 measured corr(warehouse outflow, sales + hospital) = 0.004. The
--    ratio is published so the report can say so with a number instead of a
--    hand-wave, and config/ai_thresholds.yaml carries the expected value.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE ai.agg_supply_demand_month AS
SELECT
    f."MonthKey",
    f."DurableMedicineKey", m."MedicineID", m."MedName", m."TherapeuticClass",
    m."ColdChainFlag",
    f."WarehouseKey", f."GrainScope", w."WarehouseID", w."WarehouseName",
    f."UnitsSoldPacks", f."HospitalConsumedPacks", f."TotalDemandPacks",
    f."HospitalForecastPacks", f."HospitalUnfulfilledPacks",
    f."ReleasedPacks", f."ShippedPacks", f."ReceivedPacks",
    f."DepletionPacks", f."PickedPacks",
    f."EndOnHandPacks", f."EndAvailablePacks", f."EndInTransitPacks",
    f."EndValueAtCostUSD", f."EndDaysOfCover",
    f."StockoutDays", f."BelowReorderPointDays", f."OverstockDays",
    f."ExpiryRiskDays", f."ActionRequiredDays", f."DaysInPeriod",
    f."ShipmentLines", f."OTIFLines",
    -- supply vs demand, two ways, because they disagree and that is the point
    round(f."ReceivedPacks" / nullif(f."TotalDemandPacks", 0), 4)
        AS "SupplyDemandRatio",
    round(f."DepletionPacks" / nullif(f."TotalDemandPacks", 0), 4)
        AS "OutflowDemandRatio",
    -- forecast accuracy on 06's own forecast vs its own consumption
    CASE WHEN f."HospitalConsumedPacks" > 0
         THEN round(100.0 * (1 - abs(f."HospitalForecastPacks"
                                     - f."HospitalConsumedPacks")
                                 / f."HospitalConsumedPacks"), 2) END
        AS "ForecastAccuracyPct",
    round(100.0 * f."OTIFLines" / nullif(f."ShipmentLines", 0), 2) AS "OTIFPct",
    round(100.0 * f."StockoutDays" / nullif(f."DaysInPeriod", 0), 2)
        AS "StockoutDayPct",
    round(100.0 * (f."DaysInPeriod" - f."StockoutDays")
          / nullif(f."DaysInPeriod", 0), 2) AS "ServiceLevelPct"
FROM ai."FactMedicineMonth360" f
JOIN ai."DimMedicineDurable" m ON m."DurableMedicineKey" = f."DurableMedicineKey"
LEFT JOIN ai."DimWarehouse" w  ON w."WarehouseKey" = f."WarehouseKey";

-- ---------------------------------------------------------------------
-- 3. agg_expiry_waste_vs_velocity — will it sell before it expires?
--    One row per (durable medicine, warehouse) as of the latest day, with the
--    near-expiry ladder next to the demand that would have to consume it.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE ai.agg_expiry_waste_vs_velocity AS
SELECT
    p."DateKey", p."FullDate",
    p."DurableMedicineKey", m."MedicineID", m."MedName", m."TherapeuticClass",
    m."ColdChainFlag", m."ShelfLife",
    p."WarehouseKey", w."WarehouseID", w."WarehouseName",
    p."OnHandPacks", p."AvailableForDecision", p."ValueAtCostUSD",
    p."ExpiredNowPacks", p."NearExpiry30Packs", p."NearExpiry60Packs",
    p."NearExpiry90Packs", p."NearExpiry90ValueUSD", p."MinDaysToExpiry",
    p."AvgDailyDemand30",
    -- what demand can absorb before each horizon closes
    round(p."AvgDailyDemand30" * 30, 1)  AS "ExpectedDemand30Packs",
    round(p."AvgDailyDemand30" * 60, 1)  AS "ExpectedDemand60Packs",
    round(p."AvgDailyDemand30" * 90, 1)  AS "ExpectedDemand90Packs",
    GREATEST(round(p."NearExpiry30Packs" - p."AvgDailyDemand30" * 30), 0)
        AS "Waste30RiskPacks",
    GREATEST(round(p."NearExpiry60Packs" - p."AvgDailyDemand30" * 60), 0)
        AS "Waste60RiskPacks",
    p."ExpiryWasteRiskPacks"             AS "Waste90RiskPacks",
    -- value of the 90-day risk, priced at the lot cost the snapshot carries
    round(p."ExpiryWasteRiskPacks"
          * (p."ValueAtCostUSD" / nullif(p."OnHandPacks", 0)), 2)
        AS "Waste90RiskValueUSD",
    p."FEFOApplicableLots", p."FEFOViolationLots", p."FEFOViolationPacks",
    p."FEFOCompliancePct", p."DistinctBatches",
    p."DaysOfCover", p."IsExpiryRiskFlag", p."ActionFlag"
FROM ai."FactInventoryPosition360" p
JOIN ai."DimMedicineDurable" m ON m."DurableMedicineKey" = p."DurableMedicineKey"
LEFT JOIN ai."DimWarehouse" w  ON w."WarehouseKey" = p."WarehouseKey"
WHERE p."DateKey" = (SELECT max_date_key FROM stg._ai_window)
  AND (p."NearExpiry90Packs" > 0 OR p."ExpiredNowPacks" > 0 OR p."OnHandPacks" > 0);

-- ---------------------------------------------------------------------
-- 4. agg_coldchain_stock_impact — what the cold chain did to the stock.
--    month x warehouse x durable medicine, with the pharmacies reached through
--    the recall bridge. This is the table that only a constellation can build.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE ai.agg_coldchain_stock_impact AS
WITH mth AS (
    SELECT
        p."DateKey" // 100 AS "MonthKey",
        p."WarehouseKey", p."DurableMedicineKey",
        sum(p."Excursions")           AS "Excursions",
        sum(p."ExcursionsMajor")      AS "ExcursionsMajor",
        sum(p."ExcursionsCritical")   AS "ExcursionsCritical",
        sum(p."MinutesOutOfRange")    AS "MinutesOutOfRange",
        sum(p."DegreeMinutes")        AS "DegreeMinutes",
        sum(p."ReadingsCount")        AS "ReadingsCount",
        sum(p."ReadingsOutOfRange")   AS "ReadingsOutOfRange",
        min(p."MinTempC")             AS "MinTempC",
        max(p."MaxTempC")             AS "MaxTempC",
        max(p."ColdChainFlaggedPacks")      AS "PeakColdChainFlaggedPacks",
        max(p."ColdChainFlaggedValueUSD")   AS "PeakColdChainFlaggedValueUSD",
        max(p."QuarantineCandidatePacks")   AS "PeakQuarantineCandidatePacks",
        max(p."QuarantineCandidateValueUSD") AS "PeakQuarantineCandidateValueUSD",
        max(p."UnmonitoredZonePacks")       AS "PeakUnmonitoredZonePacks",
        max(p."UnmonitoredZoneValueUSD")    AS "PeakUnmonitoredZoneValueUSD",
        sum(p."IsColdChainQuarantineFlag")  AS "QuarantineFlagDays",
        max(p."BatchesMonitored")           AS "PeakBatchesMonitored",
        max(p."DistinctBatches")            AS "PeakDistinctBatches"
    FROM ai."FactInventoryPosition360" p
    GROUP BY 1, 2, 3
),
exposure AS (
    SELECT b."EpisodeStartDateKey" // 100 AS "MonthKey",
           b."WarehouseKey", b."DurableMedicineKey",
           count(DISTINCT b."ExcursionKey") AS "ExposedEpisodes",
           count(DISTINCT b."PharmacyKey")  AS "PharmaciesAffected",
           sum(b."ExposedPacks")            AS "ExposedPacks",
           sum(b."ExposedNetSalesUSD")      AS "ExposedNetSalesUSD"
    FROM ai."BridgeRecallImpact" b
    GROUP BY 1, 2, 3
)
SELECT mth.*,
       m."MedicineID", m."MedName", m."TherapeuticClass", m."ColdChainFlag",
       w."WarehouseID", w."WarehouseName", w."ColdChainCapableFlag",
       COALESCE(e."ExposedEpisodes", 0)     AS "ExposedEpisodes",
       COALESCE(e."PharmaciesAffected", 0)  AS "PharmaciesAffected",
       COALESCE(e."ExposedPacks", 0)        AS "ExposedPacks",
       COALESCE(e."ExposedNetSalesUSD", 0)  AS "ExposedNetSalesUSD",
       round(100.0 * mth."ReadingsOutOfRange"
             / nullif(mth."ReadingsCount", 0), 3) AS "OutOfRangeReadingPct"
FROM mth
JOIN ai."DimMedicineDurable" m ON m."DurableMedicineKey" = mth."DurableMedicineKey"
LEFT JOIN ai."DimWarehouse" w  ON w."WarehouseKey" = mth."WarehouseKey"
LEFT JOIN exposure e ON e."MonthKey" = mth."MonthKey"
                    AND e."WarehouseKey" = mth."WarehouseKey"
                    AND e."DurableMedicineKey" = mth."DurableMedicineKey"
WHERE mth."Excursions" > 0 OR mth."PeakColdChainFlaggedPacks" > 0
   OR mth."PeakUnmonitoredZonePacks" > 0 OR mth."ReadingsCount" > 0;

-- ---------------------------------------------------------------------
-- 5. agg_action_summary_day — the action trend, day x ActionFlag.
--    Small, and the one table a refresh-over-refresh comparison needs.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE ai.agg_action_summary_day AS
SELECT
    p."DateKey", p."FullDate", p."ActionFlag",
    COALESCE(ap.seq, 99)                   AS "ActionPriority",
    count(*)                               AS "PairCount",
    count(DISTINCT p."DurableMedicineKey") AS "MedicineCount",
    count(DISTINCT p."WarehouseKey")       AS "WarehouseCount",
    sum(p."ValueAtCostUSD")                AS "ValueAtCostUSD",
    sum(p."AvailableForDecision")          AS "AvailablePacks",
    sum(p."SuggestedReorderPacks")         AS "SuggestedReorderPacks",
    sum(p."ExpiryWasteRiskPacks")          AS "ExpiryWasteRiskPacks",
    sum(p."QuarantineCandidatePacks")      AS "QuarantineCandidatePacks",
    sum(p."NearExpiry90ValueUSD")          AS "NearExpiry90ValueUSD",
    sum(p."IsStockoutFlag")                AS "StockoutPairs",
    sum(p."IsBelowReorderPointFlag")       AS "BelowReorderPointPairs",
    sum(p."IsOverstockFlag")               AS "OverstockPairs"
FROM ai."FactInventoryPosition360" p
LEFT JOIN stg._ai_action_priority ap ON ap.flag = p."ActionFlag"
GROUP BY 1, 2, 3, 4;
