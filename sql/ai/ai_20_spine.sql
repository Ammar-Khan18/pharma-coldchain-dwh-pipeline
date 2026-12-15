-- =====================================================================
-- ai_20_spine.sql — the DENSE spine of the 360 snapshot.
-- File: sql/ai/ai_20_spine.sql
--
-- THIS IS THE MOST IMPORTANT FILE IN THE MART, and the easiest to get wrong.
--
-- Build the 360 fact by starting from the facts and joining outwards and a
-- stockout disappears: a day on which a medicine has no stock AND no sales
-- produces no row anywhere, so the one thing the business most needs to see is
-- the one thing that is structurally invisible. That is exactly the blind spot
-- ier.agg_wh_med_day has -- Phase 0 measured 214,075 rows across 1,133 days and
-- 342 pairs, but only 104 rows on the latest day, every one of them a pair that
-- HOLDS stock.
--
-- So the spine is built FIRST, as the cross product
--     every day in the window  x  every ACTIVE durable medicine  x  every warehouse
-- and the eight drill-across aggregates are LEFT JOINed onto it with every
-- measure coalesced to 0.
--
-- "Active" is from config/ai_thresholds.yaml (spine.active_medicine_window_days,
-- answered at STOP 1): a medicine manufactured, shipped, stored or sold at least
-- once in the trailing 365 days. Without that filter the spine would carry
-- medicines discontinued years ago on every single day.
--
-- Rebuilt every run. Idempotent.
-- =====================================================================

-- The window: the days the inventory snapshot actually covers.
CREATE OR REPLACE TABLE stg._ai_window AS
SELECT (SELECT min_date_key FROM stg._ai_computed) AS min_date_key,
       (SELECT max_date_key FROM stg._ai_computed) AS max_date_key,
       (SELECT "FullDate" FROM ai."DimDate"
        WHERE "DateKey" = (SELECT max_date_key FROM stg._ai_computed)) AS as_of_date;

-- Active medicines: a transaction of ANY kind inside the trailing window.
CREATE OR REPLACE TABLE stg._ai_active_medicine AS
WITH w AS (
    SELECT as_of_date,
           as_of_date - CAST((SELECT active_medicine_window_days
                              FROM stg._ai_thresholds) AS INTEGER) AS from_date
    FROM stg._ai_window
),
touched AS (
    SELECT DISTINCT v."DurableMedicineKey"
    FROM ai.v_fact_pharmacy_sales v JOIN ai."DimDate" d ON d."DateKey" = v."DateKey"
    WHERE d."FullDate" BETWEEN (SELECT from_date FROM w) AND (SELECT as_of_date FROM w)
    UNION
    SELECT DISTINCT v."DurableMedicineKey"
    FROM ai.v_fact_inventory_snapshot v JOIN ai."DimDate" d ON d."DateKey" = v."SnapshotDateKey"
    WHERE d."FullDate" BETWEEN (SELECT from_date FROM w) AND (SELECT as_of_date FROM w)
    UNION
    SELECT DISTINCT v."DurableMedicineKey"
    FROM ai.v_fact_shipment_line v JOIN ai."DimDate" d ON d."DateKey" = v."DispatchDateKey"
    WHERE d."FullDate" BETWEEN (SELECT from_date FROM w) AND (SELECT as_of_date FROM w)
    UNION
    SELECT DISTINCT v."DurableMedicineKey"
    FROM ai.v_fact_manufacturing_batch v JOIN ai."DimDate" d ON d."DateKey" = v."BatchReleaseDateKey"
    WHERE d."FullDate" BETWEEN (SELECT from_date FROM w) AND (SELECT as_of_date FROM w)
)
SELECT "DurableMedicineKey" FROM touched WHERE "DurableMedicineKey" > 0;

-- The spine itself.
--
-- A note on size, because it is the one real cost of doing this properly:
-- days x active medicines x warehouses. With ~63 medicines, 6 warehouses and
-- the snapshot window, that is large but bounded, and it is the only way a
-- stockout has a row. The 360 fact is therefore the biggest table in `ai`;
-- ai_70_aggregates is what the dashboards read, not this.
CREATE OR REPLACE TABLE ai."Spine360" AS
SELECT d."DateKey",
       d."FullDate",
       m."DurableMedicineKey",
       w."WarehouseKey"
FROM ai."DimDate" d
CROSS JOIN stg._ai_active_medicine m
-- The -1 member IS in the spine, deliberately. Hospital demand (06) carries no
-- warehouse, and for a medicine-month with neither pharmacy sales nor stock
-- anywhere there is no defensible warehouse to allocate it to. Those packs go
-- to -1 ("not attributable to a warehouse") so they stay visible and countable
-- instead of vanishing in the join. 559,482 packs, 8.7 % of 06's consumption,
-- land there. Every warehouse-level report filters "WarehouseKey" > 0; the
-- national total does not.
CROSS JOIN (SELECT "WarehouseKey" FROM ai."DimWarehouse") w
WHERE d."DateKey" BETWEEN (SELECT min_date_key FROM stg._ai_window)
                      AND (SELECT max_date_key FROM stg._ai_window)
  AND d."DateKey" <> -1;
