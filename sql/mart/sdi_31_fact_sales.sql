-- =====================================================================
-- sdi_31_fact_sales.sql  —  Phase 1 transform STEP 3a: FactPharmacySales (DuckDB)
-- Grain: one row per SalesTransactionID. Append-only (new rows only; the clean
-- step already excluded SalesTransactionIDs already in the fact).
--   DateKey      = SalesDate as YYYYMMDD
--   MedicineKey  = point-in-time SCD2 (MedicineID + SalesDate in [EffectiveFrom,EffectiveTo]);
--                  else the IsCurrent version; else -1
--   PharmacyKey  = lookup by (PharmacyID, SalesChannel) [decision R1]; else -1
--   NetSales = GrossSales - Discount ; GrossMargin = NetSales - COGS (computed in clean step)
--   MfgCost/MRP/ListTradePrice = master prices looked up by MedicineID
--   etl_batch_id carried from the ODS. Insert ORDER BY DateKey (zone-map friendly).
-- =====================================================================
INSERT INTO sdi."FactPharmacySales"
    ("DateKey", "MedicineKey", "PharmacyKey", "SalesTransactionID", "CustomerSegment",
     "SourceWarehouseID", "WarehouseLotID", "ProductionBatchID",
     "QuantitySold", "ReturnedQty", "GrossSales", "Discount", "NetSales", "SalesTax",
     "COGS", "GrossMargin", "DaysToExpiryAtSale", "MfgCost", "MRP", "ListTradePrice",
     etl_batch_id)
SELECT
    CAST(strftime(c.sales_date, '%Y%m%d') AS INTEGER) AS date_key,
    COALESCE(m_pit."MedicineKey", m_cur."MedicineKey", -1),
    COALESCE(p."PharmacyKey", -1),
    c.sales_transaction_id,
    c.customer_segment,
    c.source_warehouse_id, c.warehouse_lot_id, c.production_batch_id,
    c.quantity_sold, c.returned_qty, c.gross_sales, c.discount, c.net_sales,
    c.sales_tax, c.cogs, c.gross_margin, c.days_to_expiry_at_sale,
    mp.mfg_cost, mp.mrp, mp.list_trade_price,
    c.src_etl_batch_id
FROM stg._clean_sales c
LEFT JOIN sdi."DimMedicine" m_pit
       ON m_pit."MedicineID" = c.medicine_id
      AND c.sales_date BETWEEN m_pit."EffectiveFrom" AND m_pit."EffectiveTo"
      AND m_pit."MedicineKey" <> -1
LEFT JOIN sdi."DimMedicine" m_cur
       ON m_cur."MedicineID" = c.medicine_id
      AND m_cur."IsCurrent" = 'Y'
      AND m_cur."MedicineKey" <> -1
LEFT JOIN sdi."DimPharmacy" p
       ON p."PharmacyID" = c.pharmacy_id
      AND p."SalesChannel" = c.sales_channel
      AND p."PharmacyKey" <> -1
LEFT JOIN stg._clean_master mp ON mp.medicine_id = c.medicine_id
ORDER BY date_key
ON CONFLICT ("SalesTransactionID") DO NOTHING;

-- ---------------------------------------------------------------------
-- Milestone 5 fix F1 backfill. The fact is append-only and the clean step
-- excludes SalesTransactionIDs already present, so rows loaded before M5
-- would keep NULL in the three new degenerate columns. This one-time,
-- idempotent backfill fills them; after the first run it matches no rows.
-- rn = 1 keeps it deterministic when the ODS holds a re-landed duplicate.
-- ---------------------------------------------------------------------
UPDATE sdi."FactPharmacySales" f
SET "SourceWarehouseID" = s.source_warehouse_id,
    "WarehouseLotID"    = s.warehouse_lot_id,
    "ProductionBatchID" = s.production_batch_id
FROM (
    SELECT "SalesTransactionID"  AS sales_transaction_id,
           "SourceWarehouseID"   AS source_warehouse_id,
           "WarehouseLotID"      AS warehouse_lot_id,
           "ProductionBatchID"   AS production_batch_id
    FROM pg.ods.pharmacy_sales
    QUALIFY row_number() OVER (PARTITION BY "SalesTransactionID"
                               ORDER BY loaded_at DESC) = 1
) s
WHERE s.sales_transaction_id = f."SalesTransactionID"
  AND f."SourceWarehouseID" IS NULL;
