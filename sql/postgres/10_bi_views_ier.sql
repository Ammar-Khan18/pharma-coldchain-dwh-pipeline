-- =====================================================================
-- Milestone 3  BI views for Power BI (ier_inventory.pbix)
-- File: sql/postgres/10_bi_views_ier.sql     Run as ida_user. Safe to re-run.
--
-- One view per dashboard visual, in schema `mart_ier`, with friendly
-- (snake_case) column names so the fields can be dragged straight onto a Power
-- BI canvas. All SELECT is granted to bi_reader (the read-only Power BI /
-- Grafana login).
--
-- These views read the serving copies that serving/publish_mart.py refreshes
-- when it publishes DuckDB schema `ier` into Postgres `mart_ier`. That script
-- DROPs and recreates a table whose columns changed, which Postgres refuses
-- while a view depends on it - so it drops every view in the target schema
-- first and re-runs THIS FILE afterwards, inside the same transaction. Keep the
-- file pure SQL (no psql backslash commands) so psycopg2 can execute it whole.
--
-- THE FOUR REPORT PAGES
--   1  Inventory health      v_ier_kpi_latest, v_ier_stock_status_day,
--                            v_ier_warehouse_health
--   2  Expiry & write-off    v_ier_near_expiry
--   3  FEFO compliance       v_ier_fefo_month        (both measures, D7)
--   4  Replenishment         v_ier_supply_month, v_ier_lot_trace
--   plus                     v_ier_refresh_status    (pipeline health)
--
-- TWO RULES THESE VIEWS ENFORCE SO THE REPORT CANNOT LIE
--   * NEVER sum a stock balance across dates. The snapshot measures are
--     SEMI-ADDITIVE. Every view that exposes on-hand packs either pins a single
--     date or carries the date as a grouping column that the visual must keep.
--   * A stockout is the ABSENCE of fact rows, so every stockout number comes
--     from the DENSE aggregate agg_wh_med_day, never from the fact.
--
-- Ubuntu (WSL):
--   PGPASSWORD=ida_pass psql -h localhost -U ida_user -d ida_staging -f ~/pipeline/sql/postgres/10_bi_views_ier.sql
-- =====================================================================

-- Idempotent: drop first so a changed column list never blocks CREATE OR REPLACE.
DROP VIEW IF EXISTS mart_ier.v_ier_kpi_latest        CASCADE;
DROP VIEW IF EXISTS mart_ier.v_ier_stock_status_day  CASCADE;
DROP VIEW IF EXISTS mart_ier.v_ier_warehouse_health  CASCADE;
DROP VIEW IF EXISTS mart_ier.v_ier_near_expiry       CASCADE;
DROP VIEW IF EXISTS mart_ier.v_ier_fefo_month        CASCADE;
DROP VIEW IF EXISTS mart_ier.v_ier_supply_month      CASCADE;
DROP VIEW IF EXISTS mart_ier.v_ier_lot_trace         CASCADE;
DROP VIEW IF EXISTS mart_ier.v_ier_refresh_status    CASCADE;


-- ---------------------------------------------------------------------
-- v_ier_kpi_latest  —  page 1 headline cards.
-- ONE row, pinned to the latest snapshot date in the mart, with the previous
-- day beside it for the delta arrows. Pinning the date is what makes the
-- semi-additive measures safe to put on a card: there is nothing to sum over.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW mart_ier.v_ier_kpi_latest AS
WITH d AS (
    SELECT max("SnapshotDateKey") AS today_key FROM mart_ier.agg_wh_med_day
),
p AS (
    SELECT max("SnapshotDateKey") AS prev_key
    FROM mart_ier.agg_wh_med_day, d
    WHERE "SnapshotDateKey" < d.today_key
),
day_stats AS (
    SELECT a."SnapshotDateKey" AS date_key,
           SUM(a."OnHandPacks")                                   AS on_hand_packs,
           SUM(a."ValueAtCostUSD")                                AS value_at_cost_usd,
           COUNT(*) FILTER (WHERE a."StockStatus" = 'Stockout')      AS stockout_pairs,
           COUNT(*) FILTER (WHERE a."StockStatus" = 'Stockout risk') AS at_risk_pairs,
           COUNT(*) FILTER (WHERE a."StockStatus" = 'Overstock')     AS overstock_pairs,
           COUNT(*) FILTER (WHERE a."StockStatus" = 'Healthy')       AS healthy_pairs,
           COUNT(*)                                                  AS tracked_pairs
    FROM mart_ier.agg_wh_med_day a
    WHERE a."SnapshotDateKey" IN ((SELECT today_key FROM d), (SELECT prev_key FROM p))
    GROUP BY 1
),
expiry AS (
    SELECT SUM("Packs")                                            AS packs_le_90d,
           SUM("ValueAtCostUSD")                                   AS value_le_90d
    FROM mart_ier.agg_near_expiry
    WHERE "SnapshotDateKey" = (SELECT today_key FROM d)
      AND "ExpiryBucket" IN ('Expired', '0-30 days', '31-60 days', '61-90 days')
)
SELECT
    dd."FullDate"                       AS snapshot_date,
    t.on_hand_packs,
    t.value_at_cost_usd,
    t.tracked_pairs,
    t.stockout_pairs,
    t.at_risk_pairs,
    t.overstock_pairs,
    t.healthy_pairs,
    ROUND(100.0 * t.stockout_pairs / NULLIF(t.tracked_pairs, 0), 2) AS stockout_pct,
    e.packs_le_90d,
    e.value_le_90d,
    -- day-over-day deltas (NULL on the very first day in the mart)
    t.on_hand_packs      - y.on_hand_packs      AS on_hand_packs_delta,
    t.value_at_cost_usd  - y.value_at_cost_usd  AS value_at_cost_usd_delta,
    t.stockout_pairs     - y.stockout_pairs     AS stockout_pairs_delta
FROM day_stats t
JOIN mart_ier."DimDate" dd ON dd."DateKey" = t.date_key
LEFT JOIN day_stats y ON y.date_key = (SELECT prev_key FROM p)
CROSS JOIN expiry e
WHERE t.date_key = (SELECT today_key FROM d);


-- ---------------------------------------------------------------------
-- v_ier_stock_status_day  —  page 1 trend + matrix.
-- The dense aggregate, with the dimension names attached. It carries the date
-- as a column, so a visual can trend stockout DAYS over time - which is the
-- one question the sparse fact cannot answer at all.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW mart_ier.v_ier_stock_status_day AS
SELECT
    d."FullDate"            AS snapshot_date,
    d."Year"                AS year,
    d."Month"               AS month,
    d."MonthName"           AS month_name,
    w."WarehouseID"         AS warehouse_id,
    w."WarehouseName"       AS warehouse_name,
    l."City"                AS warehouse_city,
    l."State"               AS warehouse_state,
    m."MedName"             AS medicine_name,
    m."TherapeuticClass"    AS therapeutic_class,
    m."ColdChainFlag"       AS cold_chain_flag,
    a."OnHandPacks"         AS on_hand_packs,
    a."AvailablePacks"      AS available_packs,
    a."DepletionPacks"      AS depletion_packs,
    a."AvgDailyDepletion30" AS avg_daily_depletion_30,
    a."DaysOfCover"         AS days_of_cover,
    a."LotsInStock"         AS lots_in_stock,
    a."ValueAtCostUSD"      AS value_at_cost_usd,
    a."StockoutFlag"        AS stockout_flag,
    a."StockStatus"         AS stock_status,
    -- a stockout DAY as a 1/0 count, so the visual sums a count and never a balance
    CASE WHEN a."StockoutFlag" = 'Y' THEN 1 ELSE 0 END AS stockout_day_count
FROM mart_ier.agg_wh_med_day a
JOIN mart_ier."DimDate"      d ON d."DateKey"      = a."SnapshotDateKey"
JOIN mart_ier."DimWarehouse" w ON w."WarehouseKey" = a."WarehouseKey"
JOIN mart_ier."DimMedicine"  m ON m."MedicineKey"  = a."MedicineKey"
LEFT JOIN mart_ier."DimLocation" l ON l."LocationKey" = w."LocationKey";


-- ---------------------------------------------------------------------
-- v_ier_warehouse_health  —  page 1 warehouse card strip.
-- One row per warehouse on the latest snapshot date: utilisation against the
-- warehouse's own capacity, and how many of its medicines are in trouble.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW mart_ier.v_ier_warehouse_health AS
WITH latest AS (SELECT max("SnapshotDateKey") AS k FROM mart_ier.agg_wh_med_day)
SELECT
    dd."FullDate"                      AS snapshot_date,
    w."WarehouseID"                    AS warehouse_id,
    w."WarehouseName"                  AS warehouse_name,
    l."City"                           AS warehouse_city,
    l."State"                          AS warehouse_state,
    w."ColdChainCapableFlag"           AS cold_chain_capable_flag,
    w."StorageZoneCount"               AS storage_zone_count,
    w."ColdZoneCount"                  AS cold_zone_count,
    w."WarehouseTotalCapacityPacks"    AS capacity_packs,
    SUM(a."OnHandPacks")               AS on_hand_packs,
    ROUND(100.0 * SUM(a."OnHandPacks")
          / NULLIF(w."WarehouseTotalCapacityPacks", 0), 2) AS utilisation_pct,
    SUM(a."ValueAtCostUSD")            AS value_at_cost_usd,
    COUNT(*)                                                   AS medicines_tracked,
    COUNT(*) FILTER (WHERE a."StockStatus" = 'Stockout')       AS stockout_medicines,
    COUNT(*) FILTER (WHERE a."StockStatus" = 'Stockout risk')  AS at_risk_medicines,
    COUNT(*) FILTER (WHERE a."StockStatus" = 'Overstock')      AS overstock_medicines
FROM mart_ier.agg_wh_med_day a
JOIN latest                      ON a."SnapshotDateKey" = latest.k
JOIN mart_ier."DimDate"       dd ON dd."DateKey"      = a."SnapshotDateKey"
JOIN mart_ier."DimWarehouse"   w ON w."WarehouseKey"  = a."WarehouseKey"
LEFT JOIN mart_ier."DimLocation" l ON l."LocationKey" = w."LocationKey"
GROUP BY dd."FullDate", w."WarehouseID", w."WarehouseName", l."City", l."State",
         w."ColdChainCapableFlag", w."StorageZoneCount", w."ColdZoneCount",
         w."WarehouseTotalCapacityPacks";


-- ---------------------------------------------------------------------
-- v_ier_near_expiry  —  page 2 (expiry & write-off risk).
-- The expiry ladder with a sort order, because '0-30 days' sorts before
-- 'Expired' alphabetically and a Power BI axis would show the buckets in the
-- wrong order. bucket_sort is what the visual sorts by.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW mart_ier.v_ier_near_expiry AS
SELECT
    d."FullDate"         AS snapshot_date,
    d."Year"             AS year,
    d."Month"            AS month,
    w."WarehouseID"      AS warehouse_id,
    w."WarehouseName"    AS warehouse_name,
    m."MedName"          AS medicine_name,
    m."TherapeuticClass" AS therapeutic_class,
    m."ColdChainFlag"    AS cold_chain_flag,
    a."ExpiryBucket"     AS expiry_bucket,
    CASE a."ExpiryBucket" WHEN 'Expired'    THEN 1
                          WHEN '0-30 days'  THEN 2
                          WHEN '31-60 days' THEN 3
                          WHEN '61-90 days' THEN 4
                          ELSE 5 END       AS bucket_sort,
    a."LotCount"         AS lot_count,
    a."Packs"            AS packs,
    a."ValueAtCostUSD"   AS value_at_cost_usd,
    -- the write-off exposure: everything that will expire within 90 days
    CASE WHEN a."ExpiryBucket" IN ('Expired', '0-30 days', '31-60 days', '61-90 days')
         THEN a."ValueAtCostUSD" ELSE 0 END AS value_at_risk_90d_usd
FROM mart_ier.agg_near_expiry a
JOIN mart_ier."DimDate"      d ON d."DateKey"      = a."SnapshotDateKey"
JOIN mart_ier."DimWarehouse" w ON w."WarehouseKey" = a."WarehouseKey"
JOIN mart_ier."DimMedicine"  m ON m."MedicineKey"  = a."MedicineKey";


-- ---------------------------------------------------------------------
-- v_ier_fefo_month  —  page 3 (FEFO compliance), decision D7.
-- BOTH compliance measures, each with its OWN denominator as a column:
--   src_compliance_pct      over ALL lot-days, straight from the WMS flag
--   computed_compliance_pct over APPLICABLE lot-days only (2+ lots in stock)
-- The gap between them is the page's whole point, so the view also publishes
-- it as a column rather than leaving it to be computed in a measure.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW mart_ier.v_ier_fefo_month AS
SELECT
    a."Year"                  AS year,
    a."Month"                 AS month,
    TO_DATE(a."Year"::text || LPAD(a."Month"::text, 2, '0') || '01', 'YYYYMMDD') AS month_start,
    w."WarehouseID"           AS warehouse_id,
    w."WarehouseName"         AS warehouse_name,
    a."SrcTotalDays"          AS src_total_lot_days,
    a."SrcCompliantDays"      AS src_compliant_lot_days,
    a."SrcCompliancePct"      AS src_compliance_pct,
    a."ApplicableDays"        AS applicable_lot_days,
    a."ComputedViolationDays" AS computed_violation_days,
    a."ComputedCompliancePct" AS computed_compliance_pct,
    a."FEFOViolationPacks"    AS fefo_violation_packs,
    -- the two percentages arrive from DuckDB as double precision, and Postgres has
    -- no round(double, int) - only round(numeric, int) - so the difference is cast
    -- before it is rounded. (This is what broke the first publish of mart_ier.)
    ROUND((a."SrcCompliancePct" - a."ComputedCompliancePct")::numeric, 2) AS compliance_gap_pct,
    ROUND(100.0 * a."ApplicableDays" / NULLIF(a."SrcTotalDays", 0), 2)
                              AS applicable_share_pct
FROM mart_ier.agg_fefo_wh_month a
JOIN mart_ier."DimWarehouse" w ON w."WarehouseKey" = a."WarehouseKey";


-- ---------------------------------------------------------------------
-- v_ier_supply_month  —  page 4 (replenishment pipeline).
-- Reads agg_supply_month, whose manufacturing rows carry WarehouseKey = -1
-- because a released batch has no destination warehouse. The view surfaces that
-- explicitly as side = 'Manufacturing' / 'Delivery', so a visual can show the
-- two halves of the pipeline without a user wondering why released packs
-- disappear when they slice by warehouse.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW mart_ier.v_ier_supply_month AS
SELECT
    a."Year"   AS year,
    a."Month"  AS month,
    TO_DATE(a."Year"::text || LPAD(a."Month"::text, 2, '0') || '01', 'YYYYMMDD') AS month_start,
    CASE WHEN a."BatchesReleased" > 0 THEN 'Manufacturing' ELSE 'Delivery' END AS side,
    m."MedName"           AS medicine_name,
    m."TherapeuticClass"  AS therapeutic_class,
    p."PlantID"           AS plant_id,
    p."PlantName"         AS plant_name,
    w."WarehouseID"       AS warehouse_id,
    w."WarehouseName"     AS warehouse_name,
    a."BatchesReleased"   AS batches_released,
    a."ReleasedPacks"     AS released_packs,
    a."ShippedPacks"      AS shipped_packs,
    a."ReceivedPacks"     AS received_packs,
    a."Lines"             AS shipment_lines,
    a."OnTimeLines"       AS on_time_lines,
    a."OnTimePct"         AS on_time_pct,
    a."AvgLeadTimeDays"   AS avg_lead_time_days,
    a."AvgDelayDays"      AS avg_delay_days,
    a."FreightCostUSD"    AS freight_cost_usd
FROM mart_ier.agg_supply_month a
JOIN mart_ier."DimMedicine"  m ON m."MedicineKey"  = a."MedicineKey"
JOIN mart_ier."DimPlant"     p ON p."PlantKey"     = a."PlantKey"
JOIN mart_ier."DimWarehouse" w ON w."WarehouseKey" = a."WarehouseKey";


-- ---------------------------------------------------------------------
-- v_ier_lot_trace  —  page 4 drill-through: one row per warehouse lot, from
-- the plant that made the batch to the day it was stocked.
-- This is the view that shows the star actually joins end to end: 02 -> 03 ->
-- 04 through DimBatch, with money attached. It is a LOT-grain view (one row per
-- lot) so nothing here is semi-additive.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW mart_ier.v_ier_lot_trace AS
SELECT
    r."WarehouseLotID"            AS warehouse_lot_id,
    b."ProductionBatchID"         AS production_batch_id,
    b."ExpiryDate"                AS batch_expiry_date,
    b."ShelfLifeDays"             AS shelf_life_days,
    b."CostPerReleasedPackUSD"    AS cost_per_pack_usd,
    m."MedName"                   AS medicine_name,
    m."TherapeuticClass"          AS therapeutic_class,
    w."WarehouseID"               AS warehouse_id,
    w."WarehouseName"             AS warehouse_name,
    z."StorageZoneID"             AS storage_zone_id,
    z."ZoneType"                  AS zone_type,
    rd."FullDate"                 AS receipt_date,
    ed."FullDate"                 AS expiry_date,
    r."ReceivedQuantityPacks"     AS received_packs,
    r."PutawayQuantityPacks"      AS putaway_packs,
    r."DockToStockHours"          AS dock_to_stock_hours,
    r."DaysToExpiryAtReceipt"     AS days_to_expiry_at_receipt,
    r."ValueAtCostUSD"            AS value_at_cost_usd,
    r."InboundShipmentID"         AS inbound_shipment_id,
    r."InboundShipmentLineNumber" AS inbound_shipment_line_number,
    s."ActualLeadTimeDays"        AS inbound_lead_time_days,
    s."DelayDays"                 AS inbound_delay_days,
    s."OnTimeCount"               AS inbound_on_time,
    s."FreightCostUSD"            AS inbound_freight_cost_usd,
    s."DaysDispatchToStocked"     AS days_dispatch_to_stocked
FROM mart_ier."FactInventoryReceipt" r
JOIN mart_ier."DimDate"        rd ON rd."DateKey"       = r."ReceiptDateKey"
LEFT JOIN mart_ier."DimDate"   ed ON ed."DateKey"       = r."ExpiryDateKey"
JOIN mart_ier."DimMedicine"     m ON m."MedicineKey"    = r."MedicineKey"
JOIN mart_ier."DimWarehouse"    w ON w."WarehouseKey"   = r."WarehouseKey"
JOIN mart_ier."DimStorageZone"  z ON z."StorageZoneKey" = r."StorageZoneKey"
JOIN mart_ier."DimBatch"        b ON b."BatchKey"       = r."BatchKey"
LEFT JOIN mart_ier."FactShipmentLine" s
       ON s."ShipmentID"         = r."InboundShipmentID"
      AND s."ShipmentLineNumber" = r."InboundShipmentLineNumber";


-- ---------------------------------------------------------------------
-- v_ier_refresh_status  —  the "is this data fresh, and did it load cleanly?"
-- footer that every page shows. Reads meta (not the mart), filtered to the
-- Phase-2 DAGs, so a Phase-1 run never makes this page look busy.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW mart_ier.v_ier_refresh_status AS
SELECT
    r.etl_batch_id,
    r.dag_id,
    r.phase,
    r.refresh_label,
    r.started_at,
    r.finished_at,
    r.status,
    r.notes,
    ROUND(EXTRACT(EPOCH FROM (r.finished_at - r.started_at))::numeric, 1) AS seconds,
    (SELECT COUNT(*) FROM meta.dq_log q WHERE q.etl_batch_id = r.etl_batch_id)  AS dq_rules_logged,
    (SELECT COALESCE(SUM(q.rows_failed), 0) FROM meta.dq_log q
      WHERE q.etl_batch_id = r.etl_batch_id)                                    AS dq_rows_failed,
    (SELECT COUNT(*) FROM ods.rejected_rows x WHERE x.etl_batch_id = r.etl_batch_id) AS rejected_rows
FROM meta.pipeline_run r
WHERE r.phase = 'P2_IER'
ORDER BY r.started_at DESC;


-- ---------------------------------------------------------------------
-- Read-only grants for Power BI / Grafana.
-- ---------------------------------------------------------------------
GRANT USAGE ON SCHEMA mart_ier TO bi_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA mart_ier TO bi_reader;
GRANT SELECT ON mart_ier.v_ier_kpi_latest       TO bi_reader;
GRANT SELECT ON mart_ier.v_ier_stock_status_day TO bi_reader;
GRANT SELECT ON mart_ier.v_ier_warehouse_health TO bi_reader;
GRANT SELECT ON mart_ier.v_ier_near_expiry      TO bi_reader;
GRANT SELECT ON mart_ier.v_ier_fefo_month       TO bi_reader;
GRANT SELECT ON mart_ier.v_ier_supply_month     TO bi_reader;
GRANT SELECT ON mart_ier.v_ier_lot_trace        TO bi_reader;
GRANT SELECT ON mart_ier.v_ier_refresh_status   TO bi_reader;
