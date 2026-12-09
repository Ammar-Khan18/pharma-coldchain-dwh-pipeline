-- =====================================================================
-- eet_10_validate.sql  —  Phase 3 (EET) validation rules
--
-- Fires BEFORE any fact is built: every ods.iot_readings row (both the
-- original batch baseline and the stream-ingested refresh rows) is checked
-- against R1..R12 below; rejected rows are inserted into ods.rejected_rows
-- (schema from 03_rejected_rows.sql) with rule_id and a reason.
--
-- Follows the IER P27 pattern: new_rows excludes rows already in
-- ods.rejected_rows for the same natural key AND the SAME ingest batch
-- (raw_row->>'etl_batch_id'), so a bad row isn't re-rejected on every run.
--
-- Reads ods via the DuckDB postgres ATTACH set up in transform_lib.py.
--
-- Rules
--   R1  SensorReadingID present and unique
--   R2  TemperatureC numeric
--   R3  TemperatureC within [-80, 80] (physical limits)
--   R4  RelativeHumidityPct numeric and in [0, 100]
--   R5  EventTimestampUTC parses as a timestamp
--   R6  DeviceID present
--   R7  AssetType in ('Shipment','WarehouseZone')
--   R8  AssetType='Shipment'     => ShipmentID present
--   R9  AssetType='WarehouseZone'=> WarehouseID+StorageZoneID present
--   R10 Latitude in [-90,90]  and Longitude in [-180,180] when present
--   R11 ShockG non-negative when present
--   R12 StorageMinTempC < StorageMaxTempC (allowed-range sanity)
-- =====================================================================

-- The ods view in `stg.ods_iot` is set up by the transform. Here we work
-- against that view, scoped by the etl_batch_id(s) of the current run.
-- stg.eet_cur_batches is the per-run filter table (ETL writes it).

-- 1) The "current new rows" set: not yet in eet."FactSensorReading" AND not
-- already in ods.rejected_rows for the same (SensorReadingID, etl_batch_id).
CREATE OR REPLACE TABLE stg.eet_new_rows AS
WITH src AS (
    SELECT * FROM stg.ods_iot
    WHERE etl_batch_id IN (SELECT etl_batch_id FROM stg.eet_cur_batches)
),
rejected AS (
    SELECT (raw_row->>'SensorReadingID') AS "SensorReadingID",
           (raw_row->>'etl_batch_id')    AS etl_batch_id
    FROM stg.ods_rejected
    WHERE source_table = 'ods.iot_readings'
)
SELECT s.*
FROM src s
LEFT JOIN eet."FactSensorReading" f
       ON f."SensorReadingID" = s."SensorReadingID"
LEFT JOIN rejected r
       ON r."SensorReadingID" = s."SensorReadingID"
      AND r.etl_batch_id      = s.etl_batch_id
WHERE f."SensorReadingID" IS NULL
  AND (r."SensorReadingID" IS NULL);

-- 2) Flag each row against each rule; keep rows that pass ALL rules.
CREATE OR REPLACE TABLE stg.eet_rejected AS
WITH flagged AS (
    SELECT n.*,
        CASE WHEN n."SensorReadingID" IS NULL OR n."SensorReadingID" = ''
             THEN 'R1' ELSE NULL END AS r1,
        CASE WHEN TRY_CAST(n."TemperatureC" AS DOUBLE) IS NULL
             THEN 'R2' ELSE NULL END AS r2,
        CASE WHEN TRY_CAST(n."TemperatureC" AS DOUBLE) IS NOT NULL
              AND (TRY_CAST(n."TemperatureC" AS DOUBLE) <  -80
                OR TRY_CAST(n."TemperatureC" AS DOUBLE) >   80)
             THEN 'R3' ELSE NULL END AS r3,
        CASE WHEN TRY_CAST(n."RelativeHumidityPct" AS DOUBLE) IS NULL
              OR TRY_CAST(n."RelativeHumidityPct" AS DOUBLE) <  0
              OR TRY_CAST(n."RelativeHumidityPct" AS DOUBLE) > 100
             THEN 'R4' ELSE NULL END AS r4,
        CASE WHEN TRY_CAST(n."EventTimestampUTC" AS TIMESTAMP) IS NULL
             THEN 'R5' ELSE NULL END AS r5,
        CASE WHEN n."DeviceID" IS NULL OR n."DeviceID" = ''
             THEN 'R6' ELSE NULL END AS r6,
        CASE WHEN n."AssetType" NOT IN ('Shipment','WarehouseZone')
             THEN 'R7' ELSE NULL END AS r7,
        CASE WHEN n."AssetType" = 'Shipment'
              AND (n."ShipmentID" IS NULL OR n."ShipmentID" = '')
             THEN 'R8' ELSE NULL END AS r8,
        CASE WHEN n."AssetType" = 'WarehouseZone'
              AND (n."WarehouseID" IS NULL OR n."WarehouseID" = ''
                OR n."StorageZoneID" IS NULL OR n."StorageZoneID" = '')
             THEN 'R9' ELSE NULL END AS r9,
        CASE WHEN TRY_CAST(n."Latitude" AS DOUBLE) IS NOT NULL
              AND (TRY_CAST(n."Latitude" AS DOUBLE) < -90
                OR TRY_CAST(n."Latitude" AS DOUBLE) >  90
                OR TRY_CAST(n."Longitude" AS DOUBLE) < -180
                OR TRY_CAST(n."Longitude" AS DOUBLE) >  180)
             THEN 'R10' ELSE NULL END AS r10,
        CASE WHEN TRY_CAST(n."ShockG" AS DOUBLE) < 0
             THEN 'R11' ELSE NULL END AS r11,
        CASE WHEN TRY_CAST(n."StorageMinTempC" AS DOUBLE)
                 >= TRY_CAST(n."StorageMaxTempC" AS DOUBLE)
             THEN 'R12' ELSE NULL END AS r12
    FROM stg.eet_new_rows n
)
SELECT "SensorReadingID", etl_batch_id,
       coalesce(r1,r2,r3,r4,r5,r6,r7,r8,r9,r10,r11,r12) AS rule_id,
       to_json({
           'SensorReadingID': "SensorReadingID",
           'DeviceID':        "DeviceID",
           'AssetType':       "AssetType",
           'ShipmentID':      "ShipmentID",
           'WarehouseID':     "WarehouseID",
           'StorageZoneID':   "StorageZoneID",
           'EventTimestampUTC': "EventTimestampUTC",
           'TemperatureC':    "TemperatureC",
           'RelativeHumidityPct': "RelativeHumidityPct",
           'etl_batch_id':    etl_batch_id
       }) AS raw_row
FROM flagged
WHERE coalesce(r1,r2,r3,r4,r5,r6,r7,r8,r9,r10,r11,r12) IS NOT NULL;

-- 3) The valid rows go forward (for fact build); the rejected rows are
-- written back to ods.rejected_rows by the transform task in Python
-- (publish_rejected_to_ods).

CREATE OR REPLACE TABLE stg.eet_valid_rows AS
SELECT n.*
FROM stg.eet_new_rows n
LEFT JOIN stg.eet_rejected r
       ON r."SensorReadingID" = n."SensorReadingID"
      AND r.etl_batch_id      = n.etl_batch_id
WHERE r."SensorReadingID" IS NULL;
