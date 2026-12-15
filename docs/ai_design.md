# Phase 4 Bonus — the All-Integrated (AI) Enterprise Fact Constellation: design

> Readable companion to
> `Milestone-5-Deliverables/Milestone.5.AI.DWH.Excel.xlsx`, which is the source
> of truth. Both are written from
> [`docs/milestone5_discovery.md`](milestone5_discovery.md) (Phase 0). Where this
> document and the workbook disagree, the workbook wins.

**Group:** Zainab Irfan Ansari — 29091 ; Sumaiya Batool — 29295 ; Ammar Khan — 29296

| | |
|---|---|
| Mart | **AI (All Integrated)** — the Enterprise Fact Constellation |
| Unifies | SDI (01, 05, 06) · IER (02, 03, 04) · EET (03, 04, 07) |
| Source files | all seven: 01 master, 02 manufacturing, 03 delivery, 04 warehouse, 05 pharmacy sales, 06 hospital demand, 07 IoT streaming |
| DuckDB schema | `ai` (same file: `marts/sdi_mart.duckdb`) |
| Published Postgres schema | `mart_ai` |
| Facts in the constellation | **13** — 10 existing (2 SDI + 4 IER + 4 EET) + **3 new integrated** + 1 bridge |
| New dimensions | **1** (`DimMedicineDurable`) — everything else is reused |
| Integration grain | **DurableMedicine × Warehouse × Day** |
| Common calendar | catch-up to **2026-05**; refreshes **2026-06** and **2026-07** |
| Thresholds | `config/ai_thresholds.yaml` (one file, loaded into `stg._ai_thresholds`) |

---

## 1. The problem this phase solves

The three marts each answer their own half-question:

* **SDI** knows how much was sold and demanded — but not what is in stock.
* **IER** knows what is in stock and what is expiring — but measures demand as
  *warehouse depletion*, which is not customer demand.
* **EET** knows which lots were temperature-breached — but not what that stock
  is worth or whether it was needed.

`docs/ier_design.md` says so explicitly: **R12** (a true reorder point /
safety-stock breach), **R14** (inventory cover against actual pharmacy and
hospital demand) and **R15** (predicted stockouts) were all marked
*"NOT ANSWERABLE / PHASE 4"*. This phase answers all three.

**The inventory management problem, stated as four pillars:**

| Pillar | The question | Why one mart alone cannot answer it |
|---|---|---|
| **Stockout** | Will we run out of medicine X at warehouse W, and when? | Needs IER's on-hand **and** SDI's real demand **and** IER's lead time |
| **Overstock** | Where is capital sitting still? | Needs on-hand measured against real demand, not depletion |
| **Expiry waste** | Which near-expiry packs will demand not absorb in time? | Needs IER's expiry ladder **and** SDI's demand velocity |
| **Cold-chain breach** | How much stock is unsellable because the chain broke? | Needs EET's excursions **and** IER's lot quantities **and** SDI's value |

Every one of the four is a **cross-mart** question. That is the case for a fact
constellation rather than a fourth independent star.

---

## 2. What Phase 0 found that changed the design

| Finding | Design consequence |
|---|---|
| The marts are on three different calendars (SDI 2026-05, IER 2026-02, EET 2025-12/2026-04) | A **one-time catch-up** runs before the baseline (§4) |
| The conformed dims already match key for key — 0 mismatches in 10 comparisons | No remapping layer; the constellation reads the published copies directly |
| `sdi.FactPharmacySales` has no warehouse, lot or batch column, although 05 carries all three on 100 % of rows | **The** conformance fix: add them as degenerate columns at the source (§3.1) |
| All three marts join a **point-in-time** DimMedicine version (50,355 + 10,272 + 7,930 fact rows on non-current versions) | `DimMedicineDurable` on `MedicineID` (§3.2) |
| Two unconformed zone dims (84 vs 24 members, 15 overlapping) | Conform at `WarehouseKey`; publish "stock in unmonitored zones" as a KPI (§3.3) |
| `eet.FactExcursion` has no `WarehouseKey` | Add it at the source (§3.4) |
| Depletion and demand correlate at **0.004** | The generator does **not** drive depletion from demand; the ratio is published as a coherence indicator (§6.4) |
| Airflow's metadata DB is SQLite | Pipeline health is written to `meta.*` by callbacks, not read from Airflow (§7.3) |
| Deadline Alerts exist in 3.3.2; `sla=` is dead | `DeadlineAlert` on `ai_master` **plus** our own `meta.sla_log` task (§7.4) |

---

## 3. Conformance fixes (decision D2)

Four fixes, each at the **source** — the builder of the thing — never remapped
inside `ai`.

### 3.1 Give SDI's sales fact its warehouse, lot and batch

`sql/mart/sdi_31_fact_sales.sql` gains three **degenerate** columns, carried
straight through from the ODS:

```
"SourceWarehouseID"  VARCHAR   -- WH001..WH006, 100 % populated
"WarehouseLotID"     VARCHAR   -- 100 % populated
"ProductionBatchID"  VARCHAR   -- 100 % populated
```

They stay as natural keys, not surrogate keys. Resolving them to
`WarehouseKey` / `BatchKey` inside `sdi` would make `sdi_transform` read
`ier.DimWarehouse`, which `ier_28` copies *from* `sdi` — a build cycle. `ai`
resolves them in one join each, which costs nothing at the aggregated grain.

SDI's own 19 tests stay green (nothing existing changes), and a new SDI test
asserts the three columns are non-empty on every row.

### 3.2 `DimMedicineDurable` — the durable key (decision D4)

```sql
CREATE OR REPLACE TABLE ai."DimMedicineDurable" AS
SELECT dense_rank() OVER (ORDER BY "MedicineID")        AS "DurableMedicineKey",
       "MedicineID", any_value("MedName")               AS "MedName",
       any_value("TherapeuticClass") …                  -- attributes that never change
       max("MedicineKey") FILTER (WHERE "IsCurrent"='Y') AS "CurrentMedicineKey"
FROM sdi."DimMedicine" WHERE "MedicineKey" > 0
GROUP BY "MedicineID";
-- plus the (-1, 'UNKNOWN') member
```

63 real members + Unknown. Only `PresClass` and the SCD2 bookkeeping columns
differ between a medicine's versions, so every other attribute is safe to carry
on the durable row. Point-in-time attributes stay reachable: every integrated
fact also keeps the current `MedicineKey`, and the version-level dim is still
there for anyone who wants it.

### 3.3 Zones conform at warehouse, not at zone

`ier.DimStorageZone` (84 members, keyed `StorageZoneID`) and `eet.DimZone`
(24 members, keyed `WarehouseID-StorageZoneID`, warehouse held as **text**)
describe overlapping but different universes. The cheap, honest fix:

* `eet_20_dims.sql` adds a real `WarehouseKey` to `eet.DimZone` (resolved
  against `ier.DimWarehouse`), so EET rolls up to warehouse through a key.
* The constellation conforms at `WarehouseKey`. Zone stays a mart-local dim in
  both marts and the workbook says so.
* The 24/84 coverage gap becomes a **KPI**, not a defect: *"packs of
  cold-chain stock held in zones with no sensor"* goes on the 360 Executive
  Overview, because unmonitored cold-chain stock is a compliance exposure.

### 3.4 `FactExcursion` gains a `WarehouseKey`

`eet_01_schema.sql` + `eet_33_fact_excursion.sql`: resolve the warehouse from
`DimZone` for storage episodes and from the shipment's destination for transit
episodes, with `-1` where neither applies. Without it a breach cannot be drilled
across to the integration grain.

### 3.5 The constellation FK test

One new test, run on every `ai_transform`:

> For every fact in `sdi`, `ier`, `eet` and `ai`, and for every conformed-dim
> foreign key on it, the key resolves to a member of the **shared** dimension.
> Zero orphans, `-1` Unknown excluded and counted separately.

---

## 4. The common calendar (decision D3)

```
catch-up (once, through the real per-mart DAGs, logged mart='ai_catchup'):
    ier_generate  2026-03  ->  ier_ingest -> ier_transform
    ier_generate  2026-04  ->  ...
    ier_generate  2026-05  ->  ...
    eet 07 stream 2026-05  ->  eet_stream_ingest -> eet_transform
  => every one of the seven sources now ends at 2026-05

baseline  = that state.  The reset script restores exactly this.

refresh 1 = ai_master --conf {"period":"2026-06", …}   all 7 sources move together
refresh 2 = ai_master --conf {"period":"2026-07", …}   all 7 sources move together
```

SDI is **not** rolled back — nothing is ever wiped. The catch-up only moves the
laggards forward. It is part of the baseline: `ai_reset_to_baseline.sh` removes
only what 2026-06 and 2026-07 added.

The EET stream rows from 2026-03 and 2026-04 that are still in the ODS from the
M4 rehearsal are kept and treated as history (Phase 0 §1.4).

Every catch-up and refresh month stays inside `DimDate` (which runs to
2029-12-31) and adds no new cities, so the M3 **P30** republish cascade cannot
fire.

---

## 5. The constellation

### 5.1 Every fact, its grain and its type

| # | Fact | Mart | Grain | Type |
|---|---|---|---|---|
| 1 | `FactPharmacySales` | SDI | one sales transaction line | Transaction |
| 2 | `FactHospitalDemand` | SDI | hospital × medicine × **month** | Periodic snapshot |
| 3 | `FactManufacturingBatch` | IER | one manufacturing order | Transaction |
| 4 | `FactShipmentLine` | IER | shipment × line | **Accumulating snapshot** (4 milestones) |
| 5 | `FactInventoryReceipt` | IER | one warehouse lot receipt | Transaction |
| 6 | `FactInventorySnapshot` | IER | lot × zone × **day** | Periodic snapshot |
| 7 | `FactSensorReading` | EET | one sensor reading | Transaction |
| 8 | `FactThermalExposureHourly` | EET | device × **hour** | Periodic snapshot |
| 9 | `FactExcursion` | EET | one excursion episode | Event |
| 10 | `FactLotMonitoring` | EET | lot × device × day | Factless (coverage) |
| **11** | **`FactInventoryPosition360`** | **AI** | **durable medicine × warehouse × day** | **Periodic snapshot** |
| **12** | **`FactMedicineMonth360`** | **AI** | **durable medicine × warehouse × month** (warehouse −1 = national) | **Periodic snapshot** |
| **13** | **`FactBatchLifecycle`** | **AI** | **one production batch** | **Accumulating snapshot** |
| **14** | **`BridgeRecallImpact`** | **AI** | excursion × lot × warehouse × pharmacy × sale day | **Factless bridge** |

**The constellation does not duplicate rows.** Facts 1–10 stay exactly where
they are. Schema `ai` holds (a) views over them so the whole constellation is
queryable from one schema, (b) facts 11–14, (c) the aggregates of §8.

### 5.2 Final bus matrix

`X` = direct foreign key · `D` = degenerate / natural key only · `R` = reached by
roll-up through another conformed dim · blank = not applicable.

| Dim \ Fact | PharmSales | HospDemand | MfgBatch | ShipLine | InvReceipt | InvSnapshot | SensorRead | ThermalHr | Excursion | LotMonitor | **InvPos360** | **MedMonth360** | **BatchLifecycle** | **RecallBridge** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **DimDate** | X | X | X | X | X | X | X | X | X | X | **X** | **X** | **X** | **X** |
| **DimMedicine** (SCD2) | X | X | X | X | X | X | X | X | X | X | **X** | **X** | | |
| **DimMedicineDurable** *(new, M5)* | R | R | R | R | R | R | R | R | R | R | **X** | **X** | **X** | R |
| **DimWarehouse** | **D → X (M5)** | | | X | X | X | X | X | **X (M5)** | X | **X** | **X** | **X** | **X** |
| **DimLocation** | R | R | | R | R | R | R | | | | **R** | **R** | | |
| **DimBatch** | **D (M5)** | | X | X | X | X | | X | X | X | R | | **X** | **X** |
| **DimPlant** | | | X | X | | | | | | | R | **X** | **X** | |
| **DimCarrier** | | | | X | | | X | X | X | | | **X** | | |
| DimPharmacy | X | | | | | | | | | | | | | **X** |
| DimHospital | | X | | | | | | | | | | | | |
| DimStorageZone (IER) | | | | | X | X | | | | | R | | | |
| DimZone (EET) | | | | | | | X | X | X | X | R | | | |
| DimDevice | | | | | | | X | X | X | X | | | | |
| DimVehicle | | | | D | | | X | X | X | X | | | | |
| DimTime | | | | | | | X | R | | | | | | |
| DimMfgStatus | | | X | | | | | | | | | | R | |
| DimDeliveryStatus | | | | X | | | | | | | | | | |
| DimInventoryStatus | | | | | | X | | | | | R | | | |
| DimReadingQuality / DimBreachKind / DimSeverity | | | | | | | X | X | X | | | | | |

**Dims unified in M5, and how**

| Dim | What was wrong | Fix |
|---|---|---|
| `DimWarehouse` | SDI's sales fact could not reach it at all | Degenerate `SourceWarehouseID` added to `sdi.FactPharmacySales`, resolved to `WarehouseKey` in `ai` |
| `DimWarehouse` | `eet.FactExcursion` had no `WarehouseKey` | Added to the EET schema and fact builder |
| `DimMedicine` | SCD2 fragmented every medicine across its versions | `DimMedicineDurable` on `MedicineID`, used by every integrated fact |
| `DimBatch` | SDI's sales fact could not reach it | Degenerate `ProductionBatchID` added, resolved in `ai` |
| `DimZone` / `DimStorageZone` | two member sets (24 vs 84), incompatible keys, EET held warehouse as text | `WarehouseKey` added to `eet.DimZone`; the constellation conforms at warehouse; coverage gap published as a KPI |
| `DimDate`, `DimLocation`, `DimCarrier`, `DimPlant` | nothing — 0 mismatches | reused unchanged |

### 5.3 How the integrated facts are built: drill-across, never a direct join

```
            WRONG (the fan-out trap)                 RIGHT (drill-across)
  FactPharmacySales  x  FactInventorySnapshot    agg each fact to
      ON medicine AND date                        (durable medicine, warehouse, day)
  -> one sales row multiplied by every lot        FIRST, then FULL OUTER JOIN
     of that medicine in every warehouse             the aggregates on the
  -> sales totals inflated by ~140x                  three-part conformed key
```

Each source fact is reduced to the shared grain in its own CTE first:

| Source fact | Reduced by | To the grain |
|---|---|---|
| `FactPharmacySales` | `sum(QuantitySold)`, `sum(NetSales)`, `sum(GrossMargin)` grouped by durable medicine, `SourceWarehouseID`→`WarehouseKey`, `DateKey` | medicine × warehouse × day |
| `FactHospitalDemand` | monthly → daily by `even_days`, then allocated to warehouses by pharmacy-sales share | medicine × warehouse × day |
| `FactManufacturingBatch` | `count(*)`, `sum(ReleasedQuantityPacks)` by `BatchReleaseDateKey` | medicine × (plant) × day |
| `FactShipmentLine` | `sum(ShippedQuantityPacks)` by dispatch day; in-transit = dispatched and not yet stocked as at the day | medicine × destination warehouse × day |
| `FactInventoryReceipt` | `sum(ReceivedQuantityPacks)` by receipt day | medicine × warehouse × day |
| `FactInventorySnapshot` | `sum` of on-hand / available / quarantined / expired / near-expiry-by-bucket / value | medicine × warehouse × day |
| `FactThermalExposureHourly` | `sum(ReadingsCount)`, `sum(MinutesOutOfRange)`, `sum(DegreeMinutes)` | medicine × warehouse × day |
| `FactExcursion` | `count(*)`, `count(distinct LotKey)` by episode start day | medicine × warehouse × day |

Then the eight aggregates are joined onto the **dense spine**
(`DimDate × active DimMedicineDurable × DimWarehouse`, see
`ai_thresholds.spine`) so a day with no stock and no sales still produces a row
— which is the only way a stockout is visible.

---

## 6. The inventory decision rules (decision D6)

Every number below lives in `config/ai_thresholds.yaml` and nowhere else.

### 6.1 Replenishment

```
LeadTimeDays   = median(ier.FactShipmentLine.ActualLeadTimeDays)   -- MEASURED, = 2 days
                 clamped into [1, 60]
AvgDailyDemand30 = mean over the trailing 30 days of
                   (pharmacy UnitsSold + allocated HospitalConsumed)
SafetyStock    = 1.645 * stdev(daily demand over 90 days) * sqrt(LeadTimeDays)
ReorderPoint   = AvgDailyDemand30 * LeadTimeDays + SafetyStock
DaysOfCover    = AvailableForDecisionPacks / NULLIF(AvgDailyDemand30, 0)
ProjectedStockoutDate = SnapshotDate + DaysOfCover days   (NULL when demand is 0)
SuggestedReorderPacks = max(0, ReorderPoint + AvgDailyDemand30 * 7
                            - AvailableForDecisionPacks - InTransitPacks)
```

`z = 1.645` comes from a 95 % service level, stated as an assumption. With a
2-day lead time and σ ≈ 1.63 days the safety stock is small, so the reorder
point is dominated by average demand — which is the honest reading of this data
and is said so in the report.

### 6.2 Available stock for decisions

```
AvailableForDecisionPacks = AvailableQuantityPacks
                          - QuarantineQuantityPacks
                          - packs on lots flagged by the cold chain
```

A lot is **cold-chain flagged** when, in the trailing 30 days, it saw an
excursion of severity `Major` or worse **or** accumulated more than
120 °C·minutes outside range. It is a **quarantine candidate** at severity
`Critical`. Publishing plain on-hand instead would promise stock QA has frozen.

### 6.3 Expiry waste risk

```
ExpiryWasteRiskPacks = max(0, NearExpiry90Packs - AvgDailyDemand30 * DaysToExpiry)
```

i.e. near-expiry packs that demand cannot absorb before they expire. When the
risk is positive **and** FEFO compliance for that warehouse is under 60 %, the
action is *redistribute* rather than *reduce orders* — the stock is there, it is
simply being picked in the wrong order. (IER measures FEFO violation on 49.5 %
of applicable lot-days, so this branch fires often.)

### 6.4 The ActionFlag

One value per medicine × warehouse × day, first match wins:

| Priority | Flag | Condition |
|---:|---|---|
| 1 | **Quarantine & investigate** | a `Critical` excursion touched stock in hand |
| 2 | **Reorder now** | `AvailableForDecision < ReorderPoint` and `InTransit = 0` |
| 3 | **Expedite** | `AvailableForDecision < ReorderPoint` and `InTransit > 0` |
| 4 | **Transfer** | another warehouse has > 120 days of cover while this one is at risk, and the surplus is ≥ 50 packs |
| 5 | **Push sales / redistribute** | `ExpiryWasteRiskPacks > 0` |
| 6 | **Reduce orders** | `DaysOfCover > 90` |
| 7 | **OK** | none of the above |

Safety first, then stockouts, then capital. `ActionReason` carries the numbers
behind the flag so the Action List page can show *why*.

### 6.5 Each pillar has a KPI, an aggregate and a visual

| Pillar | KPI | Aggregate | Visual |
|---|---|---|---|
| Stockout | medicines below reorder point; projected stockouts in 14 days | `agg_360_medicine_status` | Overview card + Supply/Demand page "cover vs reorder point" |
| Overstock | overstock value (USD) and pairs > 90 days cover | `agg_360_medicine_status` | Overview card + Supply/Demand stacked column |
| Expiry waste | value at risk ≤ 90 days; expiry-waste-risk packs | `agg_expiry_waste_vs_velocity` | Expiry page matrix (near-expiry vs expected demand) |
| Cold-chain breach | packs / USD on at-risk and quarantine-candidate lots; packs in unmonitored zones | `agg_coldchain_stock_impact` | Cold-Chain page by warehouse and vehicle |
| (balance) | supply vs demand ratio; forecast accuracy | `agg_supply_demand_month` | Supply/Demand page lines |
| (actions) | count and value per ActionFlag, per day | `agg_action_summary_day` | Overview trend across refreshes + Action List table |

---

## 7. Orchestration (decisions D8, D9)

### 7.1 The master DAG

```
airflow dags trigger ai_master \
  --conf '{"period":"2026-06","scenarios":["demand_spike","shipment_delay"],"bad_rows":5}'
```

`ai_master` **refuses to run without a period**. Task graph (see
`docs/ai_master_dag.mmd`):

```
validate_conf
  -> ai_generate(period mode, 7 threads)
  -> [wait_sdi(period), wait_ier(period), wait_eet(period)]      reschedule-mode sensors
  -> join(all_success)
  -> trigger ai_transform  (waits for completion)
  -> [ai_query, ai_storage_metrics]
  -> check_sla
  -> finish (writes meta.pipeline_run SUCCESS)
```

The per-mart DAGs stay modular and runnable on their own; `ai_master`
orchestrates them through the landing zone and the Assets they already emit, and
duplicates none of their tasks.

### 7.2 Cross-mart sensors

Reschedule-mode `@task.sensor` tasks, one per mart, each polling `meta` for a
`SUCCESS` row **for that period**:

```sql
SELECT 1 FROM meta.pipeline_run
 WHERE dag_id = 'ier_transform' AND status = 'SUCCESS'
   AND notes LIKE '%period=2026-06%'
```

Why not Asset conditions (`AssetAll`)? They carry no period — an Asset event from
a different month would satisfy them, and `ai_transform` must run for one
specific month. Why not a deferrable `ExternalTaskSensor`? It needs the
`airflow triggerer` process, which this install does not run. Reschedule mode
releases the worker slot between pokes, which matters because the
`duckdb_writer` pool has exactly one slot (D9).

### 7.3 Retries, callbacks and the three new meta tables

Shared `default_args` applied to every DAG, extending what is already there:

```python
default_args = {
    "owner": "ida",
    "retries": 2,
    "retry_delay": timedelta(minutes=1),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=10),
    "execution_timeout": timedelta(minutes=45),
    "on_failure_callback": log_task_event("FAILED"),
    "on_retry_callback":   log_task_event("UP_FOR_RETRY"),
    "on_success_callback": log_task_event("SUCCESS"),
}
```

Because Airflow's metadata DB is **SQLite**, Grafana cannot read DAG history. The
callbacks write it to Postgres instead:

| New table | Holds |
|---|---|
| `meta.task_event_log` | one row per task event: dag_id, task_id, run_id, try_number, state, started/ended, duration_sec, pool, mart, period |
| `meta.dag_run_log` | one row per DAG run: dag_id, run_id, state, started/ended, duration_sec, tasks_total / succeeded / failed / retried, mart, period |
| `meta.sla_log` | one row per SLA check: scope (dag or task or freshness), target, threshold_sec, actual_sec, breached, period |

Plus `ALTER TABLE meta.query_log ADD COLUMN variant TEXT` for D10's three
variants (the existing `optimized` boolean cannot hold three values).

### 7.4 SLA monitoring

Two mechanisms, deliberately:

1. **`DeadlineAlert`** on `ai_master` — the modern Airflow 3 API and the graded
   feature:
   ```python
   DAG(..., deadline=DeadlineAlert(
       reference=DeadlineReference.DAGRUN_QUEUED_AT,
       interval=timedelta(minutes=20),
       callback=AsyncCallback(sla_breach_callback)))
   ```
2. **`check_sla`**, an ordinary task that reads `config/ai_sla.yaml`, compares
   real run and task durations and per-source data freshness
   (`now() − last loaded business date`) against the thresholds, and writes
   `meta.sla_log`.

The `sla=` parameter is **never** used: Airflow's own source marks it
*"DEPRECATED — the SLA feature is removed in Airflow 3.0"*. The second mechanism
exists because deadline callbacks need the triggerer process, and `meta.sla_log`
is what Grafana actually reads.

### 7.5 The single DuckDB writer

Every DuckDB-writing task in all four marts keeps `pool="duckdb_writer"`
(1 slot). `eet_stream_ingest` and the sensors take no slot — the stream DAG
writes only to Postgres, and the sensors are in reschedule mode.

---

## 8. The query layer (decision D10)

### 8.1 Aggregates in `ai`, published to `mart_ai`

| Aggregate | Grain | Answers |
|---|---|---|
| `agg_360_medicine_status` | latest day × durable medicine × warehouse | days of cover, reorder point, available after quarantine, in transit, near-expiry value at risk, cold-chain status, ActionFlag |
| `agg_supply_demand_month` | month × durable medicine (× therapeutic class) | demand (sales + hospital) vs supply (released, received) vs closing stock, forecast accuracy |
| `agg_expiry_waste_vs_velocity` | durable medicine × warehouse | near-expiry packs vs expected demand before expiry, value at risk, sales velocity |
| `agg_coldchain_stock_impact` | month × warehouse × durable medicine | stock held on at-risk / quarantine-candidate lots, excursions, value affected, pharmacies affected (via the bridge) |
| `agg_action_summary_day` | day × ActionFlag | medicine count and value, so the action trend is visible across refreshes |

### 8.2 Three variants per business question, benchmarked honestly

For each of the five 360 questions, three SQL variants are timed and logged to
`meta.query_log` with `mart='ai'` and `variant ∈ {naive, drill_across, agg}`:

| Variant | What it is | What it demonstrates |
|---|---|---|
| **naive** | one multi-fact join at transaction grain | the **fan-out**: a wrong total next to the right one, plus the time |
| **drill_across** | aggregate each fact to the conformed grain, then join | correct, and much faster |
| **agg** | read the pre-built `ai` aggregate | correct, and fastest |

A correctness test asserts drill-across totals equal the per-mart totals (sales
units, on-hand packs, sensor readings) for the same period. Float comparison
reuses `_rows_match()` from `query/ier_query_runner.py` with its 0.011
tolerance (M3 lesson **P31**).

Indexes go on the integrated facts' keys; `FactInventoryPosition360` is exported
to monthly Parquet under `marts/partitions/ai/` and benchmarked table-vs-Parquet
— reported honestly, because on WSL/DrvFS Parquet came out **3.6× slower** than
the DuckDB table in M3 and there is no reason to expect otherwise.

---

## 9. The 24/7 multi-threaded generator (decision D7)

### 9.1 Seven threads, one simulated clock

| Thread | Source | Reuses |
|---|---|---|
| T01 | 01 master data (SCD2 PresClass flips) | `generate.generate_master()` |
| T02 | 02 manufacturing releases | `ier_generate.generate_manufacturing()` |
| T03 | 03 shipments | `ier_generate.generate_delivery()` |
| T04 | 04 warehouse snapshots | `ier_generate.generate_warehouse()` / `_step()` |
| T05 | 05 pharmacy sales | `generate.generate_sales()` |
| T06 | 06 hospital demand | `generate.generate_demand()` |
| T07 | 07 IoT stream | `eet_generate.make_reading()` / `write_batch()` |

Nothing is copy-pasted. Two additive refactors make the existing functions
callable on their own: a `prepare_state(period, …)` helper extracted from
`generate_ier()` / `generate()`, and an `atomic=True` option on `_write_csv()`
(write to a temp name, then rename, so the file-watcher never sees a half-written
file). The existing `sdi_generate` and `ier_generate` DAGs keep working
byte-identically.

Threads share a **simulated clock** — one business day compressed to N seconds
from the config — and synchronise on a per-sim-day barrier. They hand work to
each other through `queue.Queue`:

```
T02 batch released        -> T03 shipment line
T03 shipment delivered    -> T04 new lot in the warehouse
T03 in-transit shipments  -> T07 transit readings
T04 stored lots           -> T07 storage readings
T01 new / changed SKU     -> T05 sales mix
```

**Python threads are the right tool here:** every thread is I/O-bound (CSV
writes, `psycopg2` round-trips, `sleep()` on the simulated clock) and all three
release the GIL. The CPU-heavy work is DuckDB, which lives in the transform.

### 9.2 What the generator does *not* do

Phase 0 §5 measured `corr(depletion, sales + hospital) = 0.004`. **Warehouse
depletion is not driven by generated demand.** T04 keeps `ier_generate`'s
existing depletion engine unchanged; rewriting it would invalidate three years
of history and every IER number in Milestones 3 and 4. This is stated as an
assumption in the workbook, the report and on the dashboard, and the
supply/demand ratio is published as a coherence indicator rather than hidden.

### 9.3 Two modes, scenarios, and a dry run

* **`period`** — bounded: emits exactly one business month for all seven
  sources, writes the end-of-period markers, exits. Used for both refreshes.
* **`continuous`** — 24/7: keeps advancing month after month until a stop flag or
  `max_duration`. Demonstrated in the rehearsal against a **scratch folder** so
  it adds no real data.

Deterministic seed per `(period, thread)`. `--dry-run` writes to a scratch folder
and checks linkage, the 04 identities from M3 and the distributions **without
touching landing or the ODS**, so the real refresh months stay unused until the
rehearsal.

**Scenario injection** (config-driven, logged, different per refresh) so the 360
dashboard visibly moves:

| Refresh | Scenarios | Expected effect on the ActionFlag mix |
|---|---|---|
| 2026-06 | `demand_spike` on one medicine + `shipment_delay` | that medicine moves to **Reorder now** / **Expedite**; days of cover falls |
| 2026-07 | `coldchain_excursion` making a lot a quarantine candidate + `near_expiry_glut` | **Quarantine & investigate** appears; **Push sales / redistribute** rises |

Plus `bad_rows` per file and malformed stream rows, as in every earlier phase.

Each thread logs to `meta.generation_log` with `mart='ai'` and a thread column:
rows emitted, files written, simulated days, wall time, rows/sec.

---

## 10. Business requirements answered

Grouped under the four pillars, including the leftovers from Milestones 1–4.

| Req | Requirement | Answered by | Verdict |
|---|---|---|---|
| **Stockout** | | | |
| A1 | Which medicines will stock out at which warehouse, and when? | `FactInventoryPosition360.ProjectedStockoutDate`, `agg_360_medicine_status` | Answered |
| A2 | Which pairs are below their reorder point right now? | ActionFlag `Reorder now` / `Expedite` | Answered |
| A3 | **IER R12** — a true reorder point / safety-stock breach | reorder point from measured lead time + real demand (§6.1) | **Answered** (was NOT ANSWERABLE) |
| A4 | **IER R14** — inventory cover against *actual* pharmacy and hospital demand | the 360 snapshot's demand block | **Answered** (was PHASE 4) |
| A5 | **IER R15** — predicted stockouts | `ProjectedStockoutDate`, trailing-30-day demand | **Answered as a projection**, not a statistical forecast |
| **Overstock** | | | |
| A6 | Where is capital sitting still, and how much? | `DaysOfCover > 90`, `ValueAtCostUSD`, ActionFlag `Reduce orders` | Answered |
| A7 | Can a surplus cover another warehouse's risk? | ActionFlag `Transfer` (§6.4 rule 4) | Answered at warehouse grain |
| **Expiry waste** | | | |
| A8 | Which near-expiry packs will demand not absorb? | `ExpiryWasteRiskPacks`, `agg_expiry_waste_vs_velocity` | Answered |
| A9 | Expiry value at risk by bucket, by warehouse and medicine | the 360 snapshot's near-expiry block | Answered |
| A10 | Is the waste caused by FEFO non-compliance? | IER's FEFO measures beside the risk (§6.3) | Answered, with the 49.5 % caveat |
| **Cold-chain breach** | | | |
| A11 | How much stock is unsellable because the chain broke? | `ColdChainFlaggedPacks`, `QuarantineCandidateLots`, `agg_coldchain_stock_impact` | Answered |
| A12 | Which pharmacies sold packs from a breached lot? | `BridgeRecallImpact` (05 lineage is 100 %) | Answered |
| A13 | How much stock sits in zones with no sensor at all? | the 24/84 coverage gap (§3.3) | Answered as a new KPI |
| A14 | **EET R13** — excursions on a shipment or in a zone | EET's facts, now joined to stock value | Answered |
| **Supply / demand balance** | | | |
| A15 | Demand vs supply vs closing stock per medicine per month | `agg_supply_demand_month` | Answered |
| A16 | Hospital forecast vs consumed, forecast accuracy | `FactMedicineMonth360` (unallocated) | Answered |
| A17 | OTIF % and freight cost per unit for a medicine's shipments | `FactMedicineMonth360` | Answered |
| A18 | A batch's full journey, with the lag at each step | `FactBatchLifecycle`, 8 milestones | Answered |
| **Still not answerable** | | | |
| A19 | Hospital-side lot traceability | 06 has no lot, batch or shipment column | **Not answerable** — recall shows warehouse-level exposure for hospitals |
| A20 | Pack-level (serial) chain of custody | nothing below `SSCC18` exists in the data | **Not answerable** |
| A21 | A statistical demand forecast | out of scope for a dimensional mart; 06's own `ForecastDemandPacks` is used instead | **Substituted** |
| A22 | Cost per kg of freight | no pack weight anywhere in the data (M4 finding) | **Not answerable** — cost per pack and per mile instead |
| A23 | Reconciling warehouse outflow with customer demand | the generators do not share a demand process (corr 0.004) | **Not answerable** — published as a coherence indicator |

---

## 11. Numbered transform steps

`sql/ai/`, run in order by `ai_transform`:

| # | File | Does |
|---|---|---|
| 01 | `ai_01_schema.sql` | create schema `ai`, the three integrated facts, the bridge, indexes |
| 02 | `ai_02_conformed_copies.sql` | copy `DimDate`, `DimMedicine`, `DimLocation`, `DimWarehouse`, `DimBatch`, `DimPlant`, `DimCarrier`, `DimPharmacy` into `ai` |
| 03 | `ai_03_dim_medicine_durable.sql` | build `DimMedicineDurable` (§3.2) |
| 04 | `ai_10_constellation_views.sql` | `v_fact_*` views over every SDI/IER/EET fact, so the whole constellation is queryable from `ai` |
| 05 | `ai_20_spine.sql` | the dense spine: `DimDate × active medicine × warehouse` |
| 06 | `ai_30_drillacross_demand.sql` | sales + allocated hospital demand reduced to the shared grain |
| 07 | `ai_31_drillacross_supply.sql` | batches released, shipped, in transit, received |
| 08 | `ai_32_drillacross_stock.sql` | on-hand, available, quarantined, near-expiry ladder, expired, value |
| 09 | `ai_33_drillacross_coldchain.sql` | readings, minutes out of range, excursions, lots at risk |
| 10 | `ai_40_fact_inventory_position_360.sql` | join the four onto the spine |
| 11 | `ai_41_fact_medicine_month_360.sql` | month grain + the monthly-only measures |
| 12 | `ai_42_fact_batch_lifecycle.sql` | accumulating snapshot; **updates** existing rows as milestones arrive |
| 13 | `ai_43_bridge_recall_impact.sql` | excursion → lot → warehouse → pharmacy → sale |
| 14 | `ai_50_thresholds.sql` | load `config/ai_thresholds.yaml` into `stg._ai_thresholds` |
| 15 | `ai_60_decision_rules.sql` | derived measures and the ActionFlag (§6) |
| 16 | `ai_70_aggregates.sql` | the five aggregates (§8.1) |
| 17 | `ai_80_tests.sql` | the 14 tests below |
| 18 | — | checkpoint, `publish_mart.py ai`, SDI + IER + EET regression |

### Tests

| # | Test |
|---|---|
| AI-T1 | PK unique on each integrated fact |
| AI-T2 | every constellation FK resolves to a shared-dim member (§3.5) |
| AI-T3 | drill-across sales units = `sdi.FactPharmacySales` total for the period |
| AI-T4 | drill-across on-hand = `ier.FactInventorySnapshot` total for the period |
| AI-T5 | drill-across readings = `eet.FactSensorReading` total for the period |
| AI-T6 | allocated hospital demand sums back to 06's monthly totals, per medicine |
| AI-T7 | no fan-out: the grain key is unique in each integrated fact |
| AI-T8 | lifecycle milestone dates are non-decreasing, milestone by milestone |
| AI-T9 | the 360 snapshot is **dense**: every day × active medicine × warehouse exists |
| AI-T10 | every row has exactly one `ActionFlag`, from the configured list |
| AI-T11 | `AvailableForDecision ≤ Available` and `≥ 0` on every row |
| AI-T12 | `ai` row counts == `mart_ai` row counts, table by table |
| AI-T13 | SDI 19 + IER 25 + EET 8 regression tests all pass |
| AI-T14 | `DimMedicineDurable` covers every `MedicineID` in every fact |

---

## 12. Assumptions

1. **Integration grain** is durable medicine × warehouse × day. Pharmacy/city
   grain is impossible: 03 and 04 have no notion of a pharmacy.
2. **Hospital demand allocation** — 06 is monthly and warehouse-blind, so it is
   spread evenly across days and allocated to warehouses by pharmacy-sales
   share. Totals are preserved exactly (AI-T6). Unallocated hospital measures
   live only at month grain.
3. **Durable medicine key** is `MedicineID`. Only `PresClass` changes across
   SCD2 versions, so every other attribute is safe on the durable row.
4. **Service level 95 %** (`z = 1.645`); **lead time** is the measured median
   (2 days), not a typed-in number.
5. **Cold-chain flag**: severity ≥ `Major` or > 120 °C·min in 30 days; quarantine
   candidate at `Critical`.
6. **Depletion is not demand-driven** (corr 0.004). IER's depletion engine is
   unchanged and the supply/demand ratio is a published coherence indicator.
7. **Compressed simulated clock**: one business day = N seconds. The throughput
   numbers are a simulation knob, not sensor physics — the same honesty the M4
   report applied to the stream cadence.
8. **Scenario injection** is deliberate and logged, so the dashboard movement
   between refresh 1 and refresh 2 is explainable, not accidental.
9. **Zone conformance is at warehouse level**; the 24-of-84 instrumentation gap
   is reported, not papered over.
10. **The EET stream rows from 2026-03/04** left over from the M4 rehearsal are
    kept as history and are part of the M5 baseline.

---

## 13. Diagrams

* `docs/ai_constellation.mmd` — every fact around the shared dims, with the
  three integrated facts fully specified.
* `docs/ai_master_dag.mmd` — `ai_master`, the seven generator threads, their
  queues, the cross-mart sensors and the observability writes.

Render with `mmdc -i <file>.mmd -o <file>.png -w 2400`.
