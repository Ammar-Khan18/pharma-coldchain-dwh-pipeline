-- i3 "FEFO compliance: the WMS flag vs our own measure"  —  BASE (fact scan)
-- Both numerators recomputed from FactInventorySnapshot joined to the junk
-- dimension that carries the source flag. Same rows as the _agg variant.
SELECT
    d."Year", d."Month", w."WarehouseID",
    count(*)                                              AS "SrcTotalDays",
    count(*) FILTER (WHERE j."FEFOComplianceFlag" = 'Y')  AS "SrcCompliantDays",
    round(100.0 * count(*) FILTER (WHERE j."FEFOComplianceFlag" = 'Y')
          / nullif(count(*), 0), 2)                       AS "SrcCompliancePct",
    count(*) FILTER (WHERE f."FEFOApplicableFlag" = 'Y')  AS "ApplicableDays",
    count(*) FILTER (WHERE f."FEFOViolationFlag" = 'Y')   AS "ComputedViolationDays",
    round(100.0 * (count(*) FILTER (WHERE f."FEFOApplicableFlag" = 'Y')
                   - count(*) FILTER (WHERE f."FEFOViolationFlag" = 'Y'))
          / nullif(count(*) FILTER (WHERE f."FEFOApplicableFlag" = 'Y'), 0), 2)
                                                          AS "ComputedCompliancePct",
    sum(f."FEFOViolationPacks")                           AS "FEFOViolationPacks"
FROM ier."FactInventorySnapshot" f
JOIN ier."DimDate" d ON d."DateKey" = f."SnapshotDateKey"
JOIN ier."DimInventoryStatus" j ON j."InventoryStatusKey" = f."InventoryStatusKey"
JOIN ier."DimWarehouse" w ON w."WarehouseKey" = f."WarehouseKey"
WHERE f."WarehouseKey" <> -1
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3;
