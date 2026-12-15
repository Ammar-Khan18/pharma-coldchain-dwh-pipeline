-- =====================================================================
-- ai_10_constellation_views.sql — the whole constellation, queryable from `ai`.
-- File: sql/ai/ai_10_constellation_views.sql
--
-- Facts 1-10 are NOT duplicated. They stay in sdi / ier / eet, where their own
-- marts' tests and publish steps own them. These views simply make all fourteen
-- facts reachable from one schema, and -- more usefully -- attach the
-- DurableMedicineKey and, where the fix made it possible, a WarehouseKey, so a
-- drill-across query never has to repeat that plumbing.
--
-- Views, not tables: a copy of 567,985 sales rows and 293,860 readings would
-- double the storage and could go stale between transform steps. publish_mart
-- copies base TABLES only, so these are also deliberately not published --
-- mart_ai carries the four integrated facts and the aggregates, and Power BI
-- reaches the detail through mart / mart_ier / mart_eet.
-- =====================================================================

-- 1  FactPharmacySales -- with the M5 degenerate columns resolved to keys.
CREATE OR REPLACE VIEW ai.v_fact_pharmacy_sales AS
SELECT f.*,
       COALESCE(d."DurableMedicineKey", -1) AS "DurableMedicineKey",
       COALESCE(w."WarehouseKey", -1)       AS "WarehouseKey",
       COALESCE(b."BatchKey", -1)           AS "BatchKey"
FROM sdi."FactPharmacySales" f
LEFT JOIN ai."BridgeMedicineVersion" d ON d."MedicineKey" = f."MedicineKey"
LEFT JOIN ai."DimWarehouse" w          ON w."WarehouseID" = f."SourceWarehouseID"
LEFT JOIN ai."DimBatch" b              ON b."ProductionBatchID" = f."ProductionBatchID";

-- 2  FactHospitalDemand -- monthly, no warehouse anywhere in source 06.
CREATE OR REPLACE VIEW ai.v_fact_hospital_demand AS
SELECT f.*, COALESCE(d."DurableMedicineKey", -1) AS "DurableMedicineKey"
FROM sdi."FactHospitalDemand" f
LEFT JOIN ai."BridgeMedicineVersion" d ON d."MedicineKey" = f."MedicineKey";

-- 3  FactManufacturingBatch
CREATE OR REPLACE VIEW ai.v_fact_manufacturing_batch AS
SELECT f.*, COALESCE(d."DurableMedicineKey", -1) AS "DurableMedicineKey"
FROM ier."FactManufacturingBatch" f
LEFT JOIN ai."BridgeMedicineVersion" d ON d."MedicineKey" = f."MedicineKey";

-- 4  FactShipmentLine
CREATE OR REPLACE VIEW ai.v_fact_shipment_line AS
SELECT f.*, COALESCE(d."DurableMedicineKey", -1) AS "DurableMedicineKey"
FROM ier."FactShipmentLine" f
LEFT JOIN ai."BridgeMedicineVersion" d ON d."MedicineKey" = f."MedicineKey";

-- 5  FactInventoryReceipt
CREATE OR REPLACE VIEW ai.v_fact_inventory_receipt AS
SELECT f.*, COALESCE(d."DurableMedicineKey", -1) AS "DurableMedicineKey"
FROM ier."FactInventoryReceipt" f
LEFT JOIN ai."BridgeMedicineVersion" d ON d."MedicineKey" = f."MedicineKey";

-- 6  FactInventorySnapshot
CREATE OR REPLACE VIEW ai.v_fact_inventory_snapshot AS
SELECT f.*, COALESCE(d."DurableMedicineKey", -1) AS "DurableMedicineKey"
FROM ier."FactInventorySnapshot" f
LEFT JOIN ai."BridgeMedicineVersion" d ON d."MedicineKey" = f."MedicineKey";

-- 7  FactSensorReading
CREATE OR REPLACE VIEW ai.v_fact_sensor_reading AS
SELECT f.*, COALESCE(d."DurableMedicineKey", -1) AS "DurableMedicineKey"
FROM eet."FactSensorReading" f
LEFT JOIN ai."BridgeMedicineVersion" d ON d."MedicineKey" = f."MedicineKey";

-- 8  FactThermalExposureHourly
CREATE OR REPLACE VIEW ai.v_fact_thermal_hourly AS
SELECT f.*, COALESCE(d."DurableMedicineKey", -1) AS "DurableMedicineKey"
FROM eet."FactThermalExposureHourly" f
LEFT JOIN ai."BridgeMedicineVersion" d ON d."MedicineKey" = f."MedicineKey";

-- 9  FactExcursion -- WarehouseKey is the M5 fix F3.
CREATE OR REPLACE VIEW ai.v_fact_excursion AS
SELECT f.*, COALESCE(d."DurableMedicineKey", -1) AS "DurableMedicineKey"
FROM eet."FactExcursion" f
LEFT JOIN ai."BridgeMedicineVersion" d ON d."MedicineKey" = f."MedicineKey";

-- 10 FactLotMonitoring
CREATE OR REPLACE VIEW ai.v_fact_lot_monitoring AS
SELECT f.*, COALESCE(d."DurableMedicineKey", -1) AS "DurableMedicineKey"
FROM eet."FactLotMonitoring" f
LEFT JOIN ai."BridgeMedicineVersion" d ON d."MedicineKey" = f."MedicineKey";

-- A one-row-per-fact inventory of the constellation, so the workbook, the
-- report and the Grafana panel all read the same numbers instead of three
-- people counting by hand.
CREATE OR REPLACE VIEW ai.v_constellation_inventory AS
SELECT  1 AS fact_no, 'FactPharmacySales'        AS fact, 'sdi' AS mart, 'Transaction'            AS fact_type, (SELECT count(*) FROM sdi."FactPharmacySales") AS rows
UNION ALL SELECT 2,  'FactHospitalDemand',        'sdi', 'Periodic snapshot',      (SELECT count(*) FROM sdi."FactHospitalDemand")
UNION ALL SELECT 3,  'FactManufacturingBatch',    'ier', 'Transaction',            (SELECT count(*) FROM ier."FactManufacturingBatch")
UNION ALL SELECT 4,  'FactShipmentLine',          'ier', 'Accumulating snapshot',  (SELECT count(*) FROM ier."FactShipmentLine")
UNION ALL SELECT 5,  'FactInventoryReceipt',      'ier', 'Transaction',            (SELECT count(*) FROM ier."FactInventoryReceipt")
UNION ALL SELECT 6,  'FactInventorySnapshot',     'ier', 'Periodic snapshot',      (SELECT count(*) FROM ier."FactInventorySnapshot")
UNION ALL SELECT 7,  'FactSensorReading',         'eet', 'Transaction',            (SELECT count(*) FROM eet."FactSensorReading")
UNION ALL SELECT 8,  'FactThermalExposureHourly', 'eet', 'Periodic snapshot',      (SELECT count(*) FROM eet."FactThermalExposureHourly")
UNION ALL SELECT 9,  'FactExcursion',             'eet', 'Event',                  (SELECT count(*) FROM eet."FactExcursion")
UNION ALL SELECT 10, 'FactLotMonitoring',         'eet', 'Factless (coverage)',    (SELECT count(*) FROM eet."FactLotMonitoring")
ORDER BY fact_no;
