-- i2 "Packs and value within 30 / 60 / 90 days of expiry"  —  OPTIMIZED
-- Reads ier.agg_near_expiry: the bucketing is already done and the 112k-row
-- fact is not touched.
SELECT
    w."WarehouseID",
    a."ExpiryBucket",
    sum(a."LotCount")                 AS lot_count,
    sum(a."Packs")                    AS packs,
    round(sum(a."ValueAtCostUSD"), 2) AS value_at_cost_usd
FROM ier.agg_near_expiry a
JOIN ier."DimWarehouse" w ON w."WarehouseKey" = a."WarehouseKey"
WHERE a."SnapshotDateKey" = (SELECT max("SnapshotDateKey") FROM ier.agg_near_expiry)
GROUP BY 1, 2
ORDER BY 1, 2;
