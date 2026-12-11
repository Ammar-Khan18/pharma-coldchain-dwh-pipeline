# Milestone 4 — End-to-End Traceability (EET) Data Mart

**Pharma cold chain: IoT streaming, excursions, carrier OTIF and batch traceability.**

Zainab Irfan Ansari (29091) · Sumaiya Batool (29295) · Ammar Khan (29296)

EET is the third mart on the shared SDI / IER foundation. It adds a streaming path
(IoT micro-batches into Postgres), a DuckDB transform into four facts and four
aggregates, an excursion alert task, Grafana DE dashboards and a 4-page Power BI report
(`bi/powerbi/eet_cold_chain.pbix`). All numbers below come from the pipeline itself
(`meta.*` tables), not from estimates.

## 1. Data-engineering dashboards — analysis

**1.1 Streaming ingestion (Grafana `eet_streaming`).** Refreshes every 5 s. It shows
throughput (events/s), end-to-end latency (`db_insert_ts − source_ts`, avg and p95),
cumulative inserted and dropped rows, minutes since the last micro-batch, dropped rows
by reason, and the raw `meta.stream_log` run log. On idle runs `eet_stream_ingest`
writes a zero heartbeat row, so the line never breaks and "no data" cannot be mistaken
for a dead pipe. The dry-run refresh (period 2026-02, IER skipped) gave:

| Metric | Dry run 2026-02 | Demo refresh 1 | Demo refresh 2 |
|---|---|---|---|
| Rows generated (bad rows injected) | 186 (4) | *rehearsal* | *rehearsal* |
| Inserted to `ods.iot_readings` / dropped at the gate | 184 / 2 (`missing_DeviceID`) | *rehearsal* | *rehearsal* |
| Held back by the R1–R12 transform validator | 5 | *rehearsal* | *rehearsal* |
| Mean latency (s) | 12.5 | *rehearsal* | *rehearsal* |
| New excursion alerts raised | 1 Critical (WH006-AMB-01, 805 min, batch B25-PLT02-000168) | *rehearsal* | *rehearsal* |

**Reading:** the gate is doing its job. Invalid rows are counted by reason rather than
silently lost, latency stays well below the 30 s green band, and a real Critical
episode reached the alert table within one transform run.

<div class="shot">Screenshot: Grafana eet_streaming during a demo refresh (capture at rehearsal)</div>

**1.2 Batch ingestion.** The 07 IoT baseline is a one-off batch load of **293,425**
readings (`ingest_path='batch'`). Each refresh re-runs IER generate (orders, shipments,
inventory) and then the stream simulator. The new `skip_ier` branch lets us dry-run the
stream alone without touching IER counts.

**1.3 Data quality.** EET reuses the SDI / IER rejected-row ledger and rules R1–R12.
The baseline load rejects 0 real rows. Every refresh injects bad rows on purpose, so the
validator is visibly working. One real defect surfaced: IER's deliberately malformed
snapshot dates (`2026-13-45`) crashed the sensor-reading join (see P1).
Tests T01–T05 pass after every transform, and the SDI / IER regression task confirms
**527,778** sales rows and **124,498** inventory snapshots are unchanged.

**1.4 Query performance (base facts vs aggregates, `meta.query_log`, mart `eet`).**

| Widget | Base (ms) | Agg (ms) | Speed-up | Rows | Match |
|---|---|---|---|---|---|
| e1 excursion minutes / zone-month | 63.4 | 25.1 | 2.5× | 864 | ✔ |
| e2 carrier OTIF / month | 17.1 | 5.3 | 3.2× | 194 | ✔ |
| e3 lot cold-chain status | 17.0 | 5.2 | 3.3× | 100 | ✔ |
| e4 vehicle excursion / day | 15.4 | 14.4 | 1.1× | 200 | ✔ |
| e5 batch traceability (new) | 11.2 | 3.4 | 3.3× | 116 | ✔ |

**Reading:** the aggregates pay off most where the base query scans the 290 k-row
reading or hourly facts. e4 gains little because the vehicle heatmap is already
sparse (51,821 rows). Every widget returns identical results from both paths.

**1.5 Storage (`meta.storage_snapshot`, latest census).**

| Layer | Object | Rows | MB |
|---|---|---|---|
| ods | iot_readings (batch 293,425 + stream 184) | 293,609 | 233.8 |
| mart | FactSensorReading | 293,604 | 56.1 |
| mart | FactThermalExposureHourly | 262,370 | 42.2 |
| mart | agg_excursion_heatmap_zone / _vehicle | 210,549 / 51,821 | 21.3 / 4.8 |
| mart | FactLotMonitoring / FactExcursion | 10,818 / 787 | 1.0 / 0.15 |
| parquet | fact_sensor_reading (37 monthly files) | – | 5.9 |

**Reading:** ODS is about 4× larger than the mart copy because it keeps raw text plus
audit columns. Parquet compresses the same facts to about 6 MB. The aggregates are about
a fifth of the mart size (≈ 26 of 127 MB), which is a fair price for the 2.5–3.3× speed-ups above.

## 2. Business dashboards (Power BI) — sketch to build

We sketched first (same method as M3), then built the pages over read-only
`mart_eet.v_eet_*` views. Every page follows the same grammar: a sidebar with navigation
and filters, 4 KPI cards, one wide "where/when" visual, and two drill charts.

![Hand-drawn sketch of the four EET pages](screenshots/eet_dashboard_sketch.png)

<div style="display:flex; gap:6pt; flex-wrap:wrap">
<div style="width:49%"><div class="shot" style="padding:40pt 6pt">Page 1 — Storage Zones (re-capture after the monthly cold-chain vs ambient chart change)</div></div>
<div style="width:49%"><img src="screenshots/eet_p2_in_transit.png"></div>
<div style="width:49%"><img src="screenshots/eet_p3_carriers.png"></div>
<div style="width:49%"><img src="screenshots/eet_p4_traceability.png"></div>
</div>

- **Storage Zones:** zone × hour-of-day heatmap of minutes out of range, monthly
  cold-chain vs ambient trend (29,100 vs 18,060 min), and minutes per warehouse.
  24 zones breached.
- **In Transit:** carrier × hour heatmap, shipments monitored vs breached per month,
  and breach rate by mode. The 07 baseline has **0** in-transit breaches across 888
  shipments; all 5 breaches come from the streamed test period.
- **Carriers:** computed OTIF **88.5 %** (matches `v_eet_kpi_latest`), on-time 94.2 %,
  and $0.285 freight per pack; MedExpress Air Cargo is the costliest at about $0.53 per pack.
- **Traceability:** pick a batch and see its release → dispatch → delivery → put-away
  → excursion timeline. 126 lots: 42 quarantine candidates, 41 at risk.
  B23-PLT01-000064 has 24 excursions.

## 3. EET DWH / BI implementation — problems and solutions

| # | Problem | Cause | Solution |
|---|---|---|---|
| P1 | `eet_transform` crashed: `ConversionException "2026-13-45"`. | IER keeps deliberately malformed snapshot dates. The sensor join cast them strictly. | `TRY_CAST(SnapshotDate AS DATE)` in `eet_31`, so bad dates just don't join. |
| P2 | `eet_refresh` could not stream without regenerating IER. | There was a single linear path. | Added a `@task.branch` (`skip_ier`) plus a `none_failed_min_one_success` trigger on the simulator. |
| P3 | Zone labels read `WH006-WH006-AMB-01`. | The natural key already carried the warehouse prefix. | `regexp_replace` in the view and `StorageZoneID` in alerts and journeys. Existing alert rows were patched. |
| P4 | Excursions were only visible after someone opened a dashboard. | There was no push channel. | `excursion_alerts` task → `meta.excursion_alert` (first run = BASELINE, then new Major/Critical = ALERT, optional webhook). Grafana shows a stat panel and a table. |
| P5 | Traceability needed a per-batch answer, not a dashboard. | There was no query for it. | Widget e5 in `eet_query` plus `sql/queries/eet_e5_batch_traceability.sql` (psql, `-v batch=…`). |
| P6 | The Power BI heatmap matrix did not render at all. | Conditional-format literals were wrapped in `expr`. | Bare `Literal` values in the FillRule gradient. |
| P7 | Refreshing new view columns failed with "column does not exist in the rowset". | Power BI caches the Postgres schema per session. | Save, reopen, then refresh. |
| P8 | Daily charts were unreadable (3 years × 24 zones). | Too many points and series. | Switched to monthly grain and split by zone type and carrier, with heatmaps for hour-of-day. |
| P9 | KPI cards showed "(Blank)". | `COUNTROWS` over an empty filter returns BLANK. | Added `+ 0` to the count measures. |
| P10 | Windows Power BI lost Postgres mid-refresh. | WSL shuts down about a minute after its last session closes. | Keep an Ubuntu terminal open during refresh and demo. |
| E1–E5 | Workbook builder (merged cells) and `meta.*` column-name mismatches in early drafts. | Schemas were assumed rather than inspected. | Inspected with `\d` and rewrote against the real columns. 3 audit columns were added to `ingest_api` for stream rows. |

## 4. Problem-solving approach

1. **Discover before designing.** We profiled 07 read-only: the 3-hour cadence,
   1 vehicle per shipment (867 ↔ 867), 0 % source-vs-computed breach disagreement
   at medicine level, and 100 % lot lineage back through sales.
2. **Excel first.** The DWH and BI workbooks (X-rays, dims, facts, star schema, bus matrix)
   were filled before any SQL. Any decision that discovery changed
   was flagged before code was written.
3. **Reuse, don't copy.** Conformed dims are materialised from `ier.*`.
   `FactShipmentLine` stays in IER, and EET extends it with a view
   (`v_eet_shipment_otif`), so OTIF has one definition.
4. **Make every layer observable.** Each DAG writes to `meta.*`
   (stream_log, query_log, storage_snapshot, excursion_alert), and Grafana reads only
   those tables. A failure shows up as a number, not a silence.
5. **Fix at the root, then prove nothing else moved.** Each fix (P1–P10) was followed
   by tests T01–T05, base-vs-agg match checks e1–e5, and the SDI / IER row-count
   regression.
6. **Iterate dashboards with users.** Cluttered daily charts were replaced after
   review (P8), and the Traceability tables became charts. The `.pbix` is regenerated
   from code (`tools/powerbi/`), so a layout change is a rebuild, not a hand edit.

## 5. Key assumptions

| # | Assumption |
|---|---|
| A1 | The allowed range is the medicine's `StorageMin/MaxTempC` and `MaxHumidityPct` (01). For zones, the strictest range of the medicines held that day is used. |
| A2 | Episode severity: Minor ≤ 15 min, Major ≤ 60, Critical > 60. Only Major and Critical raise alerts (`config/eet_thresholds.yaml`). |
| A3 | OTIF: on-time = delivered ≤ promised (0 grace days); in-full = received = shipped with 0 short and 0 damaged. |
| A4 | MKT follows ICH Q1A with ΔH/R = 10,000 K. Latency is measured from the simulator write time. |
| A5 | In-transit minutes are counted per hour bucket, so 1 breaching reading = 60 minutes. |

**Phase 4 readiness:** every EET fact shares DimDate, DimMedicine, DimWarehouse and DimBatch
with SDI / IER (bus matrix in the DWH workbook). This enables excursion → pharmacy
recall impact (via FactPharmacySales) and lot-day compliance against
FactInventorySnapshot.
