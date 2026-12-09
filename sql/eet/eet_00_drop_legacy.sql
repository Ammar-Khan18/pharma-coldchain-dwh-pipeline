-- =====================================================================
-- eet_00_drop_legacy.sql — safe cleanup of any previously-named eet objects.
-- Idempotent. Nothing to drop on a fresh install.
-- =====================================================================
DROP TABLE IF EXISTS eet."FactSensorReadingLegacy";
