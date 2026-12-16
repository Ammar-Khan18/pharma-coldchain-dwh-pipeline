-- =====================================================================
-- 17_bi_views_ai.sql — Power BI / Grafana views over mart_ai.
-- File: sql/postgres/17_bi_views_ai.sql
--
-- Idempotent (DROP + CREATE). Re-applied by serving/publish_mart.py inside the
-- same transaction as every publish, so the views are never stale relative to
-- the tables beneath them.
--
-- One view per Power BI page, plus the two the Grafana observability dashboard
-- reads. Everything is granted to bi_reader, which can see mart_* and meta.*
-- and nothing else -- in particular it cannot read ods.*, so no view here may
-- reach into it.
-- =====================================================================

-- ---------- v_ai_action_list — the Action List page -------------------
-- The answer table: one row per (medicine, warehouse) that needs something
-- doing, most urgent first, with the number behind the instruction.
DROP VIEW IF EXISTS mart_ai.v_ai_action_list CASCADE;
CREATE VIEW mart_ai.v_ai_action_list AS
SELECT
    a."FullDate",
    a."ActionPriority",
    a."ActionFlag",
    a."ActionReason",
    a."MedicineID", a."MedName", a."TherapeuticClass", a."ColdChainFlag",
    a."WarehouseID", a."WarehouseName",
    a."OnHandPacks", a."AvailableForDecision", a."InTransitPacks",
    a."QuarantinePacks",
    a."AvgDailyDemand30", a."DaysOfCover", a."DaysOfCoverWithInbound",
    a."ReorderPointPacks", a."SafetyStockPacks", a."SuggestedReorderPacks",
    a."ProjectedStockoutDate",
    a."NearExpiry90Packs", a."ExpiryWasteRiskPacks", a."NearExpiry90ValueUSD",
    a."QuarantineCandidatePacks", a."ColdChainFlaggedPacks",
    a."ValueAtCostUSD", a."ActionValueUSD",
    a."IsStockoutFlag", a."IsBelowReorderPointFlag", a."IsOverstockFlag",
    a."IsExpiryRiskFlag", a."IsColdChainQuarantineFlag",
    a."HasEnoughHistoryFlag", a."IsCarriedFlag",
    CASE WHEN a."WarehouseKey" <= 0 THEN 'Not attributable to a warehouse'
         ELSE a."WarehouseName" END AS warehouse_label
FROM mart_ai.agg_360_medicine_status a;

-- ---------- v_ai_overview_kpi — the Overview page cards ---------------
-- One row. Every card on the first page reads a column of it, so the page
-- loads with a single round trip and the numbers on it cannot disagree with
-- each other.
DROP VIEW IF EXISTS mart_ai.v_ai_overview_kpi CASCADE;
CREATE VIEW mart_ai.v_ai_overview_kpi AS
SELECT
    max(a."FullDate")                                         AS as_of_date,
    count(*) FILTER (WHERE a."WarehouseKey" > 0)              AS pairs_tracked,
    count(DISTINCT a."MedicineID")                            AS medicines_tracked,
    count(DISTINCT a."WarehouseID") FILTER (WHERE a."WarehouseKey" > 0)
                                                              AS warehouses_tracked,
    sum(a."IsStockoutFlag")                                   AS stockout_pairs,
    sum(a."IsBelowReorderPointFlag")                          AS below_reorder_pairs,
    sum(a."IsOverstockFlag")                                  AS overstock_pairs,
    sum(a."IsExpiryRiskFlag")                                 AS expiry_risk_pairs,
    sum(a."IsColdChainQuarantineFlag")                        AS quarantine_pairs,
    count(*) FILTER (WHERE a."ActionFlag" <> 'OK')            AS action_required_pairs,
    round(sum(a."ValueAtCostUSD")::numeric, 2)                AS stock_value_usd,
    round(sum(a."ValueAtCostUSD") FILTER (WHERE a."IsOverstockFlag" = 1)::numeric, 2)
                                                              AS overstock_value_usd,
    round(sum(a."NearExpiry90ValueUSD")::numeric, 2)          AS near_expiry_90_value_usd,
    round(sum(a."QuarantineCandidateValueUSD")::numeric, 2)   AS quarantine_value_usd,
    round(sum(a."UnmonitoredZoneValueUSD")::numeric, 2)       AS unmonitored_zone_value_usd,
    sum(a."SuggestedReorderPacks")                            AS suggested_reorder_packs,
    sum(a."ExpiryWasteRiskPacks")                             AS expiry_waste_risk_packs,
    round(avg(a."DaysOfCover")::numeric, 2)                   AS avg_days_of_cover,
    round((100.0 * (count(*) FILTER (WHERE a."IsStockoutFlag" = 0))
           / nullif(count(*), 0))::numeric, 2)                AS in_stock_pct
FROM mart_ai.agg_360_medicine_status a;

-- ---------- v_ai_supply_demand — the Supply vs Demand page ------------
DROP VIEW IF EXISTS mart_ai.v_ai_supply_demand CASCADE;
CREATE VIEW mart_ai.v_ai_supply_demand AS
SELECT
    s."MonthKey",
    to_date(s."MonthKey"::text || '01', 'YYYYMMDD')  AS month_start,
    s."GrainScope",
    s."MedicineID", s."MedName", s."TherapeuticClass", s."ColdChainFlag",
    s."WarehouseKey", s."WarehouseID", s."WarehouseName",
    CASE WHEN s."GrainScope" = 'national' THEN 'All warehouses'
         WHEN s."WarehouseKey" <= 0 THEN 'Not attributable to a warehouse'
         ELSE s."WarehouseName" END                  AS warehouse_label,
    s."UnitsSoldPacks", s."HospitalConsumedPacks", s."TotalDemandPacks",
    s."HospitalForecastPacks", s."HospitalUnfulfilledPacks",
    s."ReleasedPacks", s."ShippedPacks", s."ReceivedPacks", s."DepletionPacks",
    s."EndOnHandPacks", s."EndAvailablePacks", s."EndInTransitPacks",
    s."EndValueAtCostUSD", s."EndDaysOfCover",
    s."StockoutDays", s."BelowReorderPointDays", s."OverstockDays",
    s."ActionRequiredDays", s."DaysInPeriod",
    s."SupplyDemandRatio", s."OutflowDemandRatio", s."ForecastAccuracyPct",
    s."OTIFPct", s."StockoutDayPct", s."ServiceLevelPct"
FROM mart_ai.agg_supply_demand_month s;

-- ---------- v_ai_expiry_risk — the Expiry page ------------------------
DROP VIEW IF EXISTS mart_ai.v_ai_expiry_risk CASCADE;
CREATE VIEW mart_ai.v_ai_expiry_risk AS
SELECT
    e."FullDate",
    e."MedicineID", e."MedName", e."TherapeuticClass", e."ColdChainFlag",
    e."ShelfLife",
    e."WarehouseID", e."WarehouseName",
    e."OnHandPacks", e."AvailableForDecision", e."ValueAtCostUSD",
    e."ExpiredNowPacks", e."NearExpiry30Packs", e."NearExpiry60Packs",
    e."NearExpiry90Packs", e."NearExpiry90ValueUSD", e."MinDaysToExpiry",
    e."AvgDailyDemand30",
    e."ExpectedDemand30Packs", e."ExpectedDemand60Packs", e."ExpectedDemand90Packs",
    e."Waste30RiskPacks", e."Waste60RiskPacks", e."Waste90RiskPacks",
    e."Waste90RiskValueUSD",
    e."FEFOApplicableLots", e."FEFOViolationLots", e."FEFOCompliancePct",
    e."DistinctBatches", e."DaysOfCover", e."ActionFlag",
    -- the bucket the BI matrix pivots on
    CASE WHEN e."ExpiredNowPacks"   > 0 THEN 'Expired'
         WHEN e."NearExpiry30Packs" > 0 THEN '0-30 days'
         WHEN e."NearExpiry60Packs" > 0 THEN '31-60 days'
         WHEN e."NearExpiry90Packs" > 0 THEN '61-90 days'
         ELSE '>90 days' END                         AS expiry_bucket,
    CASE WHEN e."Waste90RiskPacks" > 0 THEN 'At risk' ELSE 'Will sell' END
                                                     AS waste_verdict
FROM mart_ai.agg_expiry_waste_vs_velocity e;

-- ---------- v_ai_coldchain_impact — the Cold-Chain page ---------------
DROP VIEW IF EXISTS mart_ai.v_ai_coldchain_impact CASCADE;
CREATE VIEW mart_ai.v_ai_coldchain_impact AS
SELECT
    c."MonthKey",
    to_date(c."MonthKey"::text || '01', 'YYYYMMDD')  AS month_start,
    c."MedicineID", c."MedName", c."TherapeuticClass", c."ColdChainFlag",
    c."WarehouseID", c."WarehouseName", c."ColdChainCapableFlag",
    c."Excursions", c."ExcursionsMajor", c."ExcursionsCritical",
    c."MinutesOutOfRange", c."DegreeMinutes",
    c."ReadingsCount", c."ReadingsOutOfRange", c."OutOfRangeReadingPct",
    c."MinTempC", c."MaxTempC",
    c."PeakColdChainFlaggedPacks", c."PeakColdChainFlaggedValueUSD",
    c."PeakQuarantineCandidatePacks", c."PeakQuarantineCandidateValueUSD",
    c."PeakUnmonitoredZonePacks", c."PeakUnmonitoredZoneValueUSD",
    c."QuarantineFlagDays", c."PeakBatchesMonitored", c."PeakDistinctBatches",
    c."ExposedEpisodes", c."PharmaciesAffected", c."ExposedPacks",
    c."ExposedNetSalesUSD"
FROM mart_ai.agg_coldchain_stock_impact c;

-- ---------- v_ai_recall_exposure — the Recall / Traceability page -----
DROP VIEW IF EXISTS mart_ai.v_ai_recall_exposure CASCADE;
CREATE VIEW mart_ai.v_ai_recall_exposure AS
SELECT
    r."ExcursionKey", r."BatchKey", r."ProductionBatchID",
    r."SeverityBand", r."EpisodeStartDateKey",
    to_date(r."EpisodeStartDateKey"::text, 'YYYYMMDD') AS episode_start_date,
    m."MedicineID", m."MedName", m."TherapeuticClass",
    w."WarehouseID", w."WarehouseName",
    r."PharmaciesAffected", r."SaleDaysAffected",
    r."ExposedPacks", r."ExposedNetSalesUSD", r."ExposedTransactions",
    r."FirstSaleDaysAfterEpisode", r."LastSaleDaysAfterEpisode",
    r."PriorSalePacks", r."StillInStockPacks", r."LifecycleStage"
FROM mart_ai.recall_episode_summary r
LEFT JOIN mart_ai."DimMedicineDurable" m
       ON m."DurableMedicineKey" = r."DurableMedicineKey"
LEFT JOIN mart_ai."DimWarehouse" w ON w."WarehouseKey" = r."WarehouseKey";

-- ---------- v_ai_batch_lifecycle — the batch trace --------------------
DROP VIEW IF EXISTS mart_ai.v_ai_batch_lifecycle CASCADE;
CREATE VIEW mart_ai.v_ai_batch_lifecycle AS
SELECT
    l."BatchKey", l."ProductionBatchID", l."ManufacturingOrderID",
    m."MedicineID", m."MedName", m."TherapeuticClass", m."ColdChainFlag",
    w."WarehouseID", w."WarehouseName",
    l."LifecycleStage", l."MilestonesComplete",
    l."IsExpiredFlag", l."IsFullyShippedFlag", l."RecallExposureFlag",
    l."BatchStatus", l."QualityTestStatus",
    l."OrderDateKey", l."BatchReleaseDateKey", l."FirstDispatchDateKey",
    l."FirstStockedDateKey", l."FirstSaleDateKey", l."ExpiryDateKey",
    l."OrderToCompletionDays", l."CompletionToReleaseDays",
    l."ReleaseToDispatchDays", l."DispatchToDeliveryDays",
    l."DeliveryToStockedDays", l."ReleaseToFirstSaleDays",
    l."ShelfLifeRemainingAtStockDays",
    l."PlannedQuantityPacks", l."ReleasedQuantityPacks", l."RejectedQuantityPacks",
    l."ShippedQuantityPacks", l."ReceivedQuantityPacks", l."SoldQuantityPacks",
    l."CurrentOnHandPacks", l."ExpiredQuantityPacks", l."QuarantineQuantityPacks",
    l."TotalManufacturingCostUSD", l."CostPerReleasedPackUSD",
    l."ExcursionCount", l."ExcursionMinutes", l."ExcursionDegreeMinutes",
    l."WorstSeverityBand", l."MonitoredDays",
    -- what is left of the batch, and what it is worth
    greatest(l."ReleasedQuantityPacks" - l."SoldQuantityPacks", 0) AS unsold_packs,
    round((l."CurrentOnHandPacks" * l."CostPerReleasedPackUSD")::numeric, 2)
        AS on_hand_value_usd
FROM mart_ai."FactBatchLifecycle" l
LEFT JOIN mart_ai."DimMedicineDurable" m
       ON m."DurableMedicineKey" = l."DurableMedicineKey"
LEFT JOIN mart_ai."DimWarehouse" w ON w."WarehouseKey" = l."WarehouseKey";

-- ---------- v_ai_action_trend — the Overview trend and Grafana --------
DROP VIEW IF EXISTS mart_ai.v_ai_action_trend CASCADE;
CREATE VIEW mart_ai.v_ai_action_trend AS
SELECT
    t."FullDate", t."DateKey", t."ActionFlag", t."ActionPriority",
    t."PairCount", t."MedicineCount", t."WarehouseCount",
    round(t."ValueAtCostUSD"::numeric, 2)         AS value_at_cost_usd,
    t."AvailablePacks", t."SuggestedReorderPacks", t."ExpiryWasteRiskPacks",
    t."QuarantineCandidatePacks",
    round(t."NearExpiry90ValueUSD"::numeric, 2)   AS near_expiry_90_value_usd,
    t."StockoutPairs", t."BelowReorderPointPairs", t."OverstockPairs"
FROM mart_ai.agg_action_summary_day t;

-- ---------- v_ai_refresh_status (Power BI footer: last AI refresh) ----
DROP VIEW IF EXISTS mart_ai.v_ai_refresh_status CASCADE;
CREATE VIEW mart_ai.v_ai_refresh_status AS
SELECT etl_batch_id, refresh_label, started_at, finished_at, status
  FROM meta.pipeline_run
 WHERE dag_id = 'ai_transform' AND status = 'SUCCESS'
 ORDER BY finished_at DESC NULLS LAST
 LIMIT 1;

-- ---------- grants ----------------------------------------------------
GRANT USAGE ON SCHEMA mart_ai TO bi_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA mart_ai TO bi_reader;
