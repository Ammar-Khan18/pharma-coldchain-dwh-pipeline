# Pharma Cold-Chain Data Warehouse Pipeline

**Course project : Intelligent Data Architecture, IBA University.**

## Summary

An end-to-end data pipeline for the pharmaceutical **cold chain** — the
temperature-controlled supply chain that keeps vaccines, biologics and other
sensitive drugs within safe limits from manufacturer to patient. A bootstrap
**generator** simulates new business months; a **file-watcher** picks the CSVs up
and an Airflow **ingest** DAG loads them into a PostgreSQL **ODS** (raw, all
text); a **transform** DAG validates the data against a documented rulebook and
builds a **DuckDB star schema** (the Excel-aligned SDI mart — two fact tables
`FactPharmacySales`/`FactHospitalDemand`, conformed and role-playing dimensions
`DimDate`/`DimMedicine`/`DimLocation`, SCD2 on medicine, and degenerate
dimensions); the mart is **published back to PostgreSQL** for Power BI, while
**query** and **storage-metrics** DAGs benchmark the queries and record pipeline
health, all surfaced in **Grafana**.
**Phase 2 (Inventory, Expiry & Replenishment)** adds a second mart on the same
foundations: a **fact constellation** of four facts over
`02_manufacturing_data` / `03_manufacturer_delivery_data` /
`04_warehouse_data` - a daily lot **periodic snapshot**, a receipt
**transaction**, an **accumulating snapshot** of shipment lines with four
milestones, and a manufacturing-batch transaction - joined through eight new
dimensions and the **same conformed** `DimDate` / `DimMedicine` /
`DimLocation` as Phase 1. It is built in a new DuckDB schema `ier` in the same
file, published to PostgreSQL `mart_ier`, and has its own ingest / transform /
query / storage DAGs, 25 data tests, four pre-aggregates and five Grafana
dashboards.

Phase 1 (Sales & Demand Intelligence), Phase 2 (Inventory, Expiry &
Replenishment) and Phase 3 (End-to-End Traceability — cold-chain
streaming) are all implemented and tested end-to-end.

**Phase 3 (EET) — streaming IoT + traceability** adds a third mart on the
same foundations: four facts (`FactSensorReading` transaction,
`FactThermalExposureHourly` periodic snapshot with MKT, `FactExcursion`
event, `FactLotMonitoring` factless coverage) over
`07_iot_streaming_data` plus three new conformed dims (`DimTime`,
`DimZone`, `DimDevice`, `DimVehicle`). The IER `FactShipmentLine` is
**extended via a view** (`mart_eet.v_eet_shipment_otif`), not duplicated.
A simulator paces micro-batch CSVs into `data/stream_landing/`; a 90 s
Airflow DAG (`eet_stream_ingest`) drains the folder, validates every row
in Python, COPYs to `ods.iot_readings` and logs one row (including a
heartbeat when idle) to `meta.stream_log` with throughput, latency and
dropped-count. Published to Postgres `mart_eet` for Power BI and a new
Grafana **streaming** dashboard with 5 s refresh.

## Group members

| Name | Student ID | 
| --- | --- | 
| Zainab Irfan Ansari | 29091 | 
| Sumaiya Batool| 29295 | 
| Ammar Khan | 29296 | 

---

## Architecture

```
 generator/generate.py          (WBS 2.1 — simulate a new business month)
        |  writes new CSVs
        v
   landing/  ----->  ingestion/file_watcher.py  ----->  [ DAG: sdi_ingest ]
 (drop zone)          (watchdog, polling)                 COPY CSV -> ODS
                                                               |
                                                               v
                                              PostgreSQL  ods.*   (raw, every column TEXT)
                                                               |  Airflow Asset: "ODS loaded"
                                                               v
                                                     [ DAG: sdi_transform ]
                                            validate -> dims -> facts -> tests
                                            (reads ODS via DuckDB postgres ATTACH)
                                                               |
                                                               v
                              DuckDB  sdi.*   (PascalCase star: FactPharmacySales, FactHospitalDemand,
                                            DimDate, DimMedicine, DimLocation, DimPharmacy, DimHospital)
                                                               |  serving/publish_mart.py (quoted names,
                                                               v                           drop-stale, skip seeds)
                                              PostgreSQL  mart.*  ---------------->  Power BI
                                                               |  Asset: "mart published"
                               +-------------------------------+-------------------------------+
                               v                                                               v
                     [ DAG: sdi_query ]                                        [ DAG: sdi_storage_metrics ]
          agg tables + base/agg benchmark                                        per-table storage census
          + monthly Parquet partitions (marts/partitions)                        + partition folder size
                               |                                                               |
                               +-------------------------------+-------------------------------+
                                                               v
                                              PostgreSQL  meta.*  (pipeline logs)  ----------->  Grafana
                                     batch_log / dq_log / query_log / storage_snapshot / pipeline_run / generation_log
```

**Flow in words:** generator → file-watcher / ingest → PostgreSQL ODS → DuckDB
SDI mart (star schema) → query layer → publish to PostgreSQL `mart` → Grafana /
Power BI. Each stage hands off to the next through **Airflow Assets**, so one
trigger of `sdi_ingest` (or a generator refresh) cascades through the whole chain
with no manual steps. DuckDB is the OLAP engine; PostgreSQL holds the raw ODS, the
served `mart` (so Windows/Power BI and Linux both read it), and the `meta` logs.

### Phase 2 (IER) — the same shape, a second mart

```
 generator/ier_generate.py      (simulate a new business month for 02 / 03 / 04)
        |  writes new CSVs
        v
   landing/  ----->  ingestion/file_watcher.py  ----->  [ DAG: ier_ingest ]
 (SHARED drop zone)   routes by mart_of(file)             COPY CSV -> ODS
                      (an SDI file next to an IER            02 -> ods.manufacturing
                       one is SKIPPED, never failed)         03 -> ods.manufacturer_delivery
                                                             04 -> ods.warehouse
                                                               |  Asset: "ier_ods_loaded"
                                                               v
                                                     [ DAG: ier_transform ]
                      validate (49 rules) -> extend the CONFORMED DimDate / DimLocation
                      -> 8 dimensions -> 4 facts -> FEFO second pass -> 22 tests
                      -> thresholds (config/ier_thresholds.yaml) -> 4 aggregates
                      -> Parquet partitions -> publish -> SDI regression -> all 25 tests
                                                               |
                                                               v
       DuckDB  ier.*   (FactInventorySnapshot, FactInventoryReceipt, FactShipmentLine,
                        FactManufacturingBatch, DimWarehouse, DimStorageZone, DimPlant,
                        DimCarrier, DimBatch, 3 junk dims, + the 3 conformed copies)
                                                               |  serving/publish_mart.py
                                                               v  (schema pair sdi->mart or ier->mart_ier;
                                                                   nothing else is accepted)
                                       PostgreSQL  mart_ier.*  --------->  Power BI (v_ier_* views)
                                                               |  Asset: "ier_mart_published"
                               +-------------------------------+-------------------------------+
                               v                                                               v
                     [ DAG: ier_query ]                                      [ DAG: ier_storage_metrics ]
      verify base == agg, then benchmark both                                  per-table census, mart='ier'
      + table vs Parquet for one month                                         + Parquet footprint
                               |                                                               |
                               +-------------------------------+-------------------------------+
                                                               v
                                 PostgreSQL  meta.*  (every row tagged mart='sdi' | 'ier')  -->  Grafana
```

**One DuckDB file, two schemas, one writer.** `sdi` and `ier` live in the same
`marts/sdi_mart.duckdb`, and DuckDB takes one writer at a time — so **every**
DuckDB task in both phases runs in the Airflow pool `duckdb_writer`, which has a
single slot. The two phases queue instead of colliding.

**The conformed dimensions are shared, not copied twice.** `ier_20` / `ier_21`
**extend** `sdi."DimDate"` (out to 31 Dec 2029, because the IER expiry dates
reach into 2029) and `sdi."DimLocation"` (the warehouse cities) with
INSERT-only statements, then `ier_28` materialises `DimDate` / `DimMedicine` /
`DimLocation` into `ier` so `mart_ier` is a self-contained Power BI model.
Nothing already in those dimensions ever moves, which is what the Phase-1
regression test checks.

---

## Repository structure

| Folder | Purpose |
| --- | --- |
| `data/` | The 7 original source CSVs (01 master, 05 sales, 06 demand, …). *gitignored* |
| `oversampled_data/` | **Generator output** CSVs for the refresh demo + `data_dictionary.md` |
| `generator/` | `generate.py` (Phase 1) and `ier_generate.py` (Phase 2) — bootstrap data generators (simulate a new month) |
| `ingestion/` | Batch ingestion (`ingest_api.py`, 6 sources, each tagged with its mart), file-watcher (routes by mart), seeder, profiling, storage metrics (`storage_metrics.py` + `ier_storage_census.py`) |
| `transform/` | `transform_lib.py` — DuckDB + Postgres ATTACH helpers for both transforms (every argument defaults to the Phase-1 value) |
| `query/` | `query_runner.py` (SDI) and `ier_query_runner.py` (IER) — run & time the widget queries, log `meta.query_log` |
| `serving/` | `publish_mart.py` — copy a DuckDB mart to Postgres: `sdi`→`mart` or `ier`→`mart_ier`. The pairs are declared in `MARTS` and nothing else is accepted |
| `sql/postgres/` | ODS tables, `meta` tables, BI access, indexes, BI views, migrations (00–11) |
| `sql/mart/` | DuckDB PascalCase star + transform SQL (`sdi_00` drop-legacy, `sdi_01` schema, `sdi_10` validate, `sdi_21`–`sdi_25` dims, `sdi_31`–`sdi_32` facts, `sdi_40` tests, `sdi_50` aggregates) |
| `sql/ier/` | DuckDB PascalCase IER star + transform SQL (`ier_00` drop-legacy, `ier_01` schema *(generated from `tools/ier_model.py`)*, `ier_10` validate, `ier_20`–`ier_28` dimensions, `ier_31`–`ier_35` facts + FEFO, `ier_40` tests, `ier_50` aggregates) |
| `sql/seeds/` | Lookup CSVs (`dosage_form_abbrev`, `pharmacy_type_abbrev`, `pharmacy_short_names`) loaded into `sdi.seed_*` |
| `sql/queries/` | Dashboard widget queries (`_base` fact-scan + `_agg` pre-aggregate variants) |
| `config/` | `ier_thresholds.yaml` — **every** Phase-2 inventory threshold, in one file |
| `scripts/` | `ier_reset_to_baseline.sh` — wind Phase 2 back to baseline for a refresh rehearsal (refuses to run without `--confirm`) |
| `tools/` | `ier_model.py` (the Phase-2 design source of truth) and the generators that read it: the DWH/BI workbooks, the design doc, the star-schema PNG, the DDL and the Grafana dashboards |
| `dags/` | Airflow DAGs — Phase 1: `sdi_generate`, `sdi_ingest`, `sdi_transform`, `sdi_query`, `sdi_storage_metrics`. Phase 2: `ier_generate`, `ier_ingest`, `ier_transform`, `ier_query`, `ier_storage_metrics` |
| `bi/grafana/` | Grafana dashboards (`dashboards/*.json`), provisioning, import/export scripts |
| `bi/powerbi/` | Power BI report (reads Postgres `mart`) |
| `docs/` | Design docs (`phase1_sdi_design.md`, `ier_design.md` — text companions to the design workbooks), `ier_star_schema.png`, profiling report, generator report, demo scripts, `milestone3_progress.md` (the build log); `docs/archive/` holds retired files. *gitignored* |
| `marts/` | `sdi_mart.duckdb` (the DuckDB file) and `partitions/` (monthly Parquet exports). *gitignored* |
| `landing/`, `archive/` | Ingestion drop zone and processed-file archive. *gitignored* |
| `Milestone-1-Deliverables/` | Milestone 1 submission bundle, incl. **`Milestone.1.SDI.DWH.Excel.xlsx` — the Phase-1 design source of truth** (hand-edited; never modified or regenerated) |
| `Milestone-2-Deliverables/` | Milestone 2 submission bundle (SDI BI report, workbook, `.pbix`). Read-only — used as the style template for Milestone 3 |
| `Milestone-3-Deliverables/` | Milestone 3 submission bundle: the IER DWH + BI workbooks, the report, the Power BI build guide and the video script |

---

## How to run

Everything runs in **WSL (Ubuntu)**. The repo lives at `~/pipeline`. See the
one-time setup block at the end of this section for first-time installation.

### Start routine (each session)

```bash
sudo service postgresql start                 # Postgres
sudo systemctl start grafana-server           # Grafana (http://localhost:3000)
source ~/ida-project/.venv/bin/activate       # venv
export PYTHONDONTWRITEBYTECODE=1              # IMPORTANT (see note) — no stale .pyc
# start Airflow (scheduler + api-server + dag-processor + triggerer), e.g. in four terminals:
airflow scheduler &   airflow api-server &   airflow dag-processor &   airflow triggerer &
# The triggerer is new in Milestone 5: ai_master declares a DeadlineAlert, and
# that callback is executed by the triggerer. Everything else runs without it,
# and the check_sla task writes meta.sla_log either way.
# optional: the automated file-watcher (drop a CSV in landing/ -> auto-ingest)
python ~/pipeline/ingestion/file_watcher.py &
```

> **Stale bytecode on WSL.** The repo lives on a Windows-mounted drive (DrvFS), where
> Python's mtime-based `.pyc` invalidation is unreliable — Airflow can keep running an
> **old compiled copy** of a DAG or module after you edit it. Always run Airflow with
> `PYTHONDONTWRITEBYTECODE=1` set, and **after editing any pipeline code** clear the caches
> and re-serialize before triggering:
>
> ```bash
> find ~/pipeline -name __pycache__ -type d -prune -exec rm -rf {} +
> airflow dags reserialize
> ```

### Initial load and DAG order

```bash
python ~/pipeline/ingestion/seed_landing.py   # copies 01/05/06 into landing/
airflow dags trigger sdi_ingest               # scans landing -> COPY into ODS
```

`sdi_ingest` then cascades automatically through the chain via Airflow Assets:

```
sdi_ingest  ->  sdi_transform  ->  { sdi_query , sdi_storage_metrics }
```

**Run a single DAG by hand** (same order if running manually):

```bash
airflow dags trigger sdi_ingest             # 1. CSV -> Postgres ODS (dedup by file hash)
airflow dags trigger sdi_transform          # 2. ODS -> DuckDB star -> publish to Postgres mart
airflow dags trigger sdi_query              # 3. build aggregates, benchmark raw vs optimized
airflow dags trigger sdi_storage_metrics    # 3. storage census into meta.storage_snapshot
```

**Run a refresh (simulate a new month)** — generates data, drops it in landing,
and triggers the whole chain:

```bash
airflow dags trigger sdi_generate \
  --conf '{"period": "2026-01", "price_change": 3, "bad_rows": 5}'
# period      = month to simulate (YYYY-MM)   — refresh 1 = 2026-01, refresh 2 = 2026-02
# price_change= change N medicines' price -> new dim_medicine SCD2 versions
# bad_rows    = add N invalid rows -> proves validation rejects them
```

Method and rationale: [docs/generator_method.md](docs/generator_method.md) /
[docs/generator_report.pdf](docs/generator_report.pdf). Full demo walk-through:
[docs/milestone1_demo_script.md](docs/milestone1_demo_script.md).

### Phase 2 (IER): one-time setup, then the same three commands

```bash
# 1. the Phase-2 migrations (additive and idempotent — safe to re-run)
for f in 08_generation_log_ier 09_ods_ier_tables 10_bi_views_ier 11_query_storage_ier; do
  PGPASSWORD=ida_pass psql -h localhost -U ida_user -d ida_staging -f ~/pipeline/sql/postgres/$f.sql
done

# 2. the single-writer pool. REQUIRED: both phases write the same DuckDB file.
airflow pools set duckdb_writer 1 "single-writer lock for the DuckDB mart file"
```

```bash
# baseline load
python ~/pipeline/ingestion/seed_landing.py phase2   # copies 02/03/04 into landing/
airflow dags trigger ier_ingest                      # -> ier_transform -> ier_query / ier_storage_metrics
```

`seed_landing.py` takes a file set: `phase1` (01/05/06), `phase2` (02/03/04),
`sdi`, `ier` or `all`. The landing zone is shared, and each ingest DAG takes only
its own mart's files and **logs** the rest — so it is safe to seed `all`.

**Run a Phase-2 refresh (simulate a new month):**

```bash
airflow dags trigger ier_generate   --conf '{"period": "2026-01", "bad_rows": 2}'
# period    = month to simulate (YYYY-MM)  — refresh 1 = 2026-01, refresh 2 = 2026-02
# bad_rows  = add N invalid rows per file -> proves the 49 validation rules reject them
# dry_run   = true writes the files and stops, without triggering the ingest
# seed      = override the deterministic seed (default: int(YYYYMM), so a period
#             re-generates byte-identically)
```

**Wind Phase 2 back to baseline** (so a refresh can be rehearsed from the same
starting point, and the numbers in the report stay reproducible):

```bash
bash ~/pipeline/scripts/ier_reset_to_baseline.sh                     # dry run: prints the plan
bash ~/pipeline/scripts/ier_reset_to_baseline.sh --confirm --reseed   # do it, and re-seed landing/
```

It only ever touches Phase-2 objects — the three IER ODS tables, DuckDB schema
`ier`, Postgres schema `mart_ier`, the Parquet partitions, and the `meta` rows
whose `mart` is `'ier'` or whose `etl_batch_id` starts with `ie`. It does **not**
undo the insert-only extensions to the conformed `sdi."DimDate"` /
`sdi."DimLocation"`, and it says so when it runs.

### Phase 3 (EET): one-time setup, then the same three commands

```bash
# 1. the Phase-3 migrations (additive and idempotent)
for f in 12_ods_iot 13_mart_eet_access; do
  PGPASSWORD=ida_pass psql -h localhost -U ida_user -d ida_staging \
    -f ~/pipeline/sql/postgres/$f.sql
done
```

```bash
# baseline load: 07 batch path (293,425 rows) + first transform
python ~/pipeline/ingestion/seed_landing.py phase3
airflow dags trigger eet_ingest_iot          # -> eet_transform -> publish
airflow dags unpause eet_stream_ingest       # idling 90 s DAG for the demo
```

**Run a Phase-3 refresh (simulate a new month of stream data):**

```bash
airflow dags trigger eet_refresh \
  --conf '{"period":"2026-03","bad_rows":5,"excursions":6,"stream_seconds":90}'
# period         = month to simulate (YYYY-MM) — refresh 1 = 2026-03, refresh 2 = 2026-04
# bad_rows       = malformed rows injected per period (validator must reject them)
# excursions     = temperature excursions injected per period (dashboards must move)
# stream_seconds = how long the simulator paces micro-batch files for
```

**Wind Phase 3 back to baseline:**

```bash
bash ~/pipeline/scripts/eet_reset_to_baseline.sh                   # dry run
bash ~/pipeline/scripts/eet_reset_to_baseline.sh --confirm         # do it
bash ~/pipeline/scripts/eet_reset_to_baseline.sh --confirm --reseed-07  # and reseed 07
```

It only touches Phase-3 objects: `ods.iot_readings` rows with
`ingest_path='stream'` (the 293,425 batch baseline rows stay), DuckDB
schema `eet`, Postgres schema `mart_eet`, the EET Parquet partitions,
the stream landing/archive folders, and the `meta` rows tagged
`mart='eet'` or `phase='P3_EET'`. SDI and IER are never touched.

Design and rationale: [docs/eet_design.md](docs/eet_design.md) and
**`Milestone-4-Deliverables/Milestone.4.EET.DWH.Excel.xlsx`**. Build log:
[docs/milestone4_progress.md](docs/milestone4_progress.md). Power BI:
[docs/eet_powerbi_build_guide.md](docs/eet_powerbi_build_guide.md).

Design and rationale: [docs/ier_design.md](docs/ier_design.md) and
**`Milestone-3-Deliverables/Milestone.3.IER.DWH.Excel.xlsx`** (both generated
from `tools/ier_model.py`, so they cannot disagree). Build log, including every
problem hit: [docs/milestone3_progress.md](docs/milestone3_progress.md).
Power BI: [Milestone-3-Deliverables/Milestone.3.IER.PowerBI.Build.Guide.md](Milestone-3-Deliverables/Milestone.3.IER.PowerBI.Build.Guide.md).

<details>
<summary><strong>One-time setup (first install)</strong></summary>

1. **Python venv** (Airflow 3.3.2, Python 3.14):
   ```bash
   python -m venv ~/ida-project/.venv
   source ~/ida-project/.venv/bin/activate
   pip install -r ~/pipeline/requirements.txt      # airflow, duckdb, psycopg2, watchdog, openpyxl, fpdf2, …
   ```
2. **PostgreSQL** — database `ida_staging`, owner `ida_user` / `ida_pass`, read-only `bi_reader` / `bi_pass`:
   ```bash
   sudo -u postgres psql -d ida_staging < ~/pipeline/sql/postgres/00_bi_access.sql   # roles + schemas + grants
   # then, as ida_user, create the meta / ODS tables and indexes (both phases):
   for f in 01_meta_tables 02_ods_tables 03_rejected_rows 04_query_storage_meta             05_generation_log 06_ods_indexes 07_bi_views             08_generation_log_ier 09_ods_ier_tables 10_bi_views_ier 11_query_storage_ier; do
     PGPASSWORD=ida_pass psql -h localhost -U ida_user -d ida_staging -f ~/pipeline/sql/postgres/$f.sql
   done
   ```
   Files 08–11 are the Phase-2 migrations. They are **additive**: the `mart`
   columns they add default to `'sdi'`, so every existing row keeps its meaning
   and no Phase-1 code had to change.
3. **Airflow** — connection + variables the DAGs use:
   ```bash
   airflow connections add ida_postgres \
     --conn-uri 'postgres://ida_user:ida_pass@localhost:5432/ida_staging'
   airflow variables set SOURCE_DIR  /home/<you>/pipeline/data
   airflow variables set LANDING_DIR /home/<you>/pipeline/landing
   airflow variables set ARCHIVE_DIR /home/<you>/pipeline/archive
   airflow variables set DUCKDB_DIR  /home/<you>/pipeline/marts
   airflow pools set duckdb_writer 1 "single-writer lock for the DuckDB mart file"
   ```
   The DAGs are discovered from `~/pipeline/dags` (the effective `dags_folder`).
   The `duckdb_writer` pool is **required**, not optional: `sdi` and `ier` share
   one DuckDB file and DuckDB takes one writer at a time.
4. **Grafana** (v13 at `http://localhost:3000`) — the `ida_postgres` data source is
   provisioned from `bi/grafana/provisioning/datasources/`. Import the dashboards:
   ```bash
   export GRAFANA_USER=admin GRAFANA_PASSWORD='<admin-pw>'
   bash ~/pipeline/bi/grafana/import_dashboards.sh      # repo JSON -> Grafana
   # inverse (Grafana -> repo JSON, after editing in the UI):
   bash ~/pipeline/bi/grafana/export_dashboards.sh
   ```
</details>

