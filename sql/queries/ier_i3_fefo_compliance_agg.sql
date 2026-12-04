-- i3 "FEFO compliance: the WMS flag vs our own measure"  —  OPTIMIZED
-- Reads ier.agg_fefo_wh_month. The two percentages keep their own denominators
-- (decision D7): the source flag over ALL lot-days, ours over APPLICABLE ones.
SELECT
    a."Year", a."Month", w."WarehouseID",
    a."SrcTotalDays", a."SrcCompliantDays", a."SrcCompliancePct",
    a."ApplicableDays", a."ComputedViolationDays", a."ComputedCompliancePct",
    a."FEFOViolationPacks"
FROM ier.agg_fefo_wh_month a
JOIN ier."DimWarehouse" w ON w."WarehouseKey" = a."WarehouseKey"
ORDER BY 1, 2, 3;
