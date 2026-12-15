-- =====================================================================
-- ai_41_fact_medicine_month_360.sql — fact 12, the monthly roll-up.
-- File: sql/ai/ai_41_fact_medicine_month_360.sql
--
-- Grain: DurableMedicineKey x WarehouseKey x MonthKey (YYYYMM).
--        PERIODIC SNAPSHOT at the month, built from fact 11.
--
-- Two things make this more than a GROUP BY:
--
-- 1. SEMI-ADDITIVE MEASURES ARE TAKEN AT THE PERIOD END, NOT SUMMED.
--    OnHandPacks summed over May would count the same packs 31 times. The
--    month's stock position is the position on its last observed day, picked
--    with a window function. Test AI-T8 checks exactly this: the monthly
--    on-hand equals the daily on-hand of the last day of the month.
--
-- 2. WarehouseKey = -1 CARRIES TWO MEANINGS AND BOTH ARE WANTED.
--    Rows rolled up FROM warehouse -1 are demand with no attributable
--    warehouse. Rows with "GrainScope" = 'national' are the all-warehouse
--    total for the medicine. They are told apart by "GrainScope", never by the
--    key alone, so no report can accidentally add the national row to the six
--    warehouse rows and double its totals.
--
-- Rebuilt every run. Idempotent.
-- =====================================================================
CREATE OR REPLACE TABLE stg._ai_month_base AS
WITH m AS (
    SELECT p.*,
           p."DateKey" // 100 AS "MonthKey",
           row_number() OVER (
               PARTITION BY p."DurableMedicineKey", p."WarehouseKey",
                            p."DateKey" // 100
               ORDER BY p."DateKey" DESC) AS rn_last_day
    FROM ai."FactInventoryPosition360" p
)
SELECT
    "MonthKey",
    "DurableMedicineKey",
    "WarehouseKey",
    'warehouse'                                   AS "GrainScope",
    count(*)                                      AS "DaysInPeriod",
    -- additive
    sum("UnitsSoldPacks")                         AS "UnitsSoldPacks",
    sum("ReturnedPacks")                          AS "ReturnedPacks",
    sum("NetSalesUSD")                            AS "NetSalesUSD",
    sum("GrossMarginUSD")                         AS "GrossMarginUSD",
    sum("SalesTransactions")                      AS "SalesTransactions",
    sum("HospitalConsumedPacks")                  AS "HospitalConsumedPacks",
    sum("HospitalForecastPacks")                  AS "HospitalForecastPacks",
    sum("HospitalUnfulfilledPacks")               AS "HospitalUnfulfilledPacks",
    sum("TotalDemandPacks")                       AS "TotalDemandPacks",
    sum("ReleasedPacks")                          AS "ReleasedPacks",
    sum("ShippedPacks")                           AS "ShippedPacks",
    sum("ReceivedPacks")                          AS "ReceivedPacks",
    sum("ShipmentLines")                          AS "ShipmentLines",
    sum("OTIFLines")                              AS "OTIFLines",
    sum("DepletionPacks")                         AS "DepletionPacks",
    sum("PickedPacks")                            AS "PickedPacks",
    sum("Excursions")                             AS "Excursions",
    sum("ExcursionsMajor")                        AS "ExcursionsMajor",
    sum("ExcursionsCritical")                     AS "ExcursionsCritical",
    sum("MinutesOutOfRange")                      AS "MinutesOutOfRange",
    sum("DegreeMinutes")                          AS "DegreeMinutes",
    sum("ReadingsCount")                          AS "ReadingsCount",
    sum("ReadingsOutOfRange")                     AS "ReadingsOutOfRange",
    sum("FEFOViolationLots")                      AS "FEFOViolationLots",
    sum("FEFOApplicableLots")                     AS "FEFOApplicableLots",
    -- day counts: additive, and the ones the service-level KPI is built from
    sum("IsStockoutFlag")                         AS "StockoutDays",
    sum("IsBelowReorderPointFlag")                AS "BelowReorderPointDays",
    sum("IsOverstockFlag")                        AS "OverstockDays",
    sum("IsExpiryRiskFlag")                       AS "ExpiryRiskDays",
    sum("IsColdChainQuarantineFlag")              AS "ColdChainQuarantineDays",
    count(*) FILTER (WHERE "ActionFlag" <> 'OK')  AS "ActionRequiredDays",
    -- semi-additive: the position on the last day of the month
    max("OnHandPacks")      FILTER (WHERE rn_last_day = 1) AS "EndOnHandPacks",
    max("AvailableForDecision") FILTER (WHERE rn_last_day = 1) AS "EndAvailablePacks",
    max("QuarantinePacks")  FILTER (WHERE rn_last_day = 1) AS "EndQuarantinePacks",
    max("InTransitPacks")   FILTER (WHERE rn_last_day = 1) AS "EndInTransitPacks",
    max("ValueAtCostUSD")   FILTER (WHERE rn_last_day = 1) AS "EndValueAtCostUSD",
    max("NearExpiry30Packs") FILTER (WHERE rn_last_day = 1) AS "EndNearExpiry30Packs",
    max("NearExpiry90Packs") FILTER (WHERE rn_last_day = 1) AS "EndNearExpiry90Packs",
    max("ColdChainFlaggedPacks") FILTER (WHERE rn_last_day = 1) AS "EndColdChainFlaggedPacks",
    max("DaysOfCover")      FILTER (WHERE rn_last_day = 1) AS "EndDaysOfCover",
    max("ReorderPointPacks") FILTER (WHERE rn_last_day = 1) AS "EndReorderPointPacks",
    max("SuggestedReorderPacks") FILTER (WHERE rn_last_day = 1) AS "EndSuggestedReorderPacks",
    max("ExpiryWasteRiskPacks") FILTER (WHERE rn_last_day = 1) AS "EndExpiryWasteRiskPacks",
    any_value("ActionFlag") FILTER (WHERE rn_last_day = 1)  AS "EndActionFlag",
    any_value("ActionReason") FILTER (WHERE rn_last_day = 1) AS "EndActionReason",
    max("IsCarriedFlag")                          AS "IsCarriedFlag",
    -- averages (NON-ADDITIVE)
    round(avg("AvgDailyDemand30"), 3)             AS "AvgDailyDemand",
    round(avg("DaysOfCover"), 2)                  AS "AvgDaysOfCover"
FROM m
GROUP BY 1, 2, 3;

-- The national row: every warehouse added together, plus the unattributable
-- demand. "GrainScope" = 'national' and WarehouseKey = -1.
CREATE OR REPLACE TABLE ai."FactMedicineMonth360" AS
SELECT * FROM stg._ai_month_base
UNION ALL
SELECT
    "MonthKey", "DurableMedicineKey", -1 AS "WarehouseKey",
    'national' AS "GrainScope",
    max("DaysInPeriod"),
    sum("UnitsSoldPacks"), sum("ReturnedPacks"), sum("NetSalesUSD"),
    sum("GrossMarginUSD"), sum("SalesTransactions"), sum("HospitalConsumedPacks"),
    sum("HospitalForecastPacks"), sum("HospitalUnfulfilledPacks"),
    sum("TotalDemandPacks"), sum("ReleasedPacks"), sum("ShippedPacks"),
    sum("ReceivedPacks"), sum("ShipmentLines"), sum("OTIFLines"),
    sum("DepletionPacks"), sum("PickedPacks"), sum("Excursions"),
    sum("ExcursionsMajor"), sum("ExcursionsCritical"), sum("MinutesOutOfRange"),
    sum("DegreeMinutes"), sum("ReadingsCount"), sum("ReadingsOutOfRange"),
    sum("FEFOViolationLots"), sum("FEFOApplicableLots"),
    sum("StockoutDays"), sum("BelowReorderPointDays"), sum("OverstockDays"),
    sum("ExpiryRiskDays"), sum("ColdChainQuarantineDays"), sum("ActionRequiredDays"),
    sum("EndOnHandPacks"), sum("EndAvailablePacks"), sum("EndQuarantinePacks"),
    sum("EndInTransitPacks"), sum("EndValueAtCostUSD"), sum("EndNearExpiry30Packs"),
    sum("EndNearExpiry90Packs"), sum("EndColdChainFlaggedPacks"),
    -- cover and reorder point are not additive across warehouses; the national
    -- row reports the network's own cover, computed from its own totals
    CASE WHEN sum("AvgDailyDemand") > 0
         THEN round(sum("EndAvailablePacks") / sum("AvgDailyDemand"), 2) END,
    sum("EndReorderPointPacks"), sum("EndSuggestedReorderPacks"),
    sum("EndExpiryWasteRiskPacks"),
    NULL AS "EndActionFlag",          -- an action is a warehouse instruction
    'National roll-up; actions are per warehouse' AS "EndActionReason",
    max("IsCarriedFlag"),
    round(sum("AvgDailyDemand"), 3),
    round(avg("AvgDaysOfCover"), 2)
FROM stg._ai_month_base
GROUP BY 1, 2;
