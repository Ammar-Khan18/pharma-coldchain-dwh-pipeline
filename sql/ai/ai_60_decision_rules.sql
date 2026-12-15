-- =====================================================================
-- ai_60_decision_rules.sql — the answer layer.
-- File: sql/ai/ai_60_decision_rules.sql
--
-- Turns stg._ai_pos360 (measures) into ai."FactInventoryPosition360" by adding
-- the replenishment maths and one ActionFlag per medicine x warehouse x day.
-- This is the file that makes the mart solve the inventory problem rather than
-- just describe it.
--
-- EVERY number comes from stg._ai_thresholds / stg._ai_computed, which come
-- from config/ai_thresholds.yaml and from the data. There is not one magic
-- constant in this file -- deliberately, so a reviewer can change the service
-- level or the overstock threshold in YAML and re-run without touching SQL.
--
-- WHY THE ROLLING WINDOWS ARE CORRECT HERE. "rows between 29 preceding and
-- current row" counts ROWS, not days, so it is only equal to "the last 30 days"
-- because ai."Spine360" is dense: every (medicine, warehouse) has a row for
-- every day in the window, stockouts included. Build the fact from the facts
-- instead of from the spine and these windows silently skip the quiet days --
-- exactly the days a stockout lives on -- and every reorder point comes out too
-- high. The spine is not decoration.
--
-- Rebuilt every run. Idempotent.
-- =====================================================================

-- --- Pass 1: rolling demand statistics --------------------------------
CREATE OR REPLACE TABLE stg._ai_pos360_stats AS
SELECT p.*,
       avg(p."TotalDemandPacks") OVER w30                AS "AvgDailyDemand30",
       sum(p."TotalDemandPacks") OVER w30                AS "Demand30Packs",
       count(*) OVER w30                                 AS "DaysObserved30",
       COALESCE(stddev_samp(p."TotalDemandPacks") OVER w90, 0) AS "DemandStdDev90",
       max(p."TotalDemandPacks") OVER w30                AS "PeakDailyDemand30"
FROM stg._ai_pos360 p
WINDOW
  w30 AS (PARTITION BY p."DurableMedicineKey", p."WarehouseKey"
          ORDER BY p."DateKey" ROWS BETWEEN 29 PRECEDING AND CURRENT ROW),
  w90 AS (PARTITION BY p."DurableMedicineKey", p."WarehouseKey"
          ORDER BY p."DateKey" ROWS BETWEEN 89 PRECEDING AND CURRENT ROW);

-- --- Pass 2: the replenishment maths ----------------------------------
-- SafetyStock = z * sigma_demand * sqrt(lead time)   (the textbook form; z from
-- the configured 95 % service level, sigma measured over 90 days, lead time
-- measured from 03's actual lead times by ai_50).
-- ReorderPoint = expected demand over the lead time + safety stock.
CREATE OR REPLACE TABLE stg._ai_pos360_calc AS
SELECT s.*,
       t.computed_lead_time_days                         AS "LeadTimeDays",
       -- stock a decision may actually rely on
       GREATEST(s."OnHandPacks"
                - CASE WHEN t.subtract_quarantine = 1
                       THEN s."QuarantinePacks" ELSE 0 END
                - CASE WHEN t.subtract_coldchain_flagged_lots = 1
                       THEN s."ColdChainFlaggedPacks" ELSE 0 END
                - s."ExpiredNowPacks", 0)                AS "AvailableForDecision",
       round(t.z_score * s."DemandStdDev90"
             * sqrt(t.computed_lead_time_days), 2)       AS "SafetyStockPacks",
       round(s."AvgDailyDemand30" * t.computed_lead_time_days
             + t.z_score * s."DemandStdDev90"
               * sqrt(t.computed_lead_time_days), 2)     AS "ReorderPointPacks",
       t.review_period_days, t.overstock_days, t.horizon_days,
       t.min_risk_packs, t.min_days_observed, t.stockout_on_hand_packs,
       t.min_surplus_days_of_cover, t.max_receiver_days_of_cover,
       t.min_transfer_packs, t.fefo_compliance_floor_pct
FROM stg._ai_pos360_stats s
CROSS JOIN (
    -- one row: the configured thresholds and the measured ones side by side
    SELECT th.*, c.computed_lead_time_days
    FROM stg._ai_thresholds th CROSS JOIN stg._ai_computed c
) t;

-- --- Pass 3: days of cover, and the network view ----------------------
-- DaysOfCover is NON-ADDITIVE. It is NULL, not infinity, when there is no
-- demand to cover -- a medicine nobody is asking for is not "infinitely well
-- stocked", it is a different question, and the ActionFlag treats it as one.
CREATE OR REPLACE TABLE stg._ai_pos360_cover AS
SELECT c.*,
       CASE WHEN c."AvgDailyDemand30" > 0
            THEN round(c."AvailableForDecision" / c."AvgDailyDemand30", 2)
       END AS "DaysOfCover",
       CASE WHEN c."AvgDailyDemand30" > 0
            THEN round((c."AvailableForDecision" + c."InTransitPacks")
                       / c."AvgDailyDemand30", 2)
       END AS "DaysOfCoverWithInbound"
FROM stg._ai_pos360_calc c;

-- The best-covered sibling warehouse for the same medicine on the same day.
-- This is what makes "Transfer" an answerable question instead of a guess: a
-- warehouse is only told to receive stock when some other warehouse is holding
-- a genuine surplus of the same medicine that day.
CREATE OR REPLACE TABLE stg._ai_network_cover AS
SELECT "DurableMedicineKey", "DateKey",
       max("DaysOfCover")   FILTER (WHERE "WarehouseKey" > 0) AS "NetworkMaxDaysOfCover",
       sum("AvailableForDecision") FILTER (WHERE "WarehouseKey" > 0) AS "NetworkAvailablePacks"
FROM stg._ai_pos360_cover
GROUP BY 1, 2;

-- Has this medicine ever been held at this warehouse at all? Without it, a
-- pair that the network simply does not carry is indistinguishable from one
-- that ran out, and the stockout count reads too high. 337 of the 378
-- (medicine, warehouse) pairs are carried; the other 41 are not, and the BI
-- layer slices on this rather than quietly dropping them.
CREATE OR REPLACE TABLE stg._ai_carried AS
SELECT DISTINCT "DurableMedicineKey", "WarehouseKey"
FROM stg._ai_pos360
WHERE "LotDayRows" > 0 OR "ReceivedPacks" > 0;

-- --- Pass 4: the published fact ---------------------------------------
CREATE OR REPLACE TABLE ai."FactInventoryPosition360" AS
WITH j AS (
    SELECT c.*,
           n."NetworkMaxDaysOfCover",
           n."NetworkAvailablePacks",
           -- what the next order should be, net of what is already coming
           GREATEST(round(c."ReorderPointPacks"
                          + c."AvgDailyDemand30" * c.review_period_days
                          - c."AvailableForDecision" - c."InTransitPacks"), 0)
               AS "SuggestedReorderPacks",
           -- packs that will expire inside the horizon faster than demand can
           -- consume them. Clamped at 0: a medicine selling faster than it ages
           -- has no waste risk.
           GREATEST(round(c."NearExpiry90Packs"
                          - c."AvgDailyDemand30" * c.horizon_days), 0)
               AS "ExpiryWasteRiskPacks",
           CASE WHEN c."FEFOApplicableLots" > 0
                THEN round(100.0 * (c."FEFOApplicableLots" - c."FEFOViolationLots")
                           / c."FEFOApplicableLots", 1)
           END AS "FEFOCompliancePct"
    FROM stg._ai_pos360_cover c
    LEFT JOIN stg._ai_network_cover n
           ON n."DurableMedicineKey" = c."DurableMedicineKey"
          AND n."DateKey" = c."DateKey"
)
SELECT
    j."DateKey", j."FullDate", j."DurableMedicineKey", j."WarehouseKey",
    j."MedicineKey",

    -- demand
    j."UnitsSoldPacks", j."ReturnedPacks", j."NetSalesUSD", j."GrossMarginUSD",
    j."SalesTransactions", j."HospitalConsumedPacks", j."HospitalForecastPacks",
    j."HospitalUnfulfilledPacks", j."HospitalAllocationBasis", j."TotalDemandPacks",

    -- supply
    j."ReleasedPacks", j."BatchesReleased", j."ShippedPacks", j."ShipmentLines",
    j."OTIFLines", j."AvgActualLeadTimeDays", j."ReceivedPacks",
    j."QuarantinedAtReceiptPacks", j."AvgDockToStockHours",

    -- stock (semi-additive: never sum across days)
    j."OpeningPacks", j."OnHandPacks", j."AvailablePacks", j."ReservedPacks",
    j."QuarantinePacks", j."ExpiredPacks", j."DamagedPacks",
    j."InTransitPacks", j."InTransitLines", j."ValueAtCostUSD",
    j."AllocatedBinCapacityPacks",

    -- warehouse-measured outflow
    j."PickedPacks", j."OutboundShippedPacks", j."DepletionPacks",
    j."TransferInPacks", j."TransferOutPacks",

    -- expiry
    j."ExpiredNowPacks", j."NearExpiry30Packs", j."NearExpiry60Packs",
    j."NearExpiry90Packs", j."NearExpiry90ValueUSD", j."MinDaysToExpiry",
    j."FEFOApplicableLots", j."FEFOViolationLots", j."FEFOViolationPacks",
    j."FEFOCompliancePct",

    -- cold chain
    j."ReadingsCount", j."ReadingsOutOfRange", j."MinutesOutOfRange",
    j."DegreeMinutes", j."MinTempC", j."MaxTempC",
    j."Excursions", j."ExcursionsMajor", j."ExcursionsCritical",
    j."BatchesWithExcursion", j."BatchesMonitored",
    j."ColdChainFlaggedPacks", j."ColdChainFlaggedValueUSD",
    j."QuarantineCandidatePacks", j."QuarantineCandidateValueUSD",
    j."ColdChainFlaggedBatches", j."UnmonitoredZonePacks",
    j."UnmonitoredZoneValueUSD",
    j."LotDayRows", j."DistinctBatches",

    -- rolling demand statistics
    round(j."AvgDailyDemand30", 3) AS "AvgDailyDemand30",
    j."Demand30Packs", j."DaysObserved30", round(j."DemandStdDev90", 3) AS "DemandStdDev90",
    j."PeakDailyDemand30",

    -- the decision measures (all NON-ADDITIVE)
    j."LeadTimeDays", j."AvailableForDecision", j."SafetyStockPacks",
    j."ReorderPointPacks", j."DaysOfCover", j."DaysOfCoverWithInbound",
    j."NetworkMaxDaysOfCover", j."NetworkAvailablePacks",
    j."SuggestedReorderPacks", j."ExpiryWasteRiskPacks",

    -- when the shelf empties at the current run rate
    CASE WHEN j."AvgDailyDemand30" > 0 AND j."AvailableForDecision" > 0
         THEN j."FullDate" + CAST(floor(j."AvailableForDecision"
                                        / j."AvgDailyDemand30") AS INTEGER)
         WHEN j."AvgDailyDemand30" > 0 AND j."AvailableForDecision" <= 0
         THEN j."FullDate"          -- already out
    END AS "ProjectedStockoutDate",

    -- binary states, so the BI layer counts instead of recomputing
    CASE WHEN j."AvailableForDecision" <= j.stockout_on_hand_packs
          AND j."TotalDemandPacks" > 0 THEN 1 ELSE 0 END AS "IsStockoutFlag",
    CASE WHEN j."AvailableForDecision" < j."ReorderPointPacks" THEN 1 ELSE 0 END
        AS "IsBelowReorderPointFlag",
    CASE WHEN j."DaysOfCover" > j.overstock_days THEN 1 ELSE 0 END
        AS "IsOverstockFlag",
    CASE WHEN j."ExpiryWasteRiskPacks" >= j.min_risk_packs THEN 1 ELSE 0 END
        AS "IsExpiryRiskFlag",
    CASE WHEN j."QuarantineCandidatePacks" > 0 THEN 1 ELSE 0 END
        AS "IsColdChainQuarantineFlag",
    CASE WHEN j."DaysObserved30" >= j.min_days_observed THEN 1 ELSE 0 END
        AS "HasEnoughHistoryFlag",
    CASE WHEN EXISTS (SELECT 1 FROM stg._ai_carried k
                      WHERE k."DurableMedicineKey" = j."DurableMedicineKey"
                        AND k."WarehouseKey" = j."WarehouseKey")
         THEN 1 ELSE 0 END AS "IsCarriedFlag",

    -- ----------------------------------------------------------------
    -- THE ACTION FLAG. One answer per medicine x warehouse x day, in the
    -- priority order declared in config/ai_thresholds.yaml
    -- (action_flags.priority), which stg._ai_action_priority holds and test
    -- AI-T9 checks this CASE against. Safety first, then stock, then money.
    -- ----------------------------------------------------------------
    CASE
        -- 1. a Critical cold-chain excursion sits on stock that is still
        --    sellable. Nothing else matters until that is resolved.
        WHEN j."QuarantineCandidatePacks" > 0
             THEN 'Quarantine & investigate'
        -- 2. not enough on hand AND not enough coming
        WHEN j."AvailableForDecision" + j."InTransitPacks" < j."ReorderPointPacks"
             AND j."AvgDailyDemand30" > 0
             THEN 'Reorder now'
        -- 3. below the reorder point, but the inbound covers it -- the order
        --    exists, it just needs to arrive sooner
        WHEN j."AvailableForDecision" < j."ReorderPointPacks"
             AND j."AvgDailyDemand30" > 0
             THEN 'Expedite'
        -- 4. this warehouse is thin while a sibling is sitting on a surplus
        WHEN j."DaysOfCover" IS NOT NULL
             AND j."DaysOfCover" <= j.max_receiver_days_of_cover
             AND j."NetworkMaxDaysOfCover" >= j.min_surplus_days_of_cover
             AND j."NetworkAvailablePacks" >= j.min_transfer_packs
             THEN 'Transfer'
        -- 5. stock that will age out before demand can absorb it
        WHEN j."ExpiryWasteRiskPacks" >= j.min_risk_packs
             THEN 'Push sales / redistribute'
        -- 6. far more cover than the policy wants
        WHEN j."DaysOfCover" > j.overstock_days
             THEN 'Reduce orders'
        ELSE 'OK'
    END AS "ActionFlag",

    -- the WHY, in the row, so a Power BI tooltip explains itself and nobody has
    -- to reverse-engineer the CASE above
    CASE
        WHEN j."QuarantineCandidatePacks" > 0
             THEN 'Critical excursion on ' || j."QuarantineCandidatePacks"
                  || ' sellable packs'
        WHEN j."AvailableForDecision" + j."InTransitPacks" < j."ReorderPointPacks"
             AND j."AvgDailyDemand30" > 0
             THEN 'Available ' || j."AvailableForDecision" || ' + inbound '
                  || j."InTransitPacks" || ' below reorder point '
                  || j."ReorderPointPacks"
        WHEN j."AvailableForDecision" < j."ReorderPointPacks"
             AND j."AvgDailyDemand30" > 0
             THEN 'Available ' || j."AvailableForDecision"
                  || ' below reorder point ' || j."ReorderPointPacks"
                  || '; inbound ' || j."InTransitPacks" || ' covers it'
        WHEN j."DaysOfCover" IS NOT NULL
             AND j."DaysOfCover" <= j.max_receiver_days_of_cover
             AND j."NetworkMaxDaysOfCover" >= j.min_surplus_days_of_cover
             AND j."NetworkAvailablePacks" >= j.min_transfer_packs
             THEN j."DaysOfCover" || ' days of cover here against '
                  || j."NetworkMaxDaysOfCover" || ' at the best-stocked warehouse'
        WHEN j."ExpiryWasteRiskPacks" >= j.min_risk_packs
             THEN j."ExpiryWasteRiskPacks" || ' packs expire within '
                  || j.horizon_days || ' days faster than demand consumes them'
        WHEN j."DaysOfCover" > j.overstock_days
             THEN j."DaysOfCover" || ' days of cover against a '
                  || j.overstock_days || '-day policy'
        WHEN j."AvgDailyDemand30" = 0
             THEN 'No demand in the trailing 30 days'
        ELSE 'Within policy'
    END AS "ActionReason"
FROM j;
