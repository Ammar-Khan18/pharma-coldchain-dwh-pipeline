-- =====================================================================
-- ai_42_fact_batch_lifecycle.sql — fact 13, the accumulating snapshot.
-- File: sql/ai/ai_42_fact_batch_lifecycle.sql
--
-- Grain: one row per production batch (ier."DimBatch"."BatchKey").
-- Type:  ACCUMULATING SNAPSHOT -- the only fact in this mart whose rows are
--        updated rather than rebuilt.
--
-- This is the table that answers "where is this batch and what happened to it",
-- across all three marts at once: manufactured in 02, dispatched in 03,
-- received and held in 04, sold in 05, monitored in 07. Nothing else in the
-- warehouse can follow one physical batch end to end -- that is precisely the
-- integration the three separate marts cannot do.
--
-- WHY INSERT OR REPLACE AND NOT CREATE OR REPLACE TABLE. The grain is stable
-- (a batch is a batch) but the row is not: a batch released in June has -1 in
-- every milestone after release, and next month's run must fill those in
-- WITHOUT losing the row or duplicating it. INSERT OR REPLACE against the
-- primary key does exactly that and is safe on a retried task -- see M4
-- transform fix 4, where a retry re-inserted rows into a plain INSERT.
--
-- Idempotent: running it twice leaves the same rows with the same values.
-- =====================================================================

-- --- the milestone gathers, one CTE per source mart -------------------
CREATE OR REPLACE TABLE stg._ai_batch_milestones AS
WITH mfg AS (   -- 02 manufacturing
    SELECT f."BatchKey",
           any_value(f."ProductionBatchID")       AS "ProductionBatchID",
           any_value(f."ManufacturingOrderID")    AS "ManufacturingOrderID",
           any_value(f."MedicineKey")             AS "MedicineKey",
           any_value(f."PlantKey")                AS "PlantKey",
           min(nullif(f."OrderDateKey", -1))              AS "OrderDateKey",
           min(nullif(f."ActualCompletionDateKey", -1))   AS "ActualCompletionDateKey",
           min(nullif(f."BatchReleaseDateKey", -1))       AS "BatchReleaseDateKey",
           min(nullif(f."ExpiryDateKey", -1))             AS "ExpiryDateKey",
           sum(f."PlannedQuantityPacks")          AS "PlannedQuantityPacks",
           sum(f."ReleasedQuantityPacks")         AS "ReleasedQuantityPacks",
           sum(f."RejectedQuantityPacks")         AS "RejectedQuantityPacks",
           sum(f."TotalManufacturingCostUSD")     AS "TotalManufacturingCostUSD",
           any_value(f."CostPerReleasedPackUSD")  AS "CostPerReleasedPackUSD"
    FROM ier."FactManufacturingBatch" f
    WHERE f."BatchKey" <> -1
    GROUP BY 1
),
ship AS (       -- 03 delivery
    SELECT f."BatchKey",
           min(nullif(f."DispatchDateKey", -1))        AS "FirstDispatchDateKey",
           min(nullif(f."ActualDeliveryDateKey", -1))  AS "FirstDeliveryDateKey",
           min(nullif(f."StockedDateKey", -1))         AS "FirstStockedDateKey",
           sum(f."ShippedQuantityPacks")               AS "ShippedQuantityPacks",
           sum(f."ReceivedQuantityPacks")              AS "ReceivedQuantityPacks",
           -- the warehouse the batch actually reached; a batch split across
           -- warehouses keeps the first one that stocked it and the rest is
           -- visible in fact 11
           any_value(f."WarehouseKey" ORDER BY f."StockedDateKey")
                                                       AS "WarehouseKey",
           count(*)                                    AS "ShipmentLines",
           sum(f."OTIFCount")                          AS "OTIFLines"
    FROM ier."FactShipmentLine" f
    WHERE f."BatchKey" <> -1
    GROUP BY 1
),
rcpt AS (       -- 04 receipts
    SELECT f."BatchKey",
           min(nullif(f."ReceiptDateKey", -1)) AS "FirstReceiptDateKey"
    FROM ier."FactInventoryReceipt" f
    WHERE f."BatchKey" <> -1
    GROUP BY 1
),
snap AS (       -- 04 snapshot: where it is now
    SELECT f."BatchKey",
           min(f."SnapshotDateKey")  AS "FirstSnapshotDateKey",
           max(f."SnapshotDateKey")  AS "LastSnapshotDateKey",
           max(f."DaysToExpiry") FILTER (
               WHERE f."SnapshotDateKey" = (SELECT min("SnapshotDateKey")
                                            FROM ier."FactInventorySnapshot" s2
                                            WHERE s2."BatchKey" = f."BatchKey")
           ) AS "ShelfLifeRemainingAtStockDays"
    FROM ier."FactInventorySnapshot" f
    WHERE f."BatchKey" <> -1
    GROUP BY 1
),
snap_now AS (   -- the latest snapshot day only: the current position
    SELECT f."BatchKey",
           sum(f."ClosingQuantityPacks")    AS "CurrentOnHandPacks",
           sum(f."ExpiredQuantityPacks")    AS "ExpiredQuantityPacks",
           sum(f."QuarantineQuantityPacks") AS "QuarantineQuantityPacks"
    FROM ier."FactInventorySnapshot" f
    WHERE f."BatchKey" <> -1
      AND f."SnapshotDateKey" = (SELECT max_date_key FROM stg._ai_window)
    GROUP BY 1
),
sold AS (       -- 05 pharmacy sales, through conformance fix F1
    SELECT b."BatchKey",
           min(nullif(s."DateKey", -1)) AS "FirstSaleDateKey",
           max(nullif(s."DateKey", -1)) AS "LastSaleDateKey",
           sum(s."QuantitySold")        AS "SoldQuantityPacks"
    FROM sdi."FactPharmacySales" s
    JOIN ier."DimBatch" b ON b."ProductionBatchID" = s."ProductionBatchID"
    WHERE s."ProductionBatchID" IS NOT NULL AND b."BatchKey" <> -1
    GROUP BY 1
),
exc AS (        -- 07 cold chain. eet's "LotKey" IS ier's "BatchKey".
    SELECT f."LotKey" AS "BatchKey",
           count(*)                        AS "ExcursionCount",
           sum(f."DurationMinutes")        AS "ExcursionMinutes",
           sum(f."DegreeMinutes_Episode")  AS "ExcursionDegreeMinutes",
           min(nullif(f."EpisodeStartDateKey", -1)) AS "FirstExcursionDateKey",
           max(f."SeverityBand")           AS "WorstSeverityBandRaw",
           max(CASE f."SeverityBand" WHEN 'Critical' THEN 3 WHEN 'Major' THEN 2
                                     WHEN 'Minor' THEN 1 ELSE 0 END) AS sev_rank
    FROM eet."FactExcursion" f
    WHERE f."LotKey" <> -1
    GROUP BY 1
),
mon AS (
    SELECT f."LotKey" AS "BatchKey", count(DISTINCT f."DateKey") AS "MonitoredDays"
    FROM eet."FactLotMonitoring" f
    WHERE f."LotKey" <> -1
    GROUP BY 1
)
SELECT b."BatchKey",
       COALESCE(mfg."ProductionBatchID", b."ProductionBatchID") AS "ProductionBatchID",
       COALESCE(mfg."ManufacturingOrderID", b."ManufacturingOrderID") AS "ManufacturingOrderID",
       COALESCE(dmd."DurableMedicineKey", -1)  AS "DurableMedicineKey",
       COALESCE(mfg."MedicineKey", -1)         AS "MedicineKey",
       COALESCE(mfg."PlantKey", -1)            AS "PlantKey",
       COALESCE(ship."WarehouseKey", -1)       AS "WarehouseKey",
       COALESCE(mfg."OrderDateKey", -1)              AS "OrderDateKey",
       COALESCE(mfg."ActualCompletionDateKey", -1)   AS "ActualCompletionDateKey",
       COALESCE(mfg."BatchReleaseDateKey", -1)       AS "BatchReleaseDateKey",
       COALESCE(ship."FirstDispatchDateKey", -1)     AS "FirstDispatchDateKey",
       COALESCE(ship."FirstDeliveryDateKey", -1)     AS "FirstDeliveryDateKey",
       COALESCE(ship."FirstStockedDateKey", -1)      AS "FirstStockedDateKey",
       COALESCE(rcpt."FirstReceiptDateKey", -1)      AS "FirstReceiptDateKey",
       COALESCE(snap."FirstSnapshotDateKey", -1)     AS "FirstSnapshotDateKey",
       COALESCE(snap."LastSnapshotDateKey", -1)      AS "LastSnapshotDateKey",
       COALESCE(sold."FirstSaleDateKey", -1)         AS "FirstSaleDateKey",
       COALESCE(sold."LastSaleDateKey", -1)          AS "LastSaleDateKey",
       COALESCE(exc."FirstExcursionDateKey", -1)     AS "FirstExcursionDateKey",
       COALESCE(mfg."ExpiryDateKey", -1)             AS "ExpiryDateKey",
       COALESCE(mfg."PlannedQuantityPacks", 0)       AS "PlannedQuantityPacks",
       COALESCE(mfg."ReleasedQuantityPacks", b."ReleasedQuantityPacks", 0)
                                                     AS "ReleasedQuantityPacks",
       COALESCE(mfg."RejectedQuantityPacks", 0)      AS "RejectedQuantityPacks",
       COALESCE(ship."ShippedQuantityPacks", 0)      AS "ShippedQuantityPacks",
       COALESCE(ship."ReceivedQuantityPacks", 0)     AS "ReceivedQuantityPacks",
       COALESCE(sold."SoldQuantityPacks", 0)         AS "SoldQuantityPacks",
       COALESCE(snap_now."CurrentOnHandPacks", 0)    AS "CurrentOnHandPacks",
       COALESCE(snap_now."ExpiredQuantityPacks", 0)  AS "ExpiredQuantityPacks",
       COALESCE(snap_now."QuarantineQuantityPacks", 0) AS "QuarantineQuantityPacks",
       COALESCE(mfg."TotalManufacturingCostUSD", 0)  AS "TotalManufacturingCostUSD",
       COALESCE(mfg."CostPerReleasedPackUSD", b."CostPerReleasedPackUSD", 0)
                                                     AS "CostPerReleasedPackUSD",
       COALESCE(exc."ExcursionCount", 0)             AS "ExcursionCount",
       COALESCE(exc."ExcursionMinutes", 0)           AS "ExcursionMinutes",
       COALESCE(exc."ExcursionDegreeMinutes", 0)     AS "ExcursionDegreeMinutes",
       CASE COALESCE(exc.sev_rank, 0) WHEN 3 THEN 'Critical' WHEN 2 THEN 'Major'
            WHEN 1 THEN 'Minor' ELSE 'None' END      AS "WorstSeverityBand",
       COALESCE(mon."MonitoredDays", 0)              AS "MonitoredDays",
       snap."ShelfLifeRemainingAtStockDays",
       b."BatchStatus", b."QualityTestStatus"
FROM ier."DimBatch" b
LEFT JOIN mfg      ON mfg."BatchKey"  = b."BatchKey"
LEFT JOIN ship     ON ship."BatchKey" = b."BatchKey"
LEFT JOIN rcpt     ON rcpt."BatchKey" = b."BatchKey"
LEFT JOIN snap     ON snap."BatchKey" = b."BatchKey"
LEFT JOIN snap_now ON snap_now."BatchKey" = b."BatchKey"
LEFT JOIN sold     ON sold."BatchKey" = b."BatchKey"
LEFT JOIN exc      ON exc."BatchKey"  = b."BatchKey"
LEFT JOIN mon      ON mon."BatchKey"  = b."BatchKey"
LEFT JOIN ai."DimMedicineDurable" dmd ON dmd."MedicineID" = b."MedicineID"
WHERE b."BatchKey" <> -1;

-- --- the accumulating snapshot itself ---------------------------------
-- Lags are computed from DimDate, not by subtracting the YYYYMMDD integers:
-- 20260301 - 20260228 is 73, not 1.
INSERT OR REPLACE INTO ai."FactBatchLifecycle"
SELECT
    m."BatchKey", m."ProductionBatchID", m."ManufacturingOrderID",
    m."DurableMedicineKey", m."MedicineKey", m."PlantKey", m."WarehouseKey",
    m."OrderDateKey", m."ActualCompletionDateKey", m."BatchReleaseDateKey",
    m."FirstDispatchDateKey", m."FirstDeliveryDateKey", m."FirstStockedDateKey",
    m."FirstReceiptDateKey", m."FirstSnapshotDateKey", m."LastSnapshotDateKey",
    m."FirstSaleDateKey", m."LastSaleDateKey", m."FirstExcursionDateKey",
    m."ExpiryDateKey",
    datediff('day', d_ord."FullDate",  d_cmp."FullDate")::INTEGER AS "OrderToCompletionDays",
    datediff('day', d_cmp."FullDate",  d_rel."FullDate")::INTEGER AS "CompletionToReleaseDays",
    datediff('day', d_rel."FullDate",  d_dis."FullDate")::INTEGER AS "ReleaseToDispatchDays",
    datediff('day', d_dis."FullDate",  d_del."FullDate")::INTEGER AS "DispatchToDeliveryDays",
    datediff('day', d_del."FullDate",  d_stk."FullDate")::INTEGER AS "DeliveryToStockedDays",
    datediff('day', d_rel."FullDate",  d_sal."FullDate")::INTEGER AS "ReleaseToFirstSaleDays",
    m."ShelfLifeRemainingAtStockDays",
    m."PlannedQuantityPacks", m."ReleasedQuantityPacks", m."RejectedQuantityPacks",
    m."ShippedQuantityPacks", m."ReceivedQuantityPacks", m."SoldQuantityPacks",
    m."CurrentOnHandPacks", m."ExpiredQuantityPacks", m."QuarantineQuantityPacks",
    m."TotalManufacturingCostUSD", m."CostPerReleasedPackUSD",
    m."ExcursionCount", m."ExcursionMinutes", m."ExcursionDegreeMinutes",
    m."WorstSeverityBand", m."MonitoredDays",
    -- how far along the seven-milestone path this batch has got
    (CASE WHEN m."OrderDateKey"            > 0 THEN 1 ELSE 0 END
   + CASE WHEN m."ActualCompletionDateKey" > 0 THEN 1 ELSE 0 END
   + CASE WHEN m."BatchReleaseDateKey"     > 0 THEN 1 ELSE 0 END
   + CASE WHEN m."FirstDispatchDateKey"    > 0 THEN 1 ELSE 0 END
   + CASE WHEN m."FirstDeliveryDateKey"    > 0 THEN 1 ELSE 0 END
   + CASE WHEN m."FirstStockedDateKey"     > 0 THEN 1 ELSE 0 END
   + CASE WHEN m."FirstSaleDateKey"        > 0 THEN 1 ELSE 0 END)::INTEGER
        AS "MilestonesComplete",
    CASE
        WHEN m."ExpiryDateKey" > 0
             AND m."ExpiryDateKey" <= (SELECT max_date_key FROM stg._ai_window)
             THEN 'Expired'
        WHEN m."FirstSaleDateKey"     > 0 THEN 'Selling'
        WHEN m."FirstStockedDateKey"  > 0 THEN 'In stock'
        WHEN m."FirstDeliveryDateKey" > 0 THEN 'Delivered, not stocked'
        WHEN m."FirstDispatchDateKey" > 0 THEN 'In transit'
        WHEN m."BatchReleaseDateKey"  > 0 THEN 'Released'
        WHEN m."ActualCompletionDateKey" > 0 THEN 'Manufactured'
        WHEN m."OrderDateKey"         > 0 THEN 'Ordered'
        ELSE 'Unknown'
    END AS "LifecycleStage",
    CASE WHEN m."ExpiryDateKey" > 0
              AND m."ExpiryDateKey" <= (SELECT max_date_key FROM stg._ai_window)
         THEN 1 ELSE 0 END AS "IsExpiredFlag",
    CASE WHEN m."ReleasedQuantityPacks" > 0
              AND m."ShippedQuantityPacks" >= m."ReleasedQuantityPacks"
         THEN 1 ELSE 0 END AS "IsFullyShippedFlag",
    -- a batch that had a Major-or-worse excursion AND has already been sold to
    -- patients is the one a recall has to chase. ai_43 expands it to the
    -- pharmacies and the sale days.
    CASE WHEN m."WorstSeverityBand" IN ('Major', 'Critical')
              AND m."SoldQuantityPacks" > 0
         THEN 1 ELSE 0 END AS "RecallExposureFlag",
    m."BatchStatus", m."QualityTestStatus",
    now()::TIMESTAMP AS "last_refreshed_at"
FROM stg._ai_batch_milestones m
LEFT JOIN ai."DimDate" d_ord ON d_ord."DateKey" = m."OrderDateKey"
LEFT JOIN ai."DimDate" d_cmp ON d_cmp."DateKey" = m."ActualCompletionDateKey"
LEFT JOIN ai."DimDate" d_rel ON d_rel."DateKey" = m."BatchReleaseDateKey"
LEFT JOIN ai."DimDate" d_dis ON d_dis."DateKey" = m."FirstDispatchDateKey"
LEFT JOIN ai."DimDate" d_del ON d_del."DateKey" = m."FirstDeliveryDateKey"
LEFT JOIN ai."DimDate" d_stk ON d_stk."DateKey" = m."FirstStockedDateKey"
LEFT JOIN ai."DimDate" d_sal ON d_sal."DateKey" = m."FirstSaleDateKey";
