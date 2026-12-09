-- =====================================================================
-- 12_ods_iot.sql — Milestone 4 (EET)
-- Add the IoT streaming source to the ODS, plus the generation-log /
-- stream-log tweaks EET needs. Additive and idempotent: safe to re-run.
--
-- Ubuntu (WSL):
--   PGPASSWORD=ida_pass psql -h localhost -U ida_user -d ida_staging \
--     -f ~/pipeline/sql/postgres/12_ods_iot.sql
-- =====================================================================

-- ---------- ods.iot_readings — raw sensor stream, text + append-only ----------
-- Same discipline as every other ods.* table: all TEXT, no parsing, keeps
-- leading zeros (SSCC18 is 18 digits), db_insert_ts and source_ts recorded
-- so the streaming dashboard can plot end-to-end latency.
CREATE TABLE IF NOT EXISTS ods.iot_readings (
    "SensorReadingID"        TEXT,
    "DeviceID"               TEXT,
    "DeviceType"             TEXT,
    "AssetType"              TEXT,
    "ShipmentID"             TEXT,
    "SSCC18"                 TEXT,
    "WarehouseID"            TEXT,
    "StorageZoneID"          TEXT,
    "EventTimestampUTC"      TEXT,
    "IngestionTimestampUTC"  TEXT,
    "EventSequenceNumber"    TEXT,
    "TemperatureC"           TEXT,
    "RelativeHumidityPct"    TEXT,
    "Latitude"               TEXT,
    "Longitude"              TEXT,
    "DoorOpenFlag"           TEXT,
    "ShockG"                 TEXT,
    "BatteryLevelPct"        TEXT,
    "SignalStrengthDbm"      TEXT,
    "StorageMinTempC"        TEXT,
    "StorageMaxTempC"        TEXT,
    "MaxHumidityPct"         TEXT,
    "TemperatureBreachFlag"  TEXT,
    "HumidityBreachFlag"     TEXT,
    "ThresholdBreachFlag"    TEXT,
    "AlertSeverity"          TEXT,
    "ReadingQuality"         TEXT,
    "DataLatencySeconds"     TEXT,
    "LateArrivalFlag"        TEXT,
    "SourceStream"           TEXT,
    -- EET-specific control columns
    etl_batch_id   TEXT,
    source_file    TEXT,
    source_ts      TIMESTAMPTZ,             -- moment the row was emitted into landing
    db_insert_ts   TIMESTAMPTZ DEFAULT now(), -- moment Postgres accepted it
    ingest_path    TEXT                       -- 'batch' or 'stream'
);

-- Indexes — small ones; the fact-building transform scans by date / device.
CREATE INDEX IF NOT EXISTS ix_iot_readings_device_time
    ON ods.iot_readings ("DeviceID", "EventTimestampUTC");
CREATE INDEX IF NOT EXISTS ix_iot_readings_etl
    ON ods.iot_readings (etl_batch_id);
CREATE INDEX IF NOT EXISTS ix_iot_readings_insert_ts
    ON ods.iot_readings (db_insert_ts);
CREATE INDEX IF NOT EXISTS ix_iot_readings_ingest_path
    ON ods.iot_readings (ingest_path);

-- ---------- meta.generation_log: allow mart = 'eet' ----------
-- 08_generation_log_ier.sql widened the check to {sdi, ier}; EET adds eet.
ALTER TABLE meta.generation_log DROP CONSTRAINT IF EXISTS generation_log_mart_chk;
ALTER TABLE meta.generation_log
    ADD CONSTRAINT generation_log_mart_chk
    CHECK (mart IN ('sdi', 'ier', 'eet'));

-- ---------- meta.stream_log: carry mart + source_file so EET/SDI don't overlap ----------
-- 01_meta_tables.sql already created stream_log. Add two columns and a check.
ALTER TABLE meta.stream_log
    ADD COLUMN IF NOT EXISTS mart         TEXT NOT NULL DEFAULT 'eet',
    ADD COLUMN IF NOT EXISTS source_file  TEXT,
    ADD COLUMN IF NOT EXISTS dropped_reason_json JSONB,
    ADD COLUMN IF NOT EXISTS rows_per_batch INT;

ALTER TABLE meta.stream_log DROP CONSTRAINT IF EXISTS stream_log_mart_chk;
ALTER TABLE meta.stream_log
    ADD CONSTRAINT stream_log_mart_chk CHECK (mart IN ('sdi', 'ier', 'eet'));

CREATE INDEX IF NOT EXISTS ix_stream_log_mart_window
    ON meta.stream_log (mart, window_end);

COMMENT ON TABLE ods.iot_readings IS
    'Raw IoT sensor stream (source 07). Append-only, all text, loaded by the batch path (baseline) or the stream path (eet_stream_ingest).';
COMMENT ON COLUMN ods.iot_readings.source_ts IS
    'Moment the row was emitted into stream landing (the simulator sets this). Used with db_insert_ts for end-to-end latency.';
COMMENT ON COLUMN ods.iot_readings.ingest_path IS
    'batch for the one-off 293k baseline load, stream for the micro-batched refreshes.';
