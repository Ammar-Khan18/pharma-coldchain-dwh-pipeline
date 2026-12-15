-- =====================================================================
-- ai_80_tests.sql — Milestone 5 data tests for the AI constellation.
-- File: sql/ai/ai_80_tests.sql
--
-- Builds stg._ai_test_results (test_id, test_name, passed, detail). The Python
-- data_tests task in dags/ai_transform.py fails the task -- and the run -- if
-- any test did not pass.
--
-- THE SIXTEEN TESTS. AI-T1 .. AI-T14 are the set declared in
-- docs/ai_design.md section 12 and in the workbook; AI-T15 and AI-T16 were
-- added in Phase 2 to check conformance fixes F5 and F1 and are kept.
--
--   AI-T1   primary key unique on every integrated fact and dimension
--   AI-T2   constellation FK integrity across sdi / ier / eet / ai
--   AI-T3   drill-across sales units  == sdi."FactPharmacySales" in scope
--   AI-T4   drill-across on-hand      == ier."FactInventorySnapshot" in scope
--   AI-T5   drill-across readings     == eet."FactSensorReading" in scope
--   AI-T6   allocated hospital demand sums back to 06's monthly totals exactly
--   AI-T7   no fan-out: each drill-across table is unique at the shared grain
--   AI-T8   lifecycle milestone dates are non-decreasing, milestone by milestone
--   AI-T9   the 360 snapshot is dense: days x active medicines x warehouses
--   AI-T10  exactly one ActionFlag per row, from the configured list
--   AI-T11  AvailableForDecision is between 0 and OnHandPacks on every row
--   AI-T12  ai row counts == mart_ai row counts  (INFO here; see below)
--   AI-T13  SDI + IER + EET regression tests pass (INFO here; see below)
--   AI-T14  DimMedicineDurable covers every MedicineID used by any fact
--   AI-T15  DimMedicineDurable is safe to build (fix F5)
--   AI-T16  the three degenerate supply-side columns resolve (fix F1)
--
-- AI-T12 and AI-T13 cannot be answered from inside DuckDB: one needs the
-- Postgres side after publish, the other needs the three other marts' own test
-- tasks. They are recorded here as INFO rows carrying where the real check
-- lives, and dags/ai_master.py will not finish unless those checks ran -- the
-- same convention eet_40_tests.sql uses for its two INFO rows.
--
-- "In scope" in AI-T3/T4/T5 means the dense spine's scope: date inside the
-- snapshot window, medicine active in the trailing window, warehouse a member
-- of DimWarehouse. Comparing against the unrestricted fact total would be a
-- test that is designed to fail -- see the detail string on each row, which
-- reports what falls outside and why.
--
-- Rebuilt every run. Idempotent.
-- =====================================================================

CREATE OR REPLACE TABLE stg._ai_test_results AS
SELECT * FROM (

    -- -----------------------------------------------------------------
    -- AI-T2  Every conformed-dimension FK on every fact of every mart
    -- resolves to a member of the dimension that owns it. -1 is EXCLUDED from
    -- the failure count and reported separately, because -1 is a legitimate
    -- "Unknown" member, not a dangling key.
    --
    -- This is the test the whole constellation rests on: the marts were built
    -- in three different milestones against the same dimensions, and nothing
    -- until now checked that claim end to end.
    -- -----------------------------------------------------------------
    SELECT 'AI-T2' AS test_id,
           'constellation_fk_integrity' AS test_name,
           (sum(dangling) = 0) AS passed,
           'checked=' || count(*) || ' fk_pairs, dangling=' || sum(dangling)
           || ', unknown_minus1=' || sum(unknown_rows) AS detail
    FROM (
        -- sdi facts
        SELECT count(*) FILTER (WHERE f."DateKey" <> -1 AND d."DateKey" IS NULL) AS dangling,
               count(*) FILTER (WHERE f."DateKey" = -1) AS unknown_rows
        FROM sdi."FactPharmacySales" f
        LEFT JOIN sdi."DimDate" d ON d."DateKey" = f."DateKey"
        UNION ALL
        SELECT count(*) FILTER (WHERE f."MedicineKey" <> -1 AND m."MedicineKey" IS NULL),
               count(*) FILTER (WHERE f."MedicineKey" = -1)
        FROM sdi."FactPharmacySales" f
        LEFT JOIN sdi."DimMedicine" m ON m."MedicineKey" = f."MedicineKey"
        UNION ALL
        SELECT count(*) FILTER (WHERE f."PharmacyKey" <> -1 AND p."PharmacyKey" IS NULL),
               count(*) FILTER (WHERE f."PharmacyKey" = -1)
        FROM sdi."FactPharmacySales" f
        LEFT JOIN sdi."DimPharmacy" p ON p."PharmacyKey" = f."PharmacyKey"
        UNION ALL
        SELECT count(*) FILTER (WHERE f."HospitalKey" <> -1 AND h."HospitalKey" IS NULL),
               count(*) FILTER (WHERE f."HospitalKey" = -1)
        FROM sdi."FactHospitalDemand" f
        LEFT JOIN sdi."DimHospital" h ON h."HospitalKey" = f."HospitalKey"
        UNION ALL
        SELECT count(*) FILTER (WHERE f."MedicineKey" <> -1 AND m."MedicineKey" IS NULL),
               count(*) FILTER (WHERE f."MedicineKey" = -1)
        FROM sdi."FactHospitalDemand" f
        LEFT JOIN sdi."DimMedicine" m ON m."MedicineKey" = f."MedicineKey"

        -- ier facts (against the ier copies, which are what mart_ier publishes)
        UNION ALL
        SELECT count(*) FILTER (WHERE f."WarehouseKey" <> -1 AND w."WarehouseKey" IS NULL),
               count(*) FILTER (WHERE f."WarehouseKey" = -1)
        FROM ier."FactInventorySnapshot" f
        LEFT JOIN ier."DimWarehouse" w ON w."WarehouseKey" = f."WarehouseKey"
        UNION ALL
        SELECT count(*) FILTER (WHERE f."MedicineKey" <> -1 AND m."MedicineKey" IS NULL),
               count(*) FILTER (WHERE f."MedicineKey" = -1)
        FROM ier."FactInventorySnapshot" f
        LEFT JOIN ier."DimMedicine" m ON m."MedicineKey" = f."MedicineKey"
        UNION ALL
        SELECT count(*) FILTER (WHERE f."MedicineKey" <> -1 AND m."MedicineKey" IS NULL),
               count(*) FILTER (WHERE f."MedicineKey" = -1)
        FROM ier."FactShipmentLine" f
        LEFT JOIN ier."DimMedicine" m ON m."MedicineKey" = f."MedicineKey"
        UNION ALL
        SELECT count(*) FILTER (WHERE f."MedicineKey" <> -1 AND m."MedicineKey" IS NULL),
               count(*) FILTER (WHERE f."MedicineKey" = -1)
        FROM ier."FactManufacturingBatch" f
        LEFT JOIN ier."DimMedicine" m ON m."MedicineKey" = f."MedicineKey"

        -- eet facts
        UNION ALL
        SELECT count(*) FILTER (WHERE f."MedicineKey" <> -1 AND m."MedicineKey" IS NULL),
               count(*) FILTER (WHERE f."MedicineKey" = -1)
        FROM eet."FactSensorReading" f
        LEFT JOIN eet."DimMedicine" m ON m."MedicineKey" = f."MedicineKey"
        UNION ALL
        SELECT count(*) FILTER (WHERE f."ZoneKey" <> -1 AND z."ZoneKey" IS NULL),
               count(*) FILTER (WHERE f."ZoneKey" = -1)
        FROM eet."FactSensorReading" f
        LEFT JOIN eet."DimZone" z ON z."ZoneKey" = f."ZoneKey"
        -- M5 fix F3: the new WarehouseKey on FactExcursion must resolve too
        UNION ALL
        SELECT count(*) FILTER (WHERE f."WarehouseKey" <> -1 AND w."WarehouseKey" IS NULL),
               count(*) FILTER (WHERE f."WarehouseKey" = -1)
        FROM eet."FactExcursion" f
        LEFT JOIN eet."DimWarehouse" w ON w."WarehouseKey" = f."WarehouseKey"
        -- M5 fix F4: every zone now carries a resolvable WarehouseKey
        UNION ALL
        SELECT count(*) FILTER (WHERE z."WarehouseKey" <> -1 AND w."WarehouseKey" IS NULL),
               count(*) FILTER (WHERE z."WarehouseKey" = -1)
        FROM eet."DimZone" z
        LEFT JOIN eet."DimWarehouse" w ON w."WarehouseKey" = z."WarehouseKey"

        -- ai: the durable dimension and its bridge
        UNION ALL
        SELECT count(*) FILTER (WHERE b."DurableMedicineKey" <> -1
                                 AND d."DurableMedicineKey" IS NULL),
               count(*) FILTER (WHERE b."DurableMedicineKey" = -1)
        FROM ai."BridgeMedicineVersion" b
        LEFT JOIN ai."DimMedicineDurable" d
               ON d."DurableMedicineKey" = b."DurableMedicineKey"
    )

    -- -----------------------------------------------------------------
    -- AI-T15  DimMedicineDurable is safe to build. For every MedicineID, every
    -- attribute that the durable row collapses with any_value() must be
    -- CONSTANT across that medicine's SCD2 versions. If a future generator
    -- starts varying, say, TherapeuticClass between versions, the durable row
    -- becomes an arbitrary pick and this test says so instead of hiding it.
    --
    -- PresClass and ProductStatus are excluded on purpose: they are the SCD2
    -- triggers and are expected to differ.
    -- -----------------------------------------------------------------
    UNION ALL
    SELECT 'AI-T15',
           'durable_medicine_attributes_constant',
           (bad = 0),
           'medicines=' || tot || ' with_varying_attribute=' || bad
    FROM (
        SELECT count(*) AS tot, count(*) FILTER (WHERE varying > 0) AS bad
        FROM (
            SELECT "MedicineID",
                   (count(DISTINCT "InternalSKU")       > 1)::INT
                 + (count(DISTINCT "GTIN14")            > 1)::INT
                 + (count(DISTINCT "MedName")           > 1)::INT
                 + (count(DISTINCT "TherapeuticClass")  > 1)::INT
                 + (count(DISTINCT "DiseaseCategory")   > 1)::INT
                 + (count(DISTINCT "ICD10Category")     > 1)::INT
                 + (count(DISTINCT "DosageStrength")    > 1)::INT
                 + (count(DISTINCT "Route")             > 1)::INT
                 + (count(DISTINCT "PackSize")          > 1)::INT
                 + (count(DISTINCT "BaseUOM")           > 1)::INT
                 + (count(DISTINCT "ColdChainFlag")     > 1)::INT
                 + (count(DISTINCT "ControlledMedFlag") > 1)::INT
                 + (count(DISTINCT "ShelfLife")         > 1)::INT AS varying
            FROM sdi."DimMedicine"
            WHERE "MedicineKey" > 0
            GROUP BY "MedicineID"
        )
    )

    -- -----------------------------------------------------------------
    -- AI-T16  The three degenerate supply-side columns added to
    -- FactPharmacySales by fix F1 are not just non-empty (sdi_40_tests checks
    -- that) -- they RESOLVE. SourceWarehouseID must name a real warehouse and
    -- ProductionBatchID a real production batch, or the AI facts cannot join a
    -- sale back to the lot that supplied it.
    --
    -- WarehouseLotID is deliberately not checked against ier."DimLot": lots are
    -- created by source 04 and the sales generator can reference a lot that
    -- the warehouse snapshot has already retired. That gap is measured as a
    -- coverage KPI in the AI mart, not asserted as an error here.
    -- -----------------------------------------------------------------
    UNION ALL
    SELECT 'AI-T16',
           'sales_degenerate_ids_resolve',
           (bad_wh = 0 AND bad_batch = 0),
           'rows=' || tot || ' unknown_warehouse=' || bad_wh
           || ' unknown_batch=' || bad_batch
    FROM (
        SELECT count(*) AS tot,
               count(*) FILTER (WHERE w."WarehouseID" IS NULL) AS bad_wh,
               count(*) FILTER (WHERE b."ProductionBatchID" IS NULL) AS bad_batch
        FROM sdi."FactPharmacySales" f
        LEFT JOIN ier."DimWarehouse" w ON w."WarehouseID" = f."SourceWarehouseID"
        LEFT JOIN ier."DimBatch"     b ON b."ProductionBatchID" = f."ProductionBatchID"
    )

    UNION ALL
    -- -----------------------------------------------------------------
    -- AI-T1  Primary key unique on every integrated fact and dimension.
    -- Five grains, one row of evidence: if any of them has a duplicate, the
    -- mart is double-counting and every number above it is wrong.
    -- -----------------------------------------------------------------
    SELECT 'AI-T1',
           'integrated_pk_unique',
           (max(dupes) = 0),
           'position360=' || max(d1) || ' month360=' || max(d2)
           || ' batchlifecycle=' || max(d3) || ' durablemed=' || max(d4)
           || ' bridgeversion=' || max(d5) || ' duplicate key(s)'
    FROM (
        SELECT (SELECT count(*) FROM (SELECT 1 FROM ai."FactInventoryPosition360"
                 GROUP BY "DurableMedicineKey", "WarehouseKey", "DateKey"
                 HAVING count(*) > 1)) AS d1,
               (SELECT count(*) FROM (SELECT 1 FROM ai."FactMedicineMonth360"
                 GROUP BY "MonthKey", "DurableMedicineKey", "WarehouseKey", "GrainScope"
                 HAVING count(*) > 1)) AS d2,
               (SELECT count(*) FROM (SELECT 1 FROM ai."FactBatchLifecycle"
                 GROUP BY "BatchKey" HAVING count(*) > 1)) AS d3,
               (SELECT count(*) FROM (SELECT 1 FROM ai."DimMedicineDurable"
                 GROUP BY "DurableMedicineKey" HAVING count(*) > 1)) AS d4,
               (SELECT count(*) FROM (SELECT 1 FROM ai."BridgeMedicineVersion"
                 GROUP BY "MedicineKey" HAVING count(*) > 1)) AS d5
    ) x
    CROSS JOIN LATERAL (SELECT GREATEST(x.d1, x.d2, x.d3, x.d4, x.d5) AS dupes) y

    UNION ALL
    -- -----------------------------------------------------------------
    -- AI-T3  Drill-across sales units reconcile to SDI.
    -- The integrated fact must not invent or lose a single pack.
    -- -----------------------------------------------------------------
    SELECT 'AI-T3',
           'drillacross_sales_reconciles',
           (mart = src),
           'mart=' || mart || ' sdi_in_scope=' || src
           || ' sdi_total=' || total || ' out_of_scope=' || (total - src)
    FROM (
        SELECT (SELECT COALESCE(sum("UnitsSoldPacks"), 0)
                FROM ai."FactInventoryPosition360")::BIGINT AS mart,
               (SELECT COALESCE(sum(v."QuantitySold"), 0)
                FROM ai.v_fact_pharmacy_sales v
                WHERE v."DateKey" BETWEEN (SELECT min_date_key FROM stg._ai_window)
                                      AND (SELECT max_date_key FROM stg._ai_window)
                  AND v."DurableMedicineKey" IN (SELECT "DurableMedicineKey"
                                                 FROM stg._ai_active_medicine))::BIGINT AS src,
               (SELECT COALESCE(sum("QuantitySold"), 0)
                FROM sdi."FactPharmacySales")::BIGINT AS total
    )

    UNION ALL
    -- -----------------------------------------------------------------
    -- AI-T4  Drill-across on-hand reconciles to IER's snapshot.
    -- Semi-additive, so this is compared ONE DAY AT A TIME -- the as-of day --
    -- not summed over the window. Summing a snapshot across days is the single
    -- most common way to get a warehouse report wrong.
    -- -----------------------------------------------------------------
    SELECT 'AI-T4',
           'drillacross_onhand_reconciles',
           (mart = src),
           'as_of=' || as_of_key || ' mart=' || mart || ' ier_in_scope=' || src
           || ' ier_all_pairs=' || total
    FROM (
        SELECT (SELECT max_date_key FROM stg._ai_window) AS as_of_key,
               (SELECT COALESCE(sum("OnHandPacks"), 0)
                FROM ai."FactInventoryPosition360"
                WHERE "DateKey" = (SELECT max_date_key FROM stg._ai_window))::BIGINT AS mart,
               (SELECT COALESCE(sum(v."ClosingQuantityPacks"), 0)
                FROM ai.v_fact_inventory_snapshot v
                WHERE v."SnapshotDateKey" = (SELECT max_date_key FROM stg._ai_window)
                  AND v."DurableMedicineKey" IN (SELECT "DurableMedicineKey"
                                                 FROM stg._ai_active_medicine))::BIGINT AS src,
               (SELECT COALESCE(sum("ClosingQuantityPacks"), 0)
                FROM ier."FactInventorySnapshot"
                WHERE "SnapshotDateKey" = (SELECT max_date_key FROM stg._ai_window))::BIGINT AS total
    )

    UNION ALL
    -- -----------------------------------------------------------------
    -- AI-T5  Drill-across sensor readings reconcile to EET.
    -- 07's readings reach the 360 fact only where the device's lot resolves to
    -- a medicine AND its zone resolves to a warehouse (conformance fix F3/F4).
    -- The detail string reports the coverage, so an unmonitored or unmapped
    -- device shows up as a number rather than as a silent gap.
    -- -----------------------------------------------------------------
    SELECT 'AI-T5',
           'drillacross_readings_reconciles',
           (mart = src),
           'mart=' || mart || ' eet_in_scope=' || src || ' eet_total=' || total
           || ' coverage_pct=' || round(100.0 * mart / nullif(total, 0), 2)
    FROM (
        SELECT (SELECT COALESCE(sum("ReadingsCount"), 0)
                FROM ai."FactInventoryPosition360")::BIGINT AS mart,
               (SELECT COALESCE(sum(v."ReadingsCount"), 0)
                FROM stg._ai_da_thermal v
                WHERE v."DateKey" BETWEEN (SELECT min_date_key FROM stg._ai_window)
                                      AND (SELECT max_date_key FROM stg._ai_window)
                  AND v."DurableMedicineKey" IN (SELECT "DurableMedicineKey"
                                                 FROM stg._ai_active_medicine))::BIGINT AS src,
               (SELECT count(*) FROM eet."FactSensorReading")::BIGINT AS total
    )

    UNION ALL
    -- -----------------------------------------------------------------
    -- AI-T6  The hospital-demand allocation preserves 06's monthly totals
    -- EXACTLY, per medicine and month. This is the test the whole allocation
    -- decision rests on: spreading a monthly figure to (warehouse, day) is only
    -- legitimate if nothing is created or destroyed doing it. Largest-remainder
    -- rounding is used precisely so this comes out to zero and not to "close".
    -- -----------------------------------------------------------------
    SELECT 'AI-T6',
           'hospital_demand_allocation_exact',
           (COALESCE(max(abs(diff)), 0) = 0),
           'medicine_months=' || count(*) || ' max_abs_diff='
           || COALESCE(max(abs(diff)), 0) || ' allocated_total='
           || COALESCE(sum(alloc), 0) || ' source_total=' || COALESCE(sum(src), 0)
    FROM (
        SELECT m."DurableMedicineKey", m."Year", m."Month",
               m.consumed_month AS src,
               COALESCE(a.alloc, 0) AS alloc,
               COALESCE(a.alloc, 0) - m.consumed_month AS diff
        FROM stg._ai_demand_month m
        LEFT JOIN (
            SELECT d."DurableMedicineKey",
                   d."DateKey" // 10000 AS "Year",
                   (d."DateKey" // 100) % 100 AS "Month",
                   sum(d."HospitalConsumedPacks") AS alloc
            FROM stg._ai_da_demand d
            GROUP BY 1, 2, 3
        ) a ON a."DurableMedicineKey" = m."DurableMedicineKey"
           AND a."Year" = m."Year" AND a."Month" = m."Month"
    )

    UNION ALL
    -- -----------------------------------------------------------------
    -- AI-T7  No fan-out. Every drill-across table is unique at the shared
    -- grain BEFORE anything is joined to it. If one is not, the join to the
    -- spine multiplies rows and every measure in fact 11 inflates -- the exact
    -- failure mode the naive query variant demonstrates on purpose.
    -- -----------------------------------------------------------------
    SELECT 'AI-T7',
           'drillacross_grain_unique',
           (sum(dupes) = 0),
           'tables=' || count(*) || ' with_duplicate_grain=' || sum(dupes)
    FROM (
        SELECT (SELECT count(*) FROM (SELECT 1 FROM stg._ai_da_sales
                 GROUP BY "DurableMedicineKey", "WarehouseKey", "DateKey"
                 HAVING count(*) > 1)) AS dupes
        UNION ALL SELECT (SELECT count(*) FROM (SELECT 1 FROM stg._ai_da_demand
                 GROUP BY "DurableMedicineKey", "WarehouseKey", "DateKey" HAVING count(*) > 1))
        UNION ALL SELECT (SELECT count(*) FROM (SELECT 1 FROM stg._ai_da_manufacturing
                 GROUP BY "DurableMedicineKey", "WarehouseKey", "DateKey" HAVING count(*) > 1))
        UNION ALL SELECT (SELECT count(*) FROM (SELECT 1 FROM stg._ai_da_shipped
                 GROUP BY "DurableMedicineKey", "WarehouseKey", "DateKey" HAVING count(*) > 1))
        UNION ALL SELECT (SELECT count(*) FROM (SELECT 1 FROM stg._ai_da_in_transit
                 GROUP BY "DurableMedicineKey", "WarehouseKey", "DateKey" HAVING count(*) > 1))
        UNION ALL SELECT (SELECT count(*) FROM (SELECT 1 FROM stg._ai_da_receipts
                 GROUP BY "DurableMedicineKey", "WarehouseKey", "DateKey" HAVING count(*) > 1))
        UNION ALL SELECT (SELECT count(*) FROM (SELECT 1 FROM stg._ai_da_stock
                 GROUP BY "DurableMedicineKey", "WarehouseKey", "DateKey" HAVING count(*) > 1))
        UNION ALL SELECT (SELECT count(*) FROM (SELECT 1 FROM stg._ai_da_thermal
                 GROUP BY "DurableMedicineKey", "WarehouseKey", "DateKey" HAVING count(*) > 1))
        UNION ALL SELECT (SELECT count(*) FROM (SELECT 1 FROM stg._ai_da_excursion
                 GROUP BY "DurableMedicineKey", "WarehouseKey", "DateKey" HAVING count(*) > 1))
        UNION ALL SELECT (SELECT count(*) FROM (SELECT 1 FROM stg._ai_da_monitoring
                 GROUP BY "DurableMedicineKey", "WarehouseKey", "DateKey" HAVING count(*) > 1))
        UNION ALL SELECT (SELECT count(*) FROM (SELECT 1 FROM stg._ai_da_coldchain_stock
                 GROUP BY "DurableMedicineKey", "WarehouseKey", "DateKey" HAVING count(*) > 1))
        UNION ALL SELECT (SELECT count(*) FROM (SELECT 1 FROM stg._ai_da_unmonitored
                 GROUP BY "DurableMedicineKey", "WarehouseKey", "DateKey" HAVING count(*) > 1))
    )

    UNION ALL
    -- -----------------------------------------------------------------
    -- AI-T8  Accumulating-snapshot sanity: a batch cannot be delivered before
    -- it was dispatched, or sold before it was released. Each pair is only
    -- checked where BOTH milestones have happened (-1 means "not yet", which is
    -- a legitimate state and not an ordering violation).
    -- -----------------------------------------------------------------
    SELECT 'AI-T8',
           'lifecycle_milestones_ordered',
           (sum(bad) = 0),
           'batches=' || (SELECT count(*) FROM ai."FactBatchLifecycle")
           || ' out_of_order=' || sum(bad) || ' over ' || count(*) || ' milestone pairs'
    FROM (
        SELECT count(*) FILTER (WHERE "OrderDateKey" > 0 AND "ActualCompletionDateKey" > 0
                                  AND "ActualCompletionDateKey" < "OrderDateKey") AS bad
        FROM ai."FactBatchLifecycle"
        UNION ALL SELECT count(*) FILTER (WHERE "ActualCompletionDateKey" > 0
                                            AND "BatchReleaseDateKey" > 0
                                            AND "BatchReleaseDateKey" < "ActualCompletionDateKey")
        FROM ai."FactBatchLifecycle"
        UNION ALL SELECT count(*) FILTER (WHERE "BatchReleaseDateKey" > 0
                                            AND "FirstDispatchDateKey" > 0
                                            AND "FirstDispatchDateKey" < "BatchReleaseDateKey")
        FROM ai."FactBatchLifecycle"
        UNION ALL SELECT count(*) FILTER (WHERE "FirstDispatchDateKey" > 0
                                            AND "FirstDeliveryDateKey" > 0
                                            AND "FirstDeliveryDateKey" < "FirstDispatchDateKey")
        FROM ai."FactBatchLifecycle"
        UNION ALL SELECT count(*) FILTER (WHERE "FirstDeliveryDateKey" > 0
                                            AND "FirstStockedDateKey" > 0
                                            AND "FirstStockedDateKey" < "FirstDeliveryDateKey")
        FROM ai."FactBatchLifecycle"
        UNION ALL SELECT count(*) FILTER (WHERE "BatchReleaseDateKey" > 0
                                            AND "FirstSaleDateKey" > 0
                                            AND "FirstSaleDateKey" < "BatchReleaseDateKey")
        FROM ai."FactBatchLifecycle"
    )

    UNION ALL
    -- -----------------------------------------------------------------
    -- AI-T9  The 360 snapshot is DENSE. rows == days x active medicines x
    -- warehouses, exactly. A missing row is a day whose stockout nobody can
    -- see, and a rolling 30-day window computed over a sparse table is wrong
    -- in a way no one notices -- this test is what makes ai_60's windows safe.
    -- -----------------------------------------------------------------
    SELECT 'AI-T9',
           'snapshot_is_dense',
           (actual = expected),
           'rows=' || actual || ' expected=' || expected || ' (days=' || n_days
           || ' x medicines=' || meds || ' x warehouses=' || whs || ')'
    FROM (
        SELECT (SELECT count(*) FROM ai."FactInventoryPosition360")::BIGINT AS actual,
               (SELECT count(*) FROM ai."DimDate"
                WHERE "DateKey" BETWEEN (SELECT min_date_key FROM stg._ai_window)
                                    AND (SELECT max_date_key FROM stg._ai_window)
                  AND "DateKey" <> -1)::BIGINT AS n_days,
               (SELECT count(*) FROM stg._ai_active_medicine)::BIGINT AS meds,
               (SELECT count(*) FROM ai."DimWarehouse")::BIGINT AS whs
    ) x
    CROSS JOIN LATERAL (SELECT x.n_days * x.meds * x.whs AS expected) y

    UNION ALL
    -- -----------------------------------------------------------------
    -- AI-T10  Exactly one ActionFlag per row, and every one of them is a member
    -- of the list declared in config/ai_thresholds.yaml. This is what stops the
    -- CASE in ai_60 and the YAML drifting apart: add a flag to the config and
    -- forget the SQL, or vice versa, and this test says so.
    -- -----------------------------------------------------------------
    SELECT 'AI-T10',
           'action_flag_valid',
           (nulls = 0 AND unknown = 0),
           'rows=' || rows_total || ' null_flag=' || nulls
           || ' not_in_config=' || unknown || ' distinct_used=' || used
           || ' of ' || configured || ' configured'
    FROM (
        SELECT (SELECT count(*) FROM ai."FactInventoryPosition360")::BIGINT AS rows_total,
               (SELECT count(*) FROM ai."FactInventoryPosition360"
                WHERE "ActionFlag" IS NULL)::BIGINT AS nulls,
               (SELECT count(*) FROM ai."FactInventoryPosition360" p
                WHERE p."ActionFlag" IS NOT NULL
                  AND NOT EXISTS (SELECT 1 FROM stg._ai_action_priority a
                                  WHERE a.flag = p."ActionFlag"))::BIGINT AS unknown,
               (SELECT count(DISTINCT "ActionFlag")
                FROM ai."FactInventoryPosition360")::BIGINT AS used,
               (SELECT count(*) FROM stg._ai_action_priority)::BIGINT AS configured
    )

    UNION ALL
    -- -----------------------------------------------------------------
    -- AI-T11  AvailableForDecision stays inside [0, OnHandPacks]. It is
    -- OnHandPacks less quarantine, cold-chain-flagged and already-expired
    -- packs, so it can never exceed on hand and must never go negative --
    -- a negative would mean the deductions overlap and stock is being
    -- subtracted twice, which would understate every reorder point.
    -- -----------------------------------------------------------------
    SELECT 'AI-T11',
           'available_for_decision_bounded',
           (neg = 0 AND over = 0),
           'rows=' || rows_total || ' negative=' || neg
           || ' greater_than_on_hand=' || over
    FROM (
        SELECT (SELECT count(*) FROM ai."FactInventoryPosition360")::BIGINT AS rows_total,
               (SELECT count(*) FROM ai."FactInventoryPosition360"
                WHERE "AvailableForDecision" < 0)::BIGINT AS neg,
               (SELECT count(*) FROM ai."FactInventoryPosition360"
                WHERE "AvailableForDecision" > "OnHandPacks")::BIGINT AS over
    )

    UNION ALL
    -- -----------------------------------------------------------------
    -- AI-T12  INFO. Row-count parity between the ai schema in DuckDB and
    -- mart_ai in Postgres cannot be answered from inside DuckDB: it needs both
    -- sides after publish_mart has run. serving/publish_mart.py does the
    -- comparison itself and raises on a mismatch, and dags/ai_transform.py's
    -- publish task fails the run if it does. This row records where the check
    -- lives so the test list has no silent hole.
    -- -----------------------------------------------------------------
    SELECT 'AI-T12',
           'mart_ai_parity_INFO',
           TRUE,
           'checked by serving/publish_mart.py after publish; '
           || 'ai tables to publish=' || (
               SELECT count(*) FROM duckdb_tables()
               WHERE schema_name = 'ai')

    UNION ALL
    -- -----------------------------------------------------------------
    -- AI-T13  INFO. The SDI / IER / EET regression suites are run by their own
    -- transform DAGs, not from here; ai_master waits on all three before the
    -- AI transform starts, so a regression there stops this mart being built
    -- at all. Re-running them from inside this file would duplicate 53 tests
    -- and hide which mart failed.
    -- -----------------------------------------------------------------
    SELECT 'AI-T13',
           'upstream_regression_INFO',
           TRUE,
           'SDI 20 + IER 25 + EET 8 run by sdi/ier/eet_transform; '
           || 'ai_master gates on all three'

    UNION ALL
    -- -----------------------------------------------------------------
    -- AI-T14  DimMedicineDurable covers every MedicineID that any fact in any
    -- mart points at, including through non-current SCD2 versions. If one is
    -- missing, that medicine's supply and demand silently stop being
    -- comparable -- which is the whole problem fix F5 exists to solve.
    -- -----------------------------------------------------------------
    SELECT 'AI-T14',
           'durable_dim_covers_all_facts',
           (sum(missing) = 0),
           'fact_medicine_ids=' || sum(ids) || ' missing_from_durable='
           || sum(missing) || ' durable_rows='
           || (SELECT count(*) FROM ai."DimMedicineDurable" WHERE "DurableMedicineKey" > 0)
    FROM (
        SELECT count(*) AS ids,
               count(*) FILTER (WHERE d."DurableMedicineKey" IS NULL) AS missing
        FROM (
            SELECT DISTINCT m."MedicineID"
            FROM sdi."DimMedicine" m
            WHERE m."MedicineKey" IN (
                SELECT "MedicineKey" FROM sdi."FactPharmacySales"
                UNION SELECT "MedicineKey" FROM sdi."FactHospitalDemand"
                UNION SELECT "MedicineKey" FROM ier."FactManufacturingBatch"
                UNION SELECT "MedicineKey" FROM ier."FactShipmentLine"
                UNION SELECT "MedicineKey" FROM ier."FactInventoryReceipt"
                UNION SELECT "MedicineKey" FROM ier."FactInventorySnapshot"
                UNION SELECT "MedicineKey" FROM eet."FactSensorReading"
                UNION SELECT "MedicineKey" FROM eet."FactExcursion"
                UNION SELECT "MedicineKey" FROM eet."FactLotMonitoring")
              AND m."MedicineKey" <> -1
        ) used
        LEFT JOIN ai."DimMedicineDurable" d ON d."MedicineID" = used."MedicineID"
    )

) ORDER BY CAST(substr(test_id, 5) AS INTEGER);
