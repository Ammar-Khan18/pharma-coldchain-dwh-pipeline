# Milestone 5 (AI — All Integrated) — Phase 0 discovery

Written 2026-12-15, after Milestone 4 (EET) shipped. Everything below was read
from the **live** environment on this laptop: Postgres `ida_staging` (read-only
queries), DuckDB `marts/sdi_mart.duckdb` opened with `read_only=True`, the
Airflow 3.3.2 install in `~/airflow`, and the tracked files in the repo. Nothing
was written, no generator was run, no DAG was triggered.

Numbers in this document feed Phase 1, where
`Milestone-5-Deliverables/Milestone.5.AI.DWH.Excel.xlsx` becomes the source of
truth.

---

## 0. Headline findings (the ones that change a decision)

| # | Finding | Effect |
|---|---|---|
| **H1** | **The three marts are on three different calendars.** SDI (01/05/06) runs through **2026-05**; IER (02/03/04) stops at **2026-02**; EET's 07 batch history stops at **2025-12** with two leftover stream micro-months (2026-03, 2026-04). SDI is **3 months ahead** of IER. | D3 catch-up is mandatory: IER must generate **2026-03, 2026-04, 2026-05** and EET must stream **2026-05**. The two AI refresh periods become **2026-06** and **2026-07**. |
| **H2** | **The conformed dimensions really are conformed — at key level.** `DimDate`, `DimMedicine`, `DimLocation` are identical across `sdi`/`ier`/`eet`; `DimWarehouse`, `DimBatch`, `DimCarrier`, `DimPlant` identical across `ier`/`eet`. Zero key mismatches in either direction. | The brief's assumption that we would find broken conformance is **not borne out**. D2 shrinks to four specific, real gaps (H3, H4, H5, H6). |
| **H3** | **SDI's facts cannot reach a warehouse, a lot or a batch.** `05_pharmacy_sales_data` carries `SourceWarehouseID`, `WarehouseLotID` and `ProductionBatchID` on **100 % of 568,010 rows**, but `sdi.FactPharmacySales` keeps **none of the three**. The link exists in the source and was dropped at transform. | This is *the* conformance fix of Milestone 5. Without it demand cannot be put beside stock at any location grain. Fix at the source (`sdi_31_fact_sales.sql`). |
| **H4** | **DimMedicine SCD2 splits every medicine across its versions in all three marts.** 73 dim rows for 63 medicines; **50,355** sales rows, **10,272** inventory rows and **7,930** sensor rows sit on *non-current* versions. | D4 durable key is required, not optional. Without it a cross-mart "per medicine" roll-up splits one medicine into separate buckets. |
| **H5** | **The two zone dimensions are not conformed.** `ier.DimStorageZone` has **84** real zones (+Unknown) keyed by `StorageZoneID` with a `WarehouseKey`; `eet.DimZone` has **24** zones keyed by `WarehouseID-StorageZoneID` and carries `WarehouseID` as **text**, no key. Natural-key overlap: **15**. | Conform at **WarehouseKey**, not at zone. Also a genuine business insight: only **24 of 84 storage zones (28.6 %) are instrumented**, which becomes a 360 KPI ("stock held in unmonitored zones"). |
| **H6** | **`eet.FactExcursion` has no `WarehouseKey`.** It carries `ZoneKey` and `VehicleKey` only. | A cold-chain breach cannot be drilled across to the warehouse grain without a fix. Add `WarehouseKey` in `eet_01_schema.sql` + `eet_33_fact_excursion.sql`. |
| **H7** | **Warehouse depletion and generated demand are statistically unrelated.** Per medicine × month over 1,815 pairs: `corr(depletion, sales+hospital) = 0.004`, `corr(depletion, sales) = 0.087`. Totals are not even the same order: depletion **−828,815** packs (it is `Opening − Closing`, so net stock *grew*), pharmacy sales **536,852** packs, hospital consumption **4,631,680** packs. | **D7's "link depletion to demand" cannot be implemented.** Keep the existing IER depletion logic and state it as an assumption. |
| **H8** | **Airflow's metadata DB is SQLite** (`sqlite:////home/lenovo/airflow/airflow.db`), executor `LocalExecutor`. | Grafana (a Postgres data source) **cannot** read DAG-run history. We must write it ourselves → `meta.dag_run_log`, `meta.task_event_log`, `meta.sla_log`, filled by callbacks. |
| **H9** | **Airflow 3.3.2 does support Deadline Alerts.** `airflow.sdk.definitions.deadline` exposes `DeadlineAlert`, `DeadlineReference.{DAGRUN_QUEUED_AT, DAGRUN_LOGICAL_DATE, AVERAGE_RUNTIME, FIXED_DATETIME}`, `AsyncCallback`; `DAG(...)` takes a `deadline=` argument. `sla=` / `sla_miss_callback=` are still accepted by the signature but the Airflow source marks both **"DEPRECATED — the SLA feature is removed in Airflow 3.0, to be replaced with DeadlineAlerts in 3.1"**. | Use `deadline=DeadlineAlert(...)` on `ai_master`, **and** our own SLA-check task writing `meta.sla_log`, because deadline callbacks need a running triggerer that this setup does not currently have. |
| **H10** | **Retries are already configured on every DAG** (`retries` 1–2, `retry_delay` 1 min, `execution_timeout` 10–60 min) and `dags/ida_dag_utils.py` already has an `on_failure_callback` writing to `meta.pipeline_run`. | D8's retry work is an *extension*, not a build from zero: add exponential backoff, `on_retry`/`on_success`, and the three new meta tables. |
| **H11** | **36 tracked files contain the database password**, including `README.md` and `bi/grafana/provisioning/datasources/ida_postgres.yaml` (`password: <bi-reader-password>`, as live config, not a comment). No tracked file exceeds 100 MB (largest is 5 MB). | Phase 4 public-repo cleanup is real work; the large-file risk is nil. |
| **H12** | **`meta.query_log` has no `variant` column** — only an `optimized` BOOLEAN. | D10 needs three variants (naive / drill-across / agg), so a migration adding `variant TEXT` is required. |

---

## 1. Current state of every mart

### 1.1 Postgres (`ida_staging`)

| Schema | Objects |
|---|---|
| `mart` (SDI) | 16 |
| `mart_ier` | 27 |
| `mart_eet` | 33 |
| `meta` | 8 tables |
| `ods` | 8 tables |

**ODS row counts and business-period coverage**

| Table | Rows | Business date column | Min | Max |
|---|---:|---|---|---|
| `ods.master_data` (01) | 378 (63 distinct `MedicineID`) | — | — | — |
| `ods.pharmacy_sales` (05) | 568,010 | `SalesDate` | 2023-01-30 | 2026-05-31 (+5 deliberately bad `2026-13-40` rows) |
| `ods.hospital_demand` (06) | 30,996 | `DemandMonth` | 2023-01-01 | **2026-05-01** |
| `ods.manufacturing` (02) | 603 | `BatchReleaseDate` | 2023-01-21 | 2026-03-28 |
| `ods.manufacturer_delivery` (03) | 1,073 | `DispatchDate` | 2023-01-22 | 2026-03-29 |
| `ods.warehouse` (04) | 120,304 | `SnapshotDate` | 2023-01-23 | **2026-02-28** |
| `ods.iot_readings` (07) | 293,710 | `EventTimestampUTC` | 2023-01-01 | batch 2025-12-31 / stream 2026-04 |
| `ods.rejected_rows` | 29 | | | |

`ods.iot_readings` splits **293,425 `ingest_path='batch'`** (the M4 baseline) and
**285 `ingest_path='stream'`** (the 2026-03 and 2026-04 micro-batch rehearsal,
run 2026-12-15 at 02:51 and 03:09).

**`meta.generation_log`** — 23 rows:

| mart | periods generated |
|---|---|
| `sdi` | 2026-01, 2026-02, 2026-03, 2026-04, 2026-05 (01+05+06 each month; PresClass flips MED022, MED001, MED037, MED017, MED040) |
| `ier` | 2026-01, 2026-02 (02+03+04 each) |
| `eet` | 2026-03 (168 rows, 3 excursions), 2026-04 (120 rows, 8 excursions) |

### 1.2 DuckDB (`marts/sdi_mart.duckdb`, DuckDB 2.0.0)

| Schema | Table | Rows |
|---|---|---:|
| `sdi` | DimDate / DimMedicine / DimLocation / DimPharmacy / DimHospital | 2,558 / 73 / 23 / 109 / 13 |
| | **FactPharmacySales** | **567,985** |
| | **FactHospitalDemand** | **30,996** |
| | agg_channel_month / agg_hospital_forecast_month / agg_top_bottom_medicine_state | 82 / 492 / 300 |
| | seed_* (3 lookup tables, never published) | 13 / 60 / 3 |
| `ier` | DimDate / DimMedicine / DimLocation (conformed copies) | 2,558 / 73 / 23 |
| | DimWarehouse / DimStorageZone / DimPlant / DimCarrier / DimBatch | 7 / 85 / 5 / 6 / 602 |
| | DimDeliveryStatus / DimInventoryStatus / DimMfgStatus (junk) | 33 / 28 / 102 |
| | **FactInventorySnapshot** | **120,304** |
| | **FactShipmentLine** | **1,071** |
| | **FactInventoryReceipt** | **1,041** |
| | **FactManufacturingBatch** | **601** |
| | agg_wh_med_day / agg_near_expiry / agg_supply_month / agg_fefo_wh_month | 214,075 / 105,172 / 1,597 / 227 |
| `eet` | 14 dims (7 conformed copies + DimZone 25, DimDevice 892, DimVehicle 884, DimTime 1,441, 3 junk) | |
| | **FactSensorReading** | **293,584** |
| | **FactThermalExposureHourly** | **262,349** |
| | **FactExcursion** | **781** |
| | **FactLotMonitoring** | **10,772** |
| | agg_carrier_otif_month / agg_lot_cold_chain_status / agg_excursion_heatmap_vehicle / _zone | 187 / 116 / 51,804 / 210,545 |
| `stg` | 40 scratch tables left by the last run of each transform | |

### 1.3 Publish parity

Every mart is published and in sync — checked table by table, row count by row
count:

```
sdi -> mart      : 10 tables each, IDENTICAL
ier -> mart_ier  : 19 tables each, IDENTICAL
eet -> mart_eet  : 22 tables each, IDENTICAL
```

### 1.4 Is each mart at its post-rehearsal baseline?

| Mart | Baseline per its own log | Live now | At baseline? |
|---|---|---|---|
| SDI | M3 recorded 527,778 / 28,728 | 567,985 / 30,996 | **No** — three further refreshes (2026-03/04/05) were run after M3 |
| IER | M3 post-rehearsal 120,304 snapshot rows @ 2026-02-28 | 120,304 | **Yes** |
| EET | M4 reset left 293,425 sensor rows | 293,584 (+159 valid stream rows), FactExcursion 781 (+4) | **No** — the 2026-03/2026-04 stream rehearsal was re-run on 2026-12-15 and not reset afterwards |

**Decision taken (see D3 in the design):** the state above *is* the Milestone-5
starting point. Nothing is wiped; the 285 EET stream rows and the five SDI
refresh months are additive history. `scripts/ai_reset_to_baseline.sh` must
remove only what the **2026-06 / 2026-07** AI refreshes add, and must leave the
catch-up months in place.

### 1.5 The calendar gap, stated plainly

```
01 master_data        2023-01 .......................... 2026-05   (SDI)
05 pharmacy_sales     2023-01 .......................... 2026-05   (SDI)
06 hospital_demand    2023-01 .......................... 2026-05   (SDI)
02 manufacturing      2023-01 ................ 2026-02            (IER)   3 months behind
03 delivery           2023-01 ................ 2026-02            (IER)   3 months behind
04 warehouse          2023-01 ................ 2026-02            (IER)   3 months behind
07 iot (batch)        2023-01 ........ 2025-12                    (EET)   5 months behind
07 iot (stream)                        2026-03, 2026-04           (EET)   1 month behind
```

**Common end month after catch-up: 2026-05. AI refresh periods: 2026-06 and 2026-07.**

---

## 2. Conformance audit

This is the heart of a fact constellation, so every shared dimension was
compared key by key, not just counted.

### 2.1 Dimensions that physically exist, and who builds them

| Dimension | Lives in | Built by | Extended by |
|---|---|---|---|
| `DimDate` | `sdi` (owner), copies in `ier`, `eet` | `sql/mart/sdi_21_dim_date.sql` | `sql/ier/ier_20_dim_date_extend.sql` (INSERT-only, out to 2029-12-31) |
| `DimMedicine` | `sdi` (owner), copies in `ier`, `eet` | `sql/mart/sdi_22_dim_medicine.sql` (SCD2) | nobody |
| `DimLocation` | `sdi` (owner), copies in `ier`, `eet` | `sql/mart/sdi_23_dim_location.sql` | `sql/ier/ier_21_dim_location_extend.sql` (INSERT-only, 4 warehouse cities) |
| `DimWarehouse` | `ier` (owner), copy in `eet` | `sql/ier/ier_22_dim_warehouse.sql` | nobody |
| `DimBatch` | `ier` (owner), copy in `eet` | `sql/ier/ier_26_dim_batch.sql` | nobody |
| `DimCarrier`, `DimPlant` | `ier` (owner), copies in `eet` | `ier_25`, `ier_24` | nobody |
| `DimStorageZone` | `ier` only | `sql/ier/ier_23_dim_storage_zone.sql` | — |
| `DimZone` | `eet` only | `sql/eet/eet_20_dims.sql` | — |
| `DimTime`, `DimDevice`, `DimVehicle` | `eet` only | `eet_01`, `eet_20` | — |
| `DimPharmacy`, `DimHospital` | `sdi` only | `sdi_24`, `sdi_25` | — |

The copy mechanism is `CREATE OR REPLACE TABLE <mart>."Dim..." AS SELECT * FROM
<owner>."Dim..."` (`ier_28_conformed_copies.sql`, `eet_28_conformed_reads.sql`).
Because the facts resolve their keys against the **owner**, the keys are
identical by construction — and the audit confirms it.

### 2.2 Key-level comparison (mismatch counts)

| Dimension | Pair | rows A | rows B | in A not B | in B not A |
|---|---|---:|---:|---:|---:|
| DimDate | sdi vs ier | 2,558 | 2,558 | **0** | **0** |
| DimDate | sdi vs eet | 2,558 | 2,558 | **0** | **0** |
| DimMedicine | sdi vs ier | 73 | 73 | **0** | **0** |
| DimMedicine | sdi vs eet | 73 | 73 | **0** | **0** |
| DimLocation | sdi vs ier | 23 | 23 | **0** | **0** |
| DimLocation | sdi vs eet | 23 | 23 | **0** | **0** |
| DimWarehouse | ier vs eet | 7 | 7 | **0** | **0** |
| DimBatch | ier vs eet | 602 | 602 | **0** | **0** |
| DimCarrier | ier vs eet | 6 | 6 | **0** | **0** |
| DimPlant | ier vs eet | 5 | 5 | **0** | **0** |

Column lists for `DimMedicine` are identical in all three schemas (20 columns,
same order). The copies published into `mart_ier` / `mart_eet` match their
DuckDB originals row for row (§1.3).

**Verdict: no remapping is needed in `ai`.** The published copies are safe to
treat as one dimension.

### 2.3 The four gaps that *are* real

**Gap 1 — SDI's facts carry no warehouse / lot / batch (H3).**
`sdi.FactPharmacySales` columns are: `DateKey, MedicineKey, PharmacyKey,
SalesTransactionID, CustomerSegment, QuantitySold, ReturnedQty, GrossSales,
Discount, NetSales, SalesTax, COGS, GrossMargin, DaysToExpiryAtSale, MfgCost,
MRP, ListTradePrice, etl_batch_id, loaded_at`. There is **no** column matching
`%arehouse%`, no `WarehouseLotID`, no `ProductionBatchID`. Meanwhile in the ODS:

```
total rows 568,010
SourceWarehouseID non-empty  568,010  (100.0 %)
WarehouseLotID    non-empty  568,010  (100.0 %)
ProductionBatchID non-empty  568,010  (100.0 %)
distribution: WH001 94,538 | WH002 96,060 | WH003 85,022 | WH004 104,706 | WH005 80,276 | WH006 107,408
```

All six warehouses appear. This single omission is why `docs/ier_design.md` R14
("inventory cover against actual demand") was pushed to Phase 4.

**Gap 2 — DimMedicine SCD2 fragments every medicine (H4).**

```
63 MedicineID -> 73 MedicineKey   (IsCurrent: Y 64, N 9)
versions per medicine: MED001 x3, MED017 x3, MED022 x3, MED037 x3, MED040 x2
fact rows sitting on a NON-CURRENT version:
   sdi.FactPharmacySales      50,355
   ier.FactInventorySnapshot  10,272
   eet.FactSensorReading       7,930
```

So **all three marts join the point-in-time version**, not the current one
(§3). Comparing "medicine X across marts" on `MedicineKey` would split MED001's
history into three buckets in every mart.

**Gap 3 — two unconformed zone dimensions (H5).**

| | `ier.DimStorageZone` | `eet.DimZone` |
|---|---|---|
| Members | 84 + Unknown = **85** | 24 + Unknown = **25** |
| Surrogate key | `StorageZoneKey` | `ZoneKey` |
| Natural key | `StorageZoneID` | `ZoneNaturalKey` = `WarehouseID-StorageZoneID` |
| Warehouse link | `WarehouseKey` (a key) | `WarehouseID` (**text**) |
| Zones per warehouse | 12, 12, 12, 24, 12, 12 | 4 each |
| `StorageZoneID` overlap | **15 of 24** | |

04 declares 84 storage zones; 07 instruments 4 per warehouse. The two dims
describe overlapping but different universes with incompatible keys.

**Gap 4 — `eet.FactExcursion` cannot reach a warehouse (H6).**
Its FKs are `DeviceKey, VehicleKey, ZoneKey, MedicineKey, LotKey, CarrierKey,
BreachKindKey, SeverityKey` plus the two episode date keys. `WarehouseKey` is
present on `FactSensorReading`, `FactThermalExposureHourly` and
`FactLotMonitoring` but **missing on `FactExcursion`**.

### 2.4 Two more things to know

* **There is no `DimLot`.** The M4 workbook names one, but no table called
  `DimLot` exists in any schema. `ier.DimBatch` is at **`ProductionBatchID`**
  grain (602 members); `WarehouseLotID` is a **degenerate column** on
  `FactInventorySnapshot` / `FactInventoryReceipt`, and `eet.*."LotKey"` points
  at `DimBatch`, i.e. at the batch, not the warehouse lot. (This was already
  found and fixed once in M4 — see the M4 progress log, transform fix #2.)
* `eet.DimVehicle` has grown to **884** (M4 recorded 867) and `eet.DimDevice` to
  **892** (M4: 891 + Unknown) because the stream rehearsal added members.
  Informational only.

---

## 3. DimMedicine SCD2 — which facts join which version

| Fact | Joins | Evidence |
|---|---|---|
| `sdi.FactPharmacySales` | **point-in-time** | 50,355 rows on non-current versions; 72 distinct `MedicineKey` over 63 `MedicineID` |
| `sdi.FactHospitalDemand` | **point-in-time** | same builder pattern (`sdi_32`) |
| `ier.FactInventorySnapshot` | **point-in-time** | 10,272 rows on non-current versions |
| `ier.FactShipmentLine` / `FactInventoryReceipt` / `FactManufacturingBatch` | **point-in-time** | same `ier_3x` lookup pattern |
| `eet.FactSensorReading` | **point-in-time** | 7,930 rows on non-current versions |
| `eet.FactThermalExposureHourly` / `FactExcursion` / `FactLotMonitoring` | inherited from the reading fact | |

**Can facts from different marts be compared per medicine today?** No. A
medicine with three versions appears as three `MedicineKey` values in every
mart, and the version boundaries are the same in all of them (the dim is one
table), so the split is *consistent* — but it is still a split. Any
`GROUP BY MedicineKey` across marts answers "per medicine-version", not "per
medicine".

**Proposed durable key.** `MedicineID` is already present on every copy of
`DimMedicine`, is stable across versions, and is the natural key of 01. Add a
small conformed dimension:

```
ai."DimMedicineDurable" (DurableMedicineKey INTEGER PK, MedicineID VARCHAR,
                         MedName, TherapeuticClass, DiseaseCategory, ICD10Category,
                         ColdChainFlag, ControlledMedFlag, PackSize, BaseUOM,
                         ShelfLife, StorageMinTempC, StorageMaxTempC, MaxHumidityPct,
                         CurrentMedicineKey)
```

built as `dense_rank() OVER (ORDER BY "MedicineID")` over `sdi."DimMedicine"`
where `MedicineKey > 0`, plus the −1 Unknown member. The attributes carried on
it are the ones that **do not change** across the SCD2 versions (only `PresClass`
and the SCD2 bookkeeping columns change — see §1.1, the generation log's
`presclass_changed` column). Point-in-time attributes (`PresClass`,
`ProductStatus`) stay reachable through `MedicineKey`, which every integrated
fact also keeps as a secondary column.

---

## 4. Integration grain

### 4.1 What each source can be rolled up to

| Source | Native grain | Location it knows | Can roll up to warehouse? |
|---|---|---|---|
| 05 pharmacy sales | transaction (day, pharmacy) | `PharmacyID` → `DimLocation` **and** `SourceWarehouseID` (100 %) | **Yes** — via `SourceWarehouseID` (after the Gap-1 fix) |
| 06 hospital demand | **month**, hospital | `HospitalID` → `DimLocation` (city/state) | **No** — no warehouse column anywhere in 06 |
| 02 manufacturing | batch release event | plant | No (pre-warehouse) |
| 03 delivery | shipment line | `DestinationWarehouseID` → `WarehouseKey` | **Yes** — already a FK on `FactShipmentLine` |
| 04 warehouse | lot × zone × day | `WarehouseID` | **Yes** — native |
| 07 IoT (storage) | reading, zone | `WarehouseID` + `StorageZoneID` | **Yes** — `WarehouseKey` on the fact |
| 07 IoT (transit) | reading, shipment | shipment → destination warehouse | **Yes** — via `VehicleKey` → shipment |

### 4.2 Do warehouses and demand points share a location?

`DimLocation` has 23 members. Warehouses sit in LocationKeys 7 (Dallas TX),
16 (Atlanta GA), 109 (Joliet IL), 110 (Ontario CA), 112 (Worcester MA),
113 (Allentown PA). Pharmacies and hospitals sit in LocationKeys 1–18.

* **City overlap: 2 of 6.** Only Dallas and Atlanta are shared. Joliet, Ontario,
  Worcester and Allentown were added by `ier_21_dim_location_extend.sql` and have
  no pharmacy or hospital in them.
* **State overlap: 6 of 6.** Every warehouse state also has demand points:

| State | pharmacies | hospitals | warehouses |
|---|---:|---:|---:|
| CA | 11 | 1 | 1 (WH004) |
| GA | 6 | 1 | 1 (WH005) |
| IL | 7 | 1 | 1 (WH002) |
| MA | 7 | 1 | 1 (WH006) |
| PA | 14 | 2 | 1 (WH001) |
| TX | 10 | 2 | 1 (WH003) |
| CO, CT, FL, MI, NC, NV, NY, OH, TN | 5–7 each | 0–1 each | **0** |

So nine states have demand and no warehouse. A **state** grain would be lopsided
(6 states complete, 9 demand-only) and would still need an allocation for 06.

### 4.3 Density of the inventory side

```
latest snapshot day 2026-02-28:  140 lot rows across 104 (warehouse, medicine) pairs
ier.agg_wh_med_day:  214,075 rows | 1,133 days | 342 pairs | 110,267 stockout rows
   -> on 2026-02-28 the agg has exactly 104 rows, i.e. only pairs holding stock
```

`agg_wh_med_day` is dense **per pair between that pair's first and last stock
day**, not dense over all (day × pair). On the final day of the window it
degenerates to the pairs that hold stock, so a stockout on the newest day is
invisible there. The 360 fact must build its own dense spine.

### 4.4 Recommendation

> **`FactInventoryPosition360` grain = `DurableMedicineKey × WarehouseKey × DateKey`.**

Reasons, with the evidence above:

1. Four of the five domains — sales (after the Gap-1 fix), supply (03), stock
   (04) and cold chain (07) — reach `WarehouseKey` **natively, through a real
   foreign key, with no allocation**.
2. A state grain adds nothing: every warehouse maps 1:1 to a state, so
   state-level numbers are a pure roll-up of the warehouse grain, and 9 of 15
   states would carry demand with no supply side at all.
3. A pharmacy/city grain is impossible on the supply side: 04 and 03 have no
   notion of a pharmacy.
4. Density is manageable: 63 medicines × 6 warehouses × ~31 days = **~11,718
   rows per refresh month**, ~160 k rows over the full 2023-01 → 2026-07 window.

**The one allocation, stated as an assumption:** hospital demand (06) is monthly
and warehouse-blind. It is spread as

```
daily_hospital_demand(medicine, warehouse, day)
   = monthly_consumed(medicine) / days_in_month
   * warehouse_share(medicine, month)
warehouse_share = that warehouse's share of the medicine's pharmacy sales
                  in the same month (from SourceWarehouseID); equal shares
                  when the medicine had no sales that month
```

so the allocated daily values sum back exactly to 06's monthly totals (a test
enforces this). Hospital measures that must **not** be allocated — forecast vs
consumed, forecast accuracy, service level, unfulfilled demand — live only on
`FactMedicineMonth360`, at `DurableMedicineKey × Month`, unallocated.

---

## 5. Supply vs demand coherence

Per medicine × month over the whole overlapping history (1,815 medicine-months),
comparing `ier.FactInventorySnapshot.DepletionPacks` with
`sdi.FactPharmacySales.QuantitySold + sdi.FactHospitalDemand.ConsumedQty`:

```
n                                     1,815
corr(depletion, sales + hospital)     0.0038
corr(depletion, sales)                0.0866
median ratio depletion/(sales+cons)   0.377
total depletion                    -828,815 packs
total pharmacy sold                 536,852 packs
total hospital consumed           4,631,680 packs
```

Month by month the ratio swings between **−0.73 and +0.90** and changes sign six
times in fourteen months.

Two things are going on:

1. `DepletionPacks = OpeningQuantityPacks − ClosingQuantityPacks`
   (`ier_34_fact_inventory_snapshot.sql`), so it is **signed**: a day when stock
   is replenished contributes a negative number. Summed over three years it is
   negative because the warehouses are net *filling up*. The unsigned outflow
   measures tell a different story: `PickedQuantityPacks` 8,767,203 and
   `ShippedQuantityPacks` 9,283,392 over the same window.
2. The three generators were written independently and never shared a demand
   process. Hospital consumption alone (4.6 M packs) is nine times pharmacy sales
   (0.54 M) and is not reflected in warehouse movement at all.

**Conclusion for D7:** warehouse depletion **cannot** be driven by generated
demand without rewriting the IER depletion engine and invalidating three years
of history. The multi-threaded generator keeps `ier_generate`'s existing
depletion logic unchanged; the coupling it adds between threads is the one the
data *does* support — batch released → shipment line → received lot → IoT
readings. The supply/demand ratio is published on the 360 dashboard as a
*coherence indicator*, with the honest note that the three source systems do not
reconcile, which is itself a realistic finding for an integration project.

---

## 6. Lineage

| Link | Available? | Evidence |
|---|---|---|
| sales (05) → warehouse lot | **Yes, 100 %** | `WarehouseLotID` non-empty on all 568,010 rows |
| sales (05) → production batch | **Yes, 100 %** | `ProductionBatchID` non-empty on all 568,010 rows |
| sales (05) → source warehouse | **Yes, 100 %** | `SourceWarehouseID` non-empty on all 568,010 rows |
| hospital demand (06) → lot / batch / shipment | **No** | 06 has `MedicineID`, `HospitalID`, `HospitalPharmacyID` only — no lot, batch or shipment column |
| excursion (07) → lot / batch | **Yes** | `FactExcursion.LotKey` → `DimBatch` (`ProductionBatchID`); 80 distinct batches have at least one excursion |
| excursion → warehouse | **not directly** | Gap 4 — only via `ZoneKey` → `DimZone.WarehouseID` (text) until fixed |

This restates what M4 found and it still holds. **The recall bridge is on.**

### 6.1 What the batch lifecycle can and cannot cover

```
manufactured -> released -> shipped -> received -> stored -> excursions -> depleted / expired -> SOLD
```

Measured coverage, per `ProductionBatchID`:

| Milestone | Batches | Source |
|---|---:|---|
| ordered / completed / released / expiry known | **601** (100 %) | `ier.FactManufacturingBatch` (all four date keys populated on every row) |
| shipped | **596** | distinct `BatchKey` on `FactShipmentLine` |
| received | **580** | distinct `BatchKey` on `FactInventoryReceipt` |
| first stored | **580** | distinct `BatchKey` on `FactInventorySnapshot` |
| first excursion | **80** | distinct `LotKey` on `FactExcursion` |
| sold through | from 05 `ProductionBatchID` | joinable after the Gap-1 fix |

So `FactBatchLifecycle` can carry **eight** role-playing dates with real data.
What it **cannot** carry: a hospital-side milestone (06 has no batch), and a
pack-level chain of custody (nothing below `SSCC18` at shipment level).

**How the 360 dashboard handles the 06 gap:** hospital demand contributes to the
*demand* and *forecast-accuracy* measures only. The recall-impact page shows
pharmacy-level exposure (pharmacies that sold the affected lot, from 05) and
warehouse-level exposure for hospitals (the warehouse that holds the lot), and
says so on the page.

---

## 7. Airflow

### 7.1 Installation

| Property | Value |
|---|---|
| Version | **3.3.2** |
| Metadata DB | **`sqlite:////home/lenovo/airflow/airflow.db`** |
| Executor | `LocalExecutor` |
| `dags_folder` | `/home/lenovo/pipeline/dags` |
| Triggerer | **not currently run** (the README start routine starts scheduler, api-server and dag-processor only) |

**Consequence (H8):** Grafana's only data source is Postgres, so it cannot see
DAG runs, task instances, retries or durations. Everything the observability
dashboard needs must be written into `meta.*` by our own callbacks.

### 7.2 The 17 DAGs

| DAG | Schedule | Asset inputs | Asset outputs | retries |
|---|---|---|---|---|
| `sdi_generate` | `None` | — | — (triggers `sdi_ingest`) | 2 |
| `sdi_ingest` | `None` | — | `sdi_ods_loaded` | 2 |
| `sdi_transform` | `[sdi_ods_loaded]` | `sdi_ods_loaded` | `sdi_mart_published` | 2 |
| `sdi_query` | `[sdi_mart_published]` | `sdi_mart_published` | — | 2 |
| `sdi_storage_metrics` | `AssetOrTimeSchedule(sdi_mart_published, …)` | `sdi_mart_published` | — | 2 |
| `ier_generate` | `None` | — | — (triggers `ier_ingest`) | 2 |
| `ier_ingest` | `None` | — | `ier_ods_loaded` | 2 |
| `ier_transform` | `[ier_ods_loaded]` | `ier_ods_loaded` | `ier_mart_published` | 2 |
| `ier_query` | `[ier_mart_published]` | `ier_mart_published` | — | 2 |
| `ier_storage_metrics` | `AssetOrTimeSchedule(ier_mart_published, …)` | `ier_mart_published` | — | 2 |
| `eet_ingest_iot` | `None` | — | `eet_ods_loaded` | 1 |
| `eet_stream_ingest` | `timedelta(seconds=90)`, `max_active_runs=1` | — | `eet_stream_complete` | 1 |
| `eet_transform` | `[eet_ods_loaded, eet_stream_complete]` | both | `eet_mart_published` | 2 |
| `eet_query` | `[eet_mart_published]` | `eet_mart_published` | — | 1 |
| `eet_storage_metrics` | `[eet_mart_published]` | `eet_mart_published` | — | 1 |
| `eet_refresh` | `None` | — | — (triggers `ier_generate`, runs the simulator) | 0 |
| `hello_ida` | `None` | — | — | — |

**How a chain starts.** `*_generate` writes CSVs into `landing/` and then
`TriggerDagRunOperator`s the matching `*_ingest`; the ingest DAG emits its ODS
Asset on success; the transform DAG is scheduled **on** that Asset; the transform
emits the mart Asset; query and storage-metrics are scheduled on that. No manual
step between stages. `eet_transform` takes **two** Assets
(`[eet_ods_loaded, eet_stream_complete]`), which in Airflow 3 is an OR over the
list — so either the batch load or a completed stream period wakes it.

**Pools.** `duckdb_writer` with 1 slot; every DuckDB-writing task in all three
marts carries `pool="duckdb_writer"`. `eet_stream_ingest` writes only to
Postgres and deliberately takes no slot.

### 7.3 Retries and callbacks (H10)

Already present:

* `default_args` with `retries` 1–2, `retry_delay=timedelta(minutes=1)` and
  `execution_timeout` 10–60 min on **every** DAG except `eet_refresh`
  (`retries: 0`).
* `dags/ida_dag_utils.py` → `on_failure_callback` writing a `FAILED` row into
  `meta.pipeline_run`. It derives `phase` from the `dag_id` prefix and currently
  knows only `ier`→`P2_IER`, everything else →`P1_SDI` — so it needs an `eet`
  and an `ai` branch.

Missing: exponential backoff (`retry_exponential_backoff`), `on_retry_callback`,
`on_success_callback`, and any record of task-level timings outside SQLite.

### 7.4 Deadline Alerts (H9)

```python
from airflow.sdk.definitions.deadline import DeadlineAlert, DeadlineReference, AsyncCallback
DeadlineAlert(reference, interval, callback, name=None)
DeadlineReference.{DAGRUN_QUEUED_AT, DAGRUN_LOGICAL_DATE, AVERAGE_RUNTIME, FIXED_DATETIME}
DAG(..., deadline=<DeadlineAlert>)        # 'deadline' is in the DAG signature
```

`BaseOperator.__init__` still accepts `sla=` and `DAG(...)` still accepts
`sla_miss_callback=`, but the Airflow source documents both as
*"DEPRECATED — the SLA feature is removed in Airflow 3.0, to be replaced with
DeadlineAlerts in 3.1"*. Neither does anything.

**Plan:** declare a `DeadlineAlert` on `ai_master` (it is the graded feature and
it is the modern API), **and** keep a plain `check_sla` task that compares real
durations and data freshness against `config/ai_sla.yaml` and writes
`meta.sla_log`. The second one is what Grafana reads, and it works whether or not
a triggerer is running.

### 7.5 Cross-mart sensors — which mechanism

Two candidates:

* **Asset conditions** — `schedule=(A & B & C)` using `AssetAll`. Clean, but it
  carries **no period**: an Asset event from a *different* month would satisfy
  it. The AI transform must run for a specific period, so this alone is unsafe.
* **Reschedule-mode `@task.sensor` on `meta`** — poll
  `meta.generation_log` / `meta.pipeline_run` for a row whose `period` equals the
  run's `period` **and** whose status is `SUCCESS`. Period-aware, reads Postgres
  (which Grafana can also see), and in `mode="reschedule"` it releases its worker
  slot between pokes.

`ExternalTaskSensor` exists and takes `deferrable=True`, but a deferrable sensor
needs the triggerer process that this install does not run (§7.1).

**Recommendation: reschedule-mode, period-aware `@task.sensor` tasks polling
`meta`, one per mart.** Reliable without a triggerer, visible in Grafana, and it
cannot be satisfied by the wrong month. The Asset conditions stay as the
*secondary* trigger so the mart DAGs keep cascading on their own.

---

## 8. Generators — what can be reused as functions

| Generator | Entry point | Reads | Writes | Reusable pieces |
|---|---|---|---|---|
| `generator/generate.py` (SDI, 01/05/06) | `generate(period, price_change=0, bad_rows=0, …)` | `data/` source CSVs + `ods.pharmacy_sales` for sequences | `landing/01_…`, `05_…`, `06_…` + `meta.generation_log` | `generate_master()`, `generate_sales()`, `generate_demand()`, `_flip_presclass()`, `_reservoir_sample_sales()`, `_bad_sales_rows()`, `_write_csv()`, `_log_generation()` |
| `generator/ier_generate.py` (02/03/04) | `generate_ier(period, bad_rows=0, run_id=None, dsn=…, seed=None, dry_run=False, …)` | ODS 02/03/04 (valid rows only, post-P28) | `landing/02_…`, `03_…`, `04_…` | `load_state()` → `State`, `Reference`, `generate_manufacturing(period, rng, ref, st)`, `generate_delivery(…, batches)`, `generate_warehouse(…, lines, window)`, `_step(lot, day, …)` (the per-lot day engine), `_bad_rows()`, `_log_generation()` |
| `generator/eet_generate.py` (07) | `run(period, stream_seconds, bad_rows, excursions, …)` | a per-device Gaussian fitted over the 07 history + `ods.manufacturer_delivery` for the period's shipments | `data/stream_landing/stream_<period>_*.csv` + `_DONE_<period>.marker` | `learn_profiles()`, `fetch_period_shipments(period)`, `make_reading(rng, seq, device_id, profile, …)`, `write_batch(rows, out_dir, period, batch_seq)` |

**Assessment:** all three are already written as functions with explicit
parameters, deterministic seeds (`int(YYYYMM)`) and no module-level side effects.
`ai_generate` can import and call them **without copy-paste**:

* thread **01** → `generate.generate_master()`
* thread **02** → `ier_generate.generate_manufacturing()`
* thread **03** → `ier_generate.generate_delivery()`
* thread **04** → `ier_generate.generate_warehouse()` / `_step()`
* thread **05** → `generate.generate_sales()`
* thread **06** → `generate.generate_demand()`
* thread **07** → `eet_generate.make_reading()` / `write_batch()`

Two refactors are needed, both additive:

1. `generate_ier()` and `generate()` currently own the whole month end to end
   (state → generate → write → log). The per-source functions must be callable
   on their own with an injected `Reference`/`State` and an output directory.
   Extract a `prepare_state(period, …)` helper; leave the existing entry points
   calling it, so `sdi_generate` / `ier_generate` keep working byte-identically.
2. `_write_csv()` writes straight to the final name. For the watcher-safety rule
   (write to a temp name, then rename) add an `atomic=True` option to
   `_write_csv()`, used by the threads.

**Why Python threads are fine here:** every thread is I/O-bound — CSV writes,
`psycopg2` round-trips and `time.sleep()` on the simulated clock — and all three
release the GIL. The CPU-heavy work (DuckDB) is in the transform, not the
generator.

---

## 9. Grafana and Power BI — what already exists

### 9.1 Grafana: 11 dashboards, 74 panels (`bi/grafana/dashboards/*.json`)

| Dashboard | Refresh | Panels |
|---|---|---:|
| `sdi_batch_ingestion` | 10 s | 5 |
| `sdi_data_quality` | 10 s | 6 |
| `sdi_query_performance` | 10 s | 6 |
| `sdi_storage` | 10 s | 7 |
| `ier_batch_ingestion` | 30 s | 6 |
| `ier_data_quality` | 30 s | 6 |
| `ier_inventory_ops` | 30 s | 9 |
| `ier_query_performance` | 30 s | 6 |
| `ier_storage` | 30 s | 6 |
| `eet_cold_chain` | 30 s | 9 |
| `eet_streaming` | **5 s** | 8 |

Panels worth lifting wholesale into the unified observability screen: SDI/IER
"Load duration per source file", "Batch success rate", "Rows loaded per source
file", "Last N loads"; IER "Per-rule checked/failed"; the query-performance
"base vs aggregate" bar; the storage pie and per-table census; and all eight
streaming panels (throughput, avg/p95 latency, dropped-by-reason, recent
micro-batches).

**Gaps found:** there is **no** EET batch-ingestion, data-quality, storage or
query-performance dashboard, even though `eet_query` and `eet_storage_metrics`
write `meta` rows tagged `mart='eet'`. The dashboards hard-code their mart in the
SQL rather than using a Grafana `mart` variable, so adding `ai` means either a
new per-mart copy or (better) one unified screen with a `mart` template variable.
Every panel reads `meta.*` or `mart_*.*` only — never `ods.*` — which is the M3
**P32** lesson and must be kept for `ai`.

### 9.2 Power BI

| Artefact | State |
|---|---|
| `powerbi/sdi_business_v5.pbip` + `.pbix` | SDI report, 3+ pages, the **v5 shell** every later report copies |
| `powerbi/first/sdi_business.pbip` | earlier draft, 3 pages |
| `bi/powerbi/ier_inventory.pbix` | IER report, 4 pages (Stock Health, Expiry Risk, FEFO, Replenishment), 55–58 measures |
| `bi/powerbi/eet_cold_chain.pbix` | EET report, 4 pages |
| `tools/powerbi/build_ier_report.py` + `ier_model_spec.py` | programmatic .pbip builder |
| `tools/powerbi/build_eet_report.py` + `eet_model_spec.py` | same, for EET |
| `powerbi/gen_pbip.py` | writes the .pbip, embeds the WSL IP via a `PgServer` parameter |

`powerbi/` is **gitignored** (`/powerbi/`) because the generated project embeds
the machine's WSL IP; the builders under `tools/powerbi/` are tracked. So the AI
report follows the same route: `tools/powerbi/ai_model_spec.py` +
`build_ai_report.py`, tracked; the generated `.pbip`, not.

### 9.3 Design workbook template

`Milestone-4-Deliverables/Milestone.4.EET.DWH.Excel.xlsx` — 7 sheets:
**ReadMe, Business.Req.XRay, OLTP.XRay, Transform.OLTP, Dim.Tables, Fact.Table,
Star.Schema**. The BI workbook is the DWH workbook plus a **BI.Dynamics** sheet.
`tools/build_eet_dwh_excel.py` copies the previous milestone's file so every
style, width, merge and font is inherited, then overwrites cell values with
`put()` (which routes merged cells to their anchor) after `clear_sheet_body()`.
Milestone 5 reuses that machinery exactly.

---

## 10. Public-repo readiness

### 10.1 Secrets in tracked files (H11)

246 files are tracked. **36 of them contain the two literal DB passwords (the `ida_user` and `bi_reader` ones -- they are in README.md, "One-time setup", if you need to recall the exact values):**

```
README.md (5 hits)
bi/grafana/provisioning/datasources/ida_postgres.yaml   (password: <bi-reader-password>)
serving/publish_mart.py              transform/transform_lib.py
ingestion/ingest_api.py              ingestion/storage_metrics.py
ingestion/ier_storage_census.py      query/query_runner.py
query/ier_query_runner.py            generator/generate.py
generator/ier_generate.py            generator/eet_generate.py
scripts/airflow_env.sh (2)           scripts/setup_pipeline_db.sh
scripts/setup_wsl_admin.sh (4)
sql/postgres/00..12 + 90             (14 files, in the run-me header comment)
sql/queries/eet_e5_batch_traceability.sql
docs/powerbi_build_guide.md (4)      docs/milestone1_demo_script.md (3)
docs/milestone3/Milestone.3.IER.DWH.BI.Video_Script.md (3)
docs/milestone3/Milestone.3.IER.Demo.Script.5min.md
docs/build_generator_report.py       docs/archive/build_design_xlsx.py
```

Two shapes:

* **Python/SQL defaults** — `PG_DSN = os.environ.get("IDA_PG_DSN", "… password=<db-password>")`.
  Fix: default to no password and read `~/.pgpass` or `PGPASSWORD`, with a
  committed `config/pg_dsn.example`.
* **Comment lines** — `PGPASSWORD=<db-password> psql -h localhost …` in the header of
  every `sql/postgres/*.sql`. Fix: `PGPASSWORD="$IDA_PG_PASSWORD" psql …`.

`bi/grafana/provisioning/datasources/ida_postgres.yaml` is the only file where a
password is *live configuration* rather than documentation — it must become
`$IDA_BI_PASSWORD`.

`bi/grafana/import_dashboards.sh` / `export_dashboards.sh` already do this right
(`: "${GRAFANA_PASSWORD:?set GRAFANA_PASSWORD (do not hard-code it)}"`) and are
the model to copy.

### 10.2 Large files

No tracked file exceeds **5 MB**; the GitHub 100 MB limit is nowhere near.

| File | Size |
|---|---|
| `oversampled_data/05_pharmacy_sales_data__gen_2026-01/02/03.*.csv` | 5 MB each |
| `bi/powerbi/ier_inventory.pbix`, `Milestone-3-Deliverables/ier_inventory.pbix` | 5 MB each |

The things that *would* be too big are already ignored: `marts/*.duckdb`,
`marts/partitions/`, `data/`, `landing/`, `archive/`, `logs/`, `/powerbi/`,
`/docs/`, the portable Grafana install.

### 10.3 `.gitignore` check

`docs/` is ignored but 40+ files under it are tracked (force-added in earlier
milestones) — so Milestone 5's docs need `git add -f` too.
`Milestone-5-Deliverables/` is **not** ignored (`git check-ignore` confirms), so
it will be tracked normally. All four existing `Milestone-N-Deliverables/`
folders are tracked (3, 4, 5 and 9 files respectively).

---

## 11. Lessons from M3 and M4 that shape M5

| Lesson | Source | How it shapes Milestone 5 |
|---|---|---|
| **P27** rejected rows re-rejected on every run | M3 | Any new validation in `ai` matches `ods.rejected_rows` on natural key **+** the ingest batch id |
| **P28** generator carried a deliberately-bad row forward | M3 | Every `ai_generate` thread seeds its state from **validated** rows only |
| **P30** extending a conformed dim breaks the other mart's regression until it republishes | M3 | The AI refresh months (2026-06/07) stay inside `DimDate` (→2029-12-31) and add no new cities, so no republish cascade. The **catch-up** months are inside it too. Verified: `DimDate` max = 20291231 |
| **P31** base-vs-agg float comparison blew up on a rounding edge | M3 | The three-variant benchmark reuses `_rows_match()` with its 0.011 float tolerance |
| **P32** Grafana panels querying `ods.*` fail for `bi_reader` | M3 | Every AI panel reads `meta.*` or `mart_ai.*` only; every panel is re-run as `bi_reader` before STOP 2 |
| **P33** reset script had hard-coded paths | M3 | `ai_reset_to_baseline.sh` takes `LANDING_DIR`/`ARCHIVE_DIR`/`STREAM_LANDING_DIR` from `scripts/airflow_env.sh` |
| **P34** WSL stops the idle VM and Postgres with it | M3 | Video pre-flight: keep an Ubuntu terminal open; `hostname -I` → `PgServer` |
| **P35** two measures disagreed because one cut at ≤60 d and the other at ≤90 d | M3 | Every AI threshold lives once, in `config/ai_thresholds.yaml`, loaded into `stg._ai_thresholds` and read by the SQL — the IER precedent |
| **E1/E2** `openpyxl` merged-cell write errors | M4 | `tools/build_ai_dwh_excel.py` reuses `clear_sheet_body()` / `put()` verbatim |
| **E3/E4** assumed `meta` columns that did not exist | M4 | Every new `meta` write in M5 was checked against the live DDL **before** being designed (see §1 and H12) |
| **DuckDB fan-out**: `sum(... count(*) OVER ...)` rejected; a device×lot join blew up per-lot sums (M4 transform fix 5 and the `eet_query` e3 rewrite) | M4 | D10's "naive multi-fact join" demo is exactly this trap, deliberately shown with the wrong total next to the right one |
| **`DimBatch` is at `ProductionBatchID` grain, not lot** (M4 transform fix 2) | M4 | `FactBatchLifecycle` is at batch grain; lot-level steps use the degenerate `WarehouseLotID` |
| **Empty landing folder does not cascade** | M3/M4 | `ai_master` starts with generation, so the demo starts with one trigger |
| **`eet_refresh`'s advertised `skip_ier` did not work** until a branch-join was added | M4 | `ai_master` uses explicit branch-joins, never a bare branch with two downstreams |
| **Timing**: M3's live verification took a full day on a 3.8 GB WSL VM; `ier_transform` alone is 88–288 s | M3/M4 | Expect `ai_master` ≈ 8–14 min end to end; the video script must plan for a cut |

---

## 12. How each default decision fares

| D | Verdict |
|---|---|
| **D1** storage layout (`ai` schema → `mart_ai`) | **Holds.** `publish_mart.MARTS` takes a third pair in one line; `FORBIDDEN_TARGETS` already blocks everything dangerous. Needs `sql/postgres/15_mart_ai_access.sql` + `16_bi_views_ai.sql`. |
| **D2** one version of each conformed dim | **Holds, but narrows.** The dims already match (H2). The work is Gaps 1–4 of §2.3. |
| **D3** common calendar | **Holds, and is mandatory.** Catch-up = IER 2026-03/04/05 + EET 07 stream 2026-05. Refresh periods 2026-06 / 2026-07. |
| **D4** durable medicine key | **Holds, and is required** (H4). `DimMedicineDurable` keyed on `MedicineID`. |
| **D5** integrated facts | **Holds**, at warehouse grain (§4.4). Recall bridge is **on** (§6). |
| **D6** decision rules | **Holds.** Lead time: median **2 days**, σ **1.63**, range 1–10 over 1,071 shipment lines — so safety stock is small and the reorder point is dominated by average demand. FEFO violation on **49.5 %** of applicable lot-days feeds the "redistribute" rule. |
| **D7** multi-threaded generator | **Holds, minus the depletion↔demand link** (H7). Thread handoffs batch→shipment→lot→IoT are all supported by the data. |
| **D8** master orchestration | **Holds**, with reschedule-mode period-aware sensors instead of deferrable ones (§7.5) and a belt-and-braces SLA task beside the Deadline Alert (§7.4). |
| **D9** single DuckDB writer | **Holds**, unchanged — and the sensors must be reschedule-mode precisely so they do not hold a slot. |
| **D10** multi-fact query optimisation | **Holds**, after adding `meta.query_log.variant` (H12). |
| **D11** deliverable labels | **Holds.** |

---

## 13. Open issues going into Phase 1

1. **EET is not at its M4 baseline** (§1.4). We adopt the current state as the M5
   baseline. If the team would rather reset EET first, the catch-up becomes
   "EET 2026-03, 2026-04, 2026-05".
2. **Hospital-demand allocation** (§4.4) is an assumption with a real effect on
   every per-warehouse demand number. The alternative is to leave 06 out of the
   daily fact entirely and show it only monthly. Phase 1 assumes the allocation,
   with the month-total test as the guard.
3. **Gap-1 fix shape.** Adding `SourceWarehouseID` / `WarehouseLotID` /
   `ProductionBatchID` to `sdi.FactPharmacySales` as **degenerate text columns**
   keeps SDI standalone-buildable; resolving them to `WarehouseKey` / `BatchKey`
   inside `sdi` would make `sdi_transform` depend on `ier.DimWarehouse`, which
   `ier_28` copies *from* `sdi` — a build cycle. **Phase 1 assumes the
   degenerate-column form, resolved to keys in `ai`.**
4. **`agg_wh_med_day` is not fully dense** (§4.3), so the AI 360 fact builds its
   own spine from `DimDate × DimMedicineDurable × DimWarehouse` restricted to
   "active" medicines. "Active" needs a definition — Phase 1 proposes *the
   medicine was manufactured, shipped, stored or sold at least once in the
   trailing 365 days*.
5. **The DWH workbook template has 7 sheets**, but Phase 1 items 5 and 6 ask for
   a query-layer sheet and an orchestration sheet. Phase 1 keeps the 7 template
   sheets identical in name, order and style and **appends** `Query.Layer` and
   `Orchestration`. Flagged for the team at STOP 1.
6. **No triggerer process** (§7.1). If the team wants the `DeadlineAlert`
   callback to actually fire in the demo, `airflow triggerer` has to join the
   start routine. The `meta.sla_log` task works either way.

---

**Headline numbers for STOP 1**

* Calendar gap: SDI **2026-05**, IER **2026-02**, EET batch **2025-12** / stream **2026-04**. Catch-up: IER ×3 months + EET ×1. Refreshes: **2026-06**, **2026-07**.
* Conformed-dim mismatches on shared keys: **0** across all 10 comparisons.
* Real conformance gaps: **4** (no warehouse/lot/batch on SDI facts; SCD2 fragmentation 50,355 + 10,272 + 7,930 rows; two zone dims 84 vs 24 with 15 overlapping; no `WarehouseKey` on `FactExcursion`).
* Integration grain: **DurableMedicine × Warehouse × Day**, 4 of 5 domains native, 1 allocation (06).
* Supply vs demand correlation: **0.004** — no usable relation; depletion stays as-is.
* Lineage: **100 %** of 568,010 sales rows carry lot + batch + source warehouse → recall bridge **on**.
* Airflow: **3.3.2**, metadata DB **SQLite**, Deadline Alerts **supported**, `sla=` **dead**, retries **already configured everywhere**.
* Secrets: **36 tracked files**. Largest tracked file: **5 MB**.
