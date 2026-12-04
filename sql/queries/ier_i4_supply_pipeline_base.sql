-- i4 "Replenishment pipeline by month"  —  BASE (two-fact scan)
-- The manufacturing and delivery sides are aggregated separately and then FULL
-- OUTER JOINed on the month, which is the only safe way to combine them at this
-- grain: a released batch has no destination warehouse, so joining the two
-- facts directly would repeat the released packs once per shipment line.
WITH mfg AS (
    SELECT d."Year", d."Month",
           count(*)                       AS batches_released,
           sum(f."ReleasedQuantityPacks") AS released_packs
    FROM ier."FactManufacturingBatch" f
    JOIN ier."DimDate" d ON d."DateKey" = f."BatchReleaseDateKey"
    WHERE f."BatchReleaseDateKey" <> -1
    GROUP BY 1, 2
),
dlv AS (
    SELECT d."Year", d."Month",
           sum(f."ShippedQuantityPacks")  AS shipped_packs,
           sum(f."ReceivedQuantityPacks") AS received_packs,
           count(*)                       AS shipment_lines,
           sum(f."OnTimeCount")           AS on_time_lines,
           sum(f."FreightCostUSD")        AS freight_cost_usd
    FROM ier."FactShipmentLine" f
    JOIN ier."DimDate" d ON d."DateKey" = f."DispatchDateKey"
    WHERE f."DispatchDateKey" <> -1
    GROUP BY 1, 2
)
SELECT
    coalesce(m."Year", v."Year")   AS "Year",
    coalesce(m."Month", v."Month") AS "Month",
    coalesce(m.batches_released, 0) AS batches_released,
    coalesce(m.released_packs, 0)   AS released_packs,
    coalesce(v.shipped_packs, 0)    AS shipped_packs,
    coalesce(v.received_packs, 0)   AS received_packs,
    coalesce(v.shipment_lines, 0)   AS shipment_lines,
    coalesce(v.on_time_lines, 0)    AS on_time_lines,
    round(100.0 * v.on_time_lines / nullif(v.shipment_lines, 0), 2) AS on_time_pct,
    round(coalesce(v.freight_cost_usd, 0), 2) AS freight_cost_usd
FROM mfg m
FULL OUTER JOIN dlv v ON v."Year" = m."Year" AND v."Month" = m."Month"
ORDER BY 1, 2;
