-- =====================================================================
-- eet_01_schema.sql  —  Phase 3 (EET) star schema  —  DuckDB
--
-- Conventions (same as sdi_01 / ier_01):
--   * identifiers DOUBLE-QUOTED (PascalCase survives into Postgres)
--   * surrogate keys from DuckDB sequences
--   * every dim has a -1 Unknown member (so FKs are never NULL)
--   * no declared FKs (slow DuckDB loads); checked by eet_40_tests.sql
--   * every fact carries etl_batch_id + loaded_at
--   * safe to run many times: IF NOT EXISTS / ON CONFLICT DO NOTHING
--
-- Schema `eet` lives in the same marts/sdi_mart.duckdb as sdi and ier.
-- Conformed dims (DimDate, DimMedicine, DimLocation, DimWarehouse,
-- DimCarrier, DimPlant, DimBatch) are materialised into `eet` by
-- eet_28_conformed_reads.sql (not declared here).
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS eet;
CREATE SCHEMA IF NOT EXISTS stg;

-- ---------------------------------------------------------------------
-- DimTime — NEW conformed, 1440 minute rows
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS eet."DimTime" (
    "TimeKey"       INTEGER PRIMARY KEY,
    "HourOfDay"     INTEGER,
    "MinuteOfHour"  INTEGER,
    "HourLabel"     VARCHAR,
    "DayPart"       VARCHAR
);
INSERT INTO eet."DimTime"
SELECT -1, -1, -1, 'N/A', 'N/A'
WHERE NOT EXISTS (SELECT 1 FROM eet."DimTime" WHERE "TimeKey" = -1);

-- Populate the 1440 minutes (idempotent; skips the Unknown row).
INSERT INTO eet."DimTime" ("TimeKey", "HourOfDay", "MinuteOfHour", "HourLabel", "DayPart")
SELECT h*60+m,
       h, m,
       lpad(h::VARCHAR, 2, '0') || ':' || lpad(m::VARCHAR, 2, '0'),
       CASE
         WHEN h BETWEEN 0  AND 5  THEN 'Night'
         WHEN h BETWEEN 6  AND 11 THEN 'Morning'
         WHEN h BETWEEN 12 AND 17 THEN 'Afternoon'
         ELSE 'Evening'
       END
FROM range(0,24) t(h), range(0,60) u(m)
WHERE NOT EXISTS (SELECT 1 FROM eet."DimTime" dt WHERE dt."TimeKey" = h*60+m);

-- ---------------------------------------------------------------------
-- DimZone — NEW, 24 members for the EET refreshes (6 warehouses x 4 zones)
-- ---------------------------------------------------------------------
CREATE SEQUENCE IF NOT EXISTS eet.seq_dim_zone START 1;
CREATE TABLE IF NOT EXISTS eet."DimZone" (
    "ZoneKey"           INTEGER PRIMARY KEY DEFAULT nextval('eet.seq_dim_zone'),
    "ZoneNaturalKey"    VARCHAR,
    "WarehouseID"       VARCHAR,
    -- M5 conformance fix F4: a real FK to the conformed ier."DimWarehouse".
    -- WarehouseID alone is text and cannot be joined to the shared dimension,
    -- which is what kept eet."DimZone" and ier."DimStorageZone" unconformed.
    "WarehouseKey"      INTEGER DEFAULT -1,
    "StorageZoneID"     VARCHAR,
    "ZoneCode"          VARCHAR,
    "StorageCondition"  VARCHAR,
    "ZoneType"          VARCHAR,
    UNIQUE ("ZoneNaturalKey")
);
-- M5 fix F4, for databases built before Milestone 5 (the CREATE above is a
-- no-op there). Idempotent.
ALTER TABLE eet."DimZone" ADD COLUMN IF NOT EXISTS "WarehouseKey" INTEGER DEFAULT -1;

INSERT INTO eet."DimZone"
    ("ZoneKey", "ZoneNaturalKey", "WarehouseID", "WarehouseKey", "StorageZoneID",
     "ZoneCode", "StorageCondition", "ZoneType")
SELECT -1, 'UNKNOWN', 'UNKNOWN', -1, 'UNKNOWN', 'N/A', 'N/A', 'N/A'
WHERE NOT EXISTS (SELECT 1 FROM eet."DimZone" WHERE "ZoneKey" = -1);

-- ---------------------------------------------------------------------
-- DimDevice — NEW conformed for Phase 4
-- ---------------------------------------------------------------------
CREATE SEQUENCE IF NOT EXISTS eet.seq_dim_device START 1;
CREATE TABLE IF NOT EXISTS eet."DimDevice" (
    "DeviceKey"           INTEGER PRIMARY KEY DEFAULT nextval('eet.seq_dim_device'),
    "DeviceID"            VARCHAR,
    "DeviceType"          VARCHAR,
    "AssetType"           VARCHAR,
    "CalibratedMinC"      DECIMAL(6,2),
    "CalibratedMaxC"      DECIMAL(6,2),
    "MaxHumidityPct"      DECIMAL(5,2),
    "BatteryLevelPct"     INTEGER,
    "SignalStrengthDbm"   INTEGER,
    "FirstSeenDate"       DATE,
    "LastSeenDate"        DATE,
    UNIQUE ("DeviceID")
);
INSERT INTO eet."DimDevice"
    ("DeviceKey", "DeviceID", "DeviceType", "AssetType",
     "CalibratedMinC", "CalibratedMaxC", "MaxHumidityPct",
     "BatteryLevelPct", "SignalStrengthDbm", "FirstSeenDate", "LastSeenDate")
SELECT -1, 'UNKNOWN', 'N/A', 'N/A', NULL, NULL, NULL, NULL, NULL, NULL, NULL
WHERE NOT EXISTS (SELECT 1 FROM eet."DimDevice" WHERE "DeviceKey" = -1);

-- ---------------------------------------------------------------------
-- DimVehicle — NEW conformed for Phase 4
-- ---------------------------------------------------------------------
CREATE SEQUENCE IF NOT EXISTS eet.seq_dim_vehicle START 1;
CREATE TABLE IF NOT EXISTS eet."DimVehicle" (
    "VehicleKey"               INTEGER PRIMARY KEY DEFAULT nextval('eet.seq_dim_vehicle'),
    "ShipmentID"               VARCHAR,
    "CarrierID"                VARCHAR,
    "TransportMode"            VARCHAR,
    "ColdChainRequiredFlag"    VARCHAR(1),
    "OriginPlantID"            VARCHAR,
    "DestinationWarehouseID"   VARCHAR,
    "DistanceMiles"            DECIMAL(10,2),
    UNIQUE ("ShipmentID")
);
INSERT INTO eet."DimVehicle"
    ("VehicleKey", "ShipmentID", "CarrierID", "TransportMode",
     "ColdChainRequiredFlag", "OriginPlantID", "DestinationWarehouseID", "DistanceMiles")
SELECT -1, 'UNKNOWN', 'UNKNOWN', 'N/A', 'N', 'UNKNOWN', 'UNKNOWN', NULL
WHERE NOT EXISTS (SELECT 1 FROM eet."DimVehicle" WHERE "VehicleKey" = -1);

INSERT INTO eet."DimVehicle"
    ("VehicleKey", "ShipmentID", "CarrierID", "TransportMode",
     "ColdChainRequiredFlag", "OriginPlantID", "DestinationWarehouseID", "DistanceMiles")
SELECT -2, 'NOT_MONITORED', 'N/A', 'N/A', 'N', 'N/A', 'N/A', NULL
WHERE NOT EXISTS (SELECT 1 FROM eet."DimVehicle" WHERE "VehicleKey" = -2);

-- ---------------------------------------------------------------------
-- DimReadingQuality (junk) — Cartesian 2x3x2x2 = 24 rows + Unknown
-- ---------------------------------------------------------------------
CREATE SEQUENCE IF NOT EXISTS eet.seq_dim_reading_quality START 1;
CREATE TABLE IF NOT EXISTS eet."DimReadingQuality" (
    "ReadingQualityKey"  INTEGER PRIMARY KEY DEFAULT nextval('eet.seq_dim_reading_quality'),
    "ReadingQuality"     VARCHAR,
    "AlertSeverity"      VARCHAR,
    "DoorOpenFlag"       VARCHAR(1),
    "LateArrivalFlag"    VARCHAR(1),
    UNIQUE ("ReadingQuality", "AlertSeverity", "DoorOpenFlag", "LateArrivalFlag")
);
INSERT INTO eet."DimReadingQuality"
    ("ReadingQualityKey", "ReadingQuality", "AlertSeverity", "DoorOpenFlag", "LateArrivalFlag")
SELECT -1, 'N/A', 'N/A', 'N', 'N'
WHERE NOT EXISTS (SELECT 1 FROM eet."DimReadingQuality" WHERE "ReadingQualityKey" = -1);

INSERT INTO eet."DimReadingQuality"
    ("ReadingQuality", "AlertSeverity", "DoorOpenFlag", "LateArrivalFlag")
SELECT q, s, d, l
FROM (VALUES ('Valid'),('Suspect')) r(q),
     (VALUES ('Normal'),('Warning'),('Critical')) a(s),
     (VALUES ('Y'),('N')) o(d),
     (VALUES ('Y'),('N')) la(l)
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------
-- DimBreachKind (junk) — 5 rows + Unknown
-- ---------------------------------------------------------------------
CREATE SEQUENCE IF NOT EXISTS eet.seq_dim_breach_kind START 1;
CREATE TABLE IF NOT EXISTS eet."DimBreachKind" (
    "BreachKindKey"  INTEGER PRIMARY KEY DEFAULT nextval('eet.seq_dim_breach_kind'),
    "BreachKind"     VARCHAR,
    UNIQUE ("BreachKind")
);
INSERT INTO eet."DimBreachKind" ("BreachKindKey", "BreachKind")
SELECT -1, 'N/A'
WHERE NOT EXISTS (SELECT 1 FROM eet."DimBreachKind" WHERE "BreachKindKey" = -1);

INSERT INTO eet."DimBreachKind" ("BreachKind") VALUES
    ('None'), ('TempLow'), ('TempHigh'), ('Humidity'), ('TempAndHumidity')
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------
-- DimSeverity (junk) — 3 bands + Unknown
-- ---------------------------------------------------------------------
CREATE SEQUENCE IF NOT EXISTS eet.seq_dim_severity START 1;
CREATE TABLE IF NOT EXISTS eet."DimSeverity" (
    "SeverityKey"   INTEGER PRIMARY KEY DEFAULT nextval('eet.seq_dim_severity'),
    "SeverityBand"  VARCHAR,
    "AlertedFlag"   VARCHAR(1),
    UNIQUE ("SeverityBand")
);
INSERT INTO eet."DimSeverity" ("SeverityKey", "SeverityBand", "AlertedFlag")
SELECT -1, 'N/A', 'N'
WHERE NOT EXISTS (SELECT 1 FROM eet."DimSeverity" WHERE "SeverityKey" = -1);

INSERT INTO eet."DimSeverity" ("SeverityBand", "AlertedFlag") VALUES
    ('Minor', 'N'), ('Major', 'Y'), ('Critical', 'Y')
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------
-- FactSensorReading — transaction, 1 row per reading
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS eet."FactSensorReading" (
    "SensorReadingID"       VARCHAR PRIMARY KEY,         -- degenerate PK
    "ReadingDateKey"        INTEGER,
    "ReadingTimeKey"        INTEGER,
    "DeviceKey"             INTEGER,
    "VehicleKey"            INTEGER,
    "WarehouseKey"          INTEGER,
    "ZoneKey"               INTEGER,
    "MedicineKey"           INTEGER,
    "LotKey"                INTEGER,
    "CarrierKey"            INTEGER,
    "ReadingQualityKey"     INTEGER,
    "BreachKindKey"         INTEGER,
    "EventTimestampUTC"     TIMESTAMP,
    "TemperatureC"          DECIMAL(6,2),
    "RelativeHumidityPct"   DECIMAL(5,2),
    "ShockG"                DECIMAL(6,3),
    "Latitude"              DECIMAL(9,5),
    "Longitude"             DECIMAL(9,5),
    "DegreesOutsideRange"   DECIMAL(6,2),                -- signed; 0 when in-range
    "BreachFlag_Src"        VARCHAR(1),
    "BreachFlag_Computed"   VARCHAR(1),
    "LatencySeconds"        DECIMAL(18,3),               -- db_insert_ts - source_ts
    "BusinessLatencySec"    DECIMAL(18,3),               -- db_insert_ts - EventTimestampUTC
    "IngestPath"            VARCHAR,                      -- 'batch' or 'stream'
    etl_batch_id            VARCHAR,
    loaded_at               TIMESTAMP DEFAULT now()
);

-- ---------------------------------------------------------------------
-- FactThermalExposureHourly — periodic snapshot (aggregate)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS eet."FactThermalExposureHourly" (
    "DateKey"            INTEGER,
    "HourOfDay"          INTEGER,
    "DeviceKey"          INTEGER,
    "VehicleKey"         INTEGER,
    "ZoneKey"            INTEGER,
    "MedicineKey"        INTEGER,
    "LotKey"             INTEGER,
    "WarehouseKey"       INTEGER,
    "CarrierKey"         INTEGER,
    "ReadingsCount"      INTEGER,
    "ReadingsOutOfRange" INTEGER,
    "MinutesOutOfRange"  DECIMAL(10,2),
    "DegreeMinutes"      DECIMAL(12,2),
    "DoorOpenCount"      INTEGER,
    "MinTempC"           DECIMAL(6,2),
    "MaxTempC"           DECIMAL(6,2),
    "AvgTempC"           DECIMAL(6,2),
    "MinHumidityPct"     DECIMAL(5,2),
    "MaxHumidityPct"     DECIMAL(5,2),
    "AvgHumidityPct"     DECIMAL(5,2),
    "PeakDeviationC"     DECIMAL(6,2),
    "MKT_C"              DECIMAL(6,2),
    etl_batch_id         VARCHAR,
    loaded_at            TIMESTAMP DEFAULT now(),
    PRIMARY KEY ("DateKey", "HourOfDay", "DeviceKey")
);

-- ---------------------------------------------------------------------
-- FactExcursion — event / accumulating-snapshot-style
-- ---------------------------------------------------------------------
CREATE SEQUENCE IF NOT EXISTS eet.seq_fact_excursion START 1;
CREATE TABLE IF NOT EXISTS eet."FactExcursion" (
    "ExcursionKey"            INTEGER PRIMARY KEY DEFAULT nextval('eet.seq_fact_excursion'),
    "DeviceKey"               INTEGER,
    "VehicleKey"              INTEGER,
    "ZoneKey"                 INTEGER,
    -- M5 conformance fix F3: FactExcursion was the only EET fact without a
    -- WarehouseKey, which left excursions out of any warehouse-grain
    -- drill-across. Storage episodes take it from DimZone, transit episodes
    -- from the shipment's destination warehouse, -1 otherwise.
    "WarehouseKey"            INTEGER DEFAULT -1,
    "MedicineKey"             INTEGER,
    "LotKey"                  INTEGER,
    "CarrierKey"              INTEGER,
    "EpisodeStartDateKey"     INTEGER,
    "EpisodeEndDateKey"       INTEGER,
    "EpisodeStartTimestamp"   TIMESTAMP,
    "EpisodeEndTimestamp"     TIMESTAMP,
    "ReadingsInEpisode"       INTEGER,
    "DurationMinutes"         DECIMAL(10,2),
    "PeakDeviationC"          DECIMAL(6,2),
    "MinTempC_Episode"        DECIMAL(6,2),
    "MaxTempC_Episode"        DECIMAL(6,2),
    "DegreeMinutes_Episode"   DECIMAL(10,2),
    "BreachKindKey"           INTEGER,
    "SeverityKey"             INTEGER,
    "SeverityBand"            VARCHAR,
    "AlertedFlag"             VARCHAR(1),
    etl_batch_id              VARCHAR,
    loaded_at                 TIMESTAMP DEFAULT now()
);

-- ---------------------------------------------------------------------
-- FactLotMonitoring — factless coverage fact
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS eet."FactLotMonitoring" (
    "LotKey"         INTEGER,
    "DeviceKey"      INTEGER,
    "DateKey"        INTEGER,
    "WarehouseKey"   INTEGER,
    "ZoneKey"        INTEGER,
    "MedicineKey"    INTEGER,
    "VehicleKey"     INTEGER,
    "ReadingsCount"  INTEGER,
    "CoverageFlag"   VARCHAR(1),
    etl_batch_id     VARCHAR,
    loaded_at        TIMESTAMP DEFAULT now(),
    PRIMARY KEY ("LotKey", "DeviceKey", "DateKey")
);

-- Indexes for query performance
CREATE INDEX IF NOT EXISTS ix_fact_sr_date       ON eet."FactSensorReading" ("ReadingDateKey");
CREATE INDEX IF NOT EXISTS ix_fact_sr_device     ON eet."FactSensorReading" ("DeviceKey", "ReadingDateKey");
CREATE INDEX IF NOT EXISTS ix_fact_sr_breach     ON eet."FactSensorReading" ("BreachFlag_Computed");
CREATE INDEX IF NOT EXISTS ix_fact_sr_zone       ON eet."FactSensorReading" ("ZoneKey", "ReadingDateKey");
CREATE INDEX IF NOT EXISTS ix_fact_sr_vehicle    ON eet."FactSensorReading" ("VehicleKey", "ReadingDateKey");
CREATE INDEX IF NOT EXISTS ix_hourly_zone        ON eet."FactThermalExposureHourly" ("ZoneKey", "DateKey", "HourOfDay");
CREATE INDEX IF NOT EXISTS ix_hourly_vehicle     ON eet."FactThermalExposureHourly" ("VehicleKey", "DateKey", "HourOfDay");
-- M5 fix F3, for databases built before Milestone 5. Idempotent.
ALTER TABLE eet."FactExcursion" ADD COLUMN IF NOT EXISTS "WarehouseKey" INTEGER DEFAULT -1;

CREATE INDEX IF NOT EXISTS ix_excursion_device   ON eet."FactExcursion" ("DeviceKey", "EpisodeStartDateKey");
CREATE INDEX IF NOT EXISTS ix_lot_monitor_lot    ON eet."FactLotMonitoring" ("LotKey", "DateKey");
