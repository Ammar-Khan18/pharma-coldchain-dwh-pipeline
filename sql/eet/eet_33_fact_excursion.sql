-- =====================================================================
-- eet_33_fact_excursion.sql — detect excursion episodes.
--
-- Episode = run of consecutive rows on one DeviceKey with
--           BreachFlag_Computed = 'Y'. Classic row-number-gap trick.
--
-- Severity bands come from stg._eet_thresholds (minor_max_min,
-- major_max_min). Alerted = (band in Major/Critical).
--
-- Rebuilt every run (idempotent).
-- =====================================================================

TRUNCATE eet."FactExcursion";

WITH flagged AS (
    SELECT
        f.*,
        ROW_NUMBER() OVER (PARTITION BY f."DeviceKey" ORDER BY f."EventTimestampUTC") AS rn,
        ROW_NUMBER() OVER (PARTITION BY f."DeviceKey", f."BreachFlag_Computed"
                           ORDER BY f."EventTimestampUTC") AS rn2
    FROM eet."FactSensorReading" f
),
grouped AS (
    SELECT *, (rn - rn2) AS grp FROM flagged
),
episodes AS (
    SELECT
        "DeviceKey",
        any_value("VehicleKey")     AS "VehicleKey",
        any_value("ZoneKey")        AS "ZoneKey",
        any_value("MedicineKey")    AS "MedicineKey",
        any_value("LotKey")         AS "LotKey",
        any_value("CarrierKey")     AS "CarrierKey",
        any_value("BreachKindKey")  AS "BreachKindKey",
        min("EventTimestampUTC")    AS "EpisodeStartTimestamp",
        max("EventTimestampUTC")    AS "EpisodeEndTimestamp",
        count(*)                     AS "ReadingsInEpisode",
        (EXTRACT(EPOCH FROM (max("EventTimestampUTC") - min("EventTimestampUTC"))) / 60.0)
                                     AS "DurationMinutes",
        max(abs(coalesce("DegreesOutsideRange", 0)))
                                     AS "PeakDeviationC",
        min("TemperatureC")         AS "MinTempC_Episode",
        max("TemperatureC")         AS "MaxTempC_Episode",
        sum(abs(coalesce("DegreesOutsideRange", 0)))
                                     AS "DegreeMinutes_Episode",
        any_value(etl_batch_id)      AS etl_batch_id
    FROM grouped
    WHERE "BreachFlag_Computed" = 'Y'
    GROUP BY "DeviceKey", grp
    HAVING count(*) >= coalesce(
        (SELECT max(min_readings) FROM stg._eet_thresholds), 1)
)
INSERT INTO eet."FactExcursion"
    ("DeviceKey","VehicleKey","ZoneKey","WarehouseKey","MedicineKey","LotKey","CarrierKey",
     "EpisodeStartDateKey","EpisodeEndDateKey",
     "EpisodeStartTimestamp","EpisodeEndTimestamp",
     "ReadingsInEpisode","DurationMinutes",
     "PeakDeviationC","MinTempC_Episode","MaxTempC_Episode",
     "DegreeMinutes_Episode","BreachKindKey",
     "SeverityKey","SeverityBand","AlertedFlag",
     etl_batch_id)
SELECT
    e."DeviceKey", e."VehicleKey", e."ZoneKey",
    -- M5 fix F3: storage episode -> the zone's warehouse; transit episode ->
    -- the shipment's destination warehouse; otherwise the -1 Unknown member.
    COALESCE(z."WarehouseKey", wv."WarehouseKey", -1) AS "WarehouseKey",
    e."MedicineKey",
    e."LotKey", e."CarrierKey",
    CAST(strftime(e."EpisodeStartTimestamp", '%Y%m%d') AS INTEGER),
    CAST(strftime(e."EpisodeEndTimestamp",   '%Y%m%d') AS INTEGER),
    e."EpisodeStartTimestamp", e."EpisodeEndTimestamp",
    e."ReadingsInEpisode", CAST(e."DurationMinutes" AS DECIMAL(10,2)),
    CAST(e."PeakDeviationC" AS DECIMAL(6,2)),
    e."MinTempC_Episode", e."MaxTempC_Episode",
    CAST(e."DegreeMinutes_Episode" AS DECIMAL(10,2)),
    e."BreachKindKey",
    sev."SeverityKey", sev."SeverityBand",
    CASE WHEN sev."SeverityBand" IN ('Major','Critical') THEN 'Y' ELSE 'N' END,
    e.etl_batch_id
FROM episodes e
CROSS JOIN (SELECT
    coalesce(max(minor_max_min), 15) AS minor_max,
    coalesce(max(major_max_min), 60) AS major_max
    FROM stg._eet_thresholds) t
LEFT JOIN eet."DimZone" z
       ON z."ZoneKey" = e."ZoneKey" AND z."ZoneKey" <> -1
LEFT JOIN eet."DimVehicle" v
       ON v."VehicleKey" = e."VehicleKey" AND v."VehicleKey" > 0
LEFT JOIN eet."DimWarehouse" wv
       ON wv."WarehouseID" = v."DestinationWarehouseID"
LEFT JOIN eet."DimSeverity" sev
       ON sev."SeverityBand" =
           CASE WHEN e."DurationMinutes" <= t.minor_max THEN 'Minor'
                WHEN e."DurationMinutes" <= t.major_max THEN 'Major'
                ELSE 'Critical' END;
