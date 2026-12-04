-- =====================================================================
-- ier_27_dim_junk.sql  —  Phase 2 STEP 3h: the three junk dimensions
-- File: sql/ier/ier_27_dim_junk.sql
--
-- 24 low-cardinality flags and codes would otherwise sit on the facts as 24
-- extra columns each. They are collapsed into three junk dimensions, holding
-- ONLY the combinations that actually occur (not the Cartesian product):
--
--   DimMfgStatus        8 columns from 02  -> FactManufacturingBatch
--   DimDeliveryStatus  10 columns from 03  -> FactShipmentLine
--   DimInventoryStatus  6 columns from 04  -> FactInventorySnapshot
--
-- Every one of these is the SOURCE's own flag, carried unchanged. Our own
-- computed measures (FEFOApplicableFlag, FEFOViolationFlag, ExpiryBucket, ...)
-- live on the facts under DIFFERENT names, so the two can be compared and
-- neither overwrites the other (decision D7).
--
-- D8: the literal string 'None' was turned into NULL in ier_10_validate.sql;
-- here it becomes the explicit member 'N/A', so a slicer shows a real value
-- instead of a blank and COUNT works.
-- =====================================================================

-- ---------------------------------------------------------------------
-- DimMfgStatus
-- ---------------------------------------------------------------------
INSERT INTO ier."DimMfgStatus"
    ("PlanningRunType", "ManufacturingPriority", "DemandSignalSource", "BatchStatus",
     "QualityTestStatus", "DeviationFlag", "DeviationCategory", "DelayReason")
SELECT DISTINCT
    coalesce(planning_run_type, 'N/A'),
    coalesce(manufacturing_priority, 'N/A'),
    coalesce(demand_signal_source, 'N/A'),
    coalesce(batch_status, 'N/A'),
    coalesce(quality_test_status, 'N/A'),
    coalesce(deviation_flag, 'N'),
    coalesce(deviation_category, 'N/A'),
    coalesce(delay_reason, 'N/A')
FROM stg._clean_mfg
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------
-- DimDeliveryStatus   (shared forward to Phase 3: it is the denominator for
-- the cold-chain breach rate - how many shipments REQUIRED monitoring)
-- ---------------------------------------------------------------------
INSERT INTO ier."DimDeliveryStatus"
    ("ShipmentStatus", "TransportMode", "ColdChainRequiredFlag",
     "TemperatureMonitoringRequiredFlag", "TemperatureExcursionFlag",
     "ProofOfDeliveryFlag", "OnTimeDeliveryFlag", "InFullDeliveryFlag", "OTIFFlag",
     "DeliveryExceptionReason")
SELECT DISTINCT
    coalesce(shipment_status, 'N/A'),
    coalesce(transport_mode, 'N/A'),
    coalesce(cold_chain_required_flag, 'N'),
    coalesce(temp_monitoring_flag, 'N'),
    coalesce(temp_excursion_flag, 'N'),
    coalesce(pod_flag, 'N'),
    coalesce(on_time_flag, 'N'),
    coalesce(in_full_flag, 'N'),
    coalesce(otif_flag, 'N'),
    coalesce(delivery_exception_reason, 'N/A')
FROM stg._clean_delivery
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------
-- DimInventoryStatus  —  the SOURCE flags only, including the FEFO flag that
-- profiling proved is not reproducible. It is carried here honestly as
-- "what the WMS said", and compared against our own measure on the fact.
-- ---------------------------------------------------------------------
INSERT INTO ier."DimInventoryStatus"
    ("InventoryStatus", "StockoutFlag", "NearExpiryFlag", "FEFOComplianceFlag",
     "CycleCountPerformedFlag", "WarehouseActivityStatus")
SELECT DISTINCT
    coalesce(inventory_status, 'N/A'),
    coalesce(stockout_flag, 'N'),
    coalesce(near_expiry_flag, 'N'),
    coalesce(fefo_compliance_flag, 'N'),
    coalesce(cycle_count_flag, 'N'),
    coalesce(warehouse_activity_status, 'N/A')
FROM stg._clean_warehouse
ON CONFLICT DO NOTHING;
