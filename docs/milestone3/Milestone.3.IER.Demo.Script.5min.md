# Milestone 3 — 5-minute demo video script (Phase 2: IER)

The live part is one generator refresh, **2026-03**. 2026-01 and 2026-02 are already
loaded. **Do not run 2026-03 before recording.** If you need a second take, use 2026-04.

---

## Before you press record (not in the video)

**1. In an Ubuntu terminal** (Postgres starts by itself; Airflow is already running):

```bash
source ~/pipeline/scripts/airflow_env.sh
export PYTHONDONTWRITEBYTECODE=1
airflow dags list-import-errors
for d in ier_generate ier_ingest ier_transform ier_query ier_storage_metrics; do airflow dags unpause $d; done
```

`list-import-errors` should say **No data found**.

**2. Check Power BI.** Go to Home → Transform data → Edit parameters and set
**PgServer = `localhost:5432`**, not the WSL hostname. Click Refresh once and confirm it works.

**3. Open these tabs:**
- Airflow at http://localhost:8080 (user `admin`, password in
  `~/airflow/simple_auth_manager_passwords.json.generated`), on the **Dags** page.
- Grafana at http://127.0.0.1:3000, in folder **IDA Pipeline**:
  - IER — Inventory Operations
  - IER — Query Performance
  - IER — Storage
  - IER — Data Quality
- `docs/ier_star_schema.png`
- Power BI with `ier_inventory.pbix`, on page 1.

**4. Paste this counts command into the terminal** (don't run it yet):

```bash
psql "postgresql://ida_user:ida_pass@localhost/ida_staging" -c "SELECT
  (SELECT count(*) FROM mart_ier.\"FactManufacturingBatch\") AS batches,
  (SELECT count(*) FROM mart_ier.\"FactShipmentLine\")       AS shipment_lines,
  (SELECT count(*) FROM mart_ier.\"FactInventorySnapshot\")  AS lot_days,
  (SELECT max(d.\"FullDate\") FROM mart_ier.\"FactInventorySnapshot\" f
     JOIN mart_ier.\"DimDate\" d ON d.\"DateKey\" = f.\"SnapshotDateKey\") AS latest_snapshot,
  (SELECT count(*) FROM ods.rejected_rows
     WHERE source_table LIKE 'ods.manufactur%' OR source_table = 'ods.warehouse') AS ier_rejects;"
```

Expected now: **601 · 1,071 · 120,304 · 2026-02-28 · 6**.

---

## The script (5:00)

### 0:00–0:25 — Intro
**Show:** the star schema image.

**Say:** "Phase 1 answered *what sells*. Phase 2, IER, answers *what we're holding, what's
about to expire, and what we need to re-order*. It adds three new source files:
manufacturing, plant-to-warehouse deliveries, and a daily warehouse lot snapshot. They run
on the same Airflow, the same Postgres and the same DuckDB file, and they reuse Phase 1's
medicine, date and location dimensions."

### 0:25–0:45 — Before numbers
**Do:** run the counts command.

**Say:** "Right now the mart runs to the 28th of February: 601 manufacturing batches, 1,071
shipment lines and about 120 thousand lot-days. Watch these numbers."

### 0:45–1:00 — Start the live refresh
**Do:**

```bash
airflow dags trigger ier_generate --conf '{"period": "2026-03", "bad_rows": 3}'
```

**Say:** "This generates March 2026, with three deliberately bad rows, one per file, to
prove validation works."

### 1:00–1:50 — The model (while it runs)
**Show:** the star schema image.

**Say:** "The model is a fact constellation: four facts of three types.
- Manufacturing batches and shipment lines are **transactions**.
- The daily lot snapshot is a **periodic snapshot**.
- The shipment line is also an **accumulating snapshot**. Its last milestone, 'stocked', is
  filled in by a later refresh.

Medicine is reused with its SCD2 history, so a 2024 lot reads its 2024 prescription class."

**Show:** the Airflow **Dags** page.

**Say:** "Generate has triggered ingest. When ingest lands, transform starts on its own,
and after it come the query benchmark and the storage census."

### 1:50–2:50 — Grafana (while transform runs)
**IER Query Performance:**
"Every dashboard query runs twice, on the raw facts and on the pre-aggregates. The
stock-cover question takes about **2 seconds raw and 9 milliseconds** from the aggregate. The
other three were already fast, and we report that honestly. We also tried Parquet:
smaller on disk, but slower at this size, and we published that too."

**IER Storage:**
"The ODS keeps the raw text, so a failed row can be re-read and GTIN leading zeros
survive. The mart is typed and much more compact per row."

**IER Data Quality:**
"Every validation rule is logged on every run. Bad rows go to quarantine; they're never
silently dropped."

### 2:50–3:20 — The test gate
**Show:** Airflow → `ier_transform` → its grid (all green, or still running).

**Say:** "Before anything is published, 25 model tests run in this one gate task:
referential integrity, grain uniqueness, the stock balance identities, row counts in
Postgres equal to DuckDB, and a check that Phase 1 is unchanged. If any test fails, nothing
is published."

> If transform is still running, keep talking about the tests and wait. It takes 1–2 minutes.

### 3:20–3:45 — After numbers
**Do:** run the counts command again, once `ier_transform` is green.

**Say:** "The snapshot moved to the 31st of March. There are new batches, new shipment lines,
about four thousand new lot-days, and the rejects went up by three: the three bad rows,
quarantined."

### 3:45–4:35 — Power BI
**Do:** Home → **Refresh**, then show page 1, **Stock Health**.

**Say:** "Power BI reads the same mart. After the refresh the 'as of' date in the sidebar
says March, and the cards follow: on-hand packs, value at cost, stockouts and pairs at risk.
The filters on the left are checkbox lists, so you can pick any warehouses or classes."

**Do:** go to page 3, **FEFO Compliance**.

**Say:** "Two FEFO numbers sit side by side. The warehouse system reports about **96%**;
ours is about **50%**. The WMS counts days when only one lot was in stock, where
first-expiry-first-out can't be broken. We only count days with a real choice, and we're
stricter. We show both and don't overwrite the source's number."

### 4:35–5:00 — Close
**Say:** "One pipeline, two marts, one set of shared dimensions. Phase 1 still passes all of
its 19 tests. Everything shown is reproducible: the reset script takes IER back to the
baseline, and the generator is seeded by month, so the same refresh gives the same numbers."

---

## If something goes wrong on camera

| Problem | What to do |
|---|---|
| `ier_generate` says the period already exists | Use `"period": "2026-04"`. Nothing else changes. |
| A DAG stays grey or queued | It's paused. Toggle it on in the Dags list. |
| Power BI says "connection refused" | PgServer isn't `localhost:5432`, or Ubuntu stopped. Open an Ubuntu terminal and refresh again. |
| `ier_transform` fails | Say "the gate caught it — that's the point", then open the failed task's log. |
| A Grafana panel is empty | The storage census hasn't run yet for this refresh. Keep talking; it fills in a minute. |
