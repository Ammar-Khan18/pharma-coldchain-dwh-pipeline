-- =====================================================================
-- ier_34_fact_inventory_snapshot.sql  —  Phase 2 STEP 4d
-- File: sql/ier/ier_34_fact_inventory_snapshot.sql
--
-- FactInventorySnapshot - PERIODIC SNAPSHOT, and a SPARSE one.
-- Grain: one row per warehouse lot per day it is open (InventorySnapshotID).
--
-- SPARSE is the single most important modelling fact in this phase. A lot
-- enters on its delivery date and LEAVES when it is depleted - it does not
-- reappear every day for ever. Two consequences are designed for here and
-- enforced by the tests:
--   * the stock measures are SEMI-ADDITIVE: they may be summed across lots,
--     warehouses and medicines, but NEVER across SnapshotDate. Summing across
--     days counts the same packs once per day.
--   * a STOCKOUT is the ABSENCE of rows, so it cannot be seen on this fact at
--     all. It is detected on the DENSE aggregate agg_wh_med_day (D10).
--
-- Derived here (all named differently from the source's own flags, which live
-- in DimInventoryStatus, so the two can be compared honestly - D7):
--   DepletionPacks = Opening - Closing, the daily draw-down
--   ExpiryBucket   = banded DaysToExpiry (bounds from config/ier_thresholds.yaml)
--   ValueAtCostUSD = Closing x DimBatch.CostPerReleasedPackUSD (D6)
-- FEFO measures are a second pass (ier_35), because they compare a lot with the
-- OTHER lots of the same medicine in the same warehouse on the same day.
-- =====================================================================
INSERT INTO ier."FactInventorySnapshot"
    ("SnapshotDateKey", "ExpiryDateKey", "MedicineKey", "WarehouseKey", "StorageZoneKey",
     "BatchKey", "InventoryStatusKey", "InventorySnapshotID", "WarehouseLotID",
     "InboundShipmentID", "InboundShipmentLineNumber", "OpeningQuantityPacks",
     "ClosingQuantityPacks", "AvailableQuantityPacks", "ReservedQuantityPacks",
     "QuarantineQuantityPacks", "PickedQuantityPacks", "ShippedQuantityPacks",
     "TransferInQuantityPacks", "TransferOutQuantityPacks", "DamagedQuantityPacks",
     "ExpiredQuantityPacks", "AdjustmentQuantityPacks", "CycleCountVariancePacks",
     "DepletionPacks", "DaysToExpiry", "ExpiryBucket", "CostPerReleasedPackUSD",
     "ValueAtCostUSD", "OrderPickingAccuracyPct", "AllocatedBinCapacityPacks",
     "LotsInStockSameWhMed", "FEFOApplicableFlag", "FEFOViolationFlag",
     "FEFOViolationPacks", etl_batch_id)
SELECT
    coalesce(CAST(strftime(c.snapshot_date, '%Y%m%d') AS INTEGER), -1),
    coalesce(CAST(strftime(c.batch_expiry_date, '%Y%m%d') AS INTEGER), -1),
    coalesce(m_pit."MedicineKey", m_cur."MedicineKey", -1),
    coalesce(w."WarehouseKey", -1),
    coalesce(z."StorageZoneKey", -1),
    coalesce(b."BatchKey", -1),
    coalesce(j."InventoryStatusKey", -1),
    c.inventory_snapshot_id, c.warehouse_lot_id,
    c.inbound_shipment_id, c.inbound_shipment_line_number,
    c.opening_qty, c.closing_qty, c.available_qty, c.reserved_qty, c.quarantine_qty,
    c.picked_qty, c.shipped_qty, c.transfer_in_qty, c.transfer_out_qty,
    c.damaged_qty, c.expired_qty, c.adjustment_qty, c.cycle_count_variance,
    c.opening_qty - c.closing_qty                                AS depletion_packs,
    c.days_to_expiry,
    CASE WHEN c.days_to_expiry <= 0  THEN 'Expired'
         WHEN c.days_to_expiry <= 30 THEN '0-30 days'
         WHEN c.days_to_expiry <= 60 THEN '31-60 days'
         WHEN c.days_to_expiry <= 90 THEN '61-90 days'
         ELSE '>90 days' END                                      AS expiry_bucket,
    b."CostPerReleasedPackUSD",
    round(c.closing_qty * coalesce(b."CostPerReleasedPackUSD", 0), 2),
    c.order_picking_accuracy_pct,
    c.allocated_bin_capacity,
    0, 'N', 'N', 0,                            -- the four FEFO measures: see ier_35
    (SELECT etl_batch_id FROM stg._batch)
FROM stg._clean_warehouse c
LEFT JOIN sdi."DimMedicine" m_pit
       ON m_pit."MedicineID" = c.medicine_id
      AND c.snapshot_date BETWEEN m_pit."EffectiveFrom" AND m_pit."EffectiveTo"
      AND m_pit."MedicineKey" <> -1
LEFT JOIN sdi."DimMedicine" m_cur
       ON m_cur."MedicineID" = c.medicine_id
      AND m_cur."IsCurrent" = 'Y' AND m_cur."MedicineKey" <> -1
LEFT JOIN ier."DimWarehouse"   w ON w."WarehouseID"   = c.warehouse_id    AND w."WarehouseKey"   <> -1
LEFT JOIN ier."DimStorageZone" z ON z."StorageZoneID" = c.storage_zone_id AND z."StorageZoneKey" <> -1
LEFT JOIN ier."DimBatch"       b ON b."ProductionBatchID" = c.production_batch_id
                                 AND b."BatchKey" <> -1
LEFT JOIN ier."DimInventoryStatus" j
       ON j."InventoryStatus"         = coalesce(c.inventory_status, 'N/A')
      AND j."StockoutFlag"            = coalesce(c.stockout_flag, 'N')
      AND j."NearExpiryFlag"          = coalesce(c.near_expiry_flag, 'N')
      AND j."FEFOComplianceFlag"      = coalesce(c.fefo_compliance_flag, 'N')
      AND j."CycleCountPerformedFlag" = coalesce(c.cycle_count_flag, 'N')
      AND j."WarehouseActivityStatus" = coalesce(c.warehouse_activity_status, 'N/A')
ORDER BY 1                                     -- SnapshotDateKey: zone-map friendly
ON CONFLICT ("InventorySnapshotID") DO NOTHING;

-- The four FEFO measures above are placeholders on purpose: they compare a lot
-- with the OTHER lots of the same medicine in the same warehouse on the same
-- day, which cannot be done row-by-row in this INSERT. ier_35_fefo_measures.sql
-- is the second pass that fills them in, and it also closes the fourth
-- milestone of FactShipmentLine (StockedDateKey / StockedFlag /
-- DaysDispatchToStocked), which is only knowable once these rows exist.
