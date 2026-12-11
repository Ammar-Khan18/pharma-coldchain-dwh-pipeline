-- =====================================================================
-- 14_bi_views_eet.sql — Power BI views over mart_eet.
-- Idempotent (DROP + CREATE). Re-applied by publish_mart.py on each publish.
-- =====================================================================

-- ---------- v_eet_shipment_otif (extends FactShipmentLine) ----------
DROP VIEW IF EXISTS mart_eet.v_eet_shipment_otif CASCADE;
CREATE VIEW mart_eet.v_eet_shipment_otif AS
SELECT
    s.*,
    CASE WHEN s."OnTimeCount" = 1 THEN 'Y' ELSE 'N' END AS "OTIF_OnTime_Computed",
    CASE WHEN s."InFullCount" = 1 THEN 'Y' ELSE 'N' END AS "OTIF_InFull_Computed",
    CASE WHEN s."OTIFCount"   = 1 THEN 'Y' ELSE 'N' END AS "OTIF_Overall_Computed",
    ROUND((s."FreightCostUSD" / NULLIF(s."DistanceMiles", 0))::numeric, 4) AS "FreightCostPerMileUSD"
FROM mart_ier."FactShipmentLine" s;

-- ---------- v_eet_excursion_zone ----------
DROP VIEW IF EXISTS mart_eet.v_eet_excursion_zone CASCADE;
CREATE VIEW mart_eet.v_eet_excursion_zone AS
SELECT
    a.*,
    d."FullDate",
    coalesce(w."WarehouseName", a."WarehouseID") AS warehouse_name,
    lpad(a."HourOfDay"::text, 2, '0') || ':00'    AS hour_label,
    -- ZoneNaturalKey is WarehouseID-StorageZoneID and StorageZoneID already
    -- starts with the warehouse (WH006-WH006-COLD-02): show WH006-COLD-02.
    regexp_replace(a."ZoneNaturalKey", '^([^-]+)-\1-', '\1-') AS zone_label,
    date_trunc('month', d."FullDate")::date AS month_start
FROM mart_eet.agg_excursion_heatmap_zone a
JOIN mart_eet."DimDate" d ON d."DateKey" = a."DateKey"
LEFT JOIN mart_eet."DimWarehouse" w ON w."WarehouseID" = a."WarehouseID";

-- ---------- v_eet_excursion_vehicle ----------
DROP VIEW IF EXISTS mart_eet.v_eet_excursion_vehicle CASCADE;
CREATE VIEW mart_eet.v_eet_excursion_vehicle AS
SELECT
    a.*,
    d."FullDate",
    coalesce(c."CarrierName", a."CarrierID") AS carrier_name,
    lpad(a."HourOfDay"::text, 2, '0') || ':00' AS hour_label,
    date_trunc('month', d."FullDate")::date    AS month_start
FROM mart_eet.agg_excursion_heatmap_vehicle a
JOIN mart_eet."DimDate" d ON d."DateKey" = a."DateKey"
LEFT JOIN mart_eet."DimCarrier" c ON c."CarrierID" = a."CarrierID";

-- ---------- v_eet_carrier_otif ----------
DROP VIEW IF EXISTS mart_eet.v_eet_carrier_otif CASCADE;
CREATE VIEW mart_eet.v_eet_carrier_otif AS
SELECT * FROM mart_eet.agg_carrier_otif_month;

-- ---------- v_eet_lot_trace ----------
DROP VIEW IF EXISTS mart_eet.v_eet_lot_trace CASCADE;
CREATE VIEW mart_eet.v_eet_lot_trace AS
SELECT
    l."LotKey",
    l."WarehouseLotID",
    l.avg_mkt_c,
    l.total_minutes_out,
    l.excursion_count,
    l.critical_episodes,
    l.status,
    b."MedicineID",
    m."MedName" AS medicine_name,
    b."ProductionBatchID",
    b."ExpiryDate"
FROM mart_eet.agg_lot_cold_chain_status l
LEFT JOIN mart_eet."DimBatch"    b ON b."BatchKey"   = l."LotKey"
-- DimMedicine is SCD2: take the current version only, or a medicine with two
-- versions (e.g. MED001 after its Rx -> OTC change) would duplicate the lot row.
LEFT JOIN mart_eet."DimMedicine" m ON m."MedicineID" = b."MedicineID" AND m."IsCurrent" = 'Y';

-- ---------- v_eet_batch_journey (WBS 5.4.3: batch traceability) ----------
-- One row per event in a production batch's life, in time order:
--   1 Released    (FactManufacturingBatch, at the plant)
--   2 Dispatched  (FactShipmentLine, plant -> warehouse, with carrier)
--   3 Delivered   (FactShipmentLine, at the warehouse; on time / OTIF)
--   4 Received    (FactInventoryReceipt, put away into a warehouse lot + zone)
--   5 Excursion   (FactExcursion, the cold-chain breaches seen on this batch)
-- The traceability path is batch -> shipment -> warehouse lot -> sensor; the
-- IER facts give the first four steps, EET adds the breaches. Power BI's
-- Traceability page filters this view to one batch; the demo query
-- sql/queries/eet_e5_batch_traceability.sql is the same lookup for one batch.
DROP VIEW IF EXISTS mart_eet.v_eet_batch_journey CASCADE;
CREATE VIEW mart_eet.v_eet_batch_journey AS
WITH b AS (
    SELECT bt."BatchKey", bt."ProductionBatchID", bt."MedicineID",
           m."MedName" AS medicine_name
      FROM mart_ier."DimBatch" bt
      LEFT JOIN mart_eet."DimMedicine" m
             ON m."MedicineID" = bt."MedicineID" AND m."IsCurrent" = 'Y'
     WHERE bt."BatchKey" <> -1
),
ev AS (
    SELECT f."BatchKey", 1 AS stage_order, 'Released' AS stage,
           d."FullDate"::timestamp AS event_ts,
           p."PlantName" AS location, f."ProductionBatchID" AS reference,
           NULL::varchar AS carrier, f."ReleasedQuantityPacks" AS quantity_packs,
           NULL::varchar AS severity,
           'Batch released for shipping' AS detail
      FROM mart_ier."FactManufacturingBatch" f
      JOIN mart_ier."DimDate"  d ON d."DateKey"  = f."BatchReleaseDateKey"
      JOIN mart_ier."DimPlant" p ON p."PlantKey" = f."PlantKey"
    UNION ALL
    SELECT s."BatchKey", 2, 'Dispatched', d."FullDate"::timestamp,
           p."PlantName" || ' -> ' || w."WarehouseName",
           s."ShipmentID" || '/' || s."ShipmentLineNumber",
           c."CarrierName", s."ShippedQuantityPacks", NULL,
           s."DistanceMiles" || ' miles, freight $' || s."FreightCostUSD"
      FROM mart_ier."FactShipmentLine" s
      JOIN mart_ier."DimDate"      d ON d."DateKey"      = s."DispatchDateKey"
      JOIN mart_ier."DimPlant"     p ON p."PlantKey"     = s."PlantKey"
      JOIN mart_ier."DimWarehouse" w ON w."WarehouseKey" = s."WarehouseKey"
      JOIN mart_ier."DimCarrier"   c ON c."CarrierKey"   = s."CarrierKey"
    UNION ALL
    SELECT s."BatchKey", 3, 'Delivered', d."FullDate"::timestamp,
           w."WarehouseName",
           s."ShipmentID" || '/' || s."ShipmentLineNumber",
           c."CarrierName", s."ReceivedQuantityPacks", NULL,
           CASE WHEN s."OTIFCount" = 1 THEN 'On time and in full'
                WHEN s."OnTimeCount" = 1 THEN 'On time, not in full'
                ELSE 'Late (' || s."DelayDays" || ' days)' END
      FROM mart_ier."FactShipmentLine" s
      JOIN mart_ier."DimDate"      d ON d."DateKey"      = s."ActualDeliveryDateKey"
      JOIN mart_ier."DimWarehouse" w ON w."WarehouseKey" = s."WarehouseKey"
      JOIN mart_ier."DimCarrier"   c ON c."CarrierKey"   = s."CarrierKey"
    UNION ALL
    SELECT r."BatchKey", 4, 'Received', d."FullDate"::timestamp,
           w."WarehouseName" || ' / ' || z."StorageZoneID",
           r."WarehouseLotID", NULL, r."ReceivedQuantityPacks", NULL,
           'Lot put away, ' || r."DaysToExpiryAtReceipt" || ' days to expiry'
      FROM mart_ier."FactInventoryReceipt" r
      JOIN mart_ier."DimDate"        d ON d."DateKey"        = r."ReceiptDateKey"
      JOIN mart_ier."DimWarehouse"   w ON w."WarehouseKey"   = r."WarehouseKey"
      JOIN mart_ier."DimStorageZone" z ON z."StorageZoneKey" = r."StorageZoneKey"
    UNION ALL
    SELECT e."LotKey", 5, 'Excursion', e."EpisodeStartTimestamp",
           CASE WHEN e."ZoneKey" <> -1 THEN 'Zone ' || z."StorageZoneID"
                WHEN e."VehicleKey" NOT IN (-1, -2) THEN 'In transit, shipment ' || v."ShipmentID"
                ELSE 'Unknown location' END,
           'Excursion #' || e."ExcursionKey", NULL, NULL, e."SeverityBand",
           CASE WHEN e."DurationMinutes" = 0 THEN 'Single reading'
                ELSE round(e."DurationMinutes", 0) || ' min' END || ', peak ' || e."PeakDeviationC"
             || ' C outside the allowed range (episode temp '
             || CASE WHEN e."MinTempC_Episode" = e."MaxTempC_Episode"
                     THEN e."MinTempC_Episode" || ' C'
                     ELSE e."MinTempC_Episode" || ' to ' || e."MaxTempC_Episode" || ' C' END
             || '), sensor ' || dv."DeviceID"
      FROM mart_eet."FactExcursion" e
      JOIN mart_eet."DimDevice"  dv ON dv."DeviceKey" = e."DeviceKey"
      LEFT JOIN mart_eet."DimZone"    z ON z."ZoneKey"    = e."ZoneKey"
      LEFT JOIN mart_eet."DimVehicle" v ON v."VehicleKey" = e."VehicleKey"
     WHERE e."LotKey" <> -1
)
SELECT b."ProductionBatchID" AS production_batch_id,
       b."MedicineID"        AS medicine_id,
       b.medicine_name,
       ev.stage_order, ev.stage, ev.event_ts,
       ev.event_ts::date     AS event_date,
       date_trunc('month', ev.event_ts)::date AS event_month,
       ev.location, ev.reference, ev.carrier, ev.quantity_packs, ev.severity, ev.detail
  FROM ev
  JOIN b ON b."BatchKey" = ev."BatchKey";

-- ---------- v_eet_kpi_latest ----------
DROP VIEW IF EXISTS mart_eet.v_eet_kpi_latest CASCADE;
CREATE VIEW mart_eet.v_eet_kpi_latest AS
SELECT
    (SELECT max("FullDate") FROM mart_eet."DimDate"
      WHERE "DateKey" IN (SELECT "ReadingDateKey" FROM mart_eet."FactSensorReading")
    )                                                            AS readings_as_of,
    (SELECT count(*)           FROM mart_eet."FactSensorReading") AS reading_rows,
    (SELECT count(*)           FROM mart_eet."FactExcursion")     AS excursion_episodes,
    (SELECT sum("MinutesOutOfRange")
       FROM mart_eet."FactThermalExposureHourly")                 AS minutes_out_of_range_total,
    (SELECT round(sum(CASE WHEN "OTIF_Overall_Computed" = 'Y' THEN 1 ELSE 0 END) * 100.0
                  / NULLIF(count(*), 0), 2)
       FROM mart_eet.v_eet_shipment_otif)                         AS otif_pct,
    (SELECT round(avg(avg_latency_sec)::NUMERIC, 2)
       FROM meta.stream_log WHERE mart = 'eet')                   AS stream_avg_latency_sec,
    (SELECT round(sum(events_inserted)::NUMERIC, 0)
       FROM meta.stream_log WHERE mart = 'eet')                   AS stream_events_total;

-- ---------- v_eet_recall_impact (Phase-4 preview) ----------
DROP VIEW IF EXISTS mart_eet.v_eet_recall_impact CASCADE;
CREATE VIEW mart_eet.v_eet_recall_impact AS
SELECT
    e."ExcursionKey",
    e."LotKey",
    l."ProductionBatchID",
    e."SeverityBand",
    e."EpisodeStartTimestamp",
    e."EpisodeEndTimestamp",
    (SELECT count(*)
       FROM ods.pharmacy_sales ps
      WHERE ps."ProductionBatchID" = l."ProductionBatchID")  AS packs_dispensed_from_lot
FROM mart_eet."FactExcursion" e
LEFT JOIN mart_eet."DimBatch" l ON l."BatchKey" = e."LotKey";

-- ---------- v_eet_excursion_episode (Power BI: episode grain) ----------
DROP VIEW IF EXISTS mart_eet.v_eet_excursion_episode CASCADE;
CREATE VIEW mart_eet.v_eet_excursion_episode AS
SELECT
    e."ExcursionKey"                                   AS excursion_key,
    e."EpisodeStartTimestamp"                          AS episode_start,
    e."EpisodeStartTimestamp"::date                    AS start_date,
    EXTRACT(HOUR FROM e."EpisodeStartTimestamp")::int  AS start_hour,
    e."DurationMinutes"                                AS duration_minutes,
    e."PeakDeviationC"                                 AS peak_deviation_c,
    e."DegreeMinutes_Episode"                          AS degree_minutes,
    e."SeverityBand"                                   AS severity,
    e."AlertedFlag"                                    AS alerted_flag,
    bk."BreachKind"                                    AS breach_kind,
    CASE WHEN e."ZoneKey" <> -1 THEN 'Storage zone'
         WHEN e."VehicleKey" NOT IN (-1, -2) THEN 'In transit'
         ELSE 'Unknown' END                            AS location_type,
    CASE WHEN e."ZoneKey" <> -1 THEN z."StorageZoneID"
         WHEN e."VehicleKey" NOT IN (-1, -2) THEN v."ShipmentID"
         ELSE 'UNKNOWN' END                            AS location,
    coalesce(wz."WarehouseName", wv."WarehouseName", 'Unknown') AS warehouse_name,
    coalesce(c."CarrierName", 'Not in transit')        AS carrier_name,
    dv."DeviceID"                                      AS device_id,
    m."MedName"                                        AS medicine_name,
    b."ProductionBatchID"                              AS production_batch_id
FROM mart_eet."FactExcursion" e
JOIN mart_eet."DimDevice" dv           ON dv."DeviceKey"  = e."DeviceKey"
LEFT JOIN mart_eet."DimBreachKind" bk  ON bk."BreachKindKey" = e."BreachKindKey"
LEFT JOIN mart_eet."DimZone" z         ON z."ZoneKey"     = e."ZoneKey"
LEFT JOIN mart_eet."DimWarehouse" wz   ON wz."WarehouseID" = z."WarehouseID"
LEFT JOIN mart_eet."DimVehicle" v      ON v."VehicleKey"  = e."VehicleKey" AND e."VehicleKey" NOT IN (-1, -2)
LEFT JOIN mart_eet."DimWarehouse" wv   ON wv."WarehouseID" = v."DestinationWarehouseID"
LEFT JOIN mart_eet."DimCarrier" c      ON c."CarrierID"   = v."CarrierID"
LEFT JOIN mart_eet."DimBatch" b        ON b."BatchKey"    = e."LotKey"
LEFT JOIN mart_eet."DimMedicine" m     ON m."MedicineID"  = b."MedicineID" AND m."IsCurrent" = 'Y';

-- ---------- v_eet_carrier_line (Power BI: carrier OTIF + freight, line grain) ----------
-- Line grain so every % is recomputed from counts (never an average of monthly %).
DROP VIEW IF EXISTS mart_eet.v_eet_carrier_line CASCADE;
CREATE VIEW mart_eet.v_eet_carrier_line AS
SELECT
    s."ShipmentID"                                   AS shipment_id,
    s."ShipmentLineNumber"                           AS line_number,
    c."CarrierName"                                  AS carrier_name,
    w."WarehouseName"                                AS warehouse_name,
    d."FullDate"                                     AS dispatch_date,
    date_trunc('month', d."FullDate")::date          AS month_start,
    s."ShippedQuantityPacks"                         AS shipped_packs,
    s."FreightCostUSD"                               AS freight_cost_usd,
    s."DistanceMiles"                                AS distance_miles,
    s."OnTimeCount"                                  AS on_time,
    s."InFullCount"                                  AS in_full,
    s."OTIFCount"                                    AS otif,
    s."DelayDays"                                    AS delay_days
FROM mart_ier."FactShipmentLine" s
JOIN mart_ier."DimCarrier"   c ON c."CarrierKey"   = s."CarrierKey"
JOIN mart_ier."DimWarehouse" w ON w."WarehouseKey" = s."WarehouseKey"
JOIN mart_ier."DimDate"      d ON d."DateKey"      = s."DispatchDateKey";

-- ---------- v_eet_refresh_status (Power BI footer: last EET refresh) ----------
DROP VIEW IF EXISTS mart_eet.v_eet_refresh_status CASCADE;
CREATE VIEW mart_eet.v_eet_refresh_status AS
SELECT etl_batch_id, refresh_label, started_at, finished_at, status
  FROM meta.pipeline_run
 WHERE dag_id = 'eet_transform' AND status = 'SUCCESS'
 ORDER BY finished_at DESC NULLS LAST
 LIMIT 1;

GRANT SELECT ON ALL TABLES IN SCHEMA mart_eet TO bi_reader;
