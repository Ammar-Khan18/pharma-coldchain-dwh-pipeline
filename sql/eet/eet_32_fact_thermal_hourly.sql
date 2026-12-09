-- =====================================================================
-- eet_32_fact_thermal_hourly.sql — aggregate FactSensorReading to hour grain.
--
-- Rebuilt FROM SCRATCH every transform run (cheap: ~290k reading rows ->
-- ~300k hour-slots at most). Not touching rows already there; the TRUNCATE
-- is cleaner than an upsert at this scale.
--
-- MKT formula (ICH Q1A, pharma-standard, dH/R = 10,000 K):
--   MKT = -dH/R / ln( (1/N) * sum(exp(-dH/(R*(T+273.15)))) )
--     T in Celsius; +273.15 brings it to Kelvin.
--     dH/R is read from the thresholds table stg._eet_thresholds, column
--     delta_h_over_r_kelvin (default 10000).
-- =====================================================================

TRUNCATE eet."FactThermalExposureHourly";

INSERT INTO eet."FactThermalExposureHourly"
    ("DateKey","HourOfDay","DeviceKey","VehicleKey","ZoneKey",
     "MedicineKey","LotKey","WarehouseKey","CarrierKey",
     "ReadingsCount","ReadingsOutOfRange","MinutesOutOfRange",
     "DegreeMinutes","DoorOpenCount",
     "MinTempC","MaxTempC","AvgTempC",
     "MinHumidityPct","MaxHumidityPct","AvgHumidityPct",
     "PeakDeviationC","MKT_C",
     etl_batch_id)
WITH thresholds AS (
    SELECT coalesce(max(delta_h_over_r_kelvin), 10000) AS dh_r
    FROM stg._eet_thresholds
),
base AS (
    SELECT
        "ReadingDateKey" AS "DateKey",
        CAST("ReadingTimeKey" / 60 AS INTEGER) AS "HourOfDay",
        "DeviceKey", "VehicleKey", "ZoneKey",
        "MedicineKey", "LotKey", "WarehouseKey", "CarrierKey",
        "TemperatureC", "RelativeHumidityPct",
        "BreachFlag_Computed", "DegreesOutsideRange",
        -- 1 door-open event => 1
        CASE WHEN "ReadingQualityKey" IN (
               SELECT "ReadingQualityKey" FROM eet."DimReadingQuality"
                WHERE "DoorOpenFlag" = 'Y') THEN 1 ELSE 0 END AS door_open
    FROM eet."FactSensorReading"
),
agg AS (
    SELECT
        b."DateKey", b."HourOfDay", b."DeviceKey",
        any_value(b."VehicleKey")     AS "VehicleKey",
        any_value(b."ZoneKey")        AS "ZoneKey",
        any_value(b."MedicineKey")    AS "MedicineKey",
        any_value(b."LotKey")         AS "LotKey",
        any_value(b."WarehouseKey")   AS "WarehouseKey",
        any_value(b."CarrierKey")     AS "CarrierKey",
        count(*)                       AS "ReadingsCount",
        sum(CASE WHEN b."BreachFlag_Computed" = 'Y' THEN 1 ELSE 0 END) AS "ReadingsOutOfRange",
        60.0 * sum(CASE WHEN b."BreachFlag_Computed" = 'Y' THEN 1 ELSE 0 END)
             / NULLIF(count(*), 0)       AS "MinutesOutOfRange",
        60.0 * sum(abs(coalesce(b."DegreesOutsideRange", 0)))
             / NULLIF(count(*), 0)       AS "DegreeMinutes",
        sum(b.door_open)               AS "DoorOpenCount",
        min(b."TemperatureC")          AS "MinTempC",
        max(b."TemperatureC")          AS "MaxTempC",
        avg(b."TemperatureC")          AS "AvgTempC",
        min(b."RelativeHumidityPct")   AS "MinHumidityPct",
        max(b."RelativeHumidityPct")   AS "MaxHumidityPct",
        avg(b."RelativeHumidityPct")   AS "AvgHumidityPct",
        max(abs(coalesce(b."DegreesOutsideRange", 0))) AS "PeakDeviationC",
        -- MKT: -dH/R / ln(mean(exp(-dH/R / (T+273.15))))
        -(SELECT dh_r FROM thresholds)
         / NULLIF(ln( avg( exp( -(SELECT dh_r FROM thresholds)
                                / (b."TemperatureC" + 273.15) ) ) ), 0)
                                       AS "MKT_C_raw"
    FROM base b
    GROUP BY b."DateKey", b."HourOfDay", b."DeviceKey"
)
SELECT
    "DateKey","HourOfDay","DeviceKey","VehicleKey","ZoneKey",
    "MedicineKey","LotKey","WarehouseKey","CarrierKey",
    "ReadingsCount","ReadingsOutOfRange",
    CAST("MinutesOutOfRange" AS DECIMAL(10,2)),
    CAST("DegreeMinutes"     AS DECIMAL(12,2)),
    "DoorOpenCount",
    "MinTempC","MaxTempC", CAST("AvgTempC" AS DECIMAL(6,2)),
    "MinHumidityPct","MaxHumidityPct", CAST("AvgHumidityPct" AS DECIMAL(5,2)),
    "PeakDeviationC",
    CAST(coalesce("MKT_C_raw", "AvgTempC") - 273.15 AS DECIMAL(6,2)) AS "MKT_C",
    (SELECT any_value(etl_batch_id) FROM eet."FactSensorReading") AS etl_batch_id
FROM agg;
