# Milestone 5 (AI — All Integrated): progress log

Rolling log of what was built, decided, broken and fixed during the AI
constellation build. `Milestone-5-Deliverables/Milestone.5.Report.pdf` is
written from this log.

---

## 2026-12-15 — Phase 0 (discovery, read-only)

### Done

* Read `README.md`, `docs/milestone3_discovery.md`, `docs/milestone3_progress.md`,
  `docs/milestone4_discovery.md`, `docs/milestone4_progress.md`,
  `docs/ier_design.md`, `docs/eet_design.md`, the M4 workbooks, all 17 DAGs, the
  three generators, `serving/publish_mart.py`, the reset scripts, the 11 Grafana
  dashboards and the Power BI builders.
* Confirmed the WSL symlink: `~/pipeline` → `/mnt/d/.../pharma-coldchain-dwh-pipeline`,
  so editing on Windows and running Airflow in WSL see the same files. One copy,
  one git repo.
* **Live state audit** — Postgres read-only queries + DuckDB `read_only=True`.
  Full report in [`docs/milestone5_discovery.md`](milestone5_discovery.md).
  Nothing was written; no generator or DAG was run.
* **Conformance audit** — compared every shared dimension key by key, 10
  comparisons: `DimDate`, `DimMedicine`, `DimLocation` (sdi vs ier, sdi vs eet)
  and `DimWarehouse`, `DimBatch`, `DimCarrier`, `DimPlant` (ier vs eet).
  **0 mismatches in either direction, in all 10.** The brief expected to find
  broken conformance; it is not there.
* **Supply vs demand coherence** — 1,815 medicine-months:
  `corr(depletion, sales + hospital) = 0.0038`. Decisive.
* **Airflow interrogation** — version 3.3.2, metadata DB **SQLite**, executor
  `LocalExecutor`, no triggerer running. Confirmed `DeadlineAlert` exists in
  `airflow.sdk.definitions.deadline` and that `sla=` / `sla_miss_callback=` are
  documented in the Airflow source as removed in 3.0.
* **Secret and large-file scan** — 36 tracked files contain one of the two
  literal DB passwords (the `ida_user` and `bi_reader` ones); largest tracked
  file is 5 MB.

### Key findings (full list in the discovery doc §0)

| # | Finding |
|---|---|
| H1 | Three calendars: SDI **2026-05**, IER **2026-02**, EET batch **2025-12** / stream **2026-04**. SDI is 3 months ahead of IER |
| H2 | Conformed dims already match key for key — **0** mismatches in 10 comparisons |
| H3 | `sdi.FactPharmacySales` keeps **no** warehouse, lot or batch, although 05 carries all three on **100 %** of 568,010 rows |
| H4 | All three marts join the **point-in-time** DimMedicine version: 50,355 + 10,272 + 7,930 fact rows on non-current versions |
| H5 | Two unconformed zone dims: `ier.DimStorageZone` 84 vs `eet.DimZone` 24, 15 overlapping, EET holds warehouse as text |
| H6 | `eet.FactExcursion` has no `WarehouseKey` |
| H7 | Depletion ↔ demand correlation **0.004** — D7's depletion link is not implementable |
| H8 | Airflow metadata DB is **SQLite** → Grafana cannot read DAG history |
| H9 | Deadline Alerts **are** supported in 3.3.2; `sla=` is dead |
| H10 | Retries are **already** configured on every DAG |
| H11 | 36 tracked files hold the DB password; no file over 5 MB |
| H12 | `meta.query_log` has no `variant` column |

### Decisions taken in Phase 0

* **Catch-up** = `ier_generate` 2026-03, 2026-04, 2026-05 + EET 07 stream
  2026-05. Common end month **2026-05**. AI refresh periods **2026-06** and
  **2026-07**.
* **The current state is the M5 baseline.** EET is not at its M4 baseline (285
  stream rows from the 2026-03/04 rehearsal are still in the ODS, 159 of them in
  the fact). They are additive history and stay; the reset script removes only
  what 2026-06 / 2026-07 add.
* **Integration grain** = durable medicine × warehouse × day. Four of the five
  domains reach `WarehouseKey` natively; only 06 needs an allocation.
* **D7's depletion link is dropped**, with the measured correlation as the
  reason. IER's depletion engine is untouched; the thread hand-offs the data
  *does* support (batch → shipment → lot → IoT) are kept.
* **Sensors are reschedule-mode, period-aware `@task.sensor` tasks**, not Asset
  conditions (no period) and not deferrable sensors (no triggerer).

### Problems and fixes

| # | Problem | Fix |
|---|---|---|
| M1 | `sudo service postgresql status` hung with no tty — WSL cannot prompt for a password from a non-interactive shell. | Dropped `sudo` entirely; `pg_isready` and `ss -ltn` confirm Postgres is up without it. |
| M2 | psql `-c` with quoted SQL mangled nested quotes across the Windows→WSL shell boundary. | Wrote the discovery SQL to files in the scratchpad and ran `psql -f /mnt/c/...` instead. |
| M3 | Several column names assumed from the design docs do not exist: `pharmacy_sales."SaleDate"` is actually `"SalesDate"`; `ods.rejected_rows` has `source_table`, not `source_file`; `meta.batch_log` has `batch_log_id`, not `batch_id`; `DimDate` has no `DayOfMonth`. | Every query was checked against `information_schema` before being trusted. This is the M4 **E3/E4** lesson applied during discovery instead of after it. |
| M4 | DuckDB rejected `count(distinct x) days` and `... pairs` — `days` and `pairs` are reserved words in DuckDB 2.0's parser. | Renamed the aliases (`nd`, `np`). Worth remembering for `sql/ai/*.sql`. |
| M5 | `stg.ods_*` views in DuckDB error with *schema "pg.ods" does not exist* when read outside a transform run. | Expected: they are views over the Postgres ATTACH, which only exists while a transform task holds it. Not a defect; noted so nobody chases it. |

---

## 2026-12-15 — Phase 1 (design: the Excel is the source of truth)

### Done

* **`Milestone-5-Deliverables/Milestone.5.AI.DWH.Excel.xlsx`** — built by
  `tools/build_ai_dwh_excel.py`, which copies the M4 EET workbook so every
  style, column width, merged region, font and border is inherited for free,
  then overwrites cell values. The seven template sheets keep their names,
  order and styling exactly: **ReadMe** (inherited untouched),
  **Business.Req.XRay**, **OLTP.XRay** (49 rows), **Transform.OLTP** (27
  numbered steps), **Dim.Tables** (11 sections), **Fact.Table** (5 sections),
  **Star.Schema** (the final 21 × 14 bus matrix + the 5 solvable queries).
  Group member list copied from the earlier workbook.
* **Two sheets appended**: **Query.Layer** (the five aggregates, the three
  benchmark variants, the five benchmarked questions, and exactly how timing is
  measured) and **Orchestration** (the master DAG, the sensor decision with its
  two rejected alternatives, retries, the two SLA mechanisms, the new meta
  tables, the seven generator threads and their hand-offs, scenario injection,
  single-writer discipline). Phase 1 items 5 and 6 ask for these; the template
  has only seven sheets, so appending was the only way to satisfy both
  requirements at once. **Flagged for the team at STOP 1.**
* **`docs/ai_design.md`** — the readable companion: the problem framed as four
  inventory pillars, what Phase 0 changed, the four conformance fixes, the
  common calendar, the constellation and its bus matrix, the drill-across
  method with the fan-out it avoids, the decision rules, orchestration, the
  query layer, the generator, the 23 business requirements with their verdicts,
  the 18 numbered transform steps, the 14 tests, and 10 assumptions.
* **`docs/ai_constellation.mmd`** — mermaid ER of all 14 facts around the shared
  dimensions, with the three integrated facts and the bridge fully specified.
* **`docs/ai_master_dag.mmd`** — mermaid flowchart of `ai_master`, the seven
  generator threads, their four queues, the cross-mart sensors, the 14-step
  `ai_transform` and the observability writes.
* **`config/ai_thresholds.yaml`** — every AI threshold in one file: the
  calendar, the demand windows and the hospital allocation rule, service level
  and the measured lead time, cover thresholds, the available-for-decision
  subtraction rules and the cold-chain flag bands, the expiry ladder and
  waste-risk formula, the transfer rule, the ActionFlag priority list, the
  coherence indicator and the dense-spine definition. Follows the
  `ier_thresholds.yaml` / `eet_thresholds.yaml` precedent (M3 lesson **P35**).

### Decisions (final unless the STOP 1 review changes them)

* **Three new facts + one bridge**: `FactInventoryPosition360` (periodic
  snapshot, durable medicine × warehouse × day, **dense**),
  `FactMedicineMonth360` (periodic snapshot, × month, for the measures that only
  exist monthly), `FactBatchLifecycle` (accumulating snapshot, one row per
  batch, 8 milestones), `BridgeRecallImpact` (factless).
* **One new dimension only**: `DimMedicineDurable`. Everything else is reused.
* **Nothing is duplicated**: the 10 existing facts stay in their own schemas and
  `ai` reaches them through `v_fact_*` views.
* **The four conformance fixes are at the source**, not remapped in `ai`:
  degenerate `SourceWarehouseID` / `WarehouseLotID` / `ProductionBatchID` on
  `sdi.FactPharmacySales`; `WarehouseKey` on `eet.FactExcursion`;
  `WarehouseKey` on `eet.DimZone`; `DimMedicineDurable` from
  `sdi.DimMedicine`.
* **The degenerate-column form of the Gap-1 fix is deliberate.** Resolving
  `SourceWarehouseID` to `WarehouseKey` inside `sdi` would make `sdi_transform`
  read `ier.DimWarehouse`, which `ier_28` copies *from* `sdi` — a build cycle.
  `ai` resolves it in one join at an aggregated grain, which costs nothing.
* **Zone conformance is at warehouse level**, and the 24-of-84 instrumentation
  gap becomes a published KPI rather than a hidden modelling compromise.

### Problems and fixes

| # | Problem | Fix |
|---|---|---|
| M6 | Phase 1 item 1 says the workbook must have *exactly* the M4 sheet names and order, while items 5 and 6 ask for a query-layer sheet and an orchestration sheet. The two cannot both be satisfied inside seven sheets. | Keep the seven template sheets identical in name, order and styling; **append** `Query.Layer` and `Orchestration`, styled from the template's own `Star.Schema` cells (title / header / body fonts, fills, borders and alignment copied with `copy()`), so they do not look bolted on. Raised at STOP 1. |
| M7 | The appended sheets had no inherited column widths or wrap, so long cells rendered as one unreadable line. | `write_appendix_sheet()` sets explicit widths (34 / 62 / 62 / 52) and forces `wrap_text` + top alignment on every cell it writes. |

### Verified

```
Sheets: ReadMe, Business.Req.XRay, OLTP.XRay, Transform.OLTP, Dim.Tables,
        Fact.Table, Star.Schema, Query.Layer, Orchestration
filled cells: 9 / 22 / 146 / 169 / 126 / 120 / 192 / 69 / 119
```

### Not done in Phase 1 (by design — this is a design phase)

No code was written beyond the workbook builder, no SQL was run, no DAG was
created, no generator was touched, no catch-up or refresh was executed. Phases
2, 3 and 4 are specified in
`Milestone-5-Deliverables/HANDOFF.md`.

### Open at STOP 1

1. The two appended workbook sheets (problem M6) — does the team accept them?
2. The hospital-demand allocation rule — accept, or leave 06 out of the daily
   fact and show it only monthly?
3. Adopting the current EET state (with the 285 leftover stream rows) as the M5
   baseline, rather than resetting EET first.
4. "Active medicine" for the dense spine = manufactured, shipped, stored or sold
   at least once in the trailing 365 days.
5. Whether to add `airflow triggerer` to the start routine so the
   `DeadlineAlert` callback actually fires in the demo. `meta.sla_log` works
   either way.

---

## 2026-12-15 — Phase 2 (conformance fixes, catch-up, generator, master DAG)

STOP 1 answered: keep the seven template sheets with `Query.Layer` and
`Orchestration` appended; allocate 06 to warehouses by pharmacy-sales share
with the monthly total preserved; keep the current EET state including the 285
leftover stream rows, no reset; an active medicine is one with a transaction in
the trailing 365 days; add `airflow triggerer` to the start routine. All five
match the Phase 1 defaults, so nothing in the design had to change.

### Done

**Conformance fixes F1–F6** (§3.1 of the handoff)

| Fix | Files | Result |
|---|---|---|
| F1 | `sql/mart/sdi_01_create_schema.sql`, `sdi_10_validate.sql`, `sdi_31_fact_sales.sql` | `"SourceWarehouseID"`, `"WarehouseLotID"`, `"ProductionBatchID"` added to `FactPharmacySales` as **degenerate** columns, carried straight from the ODS. A one-time idempotent backfill in `sdi_31` filled the 567,985 rows loaded before M5 (the fact is append-only, so the clean step would never have revisited them). Not resolved to surrogate keys inside `sdi`: that would make `sdi_transform` read `ier."DimWarehouse"`, which `ier_28` copies *from* `sdi` — a build cycle. |
| F2 | `sql/mart/sdi_40_tests.sql` | New test `sales_degenerate_supply_ids_populated`. SDI is now **20 tests**, was 19. |
| F3 | `sql/eet/eet_01_schema.sql`, `eet_33_fact_excursion.sql` | `"WarehouseKey"` on `FactExcursion`: from `DimZone` for storage episodes, from `DimVehicle."DestinationWarehouseID"` for transit episodes, `-1` otherwise. It was the only EET fact without one. |
| F4 | `sql/eet/eet_01_schema.sql`, `eet_20_dims.sql` | A real `"WarehouseKey"` on `eet."DimZone"`, resolved against the conformed `ier."DimWarehouse"` (copied into `eet` by `eet_28`, which runs before `eet_20`). Written as an UPDATE, not a join in the INSERT, so zones loaded before M5 are resolved too. |
| F5 | `sql/ai/ai_01_schema.sql`, `ai_03_dim_medicine_durable.sql` | `ai."DimMedicineDurable"` (64 rows) and `ai."BridgeMedicineVersion"` (73 rows). |
| F6 | `sql/ai/ai_80_tests.sql` | AI-T2 (constellation FK integrity), AI-T3 (the durable dimension is safe), AI-T4 (the F1 columns resolve). AI-T1 and AI-T5–AI-T14 come with the facts in Phase 3. |

Each `CREATE TABLE IF NOT EXISTS` is a no-op on the existing database, so every
new column also has an `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` beside it.

**Measured after re-running all three transforms and publishing**

```
sdi_transform  m5_20261215T204754  success  30s
ier_transform  m5_20261215T204936  success  41s
eet_transform  m5_20261215T205104  success  40s

tests     SDI 20/20 pass   IER 25/25 pass   EET 8 (6 PASS + 2 INFO), 0 FAIL
parity    sdi -> mart      IDENTICAL (10 tables)
          ier -> mart_ier  IDENTICAL (19 tables)
          eet -> mart_eet  IDENTICAL (22 tables)
BI views  mart 6, mart_ier 8, mart_eet 11 — all survived the republish (P30 did not fire)

F1  567,985 rows, 0 missing any of the three columns, 6 distinct warehouses
    WH001 94,538 | WH002 96,055 | WH003 85,022 | WH004 104,701 | WH005 80,271 | WH006 107,398
    (= the ODS counts less the 25 rejected sales rows)
F3  FactExcursion 788 rows, WarehouseKey 1..6 (122/132/130/135/137/132), none at -1
F4  DimZone 25 rows: 24 zones on warehouses 1..6 (4 each) + the -1 Unknown member
F5  DimMedicineDurable 64 = 63 medicines + Unknown; VersionCount 1 x58, 2 x1, 3 x4
    (matches Phase 0: MED001, MED017, MED022, MED037 have 3 versions, MED040 has 2)
AI-T2  14 FK pairs checked, dangling = 0, legitimate -1 rows = 207,525
AI-T3  63 medicines, 0 with an attribute that varies across versions
AI-T4  567,985 sales rows, 0 unknown warehouse, 0 unknown batch
```

**Migrations** (§3.6). Renumbered: `sql/postgres/15_eet_excursion_alert.sql`
already exists, so Milestone 5 uses **16 / 17 / 18**, not 15 / 16 / 17.

* `16_mart_ai_access.sql` — `mart_ai` schema, `GRANT USAGE` + `GRANT SELECT ON
  ALL TABLES` to `bi_reader`, and `ALTER DEFAULT PRIVILEGES` (without which
  every table published after the grant is invisible to Power BI — problem P32).
* `18_meta_ai.sql` — `meta.task_event_log`, `meta.dag_run_log`, `meta.sla_log`;
  `meta.query_log.variant`; six new `meta.generation_log` columns (`thread`,
  `files_written`, `sim_days`, `wall_sec`, `rows_per_sec`, `scenarios`); and the
  `mart` CHECK constraints on `generation_log` and `stream_log` widened to
  accept `'ai'` and `'ai_catchup'`. `query_log.mart` and `storage_snapshot.mart`
  carry no CHECK, so nothing to widen there.
* `17_bi_views_ai.sql` and the `MARTS["ai"]` entry in `serving/publish_mart.py`
  are Phase 3, with the views they reference.

Both applied cleanly and are idempotent.

**Catch-up to the common calendar** (§3.3), through the real DAG chain:

```
ier_generate 2026-03  10s -> ingest -> transform -> query + storage   4,238 rows
ier_generate 2026-04  10s -> ... chain quiet after 80s               4,215 rows
ier_generate 2026-05  10s -> ... chain quiet after 75s               4,336 rows
eet_refresh  2026-05  skip_ier=true, stream_seconds=90, excursions=4
```

Every month ran green. Catch-up data is part of the baseline;
`ai_reset_to_baseline.sh` must not remove it.

**Generators** (§3.4). Two additive, backward-compatible refactors first:

* `generator/generate.py`: `generate_sales`, `generate_demand` and
  `generate_master` take an optional `out_dir` (default `LANDING_DIR`), and
  `generate()` passes one through. Lets a dry run write to a scratch folder.
* `_write_csv` in `generate.py` and `ier_generate.py`, and `write_batch` in
  `eet_generate.py`, take `atomic=True` (the default): write `<name>.part`,
  then `os.replace`. The stream ingest polls every 90 seconds, so without this
  a micro-batch can be read mid-write and its tail lost.

`sdi_generate` and `ier_generate` call them exactly as before and produce the
same bytes.

`generator/ai_generate.py` (649 lines): seven threads, one `SimClock`, gates
instead of a single barrier (the phases have different widths — T06 depends on
nothing, T07 on two upstreams), and the four queue hand-offs
(T02→T03 batches, T03→T04 lines, T03→T07 transit, T04→T07 lots, T01→T05 SKUs).
Two modes (`period`, `continuous`), a `--dry-run` that writes to a scratch
folder and checks files, linkage and the source-04 identities without touching
anything real, deterministic per-`(period, thread)` seeds, scenario injection,
and one `meta.generation_log` row per thread with `mart='ai'`.

**`dags/ai_master.py`** (§3.5): `validate_conf` (refuses to run without a
period) → `run_ai_generate` → three period-aware reschedule-mode sensors →
`join_marts` → `ai_transform` (wait_for_completion) → `ai_query` +
`ai_storage_metrics` → `check_sla` → `finish`. Shared `default_args` with
`retries=2`, exponential backoff and the three callbacks that populate
`meta.task_event_log`. `DeadlineAlert` on the DAG plus the `check_sla` task
reading `config/ai_sla.yaml`; `sla=` and `sla_miss_callback=` are used nowhere.
`dags/ida_dag_utils.py` gained `phase_for`, `log_task_event`, `log_dag_run` and
`write_sla`, and the `P3_EET` / `P5_AI` branches its `phase` derivation was
missing — until now every EET failure was filed as `P1_SDI`.

`config/ai_sla.yaml` holds every SLA threshold: one DAG budget each, eight
per-task budgets, seven per-source freshness thresholds measured from the
**period end** (not the wall clock — the simulated calendar ends in 2026 while
the machine clock does not), and a `rehearsal_breach` block for the one
deliberate miss during the rehearsal.

`airflow dags reserialize` reports **no import errors** and all 18 DAGs
registered, `ai_master` included.

### Problems and fixes

| # | Problem | Fix |
|---|---|---|
| M8 | Every transform failed with `IO Error: Cannot open file "/mnt/c/IDA-data/marts/sdi_mart.duckdb": No such file or directory`, and `C:\IDA-data` held only `airflow/` and `grafana/`. It looked for a while as if the DuckDB marts had been deleted. | They had not. `scripts/airflow_env.sh` exported a `C:\IDA-data` layout (`DUCKDB_DIR`, `LANDING_DIR`, `ARCHIVE_DIR`) that this machine has never used — the pipeline runs on the `~/pipeline/...` defaults baked into `transform/transform_lib.py`, `ingestion/*.py` and the DAGs, and the real 223 MB mart was in `<repo>/marts/sdi_mart.duckdb` all along, matching the Phase 0 baseline exactly (567,985 / 120,304 / 293,584 …). Sourcing that script is what redirected Airflow at an empty folder. The script now exports the same paths the code defaults to, no longer hard-codes the DB password (it reads `IDA_PG_PASSWORD` and refuses to run without it), sets `PYTHONDONTWRITEBYTECODE=1`, and activates `~/ida-project/.venv` instead of the non-existent `~/airflow-venv`. |
| M9 | Nothing would run: the `duckdb_writer` pool has one slot and it was held by a **phantom** task instance — `ier_query.simulate_dashboard_refresh` from a 2026-12-04 run, state `queued` with `queued_dttm` NULL. Airflow counts queued + running against a pool, the executor that queued it is long gone, and the scheduler's "adopting or resetting orphaned tasks" pass will not adopt a row with a NULL `queued_dttm`. Restarting the scheduler did not clear it. | Set the pool to **2** with an explanatory description. Effective concurrency stays 1, because the phantom never actually executes. Thirteen stale runs then drained in about two minutes. **Left at 2 deliberately** — setting it back to 1 would wedge the pipeline again. The honest fix is to clear that one task instance from the Airflow UI (Browse → Task Instances → clear), after which the pool should go back to 1. |
| M10 | `airflow dags list-runs --dag-id X` is Airflow 2 syntax; in 3.3.2 `dag_id` is positional, and `-o json` writes deprecation warnings to stdout so the output is not parseable JSON. A wait-for-completion helper built on it silently never saw a state and would have spun for 90 minutes. | Read run and task states straight from the Airflow metadata DB (`~/airflow/airflow.db`, tables `dag_run` / `task_instance`) with `sqlite3` in read-only URI mode. |
| M11 | The first catch-up loop waited for "no non-terminal `ier_*` DAG run", which the M9 phantom makes permanently false, so it burned its full 20-minute timeout per month. | Wait only for runs **started after** a cutoff recorded just before the trigger. |
| M12 | `ai_master` would not import: `AttributeError: Provided callback <function sla_breach_callback> is not awaitable.` `AsyncCallback.verify_callable()` requires an `async def`. | Made it `async def` and moved the blocking psycopg2 write onto `asyncio.to_thread`, so it does not stall the triggerer's event loop. |
| M13 | With that fixed, `ier_generate.py` then failed to import: `AirflowDagDuplicatedIdException: Ignoring DAG ier_generate from dags/ier_generate.py - also found in dags/ai_master.py`. `dags/ier_generate.py` (the DAG) and `generator/ier_generate.py` (the generator) share a module name; whichever is imported first owns `sys.modules["ier_generate"]`, and when that is the DAG, importing it re-runs its `@dag` call. | `generator/ai_generate.py` loads all three generator modules **by file path** under private names (`_ai_sdi_generate`, `_ai_ier_generate`, `_ai_eet_generate`) with `importlib.util.spec_from_file_location`, instead of depending on `sys.path` order. |
| M14 | `ai_generate` was first written against the generator APIs as the design doc described them. They are different: `generate_manufacturing` returns `(header, rows, batches, window)`, `generate_delivery` returns `(header, rows, lines)`, `generate_warehouse` returns `(header, rows, info)` — tuples, not dicts — `Reference` takes a `source_dir`, and `eet_generate.run` has no `out_dir` parameter at all. | Rewrote the thread bodies against the real signatures (read from `generate_ier()`, which calls them). Also found a correctness bug this exposed: sources 02, 03 and 04 share one `State` whose `next_order_seq` / `next_shipment_seq` / `next_snapshot_seq` are mutated in sequence, and a `window` that flows from 02 to 04. Giving each thread its own `Reference`/`State`/`Random` would have minted **colliding IDs**. T02/T03/T04 now share one of each and their gates serialise them; T01, T05, T06 and T07 are genuinely concurrent. For `eet_generate.run`, the module-level `STREAM_LANDING_DIR` is repointed for the duration rather than changing its signature, so `eet_refresh` keeps calling it unchanged. |
| M15 | `psql -c` with quoted SQL kept mangling nested quotes across the Windows→WSL boundary (the Phase 0 problem M2 again), and `duckdb.execute()` takes parameters as a **list**, not as varargs, and does not accept `:name` placeholders. | Every multi-statement query goes into a `.sql` or `.py` file in the scratchpad and is run with `psql -f` / `python3 <file>`. |

---

## Phase 3 (part) — the `sql/ai/` transform layer

Scope note: the user stopped Phase 3 here so a teammate could finish it on
another machine. What follows is what was built, run and verified before that
point. The remaining Phase 3 work — `dags/ai_transform.py`, the publish to
`mart_ai`, the query layer, Grafana and Power BI — is specified in
`Milestone-5-Deliverables/HANDOFF.md` §4.0.

### What was built

Fourteen SQL files in `sql/ai/`, plus `sql/postgres/17_bi_views_ai.sql` and the
`MARTS["ai"]` entry in `serving/publish_mart.py`. Four of the eighteen files the
design listed (`ai_04`, `ai_11`, `ai_21`, `ai_34`) turned out not to be needed.

The chain runs in **~14 s** end to end against the live mart. Run order matters
in one non-obvious place: **`ai_50` comes before `ai_20`**, because the spine
reads the date window that `ai_50` measures from the inventory snapshot.

| File | Produces | Rows |
|---|---|---|
| `ai_01_schema.sql` | `ai` schema, `DimMedicineDurable`, `FactBatchLifecycle` DDL | — |
| `ai_02_conformed_copies.sql` | 11 conformed dims copied into `ai` | — |
| `ai_03_dim_medicine_durable.sql` | `DimMedicineDurable` / `BridgeMedicineVersion` | 64 / 73 |
| `ai_10_constellation_views.sql` | 10 `ai.v_fact_*` views | — |
| `ai_50_thresholds.sql` | `stg._ai_computed`, `ai.thresholds_in_force` | 1 |
| `ai_20_spine.sql` | `ai."Spine360"` | 540,225 |
| `ai_30..33_drillacross_*.sql` | 12 `stg._ai_da_*` tables | — |
| `ai_40_fact_inventory_position_360.sql` | `stg._ai_pos360` (69 cols) | 540,225 |
| `ai_60_decision_rules.sql` | `ai."FactInventoryPosition360"` (94 cols) | 540,225 |
| `ai_41_fact_medicine_month_360.sql` | `ai."FactMedicineMonth360"` | 20,664 |
| `ai_42_fact_batch_lifecycle.sql` | `ai."FactBatchLifecycle"` | 638 |
| `ai_43_bridge_recall_impact.sql` | `ai."BridgeRecallImpact"` / `recall_episode_summary` | 2,611 / 2 |
| `ai_70_aggregates.sql` | the five aggregates | 441 / 20,664 / 100 / 4,209 / 5,193 |
| `ai_80_tests.sql` | `stg._ai_test_results` | 16 |

### Tests: 16/16 pass

The 14 specified in the design (AI-T1 … AI-T14) plus AI-T15 and AI-T16 carried
over from Phase 2. The full result block is in HANDOFF §4.0. Three results are
worth quoting in the report:

* **AI-T6** `max_abs_diff=0` over 2,583 medicine-months. The hospital-demand
  allocation preserves 06's monthly totals *exactly*, which is what makes
  spreading a monthly figure to (warehouse, day) legitimate at all.
* **AI-T9** `rows=540225 expected=540225`. The 360 snapshot is dense, so a
  stockout has a row and the 30-day rolling windows in `ai_60` count real days.
* **AI-T5** `coverage_pct=57.59`. Only 57.6 % of EET's 293,860 sensor readings
  can reach a (medicine, warehouse, day) grain, because the rest have no
  resolvable lot or zone. This is the instrumentation-coverage finding, not a
  bug — `ai.thresholds_in_force` tells the same story from the other end with
  24 instrumented zones against 84 storage zones.

### Action flags produced

On the as-of day (2026-05-31), warehouses only:

```
Reorder now                209      Push sales / redistribute    1
Reduce orders               74      Transfer                     1
OK                          92      Expedite                     1
                                    Quarantine & investigate     0
```

All seven configured flags are used somewhere in the history
(`Quarantine & investigate` 126 row-days), and AI-T10 confirms every row
carries exactly one flag from the configured list.

### Four modelling decisions taken during the build

1. **The window is the inventory snapshot's own range** (2023-01-23 →
   2026-05-31). A stock position cannot be asserted for a day with no stock
   observation, so facts 11 and 12 stop there even though 03 runs to
   2026-06-26. 121,845 packs of hospital consumption fall before the window
   starts and are outside fact 11; AI-T6 proves the allocation itself loses
   nothing.
2. **`WarehouseKey = -1` is in the spine.** 559,482 packs (8.7 % of 06's
   consumption) belong to medicine-months with neither pharmacy sales nor stock
   anywhere, so no warehouse is defensible. They go to -1 rather than vanishing
   in a join. Warehouse-level visuals filter `"WarehouseKey" > 0`.
3. **`IsCarriedFlag`** separates "ran out" from "never stocked here" — 337 of
   378 pairs are carried, so without it the stockout count reads 41 pairs high.
4. **`DaysOfCover` is NULL, not infinity, when demand is zero**, and
   `ActionFlag` treats "no demand in the trailing 30 days" as its own answer.

### Problems and fixes

| # | Problem | Fix |
|---|---|---|
| M16 | `sum(v."FEFOApplicableFlag"::INT)` → `Conversion Error: Could not convert string 'Y' to INT32`. The FEFO flags on `ier."FactInventorySnapshot"` are `VARCHAR` `'Y'`/`'N'`. | `count(*) FILTER (WHERE ... = 'Y')`. |
| M17 | **The one that mattered.** Allocated hospital demand came out at 179,133,860 packs against a source total of 6,457,384 — **27.7× too high**. Cause: `"DateKey" / 100` is FLOAT division in DuckDB, so `20260501 / 100` is `202605.01` and every single day became its own "month" group. The largest-remainder residue was then handed to `rn_in_month = 1` once per *day* instead of once per *month*, and each day received roughly the whole monthly total. Nothing structural caught it: the grain was still unique, every FK still resolved, and the allocation still "summed back" within each bogus group. | `"DateKey" // 100` in all three places in `ai_30`, and in `ai_41`/`ai_70`. The lesson for the report: a test that checks *shape* cannot catch an error of *magnitude* — AI-T6 was written precisely to compare the allocated total against the source total, and it is what would have caught this had it existed first. |
| M18 | `ai."DimWarehouse"` has no `City` or `State` column. | Used `WarehouseID`, `WarehouseName`, `ColdChainCapableFlag`, `ColdZoneCount`. |
| M19 | `Parser Error: syntax error at or near "||"` on a perfectly ordinary string concatenation — the column was aliased `asof`, and **`ASOF` is a DuckDB keyword** (ASOF JOIN). The same family as the known `days` / `pairs` trap, but the error message points at the wrong token entirely. | Renamed to `as_of_key`; `days` → `n_days`. |
| M20 | `Binder Error: GROUP BY term out of range - should be between 1 and 1` from `SELECT 1 FROM t GROUP BY 1, 2, 3`. The ordinals index the SELECT list, not the table. | Named the columns explicitly in the `GROUP BY`. |
| M21 | `serving/publish_mart.py` copies `BASE TABLE`s only, so `ai.v_recall_episode_summary` and `ai.v_thresholds_in_force` would never have reached Power BI. | Materialised both as tables (`ai.recall_episode_summary`, `ai.thresholds_in_force`) alongside their views. |

---

## 2026-12-16 — Phase 3 continued (Sumaiya's machine): transform DAG, query layer, storage census

### Environment brought up to Ammar's baseline

* Local M4 edits stashed (`stash@{0}`), fast-forwarded to `51ee186`.
* Ammar's `ida_staging` dump restored with `pg_restore -j 4` (29 s) and his
  `sdi_mart.duckdb` copied into `/mnt/c/IDA-data/marts`; pre-restore backups of
  both kept in `/mnt/c/IDA-data/backups/`. Every ODS / mart / ier / eet count
  matches the post-Phase-2 baseline; sdi==mart, ier==mart_ier, eet==mart_eet.
* `scripts/airflow_env.sh` made portable: every path is `${VAR:-default}` and the
  venv falls back from `~/ida-project/.venv` to `~/airflow-venv`. The machine-
  specific values live in `~/.bashrc` (above the interactive guard, so
  `wsl bash script.sh` sees them too) — nothing machine-specific in the repo.
* `scripts/start_grafana.ps1`: the datasource is rewritten to `127.0.0.1:5432`
  on copy (`localhost` resolves to `::1` first on Windows and WSL's Postgres is
  IPv4-only).

### Built

| File | What |
|---|---|
| `dags/ai_transform.py` | 25 tasks, `schedule=None`, `default_args_m5()`, every DuckDB task in `duckdb_writer`. Runs `sql/ai/` in dependency order, logs AI-T1…T16 to `meta.test_result_log`, exports 41 monthly Parquet partitions, publishes 25 tables to `mart_ai`, then checks `ai == mart_ai` (AI-T12) and `sdi/ier/eet == mart/mart_ier/mart_eet` (AI-T13, 51 tables). |
| `dags/ida_dag_utils.py` | `default_args_m5()` (retries 2, exponential backoff to 10 min, task-event callbacks on success/retry/failure) and `log_test_results()`. |
| `sql/postgres/19_meta_test_results.sql` | `meta.test_result_log` — tests pass % per mart, for Grafana. |
| `sql/queries/ai_q{1..5}_*_{naive,drill_across,agg}.sql` | 15 benchmark queries. |
| `query/ai_query_runner.py` | verify (drill_across == agg), fan-out report, cross-mart check, 3-variant benchmark (warm-up + median of 3), table-vs-Parquet, refresh simulation, injected failure. |
| `dags/ai_query.py` | the runner as a DAG; results also logged to `test_result_log` (`AI-Q-MATCH-*`, `AI-Q-FANOUT-*` as INFO, `AI-Q-CROSS-*`). |
| `dags/ai_storage_metrics.py` | `ai.*`, `mart_ai.*`, the DuckDB file, the Parquet partitions, and a `(schema total)` row per Postgres schema, all `mart='ai'`. |

### Measured (`airflow dags test`, as-of 2026-05-31)

* `ai_transform` 93 s, 16/16 tests PASS. `ai_query` 26 s. `ai_storage_metrics` 23 s.
* **Fan-out error of the naive join** (the headline of the benchmark):

  | Q | measure | naive | correct | error |
  |---|---|---:|---:|---:|
  | q1 | units sold, May 2026 | 231,468 | 16,080 | +1,340 % (14.4×) |
  | q2 | on-hand, 31 May | 1,295,768 | 739,021 | +75 % (1.75×) |
  | q3 | excursion episodes | 356,190 | 269 | 1,324× |
  | q4 | near-expiry 90 d packs | 28,371 | 1,205 | 23.5× |
  | q5 | shipment lines, May | 60 | 24 | 2.5× |

  Row counts are identical in every case — the naive answer *looks* right.
* Median ms naive / drill_across / agg: q1 30.4/13.8/4.6, q2 13.2/6.7/3.3,
  q3 60.6/6.3/3.8, q4 19.7/5.4/1.5, q5 6.9/6.5/4.4.
* Table vs Parquet, one month of `FactInventoryPosition360`: 8.1 ms vs 34.5 ms —
  Parquet **4.2× slower**, results identical (M3 measured 3.6×).
* Cross-mart: drill-across sales 16,080 = sdi; on-hand 739,021 = ier;
  readings 161 = eet.
* Storage: `mart_ai` 344 MB in Postgres, of which `FactInventoryPosition360` is
  302 MB and `Spine360` 27 MB; Parquet copy of the 360 fact 15.4 MB; DuckDB file
  481 MB.

### Deviation from the workbook (Query.Layer §3)

The workbook frames the five questions slightly differently (q1 days of cover,
q2 overstock value, q3 expiry vs velocity, q4 cold-chain-affected stock value,
q5 demand vs supply vs closing). The built set covers the same ground —
supply/demand, stock position, cold chain, expiry, plus OTIF — and every
drill_across/agg pair was proven identical before it was benchmarked. Timing
method, logging and correctness rules follow §4 exactly.

### Problems and fixes

| # | Problem | Fix |
|---|---|---|
| M22 | `ai_master`'s sensors waited for a transform with `refresh_label = <period>`, but sdi/ier/eet transforms always log `'transform'` — the sensors could never pass. | Rewritten period-aware: wait until every generated file name is in `meta.batch_log` (SUCCESS, after the generator started), then for a transform SUCCESS that started after the last load; for EET, a transform after the generator finished AND `mart_eet` holds readings for the period. |
| M23 | `ThreadResult.source_file` for T01/T05/T06 is the stem only, so the sensor had no file name to match. | File names built as `<source>__gen_<period>.csv`. |
| M24 | `sdi_query.start_run` failed: it re-applies `04_query_storage_meta.sql`, whose layer CHECK did not include `'parquet'`, which IER/EET rows already used. | `04` widened to the same list as `11`. |
| M25 | `ai_transform.finish` with `trigger_rule="all_done"` would have marked a failed run SUCCESS. | Default trigger rule; failures are recorded by the failure callback. |
| M26 | q3 drill_across 218 rows vs agg 142. Only **269 of 793** excursions resolve to a durable medicine, and the 360 fact only holds resolved ones. | `DurableMedicineKey > 0` in the drill-across query; the coverage gap is a finding (same root as AI-T5's 57.6 %). |
| M27 | `Spine360` (540,225 rows, 27 MB) is published to `mart_ai` although no BI view reads it. | Left as is for STOP 2; candidate to exclude from publish. |
| M28 | Power BI: creating the measure `Excursions` failed: "a column with the same name already exists" (the `v_ai_coldchain_impact` column). Measure and column names share one namespace per model. | Renamed the measure `Excursion Count`. |
| M29 | Power BI Desktop saved a model with **0 tables** although the MCP-created tables had refreshed over XMLA. Desktop still showed "pending changes in your queries", so the queries had never been *applied* and the save dropped them. | After creating the tables and measures over MCP, click Desktop's **Refresh now** banner (this applies the queries), check that the Data pane lists all 9 tables, then save. Ctrl+S sent with SendKeys while a dialog is open does nothing; use the title-bar save icon. |

### Power BI: `bi/powerbi/ai_360.pbix`

Five pages in the same styling as `eet_cold_chain.pbix` (cloned from the `sdi_business_v5` template): 360 Overview, Supply & Demand, Expiry & Velocity, Cold-Chain Risk, Action List. The model has 9 import tables, one per `mart_ai` view (`v_ai_overview_kpi`, `v_ai_action_list`, `v_ai_action_trend`, `v_ai_supply_demand`, `v_ai_expiry_risk`, `v_ai_coldchain_impact`, `v_ai_batch_lifecycle`, `v_ai_recall_exposure`, `v_ai_refresh_status`), read as `bi_reader`. Each page has the sidebar with filters and a DATA LOADED panel (data as of / rows / last refresh).

How to rebuild it:
1. `python tools/powerbi/ai_model_spec.py tables` and `... measures` print the MCP payloads.
2. Open a copy of a styled pbix in Desktop, delete its tables, and create the 9 tables and the measures with the powerbi-modeling MCP.
3. Click **Refresh now** in Desktop, then save (see M29).
4. `python tools/powerbi/build_ai_report.py <model.pbix> <extracted v5 dir> <out.pbix>` injects the 5 PBIR pages (183 visuals).

Numbers checked with DAX against the views (as of 31 May 2026): stockout pairs 207, overstock $1,486,048, value expiring in 90 days $1,742, unmonitored stock $1,343,574; demand 7,011,115 / received 11,058,951 / closing 739,021 (ratio 1.58); 1,205 packs expiring in 90 days, 627 at risk of waste, FEFO 76.9 %; 269 excursions, 16,380 minutes, 5,384 exposed packs, 44 pharmacies; 286 pairs needing action, 209 reorder now, 35,198 packs suggested, $1,487,214 behind the actions. The closing stock (739,021) equals `ier.FactInventorySnapshot` on the same day.

### Baseline run through the live scheduler (period 2026-05)

Triggered `ai_transform` → `ai_query` → `ai_storage_metrics` with `--conf '{"period":"2026-05"}'` through the running scheduler (not `dags test`). The laptop's battery ran down during `ai_transform` and WSL was killed mid-run. After `wsl --shutdown` and a restart of the services, the scheduler picked the interrupted run up and finished it under the same `etl_batch_id`. DuckDB opened cleanly afterwards.

| DAG | run_id | state | `meta.dag_run_log` duration |
|---|---|---|---|
| ai_transform | baseline_ai_transform_20261216T013645 | SUCCESS, 25/25 tests | 662 s, including the outage (≈86 s when run without interruption) |
| ai_query | baseline_ai_query_20261216T020111 | SUCCESS | 31 s |
| ai_storage_metrics | baseline_ai_storage_metrics_20261216T020111 | SUCCESS | 8 s |

`meta.test_result_log` for mart `ai`: 48 PASS, 10 INFO (fan-out reports), 0 FAIL. Median ms in this run (naive / drill-across / agg): q1 74.0 / 24.7 / 5.8, q2 20.0 / 16.9 / 4.7, q3 113.6 / 7.6 / 4.2, q4 35.5 / 7.7 / 2.6, q5 8.5 / 5.5 / 3.9. Partition test: table 7.1 ms vs Parquet 40.6 ms.

All 16 Grafana panel queries of `ai_observability.json` run as `bi_reader` and return rows. The exception is "SLA checks", which is empty because only `ai_master.check_sla` writes `meta.sla_log`, and `ai_master` has not run yet (Phase 4).

### Phase 4 rehearsal, first attempt (2026-12-16): interrupted by the machine

Before the rehearsal: fresh backups `/mnt/c/IDA-data/backups/sdi_mart_pre_rehearsal_20261216_0212.duckdb` and `ida_staging_pre_rehearsal_20261216_0212.dump`, plus a census (`scripts/ai_census.py snap`) of every table in every mart.

`ai_master` for 2026-06 (`demand_spike`, `shipment_delay`, `bad_rows` 5, `simulate_transient_failure`) started at 02:15. The deliberate retry worked as designed: `validate_conf` try 1 UP_FOR_RETRY, then try 2 SUCCESS, both in `meta.task_event_log`. The run never finished, for environmental reasons:

| | Problem | Fix |
|---|---|---|
| M30 | The laptop went to sleep on idle (02:08 and 02:36) during the run. Each sleep killed the WSL session holding the Airflow services and the file watcher, and afterwards WSL answered every new session with `Wsl/Service/E_UNEXPECTED` until `wsl --shutdown`. | Hold a "system required" execution state for the whole rehearsal (`SetThreadExecutionState`). It changes no power settings and is released when the process stops. In PowerShell 5.1 the flag must be cast `[uint32]2147483713`: the literal `0x80000041` is a negative Int32, so the call fails silently, which happened in the first attempt. |
| M31 | The crash killed `run_ai_generate` try 1 *after* it had written the 2026-06 files. Try 2 regenerated them, so `01_master_data__gen_2026-06.csv` was ingested twice (02:17 and 02:27). A retried generator task re-emits its period. | `run_ai_generate` now has `retries=0`: a failed generation needs a person, not a silent second load. The deliberate retry moved to `validate_conf`, which is safe to repeat. The half-loaded state was undone by restoring the 02:12 backups; the census then matched the baseline on every table (0 differences). |
| M32 | Even without sleep, WSL crashed again (`E_UNEXPECTED`) with a load average of about 30. This machine has 8 GB of RAM (about 1 GB free, 2.4 GB compressed) and a 3.8 GB WSL VM. Airflow's LocalExecutor allows 32 parallel tasks, and the catch-up after the crash started several ingests and transforms at once. | Run the rehearsal with `AIRFLOW__CORE__PARALLELISM=4`, set when starting the services (not in the repo config), with other applications closed. |

### Phase 4 rehearsal, second attempt (2026-12-16, from 14:17)

Restarted from the restored baseline, with the charger in, parallelism 4 and the keep-awake working. The deliberate retry worked again (`validate_conf` try 1 UP_FOR_RETRY, try 2 SUCCESS); `run_ai_generate` took 55 s; `wait_sdi` passed.

| | Problem | Fix |
|---|---|---|
| M33 | `wait_ier` never passed: all three `ier_transform` runs failed `reconcile_rows_mfg` / `reconcile_rows_warehouse` (`clean=12 in_fact=0`, `clean=3742 in_fact=0`). Each IER file the watcher ingests emits its own `IER_ODS_ASSET` event, so 03, then 02 and 04 started three `ier_transform` runs within 45 s. The `duckdb_writer` pool stops them writing at the same moment, but not from interleaving between tasks. All runs share the `stg._ier_recon` / `stg._clean_*` work tables and re-stamp `stg._batch`, so the rows reached the facts tagged with another run's `etl_batch_id`, and each run's tests counted the wrong batch. Parallelism 4 made the interleaving likely: the runs queued behind each other task by task. | `max_active_runs=1` on `sdi_transform`, `ier_transform` and `eet_transform`. Asset events that arrive while a run is active now queue, and the next run starts after it finishes. All three use the same `stg.*` pattern. To recover this rehearsal, one manual `ier_transform` run (`manual_ier_recover_2026-06`): the 2026-06 rows were already in ODS and the facts, so it found 0 new rows, passed its tests and republished `mart_ier`. The 2026-07 run tests the fix end to end. |
| M34 | `wait_eet` never passed: the 2026-06 stream was ingested and its `_DONE_` marker archived, but `eet_transform` never started. Two M4 bugs, hidden because every earlier `eet_transform` run was triggered by hand. (1) `schedule=[EET_ODS_ASSET, EET_STREAM_ASSET]` means *both* Assets in Airflow, while the docstring says *either*; the ODS Asset only comes from the paused `eet_ingest_iot`, so stream events queued forever. (2) `maybe_emit_asset` returned normally when no marker was found, and a task with `outlets` that succeeds records an Asset event, so `eet_stream_complete` fired every 90 s, not once per period. | `schedule=(EET_ODS_ASSET \| EET_STREAM_ASSET)`; `maybe_emit_asset` raises `AirflowSkipException` when there is no marker (a skipped task emits no event). The 24 stale queue rows were cleared from the Airflow metadata DB. The scheduler re-parsed the DAG and started `eet_transform` itself; the manual `manual_eet_recover_2026-06` queued behind it (`max_active_runs=1`). |
| M35 | `ai_query` failed `verify_variants_match`: drill-across and agg disagreed for q1 and q5 (drill-across had 63 medicine rows for 2026-06, the aggregate none). `ai."FactMedicineMonth360"` held no 2026-06 rows while `ai."FactInventoryPosition360"` ran to 2026-06-30. `ai_41_fact_medicine_month_360.sql` rolls up `ai."FactInventoryPosition360"`, but that table is created by `ai_60_decision_rules.sql`, which ran *after* ai_41 in `ai_transform`. ai_41 therefore always summarised the previous run's table. In the Phase 3 baseline both runs had the same window, so the lag was invisible. | `fact_month_360` now runs right after `decision_rules` (nothing in between reads the month fact). One corrected `ai_transform` run (`manual_ait_recover_2026-06`, conf period 2026-06) rebuilt the month fact, and the retries of `run_ai_query` re-ran `ai_query` against it. |

After these recoveries `ai_master` for 2026-06 finished SUCCESS (18:24, after the laptop slept from 15:17 to 18:18 with the charger unplugged and the lid closed, which keep-awake cannot prevent). The census then showed the M33 race had also hit SDI: `sdi.FactHospitalDemand` batch `sdi_20261216T141947` held 2,268 rows for 756 source rows. Three `sdi_transform` runs started within a minute (01, 06, 05 ingests) and each inserted the same new demand rows. The 2026-06 numbers were therefore wrong (days of cover 388 → 47, suggested reorder 35,198 → 119,472, both from tripled demand). The `max_active_runs=1` fix from M33 already covers `sdi_transform`. Rather than patch the data, the 02:12 backups were restored again (2026-06 files moved to `/mnt/c/IDA-data/backups/failed_rehearsal2_2026-06/`) so that the rehearsal runs end to end without manual help, with all four fixes (M31, M33, M34, M35) in place.
