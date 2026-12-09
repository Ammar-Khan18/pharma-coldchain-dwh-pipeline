-- =====================================================================
-- 13_mart_eet_access.sql — grant bi_reader access to the EET mart schema.
-- Run once as ida_user; safe to re-run.
-- =====================================================================

CREATE SCHEMA IF NOT EXISTS mart_eet;

GRANT USAGE ON SCHEMA mart_eet TO bi_reader;
GRANT SELECT ON ALL TABLES    IN SCHEMA mart_eet TO bi_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA mart_eet
    GRANT SELECT ON TABLES TO bi_reader;

-- bi_reader is already granted USAGE on meta.* from 00_bi_access.sql.
