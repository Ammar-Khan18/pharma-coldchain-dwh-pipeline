-- i1 "Stock cover and status by warehouse"  —  OPTIMIZED (pre-aggregate)
-- Reads ier.agg_wh_med_day, which is already dense and already carries
-- DaysOfCover and StockStatus. One scan of a small table, no window function.
-- Returns exactly the same rows as ier_i1_stock_cover_status_base.sql.
SELECT
    w."WarehouseID",
    a."StockStatus",
    count(*)                        AS pairs,
    sum(a."OnHandPacks")            AS on_hand_packs,
    round(sum(a."ValueAtCostUSD"), 2) AS value_at_cost_usd,
    round(avg(a."DaysOfCover"), 2)  AS avg_days_of_cover
FROM ier.agg_wh_med_day a
JOIN ier."DimWarehouse" w ON w."WarehouseKey" = a."WarehouseKey"
WHERE a."SnapshotDateKey" = (SELECT max("SnapshotDateKey") FROM ier.agg_wh_med_day)
GROUP BY 1, 2
ORDER BY 1, 2;
