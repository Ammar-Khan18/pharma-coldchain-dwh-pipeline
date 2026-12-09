# Milestone 4 — EET demo video (target: ≤ 5 minutes)

## Pre-flight checklist (do once, before recording)

- [ ] WSL Ubuntu terminal open and kept open for the whole recording
      (prevents the idle-shutdown that stops Postgres being reachable
      from Windows — M3 P34).
- [ ] `sudo service postgresql start` green.
- [ ] Airflow scheduler + api-server + dag-processor running.
- [ ] Grafana started (`scripts/start_grafana.ps1`), **four tabs open**:
  - http://127.0.0.1:3000/d/eet-streaming  (set time to **Last 15 min**, refresh **5 s**)
  - http://127.0.0.1:3000/d/eet-cold-chain
  - http://127.0.0.1:3000/d/ier-batch-ingestion
  - http://127.0.0.1:3000/d/sdi-batch-ingestion
- [ ] Power BI Desktop has `eet_cold_chain.pbix` open on **Page 1** (zone heatmap); `PgServer` parameter set to the output of `hostname -I`.
- [ ] Reset to baseline done and verified:
      `bash ~/pipeline/scripts/eet_reset_to_baseline.sh --confirm`
      then `psql -c "SELECT count(*) FROM ods.iot_readings WHERE ingest_path='batch'"` returns **293425**.
- [ ] Baseline transform run completed: `ls ~/pipeline/marts/sdi_mart.duckdb`
      is recent; `psql -c "SELECT count(*) FROM mart_eet.\"FactSensorReading\""` returns **293,425**.
- [ ] `data/stream_landing/` and `data/stream_archive/` empty.
- [ ] `airflow dags unpause eet_stream_ingest` — confirm it is unpaused in the Airflow UI.
- [ ] Open a terminal on the Airflow DAGs page in another window so the run can be triggered.

## Timed script

### 0:00–0:30 — The problem

"A cold-chain medicine is temperature-controlled from the plant to the
pharmacy. A single excursion — a few hours above 8 °C for a vaccine —
is a recall. Today, temperature readings sit in the MQTT stream,
OTIF numbers sit in the TMS, and the chain from an excursion back to
the pharmacies that received the lot lives in nobody's system. Milestone 4
puts those on one surface."

(Show the DWH Excel bus-matrix sheet briefly so the three marts are visible as one constellation.)

### 0:30–1:15 — The architecture

"Same shape as SDI and IER. The 293,425-row 07 IoT history is loaded by a
one-off batch DAG. Each monthly refresh adds roughly 8,000 readings
through a **streaming** path: a simulator emits micro-batch CSV files
into a landing folder; a 90-second Airflow DAG drains the folder, validates
every row, COPYs to Postgres and writes one heartbeat row to
`meta.stream_log` with throughput, dropped count and latency. The
transform runs once at period end via an Airflow Asset — not after every
micro-batch. The DuckDB EET schema holds the four facts; publish_mart
copies them to `mart_eet` for Power BI."

(Show the README diagram briefly; then `dags/eet_stream_ingest.py` and the Grafana streaming dashboard idle.)

### 1:15–1:45 — Trigger refresh #1

```bash
airflow dags trigger eet_refresh \
  --conf '{"period":"2026-03","bad_rows":5,"excursions":6,"stream_seconds":90}'
```

"This fires the IER generator for 2026-03 — so the shipments and lots
the sensors reference are real ODS rows — then the EET stream simulator
runs for about 90 seconds."

Switch to the **Grafana streaming** tab. The events/sec line starts
moving within 90 seconds. Expected numbers (say them out loud as they
appear):

- Throughput: ~80–100 events/sec during the stream window
- Avg latency: < 5 s (green band)
- Dropped: **5** (the injected bad rows — bad timestamp, non-numeric temp, missing device)
- Rows inserted: ~7,995

### 1:45–2:30 — The transform fires

"At the end of the stream, the simulator writes `_DONE_2026-03.marker`;
the next micro-batch DAG picks it up and emits the Asset, which triggers
`eet_transform`." (Show the Airflow graph, 15 tasks going green.)

"The dims extend by 0 — no new devices, no new carriers (we warned about
this at discovery). The facts load: FactSensorReading grows by about
8,000 rows, FactThermalExposureHourly rebuilds, FactExcursion grows by
about 6 episodes."

### 2:30–3:15 — Business dashboards move

Switch to the **EET Cold-Chain** Grafana dashboard. New numbers:

- Excursion episodes: baseline + ~6
- Minutes out of range: baseline + ~10
- OTIF % (computed): shifts for the 2026-03 carriers

Switch to **Power BI** page 1 (zone heatmap). Refresh. Expected:

- "Readings As Of" card advances to 2026-03-28
- One or two red cells appear in the matrix for the period
- Reading-rows card: now ≈ 301,000

Click into a hot cell → drill-through shows the excursion detail row.

### 3:15–3:50 — Carrier + traceability

Switch to **Power BI page 3** (carrier scorecard). The two carriers
whose shipments included injected excursions drop in OTIF%; the scatter
re-plots.

Switch to **Power BI page 4** (lot trace). Pick one of the affected
lots from the slicer. The temperature line shows the excursion inside
the allowed band; MKT card is above the allowed average; status card
says "At risk" or "Quarantine candidate". If the Phase-4 recall-impact
view is visible, point at it — "this is next milestone's output".

### 3:50–4:20 — Refresh #2

```bash
airflow dags trigger eet_refresh \
  --conf '{"period":"2026-04","bad_rows":5,"excursions":6,"stream_seconds":90}'
```

"Same pattern, second month. The streaming line jumps again; the
business numbers advance; the carrier that improved in April moves on
the scatter."

### 4:20–4:50 — DE regression

Switch back to the **Grafana IER** and **SDI batch ingestion** tabs.
"Both are unchanged — the SDI + IER row counts match their Postgres copies;
the EET transform's `regression_sdi_ier` task confirmed drift = 0. The
`duckdb_writer` pool kept the DuckDB file to one writer at a time."

Say the test numbers: `25/25 IER tests still pass; 19/19 SDI tests still
pass; 8/8 EET tests pass; base == agg for the four EET widgets.`

### 4:50–5:00 — Close

"Phase 4 (the constellation) can be joined off the bus matrix shown
at the start — every EET fact to every SDI / IER fact via the conformed
DimDate, DimMedicine, DimWarehouse and DimLot."

Save the recording as `Milestone-4-Deliverables/Milestone.4.EET.DWH.BI.Video.mp4`
and drop its share link into the placeholder txt file.

## Numbers to say — labelled

(Baseline → after 2026-03 → after 2026-04; fill in from the rehearsal.)

| Metric | Baseline | After 2026-03 | After 2026-04 |
|---|---|---|---|
| ods.iot_readings | 293,425 | ~301,000 | ~309,000 |
| FactSensorReading | 293,425 | ~301,000 | ~309,000 |
| FactExcursion | 777 | ~783 | ~789 |
| OTIF % (computed) | 88.99 | [rehearsal] | [rehearsal] |
| meta.stream_log rows (mart='eet') | 0 | ~30–40 | ~60–80 |
| Dropped records (cumulative) | 0 | 5 | 10 |
| Avg latency (s, last run) | - | < 5 | < 5 |

## Expected trigger order on-screen (for the video edit)

```
eet_refresh
  trigger_ier_generate  →  ier_ingest  →  ier_transform
  run_stream_simulator  →  files in data/stream_landing/
                         →  eet_stream_ingest (every 90 s)
                         →  _DONE_<period>.marker observed
                         →  eet_stream_complete Asset
                         →  eet_transform
                         →  eet_mart_published Asset
                         →  eet_query + eet_storage_metrics
```
