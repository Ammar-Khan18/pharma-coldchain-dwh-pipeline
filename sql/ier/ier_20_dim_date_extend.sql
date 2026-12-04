-- =====================================================================
-- ier_20_dim_date_extend.sql  —  Phase 2 STEP 3a: extend the CONFORMED DimDate
-- File: sql/ier/ier_20_dim_date_extend.sql
--
-- DimDate is owned by Phase 1 and SHARED. IER does not rebuild it - it only
-- INSERTS the days that are missing, because:
--   * DateKey is YYYYMMDD, a pure function of the date, so extending the range
--     can never re-key an existing row and no Phase-1 fact is affected;
--   * IER needs dates Phase 1 never saw: 02.ExpiryDate reaches 2029-01-05 and
--     04.BatchExpiryDate reaches 2028-12-12, while Phase 1 only ever built
--     DimDate out to the latest SALES date.
--
-- The upper bound is 31 December of the greatest year found in ANY loaded date
-- column of 02 / 03 / 04, EXPIRY DATES INCLUDED. That is the whole point: an
-- ExpiryDateKey with no DimDate row would silently become -1 and the expiry
-- analysis - the core of this mart - would be wrong.
--
-- ON CONFLICT DO NOTHING, so it is safe on every run and in any order.
-- =====================================================================
INSERT INTO sdi."DimDate"
WITH mx AS (
    SELECT max(x) AS maxd FROM (
        -- 02: every date column, including the two that reach furthest out
        SELECT max(TRY_CAST("ExpiryDate" AS DATE))           AS x FROM pg.ods.manufacturing
        UNION ALL SELECT max(TRY_CAST("OrderDate" AS DATE))        FROM pg.ods.manufacturing
        UNION ALL SELECT max(TRY_CAST("ActualCompletionDate" AS DATE)) FROM pg.ods.manufacturing
        UNION ALL SELECT max(TRY_CAST("BatchReleaseDate" AS DATE)) FROM pg.ods.manufacturing
        -- 03
        UNION ALL SELECT max(TRY_CAST("DispatchDate" AS DATE))     FROM pg.ods.manufacturer_delivery
        UNION ALL SELECT max(TRY_CAST("PromisedDeliveryDate" AS DATE)) FROM pg.ods.manufacturer_delivery
        UNION ALL SELECT max(TRY_CAST("ActualDeliveryDate" AS DATE))   FROM pg.ods.manufacturer_delivery
        -- 04
        UNION ALL SELECT max(TRY_CAST("SnapshotDate" AS DATE))     FROM pg.ods.warehouse
        UNION ALL SELECT max(TRY_CAST("BatchExpiryDate" AS DATE))  FROM pg.ods.warehouse
        -- never shrink: keep whatever Phase 1 already built
        UNION ALL SELECT max("FullDate") FROM sdi."DimDate"
    )
),
rng AS (
    SELECT DATE '2023-01-01' AS start_d,
           make_date(year(coalesce(maxd, current_date)), 12, 31) AS end_d
    FROM mx
)
SELECT CAST(strftime(g.d, '%Y%m%d') AS INTEGER),
       g.d::DATE,
       day(g.d),
       left(dayname(g.d), 3),
       month(g.d),
       left(monthname(g.d), 3),
       'Q' || quarter(g.d),
       year(g.d)
FROM rng, generate_series(rng.start_d, rng.end_d, INTERVAL 1 DAY) AS g(d)
ON CONFLICT DO NOTHING;
