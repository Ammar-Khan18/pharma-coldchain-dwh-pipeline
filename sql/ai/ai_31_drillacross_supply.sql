-- =====================================================================
-- ai_31_drillacross_supply.sql — SUPPLY, reduced to the shared grain.
-- File: sql/ai/ai_31_drillacross_supply.sql
--
-- Shared grain: DurableMedicineKey x WarehouseKey x DateKey.
--
-- Three sources:
--   02 manufacturing  released packs, by BatchReleaseDateKey. Manufacturing has
--                     a PLANT, not a warehouse, so it is attributed to the
--                     warehouse the batch was later shipped to; a batch never
--                     shipped is attributed to -1 rather than guessed at.
--   03 delivery       shipped packs by dispatch day, received packs by stocked
--                     day, and IN TRANSIT -- which is not a sum but a running
--                     position: dispatched on or before the day and not yet
--                     stocked as at that day.
--   (receipts)        05 inventory receipts, by receipt day.
--
-- IN TRANSIT is the measure most easily got wrong. A shipment line is in
-- transit on day D when DispatchDate <= D and (StockedDate is null or
-- StockedDate > D). That is a SEMI-ADDITIVE stock measure: it may be summed
-- across medicines and warehouses but never across days.
--
-- Rebuilt every run. Idempotent.
-- =====================================================================

-- --- 02: manufacturing released, attributed through the shipment ---------
CREATE OR REPLACE TABLE stg._ai_da_manufacturing AS
WITH batch_wh AS (
    -- the warehouse a production batch actually reached (first one wins; a
    -- batch split across warehouses is counted once per warehouse)
    SELECT DISTINCT "BatchKey", "WarehouseKey"
    FROM ier."FactShipmentLine"
    WHERE "BatchKey" <> -1 AND "WarehouseKey" > 0
)
SELECT v."DurableMedicineKey",
       COALESCE(bw."WarehouseKey", -1)  AS "WarehouseKey",
       v."BatchReleaseDateKey"          AS "DateKey",
       sum(v."ReleasedQuantityPacks")   AS "ReleasedPacks",
       sum(v."RejectedQuantityPacks")   AS "RejectedPacks",
       count(*)                         AS "BatchesReleased"
FROM ai.v_fact_manufacturing_batch v
LEFT JOIN batch_wh bw ON bw."BatchKey" = v."BatchKey"
WHERE v."BatchReleaseDateKey" <> -1
GROUP BY 1, 2, 3;

-- --- 03: dispatched and stocked, at the destination warehouse ------------
CREATE OR REPLACE TABLE stg._ai_da_shipped AS
SELECT v."DurableMedicineKey",
       v."WarehouseKey",
       v."DispatchDateKey"              AS "DateKey",
       sum(v."ShippedQuantityPacks")    AS "ShippedPacks",
       sum(v."DamagedQuantityPacks")    AS "ShipDamagedPacks",
       sum(v."ShortQuantityPacks")      AS "ShipShortPacks",
       sum(v."OTIFCount")               AS "OTIFLines",
       count(*)                         AS "ShipmentLines",
       avg(v."ActualLeadTimeDays")      AS "AvgActualLeadTimeDays"
FROM ai.v_fact_shipment_line v
WHERE v."DispatchDateKey" <> -1 AND v."WarehouseKey" > 0
GROUP BY 1, 2, 3;

-- --- IN TRANSIT: a running position, not a sum --------------------------
-- Only evaluated over the spine's day window, because this is a cross join of
-- open shipment lines against days and would otherwise span the whole calendar.
CREATE OR REPLACE TABLE stg._ai_da_in_transit AS
WITH lines AS (
    SELECT v."DurableMedicineKey", v."WarehouseKey",
           dd."FullDate" AS dispatch_date,
           ds."FullDate" AS stocked_date,
           v."ShippedQuantityPacks" AS packs
    FROM ai.v_fact_shipment_line v
    JOIN ai."DimDate" dd ON dd."DateKey" = v."DispatchDateKey"
    LEFT JOIN ai."DimDate" ds ON ds."DateKey" = v."StockedDateKey"
    WHERE v."DispatchDateKey" <> -1 AND v."WarehouseKey" > 0
),
days AS (
    SELECT "DateKey", "FullDate" FROM ai."DimDate"
    WHERE "DateKey" BETWEEN (SELECT min_date_key FROM stg._ai_window)
                        AND (SELECT max_date_key FROM stg._ai_window)
)
SELECT l."DurableMedicineKey",
       l."WarehouseKey",
       d."DateKey",
       sum(l.packs)  AS "InTransitPacks",
       count(*)      AS "InTransitLines"
FROM lines l
JOIN days d ON d."FullDate" >= l.dispatch_date
           AND (l.stocked_date IS NULL OR d."FullDate" < l.stocked_date)
GROUP BY 1, 2, 3;

-- --- receipts ------------------------------------------------------------
CREATE OR REPLACE TABLE stg._ai_da_receipts AS
SELECT v."DurableMedicineKey",
       v."WarehouseKey",
       v."ReceiptDateKey"                        AS "DateKey",
       sum(v."ReceivedQuantityPacks")            AS "ReceivedPacks",
       sum(v."PutawayQuantityPacks")             AS "PutawayPacks",
       sum(v."QuarantineQuantityPacksAtReceipt") AS "QuarantinedAtReceiptPacks",
       avg(v."DockToStockHours")                 AS "AvgDockToStockHours",
       count(*)                                  AS "Receipts"
FROM ai.v_fact_inventory_receipt v
WHERE v."ReceiptDateKey" <> -1 AND v."WarehouseKey" > 0
GROUP BY 1, 2, 3;
