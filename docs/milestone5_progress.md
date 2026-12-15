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
