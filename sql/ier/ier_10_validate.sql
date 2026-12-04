-- =====================================================================
-- ier_10_validate.sql  —  Phase 2 (IER) transform STEP 2: validate + clean
-- File: sql/ier/ier_10_validate.sql       Runs in DuckDB, Postgres attached as `pg`.
--
--   REJECT -> the row never enters the mart; it is staged in stg._ier_rejected
--             and shipped to Postgres ods.rejected_rows.
--   WARN   -> the row loads; the per-rule count goes to stg._ier_dq -> meta.dq_log.
-- Every rule logs rows_checked / rows_failed per run, pass or fail.
--
-- Reads the ODS straight from Postgres (pg.ods.*) and processes only NEW rows:
--   * 02 orders whose ManufacturingOrderID is not already in FactManufacturingBatch
--   * 03 lines whose (ShipmentID, ShipmentLineNumber) is not already in FactShipmentLine
--   * 04 rows whose InventorySnapshotID is not already in FactInventorySnapshot
-- Within the ODS, the LATEST row per natural key wins (ORDER BY loaded_at DESC),
-- so a corrected re-drop of a file supersedes the earlier one.
--
-- Cleaning applied here (and nowhere else):
--   * the literal string 'None' -> NULL      (D8: 458 + 442 + 890 baseline rows)
--   * '' -> NULL for the two genuinely optional 04 columns
--     (DockToStockHours, OrderPickingAccuracyPct)
--   * lpad GTIN14 -> 14, SSCC18 -> 18, plant/warehouse GLN -> 13 (leading zeros)
--   * every numeric column TRY_CAST, so a bad value becomes NULL and is caught
--     by its rule instead of killing the run
--
-- Produces the clean, FINAL-SHAPED staging tables the dim/fact steps consume:
--   stg._clean_mfg, stg._clean_delivery, stg._clean_warehouse
--   stg._ier_rejected, stg._ier_dq, stg._ier_recon
-- The transform run id is (SELECT etl_batch_id FROM stg._batch).
-- =====================================================================

CREATE OR REPLACE TABLE stg._ier_rejected (
    source_table VARCHAR, natural_key VARCHAR, rule_id VARCHAR,
    reason VARCHAR, raw_row VARCHAR, etl_batch_id VARCHAR
);
CREATE OR REPLACE TABLE stg._ier_dq (
    etl_batch_id VARCHAR, source_file VARCHAR, rule_id VARCHAR,
    rule_action VARCHAR, rows_checked BIGINT, rows_failed BIGINT
);
CREATE OR REPLACE TABLE stg._ier_recon (
    source_table VARCHAR, attempted_new BIGINT, rejected_cnt BIGINT, clean_cnt BIGINT
);

-- The MedicineIDs a row may reference: whatever is current in the CONFORMED
-- Phase-1 DimMedicine. IER never creates a medicine.
CREATE OR REPLACE TABLE stg._ier_valid_medicine AS
SELECT DISTINCT "MedicineID" AS medicine_id
FROM sdi."DimMedicine"
WHERE "IsCurrent" = 'Y' AND "MedicineID" IS NOT NULL AND "MedicineID" <> 'UNKNOWN';


-- =====================================================================
-- 02 MANUFACTURING -> stg._clean_mfg
--   REJECT B1..B7      WARN B8..B15
-- =====================================================================
CREATE OR REPLACE TABLE stg._mfg_eval AS
WITH ranked AS (
    SELECT s.*, CAST(to_json(s) AS VARCHAR) AS raw_json,
           row_number() OVER (PARTITION BY s."ManufacturingOrderID"
                              ORDER BY s.loaded_at DESC) AS rn
    FROM pg.ods.manufacturing s
),
new_rows AS (
    SELECT * FROM ranked
    WHERE rn = 1
      -- NOT EXISTS, not NOT IN: COPY turns an empty CSV field into NULL, and
      -- "x NOT IN (...)" is NULL for a NULL x, so a row with no order id would be
      -- filtered out here and never reach rule B1 - silently dropped instead of
      -- quarantined (problem P26).
      AND NOT EXISTS (SELECT 1 FROM ier."FactManufacturingBatch" f
                      WHERE f."ManufacturingOrderID" = ranked."ManufacturingOrderID")
      -- ...and not already quarantined by an earlier run. A rejected row never
      -- reaches the fact, so without this it was re-rejected (and re-counted in
      -- ods.rejected_rows / meta.dq_log) on EVERY later run - seen in the
      -- 2026-02 rehearsal (problem P27). Matched on natural key + the ingest batch
      -- that loaded the row, not on the key alone: B1 rows have an EMPTY key, and
      -- matching '' alone would silently swallow every future empty-key row.
      AND NOT EXISTS (SELECT 1 FROM pg.ods.rejected_rows r
                      WHERE r.source_table = 'ods.manufacturing'
                        AND r.natural_key = coalesce(ranked."ManufacturingOrderID", '')
                        AND json_extract_string(r.raw_row, '$.etl_batch_id')
                            = ranked.etl_batch_id)
),
cast_cols AS (
    SELECT
        "ManufacturingOrderID"                       AS manufacturing_order_id,
        "ProductionBatchID"                          AS production_batch_id,
        "MedicineID"                                 AS medicine_id,
        lpad("GTIN14", 14, '0')                      AS gtin14,
        "PlantID"                                    AS plant_id,
        TRY_CAST("OrderDate" AS DATE)                AS order_date,
        TRY_CAST("PlannedStartDate" AS DATE)         AS planned_start_date,
        TRY_CAST("PlannedCompletionDate" AS DATE)    AS planned_completion_date,
        TRY_CAST("ActualStartDate" AS DATE)          AS actual_start_date,
        TRY_CAST("ActualCompletionDate" AS DATE)     AS actual_completion_date,
        TRY_CAST("QualitySampleDate" AS DATE)        AS quality_sample_date,
        TRY_CAST("BatchReleaseDate" AS DATE)         AS batch_release_date,
        TRY_CAST("ExpiryDate" AS DATE)               AS expiry_date,
        TRY_CAST("PlannedQuantityPacks"  AS INTEGER) AS planned_qty,
        TRY_CAST("ActualQuantityPacks"   AS INTEGER) AS actual_qty,
        TRY_CAST("RejectedQuantityPacks" AS INTEGER) AS rejected_qty,
        TRY_CAST("ReleasedQuantityPacks" AS INTEGER) AS released_qty,
        TRY_CAST("YieldPct" AS DECIMAL(6,3))         AS yield_pct,
        "BatchStatus"                                AS batch_status,
        "QualityTestStatus"                          AS quality_test_status,
        TRY_CAST("StandardBatchSizePacks" AS INTEGER)    AS standard_batch_size,
        TRY_CAST("ManufacturingLeadTimeDays" AS INTEGER) AS mfg_lead_time_days,
        TRY_CAST("SetupHours"    AS DECIMAL(8,2))    AS setup_hours,
        TRY_CAST("RunHours"      AS DECIMAL(8,2))    AS run_hours,
        TRY_CAST("DowntimeHours" AS DECIMAL(8,2))    AS downtime_hours,
        TRY_CAST("DelayDays" AS INTEGER)             AS delay_days,
        -- D8: the literal string 'None' is not a value, it is a missing value
        nullif("DelayReason", 'None')                AS delay_reason,
        nullif("DeviationCategory", 'None')          AS deviation_category,
        upper("DeviationFlag")                       AS deviation_flag,
        "PlanningRunType"                            AS planning_run_type,
        "ManufacturingPriority"                      AS manufacturing_priority,
        "DemandSignalSource"                         AS demand_signal_source,
        TRY_CAST("LaborCostUSD"    AS DECIMAL(12,2)) AS labor_cost,
        TRY_CAST("MaterialCostUSD" AS DECIMAL(12,2)) AS material_cost,
        TRY_CAST("OverheadCostUSD" AS DECIMAL(12,2)) AS overhead_cost,
        TRY_CAST("TotalManufacturingCostUSD" AS DECIMAL(12,2)) AS total_cost,
        TRY_CAST("CostPerReleasedPackUSD"    AS DECIMAL(12,4)) AS cost_per_pack,
        ("DelayReason" = 'None' OR "DeviationCategory" = 'None')::INT AS w_b15,
        raw_json
    FROM new_rows
),
flags AS (
    SELECT c.*,
        (manufacturing_order_id IS NULL OR manufacturing_order_id = '')::INT AS r_b1,
        (production_batch_id IS NULL OR production_batch_id = '')::INT        AS r_b2,
        (medicine_id IS NULL OR medicine_id = ''
         OR NOT EXISTS (SELECT 1 FROM stg._ier_valid_medicine v
                        WHERE v.medicine_id = c.medicine_id))::INT            AS r_b3,
        (order_date IS NULL OR order_date < DATE '2023-01-01'
         OR order_date > current_date)::INT                                   AS r_b4,
        (planned_qty IS NULL OR planned_qty < 0 OR actual_qty IS NULL OR actual_qty < 0
         OR rejected_qty IS NULL OR rejected_qty < 0
         OR released_qty IS NULL OR released_qty < 0)::INT                    AS r_b5,
        (plant_id IS NULL OR plant_id = '')::INT                              AS r_b6,
        (NOT regexp_full_match(coalesce(gtin14, ''), '[0-9]{14}'))::INT       AS r_b7,
        (abs(coalesce(total_cost, 0)
             - (coalesce(labor_cost, 0) + coalesce(material_cost, 0)
                + coalesce(overhead_cost, 0))) > 0.01)::INT                   AS w_b8,
        (released_qty <> actual_qty - rejected_qty)::INT                      AS w_b9,
        (actual_qty > 0 AND abs(coalesce(yield_pct, 0)
             - 100.0 * released_qty / actual_qty) > 0.011)::INT               AS w_b10,
        (coalesce(delay_days, -1) <> greatest(
             date_diff('day', planned_completion_date, actual_completion_date), 0))::INT AS w_b11,
        ((released_qty = 0) <> (batch_status = 'Rejected'))::INT              AS w_b12,
        (expiry_date IS NULL OR batch_release_date IS NULL
         OR expiry_date <= batch_release_date)::INT                           AS w_b13,
        (cost_per_pack IS NULL)::INT                                          AS w_b14
    FROM cast_cols c
)
SELECT *,
    CASE WHEN r_b1 = 1 THEN 'B1' WHEN r_b2 = 1 THEN 'B2' WHEN r_b3 = 1 THEN 'B3'
         WHEN r_b4 = 1 THEN 'B4' WHEN r_b5 = 1 THEN 'B5' WHEN r_b6 = 1 THEN 'B6'
         WHEN r_b7 = 1 THEN 'B7' ELSE NULL END AS reject_rule
FROM flags;

-- B2 second half: ManufacturingOrderID must be unique inside this batch
CREATE OR REPLACE TABLE stg._clean_mfg AS
SELECT * EXCLUDE (raw_json, reject_rule)
FROM stg._mfg_eval
WHERE reject_rule IS NULL
  AND manufacturing_order_id IN (
        SELECT manufacturing_order_id FROM stg._mfg_eval
        WHERE reject_rule IS NULL GROUP BY 1 HAVING count(*) = 1);


-- =====================================================================
-- 03 DELIVERY -> stg._clean_delivery
--   REJECT D1..D7      WARN D8..D16
-- =====================================================================
CREATE OR REPLACE TABLE stg._delivery_eval AS
WITH ranked AS (
    SELECT s.*, CAST(to_json(s) AS VARCHAR) AS raw_json,
           row_number() OVER (PARTITION BY s."ShipmentID", s."ShipmentLineNumber"
                              ORDER BY s.loaded_at DESC) AS rn
    FROM pg.ods.manufacturer_delivery s
),
new_rows AS (
    SELECT * FROM ranked
    WHERE rn = 1
      AND NOT EXISTS (SELECT 1 FROM ier."FactShipmentLine" f
                      WHERE f."ShipmentID" = ranked."ShipmentID"
                        AND CAST(f."ShipmentLineNumber" AS VARCHAR)
                            = ranked."ShipmentLineNumber")
      -- not already quarantined by an earlier run (P27; see the 02 block above)
      AND NOT EXISTS (SELECT 1 FROM pg.ods.rejected_rows r
                      WHERE r.source_table = 'ods.manufacturer_delivery'
                        AND r.natural_key = coalesce(ranked."ShipmentID", '') || '#'
                            || coalesce(CAST(TRY_CAST(ranked."ShipmentLineNumber" AS INTEGER)
                                             AS VARCHAR), '')
                        AND json_extract_string(r.raw_row, '$.etl_batch_id')
                            = ranked.etl_batch_id)
),
cast_cols AS (
    SELECT
        "ShipmentID"                                  AS shipment_id,
        TRY_CAST("ShipmentLineNumber" AS INTEGER)     AS shipment_line_number,
        lpad("SSCC18", 18, '0')                       AS sscc18,
        "ManufacturingOrderID"                        AS manufacturing_order_id,
        "ProductionBatchID"                           AS production_batch_id,
        "MedicineID"                                  AS medicine_id,
        lpad("GTIN14", 14, '0')                       AS gtin14,
        "OriginPlantID"                               AS plant_id,
        lpad("OriginPlantGLN", 13, '0')               AS plant_gln,
        "OriginPlantName"                             AS plant_name,
        "DestinationWarehouseID"                      AS warehouse_id,
        lpad("DestinationWarehouseGLN", 13, '0')      AS warehouse_gln,
        "DestinationWarehouseName"                    AS warehouse_name,
        trim("DestinationCity")                       AS city,
        trim("DestinationState")                      AS state,
        "DestinationCountryCode"                      AS country,
        "CarrierID"                                   AS carrier_id,
        "CarrierName"                                 AS carrier_name,
        "TransportMode"                               AS transport_mode,
        upper("ColdChainRequiredFlag")                AS cold_chain_required_flag,
        TRY_CAST("DispatchDate" AS DATE)              AS dispatch_date,
        TRY_CAST("PromisedDeliveryDate" AS DATE)      AS promised_delivery_date,
        TRY_CAST("ActualDeliveryDate" AS DATE)        AS actual_delivery_date,
        "ShipmentStatus"                              AS shipment_status,
        TRY_CAST("ShippedQuantityPacks"  AS INTEGER)  AS shipped_qty,
        TRY_CAST("ReceivedQuantityPacks" AS INTEGER)  AS received_qty,
        TRY_CAST("DamagedQuantityPacks"  AS INTEGER)  AS damaged_qty,
        TRY_CAST("ShortQuantityPacks"    AS INTEGER)  AS short_qty,
        TRY_CAST("DistanceMiles" AS INTEGER)          AS distance_miles,
        TRY_CAST("TransitHours"  AS INTEGER)          AS transit_hours,
        upper("OnTimeDeliveryFlag")                   AS on_time_flag,
        upper("InFullDeliveryFlag")                   AS in_full_flag,
        upper("OTIFFlag")                             AS otif_flag,
        TRY_CAST("FreightCostUSD"        AS DECIMAL(12,2)) AS freight_cost,
        TRY_CAST("FreightCostPerPackUSD" AS DECIMAL(12,4)) AS freight_cost_per_pack,
        "SealNumber"                                  AS seal_number,
        upper("TemperatureMonitoringRequiredFlag")    AS temp_monitoring_flag,
        upper("TemperatureExcursionFlag")             AS temp_excursion_flag,
        upper("ProofOfDeliveryFlag")                  AS pod_flag,
        nullif("DeliveryExceptionReason", 'None')     AS delivery_exception_reason,
        ("DeliveryExceptionReason" = 'None')::INT     AS w_d16,
        raw_json
    FROM new_rows
),
flags AS (
    SELECT c.*,
        (shipment_id IS NULL OR shipment_id = ''
         OR shipment_line_number IS NULL OR shipment_line_number < 1)::INT    AS r_d1,
        (manufacturing_order_id IS NULL OR manufacturing_order_id = ''
         OR production_batch_id IS NULL OR production_batch_id = ''
         OR NOT (EXISTS (SELECT 1 FROM stg._clean_mfg m
                         WHERE m.manufacturing_order_id = c.manufacturing_order_id)
              OR EXISTS (SELECT 1 FROM ier."FactManufacturingBatch" f
                         WHERE f."ManufacturingOrderID" = c.manufacturing_order_id)))::INT
                                                                              AS r_d3,
        (medicine_id IS NULL OR medicine_id = ''
         OR NOT EXISTS (SELECT 1 FROM stg._ier_valid_medicine v
                        WHERE v.medicine_id = c.medicine_id))::INT            AS r_d4,
        (dispatch_date IS NULL OR dispatch_date < DATE '2023-01-01'
         OR (actual_delivery_date IS NOT NULL
             AND actual_delivery_date < dispatch_date))::INT                  AS r_d5,
        (shipped_qty IS NULL OR shipped_qty < 1
         OR coalesce(received_qty, 0) < 0 OR coalesce(damaged_qty, 0) < 0
         OR coalesce(short_qty, 0) < 0)::INT                                  AS r_d6,
        (warehouse_id IS NULL OR warehouse_id = ''
         OR plant_id IS NULL OR plant_id = '')::INT                           AS r_d7,
        (on_time_flag <> CASE WHEN actual_delivery_date <= promised_delivery_date
                              THEN 'Y' ELSE 'N' END)::INT                     AS w_d8,
        (in_full_flag <> CASE WHEN coalesce(short_qty, 0) = 0
                               AND coalesce(damaged_qty, 0) = 0
                              THEN 'Y' ELSE 'N' END)::INT                     AS w_d9,
        (otif_flag <> CASE WHEN on_time_flag = 'Y' AND in_full_flag = 'Y'
                           THEN 'Y' ELSE 'N' END)::INT                        AS w_d10,
        (shipped_qty > 0 AND abs(coalesce(freight_cost_per_pack, 0)
             - coalesce(freight_cost, 0) / shipped_qty) > 0.0002)::INT        AS w_d11,
        (shipped_qty <> coalesce(received_qty, 0) + coalesce(short_qty, 0))::INT AS w_d12,
        (coalesce(received_qty, 0) < coalesce(damaged_qty, 0))::INT           AS w_d13,
        (cold_chain_required_flag <> coalesce(
             (SELECT max(m."ColdChainFlag") FROM sdi."DimMedicine" m
              WHERE m."MedicineID" = c.medicine_id AND m."IsCurrent" = 'Y'),
             cold_chain_required_flag))::INT                                  AS w_d14,
        (NOT regexp_full_match(coalesce(sscc18, ''), '[0-9]{18}')
         OR NOT regexp_full_match(coalesce(plant_gln, ''), '[0-9]{13}')
         OR NOT regexp_full_match(coalesce(warehouse_gln, ''), '[0-9]{13}'))::INT AS w_d15
    FROM cast_cols c
)
SELECT *,
    CASE WHEN r_d1 = 1 THEN 'D1' WHEN r_d3 = 1 THEN 'D3' WHEN r_d4 = 1 THEN 'D4'
         WHEN r_d5 = 1 THEN 'D5' WHEN r_d6 = 1 THEN 'D6' WHEN r_d7 = 1 THEN 'D7'
         ELSE NULL END AS reject_rule
FROM flags;

-- D2: (ShipmentID, ShipmentLineNumber) must be unique inside this batch
CREATE OR REPLACE TABLE stg._clean_delivery AS
SELECT * EXCLUDE (raw_json, reject_rule)
FROM stg._delivery_eval e
WHERE reject_rule IS NULL
  AND (shipment_id, shipment_line_number) IN (
        SELECT shipment_id, shipment_line_number FROM stg._delivery_eval
        WHERE reject_rule IS NULL GROUP BY 1, 2 HAVING count(*) = 1);


-- =====================================================================
-- 04 WAREHOUSE -> stg._clean_warehouse
--   REJECT W1..W9      WARN W10..W18
--   This is the 112,184-row table, so every rule here is a single scan.
-- =====================================================================
CREATE OR REPLACE TABLE stg._warehouse_eval AS
WITH ranked AS (
    SELECT s.*, CAST(to_json(s) AS VARCHAR) AS raw_json,
           row_number() OVER (PARTITION BY s."InventorySnapshotID"
                              ORDER BY s.loaded_at DESC) AS rn
    FROM pg.ods.warehouse s
),
new_rows AS (
    SELECT * FROM ranked
    WHERE rn = 1
      -- NOT EXISTS for the same reason as 02 above (P26): a NULL snapshot id must
      -- reach rule W1 and be quarantined, not vanish from the candidate set.
      AND NOT EXISTS (SELECT 1 FROM ier."FactInventorySnapshot" f
                      WHERE f."InventorySnapshotID" = ranked."InventorySnapshotID")
      -- not already quarantined by an earlier run (P27; see the 02 block above)
      AND NOT EXISTS (SELECT 1 FROM pg.ods.rejected_rows r
                      WHERE r.source_table = 'ods.warehouse'
                        AND r.natural_key = coalesce(ranked."InventorySnapshotID", '')
                        AND json_extract_string(r.raw_row, '$.etl_batch_id')
                            = ranked.etl_batch_id)
),
cast_cols AS (
    SELECT
        "InventorySnapshotID"                         AS inventory_snapshot_id,
        TRY_CAST("SnapshotDate" AS DATE)              AS snapshot_date,
        "WarehouseLotID"                              AS warehouse_lot_id,
        "InboundShipmentID"                           AS inbound_shipment_id,
        TRY_CAST("InboundShipmentLineNumber" AS INTEGER) AS inbound_shipment_line_number,
        "ProductionBatchID"                           AS production_batch_id,
        "MedicineID"                                  AS medicine_id,
        lpad("GTIN14", 14, '0')                       AS gtin14,
        "WarehouseID"                                 AS warehouse_id,
        lpad("WarehouseGLN", 13, '0')                 AS warehouse_gln,
        "WarehouseName"                               AS warehouse_name,
        "StorageZoneID"                               AS storage_zone_id,
        "StorageCondition"                            AS storage_condition,
        TRY_CAST("BatchExpiryDate" AS DATE)           AS batch_expiry_date,
        TRY_CAST("DaysToExpiry" AS INTEGER)           AS days_to_expiry,
        "InventoryStatus"                             AS inventory_status,
        TRY_CAST("OpeningQuantityPacks"    AS INTEGER) AS opening_qty,
        TRY_CAST("ReceivedQuantityPacks"   AS INTEGER) AS received_qty,
        TRY_CAST("PutawayQuantityPacks"    AS INTEGER) AS putaway_qty,
        TRY_CAST("QuarantineQuantityPacks" AS INTEGER) AS quarantine_qty,
        TRY_CAST("AvailableQuantityPacks"  AS INTEGER) AS available_qty,
        TRY_CAST("ReservedQuantityPacks"   AS INTEGER) AS reserved_qty,
        TRY_CAST("PickedQuantityPacks"     AS INTEGER) AS picked_qty,
        TRY_CAST("ShippedQuantityPacks"    AS INTEGER) AS shipped_qty,
        TRY_CAST("TransferInQuantityPacks"  AS INTEGER) AS transfer_in_qty,
        TRY_CAST("TransferOutQuantityPacks" AS INTEGER) AS transfer_out_qty,
        TRY_CAST("DamagedQuantityPacks"   AS INTEGER)  AS damaged_qty,
        TRY_CAST("ExpiredQuantityPacks"   AS INTEGER)  AS expired_qty,
        TRY_CAST("AdjustmentQuantityPacks" AS INTEGER) AS adjustment_qty,
        TRY_CAST("ClosingQuantityPacks"   AS INTEGER)  AS closing_qty,
        upper("StockoutFlag")                         AS stockout_flag,
        upper("NearExpiryFlag")                       AS near_expiry_flag,
        upper("FEFOComplianceFlag")                   AS fefo_compliance_flag,
        upper("CycleCountPerformedFlag")              AS cycle_count_flag,
        TRY_CAST("CycleCountVariancePacks" AS INTEGER) AS cycle_count_variance,
        -- '' means "not applicable on this kind of day", not zero
        TRY_CAST(nullif("DockToStockHours", '') AS DECIMAL(8,2))        AS dock_to_stock_hours,
        TRY_CAST(nullif("OrderPickingAccuracyPct", '') AS DECIMAL(6,3)) AS order_picking_accuracy_pct,
        TRY_CAST("AllocatedBinCapacityPacks"   AS INTEGER) AS allocated_bin_capacity,
        TRY_CAST("WarehouseTotalCapacityPacks" AS INTEGER) AS warehouse_total_capacity,
        "WarehouseActivityStatus"                     AS warehouse_activity_status,
        raw_json
    FROM new_rows
),
flags AS (
    SELECT c.*,
        (inventory_snapshot_id IS NULL OR inventory_snapshot_id = '')::INT    AS r_w1,
        (warehouse_lot_id IS NULL OR warehouse_lot_id = '')::INT              AS r_w2a,
        (snapshot_date IS NULL OR snapshot_date < DATE '2023-01-01'
         OR snapshot_date > current_date)::INT                                AS r_w3,
        (medicine_id IS NULL OR medicine_id = ''
         OR NOT EXISTS (SELECT 1 FROM stg._ier_valid_medicine v
                        WHERE v.medicine_id = c.medicine_id))::INT            AS r_w4,
        (warehouse_id IS NULL OR warehouse_id = ''
         OR NOT (EXISTS (SELECT 1 FROM stg._clean_delivery d
                         WHERE d.shipment_id = c.inbound_shipment_id
                           AND d.shipment_line_number = c.inbound_shipment_line_number)
              OR EXISTS (SELECT 1 FROM ier."FactShipmentLine" f
                         WHERE f."ShipmentID" = c.inbound_shipment_id
                           AND f."ShipmentLineNumber"
                               = c.inbound_shipment_line_number)))::INT       AS r_w5,
        (coalesce(opening_qty, -1) < 0 OR coalesce(received_qty, -1) < 0
         OR coalesce(putaway_qty, -1) < 0 OR coalesce(quarantine_qty, -1) < 0
         OR coalesce(available_qty, -1) < 0 OR coalesce(reserved_qty, -1) < 0
         OR coalesce(picked_qty, -1) < 0 OR coalesce(shipped_qty, -1) < 0
         OR coalesce(transfer_in_qty, -1) < 0 OR coalesce(transfer_out_qty, -1) < 0
         OR coalesce(damaged_qty, -1) < 0 OR coalesce(expired_qty, -1) < 0
         OR coalesce(closing_qty, -1) < 0)::INT                               AS r_w6,
        (closing_qty <> opening_qty + received_qty + transfer_in_qty + adjustment_qty
                       - shipped_qty - transfer_out_qty - damaged_qty - expired_qty)::INT
                                                                              AS r_w7,
        (available_qty + reserved_qty + quarantine_qty <> closing_qty)::INT   AS r_w8,
        (batch_expiry_date IS NULL
         OR days_to_expiry <> date_diff('day', snapshot_date, batch_expiry_date))::INT
                                                                              AS r_w9,
        -- one-way implications only: profiling proved the converses are false
        (near_expiry_flag = 'Y'
         AND NOT (days_to_expiry BETWEEN 1 AND 180))::INT                     AS w_w11,
        (stockout_flag = 'Y'
         AND NOT (available_qty = 0 AND closing_qty = 0))::INT                AS w_w12,
        (inventory_status <> CASE
            WHEN quarantine_qty > 0 THEN 'Quarantined'
            WHEN closing_qty = 0 AND days_to_expiry <= 0 THEN 'Expired'
            WHEN closing_qty = 0 THEN 'Depleted'
            WHEN days_to_expiry BETWEEN 1 AND 180 THEN 'Near expiry'
            ELSE 'Available' END)::INT                                        AS w_w17,
        (NOT regexp_full_match(coalesce(storage_zone_id, ''),
                               'WH[0-9]{3}-(AMB|COLD)-[0-9]{2}')
         OR (storage_condition = '2-8 C') <> (storage_zone_id LIKE '%-COLD-%'))::INT
                                                                              AS w_w15,
        (fefo_compliance_flag = 'N')::INT                                     AS w_w16
    FROM cast_cols c
)
SELECT *,
    CASE WHEN r_w1 = 1 THEN 'W1' WHEN r_w2a = 1 THEN 'W2' WHEN r_w3 = 1 THEN 'W3'
         WHEN r_w4 = 1 THEN 'W4' WHEN r_w5 = 1 THEN 'W5' WHEN r_w6 = 1 THEN 'W6'
         WHEN r_w7 = 1 THEN 'W7' WHEN r_w8 = 1 THEN 'W8' WHEN r_w9 = 1 THEN 'W9'
         ELSE NULL END AS reject_rule
FROM flags;

-- W1 / W2 second half: the snapshot id and the (lot, day) grain must be unique
CREATE OR REPLACE TABLE stg._clean_warehouse AS
SELECT * EXCLUDE (raw_json, reject_rule)
FROM stg._warehouse_eval e
WHERE reject_rule IS NULL
  AND inventory_snapshot_id IN (
        SELECT inventory_snapshot_id FROM stg._warehouse_eval
        WHERE reject_rule IS NULL GROUP BY 1 HAVING count(*) = 1)
  AND (warehouse_lot_id, snapshot_date) IN (
        SELECT warehouse_lot_id, snapshot_date FROM stg._warehouse_eval
        WHERE reject_rule IS NULL GROUP BY 1, 2 HAVING count(*) = 1);


-- =====================================================================
-- Rejected rows  ->  stg._ier_rejected  ->  ods.rejected_rows
-- =====================================================================
INSERT INTO stg._ier_rejected
SELECT 'ods.manufacturing', coalesce(manufacturing_order_id, ''), reject_rule,
       'REJECT rule ' || reject_rule || ' (see sql/ier/ier_10_validate.sql)',
       raw_json, (SELECT etl_batch_id FROM stg._batch)
FROM stg._mfg_eval WHERE reject_rule IS NOT NULL;

INSERT INTO stg._ier_rejected
SELECT 'ods.manufacturer_delivery',
       coalesce(shipment_id, '') || '#' || coalesce(CAST(shipment_line_number AS VARCHAR), ''),
       reject_rule,
       'REJECT rule ' || reject_rule || ' (see sql/ier/ier_10_validate.sql)',
       raw_json, (SELECT etl_batch_id FROM stg._batch)
FROM stg._delivery_eval WHERE reject_rule IS NOT NULL;

INSERT INTO stg._ier_rejected
SELECT 'ods.warehouse', coalesce(inventory_snapshot_id, ''), reject_rule,
       'REJECT rule ' || reject_rule || ' (see sql/ier/ier_10_validate.sql)',
       raw_json, (SELECT etl_batch_id FROM stg._batch)
FROM stg._warehouse_eval WHERE reject_rule IS NOT NULL;

-- rows that survived their own rules but lost the uniqueness tie-break
INSERT INTO stg._ier_rejected
SELECT 'ods.manufacturing', manufacturing_order_id, 'B2',
       'duplicate ManufacturingOrderID inside one batch', raw_json,
       (SELECT etl_batch_id FROM stg._batch)
FROM stg._mfg_eval
WHERE reject_rule IS NULL
  AND manufacturing_order_id NOT IN (SELECT manufacturing_order_id FROM stg._clean_mfg);

INSERT INTO stg._ier_rejected
SELECT 'ods.manufacturer_delivery',
       shipment_id || '#' || CAST(shipment_line_number AS VARCHAR), 'D2',
       'duplicate (ShipmentID, ShipmentLineNumber) inside one batch', raw_json,
       (SELECT etl_batch_id FROM stg._batch)
FROM stg._delivery_eval e
WHERE reject_rule IS NULL
  AND NOT EXISTS (SELECT 1 FROM stg._clean_delivery c
                  WHERE c.shipment_id = e.shipment_id
                    AND c.shipment_line_number = e.shipment_line_number);

INSERT INTO stg._ier_rejected
SELECT 'ods.warehouse', inventory_snapshot_id, 'W2',
       'duplicate InventorySnapshotID or (WarehouseLotID, SnapshotDate) inside one batch',
       raw_json, (SELECT etl_batch_id FROM stg._batch)
FROM stg._warehouse_eval e
WHERE reject_rule IS NULL
  AND NOT EXISTS (SELECT 1 FROM stg._clean_warehouse c
                  WHERE c.inventory_snapshot_id = e.inventory_snapshot_id);


-- =====================================================================
-- Per-rule counts -> stg._ier_dq -> meta.dq_log
-- Every rule is logged every run, even when nothing failed (0 is a result).
-- =====================================================================
INSERT INTO stg._ier_dq
SELECT (SELECT etl_batch_id FROM stg._batch), '02_manufacturing_data', rule_id, action,
       (SELECT count(*) FROM stg._mfg_eval), failed
FROM (
    SELECT 'B1' AS rule_id, 'REJECT' AS action, sum(r_b1) AS failed FROM stg._mfg_eval
    UNION ALL SELECT 'B2', 'REJECT', sum(r_b2) FROM stg._mfg_eval
    UNION ALL SELECT 'B3', 'REJECT', sum(r_b3) FROM stg._mfg_eval
    UNION ALL SELECT 'B4', 'REJECT', sum(r_b4) FROM stg._mfg_eval
    UNION ALL SELECT 'B5', 'REJECT', sum(r_b5) FROM stg._mfg_eval
    UNION ALL SELECT 'B6', 'REJECT', sum(r_b6) FROM stg._mfg_eval
    UNION ALL SELECT 'B7', 'REJECT', sum(r_b7) FROM stg._mfg_eval
    UNION ALL SELECT 'B8', 'WARN', sum(w_b8) FROM stg._mfg_eval
    UNION ALL SELECT 'B9', 'WARN', sum(w_b9) FROM stg._mfg_eval
    UNION ALL SELECT 'B10', 'WARN', sum(w_b10) FROM stg._mfg_eval
    UNION ALL SELECT 'B11', 'WARN', sum(w_b11) FROM stg._mfg_eval
    UNION ALL SELECT 'B12', 'WARN', sum(w_b12) FROM stg._mfg_eval
    UNION ALL SELECT 'B13', 'WARN', sum(w_b13) FROM stg._mfg_eval
    UNION ALL SELECT 'B14', 'WARN', sum(w_b14) FROM stg._mfg_eval
    UNION ALL SELECT 'B15', 'WARN', sum(w_b15) FROM stg._mfg_eval
);

INSERT INTO stg._ier_dq
SELECT (SELECT etl_batch_id FROM stg._batch), '03_manufacturer_delivery_data', rule_id,
       action, (SELECT count(*) FROM stg._delivery_eval), failed
FROM (
    SELECT 'D1' AS rule_id, 'REJECT' AS action, sum(r_d1) AS failed FROM stg._delivery_eval
    UNION ALL SELECT 'D3', 'REJECT', sum(r_d3) FROM stg._delivery_eval
    UNION ALL SELECT 'D4', 'REJECT', sum(r_d4) FROM stg._delivery_eval
    UNION ALL SELECT 'D5', 'REJECT', sum(r_d5) FROM stg._delivery_eval
    UNION ALL SELECT 'D6', 'REJECT', sum(r_d6) FROM stg._delivery_eval
    UNION ALL SELECT 'D7', 'REJECT', sum(r_d7) FROM stg._delivery_eval
    UNION ALL SELECT 'D8', 'WARN', sum(w_d8) FROM stg._delivery_eval
    UNION ALL SELECT 'D9', 'WARN', sum(w_d9) FROM stg._delivery_eval
    UNION ALL SELECT 'D10', 'WARN', sum(w_d10) FROM stg._delivery_eval
    UNION ALL SELECT 'D11', 'WARN', sum(w_d11) FROM stg._delivery_eval
    UNION ALL SELECT 'D12', 'WARN', sum(w_d12) FROM stg._delivery_eval
    UNION ALL SELECT 'D13', 'WARN', sum(w_d13) FROM stg._delivery_eval
    UNION ALL SELECT 'D14', 'WARN', sum(w_d14) FROM stg._delivery_eval
    UNION ALL SELECT 'D15', 'WARN', sum(w_d15) FROM stg._delivery_eval
    UNION ALL SELECT 'D16', 'WARN', sum(w_d16) FROM stg._delivery_eval
);

INSERT INTO stg._ier_dq
SELECT (SELECT etl_batch_id FROM stg._batch), '04_warehouse_data', rule_id, action,
       (SELECT count(*) FROM stg._warehouse_eval), failed
FROM (
    SELECT 'W1' AS rule_id, 'REJECT' AS action, sum(r_w1) AS failed FROM stg._warehouse_eval
    UNION ALL SELECT 'W2', 'REJECT', sum(r_w2a) FROM stg._warehouse_eval
    UNION ALL SELECT 'W3', 'REJECT', sum(r_w3) FROM stg._warehouse_eval
    UNION ALL SELECT 'W4', 'REJECT', sum(r_w4) FROM stg._warehouse_eval
    UNION ALL SELECT 'W5', 'REJECT', sum(r_w5) FROM stg._warehouse_eval
    UNION ALL SELECT 'W6', 'REJECT', sum(r_w6) FROM stg._warehouse_eval
    UNION ALL SELECT 'W7', 'REJECT', sum(r_w7) FROM stg._warehouse_eval
    UNION ALL SELECT 'W8', 'REJECT', sum(r_w8) FROM stg._warehouse_eval
    UNION ALL SELECT 'W9', 'REJECT', sum(r_w9) FROM stg._warehouse_eval
    UNION ALL SELECT 'W11', 'WARN', sum(w_w11) FROM stg._warehouse_eval
    UNION ALL SELECT 'W12', 'WARN', sum(w_w12) FROM stg._warehouse_eval
    UNION ALL SELECT 'W15', 'WARN', sum(w_w15) FROM stg._warehouse_eval
    UNION ALL SELECT 'W16', 'WARN', sum(w_w16) FROM stg._warehouse_eval
    UNION ALL SELECT 'W17', 'WARN', sum(w_w17) FROM stg._warehouse_eval
);

-- W10 (Opening = previous Closing) and W13 / W14 / W18 need a second pass,
-- because they compare a row with ANOTHER row or with another table.
INSERT INTO stg._ier_dq
WITH chained AS (
    SELECT warehouse_lot_id, snapshot_date, opening_qty,
           lag(closing_qty) OVER (PARTITION BY warehouse_lot_id
                                  ORDER BY snapshot_date) AS prev_closing
    FROM stg._clean_warehouse
)
SELECT (SELECT etl_batch_id FROM stg._batch), '04_warehouse_data', 'W10', 'WARN',
       count(*) FILTER (WHERE prev_closing IS NOT NULL),
       count(*) FILTER (WHERE prev_closing IS NOT NULL AND opening_qty <> prev_closing)
FROM chained;

-- W13 compares 04's BatchExpiryDate with 02's ExpiryDate. DimBatch is not built
-- until STEP 3g, so the lookup is the union of the batches already in the
-- dimension and the ones this run has just cleaned.
INSERT INTO stg._ier_dq
WITH batch_expiry AS (
    SELECT production_batch_id AS batch_id, expiry_date FROM stg._clean_mfg
    UNION
    SELECT "ProductionBatchID", "ExpiryDate" FROM ier."DimBatch"
    WHERE "BatchKey" <> -1
)
SELECT (SELECT etl_batch_id FROM stg._batch), '04_warehouse_data', 'W13', 'WARN',
       count(*), count(*) FILTER (WHERE b.expiry_date IS NOT NULL
                                    AND w.batch_expiry_date <> b.expiry_date)
FROM stg._clean_warehouse w
LEFT JOIN batch_expiry b ON b.batch_id = w.production_batch_id;

INSERT INTO stg._ier_dq
SELECT (SELECT etl_batch_id FROM stg._batch), '04_warehouse_data', 'W14', 'WARN',
       count(*), count(*) FILTER (WHERE n_expiry > 1)
FROM (SELECT warehouse_lot_id, count(DISTINCT batch_expiry_date) AS n_expiry
      FROM stg._clean_warehouse GROUP BY 1);

INSERT INTO stg._ier_dq
SELECT (SELECT etl_batch_id FROM stg._batch), '04_warehouse_data', 'W18', 'WARN',
       count(*), count(*) FILTER (WHERE n_cap > 1 OR max_received > min_cap)
FROM (SELECT warehouse_lot_id,
             count(DISTINCT allocated_bin_capacity) AS n_cap,
             min(allocated_bin_capacity) AS min_cap,
             max(received_qty) AS max_received
      FROM stg._clean_warehouse GROUP BY 1);


-- =====================================================================
-- Reconciliation: attempted = clean + rejected, per source
-- =====================================================================
INSERT INTO stg._ier_recon
SELECT 'ods.manufacturing', (SELECT count(*) FROM stg._mfg_eval),
       (SELECT count(*) FROM stg._ier_rejected WHERE source_table = 'ods.manufacturing'),
       (SELECT count(*) FROM stg._clean_mfg);
INSERT INTO stg._ier_recon
SELECT 'ods.manufacturer_delivery', (SELECT count(*) FROM stg._delivery_eval),
       (SELECT count(*) FROM stg._ier_rejected
        WHERE source_table = 'ods.manufacturer_delivery'),
       (SELECT count(*) FROM stg._clean_delivery);
INSERT INTO stg._ier_recon
SELECT 'ods.warehouse', (SELECT count(*) FROM stg._warehouse_eval),
       (SELECT count(*) FROM stg._ier_rejected WHERE source_table = 'ods.warehouse'),
       (SELECT count(*) FROM stg._clean_warehouse);
