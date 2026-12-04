-- =====================================================================
-- ier_40_tests.sql  —  Phase 2 (IER) transform STEP 5: data tests (DuckDB)
-- File: sql/ier/ier_40_tests.sql
--
-- Builds stg._ier_test_results (test_name, passed, detail), the same contract
-- as Phase 1's stg._test_results, so the Airflow task that reads it is the same
-- shape: if any row has passed = false the task fails and the run fails.
--
-- 22 of the 25 tests in the model run here. The other three cannot:
--   * dense_agg_has_no_gaps  - agg_wh_med_day does not exist until STEP 6,
--                              so ier_50_aggregates.sql appends that row.
--   * ier_equals_mart_ier    - needs the Postgres copy, so the publish task
--                              appends that row after it has published.
--   * sdi_regression_19_tests- needs Phase 1's own test run, so the
--                              regression task appends that row.
-- The DAG therefore gates TWICE: once here (fail fast, before anything is
-- published) and once at the end over the complete 25-row table.
--
-- Every test is written as (name, boolean, human-readable detail) so a failure
-- tells you the numbers, not just that it failed - that is what made the
-- Milestone-2 debugging possible.
--
-- A note on the three "identity" tests for source flags (near expiry, stockout,
-- inventory status): profiling proved the obvious equalities are NOT identities
-- in this source (10 rows are in the near-expiry window but flagged 'N'; 290
-- rows sit at zero stock but are flagged 'N'). The tests therefore assert the
-- one-way IMPLICATION that is actually true, and the discovery doc's claim of
-- equality is recorded as a correction. Asserting the stronger version would
-- mean "fixing" the warehouse's data to match a wrong assumption.
-- =====================================================================
CREATE OR REPLACE TABLE stg._ier_test_results AS
SELECT * FROM (

    -- =================================================================
    -- 1-4  Primary keys are unique on every fact
    -- =================================================================
    SELECT 'pk_unique_fact_manufacturing_batch' AS test_name,
           (count(*) = count(DISTINCT "ManufacturingOrderID")) AS passed,
           'rows=' || count(*) || ' distinct=' || count(DISTINCT "ManufacturingOrderID") AS detail
    FROM ier."FactManufacturingBatch"

    UNION ALL
    SELECT 'pk_unique_fact_shipment_line',
           (count(*) = count(DISTINCT "ShipmentID" || '#' || CAST("ShipmentLineNumber" AS VARCHAR))),
           'rows=' || count(*) || ' distinct='
           || count(DISTINCT "ShipmentID" || '#' || CAST("ShipmentLineNumber" AS VARCHAR))
    FROM ier."FactShipmentLine"

    UNION ALL
    SELECT 'pk_unique_fact_inventory_receipt',
           (count(*) = count(DISTINCT "WarehouseLotID")),
           'rows=' || count(*) || ' distinct=' || count(DISTINCT "WarehouseLotID")
    FROM ier."FactInventoryReceipt"

    UNION ALL
    SELECT 'pk_unique_fact_inventory_snapshot',
           (count(*) = count(DISTINCT "InventorySnapshotID")),
           'rows=' || count(*) || ' distinct=' || count(DISTINCT "InventorySnapshotID")
    FROM ier."FactInventorySnapshot"

    -- =================================================================
    -- 5-6  The two stock identities, on the FACT (not on staging): the
    --      balance equation and the three-way split of closing stock.
    --      Receipts live on their own fact, so the received packs come
    --      back in from FactInventoryReceipt by WarehouseLotID.
    -- =================================================================
    UNION ALL
    SELECT 'identity_closing_balance',
           (count(*) = 0),
           'rows_violating=' || count(*)
    FROM ier."FactInventorySnapshot" f
    LEFT JOIN ier."FactInventoryReceipt" r
           ON r."WarehouseLotID" = f."WarehouseLotID"
          AND r."ReceiptDateKey" = f."SnapshotDateKey"
    WHERE f."ClosingQuantityPacks" <> f."OpeningQuantityPacks"
                                    + coalesce(r."ReceivedQuantityPacks", 0)
                                    + f."TransferInQuantityPacks"
                                    + f."AdjustmentQuantityPacks"
                                    - f."ShippedQuantityPacks"
                                    - f."TransferOutQuantityPacks"
                                    - f."DamagedQuantityPacks"
                                    - f."ExpiredQuantityPacks"

    UNION ALL
    SELECT 'identity_available_reserved_quarantine',
           (count(*) = 0),
           'rows_violating=' || count(*)
    FROM ier."FactInventorySnapshot"
    WHERE "AvailableQuantityPacks" + "ReservedQuantityPacks" + "QuarantineQuantityPacks"
          <> "ClosingQuantityPacks"

    -- =================================================================
    -- 7  DaysToExpiry really is the gap between the two date roles.
    --    This is the test that proves the role-playing DimDate join works
    --    and that the extension of DimDate out to 2029 was necessary.
    -- =================================================================
    UNION ALL
    SELECT 'identity_days_to_expiry',
           (count(*) = 0),
           'rows_violating=' || count(*)
    FROM ier."FactInventorySnapshot" f
    JOIN ier."DimDate" sd ON sd."DateKey" = f."SnapshotDateKey"
    JOIN ier."DimDate" ed ON ed."DateKey" = f."ExpiryDateKey"
    WHERE f."DaysToExpiry" <> date_diff('day', sd."FullDate", ed."FullDate")

    -- =================================================================
    -- 8  Opening(day) = Closing(previous day) WITHIN a lot.
    --    "Comparable pair" matters: the snapshot is SPARSE, so only
    --    CONSECUTIVE calendar days may be compared. A lot that is absent
    --    for a day has no previous closing to carry forward.
    -- =================================================================
    UNION ALL
    SELECT 'identity_opening_equals_prev_closing',
           (sum(bad) = 0),
           'comparable_pairs=' || sum(cmp) || ' violating=' || sum(bad)
    FROM (
        SELECT CASE WHEN date_diff('day', prev_date, this_date) = 1 THEN 1 ELSE 0 END AS cmp,
               CASE WHEN date_diff('day', prev_date, this_date) = 1
                         AND opening <> prev_closing THEN 1 ELSE 0 END AS bad
        FROM (
            SELECT d."FullDate" AS this_date,
                   f."OpeningQuantityPacks" AS opening,
                   lag(d."FullDate") OVER w AS prev_date,
                   lag(f."ClosingQuantityPacks") OVER w AS prev_closing
            FROM ier."FactInventorySnapshot" f
            JOIN ier."DimDate" d ON d."DateKey" = f."SnapshotDateKey"
            WINDOW w AS (PARTITION BY f."WarehouseLotID" ORDER BY d."FullDate")
        ) s
        WHERE prev_date IS NOT NULL
    ) t

    -- =================================================================
    -- 9-11  The source flags, as IMPLICATIONS (see the header note)
    -- =================================================================
    UNION ALL
    SELECT 'identity_near_expiry_flag',
           (count(*) = 0),
           'flagged_Y_outside_1..180=' || count(*)
    FROM ier."FactInventorySnapshot" f
    JOIN ier."DimInventoryStatus" j ON j."InventoryStatusKey" = f."InventoryStatusKey"
    WHERE j."NearExpiryFlag" = 'Y'
      AND NOT (f."DaysToExpiry" BETWEEN 1 AND 180)

    UNION ALL
    SELECT 'identity_stockout_flag',
           (count(*) = 0),
           'flagged_Y_with_stock=' || count(*)
    FROM ier."FactInventorySnapshot" f
    JOIN ier."DimInventoryStatus" j ON j."InventoryStatusKey" = f."InventoryStatusKey"
    WHERE j."StockoutFlag" = 'Y'
      AND NOT (f."AvailableQuantityPacks" = 0 AND f."ClosingQuantityPacks" = 0)

    UNION ALL
    SELECT 'identity_inventory_status',
           (count(*) = 0),
           'rows_not_matching_precedence=' || count(*)
    FROM ier."FactInventorySnapshot" f
    JOIN ier."DimInventoryStatus" j ON j."InventoryStatusKey" = f."InventoryStatusKey"
    WHERE j."InventoryStatus" <> CASE
            WHEN f."QuarantineQuantityPacks" > 0 THEN 'Quarantined'
            WHEN f."ClosingQuantityPacks" = 0 AND f."DaysToExpiry" <= 0 THEN 'Expired'
            WHEN f."ClosingQuantityPacks" = 0 THEN 'Depleted'
            WHEN f."DaysToExpiry" BETWEEN 1 AND 180 THEN 'Near expiry'
            ELSE 'Available' END

    -- =================================================================
    -- 12-13  Money adds up. Both are stated to the cent, because both are
    --        DECIMAL in the source and in the fact - no float tolerance.
    -- =================================================================
    UNION ALL
    SELECT 'identity_total_manufacturing_cost',
           (count(*) = 0),
           'rows_violating=' || count(*)
    FROM ier."FactManufacturingBatch"
    WHERE round("TotalManufacturingCostUSD", 2)
          <> round("LaborCostUSD" + "MaterialCostUSD" + "OverheadCostUSD", 2)

    UNION ALL
    SELECT 'identity_freight_cost_per_pack',
           (count(*) = 0),
           'rows_violating=' || count(*)
    FROM ier."FactShipmentLine"
    WHERE "ShippedQuantityPacks" > 0
      -- the source rounds the per-pack rate to the cent, so the product can
      -- only be checked to within half a cent per pack
      AND abs("FreightCostPerPackUSD" * "ShippedQuantityPacks" - "FreightCostUSD")
          > 0.005 * "ShippedQuantityPacks"

    -- =================================================================
    -- 14  Conformance: < 1% Unknown (-1) members on every FK of every fact.
    --     A high number here means a dimension did not load, which is the
    --     failure mode that silently destroys a star schema.
    -- =================================================================
    UNION ALL
    SELECT 'pct_minus1_keys_under_1pct',
           (max(pct) < 1.0),
           'worst=' || coalesce(max_by(label, pct), 'none')
           || ' at ' || coalesce(CAST(round(max(pct), 3) AS VARCHAR), '0') || '%'
    FROM (
        SELECT 'FactManufacturingBatch.MedicineKey' AS label,
               100.0 * count(*) FILTER (WHERE "MedicineKey" = -1) / nullif(count(*), 0) AS pct
        FROM ier."FactManufacturingBatch"
        UNION ALL SELECT 'FactManufacturingBatch.PlantKey',
               100.0 * count(*) FILTER (WHERE "PlantKey" = -1) / nullif(count(*), 0)
        FROM ier."FactManufacturingBatch"
        UNION ALL SELECT 'FactManufacturingBatch.BatchKey',
               100.0 * count(*) FILTER (WHERE "BatchKey" = -1) / nullif(count(*), 0)
        FROM ier."FactManufacturingBatch"
        UNION ALL SELECT 'FactManufacturingBatch.MfgStatusKey',
               100.0 * count(*) FILTER (WHERE "MfgStatusKey" = -1) / nullif(count(*), 0)
        FROM ier."FactManufacturingBatch"
        UNION ALL SELECT 'FactShipmentLine.MedicineKey',
               100.0 * count(*) FILTER (WHERE "MedicineKey" = -1) / nullif(count(*), 0)
        FROM ier."FactShipmentLine"
        UNION ALL SELECT 'FactShipmentLine.WarehouseKey',
               100.0 * count(*) FILTER (WHERE "WarehouseKey" = -1) / nullif(count(*), 0)
        FROM ier."FactShipmentLine"
        UNION ALL SELECT 'FactShipmentLine.CarrierKey',
               100.0 * count(*) FILTER (WHERE "CarrierKey" = -1) / nullif(count(*), 0)
        FROM ier."FactShipmentLine"
        UNION ALL SELECT 'FactShipmentLine.BatchKey',
               100.0 * count(*) FILTER (WHERE "BatchKey" = -1) / nullif(count(*), 0)
        FROM ier."FactShipmentLine"
        UNION ALL SELECT 'FactShipmentLine.DeliveryStatusKey',
               100.0 * count(*) FILTER (WHERE "DeliveryStatusKey" = -1) / nullif(count(*), 0)
        FROM ier."FactShipmentLine"
        UNION ALL SELECT 'FactInventoryReceipt.WarehouseKey',
               100.0 * count(*) FILTER (WHERE "WarehouseKey" = -1) / nullif(count(*), 0)
        FROM ier."FactInventoryReceipt"
        UNION ALL SELECT 'FactInventoryReceipt.StorageZoneKey',
               100.0 * count(*) FILTER (WHERE "StorageZoneKey" = -1) / nullif(count(*), 0)
        FROM ier."FactInventoryReceipt"
        UNION ALL SELECT 'FactInventorySnapshot.MedicineKey',
               100.0 * count(*) FILTER (WHERE "MedicineKey" = -1) / nullif(count(*), 0)
        FROM ier."FactInventorySnapshot"
        UNION ALL SELECT 'FactInventorySnapshot.WarehouseKey',
               100.0 * count(*) FILTER (WHERE "WarehouseKey" = -1) / nullif(count(*), 0)
        FROM ier."FactInventorySnapshot"
        UNION ALL SELECT 'FactInventorySnapshot.StorageZoneKey',
               100.0 * count(*) FILTER (WHERE "StorageZoneKey" = -1) / nullif(count(*), 0)
        FROM ier."FactInventorySnapshot"
        UNION ALL SELECT 'FactInventorySnapshot.BatchKey',
               100.0 * count(*) FILTER (WHERE "BatchKey" = -1) / nullif(count(*), 0)
        FROM ier."FactInventorySnapshot"
        UNION ALL SELECT 'FactInventorySnapshot.InventoryStatusKey',
               100.0 * count(*) FILTER (WHERE "InventoryStatusKey" = -1) / nullif(count(*), 0)
        FROM ier."FactInventorySnapshot"
    ) k

    -- =================================================================
    -- 15  Every date-role key resolves in DimDate. StockedDateKey is
    --     excluded where it is still -1: that is the open milestone of the
    --     accumulating snapshot, not a broken key.
    -- =================================================================
    UNION ALL
    SELECT 'datekey_in_dimdate',
           (sum(missing) = 0),
           'missing_keys=' || sum(missing) || ' (13 date-role columns checked)'
    FROM (
        SELECT count(*) FILTER (WHERE NOT EXISTS (
                   SELECT 1 FROM ier."DimDate" d WHERE d."DateKey" = x.k)) AS missing
        FROM (
            SELECT "OrderDateKey" AS k FROM ier."FactManufacturingBatch"
            UNION SELECT "PlannedCompletionDateKey" FROM ier."FactManufacturingBatch"
            UNION SELECT "ActualCompletionDateKey" FROM ier."FactManufacturingBatch"
            UNION SELECT "BatchReleaseDateKey" FROM ier."FactManufacturingBatch"
            UNION SELECT "ExpiryDateKey" FROM ier."FactManufacturingBatch"
            UNION SELECT "DispatchDateKey" FROM ier."FactShipmentLine"
            UNION SELECT "PromisedDeliveryDateKey" FROM ier."FactShipmentLine"
            UNION SELECT "ActualDeliveryDateKey" FROM ier."FactShipmentLine"
            UNION SELECT "StockedDateKey" FROM ier."FactShipmentLine"
            UNION SELECT "ReceiptDateKey" FROM ier."FactInventoryReceipt"
            UNION SELECT "ExpiryDateKey" FROM ier."FactInventoryReceipt"
            UNION SELECT "SnapshotDateKey" FROM ier."FactInventorySnapshot"
            UNION SELECT "ExpiryDateKey" FROM ier."FactInventorySnapshot"
        ) x
    ) m

    -- =================================================================
    -- 16  The point-in-time SCD2 join is UNAMBIGUOUS: no clean row can
    --     match two versions of the same medicine (D11 - DimMedicine is
    --     reused exactly as Phase 1 built it, so this is the test that
    --     protects the reuse).
    -- =================================================================
    UNION ALL
    SELECT 'single_medicine_version_per_fact_row',
           ((SELECT count(*) FROM (
                SELECT c.inventory_snapshot_id
                FROM stg._clean_warehouse c
                JOIN sdi."DimMedicine" m
                  ON m."MedicineID" = c.medicine_id
                 AND c.snapshot_date BETWEEN m."EffectiveFrom" AND m."EffectiveTo"
                 AND m."MedicineKey" <> -1
                GROUP BY 1 HAVING count(*) > 1)) = 0),
           'multi_match_rows=' || (SELECT count(*) FROM (
                SELECT c.inventory_snapshot_id
                FROM stg._clean_warehouse c
                JOIN sdi."DimMedicine" m
                  ON m."MedicineID" = c.medicine_id
                 AND c.snapshot_date BETWEEN m."EffectiveFrom" AND m."EffectiveTo"
                 AND m."MedicineKey" <> -1
                GROUP BY 1 HAVING count(*) > 1))

    -- =================================================================
    -- 17-19  Reconciliation: attempted - rejected = loaded, per source.
    --        This is the test that catches a silently dropped row, which
    --        is worse than a rejected one because nothing logs it.
    -- =================================================================
    UNION ALL
    SELECT 'reconcile_rows_mfg',
           (attempted_new - rejected_cnt = clean_cnt
            AND clean_cnt = (SELECT count(*) FROM ier."FactManufacturingBatch" f
                             WHERE f.etl_batch_id = (SELECT etl_batch_id FROM stg._batch))),
           'attempted=' || attempted_new || ' rejected=' || rejected_cnt
           || ' clean=' || clean_cnt || ' in_fact='
           || (SELECT count(*) FROM ier."FactManufacturingBatch" f
               WHERE f.etl_batch_id = (SELECT etl_batch_id FROM stg._batch))
    FROM stg._ier_recon WHERE source_table = 'ods.manufacturing'

    UNION ALL
    SELECT 'reconcile_rows_delivery',
           (attempted_new - rejected_cnt = clean_cnt
            AND clean_cnt = (SELECT count(*) FROM ier."FactShipmentLine" f
                             WHERE f.etl_batch_id = (SELECT etl_batch_id FROM stg._batch))),
           'attempted=' || attempted_new || ' rejected=' || rejected_cnt
           || ' clean=' || clean_cnt || ' in_fact='
           || (SELECT count(*) FROM ier."FactShipmentLine" f
               WHERE f.etl_batch_id = (SELECT etl_batch_id FROM stg._batch))
    FROM stg._ier_recon WHERE source_table = 'ods.manufacturer_delivery'

    UNION ALL
    SELECT 'reconcile_rows_warehouse',
           (attempted_new - rejected_cnt = clean_cnt
            AND clean_cnt = (SELECT count(*) FROM ier."FactInventorySnapshot" f
                             WHERE f.etl_batch_id = (SELECT etl_batch_id FROM stg._batch))),
           'attempted=' || attempted_new || ' rejected=' || rejected_cnt
           || ' clean=' || clean_cnt || ' in_fact='
           || (SELECT count(*) FROM ier."FactInventorySnapshot" f
               WHERE f.etl_batch_id = (SELECT etl_batch_id FROM stg._batch))
    FROM stg._ier_recon WHERE source_table = 'ods.warehouse'

    -- =================================================================
    -- 20  The split of receipts off the snapshot did not lose a lot:
    --     one receipt row per lot that ever appears in the snapshot.
    -- =================================================================
    UNION ALL
    SELECT 'receipt_rows_equal_lot_count',
           ((SELECT count(*) FROM ier."FactInventoryReceipt")
            = (SELECT count(DISTINCT "WarehouseLotID") FROM ier."FactInventorySnapshot")),
           'receipts=' || (SELECT count(*) FROM ier."FactInventoryReceipt")
           || ' distinct_lots=' || (SELECT count(DISTINCT "WarehouseLotID")
                                    FROM ier."FactInventorySnapshot")

    -- =================================================================
    -- 21  The traceability chain is 1:1 - a warehouse lot is exactly one
    --     shipment line and a shipment line becomes at most one lot. This
    --     is what lets the snapshot be joined back to freight and to cost
    --     without fanning out.
    -- =================================================================
    UNION ALL
    SELECT 'lot_to_shipment_line_is_1_to_1',
           (lots_with_many_lines = 0 AND lines_with_many_lots = 0),
           'lots_with_many_lines=' || lots_with_many_lines
           || ' lines_with_many_lots=' || lines_with_many_lots
    FROM (
        SELECT
            (SELECT count(*) FROM (
                SELECT "WarehouseLotID" FROM ier."FactInventorySnapshot"
                GROUP BY 1
                HAVING count(DISTINCT "InboundShipmentID" || '#'
                             || CAST("InboundShipmentLineNumber" AS VARCHAR)) > 1)) AS lots_with_many_lines,
            (SELECT count(*) FROM (
                SELECT "InboundShipmentID", "InboundShipmentLineNumber"
                FROM ier."FactInventorySnapshot"
                GROUP BY 1, 2 HAVING count(DISTINCT "WarehouseLotID") > 1)) AS lines_with_many_lots
    ) p

    -- =================================================================
    -- 23  FEFO applicability is exactly "two or more lots in stock".
    --     (Test 22, dense_agg_has_no_gaps, is appended by ier_50.)
    -- =================================================================
    UNION ALL
    SELECT 'fefo_applicable_days_consistent',
           (count(*) = 0),
           'rows_inconsistent=' || count(*)
    FROM ier."FactInventorySnapshot"
    WHERE ("FEFOApplicableFlag" = 'Y') <> ("LotsInStockSameWhMed" >= 2)

) r
ORDER BY test_name;
