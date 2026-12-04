-- =====================================================================
-- ier_50_aggregates.sql  —  Phase 2 (IER) transform STEP 6: query layer
-- File: sql/ier/ier_50_aggregates.sql
--
-- (A) indexes on the four facts
-- (B) the four agg_ tables
-- (C) one appended data test (dense_agg_has_no_gaps) - test 22 of 25, which
--     could not run in ier_40 because the aggregate did not exist yet.
--
-- EVERY threshold used below comes from config/ier_thresholds.yaml, loaded
-- into DuckDB by the transform task before this file runs (decision D12):
--
--   stg._ier_thresholds      (key VARCHAR, num_value DOUBLE, txt_value VARCHAR)
--   stg._ier_expiry_buckets  (seq INTEGER, label VARCHAR, max_days INTEGER)
--
-- and the one threshold that depends on the data - computed_stockout_risk_days,
-- the median ActualLeadTimeDays over 03 - is computed by the same task and put
-- in the same table. There are no numbers typed into this file.
-- =====================================================================

-- ---------------------------------------------------------------------
-- (A) Indexes. DuckDB is a column store, so these matter far less than in
--     Postgres; they are here because the widget queries filter on exactly
--     these columns and the Phase-1 benchmark showed a measurable win on the
--     point lookups. They are created on the FACTS only: the aggregates are
--     small enough to scan.
-- ---------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS ix_ier_fis_date      ON ier."FactInventorySnapshot" ("SnapshotDateKey");
CREATE INDEX IF NOT EXISTS ix_ier_fis_warehouse ON ier."FactInventorySnapshot" ("WarehouseKey");
CREATE INDEX IF NOT EXISTS ix_ier_fis_medicine  ON ier."FactInventorySnapshot" ("MedicineKey");
CREATE INDEX IF NOT EXISTS ix_ier_fis_batch     ON ier."FactInventorySnapshot" ("BatchKey");
CREATE INDEX IF NOT EXISTS ix_ier_fis_lot       ON ier."FactInventorySnapshot" ("WarehouseLotID");
CREATE INDEX IF NOT EXISTS ix_ier_fsl_dispatch  ON ier."FactShipmentLine" ("DispatchDateKey");
CREATE INDEX IF NOT EXISTS ix_ier_fsl_warehouse ON ier."FactShipmentLine" ("WarehouseKey");
CREATE INDEX IF NOT EXISTS ix_ier_fsl_medicine  ON ier."FactShipmentLine" ("MedicineKey");
CREATE INDEX IF NOT EXISTS ix_ier_fmb_release   ON ier."FactManufacturingBatch" ("BatchReleaseDateKey");
CREATE INDEX IF NOT EXISTS ix_ier_fmb_medicine  ON ier."FactManufacturingBatch" ("MedicineKey");
CREATE INDEX IF NOT EXISTS ix_ier_fmb_plant     ON ier."FactManufacturingBatch" ("PlantKey");
CREATE INDEX IF NOT EXISTS ix_ier_fir_date      ON ier."FactInventoryReceipt" ("ReceiptDateKey");
CREATE INDEX IF NOT EXISTS ix_ier_fir_warehouse ON ier."FactInventoryReceipt" ("WarehouseKey");


-- =====================================================================
-- (B1) agg_wh_med_day  —  warehouse x medicine x day, DENSE
--
-- THE point of this aggregate, and the reason decision D10 exists.
-- FactInventorySnapshot is SPARSE: a lot has rows only while it is open. So a
-- warehouse x medicine combination that has run out has NO ROWS AT ALL on the
-- days it is stocked out, and "count the stockout days" cannot be answered
-- from the fact by any amount of filtering - the rows you want to count are
-- the ones that do not exist.
--
-- This aggregate makes them exist. It builds a dense date spine for every
-- warehouse x medicine pair that ever held stock, between that pair's OWN
-- first and last stock day (assumption O4 - the spine is not extended beyond
-- the pair's own life, which would invent stockouts before the product was
-- ever stocked there), LEFT JOINs the sparse fact onto it and fills the
-- missing days with zero.
--
-- The stock measures are SEMI-ADDITIVE: OnHandPacks may be summed across
-- warehouses and medicines but NEVER across SnapshotDateKey. DepletionPacks is
-- a flow and IS fully additive, including over time - which is exactly why the
-- trailing average is computed on it and not on the balances.
-- =====================================================================
CREATE OR REPLACE TABLE ier.agg_wh_med_day AS
WITH thr AS (
    SELECT
        max(num_value) FILTER (WHERE key = 'depletion.trailing_window_days')  AS trailing_days,
        max(num_value) FILTER (WHERE key = 'depletion.min_days_observed')     AS min_days,
        max(num_value) FILTER (WHERE key = 'cover.overstock_days')            AS overstock_days,
        max(num_value) FILTER (WHERE key = 'cover.stockout_on_hand_packs')    AS stockout_packs,
        max(num_value) FILTER (WHERE key = 'computed_stockout_risk_days')     AS risk_days
    FROM stg._ier_thresholds
),
-- the life of each warehouse x medicine pair, from the fact itself
pair_life AS (
    SELECT "WarehouseKey", "MedicineKey",
           min("SnapshotDateKey") AS first_key,
           max("SnapshotDateKey") AS last_key
    FROM ier."FactInventorySnapshot"
    WHERE "SnapshotDateKey" <> -1 AND "WarehouseKey" <> -1 AND "MedicineKey" <> -1
    GROUP BY 1, 2
),
-- the dense spine: every day of DimDate inside that pair's own life
spine AS (
    SELECT p."WarehouseKey", p."MedicineKey", d."DateKey" AS "SnapshotDateKey", d."FullDate"
    FROM pair_life p
    JOIN ier."DimDate" d
      ON d."DateKey" BETWEEN p.first_key AND p.last_key
),
-- the sparse fact, rolled up to the spine's grain
actual AS (
    SELECT "SnapshotDateKey", "WarehouseKey", "MedicineKey",
           sum("ClosingQuantityPacks")               AS on_hand,
           sum("AvailableQuantityPacks")             AS available,
           sum("OpeningQuantityPacks" - "ClosingQuantityPacks") AS depletion,
           count(DISTINCT "WarehouseLotID")          AS lots_in_stock,
           sum("ValueAtCostUSD")                     AS value_at_cost
    FROM ier."FactInventorySnapshot"
    WHERE "SnapshotDateKey" <> -1 AND "WarehouseKey" <> -1 AND "MedicineKey" <> -1
    GROUP BY 1, 2, 3
),
dense AS (
    SELECT s."SnapshotDateKey", s."WarehouseKey", s."MedicineKey", s."FullDate",
           coalesce(a.on_hand, 0)       AS on_hand_packs,
           coalesce(a.available, 0)     AS available_packs,
           coalesce(a.depletion, 0)     AS depletion_packs,
           coalesce(a.lots_in_stock, 0) AS lots_in_stock,
           coalesce(a.value_at_cost, 0) AS value_at_cost_usd
    FROM spine s
    LEFT JOIN actual a
           ON a."SnapshotDateKey" = s."SnapshotDateKey"
          AND a."WarehouseKey"    = s."WarehouseKey"
          AND a."MedicineKey"     = s."MedicineKey"
),
-- the trailing average, over the DENSE series: a stocked-out day is a real
-- zero-depletion day and must be in the denominator, which is the second
-- reason the spine has to exist.
--
-- This is written as a self-join on the dense series rather than as a RANGE
-- window frame on purpose: the window length comes from
-- config/ier_thresholds.yaml at run time, and a DuckDB frame boundary has to
-- be a literal. The join condition can read the configured value, so there is
-- still no number typed into this file. The dense series is one row per day,
-- so date_diff() over it counts days exactly.
rolled AS (
    SELECT d."SnapshotDateKey", d."WarehouseKey", d."MedicineKey", d."FullDate",
           d.on_hand_packs, d.available_packs, d.depletion_packs,
           d.lots_in_stock, d.value_at_cost_usd,
           avg(w.depletion_packs) AS avg_daily_depletion_30,
           count(*)               AS days_observed
    FROM dense d
    JOIN dense w
      ON w."WarehouseKey" = d."WarehouseKey"
     AND w."MedicineKey"  = d."MedicineKey"
     AND date_diff('day', w."FullDate", d."FullDate")
         BETWEEN 0 AND CAST((SELECT trailing_days FROM thr) AS INTEGER) - 1
    GROUP BY ALL
)
SELECT
    r."SnapshotDateKey", r."WarehouseKey", r."MedicineKey",
    r.on_hand_packs                                  AS "OnHandPacks",
    r.available_packs                                AS "AvailablePacks",
    r.depletion_packs                                AS "DepletionPacks",
    round(r.avg_daily_depletion_30, 3)               AS "AvgDailyDepletion30",
    -- cover is NULL, never a huge number, when it is undefined: nothing is
    -- moving, or there is not yet enough history to average over
    CASE WHEN r.days_observed < (SELECT min_days FROM thr) THEN NULL
         WHEN r.avg_daily_depletion_30 IS NULL
           OR r.avg_daily_depletion_30 <= 0 THEN NULL
         ELSE round(r.on_hand_packs / r.avg_daily_depletion_30, 2) END AS "DaysOfCover",
    r.lots_in_stock                                  AS "LotsInStock",
    r.value_at_cost_usd                              AS "ValueAtCostUSD",
    CASE WHEN r.on_hand_packs <= (SELECT stockout_packs FROM thr) THEN 'Y' ELSE 'N' END
                                                     AS "StockoutFlag",
    CASE
        WHEN r.on_hand_packs <= (SELECT stockout_packs FROM thr)      THEN 'Stockout'
        WHEN r.days_observed < (SELECT min_days FROM thr)             THEN 'Insufficient history'
        WHEN r.avg_daily_depletion_30 IS NULL
          OR r.avg_daily_depletion_30 <= 0                            THEN 'No movement'
        WHEN r.on_hand_packs / r.avg_daily_depletion_30
             < (SELECT risk_days FROM thr)                            THEN 'Stockout risk'
        WHEN r.on_hand_packs / r.avg_daily_depletion_30
             > (SELECT overstock_days FROM thr)                       THEN 'Overstock'
        ELSE 'Healthy' END                           AS "StockStatus",
    (SELECT etl_batch_id FROM stg._batch)            AS etl_batch_id
FROM rolled r
ORDER BY r."SnapshotDateKey", r."WarehouseKey", r."MedicineKey";

CREATE INDEX IF NOT EXISTS ix_ier_awmd_date ON ier.agg_wh_med_day ("SnapshotDateKey");
CREATE INDEX IF NOT EXISTS ix_ier_awmd_wh   ON ier.agg_wh_med_day ("WarehouseKey");


-- =====================================================================
-- (B2) agg_near_expiry  —  day x warehouse x medicine x expiry bucket
--
-- The write-off question (R5): how many packs, and how much money, are inside
-- 30 / 60 / 90 days of expiry. The bucket is already on the fact (ier_34 put it
-- there from the same config), so this is a pure roll-up: the point of the
-- aggregate is that the 112k-row fact does not have to be scanned and the CASE
-- does not have to be re-evaluated for every widget refresh.
--
-- Packs and value are SEMI-ADDITIVE in the same way as the snapshot: do not
-- sum a bucket across days. LotCount is NON-additive across any dimension -
-- the same lot appears on many days and in only one bucket per day.
-- =====================================================================
CREATE OR REPLACE TABLE ier.agg_near_expiry AS
SELECT
    f."SnapshotDateKey", f."WarehouseKey", f."MedicineKey",
    f."ExpiryBucket",
    count(DISTINCT f."WarehouseLotID")   AS "LotCount",
    sum(f."ClosingQuantityPacks")        AS "Packs",
    round(sum(f."ValueAtCostUSD"), 2)    AS "ValueAtCostUSD",
    (SELECT etl_batch_id FROM stg._batch) AS etl_batch_id
FROM ier."FactInventorySnapshot" f
WHERE f."SnapshotDateKey" <> -1
GROUP BY 1, 2, 3, 4
ORDER BY 1, 2, 3, 4;

CREATE INDEX IF NOT EXISTS ix_ier_ane_date ON ier.agg_near_expiry ("SnapshotDateKey");


-- =====================================================================
-- (B3) agg_fefo_wh_month  —  warehouse x month
--
-- The honest-comparison aggregate (decision D7). It publishes TWO compliance
-- percentages with TWO different denominators, side by side, and both
-- denominators as columns of their own so nobody can divide one numerator by
-- the other by accident:
--
--   SrcCompliancePct      = SrcCompliantDays / SrcTotalDays
--                           - the WMS's own FEFOComplianceFlag, over ALL
--                             lot-days, exactly as the source reports it
--   ComputedCompliancePct = (ApplicableDays - ComputedViolationDays)
--                           / ApplicableDays
--                           - our measure, over the APPLICABLE lot-days only:
--                             days when 2+ lots of that medicine were in that
--                             warehouse and a wrong choice was possible
--
-- The two numbers differ, and that difference is a finding, not a bug: the
-- source flag is set on every row including the ~70% of lot-days where FEFO
-- cannot be violated at all, which inflates it. The report states both.
-- =====================================================================
CREATE OR REPLACE TABLE ier.agg_fefo_wh_month AS
SELECT
    d."Year", d."Month", f."WarehouseKey",
    count(*)                                                        AS "SrcTotalDays",
    count(*) FILTER (WHERE j."FEFOComplianceFlag" = 'Y')            AS "SrcCompliantDays",
    round(100.0 * count(*) FILTER (WHERE j."FEFOComplianceFlag" = 'Y')
          / nullif(count(*), 0), 2)                                 AS "SrcCompliancePct",
    count(*) FILTER (WHERE f."FEFOApplicableFlag" = 'Y')            AS "ApplicableDays",
    count(*) FILTER (WHERE f."FEFOViolationFlag" = 'Y')             AS "ComputedViolationDays",
    round(100.0 * (count(*) FILTER (WHERE f."FEFOApplicableFlag" = 'Y')
                   - count(*) FILTER (WHERE f."FEFOViolationFlag" = 'Y'))
          / nullif(count(*) FILTER (WHERE f."FEFOApplicableFlag" = 'Y'), 0), 2)
                                                                    AS "ComputedCompliancePct",
    sum(f."FEFOViolationPacks")                                     AS "FEFOViolationPacks",
    (SELECT etl_batch_id FROM stg._batch)                           AS etl_batch_id
FROM ier."FactInventorySnapshot" f
JOIN ier."DimDate" d ON d."DateKey" = f."SnapshotDateKey"
JOIN ier."DimInventoryStatus" j ON j."InventoryStatusKey" = f."InventoryStatusKey"
WHERE f."WarehouseKey" <> -1
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3;


-- =====================================================================
-- (B4) agg_supply_month  —  month x medicine x plant x destination warehouse
--
-- The replenishment-pipeline question (R10-R12): batches released, packs
-- shipped, how much arrived on time, how long it took, what it cost.
--
-- GRAIN WARNING, and why this table has rows with WarehouseKey = -1.
-- The manufacturing side has NO destination warehouse: a batch is released at
-- a plant, and only the shipment lines that draw on it have a destination.
-- Joining the two sides on month x medicine x plant would repeat
-- BatchesReleased and ReleasedPacks once per destination warehouse, so
-- SUM(ReleasedPacks) would silently multiply. Instead the two sides are UNIONed
-- at their own grains:
--   * manufacturing rows carry WarehouseKey = -1 (the Unknown member, used
--     here in its exact meaning: this measure has no warehouse) and zeros in
--     the delivery measures;
--   * delivery rows carry the real WarehouseKey and zeros in the
--     manufacturing measures.
-- Every column can then be summed over any slice without double counting, and
-- a Power BI user who slices by warehouse simply sees no released packs -
-- which is the truth.
-- =====================================================================
CREATE OR REPLACE TABLE ier.agg_supply_month AS
WITH mfg AS (
    SELECT d."Year", d."Month", f."MedicineKey", f."PlantKey",
           -1                                   AS "WarehouseKey",
           count(*)                             AS "BatchesReleased",
           sum(f."ReleasedQuantityPacks")       AS "ReleasedPacks",
           0                                    AS "ShippedPacks",
           0                                    AS "ReceivedPacks",
           0                                    AS "Lines",
           0                                    AS "OnTimeLines",
           CAST(NULL AS DOUBLE)                 AS "OnTimePct",
           CAST(NULL AS DOUBLE)                 AS "AvgLeadTimeDays",
           CAST(NULL AS DOUBLE)                 AS "AvgDelayDays",
           CAST(0 AS DECIMAL(18,2))             AS "FreightCostUSD"
    FROM ier."FactManufacturingBatch" f
    JOIN ier."DimDate" d ON d."DateKey" = f."BatchReleaseDateKey"
    WHERE f."BatchReleaseDateKey" <> -1
    GROUP BY 1, 2, 3, 4
),
dlv AS (
    SELECT d."Year", d."Month", f."MedicineKey", f."PlantKey", f."WarehouseKey",
           0                                    AS "BatchesReleased",
           0                                    AS "ReleasedPacks",
           sum(f."ShippedQuantityPacks")        AS "ShippedPacks",
           sum(f."ReceivedQuantityPacks")       AS "ReceivedPacks",
           count(*)                             AS "Lines",
           sum(f."OnTimeCount")                 AS "OnTimeLines",
           round(100.0 * sum(f."OnTimeCount") / nullif(count(*), 0), 2) AS "OnTimePct",
           round(avg(f."ActualLeadTimeDays"), 2) AS "AvgLeadTimeDays",
           round(avg(f."DelayDays"), 2)          AS "AvgDelayDays",
           CAST(sum(f."FreightCostUSD") AS DECIMAL(18,2)) AS "FreightCostUSD"
    FROM ier."FactShipmentLine" f
    JOIN ier."DimDate" d ON d."DateKey" = f."DispatchDateKey"
    WHERE f."DispatchDateKey" <> -1
    GROUP BY 1, 2, 3, 4, 5
)
SELECT *, (SELECT etl_batch_id FROM stg._batch) AS etl_batch_id
FROM (SELECT * FROM mfg UNION ALL SELECT * FROM dlv)
ORDER BY "Year", "Month", "MedicineKey", "PlantKey", "WarehouseKey";


-- =====================================================================
-- (C) Test 22 of 25: the dense aggregate really is dense.
-- One row per warehouse x medicine x day between that pair's own first and
-- last stock day, with no missing day. If this fails, every stockout-day count
-- in the report is understated - so it is a test, not a comment.
-- =====================================================================
INSERT INTO stg._ier_test_results
SELECT 'dense_agg_has_no_gaps',
       (sum(expected_days) = sum(actual_days)),
       'expected_day_rows=' || sum(expected_days)
       || ' actual_day_rows=' || sum(actual_days)
       || ' pairs=' || count(*)
FROM (
    SELECT a."WarehouseKey", a."MedicineKey",
           date_diff('day', min(d."FullDate"), max(d."FullDate")) + 1 AS expected_days,
           count(*)                                                   AS actual_days
    FROM ier.agg_wh_med_day a
    JOIN ier."DimDate" d ON d."DateKey" = a."SnapshotDateKey"
    GROUP BY 1, 2
) g;
