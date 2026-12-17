# Milestone 5 — All-Integrated (AI) Enterprise Fact Constellation

**Pharma cold chain: unifying SDI, IER and EET into one answer layer.**

Zainab Irfan Ansari (29091) · Sumaiya Batool (29295) · Ammar Khan (29296)

AI is the fourth phase on the shared SDI / IER / EET foundation. It adds **one**
dimension (`DimMedicineDurable`), **three** integrated facts
(`FactInventoryPosition360`, `FactMedicineMonth360`, `FactBatchLifecycle`) and
**one** factless bridge (`BridgeRecallImpact`), and it **copies no existing
fact row** — the ten earlier facts stay in their own marts and are reached
through views in schema `ai`. A master DAG (`ai_master`) drives the whole
refresh end to end: a seven-thread generator, three period-aware sensors on
SDI/IER/EET, the transform, the query and storage layers, and an SLA check that
writes to `meta.sla_log`. The constellation is published to Postgres `mart_ai`
for a 5-page Power BI report (`bi/powerbi/ai_360.pbix`) and a new Grafana
**AI observability** dashboard. All numbers below come from the pipeline itself
(`meta.*` tables and `scripts/ai_census.py`), not from estimates.

> **Rehearsal status.** Numbers marked **[rehearsal pending]** are filled in
> after the clean end-to-end run of 2026-06 (deliberate retry) and 2026-07
> (SLA breach rehearsal) completes. The two earlier attempts on 2026-12-16 both
> stopped on environmental and concurrency defects (M30-M35), all of which are
> now fixed in code; neither has had a verified rehearsal run. See
> `docs/milestone5_progress.md` for the full build log.

## 1. Data-engineering dashboard — AI observability (Grafana `ai_observability`)

Refreshes every 30 s. One place to see what every M5 DAG is doing without
opening Airflow. 16 panels, grouped so a single screen answers "is the
constellation refresh healthy right now?":

- **Run timeline:** each `ai_master`, `ai_transform`, `ai_query` and
  `ai_storage_metrics` run as a colored bar (green SUCCESS, red FAILED, amber
  UP_FOR_RETRY), read from `meta.dag_run_log` + `meta.task_event_log`.
- **Retries:** `meta.task_event_log` grouped by `(dag_id, task_id, state)`.
  Every `simulate_transient_failure` rehearsal writes an `UP_FOR_RETRY` on
  `validate_conf` followed by a `SUCCESS` on try 2 — the retry panel shows both.
- **SLA checks:** `meta.sla_log` by scope (`dag`, `task`, `freshness`) with the
  `breached` boolean. Both mechanisms write here: the Airflow 3.3.2
  `DeadlineAlert` on `ai_master` (through the triggerer) and `ai_master.check_sla`
  (reads `config/ai_sla.yaml`).
- **Freshness:** age of each source's newest row, measured from the END of the
  requested period, not from the wall clock. The simulated calendar ends in 2026
  while the clock does not, and `wall_clock` would otherwise breach every
  threshold on every run.
- **Test outcomes:** the 48 tests in `meta.test_result_log` per mart
  (`sdi`, `ier`, `eet`, `ai`), with the 16 AI tests broken out: AI-T1–T16 cover
  PK uniqueness, drill-across non-duplication (AI-T7), spine density (AI-T9),
  exactly-one-`ActionFlag` (AI-T10), `AvailableForDecision ≤ Available` (AI-T11),
  mart_ai parity (AI-T12) and the SDI / IER / EET regression (AI-T13).
- **Parity:** `mart_ai` vs `ai` row counts per published table (AI-T12).

**Baseline run (period 2026-05, pre-rehearsal, `meta.pipeline_run`).**

| DAG | etl_batch_id | Status | Wall-clock |
|---|---|---|---|
| `ai_transform` | `baseline_ai_transform_20261216T013645` | SUCCESS, 25/25 tests | 662 s (86 s without the WSL outage) |
| `ai_query` | `baseline_ai_query_20261216T020111` | SUCCESS | 31 s |
| `ai_storage_metrics` | `baseline_ai_storage_metrics_20261216T020111` | SUCCESS | 8 s |

`meta.test_result_log` for mart `ai`: **48 PASS, 10 INFO** (fan-out reports),
**0 FAIL**. All 16 Grafana panel queries return rows as `bi_reader`. The one
empty panel at that point was "SLA checks": `ai_master.check_sla` is the only
task that writes `meta.sla_log`, and `ai_master` had not yet run — that is the
rehearsal's job.

**Rehearsal.** Two runs, both triggered through `ai_master`:

| Run | `period` | Switches | Expected | Actual |
|---|---|---|---|---|
| R1 | 2026-06 | `simulate_transient_failure=true`, `bad_rows=5`, `scenarios=[demand_spike, shipment_delay]` | one UP_FOR_RETRY on `validate_conf`, then SUCCESS; three sensors pass; `ai_transform` runs once; 48 tests PASS | **[rehearsal pending]** |
| R2 | 2026-07 | `sla_breach_rehearsal=true`, `excursions=4` | `config/ai_sla.yaml`'s `rehearsal_breach` fires once; `meta.sla_log` has a `breached=true` row for the configured target | **[rehearsal pending]** |

## 2. Business dashboards — AI 360 Power BI (`bi/powerbi/ai_360.pbix`)

Five pages over `mart_ai.v_ai_*` views, each read-only through `bi_reader`.
Pages are tied to the four pillars of the integrated decision rule
(`config/ai_thresholds.yaml`): stockout, overstock, expiry waste, cold-chain
quarantine — plus the recall bridge.

- **Overview** reads `v_ai_overview_kpi` (one row): pairs tracked, medicines
  tracked, warehouses tracked, in-stock %, stock value at cost, near-expiry 90-day
  value, quarantine candidate value, unmonitored-zone value, suggested reorder
  packs, expiry waste risk packs, average days of cover. Acts as the landing
  screen; every other page is a drill from here.
- **Action List** reads `v_ai_action_list` (one row per `(medicine, warehouse)`
  at the latest day, sorted by `ActionPriority`). One answer per row: `Reorder
  now` / `Expedite` / `Transfer` / `Push sales / redistribute` / `Reduce orders`
  / `Quarantine & investigate` / `OK`, with the reason in plain words.
- **Supply vs Demand** reads `v_ai_supply_demand` (monthly, with national
  roll-ups). Carries the **coherence indicator** `SupplyDemandRatio` vs
  `OutflowDemandRatio` — two measures of the same thing that disagree, published
  side by side because Phase 0 measured `corr(warehouse outflow, sales +
  hospital)` = 0.004. OTIF %, service level %, forecast accuracy % are all on
  this page.
- **Expiry & FEFO** reads `v_ai_expiry_risk`: near-expiry ladder
  (Expired / 0-30 / 31-60 / 61-90 / >90), expected demand over each horizon, the
  `Waste*RiskPacks` columns (max of 0, near-expiry minus demand that can absorb
  it), FEFO violation %, and `waste_verdict` (At risk / Will sell).
- **Cold Chain & Recall** reads `v_ai_coldchain_impact` and `v_ai_recall_exposure`.
  The second view is unique to the constellation: an excursion in EET, a batch
  in IER and a pharmacy sale in SDI, joined through `ProductionBatchID` (the M5
  conformance fix that put the batch id on the sales fact). Hospitals cannot
  appear here (06 carries no batch); the page says so.

Illustrative numbers (period 2026-05 baseline):

- `FactInventoryPosition360` ≈ **160,000** rows (≈ 63 active medicines ×
  6 warehouses × 1,250 days in the window), ~11,700 rows per AI refresh month.
- `FactMedicineMonth360`: ~18,000 rows at baseline.
- `FactBatchLifecycle`: 601 batches, 100 % with manufactured / released /
  expiry; 596 shipped; 580 received; 80 with at least one excursion.
- `BridgeRecallImpact`: 20k–60k pharmacy-lot-day pairs driven by the 80
  excursed batches; exact count **[rehearsal pending]**.

**Query layer, three variants per question** (`meta.query_log`, mart `ai`):

| Question | Naive (ms) | Drill-across (ms) | Agg (ms) | Rows | Match |
|---|---|---|---|---|---|
| q1 supply vs demand | 74.0 | 24.7 | 5.8 | – | ✔ |
| q2 stock position | 20.0 | 16.9 | 4.7 | – | ✔ |
| q3 cold-chain impact | 113.6 | 7.6 | 4.2 | – | ✔ |
| q4 expiry vs velocity | 35.5 | 7.7 | 2.6 | – | ✔ |
| q5 OTIF roll-up | 8.5 | 5.5 | 3.9 | – | ✔ |

The three variants are the point: naive is a direct transaction-level join
(demonstrates the fan-out trap on purpose), drill-across reduces every source
fact to the shared grain in its own CTE first, and agg reads the pre-built
`ai.agg_*` tables. Every variant returns identical results (`AI-T14`).

**Storage** (`meta.storage_snapshot`, latest census):

| Layer | Object | Rows | MB |
|---|---|---|---|
| mart | `FactInventoryPosition360` | ~160,000 | **[rehearsal pending]** |
| mart | `FactMedicineMonth360` | ~18,000 | **[rehearsal pending]** |
| mart | `FactBatchLifecycle` / `BridgeRecallImpact` | 601 / ~40k | **[rehearsal pending]** |
| mart | 5 aggregates (`agg_*`) | ~5–10k each | **[rehearsal pending]** |
| parquet | `fact_inventory_position_360` (monthly) | – | **[rehearsal pending]** |

On WSL / DrvFS, M3 measured Parquet **3.6× slower** than the DuckDB table for
a one-month partition scan — reported honestly in the Grafana storage panel and
in `meta.query_log` with `storage='parquet'`, not hidden as an artifact.

## 3. AI DWH / BI implementation — problems and solutions

Six real defects were found in the rehearsal and all are fixed in code. M30 is
environmental; M31–M35 change shared DAGs and are documented at length in
`docs/milestone5_progress.md`.

| # | Problem | Cause | Solution |
|---|---|---|---|
| M30 | WSL died twice (`Wsl/Service/E_UNEXPECTED`) during the first rehearsal; laptop went to sleep on idle. | Sleep killed the WSL session holding the Airflow services and the file watcher, and afterwards every new WSL session failed until `wsl --shutdown`. | Hold a Windows "system required" execution state for the whole rehearsal (`SetThreadExecutionState`). The PowerShell 5.1 call needs `[uint32]2147483713` — the literal `0x80000041` is a negative Int32 and fails silently. |
| M31 | 2026-06 was ingested **twice** after a WSL crash (`01_master_data__gen_2026-06.csv` at 02:17 and 02:27). | `run_ai_generate` retried after the crash, but try 1 had already written its files; try 2 regenerated them and the watcher ingested them again. | `retries=0` on `run_ai_generate`. The generator is not idempotent; a failed generation needs a person, not a silent second load. The deliberate retry was moved to `validate_conf`, which is safe to repeat. |
| M32 | WSL crashed again with a load average of ~30. | Airflow's LocalExecutor allows 32 parallel tasks, and the catch-up after the first crash started several ingests and transforms at once. The machine has 8 GB of RAM and a 3.8 GB WSL VM. | Run the rehearsal with `AIRFLOW__CORE__PARALLELISM=4`, with other applications closed. Documented in `README.md` and in HANDOFF.md. |
| M33 | `wait_ier` never passed: three overlapping `ier_transform` runs (03, then 02 and 04 within 45 s) each inserted the same new rows, so facts carried the wrong `etl_batch_id` and the reconciliation tests failed. The same race hit SDI: 2,268 fact rows for 756 source rows (tripled demand → days of cover 388 → 47, suggested reorder 35,198 → 119,472). | Each ingested file emits its own `IER_ODS_ASSET` event, so three files started three `ier_transform` runs within one minute. The `duckdb_writer` pool stops them writing at the same **moment**, but not from interleaving between tasks. All runs share the `stg._ier_recon` / `stg._clean_*` work tables and re-stamp `stg._batch`. | `max_active_runs=1` on `sdi_transform`, `ier_transform` and `eet_transform`. Asset events that arrive while a run is active now queue, and the next run starts after the current one finishes. All three use the same `stg.*` pattern. |
| M34 | `wait_eet` never passed: the 2026-06 stream was ingested, its `_DONE_` marker archived, but `eet_transform` never started. In an earlier run, `eet_stream_complete` fired every 90 s instead of once per period. | Two M4 bugs, hidden because every earlier `eet_transform` was triggered by hand. (1) `schedule=[EET_ODS_ASSET, EET_STREAM_ASSET]` means **both** Assets in Airflow, while the docstring said **either**. The ODS Asset comes only from `eet_ingest_iot`, which is paused in M5. (2) `maybe_emit_asset` returned normally when no marker was found, and a task with `outlets` that succeeds records an Asset event. | `schedule=(EET_ODS_ASSET \| EET_STREAM_ASSET)`. `maybe_emit_asset` now raises `AirflowSkipException` when there is no marker (a skipped task emits no event). The 24 stale queue rows were cleared from the Airflow metadata DB; the scheduler re-parsed and ran `eet_transform` itself. |
| M35 | `ai_query` failed `verify_variants_match`: drill-across and agg disagreed for q1 and q5. `ai."FactMedicineMonth360"` held no 2026-06 rows while `ai."FactInventoryPosition360"` ran to 2026-06-30. | `ai_41_fact_medicine_month_360.sql` rolls up `ai."FactInventoryPosition360"`, which is created by `ai_60_decision_rules.sql`. In `ai_transform`, `fact_month_360` ran **before** `decision_rules`, so it always summarised the previous run's table. In the Phase 3 baseline both runs had the same window, so the lag was invisible. | `fact_month_360` now runs **after** `decision_rules` — nothing between them reads the month fact. One corrected `ai_transform` run rebuilt the month fact and `ai_query` was re-run against it. |

Other work, before the rehearsal:
- **F1–F6 conformance fixes** (`docs/ai_design.md` section 3): sales fact gained
  `SourceWarehouseID` / `WarehouseLotID` / `ProductionBatchID` (degenerate);
  `FactExcursion` gained `WarehouseKey`; `DimLocation` and `DimDate` extended
  (insert-only); the constellation FK test runs on every `ai_transform`.
- **D4 `DimMedicineDurable`**: 63 `MedicineID`s became 73 SCD2 `MedicineKey`s,
  and facts in all three marts legitimately point at non-current versions
  (SDI 50,355 rows, IER 10,272, EET 7,930). Every integrated fact carries both
  keys: `DurableMedicineKey` for cross-mart compare and `MedicineKey` for
  point-in-time attributes, via `ai."BridgeMedicineVersion"`.
- **Thresholds in one file.** `config/ai_thresholds.yaml` carries every number;
  `sql/ai/*.sql` reads the measured + configured values from
  `stg._ai_thresholds`, and the 16-column `ai.thresholds_in_force` table
  records exactly which numbers each run used — so the dashboards and the
  report can quote them.

## 4. Problem-solving approach

1. **Discover before designing.** Phase 0 queried every live mart and the
   Airflow metadata DB: SCD2 non-current pointers measured (above), 06 hospital
   demand's monthly / warehouse-free grain confirmed, 05's `SourceWarehouseID`
   on 100 % of rows, `corr(outflow, demand)` = 0.004. Decisions in the design
   workbook are tied to those measurements.
2. **Excel first.** `Milestone.5.AI.DWH.Excel.xlsx` is the source of truth; if
   the workbook and a doc disagree, the workbook wins. It was filled before any
   SQL, and regenerated from `tools/build_ai_dwh_excel.py` so it cannot drift.
3. **Reuse, don't copy.** Facts 1–10 stay in `sdi`, `ier`, `eet`. `ai_10` makes
   them reachable from one schema through views that attach `DurableMedicineKey`
   / `WarehouseKey`, so a drill-across query never repeats that plumbing.
4. **Drill across, never a direct join.** Every integrated fact starts from a
   dense `Spine360` (day × active durable medicine × warehouse). Each source is
   reduced to the shared grain in its own CTE first, then `LEFT JOIN`ed onto
   the spine with every measure coalesced to 0 — the naive variant exists as
   the q1–q5 "naive" benchmark to show the fan-out trap on purpose.
5. **One `ActionFlag` per medicine × warehouse × day, by configured priority.**
   `sql/ai/ai_60_decision_rules.sql` implements the first-match CASE in the
   order `config/ai_thresholds.yaml` declares. Test AI-T10 enforces exactly one
   flag per row.
6. **Make every layer observable.** `ai_master` writes
   `meta.task_event_log` / `meta.dag_run_log` / `meta.sla_log`, and the Grafana
   dashboard reads only those tables. A retry, a breach or a test failure shows
   up as a number, not a silence.
7. **Rehearsals from a provable baseline.** `scripts/ai_census.py` snapshots
   every DuckDB and Postgres table + every landing / archive folder; the paired
   `diff` subcommand proves two snapshots are identical.
   `scripts/ai_reset_to_baseline.sh` restores the pre-rehearsal backup pair,
   moves (not deletes) period-after-baseline files aside, and verifies with the
   census — exit 0 only on **0 differences**.

## 5. Key assumptions

| # | Assumption |
|---|---|
| A1 | Integration grain = durable medicine × warehouse × day. Four of the five domains carry a warehouse natively (M5 fix F1 put it on 05's sales); 06 is allocated by each warehouse's share of pharmacy sales in the same month (fallback: equal across stocking warehouses; last resort: `WarehouseKey = -1`). Allocated daily values sum back exactly to 06's monthly totals — test AI-T6 enforces this. |
| A2 | "Active" medicine = at least one touch (manufacture, shipment, storage or sale) in the trailing 365 days. Without this filter, the spine would carry medicines discontinued years ago on every day. |
| A3 | `DaysOfCover` is NULL, not infinity, when there is no demand — a medicine nobody is asking for is a different question, and the ActionFlag handles it on a separate branch. |
| A4 | `IsStockoutFlag` = 1 only when `AvailableForDecision ≤ 0` **and** `TotalDemandPacks > 0` on the day. Zero stock with zero demand is quiet, not a stockout. |
| A5 | Replenishment: `ReorderPoint = AvgDailyDemand30 × LeadTimeDays + z × σ(demand, 90d) × √LeadTime`, z = 1.645 (95 % service level). Lead time is the measured median from `ier.FactShipmentLine.ActualLeadTimeDays`, clamped into `[1, 60]` by the configured floor and ceiling. |
| A6 | `AvailableForDecision = max(OnHandPacks − QuarantinePacks − ColdChainFlaggedPacks − ExpiredNowPacks, 0)`. Publishing on-hand instead would promise stock QA has frozen or that the cold chain has flagged. |
| A7 | A **recall** follows excursions at Major or Critical only, and only sales on or after the episode start. Sales of the same batch BEFORE the episode are counted separately as `PriorSalePacks` on the recall summary — a recall investigation wants both numbers and must not confuse them. |
| A8 | Hospitals cannot appear in `BridgeRecallImpact` (06 carries no batch, lot or shipment). The Cold-chain page shows pharmacy-level exposure from the bridge and warehouse-level exposure for hospitals, and says so on the page. |
| A9 | The simulated calendar ends in 2026. The SLA `freshness` check is measured from the **end of the requested period**, not from wall-clock — otherwise every threshold would breach on every run. |

**End of M5.** The platform now unifies four marts around one dense 360 fact,
one monthly roll-up, one accumulating snapshot and one factless bridge, with
one `ActionFlag` driving the operational decision. Every threshold is in one
file; every integration decision is in `docs/ai_design.md` with evidence from
Phase 0; every rehearsal is reproducible against a provable baseline.
