-- =====================================================================
-- ai_50_thresholds.sql — make the measured thresholds available to the SQL.
-- File: sql/ai/ai_50_thresholds.sql
--
-- transform_lib.load_ai_thresholds() has already loaded config/ai_thresholds.yaml
-- into stg._ai_thresholds (one row, one column per scalar) and
-- stg._ai_expiry_buckets / stg._ai_action_priority. This file computes the
-- values that must be MEASURED rather than typed in, and writes them back, so
-- every later file reads one table and no number is hard-coded in SQL.
--
-- Run AFTER load_thresholds and BEFORE ai_60_decision_rules.
-- =====================================================================

-- The real lead time, from the data. Phase 0 measured median 2 days (sigma
-- 1.629, range 1-10 over 1,071 shipment lines). Clamped into the configured
-- [floor, ceiling] so an empty or corrupt source 03 cannot produce an absurd
-- reorder point.
CREATE OR REPLACE TABLE stg._ai_computed AS
SELECT
    LEAST(GREATEST(COALESCE((
        SELECT median("ActualLeadTimeDays")
        FROM ier."FactShipmentLine"
        WHERE "ActualLeadTimeDays" IS NOT NULL AND "ActualLeadTimeDays" > 0
    ), (SELECT lead_time_days_floor FROM stg._ai_thresholds)),
        (SELECT lead_time_days_floor   FROM stg._ai_thresholds)),
        (SELECT lead_time_days_ceiling FROM stg._ai_thresholds))
        AS computed_lead_time_days,

    -- The window the 360 snapshot covers: every day the inventory snapshot has.
    (SELECT min("SnapshotDateKey") FROM ier."FactInventorySnapshot") AS min_date_key,
    (SELECT max("SnapshotDateKey") FROM ier."FactInventorySnapshot") AS max_date_key,

    -- Instrumentation coverage, published as a KPI rather than hidden: how many
    -- of IER's storage zones the EET devices actually watch.
    (SELECT count(*) FROM ier."DimStorageZone" WHERE "StorageZoneKey" <> -1)
        AS storage_zones_total,
    (SELECT count(*) FROM eet."DimZone" WHERE "ZoneKey" <> -1)
        AS instrumented_zones_total;

-- A single readable row for the report and the dashboards.
CREATE OR REPLACE VIEW ai.v_thresholds_in_force AS
SELECT t.*, c.computed_lead_time_days, c.min_date_key, c.max_date_key,
       c.storage_zones_total, c.instrumented_zones_total,
       round(100.0 * c.instrumented_zones_total
             / nullif(c.storage_zones_total, 0), 1) AS instrumented_zone_pct
FROM stg._ai_thresholds t CROSS JOIN stg._ai_computed c;

-- Materialised for the serving layer (publish_mart copies BASE TABLEs only),
-- so the report and the dashboard can show exactly which numbers were in force
-- for the run they are looking at.
CREATE OR REPLACE TABLE ai.thresholds_in_force AS
SELECT * FROM ai.v_thresholds_in_force;
