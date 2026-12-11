-- =====================================================================
-- eet_31_fact_sensor_reading.sql — load FactSensorReading from valid rows.
--
-- Grain: one sensor reading (SensorReadingID is the degenerate PK).
-- Only INSERTs rows that are not already in the fact (idempotent).
--
-- Conformed dims (DimMedicine, DimLot via IER) are joined in by the
-- transform's lookup CTEs; read-only against sdi/ier through DuckDB's
-- own schemas (same DuckDB file).
-- =====================================================================

INSERT OR IGNORE INTO eet."FactSensorReading"
    ("SensorReadingID", "ReadingDateKey", "ReadingTimeKey",
     "DeviceKey", "VehicleKey", "WarehouseKey", "ZoneKey",
     "MedicineKey", "LotKey", "CarrierKey",
     "ReadingQualityKey", "BreachKindKey",
     "EventTimestampUTC", "TemperatureC", "RelativeHumidityPct",
     "ShockG", "Latitude", "Longitude",
     "DegreesOutsideRange", "BreachFlag_Src", "BreachFlag_Computed",
     "LatencySeconds", "BusinessLatencySec", "IngestPath",
     etl_batch_id)
WITH v AS (SELECT * FROM stg.eet_valid_rows),
med_lookup AS (
    -- For transit readings: medicine from the shipment
    SELECT i."SensorReadingID",
           m."MedicineKey" AS med_key_transit,
           TRY_CAST(med."StorageMinTempC" AS DOUBLE) AS m_min,
           TRY_CAST(med."StorageMaxTempC" AS DOUBLE) AS m_max,
           TRY_CAST(med."MaxHumidityPct"   AS DOUBLE) AS m_hum
    FROM v i
    LEFT JOIN stg.ods_delivery s
           ON s."ShipmentID" = i."ShipmentID"
    LEFT JOIN eet."DimMedicine" m
           ON m."MedicineID" = s."MedicineID"
    LEFT JOIN stg.ods_master med
           ON med."MedicineID" = s."MedicineID"
    WHERE i."AssetType" = 'Shipment'
),
wh_med_lookup AS (
    -- For storage readings: strictest range from any medicine held in the
    -- (warehouse, zone) on the reading's day.
    SELECT i."SensorReadingID",
           max(m."MedicineKey")                          AS med_key_storage,
           max(TRY_CAST(med."StorageMinTempC" AS DOUBLE)) AS m_min,
           min(TRY_CAST(med."StorageMaxTempC" AS DOUBLE)) AS m_max,
           min(TRY_CAST(med."MaxHumidityPct"   AS DOUBLE)) AS m_hum,
           max(CAST(w."ProductionBatchID" AS VARCHAR))   AS lot_natural_key
    FROM v i
    LEFT JOIN stg.ods_warehouse w
           ON w."WarehouseID"   = i."WarehouseID"
          AND w."StorageZoneID" = i."StorageZoneID"
          -- TRY_CAST: ods.warehouse keeps the IER generator's deliberately
          -- malformed rows (e.g. '2026-13-45'); they must not break EET.
          AND TRY_CAST(w."SnapshotDate" AS DATE) = CAST(i."EventTimestampUTC" AS DATE)
    LEFT JOIN eet."DimMedicine" m
           ON m."MedicineID" = w."MedicineID"
    LEFT JOIN stg.ods_master med
           ON med."MedicineID" = w."MedicineID"
    WHERE i."AssetType" = 'WarehouseZone'
    GROUP BY i."SensorReadingID"
),
combined AS (
    SELECT v.*,
           COALESCE(ml.med_key_transit, wml.med_key_storage, -1) AS "MedicineKey",
           COALESCE(ml.m_min, wml.m_min, TRY_CAST(v."StorageMinTempC" AS DOUBLE)) AS eff_min,
           COALESCE(ml.m_max, wml.m_max, TRY_CAST(v."StorageMaxTempC" AS DOUBLE)) AS eff_max,
           COALESCE(ml.m_hum, wml.m_hum, TRY_CAST(v."MaxHumidityPct"   AS DOUBLE)) AS eff_hum,
           wml.lot_natural_key
    FROM v
    LEFT JOIN med_lookup ml USING ("SensorReadingID")
    LEFT JOIN wh_med_lookup wml USING ("SensorReadingID")
)
SELECT
    c."SensorReadingID",
    CAST(strftime(CAST(c."EventTimestampUTC" AS TIMESTAMP), '%Y%m%d') AS INTEGER) AS "ReadingDateKey",
    (EXTRACT(HOUR   FROM CAST(c."EventTimestampUTC" AS TIMESTAMP)))::INTEGER * 60
     + (EXTRACT(MINUTE FROM CAST(c."EventTimestampUTC" AS TIMESTAMP)))::INTEGER AS "ReadingTimeKey",
    COALESCE(dev."DeviceKey", -1) AS "DeviceKey",
    CASE WHEN c."AssetType" = 'Shipment'
         THEN COALESCE(veh."VehicleKey", -2)
         ELSE -2 END AS "VehicleKey",
    COALESCE(wh."WarehouseKey", -1) AS "WarehouseKey",
    COALESCE(z."ZoneKey", -1)       AS "ZoneKey",
    c."MedicineKey",
    COALESCE(lot."BatchKey", -1)    AS "LotKey",
    COALESCE(car."CarrierKey", -1)  AS "CarrierKey",
    COALESCE(rq."ReadingQualityKey", -1) AS "ReadingQualityKey",
    COALESCE(bk."BreachKindKey", -1)     AS "BreachKindKey",
    CAST(c."EventTimestampUTC" AS TIMESTAMP) AS "EventTimestampUTC",
    TRY_CAST(c."TemperatureC"        AS DECIMAL(6,2)),
    TRY_CAST(c."RelativeHumidityPct" AS DECIMAL(5,2)),
    TRY_CAST(c."ShockG"              AS DECIMAL(6,3)),
    TRY_CAST(c."Latitude"            AS DECIMAL(9,5)),
    TRY_CAST(c."Longitude"           AS DECIMAL(9,5)),
    CAST(
        CASE WHEN TRY_CAST(c."TemperatureC" AS DOUBLE) > c.eff_max
             THEN TRY_CAST(c."TemperatureC" AS DOUBLE) - c.eff_max
             WHEN TRY_CAST(c."TemperatureC" AS DOUBLE) < c.eff_min
             THEN TRY_CAST(c."TemperatureC" AS DOUBLE) - c.eff_min
             ELSE 0 END
        AS DECIMAL(6,2)) AS "DegreesOutsideRange",
    c."ThresholdBreachFlag" AS "BreachFlag_Src",
    CASE WHEN TRY_CAST(c."TemperatureC" AS DOUBLE) <  c.eff_min
           OR TRY_CAST(c."TemperatureC" AS DOUBLE) >  c.eff_max
           OR TRY_CAST(c."RelativeHumidityPct" AS DOUBLE) > c.eff_hum
         THEN 'Y' ELSE 'N' END AS "BreachFlag_Computed",
    CASE WHEN c.db_insert_ts IS NOT NULL AND c.source_ts IS NOT NULL
         THEN EXTRACT(EPOCH FROM (c.db_insert_ts - c.source_ts))
         ELSE NULL END AS "LatencySeconds",
    CASE WHEN c.db_insert_ts IS NOT NULL
         THEN EXTRACT(EPOCH FROM (c.db_insert_ts - CAST(c."EventTimestampUTC" AS TIMESTAMP)))
         ELSE TRY_CAST(c."DataLatencySeconds" AS DOUBLE) END AS "BusinessLatencySec",
    COALESCE(c.ingest_path, 'batch') AS "IngestPath",
    c.etl_batch_id
FROM combined c
LEFT JOIN eet."DimDevice"  dev ON dev."DeviceID" = c."DeviceID"
LEFT JOIN eet."DimVehicle" veh ON veh."ShipmentID" = c."ShipmentID"
LEFT JOIN eet."DimWarehouse" wh
       ON wh."WarehouseID" = COALESCE(NULLIF(c."WarehouseID",''), NULLIF(
            (SELECT any_value(s."DestinationWarehouseID") FROM stg.ods_delivery s
              WHERE s."ShipmentID" = c."ShipmentID"), ''))
LEFT JOIN eet."DimZone" z
       ON z."WarehouseID"   = c."WarehouseID"
      AND z."StorageZoneID" = c."StorageZoneID"
LEFT JOIN eet."DimBatch" lot
       ON lot."ProductionBatchID" = c.lot_natural_key
LEFT JOIN eet."DimCarrier" car
       ON car."CarrierID" = COALESCE(veh."CarrierID",
           (SELECT any_value(s."CarrierID") FROM stg.ods_delivery s
             WHERE s."ShipmentID" = c."ShipmentID"))
LEFT JOIN eet."DimReadingQuality" rq
       ON rq."ReadingQuality" = COALESCE(c."ReadingQuality",'N/A')
      AND rq."AlertSeverity"  = COALESCE(c."AlertSeverity",'N/A')
      AND rq."DoorOpenFlag"   = COALESCE(c."DoorOpenFlag",'N')
      AND rq."LateArrivalFlag"= COALESCE(c."LateArrivalFlag",'N')
LEFT JOIN eet."DimBreachKind" bk
       ON bk."BreachKind" =
           CASE WHEN TRY_CAST(c."TemperatureC" AS DOUBLE) < c.eff_min
                 AND TRY_CAST(c."RelativeHumidityPct" AS DOUBLE) > c.eff_hum
                THEN 'TempAndHumidity'
                WHEN TRY_CAST(c."TemperatureC" AS DOUBLE) > c.eff_max
                 AND TRY_CAST(c."RelativeHumidityPct" AS DOUBLE) > c.eff_hum
                THEN 'TempAndHumidity'
                WHEN TRY_CAST(c."TemperatureC" AS DOUBLE) < c.eff_min
                THEN 'TempLow'
                WHEN TRY_CAST(c."TemperatureC" AS DOUBLE) > c.eff_max
                THEN 'TempHigh'
                WHEN TRY_CAST(c."RelativeHumidityPct" AS DOUBLE) > c.eff_hum
                THEN 'Humidity'
                ELSE 'None' END;
