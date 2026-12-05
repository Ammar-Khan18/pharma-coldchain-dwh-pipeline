# Milestone 3 — video / live-demo script (Phase 2: IER)

**Target length 8 minutes.** What to open, what to click, what to say. The highlight is a
live generator refresh (**2026-03**) that makes the warehouse, the Grafana dashboards and the
Power BI report visibly move. Refreshes **2026-01 and 2026-02 are already loaded**, so the
live one is **2026-03 — do not run it beforehand.**

All tables and columns are PascalCase and quoted in SQL (`FactInventorySnapshot`,
`DimWarehouse`, …). Everything runs in WSL2 Ubuntu; Power BI runs on Windows.

---

## Pre-flight (≈10 minutes before recording)

```bash
sudo service postgresql start
sudo systemctl start grafana-server
source ~/ida-project/.venv/bin/activate
export PYTHONDONTWRITEBYTECODE=1                 # stale .pyc on WSL/DrvFS bites
find ~/pipeline -name __pycache__ -type d -prune -exec rm -rf {} +
airflow dags reserialize
airflow scheduler & airflow api-server & airflow dag-processor &
```

- [ ] `airflow dags list-import-errors` → **"No data found"**.
- [ ] All five `ier_*` DAGs **and** all five `sdi_*` DAGs unpaused (`airflow dags list`).
- [ ] The Airflow pool `duckdb_writer` exists with **1 slot**:
      `airflow pools get duckdb_writer`. Without it two DAGs can race for the one DuckDB file.
- [ ] `landing/` empty, `archive/` fine, the chain idle.
- [ ] `meta.generation_log` for `mart='ier'` shows **only 2026-01 and 2026-02**.
- [ ] **Power BI data source** points at the WSL IP, not `localhost` (`hostname -I`) — Power BI
      runs on Windows and a second Postgres on Windows owns port 5432. Re-point and test.
- [ ] Browser tabs: the 5 IER Grafana dashboards, the 4 SDI ones (for the "Phase 1 still
      works" beat), the Airflow UI, the Power BI report.
- [ ] Two terminals: one for the counts command, one for the trigger.

**Counts command** (copy-paste — these are the numbers that will move):

```bash
psql "postgresql://ida_user:ida_pass@localhost/ida_staging" -c "SELECT
  (SELECT count(*) FROM mart_ier.\"FactManufacturingBatch\") AS mfg_batches,
  (SELECT count(*) FROM mart_ier.\"FactShipmentLine\")       AS shipment_lines,
  (SELECT count(*) FROM mart_ier.\"FactInventoryReceipt\")   AS receipts,
  (SELECT count(*) FROM mart_ier.\"FactInventorySnapshot\")  AS lot_days,
  (SELECT max(d.\"FullDate\") FROM mart_ier.\"FactInventorySnapshot\" f
     JOIN mart_ier.\"DimDate\" d ON d.\"DateKey\" = f.\"SnapshotDateKey\") AS latest_snapshot,
  (SELECT count(*) FROM ods.rejected_rows
     WHERE source_table LIKE 'ods.manufactur%' OR source_table = 'ods.warehouse') AS ier_rejects;"
```

<!--BEFORE-NUMBERS-->

> **A bare `ier_ingest` with an empty `landing/` does nothing** — no files, no mapped task
> expansions, no Asset, no cascade. That is why the demo starts with the **generator**, which
> writes the three files and then triggers `ier_ingest` itself.

---

## Timeline (8:00)

### 0:00–0:45 — What Phase 2 is for
- Open the README architecture diagram, **Phase 2** section.
- *"Phase 1 answered what sells. Phase 2 answers what we are holding, what is about to expire,
  and what we have to re-order."* Three new source files — manufacturing, plant-to-warehouse
  deliveries, and a daily warehouse lot snapshot — 113,744 rows, joined to the **same**
  conformed `DimMedicine`, `DimDate` and `DimLocation` Phase 1 already built.
- Point at the one-line punch: *"Same Airflow, same Postgres, **same DuckDB file**, new schema.
  Phase 1 still passes all 19 of its own tests, unchanged."*

### 0:45–1:45 — The model
- Open `docs/ier_star_schema.png` (or the `Star.Schema` sheet of the DWH workbook).
- *"Four facts, three fact types — a **constellation**, not one wide table."* Name them:
  manufacturing batch and shipment line are **transactions**; the daily lot snapshot is a
  **periodic snapshot**; and `FactShipmentLine` is an **accumulating snapshot** —
  dispatch → promised → actual delivery → **stocked**, where the fourth milestone is filled in
  by a *later* refresh. *"That update is the only non-append write anywhere in the mart, and
  you will watch it happen in a minute."*
- Two sentences on the dimensions: `DimMedicine` is reused **as-is** with a point-in-time SCD2
  join, so a 2024 lot reads its 2024 prescription class; `DimStorageZone` is an **outrigger**
  (zone → warehouse → location); two **junk dimensions** collapse 14 low-cardinality flags.

### 1:45–3:00 — The warehouse and the dashboards as they stand
Walk the five IER Grafana dashboards:
- **Inventory Ops** — on-hand packs, value at cost, stockout days, near-expiry value.
  *"One stockout day and four warehouse-medicine pairs at risk, out of 120 tracked."*
- **Storage** — ODS **104 MB for 113,744 text rows** against `mart_ier` **60.8 MB for 413,852
  typed rows**. *"Raw text is the price of keeping the leading zero on a GTIN-14 and of being
  able to re-read a row that failed validation."*
- **Query Performance** — the raw-vs-aggregate bars. *"The stock-cover question is **82×**
  faster off the pre-aggregate; the other three were already cheap, and we say so."*
  Point at the Parquet panel: *"7× smaller on disk, but slower to query at this size — 36
  files of per-file overhead beats any partition pruning. We published the result as measured."*
- **Data Quality** — 49 rules, every one logged every run, rejects quarantined.
- **Batch Ingestion** — 100% success, load duration per file.
- Then click to a **Phase 1** dashboard: *"And nothing here moved. The Phase-2 run ids all
  start with `ie`, and every Phase-1 panel filters them out."*

### 3:00–3:30 — Capture the "before" numbers
- Run the **counts command**. Read the four fact counts and the latest snapshot date out loud:
  *"Watch these."*

### 3:30–5:30 — The live refresh
```bash
airflow dags trigger ier_generate \
  --conf '{"period": "2026-03", "bad_rows": 6}'
```
While it runs, explain the **oversampling strategy**:
- *"Manufacturing and deliveries are **bootstrap-resampled** from the same month of last year —
  every cost, quantity and flag comes from a real row; only identifiers and dates move, and
  every derived field is recomputed so the identities still hold."*
- *"The warehouse file **cannot** be resampled: its rows have to chain, opening equals
  yesterday's closing inside a lot, and the balance identities have to hold on every row. So it
  is **simulated day by day** — open lots carry forward at their own measured depletion rate,
  every delivered line opens a new lot on its delivery date, and each row is built from the
  identities rather than copied."*
- *"And six deliberately bad rows, one per validation rule, to prove the rejects work."*
- In the **Airflow UI**, watch the cascade: `ier_generate → ier_ingest → ier_transform →
  { ier_query, ier_storage_metrics }`. Point at the single serialised `duckdb_writer` task slot.
- **The accumulating-snapshot moment.** When `ier_transform` reaches `fefo_measures`, run:
  ```bash
  psql "postgresql://ida_user:ida_pass@localhost/ida_staging" -c "SELECT
    \"ShipmentID\", \"ShipmentLineNumber\", \"DispatchDateKey\", \"ActualDeliveryDateKey\",
    \"StockedDateKey\", \"StockedFlag\", \"DaysDispatchToStocked\"
  FROM mart_ier.\"FactShipmentLine\"
  WHERE \"StockedFlag\" = 'Y' ORDER BY \"StockedDateKey\" DESC LIMIT 5;"
  ```
  *"These rows were written by an earlier refresh with no stocked date. This run filled the
  fourth milestone in and computed dispatch-to-stocked days. That is what an accumulating
  snapshot is for."*
- **The test gate.** Point at `assert_all_tests`: *"25 model tests — referential integrity,
  grain uniqueness, the balance identities, a 1:1 lot-to-shipment-line check, FEFO
  applicability, no gaps in the dense spine, Postgres row counts equal to DuckDB, and a
  Phase-1 regression check. One task fails the whole DAG if any of them fails. The second
  rehearsed refresh **did** fail this gate, and that is how we found a generator bug."*

### 5:30–6:45 — Show the change
- Re-run the **counts command** and read the deltas: new manufacturing batches, new shipment
  lines, new lots, roughly **+3,900 lot-days**, and the latest snapshot date moves to
  **2026-03-31**. `ier_rejects` goes up by **6**.
- Show the newly created lots:
  ```bash
  psql "postgresql://ida_user:ida_pass@localhost/ida_staging" -c "SELECT
    r.\"WarehouseLotID\", w.\"WarehouseName\", r.\"ReceivedQuantityPacks\",
    round(r.\"ValueAtCostUSD\"::numeric,2) AS value_usd
  FROM mart_ier.\"FactInventoryReceipt\" r
  JOIN mart_ier.\"DimWarehouse\" w ON w.\"WarehouseKey\" = r.\"WarehouseKey\"
  ORDER BY r.\"ReceiptDateKey\" DESC, r.\"WarehouseLotID\" DESC LIMIT 5;"
  ```
- Refresh **Grafana** — the Inventory Ops KPIs and the storage coverage both step to March.
- Refresh **Power BI** (Import mode → *Refresh*) and show page 1, **Stock Health**: the month
  slicer now offers 2026-03 and the cards follow it.

### 6:45–7:30 — The two FEFO numbers
- Open Power BI page 3, **FEFO & Compliance**, or the `v_ier_fefo_month` view.
- *"The source file ships its own FEFO compliance flag at 96–98%. Ours says 44–54%. Both are
  on the page, side by side, and here is why they differ: the source flag counts days when the
  warehouse held one lot or none, where first-expiry-first-out is undefined — ours only counts
  days with two or more lots in stock, which is 12 to 34% of days — and our test is stricter,
  it marks parallel picking from two lots on the same day as non-compliant."*
- *"We did not replace the source number with ours. Quietly overwriting a measure the warehouse
  staff recognise is how a mart loses their trust."*

### 7:30–8:00 — Close
- *"One pipeline, two marts, one set of conformed dimensions. Phase 2 added 9 dimensions, 4
  facts, 4 aggregates, 49 validation rules and 25 model tests, and changed exactly one line of
  Phase 1 — putting its DuckDB tasks in the shared writer pool."*
- *"Everything you saw is reproducible: `scripts/ier_reset_to_baseline.sh --confirm --reseed`
  takes it back to the baseline, and the three commands in the README build it again."*

---

## If something goes wrong on camera

| Symptom | Say this, then do this |
|---|---|
| `ier_transform` fails on `validate` | *"The gate caught it — that is the point."* Open `ods.rejected_rows` and show the quarantined row. |
| A DuckDB `IO Error: Could not set lock` | Another DuckDB task is still holding the file. `airflow pools get duckdb_writer` → wait for the slot. Never delete the `.wal`. |
| Power BI cannot connect | The WSL IP changed. `hostname -I`, re-point the source, refresh. |
| Grafana panel empty | The census has not run for this refresh yet; trigger `ier_storage_metrics` and carry on talking. |
| `ier_generate` says a period already exists | You ran 2026-03 before the demo. Use **2026-04**; nothing in the script depends on the month. |

---

## Deliverables to have on screen at least once

`Milestone.3.IER.DWH.Excel.xlsx` (the design workbook) · `Milestone.3.IER.BI.Excel.xlsx`
(the BI dynamics) · `Milestone.3.IER.DWH.Report.pdf` · the 5 Grafana dashboards · the 4-page
Power BI report · the Airflow grid with all five `ier_*` DAGs green.
