# Milestone 3 (IER): progress log, verification on a second laptop

The IER build itself (design workbook, generator, `ier_*` DAGs, `sql/ier/`, Grafana,
reset script, deliverables) arrived in commit `381b9dc` ("Milestone 3 - not completed").
This log covers **4 Dec 2026**: verifying that commit on a second machine (WSL2 Ubuntu,
`~/airflow-venv`, Airflow 3.4.0, Postgres 18, data under `/mnt/c/IDA-data`), and the
problems found and fixed while doing it. All timings are from `airflow dags test` runs:
one process per DAG, because the WSL VM has 3.8 GB RAM.

## 1. Setup

| Step | Result |
|---|---|
| Backup before touching anything | `sdi_mart_before_ier_20261203_192111.duckdb` and `pg_meta_mart_before_ier_20261204_175925.dump` in `C:\IDA-data\backups` |
| Migrations 08–11 | 08, 09, 11 OK. **10 fails** if run before the first publish (`mart_ier.agg_wh_med_day does not exist`). Harmless: `publish_mart` re-runs it after creating the tables (problem P29) |
| Pool `duckdb_writer` (1 slot) | created |
| DAG import | all 10 DAGs load, 0 import errors |
| SDI regression on the pulled code | `sdi_transform` 96 s, **19/19 tests pass**, FactPharmacySales 527,778 · FactHospitalDemand 28,728 · DimMedicine 68 (unchanged) |

## 2. Baseline load

| DAG | Duration | Result |
|---|---|---|
| `ier_ingest` | 92 s | 561 / 999 / 112,184 rows into `ods.manufacturing` / `manufacturer_delivery` / `warehouse` |
| `ier_transform` (1st) | 288 s | 24/25: **`sdi_regression_19_tests` FAILED**, drift `DimDate (2558 vs 1462)`, `DimLocation (23 vs 19)` (problem P30) |
| `sdi_transform` (republish) | 70 s | 19/19; `mart.DimDate` 2,558, `mart.DimLocation` 23 |
| `ier_transform` (2nd) | 113 s | **25/25** |
| `ier_query` | 44 s | base == agg for all 4 widgets; agg 1.7×–276× faster; Parquet 3.6× slower than the DuckDB table (WSL/DrvFS, reported honestly) |
| `ier_storage_metrics` | 27 s | 42 census rows (`mart='ier'`) |

Postgres was restarted by WSL once during the SDI republish (kernel RCU stalls, CPU
starvation). It recovered from its WAL; no data was lost and the run went through.

## 3. Problems found and fixed

| # | Problem (how it showed up) | Cause | Fix |
|---|---|---|---|
| P27 | 2026-02 rehearsal: `ods.rejected_rows` 3 → 6 and DQ rule counts B1/D1/W3 doubled, with **no new bad rows** | `ier_10_validate.sql` treats "not yet in the fact" as new. A rejected row never reaches the fact, so it was rejected and counted again on **every** later run | `new_rows` in all three blocks also excludes rows already in `ods.rejected_rows`, matched on **natural key + the ingest batch that loaded the row** (`raw_row->>'etl_batch_id'`). The key alone is not enough: B1/D1 bad rows have an empty key, and matching `''` would silently drop every future empty-key row instead of rejecting it |
| P28 | `ier_generate` for 2026-02 crashed: `ValueError: month must be in 1..12, not 13` | The generator reads its carry-forward state from the append-only ODS, which still holds 2026-01's deliberately bad row (`SnapshotDate = '2026-13-45'`, rule W3). The regex `^\d{4}-\d{2}-\d{2}$` accepted it and it won `max(SnapshotDate)`. A bad row copying a real lot id would also have been carried forward as an "open lot" | `generator/ier_generate.py`: state (last date, open lots, pending lines, batch expiry) is built only from rows that **passed validation**: `pg_input_is_valid(..., 'date')` and not in `ods.rejected_rows` (same key + batch match). ID sequences still read every row, so new ids never collide with rejected ones. `tools/verify_ier_generate.py` did not catch it because it starts from the CSVs, not the ODS |
| P29 | `10_bi_views_ier.sql` errors in the one-time setup loop | The views reference `mart_ier` tables that only exist after the first publish | No code change; `publish_mart` re-applies it. README order to be updated |
| P30 | First-ever baseline fails test 25 (`sdi_regression_19_tests`) | `ier_20`/`ier_21` extend the **conformed** `sdi.DimDate` (to 2029, for expiry dates) and `sdi.DimLocation` (4 warehouse cities) in DuckDB; Postgres `mart` only gets the new members at the next SDI publish | Run `sdi_transform` once after the first IER baseline (idempotent, allowed), then `ier_transform` again. Only happens once per environment: the 2026-01/02 refreshes add no new dates (expiry stays ≤ 2029) or cities, and the reset script does not undo the extensions |
| P31 | `ier_query` failed on refresh 2026-01: `base and agg variants disagree` for i1 | `avg_days_of_cover` 397.73 vs 397.72. The base query averages depletion with a self-join, the aggregate with a window function; the different float summation order moved one value across a `.xx5` rounding boundary. `verify_variants_match` compared floats exactly | `query/ier_query_runner.py`: `_rows_match()` compares keys, counts and DECIMAL money exactly, and Python floats with a 0.011 tolerance. Would have failed at random during the live demo |
| P32 | Grafana: 2 IER panels error for the read-only user (`permission denied for schema ods`) | "Rows in the IER ODS" and "Rejected rows by source and rule" query `ods.*`, which `bi_reader` deliberately cannot read (`00_bi_access.sql`) | `tools/build_ier_grafana.py`: the first reads `sum(rows_loaded)` of successful IER loads from `meta.batch_log` (the ODS is append-only, so equal), the second reads `meta.dq_log`. Dashboards regenerated; only those 2 JSON files changed |
| P33 | `scripts/ier_reset_to_baseline.sh` left the generated files in `C:\IDA-data\archive` and would have failed at step 3 | Paths hard-coded to `~/pipeline/landing`, `~/pipeline/archive` and `~/ida-project/.venv` | Uses `LANDING_DIR` / `ARCHIVE_DIR` (set by `scripts/airflow_env.sh`) with the old defaults, and falls back to the active `python3` when the venv path does not exist |
| P34 | Power BI / Grafana cannot reach Postgres from Windows (`localhost:5432` refused) | Postgres in WSL listens on `127.0.0.1` only. (a) The Windows→WSL localhost relay was down (Docker Desktop's distro is now the default). (b) Later the same error came back because **WSL stopped the idle Ubuntu VM** once no terminal was open, taking Postgres with it | (a) `wsl --shutdown`, reopen Ubuntu. (b) Keep an Ubuntu terminal open (or any `wsl -d Ubuntu` process) while Power BI / Grafana refresh. Then Power BI needed the `bi_reader` credentials and "Encrypt connections" unticked (Postgres uses a self-signed certificate) |
| P35 | IER report: "Packs near expiry" card showed 2,761 next to "$11,267 expiring ≤ 90 days" | Measure cut at `bucket_sort <= 3` (≤ 60 days) while the value card and the build guide use ≤ 90 days | `bucket_sort <= 4`: 4,085 packs, 9 lots, same as `mart_ier.v_ier_kpi_latest.packs_le_90d` |

## 4. Rehearsal (clean: reset → baseline → 2026-01 → 2026-02), with fixes P27, P28, P31, P33

Reset script: dry run prints the plan and changes nothing; `--confirm --reseed` took 6 s,
removed only IER objects, `PHASE 1 UNTOUCHED: FactPharmacySales=527778 FactHospitalDemand=28728`.

| Metric | Baseline | After 2026-01 | After 2026-02 |
|---|---|---|---|
| Snapshot as of | 2025-12-31 | 2026-01-31 | 2026-02-28 |
| ODS rows (02 / 03 / 04) | 561 / 999 / 112,184 | 586 / 1,042 / 116,444 | 603 / 1,073 / 120,306 |
| Rows generated (+bad) | – | 24+1 / 42+1 / 4,259+1 | 16+1 / 30+1 / 3,861+1 |
| Rejected (cumulative, IER) | 0 | 3 (B1, D1, W3) | 6 (B1, D1, W3 ×2: one per refresh) |
| FactManufacturingBatch | 561 | 585 | 601 |
| FactShipmentLine | 999 | 1,041 | 1,071 |
| FactInventoryReceipt | 964 | 1,006 | 1,041 |
| FactInventorySnapshot | 112,184 | 116,443 | 120,304 |
| Dense agg rows (pairs) | 195,722 (335) | 208,143 (338) | – |
| On-hand packs (latest) | 683,906 | 756,726 | 828,815 |
| Value at cost (latest) | $1,408,726.29 | $1,598,149.53 | $1,780,971.94 |
| Pairs: stockout / at risk / overstock / healthy | 1 / 4 / 38 / 40 (of 120) | 1 / 2 / 46 / 36 (of 121) | 2 / 1 / 49 / 32 (of 104) |
| Value expiring ≤ 90 days | $11,267.48 (4,085 packs) | $6,646.18 (2,009) | $7,617.63 (1,509) |
| FEFO: WMS flag % / computed % | 96.43 / 50.03 | 96.42 / 50.13 | 96.42 / 50.46 |
| Applicable lot-days / all lot-days | 28,416 / 112,184 | 29,334 / 116,443 | 30,633 / 120,304 |
| Supply: batches / shipment lines / on-time % | 561 / 999 / 94.59 | 585 / 1,041 / 94.24 | 601 / 1,071 / 94.12 |
| IER tests | 25/25 | 25/25 | 25/25 |
| SDI (`mart` sales / demand / NetSales) | 527,778 / 28,728 / 6,293,450.01 | same | same |
| Storage: mart_ier MB / ODS MB / Parquet MB | 60.76 / 104.00 / 3.84 | 63.89 / 104.56 / 3.98 | 65.40 / 105.16 / 4.12 |
| i1 stock cover: base ms → agg ms | 2,129 → 8.9 | 1,916 → 9.3 | 1,929 → 11.7 |
| DAG durations: generate / ingest / transform / query / storage (s) | – / 97 / 88 / 37 / 17 | 19 / 16 / 100 / 32 / 20 | 20 / 18 / 59 / 33 / 18 |

The generator is deterministic (seed = YYYYMM), so the demo will reproduce these numbers.
After the rehearsal the reset was run again and the baseline reloaded: same baseline
numbers, 25/25, landing empty, SDI unchanged.

## 5. Power BI (IER report)

Built from the SDI v5 report shell (sidebar, nav, header, KPI cards with hover state,
story panel) so both business reports look the same. Model built with the Power BI
Modeling MCP: 7 import tables (`mart_ier.v_ier_*`, `PgServer` parameter), 55 measures,
`expiry_bucket` sorted by `bucket_sort`. Pages: Stock Health, Expiry Risk, FEFO
Compliance, Replenishment; each has Snapshot-as-of, rows-loaded and last-refresh cards.
Generator: `tools/powerbi/build_ier_report.py` + `ier_model_spec.py` (58 measures, column
number formats in `COLUMN_FORMATS`).

Refreshed against the baseline and checked card by card with DAX against Postgres:

| Page | Card values in Power BI | Postgres (`mart_ier`) |
|---|---|---|
| Stock Health | 683,906 packs · $1,408,726 · 1 stockout · 4 at risk (38 overstock) | same |
| Expiry Risk | $11,267 ≤ 90 d · 4,085 packs · 9 lots · $1,408,726 total | same (buckets: 0 / 2,061 / 700 / 1,324 / 679,821 packs) |
| FEFO | 96.43 % WMS · 50.03 % computed · gap 46.40 pp · 25.3 % lot-days with a choice | same |
| Replenishment | 561 batches · 9,716,741 packs shipped · 94.6 % on time (945 / 999) · 2.4 d lead time | same |

Polish done after the first refresh: exact card values instead of "684K" / "$1M" (the
demo compares them with Postgres), whole-number formats in the tables, shorter footer
texts that fit the sidebar, and the page-2 action list now shows only lots expiring
within 90 days (`Action Lots/Packs/Value` measures).
Saved as `Milestone-3-Deliverables/ier_inventory.pbix` (copy in `bi/powerbi/`).

Layout revision (same style as the SDI v5 report):
- The bottom tables are now charts: stock status per warehouse (stacked column), the
  90-day action list by medicine (stacked by bucket), FEFO WMS vs computed per
  warehouse (clustered column), and packs shipped per plant by warehouse (stacked column).
- The slicers moved into a FILTERS panel in the left sidebar. Category slicers are
  checkbox lists with "Select all", so any number of values can be picked. PERIOD
  (pages 3 and 4) is a date-range slider with from/to boxes.
- The "How to read" box in the sidebar and the brown story panel on the right were
  removed; the top chart now spans the full width.

Then refreshed to the 2026-02 data (as of 28 Feb 2026: 828,815 packs, $1,780,971.94,
2 stockouts, 1 at risk, $7,618 / 1,509 packs / 3 lots expiring ≤ 90 days, FEFO 96.42 / 50.46,
601 batches, 94.1 % on time), matching `mart_ier.v_ier_kpi_latest`.

Screenshots of the 4 pages: `Milestone-3-Deliverables/screenshots/ier_p1..p4_*.png`.

## 6. Grafana (Windows, portable 13.3.1)

| # | Problem | Cause | Fix |
|---|---|---|---|
| P36 | No dashboards in Grafana on this laptop; the log repeats `failed to walk provisioned dashboards ... /var/lib/grafana/dashboards/ida` | `provisioning/dashboards/ida.yaml` points at the Linux install path; `start_grafana.ps1` used the repo provisioning folder as-is | `scripts/start_grafana.ps1` now writes its own provisioning folder in `C:\IDA-data\grafana\provisioning` (datasource copied from the repo, dashboard provider pointing at `bi\grafana\dashboards`). All 9 dashboards (4 SDI + 5 IER) load at startup in folder "IDA Pipeline", no admin login or import script needed. The Linux yaml is unchanged |

Every panel query re-run as `bi_reader`: all return data except 3 that are empty by
design at baseline (generated refreshes, IER query errors, SDI query errors).
Open Grafana at `http://127.0.0.1:3000` (it listens on 127.0.0.1 only; `localhost` can
resolve to IPv6 first).

## 7. Still open
* Stale Airflow metadata from `dags test` (3 queued `ier_ingest`, 2 queued `sdi_ingest`,
  1 `sdi_transform` stuck "running", 13 Asset-queue entries) would start on the next
  scheduler start: clear before the demo.
* Generator: the CSV path finds 132 open lots at 2025-12-31, the ODS path 133. Small,
  not investigated.
