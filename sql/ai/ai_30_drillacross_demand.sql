-- =====================================================================
-- ai_30_drillacross_demand.sql — DEMAND, reduced to the shared grain.
-- File: sql/ai/ai_30_drillacross_demand.sql
--
-- Shared grain: DurableMedicineKey x WarehouseKey x DateKey.
--
-- Two sources, and they are not alike:
--   05 pharmacy sales  -- daily, and since M5 fix F1 it carries the warehouse
--                         that supplied the sale on 100 % of rows. A plain
--                         GROUP BY is all it needs.
--   06 hospital demand -- MONTHLY, with no warehouse column anywhere in the
--                         source. It is spread to days and allocated to
--                         warehouses, which is the one real modelling decision
--                         in this mart. It is spelled out below and enforced by
--                         test AI-T6.
--
-- THE ALLOCATION (decision taken at STOP 1, assumption stated in the report)
--   monthly ConsumedQty
--     -> daily:      divided evenly across the days of the month (even_days)
--     -> warehouse:  split by that warehouse's share of the medicine's pharmacy
--                    sales in the SAME month
--     -> fallback:   when the medicine had no pharmacy sales that month, split
--                    equally across the warehouses that held stock of it
--     -> last resort: when neither holds, it goes to WarehouseKey -1 so the
--                    packs are never silently dropped.
--   The allocated values sum back EXACTLY to 06's monthly totals per medicine.
--   The largest-remainder method is used, not plain rounding, so the rounding
--   residue is handed to the largest share rather than lost.
--
-- Rebuilt every run. Idempotent.
-- =====================================================================

-- --- 05: pharmacy sales, already at the grain --------------------------
CREATE OR REPLACE TABLE stg._ai_da_sales AS
SELECT v."DurableMedicineKey",
       v."WarehouseKey",
       v."DateKey",
       sum(v."QuantitySold")            AS "UnitsSoldPacks",
       sum(v."ReturnedQty")             AS "ReturnedPacks",
       sum(v."NetSales")                AS "NetSalesUSD",
       sum(v."GrossMargin")             AS "GrossMarginUSD",
       count(*)                         AS "SalesTransactions"
FROM ai.v_fact_pharmacy_sales v
WHERE v."DateKey" <> -1
GROUP BY 1, 2, 3;

-- --- 06: the month -> (day, warehouse) allocation ----------------------
-- Step 1: the monthly totals, per durable medicine.
CREATE OR REPLACE TABLE stg._ai_demand_month AS
SELECT v."DurableMedicineKey",
       d."Year", d."Month",
       sum(v."ConsumedQty")        AS consumed_month,
       sum(v."ForecastDemand")     AS forecast_month,
       sum(v."RequestedQty")       AS requested_month,
       sum(v."UnfulfilledDemand")  AS unfulfilled_month,
       sum(v."StockoutDays")       AS hospital_stockout_days
FROM ai.v_fact_hospital_demand v
JOIN ai."DimDate" d ON d."DateKey" = v."DateKey"
WHERE v."DateKey" <> -1
GROUP BY 1, 2, 3;

-- Step 2: each warehouse's share of that medicine-month's pharmacy sales.
CREATE OR REPLACE TABLE stg._ai_wh_share AS
WITH sales_month AS (
    SELECT s."DurableMedicineKey", d."Year", d."Month", s."WarehouseKey",
           sum(s."UnitsSoldPacks") AS units
    FROM stg._ai_da_sales s
    JOIN ai."DimDate" d ON d."DateKey" = s."DateKey"
    WHERE s."WarehouseKey" > 0
    GROUP BY 1, 2, 3, 4
),
tot AS (
    SELECT "DurableMedicineKey", "Year", "Month", sum(units) AS total
    FROM sales_month GROUP BY 1, 2, 3
)
SELECT sm."DurableMedicineKey", sm."Year", sm."Month", sm."WarehouseKey",
       sm.units::DOUBLE / nullif(t.total, 0) AS share,
       'pharmacy_sales_share' AS basis
FROM sales_month sm
JOIN tot t ON t."DurableMedicineKey" = sm."DurableMedicineKey"
          AND t."Year" = sm."Year" AND t."Month" = sm."Month"
WHERE t.total > 0;

-- Step 3: the fallback share -- equal across the warehouses that held stock of
-- that medicine in that month. Only used where step 2 produced nothing.
CREATE OR REPLACE TABLE stg._ai_wh_share_fallback AS
WITH stocking AS (
    SELECT DISTINCT v."DurableMedicineKey", d."Year", d."Month", v."WarehouseKey"
    FROM ai.v_fact_inventory_snapshot v
    JOIN ai."DimDate" d ON d."DateKey" = v."SnapshotDateKey"
    WHERE v."WarehouseKey" > 0 AND v."ClosingQuantityPacks" > 0
),
n AS (
    SELECT "DurableMedicineKey", "Year", "Month", count(*) AS nwh
    FROM stocking GROUP BY 1, 2, 3
)
SELECT s."DurableMedicineKey", s."Year", s."Month", s."WarehouseKey",
       1.0 / n.nwh AS share,
       'equal_across_stocking_warehouses' AS basis
FROM stocking s
JOIN n ON n."DurableMedicineKey" = s."DurableMedicineKey"
      AND n."Year" = s."Year" AND n."Month" = s."Month";

-- Step 4: one share set per medicine-month -- step 2 where it exists, step 3
-- otherwise, and a single -1 row where neither does, so nothing is dropped.
CREATE OR REPLACE TABLE stg._ai_wh_share_final AS
WITH have_primary AS (
    SELECT DISTINCT "DurableMedicineKey", "Year", "Month" FROM stg._ai_wh_share
),
have_fallback AS (
    SELECT DISTINCT "DurableMedicineKey", "Year", "Month" FROM stg._ai_wh_share_fallback
)
SELECT * FROM stg._ai_wh_share
UNION ALL
SELECT f.* FROM stg._ai_wh_share_fallback f
WHERE NOT EXISTS (SELECT 1 FROM have_primary p
                  WHERE p."DurableMedicineKey" = f."DurableMedicineKey"
                    AND p."Year" = f."Year" AND p."Month" = f."Month")
UNION ALL
SELECT m."DurableMedicineKey", m."Year", m."Month", -1, 1.0, 'unallocated'
FROM stg._ai_demand_month m
WHERE NOT EXISTS (SELECT 1 FROM have_primary p
                  WHERE p."DurableMedicineKey" = m."DurableMedicineKey"
                    AND p."Year" = m."Year" AND p."Month" = m."Month")
  AND NOT EXISTS (SELECT 1 FROM have_fallback q
                  WHERE q."DurableMedicineKey" = m."DurableMedicineKey"
                    AND q."Year" = m."Year" AND q."Month" = m."Month");

-- Step 5: allocate to (warehouse, day), preserving the monthly total exactly.
--
-- Largest remainder, in two passes: floor every share, then hand the whole
-- shortfall to the single largest cell of that medicine-month. Plain rounding
-- would leak packs and AI-T6 would -- correctly -- fail.
CREATE OR REPLACE TABLE stg._ai_da_demand AS
WITH days AS (
    SELECT "DateKey", "Year", "Month" FROM ai."DimDate" WHERE "DateKey" <> -1
),
dcount AS (
    SELECT "Year", "Month", count(*) AS n_days FROM days GROUP BY 1, 2
),
cells AS (
    SELECT m."DurableMedicineKey",
           s."WarehouseKey",
           d."DateKey",
           m.consumed_month,
           m.forecast_month,
           m.unfulfilled_month,
           s.share,
           s.basis,
           dc.n_days,
           m.consumed_month   * s.share / dc.n_days AS exact_consumed,
           m.forecast_month   * s.share / dc.n_days AS exact_forecast,
           m.unfulfilled_month * s.share / dc.n_days AS exact_unfulfilled
    FROM stg._ai_demand_month m
    JOIN stg._ai_wh_share_final s
      ON s."DurableMedicineKey" = m."DurableMedicineKey"
     AND s."Year" = m."Year" AND s."Month" = m."Month"
    JOIN days d ON d."Year" = m."Year" AND d."Month" = m."Month"
    JOIN dcount dc ON dc."Year" = m."Year" AND dc."Month" = m."Month"
),
floored AS (
    SELECT c.*,
           CAST(floor(c.exact_consumed) AS BIGINT)    AS floor_consumed,
           CAST(floor(c.exact_forecast) AS BIGINT)    AS floor_forecast,
           CAST(floor(c.exact_unfulfilled) AS BIGINT) AS floor_unfulfilled,
           row_number() OVER (
               PARTITION BY c."DurableMedicineKey", c."DateKey" // 100
               ORDER BY c.exact_consumed DESC, c."WarehouseKey", c."DateKey"
           ) AS rn_in_month
    FROM cells c
),
residue AS (
    SELECT "DurableMedicineKey", "DateKey" // 100 AS ym,
           max(consumed_month)    - sum(floor_consumed)    AS r_consumed,
           max(forecast_month)    - sum(floor_forecast)    AS r_forecast,
           max(unfulfilled_month) - sum(floor_unfulfilled) AS r_unfulfilled
    FROM floored GROUP BY 1, 2
)
SELECT f."DurableMedicineKey",
       f."WarehouseKey",
       f."DateKey",
       f.floor_consumed
         + CASE WHEN f.rn_in_month = 1 THEN COALESCE(r.r_consumed, 0) ELSE 0 END
         AS "HospitalConsumedPacks",
       f.floor_forecast
         + CASE WHEN f.rn_in_month = 1 THEN COALESCE(r.r_forecast, 0) ELSE 0 END
         AS "HospitalForecastPacks",
       f.floor_unfulfilled
         + CASE WHEN f.rn_in_month = 1 THEN COALESCE(r.r_unfulfilled, 0) ELSE 0 END
         AS "HospitalUnfulfilledPacks",
       f.basis AS "AllocationBasis"
FROM floored f
LEFT JOIN residue r ON r."DurableMedicineKey" = f."DurableMedicineKey"
                   AND r.ym = f."DateKey" // 100;
