-- =====================================================================
-- 09_ods_ier_tables.sql  —  Phase 2 (IER) ODS landing tables
-- File: sql/postgres/09_ods_ier_tables.sql    Run as ida_user. Safe to re-run.
--
-- Same contract as the Phase-1 ODS (sql/postgres/02_ods_tables.sql): the raw CSV
-- exactly as received, EVERY source column TEXT, loads APPEND and never truncate,
-- three ETL audit columns on every row. Casting, zero-padding and all validation
-- happen later, in sql/ier/ier_10_validate.sql.
--
-- Keeping the columns TEXT is not cosmetic here either: GTIN14 (14), SSCC18 (18)
-- and the plant / warehouse GLNs (13) all carry significant LEADING ZEROS, and
-- 04 uses an EMPTY STRING for "not applicable" in DockToStockHours and
-- OrderPickingAccuracyPct, which a numeric column could not hold.
--
--   02_manufacturing_data.csv        -> ods.manufacturing          (561 rows)
--   03_manufacturer_delivery_data.csv-> ods.manufacturer_delivery  (999 rows)
--   04_warehouse_data.csv            -> ods.warehouse              (112,184 rows)
--
-- This file ADDS tables to the existing `ods` schema. It changes nothing that
-- Phase 1 reads or writes.
--
-- Ubuntu (WSL):
--   PGPASSWORD=ida_pass psql -h localhost -U ida_user -d ida_staging -f ~/pipeline/sql/postgres/09_ods_ier_tables.sql
-- =====================================================================

CREATE SCHEMA IF NOT EXISTS ods;

-- ---------------------------------------------------------------------
-- ods.manufacturing  <- 02_manufacturing_data.csv   (39 source columns, 561 baseline rows)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ods.manufacturing (
    "ManufacturingOrderID"      TEXT,
    "ProductionBatchID"         TEXT,
    "MedicineID"                TEXT,
    "GTIN14"                    TEXT,
    "PlantID"                   TEXT,
    "OrderDate"                 TEXT,
    "DemandSignalSource"        TEXT,
    "PlanningRunType"           TEXT,
    "ManufacturingPriority"     TEXT,
    "PlannedStartDate"          TEXT,
    "PlannedCompletionDate"     TEXT,
    "ActualStartDate"           TEXT,
    "ActualCompletionDate"      TEXT,
    "PlannedQuantityPacks"      TEXT,
    "ActualQuantityPacks"       TEXT,
    "RejectedQuantityPacks"     TEXT,
    "ReleasedQuantityPacks"     TEXT,
    "YieldPct"                  TEXT,
    "BatchStatus"               TEXT,
    "QualityTestStatus"         TEXT,
    "QualitySampleDate"         TEXT,
    "BatchReleaseDate"          TEXT,
    "ExpiryDate"                TEXT,
    "StandardBatchSizePacks"    TEXT,
    "ManufacturingLeadTimeDays" TEXT,
    "SetupHours"                TEXT,
    "RunHours"                  TEXT,
    "DowntimeHours"             TEXT,
    "DelayDays"                 TEXT,
    "DelayReason"               TEXT,
    "LaborCostUSD"              TEXT,
    "MaterialCostUSD"           TEXT,
    "OverheadCostUSD"           TEXT,
    "TotalManufacturingCostUSD" TEXT,
    "CostPerReleasedPackUSD"    TEXT,
    "DeviationFlag"             TEXT,
    "DeviationCategory"         TEXT,
    "SourceSystem"              TEXT,
    "RecordCreatedTimestampUTC" TEXT,
    etl_batch_id                TEXT,
    source_file                  TEXT,
    loaded_at                      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_ods_manufacturing_batch ON ods.manufacturing (etl_batch_id);

-- ---------------------------------------------------------------------
-- ods.manufacturer_delivery  <- 03_manufacturer_delivery_data.csv   (42 source columns, 999 baseline rows)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ods.manufacturer_delivery (
    "ShipmentID"                        TEXT,
    "ShipmentLineNumber"                TEXT,
    "SSCC18"                            TEXT,
    "ManufacturingOrderID"              TEXT,
    "ProductionBatchID"                 TEXT,
    "MedicineID"                        TEXT,
    "GTIN14"                            TEXT,
    "OriginPlantID"                     TEXT,
    "OriginPlantGLN"                    TEXT,
    "OriginPlantName"                   TEXT,
    "DestinationWarehouseID"            TEXT,
    "DestinationWarehouseGLN"           TEXT,
    "DestinationWarehouseName"          TEXT,
    "DestinationCity"                   TEXT,
    "DestinationState"                  TEXT,
    "DestinationCountryCode"            TEXT,
    "CarrierID"                         TEXT,
    "CarrierName"                       TEXT,
    "TransportMode"                     TEXT,
    "ColdChainRequiredFlag"             TEXT,
    "DispatchDate"                      TEXT,
    "PromisedDeliveryDate"              TEXT,
    "ActualDeliveryDate"                TEXT,
    "ShipmentStatus"                    TEXT,
    "ShippedQuantityPacks"              TEXT,
    "ReceivedQuantityPacks"             TEXT,
    "DamagedQuantityPacks"              TEXT,
    "ShortQuantityPacks"                TEXT,
    "DistanceMiles"                     TEXT,
    "TransitHours"                      TEXT,
    "OnTimeDeliveryFlag"                TEXT,
    "InFullDeliveryFlag"                TEXT,
    "OTIFFlag"                          TEXT,
    "FreightCostUSD"                    TEXT,
    "FreightCostPerPackUSD"             TEXT,
    "SealNumber"                        TEXT,
    "TemperatureMonitoringRequiredFlag" TEXT,
    "TemperatureExcursionFlag"          TEXT,
    "ProofOfDeliveryFlag"               TEXT,
    "DeliveryExceptionReason"           TEXT,
    "EPCISEventType"                    TEXT,
    "SourceSystem"                      TEXT,
    etl_batch_id                        TEXT,
    source_file                          TEXT,
    loaded_at                              TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_ods_manufacturer_delivery_batch ON ods.manufacturer_delivery (etl_batch_id);

-- ---------------------------------------------------------------------
-- ods.warehouse  <- 04_warehouse_data.csv   (41 source columns, 112,184 baseline rows)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ods.warehouse (
    "InventorySnapshotID"         TEXT,
    "SnapshotDate"                TEXT,
    "WarehouseLotID"              TEXT,
    "InboundShipmentID"           TEXT,
    "InboundShipmentLineNumber"   TEXT,
    "ProductionBatchID"           TEXT,
    "MedicineID"                  TEXT,
    "GTIN14"                      TEXT,
    "WarehouseID"                 TEXT,
    "WarehouseGLN"                TEXT,
    "WarehouseName"               TEXT,
    "StorageZoneID"               TEXT,
    "StorageCondition"            TEXT,
    "BatchExpiryDate"             TEXT,
    "DaysToExpiry"                TEXT,
    "InventoryStatus"             TEXT,
    "OpeningQuantityPacks"        TEXT,
    "ReceivedQuantityPacks"       TEXT,
    "PutawayQuantityPacks"        TEXT,
    "QuarantineQuantityPacks"     TEXT,
    "AvailableQuantityPacks"      TEXT,
    "ReservedQuantityPacks"       TEXT,
    "PickedQuantityPacks"         TEXT,
    "ShippedQuantityPacks"        TEXT,
    "TransferInQuantityPacks"     TEXT,
    "TransferOutQuantityPacks"    TEXT,
    "DamagedQuantityPacks"        TEXT,
    "ExpiredQuantityPacks"        TEXT,
    "AdjustmentQuantityPacks"     TEXT,
    "ClosingQuantityPacks"        TEXT,
    "StockoutFlag"                TEXT,
    "NearExpiryFlag"              TEXT,
    "FEFOComplianceFlag"          TEXT,
    "CycleCountPerformedFlag"     TEXT,
    "CycleCountVariancePacks"     TEXT,
    "DockToStockHours"            TEXT,
    "OrderPickingAccuracyPct"     TEXT,
    "AllocatedBinCapacityPacks"   TEXT,
    "WarehouseTotalCapacityPacks" TEXT,
    "WarehouseActivityStatus"     TEXT,
    "SourceSystem"                TEXT,
    etl_batch_id                  TEXT,
    source_file                    TEXT,
    loaded_at                        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_ods_warehouse_batch ON ods.warehouse (etl_batch_id);

-- ---------------------------------------------------------------------
-- Indexes on the keys the IER transform reads by (natural keys for the
-- "latest row per key" window, loaded_at for its ORDER BY, and the lot /
-- snapshot columns the fact loads and the carry-forward generator scan use).
-- ---------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS ix_ods_manufacturing_order
    ON ods.manufacturing ("ManufacturingOrderID");
CREATE INDEX IF NOT EXISTS ix_ods_manufacturing_batch_id
    ON ods.manufacturing ("ProductionBatchID");
CREATE INDEX IF NOT EXISTS ix_ods_manufacturing_loaded
    ON ods.manufacturing (loaded_at);

CREATE INDEX IF NOT EXISTS ix_ods_delivery_line
    ON ods.manufacturer_delivery ("ShipmentID", "ShipmentLineNumber");
CREATE INDEX IF NOT EXISTS ix_ods_delivery_batch_id
    ON ods.manufacturer_delivery ("ProductionBatchID");
CREATE INDEX IF NOT EXISTS ix_ods_delivery_loaded
    ON ods.manufacturer_delivery (loaded_at);

CREATE INDEX IF NOT EXISTS ix_ods_warehouse_snapshot
    ON ods.warehouse ("InventorySnapshotID");
CREATE INDEX IF NOT EXISTS ix_ods_warehouse_lot_day
    ON ods.warehouse ("WarehouseLotID", "SnapshotDate");
CREATE INDEX IF NOT EXISTS ix_ods_warehouse_date
    ON ods.warehouse ("SnapshotDate");
CREATE INDEX IF NOT EXISTS ix_ods_warehouse_loaded
    ON ods.warehouse (loaded_at);

-- refresh planner statistics so these indexes can be chosen
ANALYZE ods.manufacturing;
ANALYZE ods.manufacturer_delivery;
ANALYZE ods.warehouse;
