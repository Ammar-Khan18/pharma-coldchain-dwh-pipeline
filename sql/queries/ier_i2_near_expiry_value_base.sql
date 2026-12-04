-- i2 "Packs and value within 30 / 60 / 90 days of expiry"  —  BASE (fact scan)
-- The same answer, computed from FactInventorySnapshot with the bucket CASE
-- re-evaluated row by row. Returns the same rows as the _agg variant.
SELECT
    w."WarehouseID",
    CASE WHEN f."DaysToExpiry" <= 0  THEN 'Expired'
         WHEN f."DaysToExpiry" <= 30 THEN '0-30 days'
         WHEN f."DaysToExpiry" <= 60 THEN '31-60 days'
         WHEN f."DaysToExpiry" <= 90 THEN '61-90 days'
         ELSE '>90 days' END               AS "ExpiryBucket",
    count(DISTINCT f."WarehouseLotID")     AS lot_count,
    sum(f."ClosingQuantityPacks")          AS packs,
    round(sum(f."ValueAtCostUSD"), 2)      AS value_at_cost_usd
FROM ier."FactInventorySnapshot" f
JOIN ier."DimWarehouse" w ON w."WarehouseKey" = f."WarehouseKey"
WHERE f."SnapshotDateKey" = (SELECT max("SnapshotDateKey") FROM ier."FactInventorySnapshot")
GROUP BY 1, 2
ORDER BY 1, 2;
