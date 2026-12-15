-- =====================================================================
-- ai_40_fact_inventory_position_360.sql — fact 11, the 360 position.
-- File: sql/ai/ai_40_fact_inventory_position_360.sql
--
-- Grain: DurableMedicineKey x WarehouseKey x DateKey.  PERIODIC SNAPSHOT.
--
-- The dense spine from ai_20 with all eight drill-across aggregates LEFT JOINed
-- onto it and every measure coalesced to 0. That order is deliberate and is the
-- whole point of the mart: start from the facts instead and a day with no stock
-- and no sales produces no row, so a stockout is invisible.
--
-- ADDITIVITY, because a snapshot fact is the easiest kind to misread:
--   ADDITIVE        across every dimension: UnitsSold, NetSales, ReleasedPacks,
--                   ShippedPacks, ReceivedPacks, DepletionPacks, Excursions,
--                   HospitalConsumedPacks, readings, minutes, degree-minutes.
--   SEMI-ADDITIVE   across medicine / warehouse but NOT across days:
--                   OnHandPacks, AvailablePacks, QuarantinePacks, InTransitPacks,
--                   NearExpiry*Packs, ValueAtCostUSD, ColdChainFlaggedPacks.
--                   Summing these over a date range double-counts the same
--                   physical packs on every day they sat in the warehouse.
--   NON-ADDITIVE    the ratios and the decision measures added by ai_60
--                   (DaysOfCover, ReorderPoint, FEFO %, ActionFlag).
--
-- This step produces stg._ai_pos360 -- the measures. ai_60_decision_rules turns
-- it into ai."FactInventoryPosition360" by adding the replenishment maths and
-- the ActionFlag, because those need window functions over this table.
--
-- Rebuilt every run. Idempotent.
-- =====================================================================
CREATE OR REPLACE TABLE stg._ai_pos360 AS
SELECT
    sp."DateKey",
    sp."FullDate",
    sp."DurableMedicineKey",
    sp."WarehouseKey",
    -- the SCD2 version in force on this day, so point-in-time attributes stay
    -- reachable from the integrated fact (decision D4)
    COALESCE(piv."MedicineKey", dmd."CurrentMedicineKey", -1) AS "MedicineKey",

    -- ---- demand (additive) -------------------------------------------
    COALESCE(sa."UnitsSoldPacks", 0)            AS "UnitsSoldPacks",
    COALESCE(sa."ReturnedPacks", 0)             AS "ReturnedPacks",
    COALESCE(sa."NetSalesUSD", 0)               AS "NetSalesUSD",
    COALESCE(sa."GrossMarginUSD", 0)            AS "GrossMarginUSD",
    COALESCE(sa."SalesTransactions", 0)         AS "SalesTransactions",
    COALESCE(dm."HospitalConsumedPacks", 0)     AS "HospitalConsumedPacks",
    COALESCE(dm."HospitalForecastPacks", 0)     AS "HospitalForecastPacks",
    COALESCE(dm."HospitalUnfulfilledPacks", 0)  AS "HospitalUnfulfilledPacks",
    dm."AllocationBasis"                        AS "HospitalAllocationBasis",
    COALESCE(sa."UnitsSoldPacks", 0)
      + COALESCE(dm."HospitalConsumedPacks", 0) AS "TotalDemandPacks",

    -- ---- supply (additive) -------------------------------------------
    COALESCE(mf."ReleasedPacks", 0)             AS "ReleasedPacks",
    COALESCE(mf."BatchesReleased", 0)           AS "BatchesReleased",
    COALESCE(sh."ShippedPacks", 0)              AS "ShippedPacks",
    COALESCE(sh."ShipmentLines", 0)             AS "ShipmentLines",
    COALESCE(sh."OTIFLines", 0)                 AS "OTIFLines",
    sh."AvgActualLeadTimeDays"                  AS "AvgActualLeadTimeDays",
    COALESCE(rc."ReceivedPacks", 0)             AS "ReceivedPacks",
    COALESCE(rc."QuarantinedAtReceiptPacks", 0) AS "QuarantinedAtReceiptPacks",
    rc."AvgDockToStockHours"                    AS "AvgDockToStockHours",

    -- ---- stock (SEMI-ADDITIVE: never sum across days) ----------------
    COALESCE(st."OpeningPacks", 0)              AS "OpeningPacks",
    COALESCE(st."OnHandPacks", 0)               AS "OnHandPacks",
    COALESCE(st."AvailablePacks", 0)            AS "AvailablePacks",
    COALESCE(st."ReservedPacks", 0)             AS "ReservedPacks",
    COALESCE(st."QuarantinePacks", 0)           AS "QuarantinePacks",
    COALESCE(st."ExpiredPacks", 0)              AS "ExpiredPacks",
    COALESCE(st."DamagedPacks", 0)              AS "DamagedPacks",
    COALESCE(it."InTransitPacks", 0)            AS "InTransitPacks",
    COALESCE(it."InTransitLines", 0)            AS "InTransitLines",
    COALESCE(st."ValueAtCostUSD", 0)            AS "ValueAtCostUSD",
    COALESCE(st."AllocatedBinCapacityPacks", 0) AS "AllocatedBinCapacityPacks",

    -- ---- warehouse-measured outflow (additive) -----------------------
    -- NOT the same thing as demand. Phase 0 measured corr(depletion,
    -- sales + hospital) = 0.004; both are published and the ratio between them
    -- is reported as a data-integration finding, never as a KPI target.
    COALESCE(st."PickedPacks", 0)               AS "PickedPacks",
    COALESCE(st."OutboundShippedPacks", 0)      AS "OutboundShippedPacks",
    COALESCE(st."DepletionPacks", 0)            AS "DepletionPacks",
    COALESCE(st."TransferInPacks", 0)           AS "TransferInPacks",
    COALESCE(st."TransferOutPacks", 0)          AS "TransferOutPacks",

    -- ---- expiry (SEMI-ADDITIVE) --------------------------------------
    COALESCE(st."ExpiredNowPacks", 0)           AS "ExpiredNowPacks",
    COALESCE(st."NearExpiry30Packs", 0)         AS "NearExpiry30Packs",
    COALESCE(st."NearExpiry60Packs", 0)         AS "NearExpiry60Packs",
    COALESCE(st."NearExpiry90Packs", 0)         AS "NearExpiry90Packs",
    COALESCE(st."NearExpiry90ValueUSD", 0)      AS "NearExpiry90ValueUSD",
    st."MinDaysToExpiry"                        AS "MinDaysToExpiry",
    COALESCE(st."FEFOApplicableLots", 0)        AS "FEFOApplicableLots",
    COALESCE(st."FEFOViolationLots", 0)         AS "FEFOViolationLots",
    COALESCE(st."FEFOViolationPacks", 0)        AS "FEFOViolationPacks",

    -- ---- cold chain --------------------------------------------------
    COALESCE(th."ReadingsCount", 0)             AS "ReadingsCount",
    COALESCE(th."ReadingsOutOfRange", 0)        AS "ReadingsOutOfRange",
    COALESCE(th."MinutesOutOfRange", 0)         AS "MinutesOutOfRange",
    COALESCE(th."DegreeMinutes", 0)             AS "DegreeMinutes",
    th."MinTempC"                               AS "MinTempC",
    th."MaxTempC"                               AS "MaxTempC",
    COALESCE(ex."Excursions", 0)                AS "Excursions",
    COALESCE(ex."ExcursionsMajor", 0)           AS "ExcursionsMajor",
    COALESCE(ex."ExcursionsCritical", 0)        AS "ExcursionsCritical",
    COALESCE(ex."BatchesWithExcursion", 0)      AS "BatchesWithExcursion",
    COALESCE(mo."BatchesMonitored", 0)          AS "BatchesMonitored",
    COALESCE(cc."ColdChainFlaggedPacks", 0)     AS "ColdChainFlaggedPacks",
    COALESCE(cc."ColdChainFlaggedValueUSD", 0)  AS "ColdChainFlaggedValueUSD",
    COALESCE(cc."QuarantineCandidatePacks", 0)  AS "QuarantineCandidatePacks",
    COALESCE(cc."QuarantineCandidateValueUSD", 0) AS "QuarantineCandidateValueUSD",
    COALESCE(cc."ColdChainFlaggedBatches", 0)   AS "ColdChainFlaggedBatches",
    COALESCE(um."UnmonitoredZonePacks", 0)      AS "UnmonitoredZonePacks",
    COALESCE(um."UnmonitoredZoneValueUSD", 0)   AS "UnmonitoredZoneValueUSD",

    -- ---- lot / batch counts ------------------------------------------
    COALESCE(st."LotDayRows", 0)                AS "LotDayRows",
    COALESCE(st."DistinctBatches", 0)           AS "DistinctBatches"

FROM ai."Spine360" sp
JOIN ai."DimMedicineDurable" dmd
       ON dmd."DurableMedicineKey" = sp."DurableMedicineKey"
-- the point-in-time SCD2 version covering this day
LEFT JOIN ai."BridgeMedicineVersion" piv
       ON piv."DurableMedicineKey" = sp."DurableMedicineKey"
      AND sp."FullDate" BETWEEN piv."EffectiveFrom" AND piv."EffectiveTo"
      AND piv."MedicineKey" > 0
LEFT JOIN stg._ai_da_sales sa
       ON sa."DurableMedicineKey" = sp."DurableMedicineKey"
      AND sa."WarehouseKey" = sp."WarehouseKey" AND sa."DateKey" = sp."DateKey"
LEFT JOIN stg._ai_da_demand dm
       ON dm."DurableMedicineKey" = sp."DurableMedicineKey"
      AND dm."WarehouseKey" = sp."WarehouseKey" AND dm."DateKey" = sp."DateKey"
LEFT JOIN stg._ai_da_manufacturing mf
       ON mf."DurableMedicineKey" = sp."DurableMedicineKey"
      AND mf."WarehouseKey" = sp."WarehouseKey" AND mf."DateKey" = sp."DateKey"
LEFT JOIN stg._ai_da_shipped sh
       ON sh."DurableMedicineKey" = sp."DurableMedicineKey"
      AND sh."WarehouseKey" = sp."WarehouseKey" AND sh."DateKey" = sp."DateKey"
LEFT JOIN stg._ai_da_in_transit it
       ON it."DurableMedicineKey" = sp."DurableMedicineKey"
      AND it."WarehouseKey" = sp."WarehouseKey" AND it."DateKey" = sp."DateKey"
LEFT JOIN stg._ai_da_receipts rc
       ON rc."DurableMedicineKey" = sp."DurableMedicineKey"
      AND rc."WarehouseKey" = sp."WarehouseKey" AND rc."DateKey" = sp."DateKey"
LEFT JOIN stg._ai_da_stock st
       ON st."DurableMedicineKey" = sp."DurableMedicineKey"
      AND st."WarehouseKey" = sp."WarehouseKey" AND st."DateKey" = sp."DateKey"
LEFT JOIN stg._ai_da_thermal th
       ON th."DurableMedicineKey" = sp."DurableMedicineKey"
      AND th."WarehouseKey" = sp."WarehouseKey" AND th."DateKey" = sp."DateKey"
LEFT JOIN stg._ai_da_excursion ex
       ON ex."DurableMedicineKey" = sp."DurableMedicineKey"
      AND ex."WarehouseKey" = sp."WarehouseKey" AND ex."DateKey" = sp."DateKey"
LEFT JOIN stg._ai_da_monitoring mo
       ON mo."DurableMedicineKey" = sp."DurableMedicineKey"
      AND mo."WarehouseKey" = sp."WarehouseKey" AND mo."DateKey" = sp."DateKey"
LEFT JOIN stg._ai_da_coldchain_stock cc
       ON cc."DurableMedicineKey" = sp."DurableMedicineKey"
      AND cc."WarehouseKey" = sp."WarehouseKey" AND cc."DateKey" = sp."DateKey"
LEFT JOIN stg._ai_da_unmonitored um
       ON um."DurableMedicineKey" = sp."DurableMedicineKey"
      AND um."WarehouseKey" = sp."WarehouseKey" AND um."DateKey" = sp."DateKey";
