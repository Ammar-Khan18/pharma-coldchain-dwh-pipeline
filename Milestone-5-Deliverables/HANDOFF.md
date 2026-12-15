# Milestone 5 (AI — All Integrated) — Handoff for Phases 2, 3 and 4

**Phases 0 and 1 are done.** This document tells whoever continues exactly what
exists, what is decided, and what still has to be built — in the order it has to
be built, with the sharp edges we already know about.

Read these three first, in this order:

1. [`docs/milestone5_discovery.md`](../docs/milestone5_discovery.md) — the Phase 0
   report. Every number in the design came from a live query recorded there.
2. [`Milestone.5.AI.DWH.Excel.xlsx`](Milestone.5.AI.DWH.Excel.xlsx) — **the source
   of truth**. If this handoff and the workbook disagree, the workbook wins.
3. [`docs/ai_design.md`](../docs/ai_design.md) — the readable version of the
   workbook.

Then keep [`docs/milestone5_progress.md`](../docs/milestone5_progress.md) open and
append to it as you go. The Milestone 5 report is written from that log, and the
report needs **real** problems with **real** fixes — so write them down when they
happen, not afterwards.

---

## 0. The one-paragraph summary

The AI mart is an **Enterprise Fact Constellation** that unifies SDI (01/05/06),
IER (02/03/04) and EET (03/04/07) through their conformed dimensions, in a new
DuckDB schema `ai` published to a new Postgres schema `mart_ai`. It adds **one**
dimension (`DimMedicineDurable`), **three** integrated facts
(`FactInventoryPosition360`, `FactMedicineMonth360`, `FactBatchLifecycle`) and
**one** bridge (`BridgeRecallImpact`), and it **copies no existing fact row** —
`ai` reaches the ten existing facts through views. Its job is to solve the
inventory management problem: one `ActionFlag` per medicine × warehouse × day
covering stockout, overstock, expiry waste and cold-chain breach.

---

## 1. State of play

### Done (Phases 0 and 1)

| File | What it is |
|---|---|
| `docs/milestone5_discovery.md` | Phase 0 report: live state of all three marts, the conformance audit, the integration-grain evidence, the supply/demand analysis, lineage, the Airflow interrogation, the generator inventory, the dashboard inventory, the secret and large-file scan, the M3/M4 lessons |
| `Milestone-5-Deliverables/Milestone.5.AI.DWH.Excel.xlsx` | The design workbook: 7 template sheets + `Query.Layer` + `Orchestration` |
| `tools/build_ai_dwh_excel.py` | Regenerates that workbook from the M4 template |
| `docs/ai_design.md` | Readable design |
| `docs/ai_constellation.mmd` | Mermaid ER: all 14 facts around the shared dims |
| `docs/ai_master_dag.mmd` | Mermaid flowchart: `ai_master` + the 7 generator threads |
| `config/ai_thresholds.yaml` | Every AI threshold, in one file |
| `docs/milestone5_progress.md` | The build log so far |

### Not started (Phases 2, 3 and 4)

Everything else. No SQL, no DAG, no generator change, no migration, no
dashboard, no Power BI, no catch-up, no refresh. **Nothing in the live
environment has been modified by Milestone 5.**

### The live baseline you are starting from (measured 2026-12-15)

```
ODS      01 378 (63 medicines) | 05 568,010 | 06 30,996 | 02 603 | 03 1,073
         04 120,304 | 07 293,710 (293,425 batch + 285 stream)
DuckDB   sdi.FactPharmacySales 567,985 | sdi.FactHospitalDemand 30,996
         ier.FactInventorySnapshot 120,304 | FactShipmentLine 1,071
         ier.FactInventoryReceipt 1,041 | FactManufacturingBatch 601
         eet.FactSensorReading 293,584 | FactThermalExposureHourly 262,349
         eet.FactExcursion 781 | FactLotMonitoring 10,772
Publish  sdi==mart (10 tables), ier==mart_ier (19), eet==mart_eet (22) — all IDENTICAL
Periods  SDI 2026-05 | IER 2026-02 | EET batch 2025-12, stream 2026-03/04
```

---

## 2. The rules that still apply

* Work on `main`. **Do not create branches. Do not commit or push.** The user
  commits from Windows.
* **Never modify** `Milestone-1/2/3/4-Deliverables/`. Read-only, and the style
  template for Milestone 5.
* SDI, IER and EET must keep working exactly as they do now. After any change to
  shared code: all three test suites pass (19 + 25 + 8) **and**
  `sdi == mart`, `ier == mart_ier`, `eet == mart_eet` still hold.
* After editing any Python:
  ```bash
  find ~/pipeline -name __pycache__ -type d -prune -exec rm -rf {} +
  airflow dags reserialize
  ```
  (WSL on DrvFS has unreliable `.pyc` invalidation — run Airflow with
  `PYTHONDONTWRITEBYTECODE=1`.)
* No `!` inside double quotes in any bash command handed to the user.
* `docs/` is gitignored EXCEPT the five Milestone-5 files listed in §6. Any NEW
  file you add under `docs/` still needs a `!` rule or `git add -f` — say which
  in the final summary.
  `Milestone-5-Deliverables/` is **not** ignored — verified.
* The repo goes **public** after approval. Never write a password, key or
  connection string with credentials into a tracked file.
* DuckDB 2.0: use `lambda x:`, never `->`. Quoted PascalCase identifiers.
  And note: `days` and `pairs` are **reserved words** in DuckDB 2.0's parser —
  do not use them as column aliases (problem M4 in the progress log).

---

## 3. PHASE 2 — conformance fixes, catch-up, generator, master DAG

### 3.1 Conformance fixes (do these first; everything else depends on them)

| Fix | File(s) | What |
|---|---|---|
| **F1** | `sql/mart/sdi_31_fact_sales.sql` | Add three **degenerate** columns carried straight from the ODS: `"SourceWarehouseID"`, `"WarehouseLotID"`, `"ProductionBatchID"` (VARCHAR, 100 % populated on all 568,010 rows). **Do not** resolve them to surrogate keys inside `sdi` — that makes `sdi_transform` read `ier.DimWarehouse`, which `ier_28` copies *from* `sdi`, a build cycle. `ai` resolves them in one join. |
| **F2** | `sql/mart/sdi_40_tests.sql` | New SDI test: the three columns are non-empty on every row. SDI goes 19 → 20 tests. |
| **F3** | `sql/eet/eet_01_schema.sql`, `eet_33_fact_excursion.sql` | Add `"WarehouseKey"` to `FactExcursion`: from `DimZone` for storage episodes, from the shipment's destination (via `DimVehicle`) for transit episodes, `-1` otherwise. |
| **F4** | `sql/eet/eet_20_dims.sql` | Add a real `"WarehouseKey"` to `eet.DimZone`, resolved against `ier.DimWarehouse` (it currently holds `WarehouseID` as text). |
| **F5** | `sql/ai/ai_03_dim_medicine_durable.sql` | Build `DimMedicineDurable` — see §3.2. |
| **F6** | `sql/ai/ai_80_tests.sql` | The constellation FK test (AI-T2): every conformed-dim FK on every fact in `sdi`/`ier`/`eet`/`ai` resolves to a member of the shared dim; `-1` excluded and counted separately. |

Then: re-run `sdi_transform`, `ier_transform`, `eet_transform` and publish, and
confirm 20 + 25 + 8 tests green and the three publish-parity checks still hold.

> **Watch for M3 problem P30.** Extending a conformed dim in DuckDB breaks the
> other mart's regression test until that mart republishes. F1 adds *columns*,
> not dim members, so it should not fire — but if `sdi_transform` changes
> `mart.FactPharmacySales`'s column list, `publish_mart` will DROP+recreate the
> table, and the Power BI views on top of it are dropped and re-created in the
> same transaction. Check `sql/postgres/07_bi_views.sql` still applies cleanly.

### 3.2 `DimMedicineDurable`

```sql
CREATE OR REPLACE TABLE ai."DimMedicineDurable" AS
SELECT dense_rank() OVER (ORDER BY "MedicineID")           AS "DurableMedicineKey",
       "MedicineID",
       any_value("MedName")                                AS "MedName",
       any_value("TherapeuticClass")                       AS "TherapeuticClass",
       -- … the attributes that never change across versions …
       max("MedicineKey") FILTER (WHERE "IsCurrent" = 'Y') AS "CurrentMedicineKey"
FROM sdi."DimMedicine"
WHERE "MedicineKey" > 0
GROUP BY "MedicineID";
-- then INSERT the (-1, 'UNKNOWN', …) member
```

63 members + Unknown. Only `PresClass` and the SCD2 bookkeeping columns differ
between a medicine's versions (verified in Phase 0), so every other attribute is
safe on the durable row. Every integrated fact keeps `MedicineKey` beside
`DurableMedicineKey` so point-in-time attributes stay queryable.

### 3.3 Catch-up to the common calendar (D3) — run through the REAL DAGs

```bash
airflow dags trigger ier_generate --conf '{"period": "2026-03", "bad_rows": 2}'
#   wait for ier_ingest -> ier_transform -> ier_query / ier_storage_metrics
airflow dags trigger ier_generate --conf '{"period": "2026-04", "bad_rows": 2}'
airflow dags trigger ier_generate --conf '{"period": "2026-05", "bad_rows": 2}'
# then the EET stream for the one missing month (2026-03 and 2026-04 are already loaded):
python -c "from generator import eet_generate; eet_generate.run(period='2026-05', stream_seconds=90, bad_rows=5, excursions=4)"
airflow dags trigger eet_stream_ingest     # or let the 90 s schedule drain it
```

Record ODS and fact row counts **before and after** each month. Log the catch-up
to `meta.generation_log` with `mart='ai_catchup'` (the generators currently log
`mart='ier'` / `'eet'`; either pass an override or update the rows afterwards —
decide and write down which).

**Catch-up data is part of the baseline.** `ai_reset_to_baseline.sh` must not
remove it.

After catch-up, every one of the seven sources ends at **2026-05**, and the two
AI refresh periods are **2026-06** and **2026-07**.

> Expect each IER month to take roughly 20 s generate + 18 s ingest + 60–100 s
> transform + 33 s query + 18 s storage, from the M3 measurements. Three months
> is about 10–12 minutes of wall time.

### 3.4 `ai_generate` — the 24/7 multi-threaded generator (D7)

New file `generator/ai_generate.py`, run as an Airflow task.

**Reuse, do not copy.** Two additive refactors first:

1. Extract `prepare_state(period, …)` from `ier_generate.generate_ier()` and
   from `generate.generate()`, so the per-source functions
   (`generate_manufacturing`, `generate_delivery`, `generate_warehouse`,
   `generate_master`, `generate_sales`, `generate_demand`) can be called on
   their own with an injected `Reference`/`State` and an output directory. The
   existing entry points keep calling it, so `sdi_generate` and `ier_generate`
   behave byte-identically.
2. Add `atomic=True` to `_write_csv()` — write to a temp name, then rename — so
   the file-watcher never sees a half-written file.

Then: seven threads, one `SimClock` (1 business day = N seconds from the
config), a per-sim-day barrier, and four `queue.Queue` hand-offs:

```
T02 released batch        -> T03
T03 delivered line        -> T04
T03 in-transit shipments  -> T07
T04 stored lots           -> T07
T01 new/changed SKU       -> T05
```

Threads 01–06 write to `landing/`; thread 07 writes micro-batches to
`data/stream_landing/` plus `_DONE_<period>.marker`.

**Do NOT drive depletion from demand.** Phase 0 measured
`corr(depletion, sales + hospital) = 0.004`. T04 keeps `ier_generate`'s existing
depletion engine. This is stated as an assumption in the workbook, the design
doc and the report.

Two modes:

* `period` — bounded, exactly one business month for all seven sources, then the
  markers. Used for both refreshes.
* `continuous` — keeps advancing until a stop flag or `max_duration`.
  **Demonstrate against a scratch folder only**, so it adds no real data.

Deterministic seed per `(period, thread)`. Log per thread to
`meta.generation_log` with `mart='ai'` and a thread column (rows emitted, files,
sim days, wall time, rows/sec).

`--dry-run` writes to a scratch folder and checks linkage, the 04 identities
from M3 and the distributions **without touching landing or the ODS**. Prove it
for **both** refresh periods before any real run.

**Scenario injection** (config-driven, logged, different per refresh):

| Refresh | Scenarios | Expected ActionFlag effect |
|---|---|---|
| 2026-06 | `demand_spike` + `shipment_delay` | one medicine → **Reorder now**, another → **Expedite** |
| 2026-07 | `coldchain_excursion` + `near_expiry_glut` | **Quarantine & investigate** appears; **Push sales / redistribute** rises |

Plus `bad_rows` per file and malformed stream rows, as in every earlier phase.

> **M3 problem P28.** Seed every thread's state from **validated** rows only
> (`pg_input_is_valid(..., 'date')` and not in `ods.rejected_rows` for the same
> key + batch). A deliberately-bad `2026-13-45` row once won `max(SnapshotDate)`
> and crashed the IER generator. There are already five bad `2026-13-40` rows in
> `ods.pharmacy_sales` and one malformed `2026-13-45T99:99:99Z` timestamp in
> `ods.iot_readings`, so this *will* bite if you skip it.

### 3.5 `ai_master` — the master orchestrated workflow (D8)

New file `dags/ai_master.py`.

```
airflow dags trigger ai_master \
  --conf '{"period":"2026-06","scenarios":["demand_spike","shipment_delay"],"bad_rows":5}'
```

Task graph (and see `docs/ai_master_dag.mmd`):

```
validate_conf            # REFUSES to run without a period
  -> ai_generate(period mode, 7 threads)
  -> [wait_sdi(period), wait_ier(period), wait_eet(period)]   # reschedule-mode sensors
  -> join (trigger_rule="all_success")
  -> ai_transform                                              # wait for completion
  -> [ai_query, ai_storage_metrics]
  -> check_sla
  -> finish                                                    # meta.pipeline_run SUCCESS
```

**Sensors:** reschedule-mode, period-aware `@task.sensor` tasks polling
`meta.pipeline_run` for `dag_id='<mart>_transform' AND status='SUCCESS'` **and
the run's period**. Not `AssetAll` (an Asset event carries no period, so the
wrong month satisfies it). Not a deferrable `ExternalTaskSensor` (it needs the
`airflow triggerer` process, which this install does not run). Reschedule mode
also releases the worker slot between pokes — essential, because
`duckdb_writer` has exactly one slot and `ai_transform` needs it.

**Branch-joins only.** M4's `eet_refresh` advertised a `skip_ier` flag that
silently did nothing, because a bare branch with two downstreams skips the
non-selected one. Use the fixed pattern: `path >> [a, b]` and
`[a, b] >> next` with `trigger_rule="none_failed_min_one_success"`.

**Shared `default_args`**, extending what is already there on every DAG:

```python
{"owner": "ida", "retries": 2, "retry_delay": timedelta(minutes=1),
 "retry_exponential_backoff": True, "max_retry_delay": timedelta(minutes=10),
 "execution_timeout": timedelta(minutes=45),
 "on_failure_callback": log_task_event("FAILED"),
 "on_retry_callback":   log_task_event("UP_FOR_RETRY"),
 "on_success_callback": log_task_event("SUCCESS")}
```

`dags/ida_dag_utils.py` already has an `on_failure_callback`, but its `phase`
derivation maps everything that is not `ier` to `P1_SDI` — add `eet` and `ai`
branches.

**SLA — two mechanisms, deliberately:**

1. `DAG(..., deadline=DeadlineAlert(reference=DeadlineReference.DAGRUN_QUEUED_AT,
   interval=timedelta(minutes=20), callback=AsyncCallback(sla_breach_callback)))`
   on `ai_master`. Airflow 3.3.2 does support this — verified in Phase 0.
2. A plain `check_sla` task reading `config/ai_sla.yaml` (you create it),
   comparing DAG-run durations, per-task durations and per-source data freshness
   (`now() − last loaded business date`) against the thresholds, and writing
   `meta.sla_log`.

**Never** use `sla=` or `sla_miss_callback=`. They are accepted by the signature
but Airflow's own source marks them *"DEPRECATED — the SLA feature is removed in
Airflow 3.0"*.

### 3.6 New Postgres migrations

| File | Contents |
|---|---|
| `sql/postgres/15_mart_ai_access.sql` | `CREATE SCHEMA IF NOT EXISTS mart_ai`; `GRANT USAGE` + `GRANT SELECT ON ALL TABLES` to `bi_reader`; **`ALTER DEFAULT PRIVILEGES IN SCHEMA mart_ai GRANT SELECT ON TABLES TO bi_reader`** (copy `13_mart_eet_access.sql` exactly) |
| `sql/postgres/16_bi_views_ai.sql` | the `v_ai_*` Power BI views (§4.5) |
| `sql/postgres/17_meta_ai.sql` | `meta.task_event_log`, `meta.dag_run_log`, `meta.sla_log`; `ALTER TABLE meta.query_log ADD COLUMN IF NOT EXISTS variant TEXT`; widen the `mart` check constraints on `generation_log` / `query_log` / `storage_snapshot` to accept `'ai'` and `'ai_catchup'` |

Column lists for the three new meta tables are on the **Orchestration** sheet of
the workbook, §5.

> **M3 problem P29.** A BI-views file fails if it runs before the first publish
> creates the tables it references. That is harmless — `publish_mart` re-applies
> it. Put `16_bi_views_ai.sql` in `MARTS["ai"]["views"]` and let it be.

Also: `serving/publish_mart.py` → add one line to `MARTS`:

```python
"ai": {"target": "mart_ai", "views": SQL_PG / "16_bi_views_ai.sql"},
```

`FORBIDDEN_TARGETS` and `_check_pair()` already block everything dangerous.

### 3.7 Report at the end of Phase 2

Expected numbers for refresh 1 and refresh 2: rows per source, events streamed,
and the scenario effects on the ActionFlag counts.

---

## 4. PHASE 3 — pipeline: transform → query → observability → BI

### 4.1 `sql/ai/` — 18 numbered files

The full list, with what each one does, is in `docs/ai_design.md` §11 and on the
workbook's **Transform.OLTP** sheet. In order:

```
ai_01_schema.sql                    ai_33_drillacross_coldchain.sql
ai_02_conformed_copies.sql          ai_40_fact_inventory_position_360.sql
ai_03_dim_medicine_durable.sql      ai_41_fact_medicine_month_360.sql
ai_10_constellation_views.sql       ai_42_fact_batch_lifecycle.sql
ai_20_spine.sql                     ai_43_bridge_recall_impact.sql
ai_30_drillacross_demand.sql        ai_50_thresholds.sql
ai_31_drillacross_supply.sql        ai_60_decision_rules.sql
ai_32_drillacross_stock.sql         ai_70_aggregates.sql
                                    ai_80_tests.sql
```

Three things that are easy to get wrong:

* **The spine must be built first and the facts LEFT JOINed onto it**, coalescing
  every measure to 0. Build it the other way round and a stockout — a day with no
  stock *and* no sales — produces no row, which is exactly the blind spot
  `ier.agg_wh_med_day` has (Phase 0 §4.3: 104 rows on the latest day, all of them
  pairs that hold stock).
* **Aggregate each fact to the shared grain BEFORE joining.** A direct
  `FactPharmacySales × FactInventorySnapshot` join on (medicine, date) multiplies
  each sales row by every lot of that medicine in every warehouse. The naive
  benchmark variant demonstrates this on purpose; the production path must never
  do it.
* **`FactBatchLifecycle` is an accumulating snapshot.** Rows are *updated* as
  later milestones arrive. `INSERT OR REPLACE` (and see M4 transform fix 4: add
  `INSERT OR IGNORE` where a retry could re-insert).

### 4.2 `dags/ai_transform.py`

Mirror `eet_transform.py`'s 15-task shape. Every DuckDB-writing task gets
`pool="duckdb_writer"`. Order: create_schema → conformed_copies →
durable_medicine → constellation_views → spine → 4 × drill_across →
fact_360 → fact_month_360 → fact_lifecycle → bridge → load_thresholds →
decision_rules → data_tests → build_aggregates → export_partitions →
checkpoint → publish → regression_sdi_ier_eet → finish.

Shared helpers go in `transform/transform_lib.py` (`SQL_AI`, `AI_THRESHOLDS`,
`setup_ai_ods_views`, `load_ai_thresholds`) — no copy-paste.

### 4.3 Tests (14) — `sql/ai/ai_80_tests.sql`

| # | Test |
|---|---|
| AI-T1 | PK unique on each integrated fact |
| AI-T2 | every constellation FK resolves to a shared-dim member |
| AI-T3 | drill-across sales units = `sdi.FactPharmacySales` total for the period |
| AI-T4 | drill-across on-hand = `ier.FactInventorySnapshot` total for the period |
| AI-T5 | drill-across readings = `eet.FactSensorReading` total for the period |
| AI-T6 | allocated hospital demand sums back to 06's monthly totals, per medicine |
| AI-T7 | no fan-out: the grain key is unique in each integrated fact |
| AI-T8 | lifecycle milestone dates non-decreasing, milestone by milestone |
| AI-T9 | the 360 snapshot is dense: every day × active medicine × warehouse exists |
| AI-T10 | exactly one `ActionFlag` per row, from the configured list |
| AI-T11 | `AvailableForDecision ≤ Available` and `≥ 0` |
| AI-T12 | `ai` row counts == `mart_ai` row counts, table by table |
| AI-T13 | SDI 20 + IER 25 + EET 8 regression all pass |
| AI-T14 | `DimMedicineDurable` covers every `MedicineID` in every fact |

### 4.4 Query layer — `dags/ai_query.py`, `query/ai_query_runner.py`

Five aggregates (`agg_360_medicine_status`, `agg_supply_demand_month`,
`agg_expiry_waste_vs_velocity`, `agg_coldchain_stock_impact`,
`agg_action_summary_day`) and five benchmarked questions × three variants
(`naive`, `drill_across`, `agg`). Full specification on the workbook's
**Query.Layer** sheet, including how timing is measured.

* Reuse `_rows_match()` from `query/ier_query_runner.py` with its **0.011** float
  tolerance (M3 problem **P31** failed a demo on a 397.73 vs 397.72 rounding
  edge).
* The `naive` variant is **expected** to disagree. Record its difference as the
  fan-out error and print it beside the correct total — that contrast is the
  single most valuable thing the benchmark shows.
* Monthly Parquet partitions of `FactInventoryPosition360` under
  `marts/partitions/ai/`, benchmarked table-vs-Parquet and reported honestly:
  M3 measured Parquet **3.6× slower** than the DuckDB table on WSL/DrvFS.

### 4.5 Grafana — the NEW unified DE observability dashboard

`bi/grafana/dashboards/ai_observability.json`, one screen, auto-refresh 5–10 s:

* Traffic lights per layer: generation, batch ingest, stream ingest, transform
  per mart, ai, query, publish.
* Latest DAG runs with duration and state — from **`meta.dag_run_log`**, because
  Airflow's metadata DB is SQLite and Grafana cannot read it.
* Data freshness / lag per mart and per source.
* Generator throughput per thread (`meta.generation_log`, `mart='ai'`).
* Batch ingest duration, rows, success % (`meta.batch_log`).
* Stream throughput, avg/p95 latency, malformed count (`meta.stream_log`).
* Storage by schema (`meta.storage_snapshot`).
* Query timings including naive vs drill-across vs agg
  (`meta.query_log`, `variant`).
* Data-quality test pass % per mart (`meta.dq_log`).
* Retries and failures (`meta.task_event_log`).
* SLA misses (`meta.sla_log`).
* Links to the 11 existing dashboards.

> **M3 problem P32.** `bi_reader` cannot read `ods.*`. Every panel must read
> `meta.*` or `mart_*.*` only. Re-run **every** panel query as `bi_reader`
> before STOP 2 — two IER panels shipped broken in M3 for exactly this reason.

Keep the existing 11 dashboards working. Phase 0 also found there is no EET
batch-ingestion / data-quality / storage / query dashboard at all, and that the
dashboards hard-code their mart instead of using a template variable — consider
one `mart` variable on the unified screen rather than a fourth set of copies.

Grafana on Windows: `scripts/start_grafana.ps1` writes its own provisioning
folder; new dashboard JSON is picked up at startup.

### 4.6 Power BI — the 360-Degree Inventory Intelligence report

Follow the M3/M4 route: `tools/powerbi/ai_model_spec.py` +
`tools/powerbi/build_ai_report.py` (tracked), generating a `.pbip` under
`powerbi/` (gitignored — it embeds the WSL IP via the `PgServer` parameter).
Build on the **sdi_business_v5** shell so all four reports look like one product.

Five pages:

1. **360 Executive Overview** — a KPI card per pillar (medicines at stockout
   risk, overstock value, expiry value at risk, cold-chain at-risk stock), plus
   packs in unmonitored zones; ActionFlag counts; the trend across refreshes.
2. **Supply vs Demand vs Stock** — demand vs supply vs closing stock over
   months; days of cover vs reorder point; projected stockout dates.
3. **Expiry Waste vs Sales Velocity** — the near-expiry matrix against expected
   demand, value at risk, push/redistribute candidates.
4. **Cold-Chain Risk Impact on Inventory** — stock on at-risk lots, excursions by
   warehouse and vehicle, the batch lifecycle of a selected batch, recall impact
   from `BridgeRecallImpact`. **Say on the page** that hospitals appear as
   warehouse-level exposure only, because 06 carries no lot.
5. **Action List** — medicine × warehouse with ActionFlag, the reason, the
   numbers behind it and the suggested quantity.

Every page gets "Data as of" and "rows loaded" cards so each refresh visibly
changes something. If a visual cannot be authored safely, write an exact
click-by-click build guide in `docs/ai_powerbi_build_guide.md` (the M4
precedent, `docs/eet_powerbi_build_guide.md`, is the model).

> **M3 problem P34.** Postgres in WSL listens on `127.0.0.1`, and WSL stops the
> idle VM. Keep an Ubuntu terminal open while Power BI or Grafana refresh, use
> `hostname -I` for `PgServer` (never `localhost` — a second Postgres on Windows
> owns port 5432), and untick "Encrypt connections".

### 4.7 Baseline end-to-end run, then STOP 2

Run `ai_transform` + `ai_query` on the post-catch-up data through **real**
Airflow runs. All marts green, all tests passing, sensors resolving, callbacks
writing to `meta`, every Grafana panel showing data.

STOP 2 report: DAG list + schedules + durations (including `ai_master`), row
counts per table in `ai` and `mart_ai`, test results (SDI/IER/EET/AI +
constellation), the benchmark table with the fan-out error shown, the
observability panel check, Power BI status, expected numbers for both refresh
periods including ActionFlag changes, the expected wall time of one `ai_master`
run, and anything risky for a live demo.

---

## 5. PHASE 4 — rehearsal and deliverables

### 5.1 `scripts/ai_reset_to_baseline.sh` (requires `--confirm`)

Reuse the M3/M4 reset logic as functions. It removes **only** what the two AI
refresh periods added, across all seven sources (by `etl_batch_id` /
`generation_log`), plus `ai` / `mart_ai` objects, the AI `meta` rows, the AI
partitions, and the landing/stream archive files of those periods. Then it
rebuilds `sdi`, `ier`, `eet` and `ai` from the ODS.

**It must NOT remove:** the catch-up months (2026-03/04/05), the five SDI refresh
months, or the 285 EET stream rows from the M4 rehearsal. Those are all
baseline.

Parameterise paths from `scripts/airflow_env.sh` (`LANDING_DIR`, `ARCHIVE_DIR`,
`STREAM_LANDING_DIR`) — M3 problem **P33**. Dry-run first; prove every mart
returns to its pre-rehearsal row counts and test results.

### 5.2 Rehearsal

Run `ai_master` for 2026-06, then 2026-07, exactly as in the demo, with the
unified observability dashboard open. Include the **deliberate retry** and the
**deliberate SLA breach** so those panels have real data. Record the real
before → after numbers for every business visual and DE metric. Time each
`ai_master` run end to end. Then reset to baseline and verify.

### 5.3 The deliverables (exact labels)

| File | Notes |
|---|---|
| `Milestone-5-Deliverables/Milestone.5.Report.pdf` (+ keep the `.md`) | **Max 5 pages.** (a) analysis of the DE dashboards with real rehearsal numbers, before vs after each refresh; (b) implementation problems and their solutions, as a table, real problems only, from `docs/milestone5_progress.md`; (c) the problem-solving approach. Plus a short assumptions list and one line on the story each dashboard tells, ending with how the constellation solves the inventory management problem. Leave `[SCREENSHOT: …]` placeholders. Render with `tools/build_report_pdf.py` (M4 fix E6 added the WSL path to Edge). |
| `Milestone-5-Deliverables/Milestone.5.AI.DWH.Excel.xlsx` | **Done.** Re-run `tools/build_ai_dwh_excel.py` if the design changes. |
| `Milestone-5-Deliverables/Milestone.5.AI.BI.Excel.xlsx` | Same layout as `Milestone.4.EET.BI.Excel.xlsx` — i.e. the DWH workbook plus a `BI.Dynamics` sheet — filled for AI. Build it with `tools/build_ai_bi_excel.py`, inheriting the DWH workbook exactly as `tools/build_eet_bi_excel.py` does. |
| `Milestone-5-Deliverables/Milestone.5.AI.DWH.BI.Video_Script.md` | **Max 5 minutes**, timed sections, covering the COMPLETE work: ~1 min on the architecture and the SDI/IER/EET marts, then the AI constellation, `ai_master` run twice with both dashboards changing, and a close on how the inventory problem is solved. If an `ai_master` run exceeds its slot, script where to cut and show the Airflow run timestamps so the edit is honest. Pre-flight checklist + exact trigger commands + numbers to say. |
| `Milestone-5-Deliverables/Milestone.5.AI.DWH.BI.Video.txt` | Placeholder for the recording link. |

Already-known problems for the report's table (b) — take them from
`docs/milestone5_progress.md`, which has M1–M7 recorded, and add the ones you
hit. The brief's suggested themes are all genuinely present: calendar
misalignment, conformed dims that were *not* the thing that was broken, SCD2 vs
cross-mart comparison, fan-out in multi-fact joins, the daily-vs-monthly grain
mismatch, thread coordination, sensors vs the single DuckDB writer, and SLA in
Airflow 3.

### 5.4 Public-repo readiness

* **36 tracked files** contain the two literal DB passwords (the `ida_user` and `bi_reader` ones -- they are in README.md, "One-time setup", if you need to recall the exact values) — the full list is in
  `docs/milestone5_discovery.md` §10.1. Two shapes: Python/SQL defaults
  (`os.environ.get("IDA_PG_DSN", "… password=<db-password>")`) and run-me comment
  lines in every `sql/postgres/*.sql` header. Replace with env vars and add a
  committed `config/pg_dsn.example`.
* `bi/grafana/provisioning/datasources/ida_postgres.yaml` is the only file where
  a password is **live configuration** — it must become `$IDA_BI_PASSWORD`.
  `bi/grafana/import_dashboards.sh` already does this right and is the model.
* No tracked file exceeds 5 MB, so the 100 MB limit is not a risk. Keep the
  DuckDB file and the generated data out of git and document how to rebuild them.
* Check every `Milestone-N-Deliverables/` folder is tracked (all four are).

### 5.5 Final README and summary

Update `README.md` into the final project README: the 360 platform overview, the
architecture diagram, the four marts + the constellation, how to set up and run
everything including `ai_master`, the dashboards, a deliverables index per
milestone, and known limitations. Update the data dictionary for the `ai` tables.

Final summary to the user: files created or changed, files needing `git add -f`,
all four test-suite results, the secrets and large-file check result, anything
not done, and anything they must do by hand (record the video, paste
screenshots, export the PDF).

---

## 6. Tracking — nothing in Milestone 5 needs `git add -f`

`.gitignore` was changed so the Milestone-5 docs are tracked normally. `/docs/`
became `/docs/**` followed by five `!` exceptions — the directory form had to
go, because **git never descends into an excluded directory**, so a `!` rule
under `/docs/` would have been silently ignored:

```
/docs/**
!/docs/milestone5_discovery.md
!/docs/milestone5_progress.md
!/docs/ai_design.md
!/docs/ai_constellation.mmd
!/docs/ai_master_dag.mmd
```

Everything else under `docs/` is still ignored exactly as before (verified with
`git check-ignore -v --no-index`; note that plain `check-ignore` stays silent on
files that are *already tracked*, such as `docs/generator_report.pdf`, which
makes it look as though their status changed when it has not).

So a plain `git add` picks all of Phase 0 and Phase 1 up:

```
.gitignore
config/ai_thresholds.yaml
docs/ai_constellation.mmd
docs/ai_design.md
docs/ai_master_dag.mmd
docs/milestone5_discovery.md
docs/milestone5_progress.md
tools/build_ai_dwh_excel.py
Milestone-5-Deliverables/Milestone.5.AI.DWH.Excel.xlsx
Milestone-5-Deliverables/HANDOFF.md
```

**For Phases 2–4:** anything under `sql/`, `dags/`, `generator/`, `query/`,
`scripts/`, `tools/`, `config/`, `bi/grafana/dashboards/` or
`Milestone-5-Deliverables/` tracks normally. Any **new** file under `docs/`
(for example `docs/ai_powerbi_build_guide.md`) is still ignored — either add a
matching `!` line to `.gitignore` or force-add it, and say which in the final
summary. Anything under `powerbi/` is ignored **on purpose** (the generated
`.pbip` embeds the machine's WSL IP) and must stay that way.

---

## 7. The sharp edges, in one list

| | |
|---|---|
| **Reserved words** | `days` and `pairs` are reserved in DuckDB 2.0's parser — do not use them as aliases |
| **Column names** | Verify against `information_schema` before trusting a design doc: it is `"SalesDate"` not `"SaleDate"`, `ods.rejected_rows.source_table` not `source_file`, `meta.batch_log.batch_log_id` not `batch_id`, and `DimDate` has no `DayOfMonth` |
| **No `DimLot`** | It does not exist. `DimBatch` is at `ProductionBatchID` grain; `WarehouseLotID` is a degenerate column; `eet.*.LotKey` points at `DimBatch` |
| **Signed depletion** | `DepletionPacks = Opening − Closing`, so it can be negative and sums to −828,815 over the history. It is **not** demand |
| **Hospital demand is monthly** | Stored on the 1st of the month. Any join on a day key fans out by the days of the month |
| **Single DuckDB writer** | One slot. Sensors must be reschedule-mode or they deadlock the master run |
| **SQLite metadata DB** | Grafana cannot read DAG history. Everything comes from `meta.*` |
| **`sla=` is dead** | Use `DeadlineAlert` plus the `check_sla` task |
| **No triggerer running** | Deferrable sensors and `AsyncCallback` deadline callbacks need `airflow triggerer`. Decide whether to add it to the start routine |
| **`bi_reader` cannot read `ods.*`** | Every Grafana panel reads `meta.*` or `mart_*.*` |
| **Bad rows already in the ODS** | Five `2026-13-40` sales rows and one `2026-13-45T99:99:99Z` IoT timestamp. Seed generator state from validated rows only |
| **Stale `.pyc` on DrvFS** | `PYTHONDONTWRITEBYTECODE=1`, clear `__pycache__`, `airflow dags reserialize` after every edit |
| **WSL idles out** | Keep an Ubuntu terminal open during any Power BI or Grafana refresh |
| **Power BI server** | Use the WSL IP from `hostname -I`, never `localhost` — a second Postgres on Windows owns port 5432 |
| **Branch-joins** | A bare Airflow branch with two downstreams skips the non-selected one. Use `path >> [a, b]` then `[a, b] >> next` with `none_failed_min_one_success` |
| **`openpyxl` merged cells** | `MergedCell.value` is read-only, and `MergedCellRange.__contains__` wants a coord string. Use the `clear_sheet_body()` / `put()` helpers, already written |
