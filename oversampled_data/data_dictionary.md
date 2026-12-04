# Oversampled data — data dictionary

This folder holds the **generator output** for the refresh demos — the synthetic
"new month" CSVs produced by [`generator/generate.py`](../generator/generate.py) for
Phase 1 (SDI, WBS 2.1) and by
[`generator/ier_generate.py`](../generator/ier_generate.py) for Phase 2 (IER, WBS 2.1b).
These are *not* the seven original source files; they are appended to history so the
warehouse and dashboards visibly step forward on a refresh.

Sections **1–3** cover the Phase 1 files (01 / 05 / 06, `sdi` mart); sections **4–6**
cover the Phase 2 files (02 / 03 / 04, `ier` mart); section **7** explains how each
generator works.

> The **design source of truth** is the hand-edited workbook
> [`Milestone-1-Deliverables/Milestone.1.SDI.DWH.Excel.xlsx`](../Milestone-1-Deliverables/Milestone.1.SDI.DWH.Excel.xlsx)
> (never modified or regenerated); [`docs/phase1_sdi_design.md`](../docs/phase1_sdi_design.md)
> is its text companion.

Files in this folder:

| File | Source family | Data rows | Grain |
| --- | --- | ---: | --- |
| `01_master_data__gen_2026-01.20261115T200834.csv` | 01 medicine master | 63 | 1 medicine |
| `05_pharmacy_sales_data__gen_2026-01.20261115T200835.csv` | 05 pharmacy sales | 13,894 (13,889 valid + 5 bad) | 1 sales transaction |
| `06_hospital_demand_data__gen_2026-01.20261115T200834.csv` | 06 hospital demand | 756 | 1 hospital × medicine × month |

Phase 2 adds three more families. The IER files are **not committed here** — `04` alone is
~1.1 MB per refresh month — but they are produced by the same mechanism and archived to
`archive/` with the same stamp, so the naming below is what you will find there:

| File | Source family | Data rows (`2026-01`) | Grain |
| --- | --- | ---: | --- |
| `02_manufacturing_data__gen_<period>.csv` | 02 manufacturing | 24 (+1 bad) | 1 manufacturing order = 1 production batch |
| `03_manufacturer_delivery_data__gen_<period>.csv` | 03 manufacturer delivery | 42 (+1 bad) | 1 shipment line |
| `04_warehouse_data__gen_<period>.csv` | 04 warehouse | 4,259 (+0 bad) | 1 warehouse lot × snapshot date |

The `__gen_<period>` suffix marks a generated file; the trailing
`.<timestamp>` is the archive stamp added when the file-watcher moved it out of
`landing/` after ingestion. The column layout, text formats, GTIN-14 leading
zero and date formats are **byte-identical** to the real source files, so the
ingestion and validation layers treat them exactly like real data.

**Validation rule IDs** reference the rulebooks: `M*`, `S*`, `H*` (Phase 1) in
[`docs/phase1_sdi_design.md`](../docs/phase1_sdi_design.md) §4; `B*`, `D*`, `W*` (Phase 2)
in [`docs/ier_design.md`](../docs/ier_design.md) §7. Action is
**REJECT** (row quarantined in `ods.rejected_rows`, never enters the mart) or
**WARN** (row loads, a per-rule tally logged to `meta.dq_log`).

---

## 1. `01_master_data__gen_2026-01` — medicine master

One row per medicine. Feeds `DimMedicine` (conformed, **SCD Type 2 on `PrescriptionClass`
and `ProductStatus` only**). A change in either closes the old version and opens a new
current one; prices are **Type 1** (overwritten, and copied per sale onto the fact).

| # | Column | Type | Meaning | Example | Rule |
| ---: | --- | --- | --- | --- | --- |
| 1 | `MedicineID` | text (code) | Business key of the medicine | `MED001` | **M1** (not empty, unique) |
| 2 | `InternalSKU` | text (code) | Internal stock-keeping unit | `SKU-01-0001` | — |
| 3 | `GTIN14` | text (14 digits) | Global Trade Item Number, leading zero preserved | `09506000000015` | **M6** (digits only, ≤14, zero-padded) |
| 4 | `GenericName` | text | Non-proprietary drug name | `Metformin` | — (Type 1 attribute) |
| 5 | `FictionalBrandName` | text | Brand name | `ClariMetform01` | — |
| 6 | `DiseaseCategory` | text | Disease area treated | `Diabetes Mellitus` | — |
| 7 | `ICD10Category` | text (code) | ICD-10 disease code | `E11` | — |
| 8 | `ATCCode` | text (code) | WHO Anatomical Therapeutic Chemical code | `A10BA02` | — |
| 9 | `TherapeuticClass` | text | Pharmacological class | `Biguanide` | — |
| 10 | `DosageForm` | text | Physical form | `Tablet` | — |
| 11 | `Strength` | text | Dose strength | `500 mg` | — |
| 12 | `RouteOfAdministration` | text | How it is given | `Oral` | — |
| 13 | `PackSize` | integer | Units per pack | `30` | — |
| 14 | `BaseUnitOfMeasure` | text | Base unit | `pack` | — |
| 15 | `PrescriptionClass` | text (enum) | Prescription / OTC | `Prescription` | **M5** (∈ {Prescription, OTC}) |
| 16 | `ControlledMedicineFlag` | text (Y/N) | Controlled substance? | `N` | **M5** (Y/N only) |
| 17 | `ColdChainFlag` | text (Y/N) | Cold-chain medicine? | `N` | **M5** (Y/N only) |
| 18 | `StorageMinTempC` | numeric (°C) | Min storage temperature | `15` | **M4** (`min` < `max`) |
| 19 | `StorageMaxTempC` | numeric (°C) | Max storage temperature | `25` | **M4** (`min` < `max`) |
| 20 | `MaxHumidityPct` | numeric (%) | Max storage humidity | `65` | — |
| 21 | `ShelfLifeMonths` | integer | Shelf life in months | `24` | — |
| 22 | `MinimumRemainingShelfLifeDays` | integer | Min remaining shelf life at dispatch | `270` | — |
| 23 | `PrimarySupplierID` | text (code) | Primary supplier | `SUP001` | — |
| 24 | `PrimaryPlantID` | text (code) | Primary manufacturing plant | `PLT02` | — |
| 25 | `ManufacturingLeadTimeDays` | integer | Lead time to manufacture | `21` | — |
| 26 | `StandardBatchSizePacks` | integer | Standard batch size | `15000` | — |
| 27 | `SafetyStockDays` | integer | Safety stock cover | `35` | — |
| 28 | `ReorderReviewCycleDays` | integer | Reorder review cadence | `7` | — |
| 29 | `UnitManufacturingCostUSD` | numeric (USD) | Unit manufacturing cost | `0.55` | **M2** (>0), **M3** (≤ wholesale, WARN) |
| 30 | `WholesalePriceUSD` | numeric (USD) | Wholesale price | `2.2` | **M2** (>0), **M3** (cost ≤ this ≤ RRP, WARN) |
| 31 | `RecommendedRetailPriceUSD` | numeric (USD) | Recommended retail price → `FactPharmacySales.ListTradePrice` (copied per sale; **Type 1** in DimMedicine) | `2.9` | **M2** (>0), **M3** (≥ wholesale, WARN) |
| 32 | `ProductStatus` | text (enum) | Lifecycle status | `Active` | — |
| 33 | `EffectiveFromDate` | date (YYYY-MM-DD) | First valid-from of SCD2 | `2023-01-01` | — |
| 34 | `SourceSystem` | text | Originating system | `ERP_PRODUCT_MASTER` | — |

---

## 2. `05_pharmacy_sales_data__gen_2026-01` — pharmacy sales

One row per sales transaction. Feeds `FactPharmacySales` (**transaction fact**, grain = one
`SalesTransactionID`). IDs continue the historical sequence; `SalesDate` is spread across the
new month and `BatchExpiryDate` is pushed into the future so nothing is sold expired.
(The junk dimensions of the old model were removed; low-cardinality flags are either kept as
degenerate columns — `CustomerSegment` — or dropped.)

| # | Column | Type | Meaning | Example | Rule |
| ---: | --- | --- | --- | --- | --- |
| 1 | `SalesTransactionID` | text (code) | Transaction business key (degenerate dim) | `SALE-000500001` | **S1** (not empty, unique, not already loaded) → REJECT |
| 2 | `SalesDate` | date (YYYY-MM-DD) | Date of sale | `2026-01-05` | **S4** (valid date, 2023-01-01…run date) → REJECT |
| 3 | `SalesTimestampUTC` | timestamp (ISO-8601 Z) | Sale timestamp | `2026-01-05T14:05:35Z` | **S5** (date part = `SalesDate`, WARN) |
| 4 | `SalesChannel` | text (enum) | Source channel; part of the `DimPharmacy` grain `(PharmacyID, SalesChannel)` | `Ecommerce` | **S16** (known value, WARN) |
| 5 | `PharmacyID` | text (code) | Selling pharmacy (→ `DimPharmacy`) | `PHR013` | **S3** (not empty) → REJECT |
| 6 | `PharmacyGLN` | text (13 digits) | Pharmacy Global Location Number | `0950600300133` | — |
| 7 | `PharmacyName` | text | Pharmacy name | `WellSpring Pharmacy 13` | — |
| 8 | `PharmacyType` | text (enum) | Pharmacy type | `Chain Pharmacy` | **S15** (vs `HospitalID`, WARN), **S16** |
| 9 | `HospitalID` | text (code) | Hospital, if a hospital-pharmacy sale (else empty) | *(empty)* | **S15** (filled ⇔ Hospital Pharmacy, WARN) |
| 10 | `PharmacyCity` | text | Pharmacy city | `San Diego` | — |
| 11 | `PharmacyState` | text | Pharmacy state | `CA` | — |
| 12 | `CountryCode` | text (ISO-2) | Country | `US` | — |
| 13 | `PharmacyOrderID` | text (code) | Order ID (degenerate dim) | `PHO-0001683` | — |
| 14 | `PharmacyDeliveryID` | text (code) | Delivery ID (degenerate dim) | `PHD-0001683` | — |
| 15 | `PharmacyDeliveryDate` | date (YYYY-MM-DD) | Delivery date to pharmacy | `2023-12-12` | **S12** (≤ `SalesDate`, WARN) |
| 16 | `DeliveryQuantityPacks` | integer | Packs in the delivery (belongs to delivery; dropped from fact) | `2455` | — |
| 17 | `DeliveryOTIFFlag` | text (Y/N) | On-time-in-full delivery flag | `Y` | — |
| 18 | `WarehouseLotID` | text (code) | Warehouse lot (degenerate / Phase 2) | `WHLOT-0000427` | — |
| 19 | `SourceWarehouseID` | text (code) | Source warehouse (Phase 2) | `WH004` | — |
| 20 | `ProductionBatchID` | text (code) | Production batch (degenerate / Phase 2) | `B23-PLT02-000233` | — |
| 21 | `MedicineID` | text (code) | Medicine sold (→ `DimMedicine`) | `MED027` | **S2** (not empty, exists in `DimMedicine`) → REJECT |
| 22 | `GTIN14` | text (14 digits) | Trade item number (repeated; dropped from fact) | `09506000000275` | — |
| 23 | `DiseaseCategory` | text | Repeated medicine attribute (dropped from fact) | `Respiratory Disease` | — |
| 24 | `GenericName` | text | Repeated medicine attribute (dropped from fact) | `Acetylcysteine` | — |
| 25 | `BatchExpiryDate` | date (YYYY-MM-DD) | Expiry of the batch sold | `2026-11-20` | **S14** (≥ `SalesDate`, WARN) |
| 26 | `DaysToExpiryAtSale` | integer | Days to expiry at sale (non-additive) | `319` | — |
| 27 | `QuantitySoldPacks` | integer | Packs sold | `1` | **S7** (≥1) → REJECT |
| 28 | `UnitRetailPriceUSD` | numeric (USD) | Unit retail price (non-additive) | `8.58` | **S6** (>0) → REJECT |
| 29 | `GrossSalesAmountUSD` | numeric (USD) | Gross = price × qty | `8.58` | **S8** (= price×qty ±0.01, WARN) |
| 30 | `DiscountAmountUSD` | numeric (USD) | Discount | `0` | **S9** (0 ≤ disc ≤ gross, WARN) |
| 31 | `NetSalesAmountUSD` | numeric (USD) | Net = gross − discount | `8.58` | **S9** (= gross − disc ±0.01, WARN) |
| 32 | `SalesTaxUSD` | numeric (USD) | Sales tax | `0.51` | — |
| 33 | `CostOfGoodsSoldUSD` | numeric (USD) | COGS | `6.5` | — |
| 34 | `GrossMarginUSD` | numeric (USD) | Margin = net − COGS | `2.08` | **S10** (= net − COGS ±0.01, WARN) |
| 35 | `PromotionCode` | text (code) | Promo code; empty/`None` = no promo (junk dims removed; not carried) | `None` | — |
| 36 | `PrescriptionRequiredFlag` | text (Y/N) | Rx required? | `N` | **S13** (Y ⇒ `PrescriptionID` filled, WARN) |
| 37 | `PrescriptionID` | text (code) | Prescription ID; empty for OTC (degenerate dim) | *(empty)* | **S13** (WARN) |
| 38 | `CustomerSegment` | text (enum) | Customer segment (**degenerate dimension** on FactPharmacySales) | `Adult chronic care` | **S16** (WARN) |
| 39 | `PayerType` | text (enum) | Payer (junk dims removed; not carried to the mart) | `Insurance` | **S16** (WARN) |
| 40 | `PaymentMethod` | text (enum) | Payment method (junk dims removed; not carried to the mart) | `Digital wallet` | **S16** (WARN) |
| 41 | `EcommerceDeliveryStatus` | text (enum) | E-commerce delivery status (junk dims removed; not carried to the mart) | `Delivered` | **S16** (WARN) |
| 42 | `ReturnFlag` | text (Y/N) | Any return on this sale? | `N` | **S11** (Y ⇔ returned>0, WARN) |
| 43 | `ReturnedQuantityPacks` | integer | Packs returned | `0` | **S11** (0 ≤ ret ≤ sold, WARN) |
| 44 | `SaleStatus` | text (enum) | Sale lifecycle status (junk dims removed; not carried to the mart) | `Completed` | **S16** (WARN) |
| 45 | `SourceSystem` | text | Originating system | `ECOM_ORDER_PLATFORM` | — |

---

## 3. `06_hospital_demand_data__gen_2026-01` — hospital demand

One row per hospital × medicine × month (a complete grain: 12 hospitals ×
63 medicines = 756 rows). Feeds `FactHospitalDemand` (**periodic snapshot**).
Opening/closing stock are **semi-additive** (sum across hospitals, never months).
`ICUBeds`, `LicensedBeds` and `AverageOccupancyRatePct` repeat on every medicine row of a
hospital-month, so they are taken with **MAX/AVG and never summed**.

| # | Column | Type | Meaning | Example | Rule |
| ---: | --- | --- | --- | --- | --- |
| 1 | `HospitalDemandRecordID` | text (code) | Record business key (degenerate dim) | `HDEM-00027217` | **H1** (not empty, unique, not already loaded) → REJECT |
| 2 | `DemandMonth` | date (1st of month) | Snapshot month | `2026-01-01` | **H2/H3** (unique grain; valid 1st-of-month) → REJECT |
| 3 | `HospitalID` | text (code) | Hospital (→ `DimHospital`) | `HOSP001` | **H4** (not empty) → REJECT |
| 4 | `HospitalGLN` | text (13 digits) | Hospital Global Location Number | `0950600400017` | — |
| 5 | `HospitalName` | text | Hospital name | `University Medical Center` | — |
| 6 | `HospitalType` | text | Hospital type | `Academic Medical Center` | — |
| 7 | `HospitalPharmacyID` | text (code) | Hospital's pharmacy | `PHR001` | — |
| 8 | `City` | text | City | `Philadelphia` | — |
| 9 | `State` | text | State | `PA` | — |
| 10 | `CountryCode` | text (ISO-2) | Country | `US` | — |
| 11 | `LicensedBeds` | integer | Licensed beds; kept on FactHospitalDemand (**MAX, never SUM**) | `850` | — |
| 12 | `ICUBeds` | integer | ICU beds | `96` | — |
| 13 | `AverageOccupancyRatePct` | numeric (%) | Average occupancy | `68` | — |
| 14 | `TraumaLevel` | text (enum) | Trauma level; empty = not designated | `Level I` | — |
| 15 | `CatchmentPopulation` | integer | Catchment population | `1800000` | — |
| 16 | `MedicineID` | text (code) | Medicine (→ `DimMedicine`) | `MED001` | **H4** (exists in `DimMedicine`) → REJECT |
| 17 | `GTIN14` | text (14 digits) | Trade item number | `09506000000015` | — |
| 18 | `GenericName` | text | Medicine name | `Metformin` | — |
| 19 | `DiseaseCategory` | text | Disease area | `Diabetes Mellitus` | — |
| 20 | `ICD10Category` | text (code) | ICD-10 code | `E11` | — |
| 21 | `EstimatedDiseaseCases` | integer | Estimated cases in catchment | `3562` | — |
| 22 | `DiseaseRelatedAdmissions` | integer | Related admissions | `1354` | — |
| 23 | `OutpatientEncounters` | integer | Outpatient encounters | `5423` | — |
| 24 | `ForecastDemandPacks` | integer | Forecast demand (additive) | `222` | **H5** (≥0) → REJECT |
| 25 | `RequestedQuantityPacks` | integer | Requested (additive) | `248` | **H5** (≥0) → REJECT; **H6** (approved ≤ this, WARN) |
| 26 | `ApprovedQuantityPacks` | integer | Approved (additive) | `234` | **H5** (≥0) → REJECT; **H6** (≤ requested; received ≤ this, WARN) |
| 27 | `ReceivedQuantityPacks` | integer | Received (additive) | `231` | **H5** (≥0) → REJECT; **H6** (≤ approved, WARN) |
| 28 | `EmergencyRequestQuantityPacks` | integer | Emergency requests (additive) | `0` | **H5** (≥0) → REJECT |
| 29 | `OpeningStockPacks` | integer | Opening stock (**semi-additive**) | `467` | **H5** (≥0) → REJECT; **H7** (stock balance, WARN) |
| 30 | `DispensedQuantityPacks` | integer | Dispensed (additive) | `219` | **H5** (≥0) → REJECT; **H7** (WARN) |
| 31 | `ConsumedQuantityPacks` | integer | Consumed (additive) | `212` | **H5** (≥0) → REJECT |
| 32 | `WastageQuantityPacks` | integer | Wastage (additive) | `0` | **H5** (≥0) → REJECT; **H7** (WARN) |
| 33 | `ClosingStockPacks` | integer | Closing stock (**semi-additive**) | `479` | **H5** (≥0) → REJECT; **H7** (= open+recv−disp−waste, WARN) |
| 34 | `UnfulfilledDemandPacks` | integer | Unfulfilled demand (additive) | `0` | **H5** (≥0) → REJECT |
| 35 | `StockoutDays` | integer | Stock-out days in month | `0` | **H9** (0 … days in month) → REJECT |
| 36 | `ServiceLevelPct` | numeric (%) | Service level (non-additive) | `100` | **H8** (0 … 100) → REJECT |
| 37 | `MedicationRequestStatus` | text (enum) | Request status (junk dims removed; not carried to the mart) | `Completed` | — |
| 38 | `FormularyStatus` | text (enum) | Formulary status (junk dims removed; not carried to the mart) | `Formulary` | — |
| 39 | `AverageLeadTimeDays` | integer | Average lead time (non-additive) | `13` | — |
| 40 | `DemandTrendIndex` | numeric | Demand trend index (non-additive) | `1.221` | — |
| 41 | `SourceSystem` | text | Originating system | `HOSPITAL_ERP_FHIR_EXPORT` | — |

---

## 4. `02_manufacturing_data__gen_<period>` — manufacturing orders

One row per manufacturing order, which is also one production batch. Feeds
`FactManufacturingBatch` (transaction grain), `DimBatch` (Type 0 — a batch's identity,
expiry and unit cost never change once released), `DimPlant` and `DimManufacturingJunk`.
`CostPerReleasedPackUSD` is the single source of every **value at cost** measure in the
mart (decision D6), so it is copied onto the batch dimension and read from there.

| # | Column | Type | Meaning | Example | Rule |
| ---: | --- | --- | --- | --- | --- |
| 1 | `ManufacturingOrderID` | text | Order key, degenerate dimension on the fact | `MO-2026-00570` | **B1** (empty), **B2** (duplicate) |
| 2 | `ProductionBatchID` | text | Batch key — joins 02 → 03 → 04 | `B26-PLT01-000570` | **B2** (empty) |
| 3 | `MedicineID` | text | FK to `DimMedicine` | `MED001` | **B3** |
| 4 | `GTIN14` | text, **leading zero** | GS1 trade item number, 14 chars | `09506000000015` | **B7** (not 14 digits) |
| 5 | `PlantID` | text | FK to `DimPlant` | `PLT02` | **B6** (empty) |
| 6 | `OrderDate` | date | Order raised — the fact's primary date role | `2026-01-12` | **B4** |
| 7 | `DemandSignalSource` | text (6) | Why the order was raised | `Safety stock replenishment` | junk dim |
| 8 | `PlanningRunType` | text (2) | `Weekly MRP run` / `Exception planning` | `Weekly MRP run` | junk dim |
| 9 | `ManufacturingPriority` | text (3) | `High` / `Normal` / `Urgent` | `High` | junk dim |
| 10 | `PlannedStartDate` | date | Planned start (date role) | `2026-01-17` | — |
| 11 | `PlannedCompletionDate` | date | Planned finish (date role) | `2026-01-29` | — |
| 12 | `ActualStartDate` | date | Actual start (date role) | `2026-01-17` | — |
| 13 | `ActualCompletionDate` | date | Actual finish (date role) | `2026-01-29` | — |
| 14 | `PlannedQuantityPacks` | integer | Planned output (additive) | `15000` | **B5** (negative) |
| 15 | `ActualQuantityPacks` | integer | Actual output (additive) | `14819` | **B5** |
| 16 | `RejectedQuantityPacks` | integer | QA-rejected packs (additive) | `346` | **B5** |
| 17 | `ReleasedQuantityPacks` | integer | Packs released to ship (additive) | `14473` | **B5**, **B9**, **B12** |
| 18 | `YieldPct` | numeric | 100 × Released / Actual (non-additive) | `97.67` | **B10** |
| 19 | `BatchStatus` | text (2) | `Released` / `Rejected` | `Released` | junk dim, **B12** |
| 20 | `QualityTestStatus` | text (3) | `Passed` / `Conditional pass` / `Failed` | `Passed` | junk dim |
| 21 | `QualitySampleDate` | date | QA sample taken (date role) | `2026-01-30` | — |
| 22 | `BatchReleaseDate` | date | Release to stock (date role) | `2026-02-01` | **B13** |
| 23 | `ExpiryDate` | date | Batch expiry — **drives the DimDate ceiling (D4)** | `2029-01-05` | **B13** |
| 24 | `StandardBatchSizePacks` | integer | Standard size (Type 0 attribute) | `15000` | — |
| 25 | `ManufacturingLeadTimeDays` | integer | Standard lead time (non-additive) | `21` | — |
| 26 | `SetupHours` | numeric | Line setup (additive) | `4.2` | — |
| 27 | `RunHours` | numeric | Run time (additive) | `13.1` | — |
| 28 | `DowntimeHours` | numeric | Downtime (additive) | `1.6` | — |
| 29 | `DelayDays` | integer | max(ActualCompletion − PlannedCompletion, 0) | `0` | **B11** |
| 30 | `DelayReason` | text (7) | Literal `None` when there is none → **NULL, then 'N/A' (D8)** | `None` | **B15**, junk dim |
| 31 | `LaborCostUSD` | numeric | Labour cost (additive) | `793.80` | — |
| 32 | `MaterialCostUSD` | numeric | Material cost (additive) | `5868.32` | — |
| 33 | `OverheadCostUSD` | numeric | Overhead (additive) | `1643.08` | — |
| 34 | `TotalManufacturingCostUSD` | numeric | Labor + Material + Overhead (additive) | `8305.20` | **B8** |
| 35 | `CostPerReleasedPackUSD` | numeric | **Unit cost used for all value-at-risk measures** | `0.5738` | **B14** (NULL on QA-failed batches) |
| 36 | `DeviationFlag` | text | `Y`/`N` | `N` | junk dim |
| 37 | `DeviationCategory` | text (6) | Literal `None` when there is none → NULL (D8) | `None` | **B15**, junk dim |
| 38 | `SourceSystem` | text | Originating system (constant) | `MES_QMS_INTEGRATED` | — |
| 39 | `RecordCreatedTimestampUTC` | timestamp | Row creation stamp | `2026-02-02T06:00:00Z` | — |

---

## 5. `03_manufacturer_delivery_data__gen_<period>` — plant → warehouse shipments

One row per shipment line. Feeds `FactShipmentLine` (an **accumulating snapshot** —
dispatch → promised → actual delivery → stocked, with the stocked date and
`DaysDispatchToStocked` filled in later by the warehouse load), `DimWarehouse` and
`DimCarrier`, and it is the only place the warehouse's city/state appear, so it also
extends `DimLocation` (decision D5).

| # | Column | Type | Meaning | Example | Rule |
| ---: | --- | --- | --- | --- | --- |
| 1 | `ShipmentID` | text | Shipment key (degenerate dimension) | `MFG-SHP-0000900` | **D1** (empty) |
| 2 | `ShipmentLineNumber` | integer | Line within the shipment, 1–3 | `1` | **D1**, **D2** (not unique) |
| 3 | `SSCC18` | text, **leading zero** | GS1 pallet serial, 18 chars | `095060010008000016` | **D15** |
| 4 | `ManufacturingOrderID` | text | FK back to 02 | `MO-2026-00570` | **D3** (orphan) |
| 5 | `ProductionBatchID` | text | FK to `DimBatch` | `B26-PLT01-000570` | **D3** |
| 6 | `MedicineID` | text | FK to `DimMedicine` | `MED001` | **D4** |
| 7 | `GTIN14` | text, **leading zero** | GS1 trade item number | `09506000000015` | **D15** |
| 8 | `OriginPlantID` | text | FK to `DimPlant` | `PLT02` | **D7** (empty) |
| 9 | `OriginPlantGLN` | text, **leading zero** | GS1 location number, 13 chars | `0950600100011` | **D15** |
| 10 | `OriginPlantName` | text | Plant name (Type 1 attribute) | `Clarity Pharma Central Plant` | — |
| 11 | `DestinationWarehouseID` | text | FK to `DimWarehouse` | `WH003` | **D7** |
| 12 | `DestinationWarehouseGLN` | text, **leading zero** | GS1 location number | `0950600200032` | **D15** |
| 13 | `DestinationWarehouseName` | text | Warehouse name | `Southern Distribution Center` | — |
| 14 | `DestinationCity` | text | **Only source of warehouse city** → `DimLocation` (D5) | `Dallas` | — |
| 15 | `DestinationState` | text | **Only source of warehouse state** → `DimLocation` (D5) | `TX` | — |
| 16 | `DestinationCountryCode` | text | ISO country | `US` | — |
| 17 | `CarrierID` | text | FK to `DimCarrier` | `CAR02` | — |
| 18 | `CarrierName` | text | Carrier name | `BlueLine Healthcare Freight` | — |
| 19 | `TransportMode` | text | `Road` / `Air` / … | `Road` | `DimCarrier` |
| 20 | `ColdChainRequiredFlag` | text | `Y`/`N` — must agree with `DimMedicine` | `N` | **D14** |
| 21 | `DispatchDate` | date | Left the plant (date role) | `2026-02-08` | **D5** |
| 22 | `PromisedDeliveryDate` | date | Promised arrival (date role) | `2026-02-10` | **D8** |
| 23 | `ActualDeliveryDate` | date | Actual arrival (date role) — **opens the warehouse lot** | `2026-02-16` | **D5** |
| 24 | `ShipmentStatus` | text | `Delivered` / `In transit` / … | `Delivered` | — |
| 25 | `ShippedQuantityPacks` | integer | Packs dispatched (additive) | `7419` | **D6**, **D12** |
| 26 | `ReceivedQuantityPacks` | integer | Packs received (additive) — **the receipt quantity** | `7419` | **D6**, **D13** |
| 27 | `DamagedQuantityPacks` | integer | Damaged on arrival (additive) | `0` | **D6**, **D13** |
| 28 | `ShortQuantityPacks` | integer | Short-shipped (additive) | `0` | **D6**, **D12** |
| 29 | `DistanceMiles` | integer | Lane distance (non-additive) | `900` | — |
| 30 | `TransitHours` | integer | Door-to-door hours (additive) | `144` | — |
| 31 | `OnTimeDeliveryFlag` | text | `Y` iff Actual ≤ Promised | `N` | **D8** |
| 32 | `InFullDeliveryFlag` | text | `Y` iff Short = 0 and Damaged = 0 | `Y` | **D9** |
| 33 | `OTIFFlag` | text | `Y` iff OnTime and InFull | `N` | **D10** |
| 34 | `FreightCostUSD` | numeric | Freight for the line (additive) | `1463.47` | **D11** |
| 35 | `FreightCostPerPackUSD` | numeric | Freight / Shipped (non-additive) | `0.1973` | **D11** |
| 36 | `SealNumber` | text | Container seal | `SEAL-00800001` | — |
| 37 | `TemperatureMonitoringRequiredFlag` | text | `Y`/`N` — **conformed for Phase 3 IoT** | `N` | — |
| 38 | `TemperatureExcursionFlag` | text | `Y`/`N` — **conformed for Phase 3 IoT** | `N` | — |
| 39 | `ProofOfDeliveryFlag` | text | `Y`/`N` | `Y` | — |
| 40 | `DeliveryExceptionReason` | text | Literal `None` when there is none → NULL (D8) | `Traffic disruption` | **D16** |
| 41 | `EPCISEventType` | text | GS1 EPCIS event pair | `ShippingEvent / ReceivingEvent` | — |
| 42 | `SourceSystem` | text | Originating system (constant) | `TMS_EPCIS_GATEWAY` | — |

---

## 6. `04_warehouse_data__gen_<period>` — daily warehouse lot snapshots

One row per **warehouse lot × snapshot date**, and a lot is only present on the days it
actually held stock — the file is **sparse** (decision D10). Feeds
`FactInventorySnapshot` (periodic snapshot), `FactInventoryReceipt` (the lot's first row),
`DimStorageZone` and `DimInventoryJunk`. The sparseness is why no measure here may be
summed across dates and why the dense `agg_wh_med_day` aggregate exists: a stockout is the
**absence** of a row, not a row with zero.

| # | Column | Type | Meaning | Example | Rule |
| ---: | --- | --- | --- | --- | --- |
| 1 | `InventorySnapshotID` | text | Row key (degenerate dimension) | `INV-000000001` | **W1** |
| 2 | `SnapshotDate` | date | The snapshot day (primary date role) | `2026-02-16` | **W2**, **W3** |
| 3 | `WarehouseLotID` | text | The lot — **1:1 with a shipment line** | `WHLOT-0001023` | **W2** |
| 4 | `InboundShipmentID` | text | FK back to 03 | `MFG-SHP-0000900` | **W5** (orphan) |
| 5 | `InboundShipmentLineNumber` | integer | FK back to 03 | `1` | **W5** |
| 6 | `ProductionBatchID` | text | FK to `DimBatch` | `B26-PLT01-000570` | — |
| 7 | `MedicineID` | text | FK to `DimMedicine` (point-in-time SCD2 join, D11) | `MED001` | **W4** |
| 8 | `GTIN14` | text, **leading zero** | GS1 trade item number | `09506000000015` | — |
| 9 | `WarehouseID` | text | FK to `DimWarehouse` | `WH003` | **W5** |
| 10 | `WarehouseGLN` | text, **leading zero** | GS1 location number | `0950600200032` | — |
| 11 | `WarehouseName` | text | Warehouse name | `Southern Distribution Center` | — |
| 12 | `StorageZoneID` | text | FK to `DimStorageZone` (outrigger → warehouse → location) | `WH003-AMB-03` | **W15** |
| 13 | `StorageCondition` | text | `2-8 C` (cold) / `15-25 C` (ambient) | `15-25 C` | **W15** |
| 14 | `BatchExpiryDate` | date | Batch expiry (date role) — must match 02 | `2029-01-05` | **W13**, **W14** |
| 15 | `DaysToExpiry` | integer | `BatchExpiryDate − SnapshotDate`, may be negative | `710` | **W9** |
| 16 | `InventoryStatus` | text (5) | `Available` / `Near expiry` / `Quarantined` / `Depleted` / `Expired` | `Quarantined` | **W17**, junk dim |
| 17 | `OpeningQuantityPacks` | integer | Opening balance — **semi-additive** | `0` | **W6**, **W7**, **W10** |
| 18 | `ReceivedQuantityPacks` | integer | Packs received that day (additive) | `7419` | **W6**, **W7** |
| 19 | `PutawayQuantityPacks` | integer | Packs put away (additive) | `7407` | **W6** |
| 20 | `QuarantineQuantityPacks` | integer | Held in quarantine — semi-additive | `7407` | **W6**, **W8** |
| 21 | `AvailableQuantityPacks` | integer | Free to pick — semi-additive | `0` | **W6**, **W8**, **W12** |
| 22 | `ReservedQuantityPacks` | integer | Allocated to orders — semi-additive | `0` | **W6**, **W8** |
| 23 | `PickedQuantityPacks` | integer | Picked that day (additive) | `0` | **W6** |
| 24 | `ShippedQuantityPacks` | integer | Shipped out that day (additive) — **drives depletion** | `0` | **W6**, **W7** |
| 25 | `TransferInQuantityPacks` | integer | Transferred in (additive) | `0` | **W6**, **W7** |
| 26 | `TransferOutQuantityPacks` | integer | Transferred out (additive) | `0` | **W6**, **W7** |
| 27 | `DamagedQuantityPacks` | integer | Written off damaged (additive) | `12` | **W6**, **W7** |
| 28 | `ExpiredQuantityPacks` | integer | Written off expired (additive) | `0` | **W6**, **W7** |
| 29 | `AdjustmentQuantityPacks` | integer | Cycle-count adjustment (additive, **may be negative**) | `0` | **W7** |
| 30 | `ClosingQuantityPacks` | integer | Closing balance — **semi-additive, never SUM across dates** | `7407` | **W6**, **W7**, **W8** |
| 31 | `StockoutFlag` | text | Source stockout marker (one-way rule only) | `N` | **W12** |
| 32 | `NearExpiryFlag` | text | Source near-expiry marker, 1–180 days (one-way rule only) | `N` | **W11** |
| 33 | `FEFOComplianceFlag` | text | **Source** FEFO verdict — carried unchanged **and** recomputed (D7) | `Y` | **W16** |
| 34 | `CycleCountPerformedFlag` | text | `Y`/`N` | `N` | junk dim |
| 35 | `CycleCountVariancePacks` | integer | Count variance (additive, may be negative) | `0` | — |
| 36 | `DockToStockHours` | numeric | Dock-to-stock time, receipt days only (non-additive) | `7.2` | — |
| 37 | `OrderPickingAccuracyPct` | numeric | Picking accuracy, **blank on non-picking days** | *(empty)* | — |
| 38 | `AllocatedBinCapacityPacks` | integer | Bin capacity for the lot (constant within a lot) | `8600` | **W18** |
| 39 | `WarehouseTotalCapacityPacks` | integer | Warehouse capacity (constant per warehouse) | `900000` | — |
| 40 | `WarehouseActivityStatus` | text | What happened that day | `Receive and putaway` | junk dim |
| 41 | `SourceSystem` | text | Originating system (constant) | `WMS_DAILY_SNAPSHOT` | — |

---

## 7. How these files were generated

Both generators follow the same contract: **resample real history, never invent values**,
continue every identifier sequence from the data's own end, write the files into
`landing/` and log one row per file to `meta.generation_log` (`mart` = `sdi` or `ier`).

### 7.1 Phase 1 (SDI) — 01 / 05 / 06

**Method — bootstrap oversampling** (full notes:
[`docs/generator_method.md`](../docs/generator_method.md)). Rather than invent
values, the generator **resamples real history** into a new month, so seasonality
and the real per-medicine / channel / pharmacy / hospital mix are preserved and
referential integrity holds:

- **Period:** these archived files are the `2026-01` output. The demo has since loaded
  `2026-01` and `2026-02`, so the next live refresh is `2026-03`.
- **Sampling:** sales rows are reservoir-sampled from the same month-of-year in the
  real 05 file (bootstrap, with replacement); demand uses the complete
  hospital × medicine grain. Every amount, flag and attribute is copied **verbatim**
  from a real row.
- **What changes:** only identifiers and dates. New `SalesTransactionID` /
  `HospitalDemandRecordID` continue the ODS number sequence (no collisions);
  `SalesDate` is spread across the month; `BatchExpiryDate` is pushed into the
  future so nothing is sold expired.
- **Command (current generator):**
  `python generator/generate.py --period 2026-03 --bad-rows 5`.
  Every refresh also writes a fresh `01_master_data` and **deterministically flips the
  `PrescriptionClass` (Rx↔OTC) of 1–2 medicines** (seeded by the refresh month, logged to
  `meta.generation_log.presclass_changed`), which creates the SCD2 version. `--price-change N`
  is optional and now only changes prices, which are **Type 1** (no longer an SCD2 driver).

**Row counts** (from `meta.generation_log`, verified against the file line counts):

| Generated file | Rows generated | Bad rows | Date span |
| --- | ---: | ---: | --- |
| `05_pharmacy_sales_data__gen_2026-01` | 13,889 | 5 | 2026-01-01 → 2026-01-31 |
| `06_hospital_demand_data__gen_2026-01` | 756 | 0 | 2026-01-01 |
| `01_master_data__gen_2026-01` | 63 | 0 | — (master) |

**Bad rows injected** (`--bad-rows 5`) — five sales rows, each breaking exactly one
REJECT rule, to prove the validation layer quarantines them in `ods.rejected_rows`
(they never reach the mart):

| # | Field corrupted | Bad value | Rule broken |
| ---: | --- | --- | --- |
| 1 | `UnitRetailPriceUSD` | `-4.50` | **S6** (negative price) |
| 2 | `SalesDate` | `2026-13-40` | **S4** (invalid date) |
| 3 | `MedicineID` | *(empty)* | **S2** (missing MedicineID) |
| 4 | `PharmacyID` | *(empty)* | **S3** (missing pharmacy) |
| 5 | `QuantitySoldPacks` | `0` | **S7** (zero quantity) |

**SCD Type 2 via PresClass flip** — each refresh flips the `PrescriptionClass` of 1–2
medicines in the generated `01_master_data`. On the next transform this closes each
medicine's current `DimMedicine` version (`EffectiveTo` = the refresh month − 1 day,
`IsCurrent='N'`) and opens a new current version (`EffectiveFrom` = the first day of the
refresh month, `IsCurrent='Y'`), so the warehouse keeps full history and the refresh month's
sales of that medicine point to the new version.

**Net effect on the warehouse — verified from the `2026-02` refresh** (before → after the
chain ran, measured in testing):

| Table | Before | After | Δ |
| --- | ---: | ---: | ---: |
| `ods.pharmacy_sales` | 513,894 | 527,418 | +13,524 (13,519 good + 5 bad) |
| `ods.hospital_demand` | 27,972 | 28,728 | +756 |
| `FactPharmacySales` | 513,889 | 527,413 | +13,524 (5 bad rejected) |
| `FactHospitalDemand` | 27,972 | 28,728 | +756 |
| `DimMedicine` rows | 64 | 66 | +2 new SCD2 versions (MED022, MED001 flipped Rx→OTC) |
| `ods.rejected_rows` | — | — | +5 (rules S2, S3, S4, S6, S7) |

Row counts reconcile: ODS new rows = fact rows loaded + rejected rows, and the Postgres
`mart` matches the DuckDB `sdi` star exactly (10 tables, equal counts).

### 7.2 Phase 2 (IER) — 02 / 03 / 04

**Method — resample what can be resampled, simulate what cannot**
([`generator/ier_generate.py`](../generator/ier_generate.py)). The three files are
written in dependency order in one run, because each feeds the next:

- **02 and 03 are bootstrap-resampled** from the same month-of-year in the real files, so
  the medicine / plant / carrier / warehouse mix and every cost, quantity and flag come
  from a real row. Only identifiers and dates move into the new period, and every
  *derived* field is then recomputed so the profiled identities still hold exactly:
  `YieldPct`, `DelayDays`, `TotalManufacturingCostUSD`, `OnTimeDeliveryFlag`,
  `InFullDeliveryFlag`, `OTIFFlag`, `FreightCostPerPackUSD`.
- **04 cannot be resampled.** It is a sparse daily snapshot whose rows must *chain*
  (`Opening(day) = Closing(previous day)` within a lot) and must satisfy the balance
  identities on every single row, so it is **simulated day by day** instead:
  every lot still open at the end of the previous period is carried forward and keeps
  drawing down at its own measured trailing rate; every shipment line delivered inside
  the period opens a **new lot on its `ActualDeliveryDate`**; and each row is *built* from
  the identities (`Closing = Opening + Received + TransferIn + Adjustment − Shipped −
  TransferOut − Damaged − Expired`, `Available + Reserved + Quarantine = Closing`,
  `DaysToExpiry = BatchExpiryDate − SnapshotDate`, `NearExpiryFlag`, `StockoutFlag` and
  the `InventoryStatus` precedence rule) rather than copied. The distributions the
  simulation draws from (depletion-rate deciles, quarantine days, cycle-count and
  transfer probabilities) were profiled from the 964 baseline lots.
- **State comes from the ODS, not from the files.** Every identifier sequence
  (`MO-<YYYY>-<nnnnn>`, `B<YY>-<PlantID>-<nnnnnn>`, `MFG-SHP-<nnnnnnn>`, `SSCC18` with a
  recomputed GS1 check digit, `SEAL-`, `WHLOT-`, `INV-`) continues from
  `max()` over `ods.manufacturing` / `ods.manufacturer_delivery` / `ods.warehouse`, as do
  the still-open lots and their trailing rates. The baseline CSVs are read **only** before
  the first ingest.
- **Lines already on the dock.** The baseline 03 file runs to 2026-01-27 while 04 stops at
  2025-12-31, so 35 shipment lines had arrived but were never stocked. The first refresh
  opens their lots; without that the chain would break at the hand-over.
- **Deterministic:** the seed defaults to `int(YYYYMM)`, so regenerating a period twice
  produces byte-identical files.
- **Command:** `python generator/ier_generate.py --period 2026-03 --bad-rows 6`
  (`--dry-run` prints the expected row counts and writes nothing). The Airflow DAG
  `ier_generate` wraps it and triggers `ier_ingest` through an Asset.

**Bad rows injected** (`--bad-rows N`, spread one-per-rule across the three files) — each
is a copy of a real generated row with **exactly one** field corrupted, and with every
business key replaced, so it looks like real data to the ingestion layer and the ODS never
ends up holding two rows for one key:

| File | Field corrupted | Bad value | Rule broken |
| --- | --- | --- | --- |
| 02 | `ManufacturingOrderID` | *(empty)* | **B1** |
| 02 | `OrderDate` | `2026-02-31` | **B4** |
| 02 | `PlannedQuantityPacks` | `-100` | **B5** |
| 02 | `GTIN14` | `12` | **B7** |
| 03 | `ShipmentID` | *(empty)* | **D1** |
| 03 | `ShippedQuantityPacks` | `0` | **D6** |
| 03 | `MedicineID` | *(empty)* | **D4** |
| 03 | `ActualDeliveryDate` | `2000-01-01` | **D5** |
| 04 | `SnapshotDate` | `2026-13-45` | **W3** |
| 04 | `ClosingQuantityPacks` | `-5` | **W6** |
| 04 | `DaysToExpiry` | `99999` | **W9** |
| 04 | `AvailableQuantityPacks` | `999999` | **W8** |

**What a refresh changes in the warehouse** — new manufacturing orders and shipment lines
append to their transaction facts; delivered lines open new lots; the accumulating
snapshot `FactShipmentLine` has its `StockedDateKey`, `StockedFlag` and
`DaysDispatchToStocked` **filled in** on the refresh that stocks the line (the only
non-append update in the mart); `DimDate` extends to the end of the greatest year in any
date column, expiry included; and `DimWarehouse` / `DimLocation` pick up any warehouse
seen for the first time. The measured numbers for the two rehearsed refreshes are in
[`docs/milestone3_progress.md`](../docs/milestone3_progress.md) §Phase 4.
