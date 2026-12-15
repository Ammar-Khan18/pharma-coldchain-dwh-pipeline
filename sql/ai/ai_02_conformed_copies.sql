-- =====================================================================
-- ai_02_conformed_copies.sql — the conformed dimensions, copied into `ai`.
-- File: sql/ai/ai_02_conformed_copies.sql
--
-- Exactly the pattern ier_28_conformed_copies.sql and eet_28_conformed_reads.sql
-- already use, and for the same reason: serving/publish_mart.py publishes ONE
-- DuckDB schema into ONE Postgres schema, so without these copies `mart_ai`
-- would hold facts with dangling DateKey / MedicineKey / WarehouseKey and
-- Power BI could not build a model from it alone (decision D1).
--
-- Phase 0 compared these key-by-key across sdi / ier / eet and found ZERO
-- mismatches (DimDate 2,558 each, DimMedicine 73 each, DimLocation 23 each,
-- DimWarehouse 7, DimBatch 602, DimCarrier 6, DimPlant 5), so a copy cannot
-- drift -- and test AI-T2 re-checks it on every run rather than trusting that.
--
-- CREATE OR REPLACE TABLE ... AS SELECT: the copies always have exactly the
-- owning mart's structure. This writes ONLY inside `ai`.
-- =====================================================================

-- owned by SDI
CREATE OR REPLACE TABLE ai."DimDate"      AS SELECT * FROM sdi."DimDate";
CREATE OR REPLACE TABLE ai."DimMedicine"  AS SELECT * FROM sdi."DimMedicine";
CREATE OR REPLACE TABLE ai."DimLocation"  AS SELECT * FROM sdi."DimLocation";
CREATE OR REPLACE TABLE ai."DimPharmacy"  AS SELECT * FROM sdi."DimPharmacy";
CREATE OR REPLACE TABLE ai."DimHospital"  AS SELECT * FROM sdi."DimHospital";

-- owned by IER
CREATE OR REPLACE TABLE ai."DimWarehouse" AS SELECT * FROM ier."DimWarehouse";
CREATE OR REPLACE TABLE ai."DimBatch"     AS SELECT * FROM ier."DimBatch";
CREATE OR REPLACE TABLE ai."DimPlant"     AS SELECT * FROM ier."DimPlant";
CREATE OR REPLACE TABLE ai."DimCarrier"   AS SELECT * FROM ier."DimCarrier";

-- owned by EET. Carried so the cold-chain pages can label a severity band and
-- name the vehicle behind an excursion without reaching outside mart_ai.
CREATE OR REPLACE TABLE ai."DimSeverity"  AS SELECT * FROM eet."DimSeverity";
CREATE OR REPLACE TABLE ai."DimVehicle"   AS SELECT * FROM eet."DimVehicle";

-- The two zone dimensions are NOT copied. They do not conform: ier."DimStorageZone"
-- has 85 members keyed on StorageZoneKey, eet."DimZone" has 25 keyed on ZoneKey,
-- and only 15 of 24 StorageZoneIDs overlap. The constellation conforms at
-- WAREHOUSE level and publishes the 24-of-84 instrumentation gap (28.6 %) as a
-- KPI instead of pretending the two dimensions are one. See docs/ai_design.md
-- section 3.3.
