-- =====================================================================
-- ai_01_schema.sql — Milestone 5: the All-Integrated (AI) schema.
-- File: sql/ai/ai_01_schema.sql
--
-- The AI mart is a FACT CONSTELLATION, not a fourth copy of the data. It adds
-- one dimension (DimMedicineDurable), three facts and one bridge on top of the
-- conformed dimensions that SDI, IER and EET already share, and it duplicates
-- no existing fact row.
--
-- Integration grain: DurableMedicineKey x WarehouseKey x DateKey.
--   * 01 master data, 02 manufacturing, 03 delivery, 04 warehouse, 05 pharmacy
--     sales and 07 IoT all carry a warehouse natively (05 through the three
--     degenerate columns added by conformance fix F1).
--   * 06 hospital demand is monthly and warehouse-free; it is ALLOCATED to
--     warehouses by each warehouse's share of pharmacy sales for the same
--     (medicine, month), with the monthly total preserved exactly (test AI-T6).
--
-- Safe to run many times: everything is IF NOT EXISTS / CREATE OR REPLACE.
-- Identifiers are double-quoted so PascalCase survives into Postgres.
-- =====================================================================

CREATE SCHEMA IF NOT EXISTS ai;

-- ---------------------------------------------------------------------
-- DimMedicineDurable — the durable-key dimension (conformance fix F5)
--
-- sdi."DimMedicine" is SCD2: 63 MedicineIDs became 73 MedicineKeys, and facts
-- in all three marts legitimately point at NON-CURRENT versions (sdi 50,355
-- rows, ier 10,272, eet 7,930). Comparing supply with demand on MedicineKey
-- would therefore split one medicine across up to three rows. Every integrated
-- fact carries BOTH keys: DurableMedicineKey for cross-mart comparison and
-- MedicineKey so point-in-time attributes stay queryable.
--
-- Only PresClass and the SCD2 bookkeeping columns differ between a medicine's
-- versions (verified in Phase 0, docs/milestone5_discovery.md section 3), so
-- every other attribute is unambiguous on the durable row.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ai."DimMedicineDurable" (
    "DurableMedicineKey" INTEGER PRIMARY KEY,
    "MedicineID"         VARCHAR,          -- the durable natural key
    "InternalSKU"        VARCHAR,          -- DimMedicine's SCD2 natural key
    "GTIN14"             VARCHAR,
    "MedName"            VARCHAR,
    "TherapeuticClass"   VARCHAR,
    "DiseaseCategory"    VARCHAR,
    "ICD10Category"      VARCHAR,
    "DosageStrength"     VARCHAR,
    "Route"              VARCHAR,
    "PackSize"           VARCHAR,
    "BaseUOM"            VARCHAR,
    "ColdChainFlag"      VARCHAR(1),
    "ControlledMedFlag"  VARCHAR(1),
    "ShelfLife"          VARCHAR,
    "VersionCount"       INTEGER,          -- how many SCD2 versions exist
    "CurrentMedicineKey" INTEGER,          -- the IsCurrent='Y' version
    "CurrentPresClass"   VARCHAR,          -- the SCD2-tracked attribute, as of now
    "CurrentProductStatus" VARCHAR,
    UNIQUE ("MedicineID")
);

-- ---------------------------------------------------------------------
-- FactBatchLifecycle — fact 13, an ACCUMULATING SNAPSHOT.
--
-- One row per production batch, from manufacturing order to expiry, with a
-- date key per milestone. Unlike every other table in this mart it is NOT
-- rebuilt from scratch: rows are UPDATED IN PLACE as later milestones arrive
-- (ai_42 uses INSERT OR REPLACE against this primary key), which is what an
-- accumulating snapshot is for and why the table is declared here rather than
-- created by CREATE OR REPLACE in the transform.
--
-- Milestone date keys are -1 until the milestone happens. A batch released
-- yesterday legitimately has -1 in every column after "BatchReleaseDateKey";
-- that is the fact, not a defect, and "LifecycleStage" names where it has got
-- to. Lags are NULL, not 0, while the pair of dates they need is incomplete.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ai."FactBatchLifecycle" (
    "BatchKey"                 INTEGER PRIMARY KEY,
    "ProductionBatchID"        VARCHAR,
    "ManufacturingOrderID"     VARCHAR,
    "DurableMedicineKey"       INTEGER,
    "MedicineKey"              INTEGER,
    "PlantKey"                 INTEGER,
    "WarehouseKey"             INTEGER,   -- the warehouse it reached, else -1
    -- milestones, in order
    "OrderDateKey"             INTEGER,
    "ActualCompletionDateKey"  INTEGER,
    "BatchReleaseDateKey"      INTEGER,
    "FirstDispatchDateKey"     INTEGER,
    "FirstDeliveryDateKey"     INTEGER,
    "FirstStockedDateKey"      INTEGER,
    "FirstReceiptDateKey"      INTEGER,
    "FirstSnapshotDateKey"     INTEGER,
    "LastSnapshotDateKey"      INTEGER,
    "FirstSaleDateKey"         INTEGER,
    "LastSaleDateKey"          INTEGER,
    "FirstExcursionDateKey"    INTEGER,
    "ExpiryDateKey"            INTEGER,
    -- lags between them, in days
    "OrderToCompletionDays"    INTEGER,
    "CompletionToReleaseDays"  INTEGER,
    "ReleaseToDispatchDays"    INTEGER,
    "DispatchToDeliveryDays"   INTEGER,
    "DeliveryToStockedDays"    INTEGER,
    "ReleaseToFirstSaleDays"   INTEGER,
    "ShelfLifeRemainingAtStockDays" INTEGER,
    -- quantities along the way
    "PlannedQuantityPacks"     INTEGER,
    "ReleasedQuantityPacks"    INTEGER,
    "RejectedQuantityPacks"    INTEGER,
    "ShippedQuantityPacks"     INTEGER,
    "ReceivedQuantityPacks"    INTEGER,
    "SoldQuantityPacks"        INTEGER,
    "CurrentOnHandPacks"       INTEGER,
    "ExpiredQuantityPacks"     INTEGER,
    "QuarantineQuantityPacks"  INTEGER,
    "TotalManufacturingCostUSD" DOUBLE,
    "CostPerReleasedPackUSD"   DOUBLE,
    -- cold chain over the batch's whole life
    "ExcursionCount"           INTEGER,
    "ExcursionMinutes"         INTEGER,
    "ExcursionDegreeMinutes"   DOUBLE,
    "WorstSeverityBand"        VARCHAR,
    "MonitoredDays"            INTEGER,
    -- state
    "MilestonesComplete"       INTEGER,
    "LifecycleStage"           VARCHAR,
    "IsExpiredFlag"            INTEGER,
    "IsFullyShippedFlag"       INTEGER,
    "RecallExposureFlag"       INTEGER,
    "BatchStatus"              VARCHAR,
    "QualityTestStatus"        VARCHAR,
    "last_refreshed_at"        TIMESTAMP
);
