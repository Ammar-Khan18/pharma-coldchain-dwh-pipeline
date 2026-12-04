-- =====================================================================
-- ier_31_fact_manufacturing_batch.sql  —  Phase 2 STEP 4a
-- File: sql/ier/ier_31_fact_manufacturing_batch.sql
--
-- FactManufacturingBatch - TRANSACTION fact.
-- Grain: one row per manufacturing order = one production batch.
-- Append-only: ier_10_validate.sql already excluded orders already in the fact,
-- and ON CONFLICT DO NOTHING makes a re-run a no-op.
--
-- FIVE date roles on one row (DimDate is role-played, not copied):
--   OrderDate, PlannedCompletionDate, ActualCompletionDate, BatchReleaseDate,
--   ExpiryDate. The BUSINESS date - the one a time series is drawn on - is
--   BatchReleaseDate: that is when the packs become sellable.
--
-- MedicineKey is a POINT-IN-TIME SCD2 lookup on BatchReleaseDate, so a batch
-- keeps the medicine version that was true when it was released, exactly like
-- Phase 1's sales fact.
--
-- Every FK falls back to -1 (Unknown) rather than NULL, and ier_40_tests.sql
-- fails the run if any FK exceeds 1% unknowns.
-- =====================================================================
INSERT INTO ier."FactManufacturingBatch"
    ("OrderDateKey", "PlannedCompletionDateKey", "ActualCompletionDateKey",
     "BatchReleaseDateKey", "ExpiryDateKey", "MedicineKey", "PlantKey", "BatchKey",
     "MfgStatusKey", "ManufacturingOrderID", "ProductionBatchID",
     "PlannedQuantityPacks", "ActualQuantityPacks", "RejectedQuantityPacks",
     "ReleasedQuantityPacks", "YieldPct", "StandardBatchSizePacks",
     "ManufacturingLeadTimeDays", "SetupHours", "RunHours", "DowntimeHours",
     "DelayDays", "LaborCostUSD", "MaterialCostUSD", "OverheadCostUSD",
     "TotalManufacturingCostUSD", "CostPerReleasedPackUSD", "ShelfLifeDays",
     etl_batch_id)
SELECT
    coalesce(CAST(strftime(c.order_date, '%Y%m%d') AS INTEGER), -1),
    coalesce(CAST(strftime(c.planned_completion_date, '%Y%m%d') AS INTEGER), -1),
    coalesce(CAST(strftime(c.actual_completion_date, '%Y%m%d') AS INTEGER), -1),
    coalesce(CAST(strftime(c.batch_release_date, '%Y%m%d') AS INTEGER), -1),
    coalesce(CAST(strftime(c.expiry_date, '%Y%m%d') AS INTEGER), -1),
    coalesce(m_pit."MedicineKey", m_cur."MedicineKey", -1),
    coalesce(p."PlantKey", -1),
    coalesce(b."BatchKey", -1),
    coalesce(j."MfgStatusKey", -1),
    c.manufacturing_order_id, c.production_batch_id,
    c.planned_qty, c.actual_qty, c.rejected_qty, c.released_qty, c.yield_pct,
    c.standard_batch_size, c.mfg_lead_time_days,
    c.setup_hours, c.run_hours, c.downtime_hours, c.delay_days,
    c.labor_cost, c.material_cost, c.overhead_cost, c.total_cost, c.cost_per_pack,
    date_diff('day', c.batch_release_date, c.expiry_date),
    (SELECT etl_batch_id FROM stg._batch)
FROM stg._clean_mfg c
LEFT JOIN sdi."DimMedicine" m_pit
       ON m_pit."MedicineID" = c.medicine_id
      AND c.batch_release_date BETWEEN m_pit."EffectiveFrom" AND m_pit."EffectiveTo"
      AND m_pit."MedicineKey" <> -1
LEFT JOIN sdi."DimMedicine" m_cur
       ON m_cur."MedicineID" = c.medicine_id
      AND m_cur."IsCurrent" = 'Y' AND m_cur."MedicineKey" <> -1
LEFT JOIN ier."DimPlant" p ON p."PlantID" = c.plant_id AND p."PlantKey" <> -1
LEFT JOIN ier."DimBatch" b ON b."ProductionBatchID" = c.production_batch_id
                          AND b."BatchKey" <> -1
LEFT JOIN ier."DimMfgStatus" j
       ON j."PlanningRunType"       = coalesce(c.planning_run_type, 'N/A')
      AND j."ManufacturingPriority" = coalesce(c.manufacturing_priority, 'N/A')
      AND j."DemandSignalSource"    = coalesce(c.demand_signal_source, 'N/A')
      AND j."BatchStatus"           = coalesce(c.batch_status, 'N/A')
      AND j."QualityTestStatus"     = coalesce(c.quality_test_status, 'N/A')
      AND j."DeviationFlag"         = coalesce(c.deviation_flag, 'N')
      AND j."DeviationCategory"     = coalesce(c.deviation_category, 'N/A')
      AND j."DelayReason"           = coalesce(c.delay_reason, 'N/A')
ORDER BY 4                                   -- BatchReleaseDateKey: zone-map friendly
ON CONFLICT ("ManufacturingOrderID") DO NOTHING;
