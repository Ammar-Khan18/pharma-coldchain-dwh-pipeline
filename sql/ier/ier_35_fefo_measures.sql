-- =====================================================================
-- ier_35_fefo_measures.sql  —  Phase 2 STEP 4e
-- File: sql/ier/ier_35_fefo_measures.sql
--
-- A second pass over the snapshot rows this batch just loaded. Two jobs:
--
--   1. The four FEFO measures, which are LOT-vs-OTHER-LOTS comparisons and so
--      cannot be computed inside ier_34's row-at-a-time INSERT.
--   2. The accumulating snapshot: close FactShipmentLine's fourth milestone
--      (StockedDateKey / StockedFlag / DaysDispatchToStocked), which is only
--      knowable once a lot has appeared in the warehouse.
--
-- WHY WE COMPUTE OUR OWN FEFO MEASURE (decision D7).
-- 04 already carries FEFOComplianceFlag. We keep it UNCHANGED - it rides in
-- DimInventoryStatus, exactly as the WMS reported it - and we also compute an
-- independent measure, because the source flag is set on EVERY row, including
-- the ~70% of lot-days where FEFO cannot be violated at all: a day on which
-- only ONE lot of that medicine is in that warehouse has no "first expiry" to
-- choose wrongly. A compliance % whose denominator includes those days is
-- flattered by them. So:
--
--   FEFOApplicableFlag = 'Y'  <=>  LotsInStockSameWhMed >= 2
--   FEFOViolationFlag  = 'Y'   when this lot shipped packs on a day when
--                              another lot of the SAME medicine in the SAME
--                              warehouse, with an EARLIER expiry date, still
--                              had stock on hand
--   FEFOViolationPacks        = the packs that went out of the wrong lot
--
-- agg_fefo_wh_month publishes both numerators side by side with their own
-- denominators (source % over all days, computed % over APPLICABLE days only),
-- so the two are never silently compared on different bases. The report
-- explains the gap; it is a measurement difference, not a data error.
--
-- HOW STRICT OUR MEASURE IS, STATED PLAINLY. On the baseline the source flag
-- reports ~97% compliance and this measure reports ~45-54% on applicable days.
-- Two things cause that gap, and only the first is the source's doing:
--   1. the source's denominator includes the ~70-90% of lot-days on which FEFO
--      could not be violated at all, which flatters it;
--   2. our test is a STRICT day-level one: a lot is in violation if packs left
--      it on a day when ANY earlier-expiring lot of the same medicine still had
--      stock in that warehouse - even if that earlier lot was being picked the
--      same day. A warehouse that depletes two lots in parallel is therefore
--      counted as non-compliant on every such day, which a WMS that only checks
--      "was the earliest lot touched at all" would not flag.
-- Neither number is the "true" one. They answer different questions, and the
-- report states both with their denominators rather than picking a winner.
-- =====================================================================

-- ---------------------------------------------------------------------
-- Peer counts and violations for the rows loaded by THIS batch.
-- Peers are taken from the whole fact, not just this batch: a refresh loads
-- whole days, but scoping the peer set to the table is correct in either case.
-- A lot counts as "in stock" on a day if it held packs at either end of it
-- (opening or closing > 0) - a lot that empties during the day was still a
-- pickable alternative that morning.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE stg._ier_fefo AS
WITH in_stock AS (
    SELECT "InventorySnapshotID", "SnapshotDateKey", "WarehouseKey", "MedicineKey",
           "ExpiryDateKey", "WarehouseLotID", "OpeningQuantityPacks",
           "ClosingQuantityPacks", "ShippedQuantityPacks", "PickedQuantityPacks",
           etl_batch_id
    FROM ier."FactInventorySnapshot"
    WHERE ("OpeningQuantityPacks" > 0 OR "ClosingQuantityPacks" > 0)
      AND "WarehouseKey" <> -1 AND "MedicineKey" <> -1
),
peers AS (
    SELECT "SnapshotDateKey", "WarehouseKey", "MedicineKey",
           count(DISTINCT "WarehouseLotID")                       AS lots_in_stock,
           min(nullif("ExpiryDateKey", -1))                       AS earliest_expiry_key
    FROM in_stock
    GROUP BY 1, 2, 3
)
SELECT
    s."InventorySnapshotID",
    coalesce(p.lots_in_stock, 1)                                  AS lots_in_stock,
    CASE WHEN coalesce(p.lots_in_stock, 1) >= 2 THEN 'Y' ELSE 'N' END AS fefo_applicable_flag,
    -- a violation needs: FEFO applicable, packs actually went out of THIS lot,
    -- and a strictly-earlier-expiring lot of the same medicine was still there
    CASE WHEN coalesce(p.lots_in_stock, 1) >= 2
              AND s."ShippedQuantityPacks" > 0
              AND s."ExpiryDateKey" <> -1
              AND p.earliest_expiry_key < s."ExpiryDateKey"
         THEN 'Y' ELSE 'N' END                                    AS fefo_violation_flag,
    CASE WHEN coalesce(p.lots_in_stock, 1) >= 2
              AND s."ShippedQuantityPacks" > 0
              AND s."ExpiryDateKey" <> -1
              AND p.earliest_expiry_key < s."ExpiryDateKey"
         THEN s."ShippedQuantityPacks" ELSE 0 END                 AS fefo_violation_packs
FROM in_stock s
LEFT JOIN peers p
       ON p."SnapshotDateKey" = s."SnapshotDateKey"
      AND p."WarehouseKey"    = s."WarehouseKey"
      AND p."MedicineKey"     = s."MedicineKey"
WHERE s.etl_batch_id = (SELECT etl_batch_id FROM stg._batch);

UPDATE ier."FactInventorySnapshot" f
SET "LotsInStockSameWhMed" = x.lots_in_stock,
    "FEFOApplicableFlag"   = x.fefo_applicable_flag,
    "FEFOViolationFlag"    = x.fefo_violation_flag,
    "FEFOViolationPacks"   = x.fefo_violation_packs
FROM stg._ier_fefo x
WHERE f."InventorySnapshotID" = x."InventorySnapshotID";

-- Lot-days with NO stock at either end (a fully depleted tail day) keep
-- LotsInStockSameWhMed = 0 from ier_34 and FEFOApplicableFlag = 'N'. That is
-- consistent with the test (applicable <=> >= 2) and honest: nothing could be
-- picked out of an empty lot, so FEFO does not apply to that day.


-- ---------------------------------------------------------------------
-- The accumulating snapshot's FOURTH milestone.
-- A shipment line becomes "stocked" on the day its warehouse lot first shows
-- up in 04. Lines with no lot yet keep StockedFlag = 'N': that is the
-- in-transit tail at the end of history (assumption R9/A9), not an error, and
-- a later refresh closes them - which is exactly what an accumulating
-- snapshot is for, and the only fact in this mart that is UPDATEd in place.
-- ---------------------------------------------------------------------
-- DuckDB will not let an UPDATE ... FROM join another table and reference the
-- UPDATE target inside that join (it reports: Referenced table "f" not found),
-- so the milestone date is resolved into a staging table FIRST and the UPDATE
-- then joins a single, already-complete relation. The dispatch date is taken
-- from the key itself (DateKey is YYYYMMDD by construction), which avoids a
-- second join to DimDate inside the UPDATE entirely.
CREATE OR REPLACE TABLE stg._ier_stocked AS
SELECT s.shipment_id, s.line_no, s.stocked_date_key, sd."FullDate" AS stocked_date
FROM (
    SELECT "InboundShipmentID"         AS shipment_id,
           "InboundShipmentLineNumber" AS line_no,
           min("SnapshotDateKey")      AS stocked_date_key
    FROM ier."FactInventorySnapshot"
    WHERE "SnapshotDateKey" <> -1
    GROUP BY 1, 2
) s
JOIN ier."DimDate" sd ON sd."DateKey" = s.stocked_date_key;

UPDATE ier."FactShipmentLine" f
SET "StockedDateKey"        = x.stocked_date_key,
    "StockedFlag"           = 'Y',
    "DaysDispatchToStocked" =
        CASE WHEN f."DispatchDateKey" = -1 THEN NULL
             ELSE date_diff('day',
                      CAST(strptime(CAST(f."DispatchDateKey" AS VARCHAR), '%Y%m%d') AS DATE),
                      x.stocked_date) END
FROM stg._ier_stocked x
WHERE f."ShipmentID"         = x.shipment_id
  AND f."ShipmentLineNumber" = x.line_no
  AND f."StockedFlag"        = 'N';
