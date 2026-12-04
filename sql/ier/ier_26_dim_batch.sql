-- =====================================================================
-- ier_26_dim_batch.sql  —  Phase 2 STEP 3g: DimBatch
-- File: sql/ier/ier_26_dim_batch.sql
--
-- The traceability spine of the whole mart: one row per production batch.
-- It is what lets a pack sitting in a warehouse today be traced back to the
-- shipment, the manufacturing order and the plant that made it (requirement R8).
--
-- It also carries CostPerReleasedPackUSD, which is the ONLY path from packs to
-- money in this phase: 04 has no cost or price column at all (decision D6). The
-- cost is NULL on the QA-failed batches, which WARN rule B14 counts; the facts
-- fall back to 0 there rather than dropping the row.
--
-- SCD Type 1 on the status columns: a batch's QA status can change from
-- 'Conditional pass' to 'Released', and the business wants the current status.
-- The batch's identity, dates and cost never change.
--
-- CONFORMED FORWARD to Phase 3 (SSCC18 -> shipment -> batch genealogy).
-- =====================================================================
INSERT INTO ier."DimBatch"
    ("ProductionBatchID", "ManufacturingOrderID", "MedicineID", "GTIN14", "PlantID",
     "BatchReleaseDate", "ExpiryDate", "ShelfLifeDays", "ReleasedQuantityPacks",
     "CostPerReleasedPackUSD", "BatchStatus", "QualityTestStatus")
SELECT production_batch_id, manufacturing_order_id, medicine_id, gtin14, plant_id,
       batch_release_date, expiry_date,
       date_diff('day', batch_release_date, expiry_date),
       released_qty, cost_per_pack, batch_status, quality_test_status
FROM stg._clean_mfg
WHERE production_batch_id IS NOT NULL AND production_batch_id <> ''
ON CONFLICT ("ProductionBatchID") DO UPDATE SET
    "BatchStatus"            = EXCLUDED."BatchStatus",
    "QualityTestStatus"      = EXCLUDED."QualityTestStatus",
    "ReleasedQuantityPacks"  = EXCLUDED."ReleasedQuantityPacks",
    "CostPerReleasedPackUSD" = coalesce(EXCLUDED."CostPerReleasedPackUSD",
                                        ier."DimBatch"."CostPerReleasedPackUSD");
