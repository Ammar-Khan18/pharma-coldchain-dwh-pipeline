-- i1 "Stock cover and status by warehouse"  —  BASE (fact scan)
-- The honest "before" query: everything agg_wh_med_day pre-computes has to be
-- done here, on FactInventorySnapshot, every time the widget refreshes:
--   * build the DENSE warehouse x medicine x day spine (the fact is sparse, so
--     a stocked-out pair has no rows on the days that matter most);
--   * roll the sparse fact onto it;
--   * compute the trailing 30-day average depletion over the dense series;
--   * classify with the SAME thresholds (read from stg._ier_thresholds, so the
--     two variants cannot disagree about what "at risk" means).
-- This is why the aggregate exists; the benchmark measures exactly this gap.
WITH thr AS (
    SELECT
        max(num_value) FILTER (WHERE key = 'depletion.trailing_window_days') AS trailing_days,
        max(num_value) FILTER (WHERE key = 'depletion.min_days_observed')    AS min_days,
        max(num_value) FILTER (WHERE key = 'cover.overstock_days')           AS overstock_days,
        max(num_value) FILTER (WHERE key = 'cover.stockout_on_hand_packs')   AS stockout_packs,
        max(num_value) FILTER (WHERE key = 'computed_stockout_risk_days')    AS risk_days
    FROM stg._ier_thresholds
),
pair_life AS (
    SELECT "WarehouseKey", "MedicineKey",
           min("SnapshotDateKey") AS first_key, max("SnapshotDateKey") AS last_key
    FROM ier."FactInventorySnapshot"
    WHERE "SnapshotDateKey" <> -1 AND "WarehouseKey" <> -1 AND "MedicineKey" <> -1
    GROUP BY 1, 2
),
spine AS (
    SELECT p."WarehouseKey", p."MedicineKey", d."DateKey" AS "SnapshotDateKey", d."FullDate"
    FROM pair_life p
    JOIN ier."DimDate" d ON d."DateKey" BETWEEN p.first_key AND p.last_key
),
actual AS (
    SELECT "SnapshotDateKey", "WarehouseKey", "MedicineKey",
           sum("ClosingQuantityPacks") AS on_hand,
           sum("OpeningQuantityPacks" - "ClosingQuantityPacks") AS depletion,
           sum("ValueAtCostUSD") AS value_at_cost
    FROM ier."FactInventorySnapshot"
    WHERE "SnapshotDateKey" <> -1 AND "WarehouseKey" <> -1 AND "MedicineKey" <> -1
    GROUP BY 1, 2, 3
),
dense AS (
    SELECT s."SnapshotDateKey", s."WarehouseKey", s."MedicineKey", s."FullDate",
           coalesce(a.on_hand, 0) AS on_hand_packs,
           coalesce(a.depletion, 0) AS depletion_packs,
           coalesce(a.value_at_cost, 0) AS value_at_cost_usd
    FROM spine s
    LEFT JOIN actual a
           ON a."SnapshotDateKey" = s."SnapshotDateKey"
          AND a."WarehouseKey" = s."WarehouseKey"
          AND a."MedicineKey" = s."MedicineKey"
),
rolled AS (
    SELECT d."SnapshotDateKey", d."WarehouseKey", d."MedicineKey",
           d.on_hand_packs, d.value_at_cost_usd,
           avg(w.depletion_packs) AS avg_daily_depletion_30,
           count(*)               AS days_observed
    FROM dense d
    JOIN dense w
      ON w."WarehouseKey" = d."WarehouseKey"
     AND w."MedicineKey"  = d."MedicineKey"
     AND date_diff('day', w."FullDate", d."FullDate")
         BETWEEN 0 AND CAST((SELECT trailing_days FROM thr) AS INTEGER) - 1
    GROUP BY ALL
),
classified AS (
    SELECT r.*,
        CASE WHEN r.days_observed < (SELECT min_days FROM thr) THEN NULL
             WHEN r.avg_daily_depletion_30 IS NULL OR r.avg_daily_depletion_30 <= 0 THEN NULL
             ELSE round(r.on_hand_packs / r.avg_daily_depletion_30, 2) END AS days_of_cover,
        CASE
            WHEN r.on_hand_packs <= (SELECT stockout_packs FROM thr) THEN 'Stockout'
            WHEN r.days_observed < (SELECT min_days FROM thr)        THEN 'Insufficient history'
            WHEN r.avg_daily_depletion_30 IS NULL
              OR r.avg_daily_depletion_30 <= 0                       THEN 'No movement'
            WHEN r.on_hand_packs / r.avg_daily_depletion_30
                 < (SELECT risk_days FROM thr)                       THEN 'Stockout risk'
            WHEN r.on_hand_packs / r.avg_daily_depletion_30
                 > (SELECT overstock_days FROM thr)                  THEN 'Overstock'
            ELSE 'Healthy' END AS stock_status
    FROM rolled r
)
SELECT
    w."WarehouseID",
    c.stock_status                    AS "StockStatus",
    count(*)                          AS pairs,
    sum(c.on_hand_packs)              AS on_hand_packs,
    round(sum(c.value_at_cost_usd), 2) AS value_at_cost_usd,
    round(avg(c.days_of_cover), 2)    AS avg_days_of_cover
FROM classified c
JOIN ier."DimWarehouse" w ON w."WarehouseKey" = c."WarehouseKey"
WHERE c."SnapshotDateKey" = (SELECT max("SnapshotDateKey") FROM ier."FactInventorySnapshot")
GROUP BY 1, 2
ORDER BY 1, 2;
