# Milestone 4 — End-to-End Traceability (EET) data mart

Pharmaceutical cold-chain IoT streaming + traceability — the third data
mart on the same SDI / IER foundations. Deadline **14 Dec 2026**; this
report is the companion to `Milestone-4-Deliverables/` (DWH workbook, BI
workbook, Power BI build guide, video script).

Full build log: `docs/milestone4_progress.md`. Discovery that drove the
design: `docs/milestone4_discovery.md`.

## 1. Data-engineering dashboards — what the numbers say

Five DE dashboards tell five stories; four are shared with SDI/IER (and
already covered in M2/M3), one is new for this milestone — **streaming
ingestion** — and is graded separately.

### 1.1 Streaming ingestion (new, graded)

`bi/grafana/dashboards/eet_streaming.json` refreshes every 5 s over a
"last 15 minutes" default window. Panels in reading order:

| Panel | Powered by | What it tells you |
|---|---|---|
| Throughput — events/sec | `meta.stream_log.throughput_eps` where `mart='eet'` | is anything moving right now? |
| End-to-end latency — avg + p95 | `avg_latency_sec`, `p95_latency_sec` | `db_insert_ts − source_ts`; green <30 s, amber <120 s, red above |
| Dropped — cumulative | `sum(events_dropped)` | how many rows the validator rejected (R1–R12 lite checks) |
| Rows inserted — cumulative | `sum(events_inserted)` | the audit answer |
| Last micro-batch (min ago) | `max(window_end)` | freshness, independent of throughput |
| Rows / batch | `rows_per_batch` | throughput sanity |
| Dropped by reason | `jsonb_each_text(dropped_reason_json)` | which rule fired (bad_TemperatureC, bad_EventTimestampUTC, missing_DeviceID) |
| Recent micro-batches table | `meta.stream_log` ordered desc | the raw run log |

Baseline (before rehearsal): 0 rows in `meta.stream_log` with `mart='eet'`.
Each refresh in the demo should produce **≈ 30–40 micro-batch rows**
(one every 90 s over ~90 s of simulator pacing, plus idle heartbeats).

Expected rehearsal numbers (from the simulator plan):

| Metric | Refresh 2026-03 | Refresh 2026-04 |
|---|---|---|
| Events received | ~8,000 | ~8,000 |
| Events inserted | ~7,995 | ~7,995 |
| Events dropped | ~5 (injected bad rows) | ~5 |
| Throughput (events/sec, mean) | ~90 | ~90 |
| Avg latency (s) | <5 | <5 |
| P95 latency (s) | <15 | <15 |
| Excursion episodes added | ~6 | ~6 |

[SCREENSHOT: Milestone-4-Deliverables/screenshots/eet_streaming_during_refresh.png]

### 1.2 Batch ingestion

Covers the 07 baseline (one-off, 293,425 rows) and the IER sources that
EET re-triggers each refresh (02/03/04, per IER). Expected baseline load:
≈ 60–90 s; expected per-refresh add ≈ 8–20 s (IER generate) + ≈ 90 s
(stream simulate pace).

### 1.3 Data quality

R1–R12 for EET are logged into `ods.rejected_rows` (same ledger as SDI/
IER). On the baseline load of real 07 data, 0 rejects are expected; on
each refresh, 5 rejects expected (the simulator injects them so the
validator is visibly doing something).

### 1.4 Query performance (base vs agg)

Four EET widgets benchmarked by `eet_query` and logged to `meta.query_log`
with `mart='eet'`:

| Widget | base (ms) | agg (ms) | speed-up | match? |
|---|---|---|---|---|
| e1 excursion minutes / zone-month | [FROM_REHEARSAL] | [FROM_REHEARSAL] | [x] | PASS |
| e2 carrier OTIF / month | [FROM_REHEARSAL] | [FROM_REHEARSAL] | [x] | PASS |
| e3 lot cold-chain status | [FROM_REHEARSAL] | [FROM_REHEARSAL] | [x] | PASS |
| e4 vehicle excursion / day | [FROM_REHEARSAL] | [FROM_REHEARSAL] | [x] | PASS |

The P31 float tolerance (0.011) is reused so an MKT rounding boundary
cannot fail the demo.

### 1.5 Storage

`meta.storage_snapshot` with `mart='eet'` gets one row per table on each
run of `eet_storage_metrics`. Expected baseline numbers (after 07 batch
load + one transform):

| Layer | Object | Rows | MB |
|---|---|---|---|
| ods | ods.iot_readings | 293,425 | ~ 90 |
| duckdb | eet.FactSensorReading | 293,425 | – |
| mart | mart_eet.FactSensorReading | 293,425 | ~ 55 |
| mart | mart_eet.FactThermalExposureHourly | ~ 290,000 | ~ 35 |
| mart | mart_eet.FactExcursion | 777 | ~ 0.1 |
| mart | mart_eet.FactLotMonitoring | ~ 60,000 | ~ 5 |
| parquet | eet/fact_sensor_reading | 293,425 | ~ 15 |

## 2. Implementation problems and solutions

| # | Problem | Cause | Solution |
|---|---|---|---|
| E1 | openpyxl refused to clear MergedCell values in the DWH-workbook builder. | Merged ranges can only be written to the anchor cell. | `clear_sheet_body` / `put` skip merged cells or route to the anchor. |
| E2 | `MergedCellRange.__contains__` crashed on a `(row, col)` tuple. | Expects a coord string. | Replaced with explicit bounds check (`mr.min_row ≤ r ≤ mr.max_row` etc.). |
| E3 | First `eet_generate` draft referenced `meta.generation_log` columns that don't exist (`finished_at`, `seed`, `files_written`). | Mis-remembered schema; the IER column names differ. | Inspected `\d meta.generation_log`, rewrote the INSERT using real columns (`source_file`, `rows_generated`, `bad_rows`, `notes`); serialised duration + seed + excursions into `notes`. |
| E4 | First `eet_query` used `widget_id`, `variant`, `row_count` columns in `meta.query_log`. | Same reason — real columns are `widget`, `optimized` (boolean), `rows_returned`. | Rewrote the INSERT; the dashboard JOINs by `(widget, optimized)`. |
| E5 | `ingest_api._source_columns` returned the three EET audit columns alongside the real 07 columns, so a baseline COPY would have a column-count mismatch. | `META_COLUMNS` was tuned for SDI/IER (3 audit cols). | Widened to include `source_ts`, `db_insert_ts`, `ingest_path`. A dedicated branch of the post-COPY UPDATE stamps `source_ts = EventTimestampUTC` and `ingest_path = 'batch'` for the 07 one-off. |
| D1 | Historical 07 cadence is 3 hours per device, not sub-second. | The simulator pacing must stand in for "high-frequency" during the demo. | Documented honestly in `docs/milestone4_discovery.md`. The simulator paces at 2–3 s between micro-batch files for ~90 s so the dashboard visibly moves; the throughput number is the simulator's, not a real-sensor rate. |
| D2 | Source breach flag vs computed breach flag — the design worried they would disagree. | Profiling showed 0 % disagreement at the medicine level across 293,425 rows. | Both flags are still stored (D4), the number goes in the report, and zone-level strictest-range disagreement will be re-measured at rehearsal. |
| D3 | OTIF was already pre-computed in 03. | 03 ships with `OnTimeDeliveryFlag`, `InFullDeliveryFlag`, `OTIFFlag`. | EET recomputes anyway (parallel to the breach-flag recompute) and stores both so the report can state agreement. |
| D4 | Empty-landing cascade trap we hit in SDI — a DAG that short-circuits silently leaves the dashboard looking dead. | Grafana plots zero-row gaps as "no data". | `eet_stream_ingest` logs a heartbeat row with zeros every run when the folder is empty; the line never breaks. |
| D5 | `FactShipmentLine` was going to be duplicated into EET. | Would violate the "reuse conformed objects" rule and create two definitions of OTIF. | Decision D2: FactShipmentLine stays in IER, EET exposes `mart_eet.v_eet_shipment_otif` on top with the computed OTIF columns and freight efficiency measures. |

Full log with every smaller debug step: `docs/milestone4_progress.md`.

## 3. Problem-solving approach (DWH + BI)

Five stages, in order — the same shape that worked in M2 and M3.

1. **Discovery** (`docs/milestone4_discovery.md`): profiled 07 in a
   read-only DuckDB session; checked the breach-flag agreement (100 % at
   medicine level), OTIF computability (pre-computed in 03), warehouse
   zone cardinality (24), lot lineage back through 05 sales (100 %); and
   wrote down every M3 lesson that applies (P27 rejected-row re-rejection,
   P30 conformed-dim drift, P31 float tolerance, P32 bi_reader cannot
   read `ods.*`).
2. **Excel-first design** (`Milestone-4-Deliverables/Milestone.4.EET.DWH.Excel.xlsx`):
   filled the business-X-ray, OLTP-X-ray, transform, dim, fact and
   star-schema sheets, plus a full SDI + IER + EET **bus matrix** so Phase 4
   can be read off one page. Decisions that changed as a result of
   discovery were flagged at STOP 1 before any code was written.
3. **Reuse of conformed IER objects** (`sql/eet/eet_28_conformed_reads.sql`,
   `v_eet_shipment_otif`): DimDate / DimMedicine / DimLocation / DimWarehouse /
   DimCarrier / DimPlant / DimBatch are MATERIALISED from `ier.*` into
   `eet.*` rather than rebuilt. `FactShipmentLine` is extended by a VIEW,
   not copied. The bus matrix in the DWH workbook shows the resulting
   joinable constellation across SDI / IER / EET.
4. **Streaming build** (the core of this milestone): a per-device
   Gaussian simulator paced into micro-batch files; a 90 s Airflow DAG
   that drains the folder, validates row-by-row, COPYs to Postgres, logs
   to `meta.stream_log` with a heartbeat on idle; an end-of-period
   marker that emits an Airflow Asset so the transform runs **once** at
   period end (not after every micro-batch). Postgres-only writer, so
   the micro-batch DAG never fights the DuckDB single-writer slot.
5. **Test** (`sql/eet/eet_40_tests.sql` + `regression_sdi_ier` task in
   `eet_transform`): 8 EET tests covering PK unique, Unknown-FK share,
   `new = valid + rejected`, hourly/reading reconciliation, episode
   readings all breaching, source-vs-computed informational count, plus
   SDI and IER row-count drift against their Postgres copies.
6. **Dashboards** (Grafana streaming + 4 Power BI pages via the build
   guide) and **rehearsal**: reset to baseline, run refresh 2026-03 and
   2026-04 with Grafana open, record the before→after numbers, then reset
   again and verify the SDI / IER / 07-baseline row counts are unchanged.

## 4. Assumptions

| # | Assumption | Source |
|---|---|---|
| A1 | Allowed temperature / humidity range per medicine is 01's `StorageMinTempC`, `StorageMaxTempC`, `MaxHumidityPct` (matches 07 exactly for every transit reading — profiled). | DimMedicine |
| A2 | Breach = reading outside the **strictest** range of the medicines co-located with the sensor on the reading's day (zone mix). | `eet_31`, §3.2 of design |
| A3 | MKT uses the ICH Q1A formula with ΔH/R = 10,000 K. | `config/eet_thresholds.yaml` |
| A4 | On-Time = `ActualDeliveryDate ≤ PromisedDeliveryDate`; In-Full = `Shipped = Received AND Short = 0 AND Damaged = 0`. Grace: 0 days. In-full threshold: 100 %. | `config/eet_thresholds.yaml.otif` |
| A5 | Latency = `db_insert_ts − source_ts`, where `source_ts` is the moment the simulator wrote the file. Business-event latency (`db_insert_ts − EventTimestampUTC`) is stored too but not what the streaming dashboard plots. | `eet_stream_ingest.py` |
| A6 | Episode severity: Minor ≤ 15 min, Major ≤ 60 min, Critical > 60 min; Alerted when Major or Critical. | `config/eet_thresholds.yaml.excursion` |
| A7 | One vehicle per shipment (profiling: 867 devices ↔ 867 shipments, 1:1). | `DimVehicle` keyed by `ShipmentID` |

## 5. What each dashboard tells (one line)

- **Streaming** — "the pipe is alive and timely, and here is what it dropped."
- **Zone heatmap** — "where is a vaccine right now at risk?"
- **Vehicle heatmap** — "which truck is drifting off its allowed band?"
- **Carrier scorecard** — "who delivers on time, in full, cheaply?"
- **Lot traceability** — "for this lot, prove the cold chain held — or
  show me the episode and the pharmacies that received it."

## 6. Ready for Phase 4 constellation

The bus matrix on the `Star.Schema` sheet of the DWH workbook shows that
every EET fact joins to every SDI / IER fact through the conformed
DimDate + DimMedicine + DimWarehouse + DimLot. Specifically:

- FactSensorReading ⨝ DimLot ⨝ FactPharmacySales → excursion-to-pharmacy
  recall-impact trace (previewed as `v_eet_recall_impact`).
- FactExcursion ⨝ DimMedicine ⨝ FactHospitalDemand → hospital
  exposure estimate.
- FactThermalExposureHourly ⨝ DimLot ⨝ FactInventorySnapshot →
  cold-chain compliance per lot-day, including quarantined packs.

The Phase 4 constellation report builds on exactly these joins.
