# Milestone 4 (EET) — Handoff

End-to-End Traceability cold-chain mart. Phase 3 of the pipeline
(SDI = Phase 1, IER = Phase 2, EET = Phase 3). This doc tells you
what exists, where it lives, how to run it, and the sharp edges we
hit so you don't have to re-discover them.

## 1. What EET is, in one paragraph

EET sits on top of the IoT sensor stream (file 07) and the IER
shipment fact (02 + 03 + 04). It turns ~293k sensor readings into
a star schema with four facts — `FactSensorReading` (reading grain),
`FactThermalExposureHourly` (hour grain with MKT), `FactExcursion`
(episode grain, built with the row-number-gap trick), and
`FactLotMonitoring` (factless coverage). Conformed dims come from IER
(DimDate, DimMedicine, DimLocation, DimWarehouse, DimCarrier, DimPlant,
DimBatch). EET owns DimTime, DimZone, DimDevice, DimVehicle, plus three
junk dims (DimReadingQuality, DimBreachKind, DimSeverity).

The mart publishes to Postgres schema `mart_eet` for Power BI / Grafana.
SDI stays in `mart`; IER stays in `mart_ier`; EET is additive.

## 2. Where the pieces live

| What | Path |
| ---- | ---- |
| DAGs | `dags/eet_ingest_iot.py`, `eet_stream_ingest.py`, `eet_transform.py`, `eet_query.py`, `eet_storage_metrics.py`, `eet_refresh.py` |
| EET SQL (runs against DuckDB) | `sql/eet/eet_01_schema.sql` … `eet_50_aggregates.sql` |
| Postgres-side SQL | `sql/postgres/12_ods_iot.sql`, `13_mart_eet_access.sql`, `14_bi_views_eet.sql` |
| Config (all tunables) | `config/eet_thresholds.yaml` |
| Stream simulator | `generator/eet_generate.py` |
| Baseline reset | `scripts/eet_reset_to_baseline.sh` |
| Shared transform lib additions | `transform/transform_lib.py` (`SQL_EET`, `EET_THRESHOLDS`, `setup_eet_ods_views`, `load_eet_thresholds`) |
| Publish wiring | `serving/publish_mart.py` (`"eet"` entry in `MARTS`) |
| Ingest wiring | `ingestion/ingest_api.py` (SOURCE_MAP entry `07` → `ods.iot_readings`, extended META_COLUMNS) |
| Seed wiring | `ingestion/seed_landing.py` (`PHASE3_FILES`, `phase3`/`eet` presets) |
| BI dashboards | `bi/grafana/dashboards/eet_cold_chain.json`, `eet_streaming.json` |
| Design docs | `docs/eet_design.md`, `docs/eet_star_schema.mmd`, `docs/milestone4_discovery.md` |
| Build log | `docs/milestone4_progress.md` |
| Deliverables | `Milestone-4-Deliverables/` (DWH & BI workbooks, report .md + .pdf, video script) |

## 3. DAGs and how they wire up

```
eet_ingest_iot       (one-shot batch load of file 07)
       |  Asset: eet_ods_loaded
       v
eet_transform        (DuckDB star build + publish to mart_eet)
       |  Asset: eet_mart_published
       v
eet_query  +  eet_storage_metrics   (parallel)

eet_stream_ingest    (every 90 s, drains data/stream_landing)
       |  Asset: eet_stream_complete  (fires only when a _DONE_<period>.marker lands)
       v
eet_transform  ...  (same as above)

eet_refresh          (orchestrator: ier_generate → stream simulator; see §7)
```

Baseline load uses `eet_ingest_iot`. New periods arrive as stream files
(the simulator writes them, `eet_stream_ingest` drains them, the marker
triggers a transform via Airflow Asset).

## 4. How to run it end-to-end (clean env)

All commands run inside WSL Ubuntu, venv `~/ida-project/.venv`, with
`ida_postgres` and `DUCKDB_DIR` Airflow connection/variable already set
(same as SDI / IER).

```bash
# 0. pycache + reserialize whenever you edit a DAG or lib
find ~/pipeline -name __pycache__ -prune -exec rm -rf {} +
airflow dags reserialize

# 1. seed file 07 into landing/
python ingestion/seed_landing.py phase3

# 2. batch load: 293,425 rows → ods.iot_readings
airflow dags test eet_ingest_iot

# 3. transform: DuckDB star build + publish to mart_eet
airflow dags test eet_transform

# 4. downstream (automatic via Asset in a scheduler;
#    use `airflow dags test` to force them here)
airflow dags test eet_query
airflow dags test eet_storage_metrics
```

After step 3 the mart has 29 objects (14 dims + 4 facts + 4 aggs + 7 views).

## 5. Baseline row counts (what "healthy" looks like)

| Table | Rows |
| ----- | ---- |
| `ods.iot_readings` | 293,425 (all `ingest_path='batch'`) |
| `eet.FactSensorReading` | 293,425 |
| `eet.FactThermalExposureHourly` | 262,191 |
| `eet.FactExcursion` | 777 |
| `eet.FactLotMonitoring` | 10,772 |
| `eet.agg_carrier_otif_month` | 187 |
| `eet.agg_lot_cold_chain_status` | 116 |
| `mart` (SDI) objects | 16 (unchanged) |
| `mart_ier` (IER) objects | 27 (unchanged) |
| `mart_eet` objects | 29 |

If you see different numbers, run the reset script (§8).

## 6. Streaming path (micro-batch demo)

The simulator learns a per-device Gaussian from the baseline 07 data,
then emits paced CSVs into `data/stream_landing/` and drops a
`_DONE_<period>.marker` when it finishes.

```bash
python - <<'EOF'
import sys; sys.path.insert(0, 'generator')
import eet_generate
eet_generate.run(period='2026-03', stream_seconds=20,
                 bad_rows=5, excursions=6, dry_run=False,
                 seed=42, max_rows_per_batch=300, write_interval_s=1.0)
EOF
airflow dags test eet_stream_ingest     # drains files, writes Asset
airflow dags test eet_transform         # picks up new rows (stg.eet_cur_batches)
```

~168 rows per 20-second burst. Validation (R1-R12 in
`sql/eet/eet_10_validate.sql`) rejects the injected bad rows; a handful
land in `ods.rejected_rows` with mart='eet'.

## 7. Known sharp edges (read before you change things)

1. **`eet_refresh` honours `skip_ier`.** A `@task.branch` (`choose_path`)
   now routes between `trigger_ier_generate` and an `EmptyOperator`
   (`skip_ier_task`); both feed `run_stream_simulator`, which uses
   `trigger_rule="none_failed_min_one_success"` to join the paths.
   Pass `{"skip_ier": true}` in `--conf` during rehearsals to re-run
   just the stream path; omit it (or `false`) for a full refresh that
   regenerates 02/03/04 through `ier_generate` first.
2. **DimBatch grain = `ProductionBatchID`, not `WarehouseLotID`.** IER
   never built a WarehouseLotID dim. If recall-scope needs
   WarehouseLotID granularity, add a new dim from `ods.warehouse`;
   don't try to expand DimBatch.
3. **IER `FactShipmentLine` has no text flags.** OTIF lives in
   `OnTimeCount` / `InFullCount` / `OTIFCount` (0/1). Dates are keys
   (`DispatchDateKey`, `ActualDeliveryDateKey`), not real dates; cast
   via `strptime(CAST(key AS VARCHAR), '%Y%m%d')`.
4. **Latency columns are `DECIMAL(18,3)`.** Baseline 07 spans three
   years, so `db_insert_ts - EventTimestampUTC` can exceed `10^7`
   seconds. Don't shrink the width.
5. **`fact_sensor_reading` uses `INSERT OR IGNORE`.** This is
   deliberate: an Airflow retry after a mid-insert error would
   otherwise hit a PK violation.
6. **Thermal hourly MKT normalisation.** The GROUP BY key matches what
   would have been the window partition key, so the code uses plain
   `sum(...) / count(*)` instead of `sum(... count(*) OVER (...))`
   (DuckDB rejects agg-of-window).
7. **Timestamp casts in dim builds use `TRY_CAST`.** The simulator
   injects deliberately malformed timestamps (e.g. `2026-13-45T…`);
   plain `CAST` aborts the whole INSERT, `TRY_CAST` lets the row
   become NULL and move on.
8. **Power BI connects via the WSL IP**, never `localhost` — Windows
   runs its own Postgres on 5432. See memory
   `[[powerbi-postgres-connection]]` or the M1 docs.

## 8. Resetting to a clean baseline

```bash
export PGPASSWORD=ida_pass     # the script reads env
bash scripts/eet_reset_to_baseline.sh --confirm
```

Dry-run (no `--confirm`) prints the plan without touching anything.
The script only deletes EET stuff: stream-path rows in
`ods.iot_readings`, `meta` rows tagged `mart='eet'` or
`etl_batch_id LIKE 'eet%'`, DuckDB schema `eet`, Postgres schema
`mart_eet`, and `marts/partitions/eet/`. The 293,425 batch baseline
rows survive (they are tagged `ingest_path='batch'`).

After a reset, re-run step 3 of §4 to rebuild the mart.

## 9. Design decisions worth knowing

* **D1** — EET owns 4 dims; everything else reuses IER's conformed
  dims via the `copy_conformed_dims` task (physical copies, not views,
  to avoid Postgres `read-only` errors against `ods`).
* **D2** — Extend `FactShipmentLine` for freight-cost-per-mile and
  OTIF text flags through a Postgres view (`v_eet_shipment_otif`),
  not a duplicated fact.
* **D5** — No SCD2 anywhere. Profiling showed zero attribute changes
  across batches; SCD1 is enough.
* **D7** — EET has no separate calendar. Refreshes piggy-back on IER
  periods (next due 2026-03 and 2026-04 after the final IER refresh).

## 10. Deliverables (what gets handed in)

All in `Milestone-4-Deliverables/`:

* `Milestone.4.EET.DWH.Excel.xlsx` — DWH design workbook (built by
  `tools/build_eet_dwh_excel.py` from the M3 template).
* `Milestone.4.EET.BI.Excel.xlsx` — BI workbook.
* `Milestone.4.Report.md` + `.pdf` — written-up report.
* `Milestone.4.EET.DWH.BI.Video_Script.md` — ≤5-minute demo script.
* `HANDOFF.md` — this file.

The Power BI `.pbix` is authored by following
`docs/eet_powerbi_build_guide.md` against the live `mart_eet`.

## 11. If something is broken

Order of checks:

1. `psql … -c "SELECT ingest_path, count(*) FROM ods.iot_readings GROUP BY ingest_path"`
   — baseline should be 293,425 `batch`, zero `stream` after a reset.
2. In DuckDB: `SELECT count(*) FROM eet."FactSensorReading"` — should
   match the ODS count after a transform.
3. `SELECT etl_batch_id, status, error FROM meta.pipeline_run
   WHERE etl_batch_id LIKE 'eet%' ORDER BY started_at DESC LIMIT 10`
   — last few runs and their on-failure reasons.
4. `SELECT * FROM meta.stream_log WHERE mart='eet' ORDER BY ts DESC
   LIMIT 20` — stream ingestion observability (events in/inserted/
   dropped, p95 latency).
5. The transform SQL is where most failures live; each file is
   single-purpose and runs standalone against the DuckDB file.
   Easiest debug is `python -c "import duckdb; duckdb.connect(...)
   .execute(open('sql/eet/eet_XX.sql').read())"`.

## 12. Build log

`docs/milestone4_progress.md` has the full chronology: Phase 0
discovery → Phase 1 design (workbook + mermaid + decisions) →
Phase 2 implementation → Phase 3 live rehearsal → Phase 4 end-to-end
Airflow verification, including every SQL fix we applied along the way
and the row-count deltas each run produced. Read that if you need to
know *why* something is shaped the way it is.
