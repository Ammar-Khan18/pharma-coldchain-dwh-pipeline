-- =====================================================================
-- eet_28_conformed_reads.sql — materialise conformed dims into `eet`.
--
-- The conformed dims live in sdi.* and ier.* in the same DuckDB file.
-- Copying them into eet.* makes mart_eet a self-contained Power BI model
-- (same pattern as ier_28_conformed_copies.sql).
--
-- Idempotent: drops its copies first, then rewrites them.
-- =====================================================================

DROP TABLE IF EXISTS eet."DimDate";
DROP TABLE IF EXISTS eet."DimMedicine";
DROP TABLE IF EXISTS eet."DimLocation";
DROP TABLE IF EXISTS eet."DimWarehouse";
DROP TABLE IF EXISTS eet."DimCarrier";
DROP TABLE IF EXISTS eet."DimPlant";
DROP TABLE IF EXISTS eet."DimBatch";

-- Prefer IER's copy (extended to 2029) when it exists; fall back to SDI.
CREATE TABLE eet."DimDate"     AS SELECT * FROM ier."DimDate";
CREATE TABLE eet."DimMedicine" AS SELECT * FROM ier."DimMedicine";
CREATE TABLE eet."DimLocation" AS SELECT * FROM ier."DimLocation";
CREATE TABLE eet."DimWarehouse" AS SELECT * FROM ier."DimWarehouse";
CREATE TABLE eet."DimCarrier"  AS SELECT * FROM ier."DimCarrier";
CREATE TABLE eet."DimPlant"    AS SELECT * FROM ier."DimPlant";
CREATE TABLE eet."DimBatch"    AS SELECT * FROM ier."DimBatch";
