# Milestone 5 — AI demo video (target: <= 5 minutes)

## Pre-flight checklist (do once, before recording)

- [ ] WSL Ubuntu terminal open and kept open for the whole recording (prevents
      the idle-shutdown that stops Postgres being reachable from Windows — M3 P34).
- [ ] Hold a "system required" execution state so sleep does not kill WSL during
      the rehearsal (M30). In PowerShell:
      `[System.Runtime.InteropServices.Marshal]::ReadInt32([IntPtr]::Zero) | Out-Null` is NOT it;
      use the full `SetThreadExecutionState([uint32]2147483713)` call from the
      helper in `scripts/keep_awake.ps1` (or similar). Charger in, lid open.
- [ ] `sudo service postgresql start` green; `pg_isready` happy.
- [ ] Airflow scheduler + api-server + dag-processor **+ triggerer** running.
      `ai_master` needs the triggerer for its `DeadlineAlert`.
- [ ] Start Airflow with `AIRFLOW__CORE__PARALLELISM=4` (M32).
- [ ] Grafana started (`scripts/start_grafana.ps1`), **three tabs open**:
      - http://127.0.0.1:3000/d/ai-observability  (refresh **30 s**, time **Last 1 h**)
      - http://127.0.0.1:3000/d/eet-streaming
      - http://127.0.0.1:3000/d/ier-batch-ingestion
- [ ] Power BI Desktop has `bi/powerbi/ai_360.pbix` open on **Overview**;
      `PgServer` parameter set to the output of `hostname -I`.
- [ ] Reset to baseline done and verified:
      `bash ~/pipeline/scripts/ai_reset_to_baseline.sh --confirm` and the final
      line reads **"RESET VERIFIED: ... 0 differences"**.
- [ ] `ai_master`, `ai_transform`, `ai_query`, `ai_storage_metrics` all unpaused.
      `sdi_ingest`, `ier_ingest`, `eet_stream_ingest` unpaused. `eet_ingest_iot`
      stays paused (the 07 batch baseline is already loaded).
- [ ] `IDA_PG_PASSWORD` and `IDA_BI_PASSWORD` exported in the shell and in the
      Grafana environment (see `config/pg_dsn.example`).

## Timed script

### 0:00-0:30 — The problem

"SDI knows pharmacy sales and hospital demand. IER knows manufacture,
shipment and warehouse stock. EET knows sensor readings, excursions and
carrier OTIF. Each mart answers its own question. The decisions that matter
most — **reorder this medicine at this warehouse today**, **transfer stock
from Lahore to Karachi**, **quarantine this batch and recall these
pharmacies** — need all three at once. Milestone 5 unifies them into one
answer."

(Show the DWH Excel **Bus.Matrix** sheet: 14 facts around the shared dims.)

### 0:30-1:15 — The architecture

"One schema, `ai`, on top of the existing SDI / IER / EET marts. **No row is
copied**. The 10 earlier facts stay in their own schemas and are reached
through views. On top, four new objects: `FactInventoryPosition360` — one
row per **durable medicine x warehouse x day** on a **dense** spine, so a
stockout has a row; `FactMedicineMonth360` — the monthly roll-up;
`FactBatchLifecycle` — an accumulating snapshot with eight milestone date
keys; and `BridgeRecallImpact` — the factless bridge from an excursion
through the batch and the warehouse to the pharmacies that sold the packs."

"One master DAG drives everything. `ai_master` takes a period, runs the
seven-thread generator, waits on three period-aware sensors, runs the
transform, the query layer and the storage layer, and checks the SLA."

(Show `docs/ai_master_dag.mmd` rendered or the Airflow graph.)

### 1:15-2:00 — Trigger refresh #1 (deliberate retry rehearsal)

```bash
airflow dags trigger ai_master --conf '{
  "period": "2026-06",
  "scenarios": ["demand_spike", "shipment_delay"],
  "bad_rows": 5,
  "simulate_transient_failure": true
}'
```

"The `simulate_transient_failure` switch fails `validate_conf` on its first
try only. The retry policy re-runs it and succeeds. This is how we **prove**
retries are configured and visible — it is not pretending."

Switch to **AI observability** in Grafana. Point out as they appear:

- **Run timeline**: a bar for `ai_master`, nested bars for `ai_transform`,
  `ai_query`, `ai_storage_metrics`.
- **Retries panel**: one `UP_FOR_RETRY` on `ai_master.validate_conf` try 1,
  then a `SUCCESS` on try 2. Both rows come from `meta.task_event_log`.
- **Freshness**: SDI / IER / EET all catch up to 2026-06 within the window.
- **Tests**: 48 PASS across SDI / IER / EET / AI.

### 2:00-2:45 — The constellation at the end of refresh #1

Switch to Power BI **ai_360.pbix**, Overview page:

- "Pairs tracked: ~380. Medicines tracked: 63. Warehouses tracked: 6."
- "In-stock %: *(say the number shown)*. Stock value at cost:
  $*(number)*. Suggested reorder packs: *(number)*. Expiry waste risk
  packs: *(number)*."

Drill to **Action List** sorted by `ActionPriority`:

- "Each row is ONE answer per (medicine, warehouse): `Reorder now`,
  `Expedite`, `Transfer`, `Push sales`, `Reduce orders`, or
  `Quarantine & investigate`. The reason is in plain words — no need to
  reverse-engineer the CASE."

Drill to **Cold Chain & Recall**:

- "This is what only the constellation can answer. We pick batch X with a
  Major excursion. The bridge joins through `ProductionBatchID` on the sales
  fact — the M5 conformance fix — and lists the pharmacies that sold packs
  from that batch **after** the episode, with packs and net sales. The ten
  pre-existing facts cannot answer this question alone."

### 2:45-3:45 — The three variants (`ai_query`)

Open the Grafana **query_log** panel or a `psql` in the WSL terminal:

```sql
SELECT variant, question, median_ms, rows_returned, results_match
  FROM meta.query_log
 WHERE mart = 'ai' AND etl_batch_id = (SELECT max(etl_batch_id)
                                         FROM meta.query_log WHERE mart='ai')
 ORDER BY question, variant;
```

"Each of q1-q5 runs three ways: **naive** (a direct transaction-level join
that demonstrates the fan-out trap on purpose), **drill-across** (each
source reduced to the shared grain in its own CTE first, then LEFT JOINed
onto the dense spine), and **agg** (the pre-built `ai.agg_*` table). The
rows match on every variant (`results_match = true`). The speed-ups come
out at roughly 3-10x from naive to agg — and the discipline matters more
than the number: the drill-across is the one reusable pattern."

### 3:45-4:30 — Refresh #2: the SLA breach

```bash
airflow dags trigger ai_master --conf '{
  "period": "2026-07",
  "sla_breach_rehearsal": true
}'
```

"The rehearsal switch applies `config/ai_sla.yaml`'s `rehearsal_breach`
override for one run. The `check_sla` task runs at the end, compares against
the YAML, and writes one `meta.sla_log` row per check."

Switch to **AI observability**, SLA checks panel:

- "One `breached=true` row appears for the configured target. The
  dashboard's threshold line goes red. This is not a dashboard colour
  change — it is a row in Postgres that any downstream alerting (Grafana
  alerts, a webhook) can pick up."

Also point out, in the Airflow task-event panel, that **no transform runs
overlap** (M33 fix: `max_active_runs=1`), and **`fact_month_360` finished
AFTER `decision_rules`** (M35 fix: the month fact is no longer one refresh
behind).

### 4:30-5:00 — Close

"Three key points.

**One**, the constellation **adds nothing it does not need**. One new
dimension, three facts, one bridge. The ten earlier facts are untouched —
the regression test (AI-T13) on every run checks SDI, IER and EET still
pass their own 48 tests and still match their published mart.

**Two**, every threshold lives in **one file**: `config/ai_thresholds.yaml`.
The `ActionFlag` priority, the overstock horizon, the service level, the
cold-chain severity — change a number there, re-run `ai_transform`, and the
mart, the dashboards and the report move together. Nothing in SQL is
magic.

**Three**, the whole platform resets to a **provable** baseline with
`scripts/ai_reset_to_baseline.sh`. It restores a pair of backups, moves
rehearsal files aside (never deletes), and verifies with
`scripts/ai_census.py` — exit 0 only on **zero** differences across every
DuckDB and Postgres table. A refresh can therefore be rehearsed as many
times as needed without the numbers in this report drifting.

That is Milestone 5."

## Afterwards

- [ ] Stop recording. Upload to Drive. Paste the public link into
      `Milestone-5-Deliverables/Video.txt` (one line; the convention since M3).
- [ ] Append the run's `etl_batch_id`s and before/after numbers to
      `docs/milestone5_progress.md`.
- [ ] Reset to baseline again so the next viewer starts clean:
      `bash ~/pipeline/scripts/ai_reset_to_baseline.sh --confirm`.
