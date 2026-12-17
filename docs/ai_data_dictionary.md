# AI mart data dictionary (`ai` in DuckDB, `mart_ai` in Postgres)

Milestone 5. Every table and view that Power BI, Grafana and the report read
from the integrated mart, with its grain, how it is built, and what each column
means.

**Source of truth.** This file is written from the SQL that builds the tables
(`sql/ai/*.sql`, `sql/postgres/17_bi_views_ai.sql`, `sql/postgres/18_meta_ai.sql`),
not from the design workbook. Where the two differ, the SQL is what runs. For
example the workbook plans `ManufacturedDateKey` on the batch lifecycle fact, and
the built table has `OrderDateKey` / `ActualCompletionDateKey`.

**Keeping it honest.** `python tools/check_ai_data_dictionary.py` compares every
column listed here with the live `mart_ai` schema and exits non-zero on drift.
Data types are deliberately not repeated here (they would drift); read them from
`information_schema.columns` or the checker's `--types` output.

---

## 1. Conventions

| Convention | Meaning |
|---|---|
| Names | PascalCase identifiers are double-quoted in SQL (`mart_ai."FactInventoryPosition360"`). `snake_case` columns appear only in the `v_ai_*` BI views. |
| `-1` member | Every dimension key has an Unknown member `-1`, so no fact carries a NULL foreign key. In `WarehouseKey` it also means "demand not attributable to a warehouse" (see section 3.2). Warehouse-level reports filter `WarehouseKey > 0`. |
| Date keys | `DateKey` style columns are `YYYYMMDD` integers joining `DimDate."DateKey"`. `MonthKey` is `YYYYMM` and is **not** a `DimDate` key. Lags between dates are computed from `DimDate`, never by subtracting two `YYYYMMDD` integers (`20260301 - 20260228` is 73). |
| Durable key | `DurableMedicineKey` identifies a `MedicineID` across all SCD2 versions. `MedicineKey` is the SCD2 version in force on the row's day, kept for point-in-time attributes. Compare supply and demand on the durable key only. |
| Units | `...Packs` are packs. `...USD` are US dollars. `...Days` are days. `...Pct` are 0-100. |
| Flags | `Is...Flag` / `Has...Flag` columns are `1`/`0` integers, so BI counts them with SUM. Single-letter flags (`ColdChainFlag`, `ControlledMedFlag`) are `'Y'`/`'N'`. |

**Additivity** (the last-but-one column of the fact tables):

| Tag | May be summed across | Never sum across |
|---|---|---|
| **A** additive | every dimension, including time | n/a |
| **S** semi-additive | medicine and warehouse | days or months (it is a balance: the same packs sit in the warehouse every day) |
| **N** non-additive | nothing; re-derive from the underlying measures | everything |

---

## 2. Table index

| Table | Kind | Grain | Built by | Reaches Postgres? |
|---|---|---|---|---|
| `FactInventoryPosition360` | Fact 11, periodic snapshot | durable medicine x warehouse x day | `ai_40` + `ai_60` | yes |
| `FactMedicineMonth360` | Fact 12, periodic snapshot | durable medicine x warehouse x month (+ national row) | `ai_41` | yes |
| `FactBatchLifecycle` | Fact 13, accumulating snapshot | one production batch | `ai_01` (DDL) + `ai_42` | yes |
| `BridgeRecallImpact` | Fact 14, factless bridge | excursion episode x batch x warehouse x pharmacy x sale day | `ai_43` | yes |
| `recall_episode_summary` | Summary of fact 14 | one row per excursion episode | `ai_43` | yes |
| `Spine360` | Helper | day x active durable medicine x warehouse | `ai_20` | yes |
| `DimMedicineDurable` | Dimension (new in M5) | one row per `MedicineID` (+ `-1`) | `ai_03` | yes |
| `BridgeMedicineVersion` | Bridge | one row per SCD2 `MedicineKey` (+ `-1`) | `ai_03` | yes |
| `DimDate` `DimMedicine` `DimLocation` `DimPharmacy` `DimHospital` `DimWarehouse` `DimBatch` `DimPlant` `DimCarrier` `DimSeverity` `DimVehicle` | Conformed dimension copies | as in the source mart | `ai_02` | yes |
| `agg_360_medicine_status` | Aggregate | durable medicine x warehouse, latest day only | `ai_70` | yes |
| `agg_supply_demand_month` | Aggregate | durable medicine x warehouse x month | `ai_70` | yes |
| `agg_expiry_waste_vs_velocity` | Aggregate | durable medicine x warehouse, latest day only | `ai_70` | yes |
| `agg_coldchain_stock_impact` | Aggregate | month x warehouse x durable medicine | `ai_70` | yes |
| `agg_action_summary_day` | Aggregate | day x `ActionFlag` | `ai_70` | yes |
| `thresholds_in_force` | Snapshot of the rules | one row per run | `ai_50` | yes |
| `v_ai_*` (9 views) | BI views | see section 7 | `sql/postgres/17_bi_views_ai.sql` | Postgres only |
| `v_fact_*`, `v_constellation_inventory` | DuckDB views over facts 1-10 | as the source fact | `ai_10` | **no** (views are not published) |

"Reaches Postgres" means `publish_mart` copies it to `mart_ai`. It copies base
tables only, and `parity_mart_ai` (test AI-T12) fails the run if any base table
in `ai` has a different row count in `mart_ai`.

The ten pre-existing facts (`FactPharmacySales`, `FactHospitalDemand`,
`FactManufacturingBatch`, `FactShipmentLine`, `FactInventoryReceipt`,
`FactInventorySnapshot`, `FactSensorReading`, `FactThermalExposureHourly`,
`FactExcursion`, `FactLotMonitoring`) are **not** copied into `ai`. They stay in
`sdi` / `ier` / `eet` and are documented in `docs/phase1_sdi_design.md`,
`docs/ier_design.md` and `docs/eet_design.md`.

---

## 3. The integrated facts

### 3.1 `mart_ai.FactInventoryPosition360` : fact 11, the 360 position

**Grain:** one row per durable medicine x warehouse x day, **dense**: every
active medicine x every warehouse x every day in the window has a row, even with
zero stock and zero sales. That is the only way a stockout is visible. "Active"
means touched (manufactured, shipped, stored or sold) in the trailing 365 days.
The window is the days the IER inventory snapshot covers. `WarehouseKey = -1`
rows exist and carry hospital demand that could not be attributed.

**Key:** (`DateKey`, `DurableMedicineKey`, `WarehouseKey`). **Built by:** the
spine (`ai_20`), eight drill-across aggregates (`ai_30`-`ai_33`) left-joined onto
it with every measure coalesced to 0 (`ai_40`), then the replenishment maths and
`ActionFlag` (`ai_60`). Never a direct join of two transaction facts.

`Add.` is the additivity tag from section 1.

**Keys**

| Column | Add. | Meaning |
|---|---|---|
| `DateKey` | | Day, `YYYYMMDD`. Joins `DimDate`. |
| `FullDate` | | The same day as a date. |
| `DurableMedicineKey` | | Joins `DimMedicineDurable`. |
| `WarehouseKey` | | Joins `DimWarehouse`. `-1` = demand not attributable to a warehouse. |
| `MedicineKey` | | SCD2 version of the medicine in force on `FullDate` (falls back to the current version). |

**Demand** (05 pharmacy sales, 06 hospital demand)

| Column | Add. | Meaning |
|---|---|---|
| `UnitsSoldPacks` | A | Packs sold by pharmacies supplied from this warehouse that day (`QuantitySold`). |
| `ReturnedPacks` | A | Packs returned (`ReturnedQty`). Not netted off `UnitsSoldPacks`. |
| `NetSalesUSD` | A | Net sales value. |
| `GrossMarginUSD` | A | Gross margin. |
| `SalesTransactions` | A | Count of sales lines. |
| `HospitalConsumedPacks` | A | Hospital consumption **allocated** to this warehouse and day. 06 is monthly with no warehouse, so the month is split evenly over its days and across warehouses by their share of the medicine's pharmacy sales that month. Allocated values sum back exactly to 06's monthly totals (test AI-T6). |
| `HospitalForecastPacks` | A | Hospital forecast, allocated the same way. |
| `HospitalUnfulfilledPacks` | A | Hospital unfulfilled demand, allocated the same way. |
| `HospitalAllocationBasis` | | How the allocation was made: `pharmacy_sales_share`, `equal_across_stocking_warehouses` (no pharmacy sales that month) or `unallocated` (neither; goes to `WarehouseKey = -1`). NULL on rows with no hospital demand. |
| `TotalDemandPacks` | A | `UnitsSoldPacks + HospitalConsumedPacks`. The demand every decision rule uses. |

**Supply** (02 manufacturing, 03 shipments, 04 warehouse receipts)

| Column | Add. | Meaning |
|---|---|---|
| `ReleasedPacks` | A | Packs of batches released that day, attributed to the warehouse the batch was shipped to (`-1` if it has not shipped). |
| `BatchesReleased` | A | Batches released that day, same attribution. |
| `ShippedPacks` | A | Packs dispatched to this warehouse that day. |
| `ShipmentLines` | A | Shipment lines dispatched that day. |
| `OTIFLines` | A | Of those lines, how many were on time and in full. |
| `AvgActualLeadTimeDays` | N | Mean actual lead time of the lines dispatched that day. NULL if none. |
| `ReceivedPacks` | A | Packs received into the warehouse that day. |
| `QuarantinedAtReceiptPacks` | A | Of the received packs, those quarantined at the dock. |
| `AvgDockToStockHours` | N | Mean hours from dock to stored. NULL if no receipts. |

**Stock** (04 inventory snapshot, summed over lots and zones)

| Column | Add. | Meaning |
|---|---|---|
| `OpeningPacks` | S | Opening quantity of the day. |
| `OnHandPacks` | S | Closing on-hand quantity. |
| `AvailablePacks` | S | Warehouse-reported available quantity (before the cold-chain adjustment). |
| `ReservedPacks` | S | Reserved quantity. |
| `QuarantinePacks` | S | Quarantined quantity. |
| `ExpiredPacks` | S | Expired quantity as reported by the snapshot. |
| `DamagedPacks` | S | Damaged quantity. |
| `InTransitPacks` | S | Packs on shipment lines dispatched on or before the day and not yet stocked. |
| `InTransitLines` | S | Number of such lines. |
| `ValueAtCostUSD` | S | Stock value at cost. |
| `AllocatedBinCapacityPacks` | S | Bin capacity allocated to the stock. |

**Warehouse-measured outflow** (additive; **not** the same thing as demand. Phase 0 measured a correlation of 0.004 between the two, so both are published and the gap is reported as a data-integration finding.)

| Column | Add. | Meaning |
|---|---|---|
| `PickedPacks` | A | Packs picked. |
| `OutboundShippedPacks` | A | Packs shipped out. |
| `DepletionPacks` | A | Packs depleted. |
| `TransferInPacks` | A | Packs transferred in. |
| `TransferOutPacks` | A | Packs transferred out. |

**Expiry** (cumulative ladder: `NearExpiry60Packs` **includes** the 30-day packs)

| Column | Add. | Meaning |
|---|---|---|
| `ExpiredNowPacks` | S | On-hand packs with days to expiry <= 0. |
| `NearExpiry30Packs` | S | On-hand packs expiring in 1-30 days. |
| `NearExpiry60Packs` | S | On-hand packs expiring in 1-60 days. |
| `NearExpiry90Packs` | S | On-hand packs expiring in 1-90 days. |
| `NearExpiry90ValueUSD` | S | Cost value of the 1-90 day packs. |
| `MinDaysToExpiry` | N | Smallest days-to-expiry among the lots held. |
| `FEFOApplicableLots` | S | Lot rows where first-expired-first-out applies. |
| `FEFOViolationLots` | S | Of those, lot rows picked out of FEFO order. |
| `FEFOViolationPacks` | S | Packs involved in FEFO violations. |
| `FEFOCompliancePct` | N | `100 * (applicable - violations) / applicable`. NULL when none applicable. |

**Cold chain** (07 IoT, by way of batch and warehouse)

| Column | Add. | Meaning |
|---|---|---|
| `ReadingsCount` | A | Sensor readings in the warehouse's monitored zones for this medicine that day. |
| `ReadingsOutOfRange` | A | Readings outside the allowed range. |
| `MinutesOutOfRange` | A | Minutes out of range. |
| `DegreeMinutes` | A | Degrees outside range x minutes. |
| `MinTempC` | N | Lowest temperature recorded. NULL if no readings. |
| `MaxTempC` | N | Highest temperature recorded. NULL if no readings. |
| `Excursions` | A | Excursion episodes that **started** that day. |
| `ExcursionsMajor` | A | Of those, severity Major. |
| `ExcursionsCritical` | A | Of those, severity Critical. |
| `BatchesWithExcursion` | A | Distinct batches with an episode starting that day. |
| `BatchesMonitored` | A | Distinct batches with monitoring coverage that day. |
| `ColdChainFlaggedPacks` | S | On-hand packs of batches **flagged**: an excursion at or above the configured severity (Major) within the trailing 30 days, or cumulative degree-minutes above the limit (120). |
| `ColdChainFlaggedValueUSD` | S | Cost value of those packs. |
| `QuarantineCandidatePacks` | S | On-hand packs of batches with an excursion at the quarantine severity (Critical) in the window. Drives the `Quarantine & investigate` action. |
| `QuarantineCandidateValueUSD` | S | Cost value of those packs. |
| `ColdChainFlaggedBatches` | S | Distinct flagged batches. |
| `UnmonitoredZonePacks` | S | On-hand packs in storage zones that no EET device watches (24 of 84 zones are instrumented). Not flagged (no evidence either way) but counted. |
| `UnmonitoredZoneValueUSD` | S | Cost value of those packs. |
| `LotDayRows` | S | Lot-zone snapshot rows behind the stock figures. `0` means nothing is stocked. |
| `DistinctBatches` | S | Distinct batches in stock. |

**Rolling demand statistics** (windows count spine rows, which equal days because the spine is dense)

| Column | Add. | Meaning |
|---|---|---|
| `AvgDailyDemand30` | N | Mean `TotalDemandPacks` over the trailing 30 days. Always populated; use `HasEnoughHistoryFlag` to know whether to trust it. |
| `Demand30Packs` | N | Sum of `TotalDemandPacks` over the trailing 30 days. |
| `DaysObserved30` | N | Days in that window (up to 30). |
| `DemandStdDev90` | N | Sample standard deviation of daily demand over the trailing 90 days (0 if undefined). |
| `PeakDailyDemand30` | N | Highest single-day demand in the trailing 30 days. |

**Decision measures** (all non-additive; every threshold comes from `config/ai_thresholds.yaml`)

| Column | Add. | Meaning |
|---|---|---|
| `LeadTimeDays` | N | Median actual lead time from `ier.FactShipmentLine`, clamped to the configured floor and ceiling (1 and 60). |
| `AvailableForDecision` | N | `max(OnHandPacks - QuarantinePacks - ColdChainFlaggedPacks - ExpiredNowPacks, 0)`, with the two subtractions switched by the configuration. The stock a planner may actually promise. |
| `SafetyStockPacks` | N | `z * DemandStdDev90 * sqrt(LeadTimeDays)`, z = 1.645 (95 % service level). |
| `ReorderPointPacks` | N | `AvgDailyDemand30 * LeadTimeDays + SafetyStockPacks`. |
| `DaysOfCover` | N | `AvailableForDecision / AvgDailyDemand30`. NULL when there is no demand: a medicine nobody asks for is not infinitely well stocked. |
| `DaysOfCoverWithInbound` | N | The same with `InTransitPacks` added. |
| `NetworkMaxDaysOfCover` | N | Best `DaysOfCover` among the warehouses for this medicine that day. Same value on every warehouse row of the medicine-day. |
| `NetworkAvailablePacks` | N | `AvailableForDecision` summed over warehouses (key > 0) for the medicine-day. |
| `SuggestedReorderPacks` | N | `max(ReorderPoint + AvgDailyDemand30 * review_period_days - AvailableForDecision - InTransitPacks, 0)`, rounded. Review period 7 days. |
| `ExpiryWasteRiskPacks` | N | `max(NearExpiry90Packs - AvgDailyDemand30 * horizon_days, 0)`, horizon 90 days: near-expiry packs demand cannot absorb in time. |
| `ProjectedStockoutDate` | N | `FullDate + floor(AvailableForDecision / AvgDailyDemand30)`; `FullDate` itself if already out. NULL when there is no demand. |
| `IsStockoutFlag` | N | 1 when `AvailableForDecision <= 0` **and** `TotalDemandPacks > 0` that day. |
| `IsBelowReorderPointFlag` | N | 1 when `AvailableForDecision < ReorderPointPacks`. |
| `IsOverstockFlag` | N | 1 when `DaysOfCover` exceeds 90. |
| `IsExpiryRiskFlag` | N | 1 when `ExpiryWasteRiskPacks >= 1`. |
| `IsColdChainQuarantineFlag` | N | 1 when `QuarantineCandidatePacks > 0`. |
| `HasEnoughHistoryFlag` | N | 1 when at least 7 days of demand history are observed. |
| `IsCarriedFlag` | N | 1 when this warehouse has ever held or received this medicine. Slice on it: 41 of 378 medicine-warehouse pairs are never carried and would otherwise read as permanent stockouts. |
| `ActionFlag` | N | One answer per row, first match wins: `Quarantine & investigate`, `Reorder now`, `Expedite`, `Transfer`, `Push sales / redistribute`, `Reduce orders`, `OK`. Order and meaning in section 5. |
| `ActionReason` | N | The rule that fired, in words, so a tooltip explains itself. |

---

### 3.2 `mart_ai.FactMedicineMonth360` : fact 12, the monthly roll-up

**Grain:** durable medicine x warehouse x month, built from fact 11. Four
measure families have no daily equivalent and live here at month grain: hospital
forecast accuracy, OTIF, service level and the day-count KPIs.

**Key:** (`MonthKey`, `DurableMedicineKey`, `WarehouseKey`, `GrainScope`).

**Two meanings of `WarehouseKey = -1`, told apart by `GrainScope`:**

* `GrainScope = 'warehouse'`, `WarehouseKey = -1`: demand rolled up from
  fact 11's unattributable rows.
* `GrainScope = 'national'`, `WarehouseKey = -1`: the all-warehouse total for the
  medicine. Never add it to the warehouse rows. Filter on `GrainScope`, not on
  the key alone.

Semi-additive stock is taken **at the period end** (the last observed day of the
month), not summed (test AI-T8: month-end on-hand equals the daily on-hand of
the last day).

| Column | Add. | Meaning |
|---|---|---|
| `MonthKey` | | `YYYYMM`. Not a `DimDate` key. |
| `DurableMedicineKey` | | Joins `DimMedicineDurable`. |
| `WarehouseKey` | | Joins `DimWarehouse`; see above. |
| `GrainScope` | | `warehouse` or `national`. |
| `DaysInPeriod` | | Days in the month covered by the window. |
| `UnitsSoldPacks` | A | Sum of the daily measure of the same name. |
| `ReturnedPacks` | A | Sum of daily. |
| `NetSalesUSD` | A | Sum of daily. |
| `GrossMarginUSD` | A | Sum of daily. |
| `SalesTransactions` | A | Sum of daily. |
| `HospitalConsumedPacks` | A | Sum of the allocated daily values; equals 06's monthly consumption. |
| `HospitalForecastPacks` | A | Sum of daily. |
| `HospitalUnfulfilledPacks` | A | Sum of daily. |
| `TotalDemandPacks` | A | Sum of daily. |
| `ReleasedPacks` | A | Sum of daily. |
| `ShippedPacks` | A | Sum of daily. |
| `ReceivedPacks` | A | Sum of daily. |
| `ShipmentLines` | A | Sum of daily. |
| `OTIFLines` | A | Sum of daily. `OTIFLines / ShipmentLines` is the OTIF %. |
| `DepletionPacks` | A | Sum of daily. |
| `PickedPacks` | A | Sum of daily. |
| `Excursions` | A | Sum of daily. |
| `ExcursionsMajor` | A | Sum of daily. |
| `ExcursionsCritical` | A | Sum of daily. |
| `MinutesOutOfRange` | A | Sum of daily. |
| `DegreeMinutes` | A | Sum of daily. |
| `ReadingsCount` | A | Sum of daily. |
| `ReadingsOutOfRange` | A | Sum of daily. |
| `FEFOViolationLots` | A | Sum of daily lot-rows. |
| `FEFOApplicableLots` | A | Sum of daily lot-rows. |
| `StockoutDays` | A | Days in the month with `IsStockoutFlag = 1`. |
| `BelowReorderPointDays` | A | Days with `IsBelowReorderPointFlag = 1`. |
| `OverstockDays` | A | Days with `IsOverstockFlag = 1`. |
| `ExpiryRiskDays` | A | Days with `IsExpiryRiskFlag = 1`. |
| `ColdChainQuarantineDays` | A | Days with `IsColdChainQuarantineFlag = 1`. |
| `ActionRequiredDays` | A | Days whose `ActionFlag` is not `OK`. |
| `EndOnHandPacks` | S | `OnHandPacks` on the last day. On the national row, summed over warehouses. |
| `EndAvailablePacks` | S | `AvailableForDecision` on the last day. |
| `EndQuarantinePacks` | S | `QuarantinePacks` on the last day. |
| `EndInTransitPacks` | S | `InTransitPacks` on the last day. |
| `EndValueAtCostUSD` | S | `ValueAtCostUSD` on the last day. |
| `EndNearExpiry30Packs` | S | `NearExpiry30Packs` on the last day. |
| `EndNearExpiry90Packs` | S | `NearExpiry90Packs` on the last day. |
| `EndColdChainFlaggedPacks` | S | `ColdChainFlaggedPacks` on the last day. |
| `EndDaysOfCover` | N | `DaysOfCover` on the last day. National row: network cover recomputed from its own totals (`EndAvailablePacks / AvgDailyDemand`), not summed. |
| `EndReorderPointPacks` | S | Reorder point on the last day. |
| `EndSuggestedReorderPacks` | S | Suggested reorder on the last day. |
| `EndExpiryWasteRiskPacks` | S | Expiry waste risk on the last day. |
| `EndActionFlag` | N | `ActionFlag` on the last day. NULL on the national row: an action is a warehouse instruction. |
| `EndActionReason` | N | `ActionReason` on the last day; national row says it is a national roll-up. |
| `IsCarriedFlag` | N | 1 if the medicine is carried at this warehouse (max over the month). |
| `AvgDailyDemand` | N | Mean of the daily `AvgDailyDemand30` over the month. National row: sum of the warehouse means. |
| `AvgDaysOfCover` | N | Mean of the daily `DaysOfCover` over the month. National row: mean of the warehouse means. |

---

### 3.3 `mart_ai.FactBatchLifecycle` : fact 13, accumulating snapshot

**Grain:** one row per production batch (every `ier."DimBatch"` row except
`-1`). It is the only table in the mart that is **updated in place**: ai_42 uses
`INSERT OR REPLACE` against `BatchKey`, so a refresh moves batches forward
instead of rebuilding history.

Milestone date keys are `-1` until the milestone happens. A batch released
yesterday legitimately has `-1` in every later milestone; `LifecycleStage` says
how far it has got. Lags are NULL, not 0, while either of their two dates is
missing. Nothing below the shipment (SSCC18) exists in the data, so there is no
pack-level chain of custody, and 06 hospital demand carries no batch, so hospitals
cannot appear in the lifecycle.

| Column | Add. | Meaning |
|---|---|---|
| `BatchKey` | | Primary key. Joins `DimBatch` (and is the EET `LotKey`). |
| `ProductionBatchID` | | Natural batch id. |
| `ManufacturingOrderID` | | Manufacturing order that produced it. |
| `DurableMedicineKey` | | Joins `DimMedicineDurable`. |
| `MedicineKey` | | SCD2 version at manufacture. |
| `PlantKey` | | Joins `DimPlant`. |
| `WarehouseKey` | | Warehouse the batch reached; `-1` if it has not shipped. |
| `OrderDateKey` | | Milestone 1: manufacturing order placed. |
| `ActualCompletionDateKey` | | Milestone 2: manufacturing completed. |
| `BatchReleaseDateKey` | | Milestone 3: batch released. |
| `FirstDispatchDateKey` | | Milestone 4: first shipment dispatched. |
| `FirstDeliveryDateKey` | | Milestone 5: first delivery. |
| `FirstStockedDateKey` | | Milestone 6: first put away. |
| `FirstReceiptDateKey` | | First warehouse receipt (04). |
| `FirstSnapshotDateKey` | | First day in the inventory snapshot. |
| `LastSnapshotDateKey` | | Last day in the inventory snapshot. |
| `FirstSaleDateKey` | | Milestone 7: first pharmacy sale (05, through `ProductionBatchID`). |
| `LastSaleDateKey` | | Most recent pharmacy sale. |
| `FirstExcursionDateKey` | | First cold-chain excursion start (07). |
| `ExpiryDateKey` | | Expiry date. |
| `OrderToCompletionDays` | A | Days from order to completion. |
| `CompletionToReleaseDays` | A | Completion to release. |
| `ReleaseToDispatchDays` | A | Release to first dispatch. |
| `DispatchToDeliveryDays` | A | Dispatch to delivery. |
| `DeliveryToStockedDays` | A | Delivery to first stocked. |
| `ReleaseToFirstSaleDays` | A | Release to first sale. |
| `ShelfLifeRemainingAtStockDays` | N | Days of shelf life left when first stocked. |
| `PlannedQuantityPacks` | A | Planned quantity. |
| `ReleasedQuantityPacks` | A | Released quantity. |
| `RejectedQuantityPacks` | A | Rejected quantity. |
| `ShippedQuantityPacks` | A | Shipped to warehouses. |
| `ReceivedQuantityPacks` | A | Received by warehouses. |
| `SoldQuantityPacks` | A | Sold by pharmacies. |
| `CurrentOnHandPacks` | S | On hand as at the latest snapshot. |
| `ExpiredQuantityPacks` | S | Expired as at the latest snapshot. |
| `QuarantineQuantityPacks` | S | Quarantined as at the latest snapshot. |
| `TotalManufacturingCostUSD` | A | Manufacturing cost of the order. |
| `CostPerReleasedPackUSD` | N | Cost per released pack. |
| `ExcursionCount` | A | Excursion episodes over the batch's whole life. |
| `ExcursionMinutes` | A | Minutes in excursion. |
| `ExcursionDegreeMinutes` | A | Degree-minutes in excursion. |
| `WorstSeverityBand` | N | `None`, `Minor`, `Major` or `Critical`. |
| `MonitoredDays` | A | Days with sensor coverage. |
| `MilestonesComplete` | N | How many of the seven milestones (order, completion, release, dispatch, delivery, stocked, first sale) have happened. |
| `LifecycleStage` | N | `Expired`, `Selling`, `In stock`, `Delivered, not stocked`, `In transit`, `Released`, `Manufactured`, `Ordered` or `Unknown`, the furthest stage reached (expiry wins). |
| `IsExpiredFlag` | N | 1 when the expiry date is on or before the last day of the window. |
| `IsFullyShippedFlag` | N | 1 when shipped >= released (and released > 0). |
| `RecallExposureFlag` | N | 1 when the worst excursion is Major or Critical **and** packs have been sold. These are the batches a recall has to chase. |
| `BatchStatus` | | From `DimBatch`. |
| `QualityTestStatus` | | From `DimBatch`. |
| `last_refreshed_at` | | When this row was last written. |

---

### 3.4 `mart_ai.BridgeRecallImpact` : fact 14, the recall bridge

**Grain:** excursion episode x batch x warehouse x pharmacy x sale day (and sale
medicine version). **Factless**: the row's reason to exist is the link "this
cold-chain episode touched this batch, and packs from it were sold at this
pharmacy on this day". The exposure is carried as additive measures.

Only episodes at **Major or Critical** severity are included, and only sales on
or after the episode's start day (a sale before the episode is not exposed by
it; those packs are counted separately as `PriorSalePacks` on the summary).
Possible only because the sales fact carries `ProductionBatchID` (conformance
fix F1). Hospitals cannot appear, as 06 has no batch.

| Column | Add. | Meaning |
|---|---|---|
| `ExcursionKey` | | The episode. Joins `eet.FactExcursion`. |
| `BatchKey` | | The batch. Joins `DimBatch`. |
| `ProductionBatchID` | | Natural batch id (degenerate). |
| `DurableMedicineKey` | | Joins `DimMedicineDurable`. |
| `SaleMedicineKey` | | SCD2 medicine version on the sale. |
| `ExcursionMedicineKey` | | SCD2 medicine version recorded on the excursion. |
| `WarehouseKey` | | Warehouse where the excursion happened. |
| `PharmacyKey` | | Pharmacy that sold the packs. Joins `DimPharmacy`. |
| `SaleDateKey` | | Day of the sale. |
| `EpisodeStartDateKey` | | Day the episode started. |
| `EpisodeEndDateKey` | | Day the episode ended. |
| `SeverityKey` | | Joins `DimSeverity`. |
| `SeverityBand` | | `Major` or `Critical`. |
| `BreachKindKey` | | Kind of breach (too warm, too cold, ...). |
| `ZoneKey` | | Storage zone. |
| `VehicleKey` | | Vehicle, when the episode was in transit. |
| `CarrierKey` | | Carrier, when in transit. |
| `DeviceKey` | | Sensor that recorded it. |
| `DurationMinutes` | | Episode duration. |
| `DegreeMinutes_Episode` | | Degrees outside range x minutes for the episode. |
| `PeakDeviationC` | | Worst deviation from range, degrees C. |
| `AlertedFlag` | | Whether an alert was raised. |
| `ExpiryDate` | | Batch expiry date. |
| `BatchStatus` | | Batch status. |
| `ExposedPacks` | A | Packs of the batch sold at that pharmacy that day, on or after the episode. |
| `ExposedNetSalesUSD` | A | Net sales value of those packs. |
| `ExposedTransactions` | A | Sales lines. |
| `DaysAfterEpisode` | N | Days from episode start to the sale. |
| `LinkCount` | A | Always 1: the factless fact's count. |

### 3.5 `mart_ai.recall_episode_summary`

**Grain:** one row per episode that has at least one exposed sale. Materialised
from the view `ai.v_recall_episode_summary` because `publish_mart` copies base
tables only.

| Column | Add. | Meaning |
|---|---|---|
| `ExcursionKey` | | The episode. |
| `BatchKey` | | The batch. |
| `ProductionBatchID` | | Natural batch id. |
| `DurableMedicineKey` | | Joins `DimMedicineDurable`. |
| `WarehouseKey` | | Warehouse of the excursion. |
| `SeverityBand` | | `Major` or `Critical`. |
| `EpisodeStartDateKey` | | Day the episode started. |
| `PharmaciesAffected` | A | Distinct pharmacies that sold exposed packs. |
| `SaleDaysAffected` | A | Distinct sale days. |
| `ExposedPacks` | A | Packs sold on or after the episode. |
| `ExposedNetSalesUSD` | A | Their net sales value. |
| `ExposedTransactions` | A | Their sales lines. |
| `FirstSaleDaysAfterEpisode` | N | Shortest gap from episode to a sale. |
| `LastSaleDaysAfterEpisode` | N | Longest gap. |
| `PriorSalePacks` | A | Packs of the batch sold **before** the episode. Not exposure; kept apart on purpose. |
| `StillInStockPacks` | S | Packs of the batch still on hand now (from `FactBatchLifecycle`). |
| `LifecycleStage` | N | The batch's stage now. |

---

## 4. Supporting tables

### 4.1 `mart_ai.DimMedicineDurable` : the durable-key dimension

One row per `MedicineID` (63 medicines, 73 SCD2 versions) plus the `-1` Unknown
member. Only `PresClass` and the SCD2 bookkeeping differ between a medicine's
versions, so every other attribute is unambiguous on the durable row.

| Column | Meaning |
|---|---|
| `DurableMedicineKey` | Surrogate key, dense rank of `MedicineID`. `-1` = Unknown. |
| `MedicineID` | The durable natural key. |
| `InternalSKU` | SCD2 natural key of `DimMedicine`. |
| `GTIN14` | Global trade item number. |
| `MedName` | Medicine name. |
| `TherapeuticClass` | Therapeutic class. |
| `DiseaseCategory` | Disease category. |
| `ICD10Category` | ICD-10 category. |
| `DosageStrength` | Dosage strength. |
| `Route` | Route of administration. |
| `PackSize` | Pack size. |
| `BaseUOM` | Base unit of measure. |
| `ColdChainFlag` | `Y` if the medicine needs the cold chain. |
| `ControlledMedFlag` | `Y` if it is a controlled medicine. |
| `ShelfLife` | Shelf life as in the source. |
| `VersionCount` | How many SCD2 versions exist. |
| `CurrentMedicineKey` | The `IsCurrent = 'Y'` version. |
| `CurrentPresClass` | Prescription class as of now (the SCD2-tracked attribute). |
| `CurrentProductStatus` | Product status as of now. |

### 4.2 `mart_ai.BridgeMedicineVersion`

Resolves every `MedicineKey` to its durable key and validity window. Every
integrated fact gets its `DurableMedicineKey` through this table, so the mapping
is defined in one place.

| Column | Meaning |
|---|---|
| `MedicineKey` | SCD2 surrogate key. `-1` = Unknown. |
| `DurableMedicineKey` | Durable key it belongs to. |
| `MedicineID` | Natural key. |
| `PresClass` | Prescription class of this version. |
| `ProductStatus` | Product status of this version. |
| `EffectiveFrom` | First day this version applies. |
| `EffectiveTo` | Last day (`9999-12-31` for the current version). |
| `IsCurrent` | `Y` for the current version. |

### 4.3 `mart_ai.Spine360`

The dense skeleton of fact 11: every day in the window x every active durable
medicine x every warehouse (including `-1`). The biggest table in the mart; the
dashboards read the aggregates, not this.

| Column | Meaning |
|---|---|
| `DateKey` | Day, `YYYYMMDD`. |
| `FullDate` | The same day as a date. |
| `DurableMedicineKey` | Active medicine. |
| `WarehouseKey` | Warehouse, including `-1`. |

### 4.4 Conformed dimension copies

`ai_02` copies the shared dimensions into `ai` so every integrated fact and
every BI join resolves inside one schema. Columns are identical to the source;
see that mart's design document.

| `mart_ai` table | Copied from | Described in |
|---|---|---|
| `DimDate`, `DimMedicine` (SCD2), `DimLocation`, `DimPharmacy`, `DimHospital` | `sdi` | `docs/phase1_sdi_design.md` |
| `DimWarehouse`, `DimBatch`, `DimPlant`, `DimCarrier` | `ier` | `docs/ier_design.md` |
| `DimSeverity`, `DimVehicle` | `eet` | `docs/eet_design.md` |

### 4.5 `mart_ai.thresholds_in_force`

One row per transform run: exactly which numbers produced the decisions in the
tables above. **One column per scalar leaf of `config/ai_thresholds.yaml`**,
named by its leaf key (for example `overstock_days`, `z_score`,
`review_period_days`, `horizon_days`, `min_surplus_days_of_cover`), plus:

| Column | Meaning |
|---|---|
| `computed_lead_time_days` | Median actual lead time measured from `ier.FactShipmentLine`, clamped to the configured floor and ceiling. |
| `min_date_key` | First day of the snapshot window. |
| `max_date_key` | Last day of the snapshot window (the "as of" day of the aggregates). |
| `storage_zones_total` | Storage zones in IER. |
| `instrumented_zones_total` | Zones that EET devices watch. |
| `instrumented_zone_pct` | Their share, 0-100. |

The leaf columns follow the YAML, so this dictionary does not list them; the
YAML comments are their definition. Change a number there, rerun
`ai_transform`, and this table, the facts and every report move together.

---

## 5. How `ActionFlag` is decided

Evaluated top to bottom; the first match wins, so every medicine-warehouse-day
has exactly one flag (test AI-T9 checks the CASE against the order in the YAML).
Safety first, then stock, then money.

| # | `ActionFlag` | Fires when |
|---|---|---|
| 1 | `Quarantine & investigate` | `QuarantineCandidatePacks > 0`: a Critical excursion sits on stock that is still sellable. |
| 2 | `Reorder now` | `AvailableForDecision + InTransitPacks < ReorderPointPacks` and demand > 0: not enough on hand and not enough coming. |
| 3 | `Expedite` | `AvailableForDecision < ReorderPointPacks` and demand > 0: the inbound covers it, it needs to arrive sooner. |
| 4 | `Transfer` | `DaysOfCover <= 7` here while another warehouse holds `>= 120` days of cover and the network has `>= 50` packs available. |
| 5 | `Push sales / redistribute` | `ExpiryWasteRiskPacks >= 1`. |
| 6 | `Reduce orders` | `DaysOfCover > 90`. |
| 7 | `OK` | None of the above. |

Thresholds are the defaults in `config/ai_thresholds.yaml`; they are not
constants in the SQL.

---

## 6. Aggregates (what the dashboards read)

Derived from facts 11-14, never computed independently, so an aggregate cannot
drift from the fact it summarises. Columns marked "= fact" carry the same
meaning as the same-named column in section 3.1 or 3.2.

### 6.1 `mart_ai.agg_360_medicine_status`

**Grain:** one row per durable medicine x warehouse on the **latest day** of the
window. The Overview and Action List pages.

| Column | Meaning |
|---|---|
| `DateKey` | The latest day, `YYYYMMDD`. |
| `FullDate` | The same day as a date. |
| `DurableMedicineKey` | Medicine key. |
| `MedicineID` | Natural key (from `DimMedicineDurable`). |
| `MedName` | Medicine name. |
| `TherapeuticClass` | Therapeutic class. |
| `DiseaseCategory` | Disease category. |
| `ColdChainFlag` | `Y`/`N`. |
| `ControlledMedFlag` | `Y`/`N`. |
| `CurrentPresClass` | Prescription class now. |
| `WarehouseKey` | Warehouse key; `-1` = not attributable. |
| `WarehouseID` | Warehouse natural key. |
| `WarehouseName` | Warehouse name. |
| `ColdChainCapableFlag` | Whether the warehouse has cold-chain capability. |
| `ColdZoneCount` | Number of cold zones in the warehouse. |
| `OnHandPacks` | = fact |
| `AvailableForDecision` | = fact |
| `QuarantinePacks` | = fact |
| `InTransitPacks` | = fact |
| `ValueAtCostUSD` | = fact |
| `AvgDailyDemand30` | = fact |
| `Demand30Packs` | = fact |
| `DaysObserved30` | = fact |
| `DemandStdDev90` | = fact |
| `SafetyStockPacks` | = fact |
| `ReorderPointPacks` | = fact |
| `DaysOfCover` | = fact |
| `DaysOfCoverWithInbound` | = fact |
| `NetworkMaxDaysOfCover` | = fact |
| `SuggestedReorderPacks` | = fact |
| `ProjectedStockoutDate` | = fact |
| `NearExpiry30Packs` | = fact |
| `NearExpiry90Packs` | = fact |
| `NearExpiry90ValueUSD` | = fact |
| `MinDaysToExpiry` | = fact |
| `ExpiryWasteRiskPacks` | = fact |
| `FEFOCompliancePct` | = fact |
| `ColdChainFlaggedPacks` | = fact |
| `ColdChainFlaggedValueUSD` | = fact |
| `QuarantineCandidatePacks` | = fact |
| `QuarantineCandidateValueUSD` | = fact |
| `UnmonitoredZonePacks` | = fact |
| `UnmonitoredZoneValueUSD` | = fact |
| `IsStockoutFlag` | = fact |
| `IsBelowReorderPointFlag` | = fact |
| `IsOverstockFlag` | = fact |
| `IsExpiryRiskFlag` | = fact |
| `IsColdChainQuarantineFlag` | = fact |
| `HasEnoughHistoryFlag` | = fact |
| `IsCarriedFlag` | = fact |
| `ActionFlag` | = fact |
| `ActionReason` | = fact |
| `ActionValueUSD` | The money the action is about: quarantine value for `Quarantine & investigate`, near-expiry value for `Push sales / redistribute`, stock value otherwise. |
| `ActionPriority` | Rank of the flag (1 = most urgent) from the configured order. |

### 6.2 `mart_ai.agg_supply_demand_month`

**Grain:** one row per durable medicine x warehouse x month (including the
`national` rows), from fact 12.

| Column | Meaning |
|---|---|
| `MonthKey` | `YYYYMM`. |
| `DurableMedicineKey` | Medicine key. |
| `MedicineID` | Natural key. |
| `MedName` | Medicine name. |
| `TherapeuticClass` | Therapeutic class. |
| `ColdChainFlag` | `Y`/`N`. |
| `WarehouseKey` | Warehouse key; `-1` with `GrainScope`. |
| `GrainScope` | `warehouse` or `national`. |
| `WarehouseID` | Warehouse natural key. NULL on national rows. |
| `WarehouseName` | Warehouse name. NULL on national rows. |
| `UnitsSoldPacks` | = fact 12 |
| `HospitalConsumedPacks` | = fact 12 |
| `TotalDemandPacks` | = fact 12 |
| `HospitalForecastPacks` | = fact 12 |
| `HospitalUnfulfilledPacks` | = fact 12 |
| `ReleasedPacks` | = fact 12 |
| `ShippedPacks` | = fact 12 |
| `ReceivedPacks` | = fact 12 |
| `DepletionPacks` | = fact 12 |
| `PickedPacks` | = fact 12 |
| `EndOnHandPacks` | = fact 12 |
| `EndAvailablePacks` | = fact 12 |
| `EndInTransitPacks` | = fact 12 |
| `EndValueAtCostUSD` | = fact 12 |
| `EndDaysOfCover` | = fact 12 |
| `StockoutDays` | = fact 12 |
| `BelowReorderPointDays` | = fact 12 |
| `OverstockDays` | = fact 12 |
| `ExpiryRiskDays` | = fact 12 |
| `ActionRequiredDays` | = fact 12 |
| `DaysInPeriod` | = fact 12 |
| `ShipmentLines` | = fact 12 |
| `OTIFLines` | = fact 12 |
| `SupplyDemandRatio` | `ReceivedPacks / TotalDemandPacks`. NULL if no demand. |
| `OutflowDemandRatio` | `DepletionPacks / TotalDemandPacks`. Published next to the ratio above because the two disagree; that gap is a **finding** about the independently generated sources, not a KPI target. |
| `ForecastAccuracyPct` | `100 * (1 - abs(forecast - consumed) / consumed)` on 06's own forecast and consumption. NULL if nothing consumed. |
| `OTIFPct` | `100 * OTIFLines / ShipmentLines`. |
| `StockoutDayPct` | `100 * StockoutDays / DaysInPeriod`. |
| `ServiceLevelPct` | `100 * (DaysInPeriod - StockoutDays) / DaysInPeriod`. |

### 6.3 `mart_ai.agg_expiry_waste_vs_velocity`

**Grain:** durable medicine x warehouse on the latest day, for pairs with stock
or expiry exposure. Answers "will it sell before it expires?".

| Column | Meaning |
|---|---|
| `DateKey` | The latest day. |
| `FullDate` | The same day as a date. |
| `DurableMedicineKey` | Medicine key. |
| `MedicineID` | Natural key. |
| `MedName` | Medicine name. |
| `TherapeuticClass` | Therapeutic class. |
| `ColdChainFlag` | `Y`/`N`. |
| `ShelfLife` | Shelf life as in the source. |
| `WarehouseKey` | Warehouse key. |
| `WarehouseID` | Warehouse natural key. |
| `WarehouseName` | Warehouse name. |
| `OnHandPacks` | = fact |
| `AvailableForDecision` | = fact |
| `ValueAtCostUSD` | = fact |
| `ExpiredNowPacks` | = fact |
| `NearExpiry30Packs` | = fact |
| `NearExpiry60Packs` | = fact |
| `NearExpiry90Packs` | = fact |
| `NearExpiry90ValueUSD` | = fact |
| `MinDaysToExpiry` | = fact |
| `AvgDailyDemand30` | = fact |
| `ExpectedDemand30Packs` | `AvgDailyDemand30 * 30`: what demand can absorb before the 30-day horizon closes. |
| `ExpectedDemand60Packs` | `AvgDailyDemand30 * 60`. |
| `ExpectedDemand90Packs` | `AvgDailyDemand30 * 90`. |
| `Waste30RiskPacks` | `max(NearExpiry30Packs - ExpectedDemand30, 0)`. |
| `Waste60RiskPacks` | `max(NearExpiry60Packs - ExpectedDemand60, 0)`. |
| `Waste90RiskPacks` | = fact `ExpiryWasteRiskPacks`. |
| `Waste90RiskValueUSD` | `Waste90RiskPacks` x average cost per on-hand pack. |
| `FEFOApplicableLots` | = fact |
| `FEFOViolationLots` | = fact |
| `FEFOViolationPacks` | = fact |
| `FEFOCompliancePct` | = fact |
| `DistinctBatches` | = fact |
| `DaysOfCover` | = fact |
| `IsExpiryRiskFlag` | = fact |
| `ActionFlag` | = fact |

### 6.4 `mart_ai.agg_coldchain_stock_impact`

**Grain:** month x warehouse x durable medicine, with the pharmacies reached
through the recall bridge. Only a constellation can build it. "Peak" columns are
the **highest day** in the month (a balance, so never summed across days).

| Column | Meaning |
|---|---|
| `MonthKey` | `YYYYMM`. |
| `WarehouseKey` | Warehouse key. |
| `DurableMedicineKey` | Medicine key. |
| `Excursions` | Excursion episodes started in the month. |
| `ExcursionsMajor` | Of those, Major. |
| `ExcursionsCritical` | Of those, Critical. |
| `MinutesOutOfRange` | Minutes out of range. |
| `DegreeMinutes` | Degree-minutes out of range. |
| `ReadingsCount` | Sensor readings. |
| `ReadingsOutOfRange` | Readings out of range. |
| `MinTempC` | Lowest temperature in the month. |
| `MaxTempC` | Highest temperature in the month. |
| `PeakColdChainFlaggedPacks` | Highest daily `ColdChainFlaggedPacks`. |
| `PeakColdChainFlaggedValueUSD` | Highest daily flagged value. |
| `PeakQuarantineCandidatePacks` | Highest daily quarantine-candidate packs. |
| `PeakQuarantineCandidateValueUSD` | Highest daily quarantine-candidate value. |
| `PeakUnmonitoredZonePacks` | Highest daily unmonitored-zone packs. |
| `PeakUnmonitoredZoneValueUSD` | Highest daily unmonitored-zone value. |
| `QuarantineFlagDays` | Days with `IsColdChainQuarantineFlag = 1`. |
| `PeakBatchesMonitored` | Highest daily monitored-batch count. |
| `PeakDistinctBatches` | Highest daily distinct-batch count. |
| `MedicineID` | Natural key. |
| `MedName` | Medicine name. |
| `TherapeuticClass` | Therapeutic class. |
| `ColdChainFlag` | `Y`/`N`. |
| `WarehouseID` | Warehouse natural key. |
| `WarehouseName` | Warehouse name. |
| `ColdChainCapableFlag` | Whether the warehouse is cold-chain capable. |
| `ExposedEpisodes` | Distinct excursion episodes that started in the month and reached a pharmacy sale (0 if none). |
| `PharmaciesAffected` | Distinct pharmacies that sold exposed packs. |
| `ExposedPacks` | Exposed packs sold. |
| `ExposedNetSalesUSD` | Their net sales value. |
| `OutOfRangeReadingPct` | `100 * ReadingsOutOfRange / ReadingsCount`. |

### 6.5 `mart_ai.agg_action_summary_day`

**Grain:** one row per day x `ActionFlag`. Small; the table a refresh-over-refresh
comparison needs.

| Column | Meaning |
|---|---|
| `DateKey` | Day, `YYYYMMDD`. |
| `FullDate` | The same day as a date. |
| `ActionFlag` | The action. |
| `ActionPriority` | Rank from the configured order (99 if unknown). |
| `PairCount` | Medicine-warehouse pairs with this flag that day. |
| `MedicineCount` | Distinct medicines among them. |
| `WarehouseCount` | Distinct warehouses among them. |
| `ValueAtCostUSD` | Stock value of those pairs. |
| `AvailablePacks` | `AvailableForDecision` summed. |
| `SuggestedReorderPacks` | Summed. |
| `ExpiryWasteRiskPacks` | Summed. |
| `QuarantineCandidatePacks` | Summed. |
| `NearExpiry90ValueUSD` | Summed. |
| `StockoutPairs` | Pairs with `IsStockoutFlag = 1`. |
| `BelowReorderPointPairs` | Pairs with `IsBelowReorderPointFlag = 1`. |
| `OverstockPairs` | Pairs with `IsOverstockFlag = 1`. |

---

## 7. Power BI / Grafana views (`mart_ai.v_ai_*`)

Postgres-only views over the aggregates, the contract the report and dashboards
use. They pass through the columns of the table they wrap, so only what they
**add** is listed. Their `snake_case` columns are the BI-friendly additions.
`bi_reader` has `SELECT` on all of them.

| View | Reads | Adds |
|---|---|---|
| `v_ai_action_list` | `agg_360_medicine_status` | Selected columns only, plus `warehouse_label` (`Not attributable to a warehouse` for key <= 0). |
| `v_ai_overview_kpi` | `agg_360_medicine_status` | One row of headline KPIs: `as_of_date`, `pairs_tracked`, `medicines_tracked`, `warehouses_tracked`, `stockout_pairs`, `below_reorder_pairs`, `overstock_pairs`, `expiry_risk_pairs`, `quarantine_pairs`, `action_required_pairs`, `stock_value_usd`, `overstock_value_usd`, `near_expiry_90_value_usd`, `quarantine_value_usd`, `unmonitored_zone_value_usd`, `suggested_reorder_packs`, `expiry_waste_risk_packs`, `avg_days_of_cover`, `in_stock_pct`. |
| `v_ai_supply_demand` | `agg_supply_demand_month` | `month_start` (date), `warehouse_label` (`All warehouses` for national rows). |
| `v_ai_expiry_risk` | `agg_expiry_waste_vs_velocity` | `expiry_bucket` (`Expired`, `0-30 days`, `31-60 days`, `61-90 days`, `>90 days`), `waste_verdict` (`At risk` / `Will sell`). |
| `v_ai_coldchain_impact` | `agg_coldchain_stock_impact` | `month_start`. |
| `v_ai_recall_exposure` | `recall_episode_summary` | `episode_start_date`, plus medicine and warehouse names from the dimensions. |
| `v_ai_batch_lifecycle` | `FactBatchLifecycle` | Medicine and warehouse names, `unsold_packs` (`max(released - sold, 0)`), `on_hand_value_usd` (`on hand x cost per pack`). |
| `v_ai_action_trend` | `agg_action_summary_day` | `value_at_cost_usd` and `near_expiry_90_value_usd` rounded to cents. |
| `v_ai_refresh_status` | `meta.pipeline_run` | The latest successful `ai_transform`: `etl_batch_id`, `refresh_label`, `started_at`, `finished_at`, `status`. |

---

## 8. Orchestration logs (`meta`, written by `ai_master`)

Created by `sql/postgres/18_meta_ai.sql`. They live in schema `meta`, not
`mart_ai`, and are what the observability dashboard reads. Airflow's own
metadata database is SQLite, which Grafana cannot read, so these tables exist.

### `meta.task_event_log` : one row per task attempt

| Column | Meaning |
|---|---|
| `task_event_id` | Surrogate key. |
| `dag_id`, `task_id`, `run_id` | Which task of which run. |
| `try_number` | Attempt number; `UP_FOR_RETRY` then a higher try shows a retry. |
| `state` | `SUCCESS`, `FAILED`, `UP_FOR_RETRY` or `SKIPPED`. |
| `started_at`, `ended_at`, `duration_sec` | Timing. |
| `pool` | Airflow pool used (for example `duckdb_writer`). |
| `mart`, `period` | Mart and business month the run was for. |
| `notes` | Free text. |
| `logged_at` | When the row was written. |

### `meta.dag_run_log` : one row per DAG run

| Column | Meaning |
|---|---|
| `dag_run_log_id` | Surrogate key. |
| `dag_id`, `run_id` | The run (unique together). |
| `state` | `SUCCESS` or `FAILED`. |
| `started_at`, `ended_at`, `duration_sec` | Timing. |
| `tasks_total`, `tasks_succeeded`, `tasks_failed`, `tasks_retried` | Task counts. |
| `mart`, `period` | Mart and business month. |
| `logged_at` | When the row was written. |

### `meta.sla_log` : one row per SLA check

Written by `ai_master.check_sla` (and by the DeadlineAlert callback), against
`config/ai_sla.yaml`. A breach is a recorded fact, not a pipeline failure.

| Column | Meaning |
|---|---|
| `sla_log_id` | Surrogate key. |
| `checked_at` | When the check ran. |
| `scope` | `dag` (whole run), `task` or `freshness` (age of a source's newest data, measured from the end of the requested period). |
| `target` | The DAG id, `dag_id.task_id`, or source table checked. |
| `threshold_sec` | The limit, in seconds. |
| `actual_sec` | What was measured. |
| `breached` | Whether it exceeded the limit. |
| `mart`, `period` | Mart and business month. |
| `notes` | Why, for rehearsal breaches. |

---

## 9. Known behaviours worth knowing

* **`DaysOfCover` is NULL only when there is no demand**, not when history is
  short. `config/ai_thresholds.yaml` says a short history makes it NULL; the SQL
  always computes it and exposes `HasEnoughHistoryFlag` so the BI layer decides.
  Filter on the flag when the first weeks of a new medicine matter.
* **`IsStockoutFlag` needs demand on the day.** A medicine at zero stock that
  nobody asked for that day is not a stockout; it is quiet.
* **`ai` base tables and `mart_ai` are the same size** after every run (test
  AI-T12). If `parity_mart_ai` fails, `mart_ai` is not trustworthy until the next
  clean run.
* **The aggregates "as of" day** is `thresholds_in_force.max_date_key`: the last
  day of the IER inventory snapshot, not the last day of the requested period if
  they differ.
