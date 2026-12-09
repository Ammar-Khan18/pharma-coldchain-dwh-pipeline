-- =====================================================================
-- eet_34_fact_lot_monitoring.sql — factless coverage fact.
--
-- One row per (LotKey, DeviceKey, DateKey) when a reading linked the two.
-- CoverageFlag = 'Y' when ReadingsCount >= min_readings_per_lot_day.
--
-- Rebuilt every run.
-- =====================================================================

TRUNCATE eet."FactLotMonitoring";

INSERT INTO eet."FactLotMonitoring"
    ("LotKey","DeviceKey","DateKey","WarehouseKey","ZoneKey",
     "MedicineKey","VehicleKey","ReadingsCount","CoverageFlag",
     etl_batch_id)
WITH t AS (
    SELECT min_readings_per_lot_day AS mn
    FROM stg._eet_thresholds
    LIMIT 1
)
SELECT
    f."LotKey",
    f."DeviceKey",
    f."ReadingDateKey" AS "DateKey",
    any_value(f."WarehouseKey") AS "WarehouseKey",
    any_value(f."ZoneKey")      AS "ZoneKey",
    any_value(f."MedicineKey")  AS "MedicineKey",
    any_value(f."VehicleKey")   AS "VehicleKey",
    count(*)                     AS "ReadingsCount",
    CASE WHEN count(*) >= coalesce((SELECT mn FROM t), 1)
         THEN 'Y' ELSE 'N' END AS "CoverageFlag",
    any_value(f.etl_batch_id)   AS etl_batch_id
FROM eet."FactSensorReading" f
WHERE f."LotKey" <> -1
GROUP BY f."LotKey", f."DeviceKey", f."ReadingDateKey";
