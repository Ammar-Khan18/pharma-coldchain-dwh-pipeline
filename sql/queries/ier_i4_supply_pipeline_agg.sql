-- i4 "Replenishment pipeline by month"  —  OPTIMIZED
-- Reads ier.agg_supply_month. The manufacturing rows there carry
-- WarehouseKey = -1 because a released batch has no destination warehouse, so
-- summing any column over any slice is safe - nothing is repeated.
SELECT
    a."Year", a."Month",
    sum(a."BatchesReleased")                  AS batches_released,
    sum(a."ReleasedPacks")                    AS released_packs,
    sum(a."ShippedPacks")                     AS shipped_packs,
    sum(a."ReceivedPacks")                    AS received_packs,
    sum(a."Lines")                            AS shipment_lines,
    sum(a."OnTimeLines")                      AS on_time_lines,
    round(100.0 * sum(a."OnTimeLines") / nullif(sum(a."Lines"), 0), 2) AS on_time_pct,
    round(sum(a."FreightCostUSD"), 2)         AS freight_cost_usd
FROM ier.agg_supply_month a
GROUP BY 1, 2
ORDER BY 1, 2;
