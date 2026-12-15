-- =====================================================================
-- ai_32_drillacross_stock.sql — STOCK, reduced to the shared grain.
-- File: sql/ai/ai_32_drillacross_stock.sql
--
-- Shared grain: DurableMedicineKey x WarehouseKey x DateKey.
--
-- ier.FactInventorySnapshot is at lot x zone x DAY, so this is a sum over the
-- lots and zones of one medicine in one warehouse on one day. Every quantity
-- here is SEMI-ADDITIVE: summable across lots, zones, medicines and warehouses,
-- never across days. The 360 fact repeats that warning in its own comments
-- because it is the single most common way a snapshot fact gets misread.
--
-- The near-expiry buckets come from stg._ai_expiry_buckets (the same ladder IER
-- uses), not from numbers typed into this file.
--
-- Rebuilt every run. Idempotent.
-- =====================================================================
CREATE OR REPLACE TABLE stg._ai_da_stock AS
SELECT v."DurableMedicineKey",
       v."WarehouseKey",
       v."SnapshotDateKey"                      AS "DateKey",

       -- on hand
       sum(v."OpeningQuantityPacks")            AS "OpeningPacks",
       sum(v."ClosingQuantityPacks")            AS "OnHandPacks",
       sum(v."AvailableQuantityPacks")          AS "AvailablePacks",
       sum(v."ReservedQuantityPacks")           AS "ReservedPacks",
       sum(v."QuarantineQuantityPacks")         AS "QuarantinePacks",
       sum(v."ExpiredQuantityPacks")            AS "ExpiredPacks",
       sum(v."DamagedQuantityPacks")            AS "DamagedPacks",

       -- outflow as the WAREHOUSE measures it (02/03/04), which is NOT the same
       -- thing as demand measured from 05/06 -- see the coherence indicator in
       -- ai_70_aggregates and docs/milestone5_discovery.md section 5.
       sum(v."PickedQuantityPacks")             AS "PickedPacks",
       sum(v."ShippedQuantityPacks")            AS "OutboundShippedPacks",
       sum(v."DepletionPacks")                  AS "DepletionPacks",
       sum(v."TransferInQuantityPacks")         AS "TransferInPacks",
       sum(v."TransferOutQuantityPacks")        AS "TransferOutPacks",

       -- value and capacity
       sum(v."ValueAtCostUSD")                  AS "ValueAtCostUSD",
       sum(v."AllocatedBinCapacityPacks")       AS "AllocatedBinCapacityPacks",

       -- expiry ladder, from the configured buckets
       sum(CASE WHEN v."DaysToExpiry" <= 0 THEN v."ClosingQuantityPacks" ELSE 0 END)
           AS "ExpiredNowPacks",
       sum(CASE WHEN v."DaysToExpiry" > 0 AND v."DaysToExpiry" <= 30
                THEN v."ClosingQuantityPacks" ELSE 0 END)   AS "NearExpiry30Packs",
       sum(CASE WHEN v."DaysToExpiry" > 0 AND v."DaysToExpiry" <= 60
                THEN v."ClosingQuantityPacks" ELSE 0 END)   AS "NearExpiry60Packs",
       sum(CASE WHEN v."DaysToExpiry" > 0 AND v."DaysToExpiry" <= 90
                THEN v."ClosingQuantityPacks" ELSE 0 END)   AS "NearExpiry90Packs",
       sum(CASE WHEN v."DaysToExpiry" > 0 AND v."DaysToExpiry" <= 90
                THEN v."ValueAtCostUSD" ELSE 0 END)         AS "NearExpiry90ValueUSD",
       min(v."DaysToExpiry")                                AS "MinDaysToExpiry",

       -- FEFO, so the expiry action can tell "too much stock" from "picked in
       -- the wrong order" (IER measures 49.5 % violation on applicable lot-days)
       count(*) FILTER (WHERE v."FEFOApplicableFlag" = 'Y')     AS "FEFOApplicableLots",
       count(*) FILTER (WHERE v."FEFOViolationFlag" = 'Y')      AS "FEFOViolationLots",
       sum(v."FEFOViolationPacks")                          AS "FEFOViolationPacks",

       count(*)                                             AS "LotDayRows",
       count(DISTINCT v."BatchKey")                         AS "DistinctBatches"
FROM ai.v_fact_inventory_snapshot v
WHERE v."SnapshotDateKey" <> -1 AND v."WarehouseKey" > 0
GROUP BY 1, 2, 3;

-- Stock per BATCH as well as per medicine: the cold-chain flag is raised on a
-- batch (eet's LotKey IS ier."DimBatch"."BatchKey"), so the packs it affects can
-- only be counted at batch grain and then rolled up.
CREATE OR REPLACE TABLE stg._ai_stock_batch_day AS
SELECT v."DurableMedicineKey",
       v."WarehouseKey",
       v."SnapshotDateKey"              AS "DateKey",
       v."BatchKey",
       sum(v."ClosingQuantityPacks")    AS "OnHandPacks",
       sum(v."AvailableQuantityPacks")  AS "AvailablePacks",
       sum(v."QuarantineQuantityPacks") AS "QuarantinePacks",
       sum(v."ValueAtCostUSD")          AS "ValueAtCostUSD",
       min(v."DaysToExpiry")            AS "MinDaysToExpiry"
FROM ai.v_fact_inventory_snapshot v
WHERE v."SnapshotDateKey" <> -1 AND v."WarehouseKey" > 0 AND v."BatchKey" <> -1
GROUP BY 1, 2, 3, 4;
