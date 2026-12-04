-- =====================================================================
-- ier_28_conformed_copies.sql  —  Phase 2 STEP 3i: the conformed copies
-- File: sql/ier/ier_28_conformed_copies.sql
--
-- DimDate, DimMedicine and DimLocation are CONFORMED: Phase 1 owns them and
-- IER reuses them unchanged (DimDate's range and DimLocation's member list are
-- extended by STEPs 3a / 3b, which only ever INSERT).
--
-- The facts in `ier` resolve their keys against the Phase-1 originals in `sdi`,
-- so the keys are identical by construction. This step materialises a COPY of
-- each into `ier`, for one reason: serving/publish_mart.py publishes ONE DuckDB
-- schema into ONE Postgres schema, so without these copies `mart_ier` would
-- contain facts with dangling DateKey / MedicineKey / LocationKey and Power BI
-- could not build a model from it alone (decision D1).
--
-- DimLocation is here as well as DimDate and DimMedicine, which D1 did not
-- mention: DimWarehouse.LocationKey points at it, so leaving it out would
-- publish a dangling foreign key.
--
-- CREATE OR REPLACE TABLE ... AS SELECT: the copies always have exactly the
-- Phase-1 structure, so they cannot drift. This writes ONLY inside `ier`.
-- =====================================================================
CREATE OR REPLACE TABLE ier."DimDate"     AS SELECT * FROM sdi."DimDate";
CREATE OR REPLACE TABLE ier."DimMedicine" AS SELECT * FROM sdi."DimMedicine";
CREATE OR REPLACE TABLE ier."DimLocation" AS SELECT * FROM sdi."DimLocation";
