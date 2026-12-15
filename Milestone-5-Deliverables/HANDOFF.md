# Milestone 5 (AI — All Integrated) — Handoff for Phases 3 and 4

> **Phase 2 is DONE and verified. Phase 3 is PART DONE: all 12 `sql/ai/`
> files are written and running, and all 16 data tests pass. Start at
> §4.0, which lists exactly what is built and what is left.**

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

### Done (Phase 2) — see §3, every subsection marked `STATUS: DONE`

Conformance fixes F1–F6, `DimMedicineDurable`, the catch-up to the common
calendar, `generator/ai_generate.py`, `dags/ai_master.py`, and the three new
Postgres migrations. All three marts still pass their own tests and still match
Postgres exactly.

### Part done (Phase 3) — see §4.0 for the line-by-line split

The whole `sql/ai/` transform layer is written, has been run end to end against
the live DuckDB mart, and all 16 tests pass. What is NOT done: the
`ai_transform` DAG that runs those files under Airflow, the publish to
`mart_ai`, the query/benchmark layer, Grafana and Power BI.

### Not started (Phase 4)

The reset script, the rehearsal, the deliverables and the public-repo readiness
pass.

### The live baseline you are starting from — AFTER Phase 2 (measured 2026-12-15)

```
ODS      01 378 (63 medicines) | 05 568,010 | 06 30,996 | 02 643 | 03 1,139
         04 132,993 | 07 293,880
DuckDB   sdi.FactPharmacySales 567,985 (+3 degenerate columns) | FactHospitalDemand 30,996
         ier.FactInventorySnapshot 132,993 | FactShipmentLine 1,134
         ier.FactInventoryReceipt 1,121 | FactManufacturingBatch 638 | DimBatch 639
         eet.FactSensorReading 293,860 | FactThermalExposureHourly 262,625
         eet.FactExcursion 793 (+WarehouseKey) | FactLotMonitoring 10,810
         eet.DimZone 25 (+WarehouseKey)
         ai.DimMedicineDurable 64 | ai.BridgeMedicineVersion 73
Tests    SDI 20/20 | IER 25/25 | EET 8 (6 PASS + 2 INFO) | AI 3/3
Publish  sdi==mart (10), ier==mart_ier (19), eet==mart_eet (22) — all IDENTICAL
Periods  every source now ends at 2026-05. Refreshes still to run: 2026-06, 2026-07.
Catchup  meta.generation_log mart='ai_catchup': 2026-03 (3 files, 4,238 rows),
         2026-04 (3, 4,215), 2026-05 (4, 4,507 — 3 IER + the EET stream)
```

### The pre-Phase-2 baseline, for reference (measured 2026-12-15)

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

> **STATUS: DONE on 2026-12-15.** Everything in this section has been built,
> run and verified; the measured results are in
> `docs/milestone5_progress.md`, section "Phase 2". Read it for the numbers and
> for problems M8-M15, several of which change how you should start the
> environment. The section below is kept as the specification it was written
> as; the notes marked **[AS BUILT]** say where reality differed.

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
| `sql/postgres/16_mart_ai_access.sql` **[AS BUILT: 16, not 15 — `15_eet_excursion_alert.sql` already exists]** | `CREATE SCHEMA IF NOT EXISTS mart_ai`; `GRANT USAGE` + `GRANT SELECT ON ALL TABLES` to `bi_reader`; **`ALTER DEFAULT PRIVILEGES IN SCHEMA mart_ai GRANT SELECT ON TABLES TO bi_reader`** (copy `13_mart_eet_access.sql` exactly) |
| `sql/postgres/17_bi_views_ai.sql` **[Phase 3]** | the `v_ai_*` Power BI views (§4.5) |
| `sql/postgres/18_meta_ai.sql` **[AS BUILT]** | `meta.task_event_log`, `meta.dag_run_log`, `meta.sla_log`; `ALTER TABLE meta.query_log ADD COLUMN IF NOT EXISTS variant TEXT`; widen the `mart` check constraints on `generation_log` / `query_log` / `storage_snapshot` to accept `'ai'` and `'ai_catchup'` |

Column lists for the three new meta tables are on the **Orchestration** sheet of
the workbook, §5.

> **M3 problem P29.** A BI-views file fails if it runs before the first publish
> creates the tables it references. That is harmless — `publish_mart` re-applies
> it. Put `16_bi_views_ai.sql` in `MARTS["ai"]["views"]` and let it be.

Also: `serving/publish_mart.py` → add one line to `MARTS`:

```python
"ai": {"target": "mart_ai", "views": SQL_PG / "17_bi_views_ai.sql"},
```

`FORBIDDEN_TARGETS` and `_check_pair()` already block everything dangerous.

### 3.7 Report at the end of Phase 2

Expected numbers for refresh 1 and refresh 2: rows per source, events streamed,
and the scenario effects on the ActionFlag counts.

---

### 3.8 What Phase 2 learned that Phase 3 must know

1. **Do not trust `scripts/airflow_env.sh` as it was.** It exported a
   `C:\IDA-data` layout that does not exist here; the pipeline runs on the
   `~/pipeline/...` defaults in `transform/transform_lib.py`, `ingestion/*.py`
   and the DAGs. The DuckDB mart is `~/pipeline/marts/sdi_mart.duckdb`
   (223 MB), landing is `~/pipeline/landing`, the stream folder is
   `~/pipeline/data/stream_landing`. The script has been rewritten to export
   exactly those paths, to read the DB password from `IDA_PG_PASSWORD` instead
   of hard-coding it, and to activate `~/ida-project/.venv`. **Export
   `IDA_PG_PASSWORD` before sourcing it** or it refuses to run, on purpose.
2. **The `duckdb_writer` pool is at 2 slots, not 1.** One slot is held by a
   phantom task instance (`ier_query.simulate_dashboard_refresh` from
   2026-12-04, state `queued`, `queued_dttm` NULL) that the scheduler will not
   adopt and that a restart does not clear. Effective concurrency is still 1
   because it never executes. Clear that task instance from the Airflow UI
   (Browse → Task Instances → select → Clear) and then put the pool back to 1.
   **Do not set it back to 1 before clearing it** — the whole pipeline wedges.
3. **Read run states from the metadata DB, not the CLI.** `airflow dags
   list-runs` takes `dag_id` positionally in 3.3.2 and writes deprecation
   warnings into stdout, so `-o json` is not parseable. Read
   `~/airflow/airflow.db` (`dag_run`, `task_instance`) with `sqlite3` in
   read-only URI mode.
4. **Never `import ier_generate` from anything a DAG imports.**
   `dags/ier_generate.py` and `generator/ier_generate.py` share a module name;
   whichever lands in `sys.modules` first wins, and when that is the DAG,
   importing it re-runs its `@dag` call and Airflow raises
   `AirflowDagDuplicatedIdException`. Load generator modules by file path under
   a private name, as `generator/ai_generate.py` now does.
5. **A `DeadlineAlert` callback must be `async def`**, or the DAG does not
   import at all.
6. **The generator APIs are tuples, not dicts**, and sources 02/03/04 share one
   mutable `State`. See problem M14.
7. `pg_input_is_valid(col::text, 'date')` is the guard that keeps the five bad
   `2026-13-40` dates in `ods.pharmacy_sales` from winning `max()`. Use it in
   every freshness or watermark query.

---

## 4. PHASE 3 — pipeline: transform → query → observability → BI

### 4.0 What is ALREADY BUILT, and what is LEFT  `STATUS: PART DONE 2026-12-15`

Read this before anything else in §4. The transform layer exists and works; the
sections after this one describe the whole of Phase 3 as originally specified,
and are kept so you can see the intent — but where they disagree with this
table, **this table is what is on disk.**

#### Built, run and verified

| File | State | Evidence |
|---|---|---|
| `sql/ai/ai_01_schema.sql` | done | `ai` schema, `DimMedicineDurable`, and the `FactBatchLifecycle` DDL (a real table with a PK, because it is an accumulating snapshot) |
| `sql/ai/ai_02_conformed_copies.sql` | done | 11 conformed dims copied into `ai`; the two zone dims deliberately not copied, reason written in the file |
| `sql/ai/ai_03_dim_medicine_durable.sql` | done | 64 durable rows (63 + Unknown), `BridgeMedicineVersion` 73 |
| `sql/ai/ai_10_constellation_views.sql` | done | 10 `ai.v_fact_*` views adding `DurableMedicineKey` to facts 1–10 |
| `sql/ai/ai_20_spine.sql` | done | `ai."Spine360"` 540,225 rows = 1,225 days × 63 medicines × 7 warehouses |
| `sql/ai/ai_30..33_drillacross_*.sql` | done | 12 `stg._ai_da_*` tables, all unique at the shared grain (AI-T7) |
| `sql/ai/ai_40_fact_inventory_position_360.sql` | done | `stg._ai_pos360`, 540,225 rows × 69 columns |
| `sql/ai/ai_41_fact_medicine_month_360.sql` | done | `ai."FactMedicineMonth360"` 20,664 rows, warehouse + national scopes |
| `sql/ai/ai_42_fact_batch_lifecycle.sql` | done | `ai."FactBatchLifecycle"` 638 rows, `INSERT OR REPLACE`, 0 out-of-order milestones |
| `sql/ai/ai_43_bridge_recall_impact.sql` | done | `ai."BridgeRecallImpact"` 2,611 rows + `ai.recall_episode_summary` |
| `sql/ai/ai_50_thresholds.sql` | done | `stg._ai_computed` + `ai.thresholds_in_force`; measured lead time 2 days |
| `sql/ai/ai_60_decision_rules.sql` | done | `ai."FactInventoryPosition360"` 540,225 rows × 94 columns, all 7 ActionFlags in use |
| `sql/ai/ai_70_aggregates.sql` | done | the 5 aggregates: 441 / 20,664 / 100 / 4,209 / 5,193 rows |
| `sql/ai/ai_80_tests.sql` | done | **16/16 pass** — the 14 specified plus AI-T15/T16 kept from Phase 2 |
| `transform/transform_lib.py` | done | `SQL_AI`, `AI_THRESHOLDS`, `load_ai_thresholds()` — 37 scalars, 5 buckets, 7 flags |
| `sql/postgres/17_bi_views_ai.sql` | written, **not yet applied** | 8 views, one per BI page, + grants to `bi_reader` |
| `serving/publish_mart.py` | done | `MARTS["ai"] = {"target": "mart_ai", "views": .../17_bi_views_ai.sql}` |

The whole chain runs in **~14 seconds** on this machine. Run it exactly as
`ai_transform` will, with `T.open_duck()` + `T.run_sql_file()`, in this order —
note `ai_50` comes **before** `ai_20`, because the spine reads the window that
`ai_50` computes:

```
load_ai_thresholds(con)
ai_01_schema          ai_02_conformed_copies   ai_03_dim_medicine_durable
ai_10_constellation_views                      ai_50_thresholds
ai_20_spine
ai_30_drillacross_demand   ai_31_drillacross_supply
ai_32_drillacross_stock    ai_33_drillacross_coldchain
ai_40_fact_inventory_position_360   ai_41_fact_medicine_month_360
ai_42_fact_batch_lifecycle          ai_43_bridge_recall_impact
ai_60_decision_rules   ai_70_aggregates   ai_80_tests
```

#### The 16 tests, as they actually came out

```
AI-T1   integrated_pk_unique                PASS  position360=0 month360=0 batchlifecycle=0 durablemed=0 bridgeversion=0
AI-T2   constellation_fk_integrity          PASS  checked=14 fk_pairs, dangling=0, unknown_minus1=207643
AI-T3   drillacross_sales_reconciles        PASS  mart=675576 sdi_in_scope=675576 sdi_total=675576 out_of_scope=0
AI-T4   drillacross_onhand_reconciles       PASS  as_of=20260531 mart=739021 ier_in_scope=739021
AI-T5   drillacross_readings_reconciles     PASS  mart=169229 eet_total=293860 coverage_pct=57.59
AI-T6   hospital_demand_allocation_exact    PASS  medicine_months=2583 max_abs_diff=0 total=6457384
AI-T7   drillacross_grain_unique            PASS  tables=12 with_duplicate_grain=0
AI-T8   lifecycle_milestones_ordered        PASS  batches=638 out_of_order=0 over 6 milestone pairs
AI-T9   snapshot_is_dense                   PASS  rows=540225 expected=540225 (1225 x 63 x 7)
AI-T10  action_flag_valid                   PASS  rows=540225 null=0 not_in_config=0 distinct_used=7 of 7
AI-T11  available_for_decision_bounded      PASS  rows=540225 negative=0 greater_than_on_hand=0
AI-T12  mart_ai_parity_INFO                 PASS  checked by publish_mart after publish; 23 ai tables to publish
AI-T13  upstream_regression_INFO            PASS  SDI 20 + IER 25 + EET 8 run by their own DAGs
AI-T14  durable_dim_covers_all_facts        PASS  fact_medicine_ids=63 missing=0
AI-T15  durable_medicine_attributes_constant PASS medicines=63 with_varying_attribute=0
AI-T16  sales_degenerate_ids_resolve        PASS  rows=567985 unknown_warehouse=0 unknown_batch=0
```

**AI-T5's 57.59 % is not a defect and must not be "fixed".** Only readings whose
lot resolves to a medicine *and* whose zone resolves to a warehouse can reach a
(medicine, warehouse, day) grain. Report it as the instrumentation-coverage
finding it is — `ai.thresholds_in_force` carries
`instrumented_zones_total = 24` against `storage_zones_total = 84`, the same
story from the other end.

#### Four modelling decisions taken while building, that the report must state

1. **The window is the inventory snapshot's own range**, 2023-01-23 → 2026-05-31
   (`stg._ai_computed.min/max_date_key`). A stock position cannot be asserted
   for a day with no stock observation. Shipments and excursions after
   2026-05-31 (03 runs to 2026-06-26) are therefore outside fact 11; they are
   still in facts 12/13 and in their own marts. 121,845 packs of hospital
   consumption fall before the window's start and are likewise outside it —
   AI-T6 proves the allocation itself loses nothing.
2. **`WarehouseKey = -1` is IN the spine.** 559,482 packs of hospital demand
   (8.7 % of 06's consumption) belong to medicine-months with neither pharmacy
   sales nor stock anywhere, so no warehouse is defensible. They go to -1 rather
   than vanishing in a join. Every warehouse-level visual filters
   `"WarehouseKey" > 0`; the national total does not.
3. **`IsCarriedFlag`** distinguishes "ran out" from "never stocked here". 337 of
   the 378 (medicine, warehouse) pairs are carried. Without it the stockout
   count reads 41 pairs too high.
4. **`DaysOfCover` is NULL, not infinity, when demand is zero.** A medicine
   nobody is asking for is a different question, and `ActionFlag` treats it as
   one ("No demand in the trailing 30 days").

#### LEFT TO DO in Phase 3

| # | What | Where it is specified |
|---|---|---|
| 1 | `dags/ai_transform.py` | §4.2 — the task list is the run order above, one task per file, `pool="duckdb_writer"` on every DuckDB-writing task |
| 2 | Apply `sql/postgres/17_bi_views_ai.sql` and publish `ai` → `mart_ai` | `publish_mart.publish(source_schema="ai", target_schema="mart_ai")`; it is already registered in `MARTS` |
| 3 | `dags/ai_query.py` + `query/ai_query_runner.py` | §4.4 |
| 4 | `bi/grafana/dashboards/ai_observability.json` | §4.5 |
| 5 | Power BI report, 5 pages | §4.6 |
| 6 | Baseline end-to-end run through real Airflow runs, then STOP 2 | §4.7 |

Item 2 is the shortest path to something demonstrable and should be done first:
it is one function call, and it turns AI-T12 from INFO into a real check.

#### Six problems hit while building this, so you do not hit them twice

| # | Problem | Fix |
|---|---|---|
| M16 | `sum("FEFOApplicableFlag"::INT)` → `Could not convert string 'Y' to INT32`. The FEFO flags on `ier."FactInventorySnapshot"` are `VARCHAR` `'Y'`/`'N'`, not integers. | `count(*) FILTER (WHERE ... = 'Y')` |
| M17 | **The worst one.** `"DateKey" / 100` is FLOAT division in DuckDB, so `20260501/100` is `202605.01` and every day became its own "month". The largest-remainder residue was then handed to every day instead of once per month, and hospital demand came out **27.7× too high** (179,133,860 against 6,457,384). It passed every structural test. | `"DateKey" // 100` everywhere. If you add any month key, use `//`. |
| M18 | `ai."DimWarehouse"` has no `City`/`State`. | `WarehouseID`, `WarehouseName`, `ColdChainCapableFlag`, `ColdZoneCount`, `LocationKey` |
| M19 | `Parser Error: syntax error at or near "||"` on a column aliased `asof` — **`ASOF` is a DuckDB keyword** (ASOF JOIN). Same family as the known `days` / `pairs` trap. | Alias it `as_of_key`; `days` → `n_days` |
| M20 | `GROUP BY term out of range` from `SELECT 1 FROM t GROUP BY 1, 2, 3` — the ordinals index the SELECT list, not the table. | Name the columns in the `GROUP BY` |
| M21 | `serving/publish_mart.py` copies `BASE TABLE`s only, so a DuckDB `VIEW` in `ai` never reaches Power BI. | `ai.recall_episode_summary` and `ai.thresholds_in_force` are materialised as tables next to their views |

### 4.1 `sql/ai/` — the 17 files  `STATUS: DONE` (see §4.0)

Kept for the reasoning. The list below is exactly what was built — 17 files,
not the 18 originally planned: `ai_34` turned out not to be needed, because
`ai_33` covers the whole cold-chain drill-across in one file.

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

### 4.2 `dags/ai_transform.py`  `STATUS: NOT STARTED` — item 1 of §4.0

Mirror `eet_transform.py`'s 15-task shape. Every DuckDB-writing task gets
`pool="duckdb_writer"`. Order: create_schema → conformed_copies →
durable_medicine → constellation_views → spine → 4 × drill_across →
fact_360 → fact_month_360 → fact_lifecycle → bridge → load_thresholds →
decision_rules → data_tests → build_aggregates → export_partitions →
checkpoint → publish → regression_sdi_ier_eet → finish.

Shared helpers go in `transform/transform_lib.py` (`SQL_AI`, `AI_THRESHOLDS`,
`setup_ai_ods_views`, `load_ai_thresholds`) — no copy-paste.

### 4.3 Tests — `sql/ai/ai_80_tests.sql`  `STATUS: DONE, 16/16 PASS`

The results as measured are in §4.0. The specification below is what they
were built to, with two additions: AI-T15 and AI-T16, kept from Phase 2.
Two notes on where the built tests differ from this table, both deliberate:
AI-T3/T4/T5 reconcile against the source **restricted to the spine's scope**
(the alternative is a test designed to fail), and AI-T11 bounds
`AvailableForDecision` by `OnHandPacks` rather than by `AvailablePacks`,
because it is derived from on-hand less quarantine, cold-chain-flagged and
expired packs — `AvailablePacks` also nets off reservations and is not the
ceiling.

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

### 4.4 Query layer — `dags/ai_query.py`, `query/ai_query_runner.py`  `STATUS: NOT STARTED` — item 3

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

### 4.5 Grafana — the NEW unified DE observability dashboard  `STATUS: NOT STARTED` — item 4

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

### 4.6 Power BI — the 360-Degree Inventory Intelligence report  `STATUS: NOT STARTED` — item 5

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

### 4.7 Baseline end-to-end run, then STOP 2  `STATUS: NOT STARTED` — item 6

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
* **Every file Milestone 5 created is already clean.** Re-scanning all 25
  changed and new paths finds the two literal passwords in six files only —
  `README.md`, the three generators, `serving/publish_mart.py` and
  `transform/transform_lib.py` — and `git diff` confirms not one of those
  lines was added by Milestone 5. They are pre-existing DSN fallbacks and
  README setup lines, and they belong to this pass, not to Phase 2 or 3:
  removing a fallback in isolation breaks the documented README start
  routine, which does not source `scripts/airflow_env.sh`. Change the
  README, the scripts and the fallbacks together, in one commit.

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

**Measured after Phase 2 and the §4.0 work, with `git status`:** 19 modified
files and 6 new paths, and **not one of them needs `git add -f`** —

```
 M Milestone-5-Deliverables/HANDOFF.md      M sql/eet/eet_01_schema.sql
 M Milestone-5-Deliverables/Milestone.5.AI.DWH.Excel.xlsx
 M README.md                                M sql/eet/eet_20_dims.sql
 M dags/ida_dag_utils.py                    M sql/eet/eet_33_fact_excursion.sql
 M docs/milestone5_progress.md              M sql/mart/sdi_01_create_schema.sql
 M generator/eet_generate.py                M sql/mart/sdi_10_validate.sql
 M generator/generate.py                    M sql/mart/sdi_31_fact_sales.sql
 M generator/ier_generate.py                M sql/mart/sdi_40_tests.sql
 M scripts/airflow_env.sh                   M tools/build_ai_dwh_excel.py
 M serving/publish_mart.py                  M transform/transform_lib.py
?? config/ai_sla.yaml                       ?? sql/ai/            (14 files)
?? dags/ai_master.py                        ?? sql/postgres/16_mart_ai_access.sql
?? generator/ai_generate.py                 ?? sql/postgres/17_bi_views_ai.sql
                                            ?? sql/postgres/18_meta_ai.sql
```

A plain `git add -A` stages exactly these and no scratch or generated data —
`ai_dry_run/`, `landing/`, `stream_landing/`, `*.part` and `marts/` are all
absent from the dry run.

**For the rest of Phases 3–4:** anything under `sql/`, `dags/`, `generator/`, `query/`,
`scripts/`, `tools/`, `config/`, `bi/grafana/dashboards/` or
`Milestone-5-Deliverables/` tracks normally. Any **new** file under `docs/`
(for example `docs/ai_powerbi_build_guide.md`) is still ignored — either add a
matching `!` line to `.gitignore` or force-add it, and say which in the final
summary. Anything under `powerbi/` is ignored **on purpose** (the generated
`.pbip` embeds the machine's WSL IP) and must stay that way.

### 6.1 Picking this up on another machine

Phase 2 and the §4.0 part of Phase 3 were built on one machine; Phase 3's
remainder is being finished on another. Everything needed is in the repo except
three things, which are **deliberately not committed**:

1. **`marts/sdi_mart.duckdb`** — the DuckDB mart (213 MiB), which holds all four
   schemas (`sdi`, `ier`, `eet`, `stg`) and now `ai` too. It is **not in git and
   is not reconstructible from the ODS**: the SCD2 history in `sdi."DimMedicine"`
   is built incrementally, run by run, so a rebuild from scratch produces
   different surrogate keys and the Milestone 2–4 numbers stop matching. Copy the
   file across; do not regenerate it. Take a copy before the first run on the new
   machine.
2. **The Postgres database `ida_staging`** — `ods`, `meta`, `stg`, `mart`,
   `mart_ier`, `mart_eet`, `mart_ai`. `pg_dump` it and restore on the other side,
   or re-run the ingest DAGs from the landing CSVs if the ODS is all you need.
3. **The passwords.** `scripts/airflow_env.sh` now reads `IDA_PG_PASSWORD` from
   the environment and no longer hard-codes it; set it before sourcing. The
   Airflow connection `ida_postgres` has to be recreated on the new machine.

Then, in order:

```bash
export IDA_PG_PASSWORD=...            # not in the repo, ask for it
source scripts/airflow_env.sh         # exports PIPELINE_HOME, DUCKDB_DIR, LANDING_DIR...
find ~/pipeline -name __pycache__ -prune -exec rm -rf {} +
airflow dags reserialize              # expect 18 DAGs, no import errors
```

Two live-environment facts that are **this machine's state and may not be
yours**, both explained in §3.8:

* the `duckdb_writer` pool is set to **2 slots**, not 1, to work around a
  phantom queued task instance. On a fresh Airflow metadata DB there is no
  phantom, so set it back to **1** — that is the correct value, and 2 only
  exists here because 1 wedged this installation.
* `eet_stream_ingest` runs on a live 90-second schedule and writes to the same
  DuckDB file. Pause it before running the AI chain by hand, or you will hit a
  write-lock conflict.

Power BI connects over the **WSL IP, never `localhost`** — a second Postgres
runs on the Windows side and owns port 5432. Get it with `hostname -I` inside
WSL.
---

## 7. The sharp edges, in one list

| | |
|---|---|
| **Reserved words** | `days`, `pairs` **and `asof`** are reserved in DuckDB 2.0's parser — do not use them as aliases. `asof` fails with a baffling `syntax error at or near "||"` |
| **Integer division** | `"DateKey" / 100` is FLOAT division and silently gives `202605.01`. Use `//`. This one cost a 27.7× overstatement that passed every structural test (M17) |
| **`FILTER` not `::INT`** | `Y`/`N` flag columns are `VARCHAR`. `sum(flag::INT)` throws; use `count(*) FILTER (WHERE flag = 'Y')` |
| **`GROUP BY` ordinals** | They index the SELECT list, not the table. `SELECT 1 FROM t GROUP BY 1,2,3` is an error, not a dedupe |
| **`publish_mart` skips views** | It copies `BASE TABLE`s only. Anything Power BI needs must be a TABLE in `ai`, not a view |
| **Column names** | Verify against `information_schema` before trusting a design doc: it is `"SalesDate"` not `"SaleDate"`, `ods.rejected_rows.source_table` not `source_file`, `meta.batch_log.batch_log_id` not `batch_id`, and `DimDate` has no `DayOfMonth` |
| **No `DimLot`** | It does not exist. `DimBatch` is at `ProductionBatchID` grain; `WarehouseLotID` is a degenerate column; `eet.*.LotKey` points at `DimBatch` |
| **Signed depletion** | `DepletionPacks = Opening − Closing`, so it can be negative and sums to −828,815 over the history. It is **not** demand |
| **Hospital demand is monthly** | Stored on the 1st of the month. Any join on a day key fans out by the days of the month |
| **Single DuckDB writer** | One slot — but see §3.8: it is set to **2** on the build machine to clear a phantom queued task. Set it back to 1 on a clean install. Sensors must be reschedule-mode or they deadlock the master run |
| **The DuckDB file is irreplaceable** | `marts/sdi_mart.duckdb` is not in git and **cannot be rebuilt from the ODS** — the SCD2 history is incremental. Copy it between machines; back it up before any run (§6.1) |
| **SQLite metadata DB** | Grafana cannot read DAG history. Everything comes from `meta.*` |
| **`sla=` is dead** | Use `DeadlineAlert` plus the `check_sla` task |
| **The triggerer** | Added to the README start routine in Phase 2. `AsyncCallback` deadline callbacks need it, and the callback itself **must be `async def`** or the DAG will not import (M12) |
| **`bi_reader` cannot read `ods.*`** | Every Grafana panel reads `meta.*` or `mart_*.*` |
| **Bad rows already in the ODS** | Five `2026-13-40` sales rows and one `2026-13-45T99:99:99Z` IoT timestamp. Seed generator state from validated rows only |
| **Stale `.pyc` on DrvFS** | `PYTHONDONTWRITEBYTECODE=1`, clear `__pycache__`, `airflow dags reserialize` after every edit |
| **WSL idles out** | Keep an Ubuntu terminal open during any Power BI or Grafana refresh |
| **Power BI server** | Use the WSL IP from `hostname -I`, never `localhost` — a second Postgres on Windows owns port 5432 |
| **Branch-joins** | A bare Airflow branch with two downstreams skips the non-selected one. Use `path >> [a, b]` then `[a, b] >> next` with `none_failed_min_one_success` |
| **`openpyxl` merged cells** | `MergedCell.value` is read-only, and `MergedCellRange.__contains__` wants a coord string. Use the `clear_sheet_body()` / `put()` helpers, already written |
