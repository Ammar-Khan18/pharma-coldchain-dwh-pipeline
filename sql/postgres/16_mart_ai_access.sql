-- =====================================================================
-- 16_mart_ai_access.sql — grant bi_reader access to the AI mart schema.
-- Milestone 5 (All-Integrated fact constellation).
-- Run once as ida_user; safe to re-run.
--
--   PGPASSWORD=<db-password> psql -h localhost -U ida_user -d ida_staging \
--       -f ~/pipeline/sql/postgres/16_mart_ai_access.sql
--
-- Numbered 16 and not 15: sql/postgres/15_eet_excursion_alert.sql already
-- exists (it is applied by eet_transform), so the Milestone-5 migrations are
-- 16 (this file), 17_bi_views_ai.sql and 18_meta_ai.sql.
-- =====================================================================

CREATE SCHEMA IF NOT EXISTS mart_ai;

GRANT USAGE ON SCHEMA mart_ai TO bi_reader;
GRANT SELECT ON ALL TABLES    IN SCHEMA mart_ai TO bi_reader;
-- Without this, every table published AFTER the GRANT above is invisible to
-- bi_reader and the Power BI report silently loses tables (problem P32 in
-- Milestone 3). publish_mart drops and recreates tables on every publish, so
-- the default privilege is what actually keeps the report working.
ALTER DEFAULT PRIVILEGES IN SCHEMA mart_ai
    GRANT SELECT ON TABLES TO bi_reader;

-- bi_reader already has USAGE on meta.* from 00_bi_access.sql.
