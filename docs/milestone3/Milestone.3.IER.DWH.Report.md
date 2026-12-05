# Milestone 3 Report — Phase 2: Inventory, Expiry & Replenishment (IER) Data Mart

**Intelligent Data Architectures, Fall 2026**  
Ammar Khan (ERP 29296) · Sumaiya Batool (ERP 29295) · Zainab Irfan (ERP 29091)  
Repository: `pharma-coldchain-dwh-pipeline`

Phase 1 answered *what sells*. Phase 2 answers *what we are holding, what is about to expire,
and what we have to re-order* — from `02_manufacturing_data`, `03_manufacturer_delivery_data`
and `04_warehouse_data`, 113,744 source rows in all, joined to the conformed `DimMedicine`,
`DimDate` and `DimLocation` the first phase already built. The mart runs on the same Airflow
instance, the same Postgres database and the **same DuckDB file** as Phase 1, in its own
schema, and the Phase-1 pipeline still passes all 19 of its own tests unchanged.

---

## 1 · The stack

```
 3 CSV feeds ──► Postgres ODS ──► DuckDB  ier  schema ──► Postgres mart_ier ──► Power BI
  02 / 03 / 04     all TEXT        9 dims + 4 facts         8 BI views          4 pages
                   + rejects       + 4 aggregates           + bi_reader         + Grafana ×5
```

One DuckDB file, two schemas: `sdi` (Phase 1) and `ier` (Phase 2). The conformed dimensions
are **shared, not copied** — `ier` reads `sdi."DimMedicine"`, `sdi."DimDate"` and
`sdi."DimLocation"` directly, which is what makes them conformed rather than merely similar.
Publishing copies them into `mart_ier` so a BI tool sees one self-contained schema.

Because both phases now write to one file and DuckDB allows a single writer, **every
DuckDB-writing task in both phases runs in one Airflow pool, `duckdb_writer`, with one slot.**
That is a one-line change to Phase 1 and the only change Phase 1 needed.

[SCREENSHOT: Airflow grid view showing ier_generate → ier_ingest → ier_transform → ier_query, all green]

---

## 2 · Problem-solving approach for the warehouse (requirement b)

**1 — Profile the data before designing anything.** Every number in the design came out of a
profiling pass over 02/03/04, written up in `docs/milestone3_discovery.md`. It is what found
the four things that would otherwise have been discovered in production: `04` is a **sparse**
snapshot (a lot appears only on days it held stock); `ExpiryDate` reaches **2029-01-05**, four
years past the Phase-1 `DimDate` ceiling; `DelayReason`, `DeviationCategory` and
`DeliveryExceptionReason` hold the **literal string `None`**, not an empty cell; and the IER
data ends **2025-12-31**, five months behind the SDI data.

**2 — Let the grain dictate the fact type.** Four facts, three types. Manufacturing batches
and shipment lines are transactions. The daily lot snapshot is a **periodic snapshot**.
`FactShipmentLine` is an **accumulating snapshot**: dispatch → promised → actual delivery →
stocked, and the fourth milestone is filled in by a *later* refresh, which is the only
non-append update anywhere in the mart.

**3 — Sparse data needs a dense companion.** A stockout in `04` is the **absence** of a row,
so no query over the fact can count stockout days. We never sum a stock balance across dates;
instead the query layer builds a dense warehouse × medicine × day spine in `agg_wh_med_day`
(195,722 rows against the fact's 112,184) and detects stockouts there.

**4 — Every threshold in one file.** Days of cover, the overstock ceiling, the expiry buckets
and the FEFO applicability rule live in `config/ier_thresholds.yaml`, loaded into a DuckDB
table that *both* the raw and the aggregate query variants read. No threshold is typed into
SQL twice. The one threshold that depends on the data — the stockout risk horizon — is
**computed** as the median actual lead time (2 days on the baseline) and clamped.

**5 — Publish both numbers when the source disagrees with you.** Where `04` ships its own
`FEFOComplianceFlag`, we carry it through unchanged **and** compute our own, publish both and
explain the gap (§5). Silently replacing a source measure with a better one is how a warehouse
loses the trust of the people who work in it.

---

## 3 · Implementation problems and solutions (requirement a)

| Layer | Problem | Solution |
|---|---|---|
| Ingestion | The landing zone is shared, so `sdi_ingest` would have failed the moment an IER file landed beside a Phase-1 one — `detect_source` raised on an unknown prefix. | `files_for_mart()` splits a file list into *mine / another mart's / unrecognised*; each ingest DAG takes only its own and logs the rest. `mart_of()` never raises. |
| Transform | Closing the accumulating snapshot's fourth milestone needs `FactShipmentLine` × `FactInventorySnapshot` × `DimDate`, and DuckDB refuses an `UPDATE … FROM` that joins a second table **and** references the update target inside that join. | Resolve the milestone date into a staging table first, so the `UPDATE` joins one complete relation; recover the dispatch date from the key itself (`DateKey` is `YYYYMMDD` by construction) instead of joining `DimDate` again. |
| Observability | Adding a `mart` column quietly broke the honesty of the **graded Phase-1 dashboards**: their panels read `meta.query_log` / `storage_snapshot` / `batch_log` / `dq_log` with no mart filter, and the storage panels pick the *latest* `etl_batch_id` — which would now have been an IER census. | All 24 Phase-1 panel queries were given the mirror-image filter (`mart = 'sdi'`, or `etl_batch_id NOT LIKE 'ie%'` where there is no mart column), **including the inner subqueries** that find the latest batch. Phase 2 is additive at the data level and invisible at the dashboard level. |
| Serving | The first publish of `mart_ier` failed with `function round(double precision, integer) does not exist`. DuckDB's `round(<double>, 2)` returns a DOUBLE, so the published column is `double precision` — and Postgres has only `round(numeric, int)`. The same expression worked in the mart and failed one layer later. | Cast before rounding in the BI view: `ROUND((a - b)::numeric, 2)`. Every `round()` in a view over a published DuckDB double needs it. |
| DAGs | `ier_storage_metrics` failed with `AttributeError: module 'ier_storage_metrics' has no attribute 'snapshot'`. Airflow imports a DAG file as a top-level module under its own file name, so `import ier_storage_metrics` inside `dags/ier_storage_metrics.py` imported **the DAG itself**. | The library was renamed `ingestion/ier_storage_census.py`, with the reason recorded in both files. A library must never share its name with the DAG that imports it. |
| Census | The first storage census reported `ods.manufacturing` at **1,560** rows — 561 + 999. The domain classifier tested `"manufactur" in table` before the delivery test, and the ODS table for `03` is `manufacturer_delivery`. A plausible number, silently wrong. | Test delivery first and match `manufacturer_delivery` explicitly. The census now reports 561 / 999 / 112,184 separately. |
| Query layer | A trailing-window average must use a **configured** window length, but DuckDB requires literal frame boundaries in `RANGE BETWEEN … PRECEDING`. | Replace the window function with a self-join on the dense series: `date_diff('day', w.d, d.d) BETWEEN 0 AND (SELECT trailing_days FROM thr) - 1`. A join condition may read the config table, so no number is typed into the SQL. |
| Generator | The second rehearsed refresh **failed a model test**: two shipment lines had two warehouse lots each. The `--bad-rows` injector copies a real row and corrupts one field, giving it a fresh order id but **keeping the copied `ProductionBatchID`** — and because the ODS is append-only it keeps rejected rows, so a generator query that joins delivery lines to manufacturing on the batch id **fanned every line waiting on the dock out into two lots**. | Three fixes: a bad row now gets a fresh value for *every* business key it carries; the generator's join reads a de-duplicated subquery, so it cannot fan out even against an older ODS; and the lot-opening loop keeps a `seen` set, so one delivery line can only ever open one lot. |
| Generator | The first re-run of that fix *looked* right but was silently wrong: a one-character SQL quoting slip made both refreshes print `state: ODS unreadable …; falling back to the baseline CSVs` and regenerate from the baseline's own end instead of from the warehouse. | `load_state()` no longer wraps the whole ODS read in one `try/except`. Once the ODS is known to hold history, a query error **stops the run**. A fallback that hides an error is worse than the error. |
| Validation | Rehearsing on a second machine, the `2026-02` refresh **doubled** the quarantine (`ods.rejected_rows` 3 → 6) and the B1 / D1 / W3 rule counts, with no new bad rows to explain it. `ier_10_validate.sql` treats "not yet in the fact" as *new*, and a rejected row never reaches the fact — so the same bad row was rejected and counted again on every later run. | `new_rows` also excludes rows already quarantined, matched on **natural key + the ingest batch that loaded the row** (`raw_row->>'etl_batch_id'`). The key alone is not enough: B1 / D1 bad rows have an *empty* key, and matching `''` would have silently dropped every future empty-key row instead of rejecting it. |
| Generator | On that second machine, `ier_generate` for `2026-02` crashed with `month must be in 1..12, not 13`. It reads its carry-forward state from the append-only ODS, which still held `2026-01`'s deliberately bad row (`SnapshotDate = '2026-13-45'`, rule W3); the date regex accepted it and it won `max(SnapshotDate)`. | Carry-forward state (last date, open lots, pending lines) is built only from rows that **passed validation**: a valid date (`pg_input_is_valid`) and not quarantined, same key + batch match. Identifier sequences still read every row, so new ids never collide with rejected ones. The same root cause as the fan-out above: the ODS keeps rows the warehouse refused. |
| Query layer | `ier_query` failed on a refresh with `base and agg variants disagree`: average days of cover 397.73 vs 397.72. The base query averages depletion with a self-join, the aggregate with a window function; a different float summation order moved one value across a rounding boundary, and the check compared floats exactly. | Keys, counts and DECIMAL money are still compared exactly; floats with a 0.011 tolerance. Left as it was, the check would have failed at random, possibly during the live demo. |
| Observability | Two IER Grafana panels ("Rows in the IER ODS", "Rejected rows by source and rule") showed `permission denied for schema ods`. They queried `ods.*`, which the read-only `bi_reader` login deliberately cannot see. | Both read `meta.*` instead: ODS rows = `sum(rows_loaded)` of successful IER loads in `meta.batch_log` (equal, because the ODS is append-only), and rejections from `meta.dq_log`. The access rule stays as it is. |

> **What these had in common.** Seven of the thirteen were *quiet*: a plausible number, a
> dashboard that still rendered, a file that still parsed. The ones that cost the most time
> were not typos but **assumptions about a neighbouring layer**: that the ODS holds only valid
> rows (three separate bugs), and that a shared landing zone is harmless. All were caught by a
> test or a rehearsal, not by reading the code, and four only by rehearsing a second time on a
> clean machine.

---

## 4 · The model

![IER star schema](../docs/ier_star_schema.png)

**Four facts.** `FactManufacturingBatch` (transaction, 1 row per manufacturing order),
`FactShipmentLine` (accumulating snapshot, 1 row per shipment line),
`FactInventoryReceipt` (transaction, 1 row per lot at its first receipt) and
`FactInventorySnapshot` (periodic snapshot, 1 row per lot per day) — a **fact constellation**
sharing conformed dimensions rather than one wide fact.

**Nine dimensions.** Conformed and shared from Phase 1: `DimMedicine` (SCD Type 2, joined
**point-in-time** so a 2024 lot reads its 2024 prescription class), `DimDate` (playing **13
date roles** across the four facts) and `DimLocation`. New: `DimWarehouse`,
`DimStorageZone` (an **outrigger**: zone → warehouse → location), `DimPlant`, `DimCarrier`,
`DimBatch` (Type 0 — a batch's identity, expiry and unit cost never change once released) and
two **junk dimensions** collapsing 14 low-cardinality flags into observed combinations.
Every dimension carries a **−1 Unknown** member, and `'None'` strings are normalised to NULL
and then to an explicit `'N/A'` member, so a missing reason is never a dimension value.

**Measure types are declared, not assumed.** Quantities received, shipped, damaged and expired
are additive. Stock balances (opening, closing, available, reserved, quarantine) are
**semi-additive**: additive across lots and warehouses, never across dates. Yield, days of
cover, picking accuracy and compliance percentages are **non-additive** and are re-derived at
every grain. `ValueAtCostUSD` is quantity × `CostPerReleasedPackUSD` from `02`, carried on
`DimBatch`, so every value-at-risk figure in the mart traces to a manufacturing cost.

**Data quality.** 49 rules across the three files — REJECT quarantines the row in
`ods.rejected_rows` and it never reaches the mart; WARN loads the row and tallies the rule in
`meta.dq_log`. The transform then runs **25 model tests** (referential integrity, grain
uniqueness, the balance identities, the 1:1 lot↔line mapping, FEFO applicability, dense-spine
continuity, mart-vs-Postgres row equality and a Phase-1 regression check) and a single gate
task fails the DAG if any one of them fails.

---

## 5 · Two numbers for FEFO — and why we published both

`04` ships a `FEFOComplianceFlag`. We kept it **and** computed our own. They disagree sharply:

| Warehouse | Source compliance | Our computed compliance | Days where FEFO is applicable |
|---|---:|---:|---:|
| WH001 – WH004 | 96.3 % – 98.0 % | 43.9 % – 54.1 % | 11.7 % – 33.7 % |

Two causes, both real. First the **denominator**: the source flag is `'Y'` on days when the
warehouse held 0 or 1 lots of that medicine, where first-expiry-first-out is undefined — our
measure only counts a day where **two or more lots** were in stock, which is 12–34 % of days.
Second the **test**: ours asks whether the lot picked that day was the earliest-expiring lot
in stock, and marks parallel picking from two lots on the same day as non-compliant, which the
source flag does not. Neither number is wrong; they answer different questions. The mart
publishes both, plus the applicable-day share, so the warehouse manager can see which.

---

## 6 · Query optimisation and storage

Four business questions, each written twice — once against the raw facts, once against a
pre-aggregated table — with `verify_variants_match()` asserting both return **the same rows** (keys, counts and money exactly; floats within 0.011)
before anything is timed. 5 repetitions each, logged to `meta.query_log`:

| Widget | Raw (ms) | Aggregate (ms) | Speed-up |
|---|---:|---:|---:|
| i1 Stock cover & status | 981.65 | 11.93 | **82.3 ×** |
| i2 Near-expiry value at risk | 20.35 | 11.72 | 1.74 × |
| i3 FEFO compliance | 26.93 | 6.34 | 4.25 × |
| i4 Supply pipeline | 11.81 | 7.64 | 1.55 × |

The 82× is the dense-spine question: the raw variant has to *construct* the missing days
before it can count them. The other three were already cheap, and saying so is part of the
result — a pre-aggregate is worth building where the question is expensive, not everywhere.

| Layer | Rows | Size |
|---|---:|---:|
| `ods` (raw, all TEXT) | 113,744 | 104.00 MB |
| `mart_ier` (published, typed) | 413,852 | 60.79 MB |
| Parquet partitions of the snapshot fact | 36 files | 3.85 MB |

The ODS is **1.7× bigger than the published mart while holding a quarter of the rows**, because
every column is `TEXT` — the price of keeping leading zeros on GTIN-14, SSCC-18 and GLNs, and
of being able to re-read a row that failed validation. The Parquet copy of the snapshot fact is
3.85 MB against 27.01 MB for the same rows in Postgres: **7× smaller**. Partition pruning,
however, made the *query* slower here (30.92 ms against 8.55 ms for the single table) — at
112,184 rows the per-file overhead of 36 files outweighs any pruning, and we published that
result rather than hiding it.

![Grafana — IER Query Performance: average base vs aggregate time per widget, IER queries logged, error rate 0 %, and the DuckDB-table vs Parquet-partition comparison](screenshots/grafana_ier_query_perf.jpg)

*Figure: IER Query Performance dashboard. The timings come from a later `ier_query` run than the
table above (54 logged queries, 0 % errors), so the absolute times are different, but the pattern
is the same: the stock-cover widget is the only expensive raw query.*

![Grafana — IER Storage: storage share by source domain, rows per layer, mart_ier size 60.8 MB, Parquet partitions 3.84 MB](screenshots/grafana_ier_storage.jpg)

*Figure: IER Storage dashboard on the baseline census: 414 K rows in DuckDB and in `mart_ier`,
114 K in the ODS, 36 Parquet files; `mart_ier` is 60.8 MB and the Parquet copy 3.84 MB.*

---

## 7 · Oversampling strategy and the refresh rehearsal

`04` cannot be resampled the way Phase 1's sales file was: its rows must **chain**
(`Opening(day) = Closing(previous day)` within a lot) and satisfy the balance identities on
every row. So `02` and `03` are **bootstrap-resampled** from the same month-of-year — every
cost, quantity and flag comes from a real row, only identifiers and dates move, and every
derived field is recomputed — while `04` is **simulated day by day**: open lots are carried
forward at their own measured trailing depletion rate, each delivered shipment line opens a new
lot on its actual delivery date, and every row is *built* from the identities rather than
copied. Identifier sequences continue from the ODS, so nothing collides, and the seed defaults
to `int(YYYYMM)`, so a period regenerates byte-identically.

**The rehearsal.** `scripts/ier_reset_to_baseline.sh --confirm --reseed` back to empty, the
baseline load, then `2026-01` and `2026-02` end to end — generate, ingest, transform, query,
census. **All 25 model tests passed on all three loads**, and Phase 1 was untouched throughout
(`mart.FactPharmacySales` 567,985 and `mart.FactHospitalDemand` 30,996 before and after).

| | Baseline | After `2026-01` | After `2026-02` |
|---|---:|---:|---:|
| `ods.manufacturing` | 561 | 586 (+25) | 603 (+17) |
| `ods.manufacturer_delivery` | 999 | 1,042 (+43) | 1,073 (+31) |
| `ods.warehouse` | 112,184 | 116,443 (+4,259) | 120,304 (+3,861) |
| `FactManufacturingBatch` | 561 | 585 (+24) | 601 (+16) |
| `FactShipmentLine` | 999 | 1,041 (+42) | 1,071 (+30) |
| `FactInventoryReceipt` (lots) | 964 | 1,006 (+42) | 1,041 (+35) |
| `FactInventorySnapshot` (lot-days) | 112,184 | 116,443 | 120,304 |
| Latest snapshot date | 2025-12-31 | 2026-01-31 | 2026-02-28 |
| Rows quarantined in `ods.rejected_rows` | 0 | 2 | 4 |
| Model tests passed | 25 / 25 | 25 / 25 | 25 / 25 |

Row counts reconcile exactly: **new ODS rows = fact rows loaded + rows rejected** on every file
of every refresh (25 = 24 + 1, 43 = 42 + 1, 4,259 = 4,259 + 0 for `2026-01`). The lot counts
show the hand-over working: `2026-01` carried 133 open lots forward and opened 42 new ones, **35
of them for shipment lines that were already on the dock** when the baseline ended; `2026-02`
carried 139 forward and opened 35 (33 from the dock). After both refreshes the ODS holds 121,980
rows in 105.14 MB, `mart_ier` 447,610 rows in 65.43 MB, and the Parquet copy 38 files in 4.12 MB.

**Second machine.** The same rehearsal was repeated from a clean reset on a second laptop,
with the four fixes at the end of §3. The fact tables came out identical (561 → 585 → 601
batches, 999 → 1,041 → 1,071 shipment lines, 112,184 → 116,443 → 120,304 lot-days), 25 / 25
tests passed on every load, and the quarantine grew by exactly one row per file per refresh
(0 → 3 → 6) instead of doubling. Because the generator is seeded by period, the demo
reproduces these numbers.

![Grafana — IER Batch Ingestion: rows and load duration per source file, 100 % batch success, 114 K rows in the IER ODS, last IER pipeline runs](screenshots/grafana_ier_batch.jpg)

*Figure: IER Batch Ingestion dashboard after the baseline load: 112 K / 999 / 561 rows from
`04` / `03` / `02`, every batch successful. `04` takes 21.3 s of the load.*

![Grafana — IER Data Quality: 0 rows rejected, 5.41 K rows warned, 48 rules evaluated, per-rule checked/failed counts](screenshots/grafana_ier_data_quality.jpg)

*Figure: IER Data Quality dashboard on the baseline: no rows rejected, 5.41 K WARN hits, 48 rules
evaluated. On the baseline data, only WARN rules fire.*

---

## 8 · The BI layer

Power BI reads the eight `mart_ier` BI views through the read-only `bi_reader` login. The report
has four pages, one for each business question, and every page shows the latest snapshot
(31 Dec 2025 on the baseline). Grafana has five operational dashboards for the pipeline itself:
the four in §6–7 and Inventory Operations below.

![Power BI — page 1, Stock Health: on-hand packs, value at cost, stocked-out pairs, at-risk pairs, stockout days per day from the dense aggregate](screenshots/ier_p1_stock_health.png)

*Page 1, Stock Health. 683,906 packs on hand, worth $1,408,726 at cost. One warehouse × medicine
pair is stocked out and four have less cover than the replenishment lead time. The stockout trend
reads the dense `agg_wh_med_day` (§2, point 3).*

![Power BI — page 2, Near-Expiry Risk Matrix: value, packs and lots expiring within 90 days, daily trend and action list](screenshots/ier_p2_expiry_risk.png)

*Page 2, Expiry Risk. $11,267 (4,085 packs in 9 lots) expires within 90 days. Almost all stock is
in the > 90-day bucket. The action list is the 0–30 and 31–60 day rows.*

![Power BI — page 3, FEFO Compliance: WMS-reported vs computed compliance by month and by warehouse](screenshots/ier_p3_fefo.png)

*Page 3, FEFO Compliance. This page shows both numbers from §5: 96.43 % reported by the WMS,
50.03 % computed, a 46.40-point gap. Only 25.3 % of lot-days had a real choice of lot.*

![Power BI — page 4, Replenishment & Supply Pipeline: batches released, packs shipped, on-time %, lead time by plant and warehouse](screenshots/ier_p4_replenishment.png)

*Page 4, Replenishment. 561 batches released and 9,716,741 packs shipped, 94.6 % on time with an
average lead time of 2.4 days. The four plants range from 93.3 % to 97.3 % on time.*

![Grafana — IER Inventory Operations: on-hand packs, value at cost, stocked-out pairs, value expiring, packs by expiry bucket, warehouse health, FEFO](screenshots/grafana_ier_inventory_ops.jpg)

*Figure: Grafana IER Inventory Operations. The card values match Power BI (684 K packs, $1.41 M,
1 stocked-out pair, $11.3 K expiring), so the two tools agree because they read the same mart.*

**Phase 1 is unchanged.** The four SDI dashboards still show only Phase-1 data after the
`mart = 'sdi'` filter fix in §3:

| | |
|---|---|
| ![SDI Storage](screenshots/grafana_sdi_storage.jpg) | ![SDI Query Performance](screenshots/grafana_sdi_query_perf.jpg) |
| ![SDI Data Quality](screenshots/grafana_sdi_data_quality.jpg) | ![SDI Batch Ingestion](screenshots/grafana_sdi_batch.jpg) |

---

## Assumptions

1. `CostPerReleasedPackUSD` from `02` is the single valuation basis for every value-at-risk
   measure; the five QA-failed batches where it is NULL are valued at 0 and counted.
2. A warehouse lot maps 1:1 to a shipment line — asserted as a model test, not assumed.
3. `FEFOComplianceFlag` is only meaningful where two or more lots of a medicine were in stock;
   elsewhere FEFO is undefined, not compliant.
4. Days of cover use a 30-day trailing average depletion with a 7-day minimum observation, and
   a stockout risk horizon of the median actual lead time (2 days), clamped to 1–60.
5. The IER source data ends 2025-12-31, five months behind the SDI data; the two marts are
   deliberately not date-aligned, and each refresh continues from **its own** data's end.
6. `DimDate` is extended to the end of the greatest year in any date column, expiry included
   (2029) — an insert-only change to a conformed dimension, verified not to alter any
   Phase-1 fact.
