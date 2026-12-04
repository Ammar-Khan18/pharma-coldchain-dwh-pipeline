-- =====================================================================
-- ier_00_drop_legacy.sql  —  Phase 2 (IER) transform STEP 0: drop legacy
-- File: sql/ier/ier_00_drop_legacy.sql
--
-- Drops ONLY objects inside the `ier` schema, so a rebuild can start from a
-- clean star without touching Phase 1.
--
-- SAFETY - this is the single most dangerous file in the project, so it is
-- written to be impossible to point at the wrong schema:
--   * every statement names ier."..." explicitly; there is no loop, no
--     variable and no "drop everything in this database" statement;
--   * `sdi`, `stg`, `main` and the attached Postgres database `pg` are never
--     named here at all;
--   * it is NOT part of the normal transform chain. ier_transform runs
--     ier_01_create_schema.sql (IF NOT EXISTS) on every run instead. This file
--     is run by hand, or by scripts/ier_reset_to_baseline.sh --confirm.
--
-- Run (DuckDB CLI, or through transform/transform_lib.run_sql_file):
--   duckdb ~/pipeline/marts/sdi_mart.duckdb -c ".read sql/ier/ier_00_drop_legacy.sql"
-- =====================================================================

-- facts first (nothing references them)
DROP TABLE IF EXISTS ier."FactInventorySnapshot";
DROP TABLE IF EXISTS ier."FactInventoryReceipt";
DROP TABLE IF EXISTS ier."FactShipmentLine";
DROP TABLE IF EXISTS ier."FactManufacturingBatch";

-- aggregates / query layer
DROP TABLE IF EXISTS ier."agg_wh_med_day";
DROP TABLE IF EXISTS ier."agg_near_expiry";
DROP TABLE IF EXISTS ier."agg_fefo_wh_month";
DROP TABLE IF EXISTS ier."agg_supply_month";

-- IER-owned dimensions
DROP TABLE IF EXISTS ier."DimInventoryStatus";
DROP TABLE IF EXISTS ier."DimDeliveryStatus";
DROP TABLE IF EXISTS ier."DimMfgStatus";
DROP TABLE IF EXISTS ier."DimBatch";
DROP TABLE IF EXISTS ier."DimCarrier";
DROP TABLE IF EXISTS ier."DimPlant";
DROP TABLE IF EXISTS ier."DimStorageZone";
DROP TABLE IF EXISTS ier."DimWarehouse";

-- the conformed COPIES that live in ier (the Phase-1 originals in `sdi` are
-- NOT touched - these are only the published copies that ier_28 re-creates)
DROP TABLE IF EXISTS ier."DimLocation";
DROP TABLE IF EXISTS ier."DimMedicine";
DROP TABLE IF EXISTS ier."DimDate";

-- surrogate-key sequences
DROP SEQUENCE IF EXISTS ier.seq_dim_warehouse;
DROP SEQUENCE IF EXISTS ier.seq_dim_storage_zone;
DROP SEQUENCE IF EXISTS ier.seq_dim_plant;
DROP SEQUENCE IF EXISTS ier.seq_dim_carrier;
DROP SEQUENCE IF EXISTS ier.seq_dim_batch;
DROP SEQUENCE IF EXISTS ier.seq_dim_mfg_status;
DROP SEQUENCE IF EXISTS ier.seq_dim_delivery_status;
DROP SEQUENCE IF EXISTS ier.seq_dim_inventory_status;

-- IER staging tables (stg is shared with Phase 1, so ONLY the _ier_* ones
-- and the IER clean tables are dropped by name)
DROP TABLE IF EXISTS stg._ier_rejected;
DROP TABLE IF EXISTS stg._ier_dq;
DROP TABLE IF EXISTS stg._ier_recon;
DROP TABLE IF EXISTS stg._ier_test_results;
DROP TABLE IF EXISTS stg._ier_schema_built;
DROP TABLE IF EXISTS stg._clean_mfg;
DROP TABLE IF EXISTS stg._clean_delivery;
DROP TABLE IF EXISTS stg._clean_warehouse;
DROP TABLE IF EXISTS stg._mfg_eval;
DROP TABLE IF EXISTS stg._delivery_eval;
DROP TABLE IF EXISTS stg._warehouse_eval;
DROP TABLE IF EXISTS stg._ier_fefo;
DROP TABLE IF EXISTS stg._ier_stocked;
DROP TABLE IF EXISTS stg._ier_thresholds;
DROP TABLE IF EXISTS stg._ier_expiry_buckets;
