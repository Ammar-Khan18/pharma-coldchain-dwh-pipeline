-- =====================================================================
-- eet_20_dims.sql — populate the EET-owned dims (Zone, Device, Vehicle).
--
-- Idempotent: runs after eet_01_schema.sql, before fact loads. Inserts any
-- new natural keys that have appeared in ods.iot_readings since last run.
-- DimDate / DimMedicine / DimLocation / DimWarehouse / DimCarrier / DimPlant
-- / DimBatch are materialised by eet_28_conformed_reads.sql; the junk
-- dims are fully seeded in eet_01_schema.sql.
-- =====================================================================

-- --- DimZone from distinct zones in ods.iot_readings -------------------
INSERT INTO eet."DimZone"
   ("ZoneNaturalKey", "WarehouseID", "StorageZoneID", "ZoneCode",
    "StorageCondition", "ZoneType")
SELECT DISTINCT
       i."WarehouseID" || '-' || i."StorageZoneID",
       i."WarehouseID",
       i."StorageZoneID",
       regexp_extract(i."StorageZoneID", '^[A-Z0-9]+-(.+)$', 1),
       CASE WHEN i."StorageZoneID" LIKE '%COLD%' THEN '2-8 C'
            WHEN i."StorageZoneID" LIKE '%AMB%'  THEN '15-25 C'
            ELSE 'N/A' END,
       CASE WHEN i."StorageZoneID" LIKE '%COLD%' THEN 'Cold-chain'
            WHEN i."StorageZoneID" LIKE '%AMB%'  THEN 'Ambient'
            ELSE 'N/A' END
FROM stg.ods_iot i
WHERE i."AssetType" = 'WarehouseZone'
  AND i."WarehouseID"   IS NOT NULL AND i."WarehouseID"   <> ''
  AND i."StorageZoneID" IS NOT NULL AND i."StorageZoneID" <> ''
  AND NOT EXISTS (
      SELECT 1 FROM eet."DimZone" z
      WHERE z."ZoneNaturalKey" = i."WarehouseID" || '-' || i."StorageZoneID"
  );

-- M5 fix F4: resolve DimZone."WarehouseKey" against the conformed
-- ier."DimWarehouse" (copied into eet by eet_28, which runs before this file).
-- Written as an UPDATE rather than a join in the INSERT above so that zones
-- loaded before Milestone 5 are resolved too. -1 when the warehouse is unknown.
UPDATE eet."DimZone" z
SET "WarehouseKey" = COALESCE(w."WarehouseKey", -1)
FROM (SELECT "WarehouseID", "WarehouseKey" FROM eet."DimWarehouse") w
WHERE w."WarehouseID" = z."WarehouseID"
  AND z."ZoneKey" <> -1
  AND z."WarehouseKey" IS DISTINCT FROM w."WarehouseKey";

-- any zone whose WarehouseID matches no warehouse at all keeps -1, never NULL
UPDATE eet."DimZone"
SET "WarehouseKey" = -1
WHERE "WarehouseKey" IS NULL;

-- --- DimDevice ---------------------------------------------------------
-- One row per DeviceID, with snapshot attributes refreshed every run.
INSERT INTO eet."DimDevice"
   ("DeviceID", "DeviceType", "AssetType",
    "CalibratedMinC", "CalibratedMaxC", "MaxHumidityPct",
    "BatteryLevelPct", "SignalStrengthDbm",
    "FirstSeenDate", "LastSeenDate")
SELECT  i."DeviceID",
        any_value(i."DeviceType"),
        any_value(i."AssetType"),
        avg(TRY_CAST(i."StorageMinTempC" AS DOUBLE)),
        avg(TRY_CAST(i."StorageMaxTempC" AS DOUBLE)),
        avg(TRY_CAST(i."MaxHumidityPct"   AS DOUBLE)),
        avg(TRY_CAST(i."BatteryLevelPct"  AS DOUBLE))::INTEGER,
        avg(TRY_CAST(i."SignalStrengthDbm" AS DOUBLE))::INTEGER,
        CAST(min(TRY_CAST(i."EventTimestampUTC" AS TIMESTAMP)) AS DATE),
        CAST(max(TRY_CAST(i."EventTimestampUTC" AS TIMESTAMP)) AS DATE)
FROM stg.ods_iot i
WHERE i."DeviceID" IS NOT NULL AND i."DeviceID" <> ''
GROUP BY i."DeviceID"
ON CONFLICT ("DeviceID") DO UPDATE SET
    "LastSeenDate"      = EXCLUDED."LastSeenDate",
    "BatteryLevelPct"   = EXCLUDED."BatteryLevelPct",
    "SignalStrengthDbm" = EXCLUDED."SignalStrengthDbm";

-- --- DimVehicle --------------------------------------------------------
-- One vehicle per instrumented shipment. The 132 non-instrumented shipments
-- keep VehicleKey = -2 (NOT_MONITORED) in the fact.
INSERT INTO eet."DimVehicle"
   ("ShipmentID", "CarrierID", "TransportMode",
    "ColdChainRequiredFlag", "OriginPlantID", "DestinationWarehouseID",
    "DistanceMiles")
SELECT DISTINCT
       s."ShipmentID",
       s."CarrierID",
       s."TransportMode",
       s."ColdChainRequiredFlag",
       s."OriginPlantID",
       s."DestinationWarehouseID",
       TRY_CAST(s."DistanceMiles" AS DECIMAL(10,2))
FROM stg.ods_iot i
JOIN stg.ods_delivery s
       ON s."ShipmentID" = i."ShipmentID"
WHERE i."AssetType" = 'Shipment'
  AND i."ShipmentID" IS NOT NULL AND i."ShipmentID" <> ''
  AND NOT EXISTS (
      SELECT 1 FROM eet."DimVehicle" v
      WHERE v."ShipmentID" = s."ShipmentID"
  );
