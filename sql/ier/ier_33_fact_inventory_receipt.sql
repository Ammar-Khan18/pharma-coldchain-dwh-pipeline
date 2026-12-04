-- =====================================================================
-- ier_33_fact_inventory_receipt.sql  —  Phase 2 STEP 4c
-- File: sql/ier/ier_33_fact_inventory_receipt.sql
--
-- FactInventoryReceipt - TRANSACTION fact.
-- Grain: one warehouse lot on its receipt day. One row per WarehouseLotID.
--
-- WHY THIS FACT EXISTS. 04 carries three receipt-only measures -
-- ReceivedQuantityPacks, PutawayQuantityPacks and DockToStockHours - which are
-- non-zero on 964 of its 112,184 rows: they are 99.14% empty. Leaving them on
-- the daily snapshot would put a transaction-grain measure on a snapshot-grain
-- fact, which is a grain error: any AVG(DockToStockHours) over the snapshot
-- would be averaging over 111,220 blank days. They are split out here, and the
-- snapshot keeps only the stock-position measures.
--
-- A receipt row is the lot's FIRST SnapshotDate, which the profiling showed is
-- the same day as the shipment line's ActualDeliveryDate for all 964 baseline
-- lots (lag 0, min 0, max 0).
--
-- ValueAtCostUSD is the first place packs become money: received packs x
-- DimBatch.CostPerReleasedPackUSD (D6). Where the batch cost is NULL (the five
-- QA-failed batches, WARN B14) it falls back to 0 rather than dropping the row.
-- =====================================================================
INSERT INTO ier."FactInventoryReceipt"
    ("ReceiptDateKey", "ExpiryDateKey", "MedicineKey", "WarehouseKey", "StorageZoneKey",
     "BatchKey", "WarehouseLotID", "InboundShipmentID", "InboundShipmentLineNumber",
     "ReceivedQuantityPacks", "PutawayQuantityPacks", "QuarantineQuantityPacksAtReceipt",
     "DockToStockHours", "DaysToExpiryAtReceipt", "ValueAtCostUSD", etl_batch_id)
WITH receipt_day AS (
    -- the lot's first day in THIS batch of clean rows; ranked so a lot that is
    -- re-delivered in a later refresh cannot produce a second receipt row
    SELECT *, row_number() OVER (PARTITION BY warehouse_lot_id
                                 ORDER BY snapshot_date) AS rn
    FROM stg._clean_warehouse
)
SELECT
    coalesce(CAST(strftime(c.snapshot_date, '%Y%m%d') AS INTEGER), -1),
    coalesce(CAST(strftime(c.batch_expiry_date, '%Y%m%d') AS INTEGER), -1),
    coalesce(m_pit."MedicineKey", m_cur."MedicineKey", -1),
    coalesce(w."WarehouseKey", -1),
    coalesce(z."StorageZoneKey", -1),
    coalesce(b."BatchKey", -1),
    c.warehouse_lot_id, c.inbound_shipment_id, c.inbound_shipment_line_number,
    c.received_qty, c.putaway_qty, c.quarantine_qty,
    c.dock_to_stock_hours, c.days_to_expiry,
    round(c.received_qty * coalesce(b."CostPerReleasedPackUSD", 0), 2),
    (SELECT etl_batch_id FROM stg._batch)
FROM receipt_day c
LEFT JOIN sdi."DimMedicine" m_pit
       ON m_pit."MedicineID" = c.medicine_id
      AND c.snapshot_date BETWEEN m_pit."EffectiveFrom" AND m_pit."EffectiveTo"
      AND m_pit."MedicineKey" <> -1
LEFT JOIN sdi."DimMedicine" m_cur
       ON m_cur."MedicineID" = c.medicine_id
      AND m_cur."IsCurrent" = 'Y' AND m_cur."MedicineKey" <> -1
LEFT JOIN ier."DimWarehouse"   w ON w."WarehouseID"   = c.warehouse_id   AND w."WarehouseKey"   <> -1
LEFT JOIN ier."DimStorageZone" z ON z."StorageZoneID" = c.storage_zone_id AND z."StorageZoneKey" <> -1
LEFT JOIN ier."DimBatch"       b ON b."ProductionBatchID" = c.production_batch_id
                                 AND b."BatchKey" <> -1
WHERE c.rn = 1
  AND c.received_qty > 0                      -- a receipt row, not a carried-forward day
ORDER BY 1
ON CONFLICT ("WarehouseLotID") DO NOTHING;
