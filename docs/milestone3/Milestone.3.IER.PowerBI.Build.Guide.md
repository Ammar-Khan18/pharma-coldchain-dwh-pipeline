# Milestone 3 — Power BI build guide (`ier_inventory.pbix`)

**Written for:** whoever rebuilds this report from scratch on a clean machine — most
likely me, after a reinstall, or a classmate marking the work. It assumes Power BI
Desktop and nothing else: every click is listed, and every number is explained where it
could otherwise be read the wrong way.

The report reads the **`mart_ier` views only** — `v_ier_*`, created by
`sql/postgres/10_bi_views_ier.sql` and refreshed inside the same transaction as the
tables they sit on. It never queries a fact table directly. That is deliberate: the
views already enforce the two rules this data can break silently (see
[§0](#0-two-rules-that-decide-every-visual-on-this-report)).

---

## 0. Two rules that decide every visual on this report

**Rule 1 — never sum a stock balance across dates.**
`FactInventorySnapshot` is a *periodic snapshot*: `ClosingQuantityPacks` is a balance,
not a flow. Summing it over 1,096 days multiplies the same packs by the number of days
they sat on the shelf. Every card in this report is therefore **pinned to one snapshot
date**, and every trend plots either a single date's balance or a **count of days**.
Balances are semi-additive: they may be summed across lots, medicines and warehouses —
never across time.

**Rule 2 — a stockout is the absence of rows.**
When a warehouse runs out of a medicine, the lot rows stop existing. No filter on the
fact can find them. Every stockout figure on this report comes from
`v_ier_stock_status_day`, which reads the **dense** aggregate `agg_wh_med_day` — a date
spine crossed with every warehouse × medicine pair that ever held stock, with the
missing days filled in at zero.

If a visual is ever added that breaks either rule, the number will look plausible and
be wrong. That is why they are written here first.

---

## 1. Connect

The pipeline runs in WSL2; Power BI runs on Windows. **Do not use `localhost`** — a
second PostgreSQL instance runs on Windows and owns port 5432, so `localhost` silently
connects to the wrong database and every table comes back empty or stale.

1. In Ubuntu (WSL), get the WSL IP:
   ```bash
   hostname -I | awk '{print $1}'
   ```
   It changes when WSL restarts, so re-check it if a refresh starts failing.
2. Power BI Desktop → **Home ▸ Get data ▸ PostgreSQL database**.
3. **Server**: `<WSL-IP>:5432`  ·  **Database**: `ida_staging`
4. **Data Connectivity mode**: **Import**.
   Import, not DirectQuery: the mart is refreshed in batches by `ier_transform`, there
   is nothing to stream, and Import keeps the report openable with the laptop's WSL
   shut down — which matters when demonstrating it.
5. Credentials: **Database**, user `bi_reader`, its password. `bi_reader` has `SELECT`
   and nothing else (`sql/postgres/00_bi_access.sql`), so the report physically cannot
   write to the mart.
6. Encryption warning → **OK** (local, non-TLS).

## 2. Load exactly these seven views

In the Navigator, expand **mart_ier** and tick **only**:

| View | Grain | Feeds |
|---|---|---|
| `v_ier_kpi_latest` | 1 row (latest snapshot date) | page 1 cards |
| `v_ier_stock_status_day` | warehouse × medicine × day, **dense** | page 1 trend + matrix |
| `v_ier_warehouse_health` | warehouse (latest date) | page 1 warehouse table |
| `v_ier_near_expiry` | day × warehouse × medicine × bucket | page 2 |
| `v_ier_fefo_month` | warehouse × month | page 3 |
| `v_ier_supply_month` | month × medicine × plant × warehouse | page 4 |
| `v_ier_refresh_status` | one row per Phase-2 pipeline run | footer on every page |

Then **Load**.

> Do **not** also load the `Dim*`/`Fact*` tables. The views already carry the dimension
> attributes they need as flat columns, so there is no model to wire up and no chance of
> a mis-set relationship cross-filtering a semi-additive measure the wrong way. Each
> page is one view: a star-schema model is the right shape in the warehouse, and a flat
> per-page view is the right shape for a report that must not be mis-clicked.

## 3. Model pane: three settings that stop wrong numbers

1. **`v_ier_near_expiry`** → select `expiry_bucket` → *Column tools* ▸ **Sort by column**
   ▸ `bucket_sort`.
   Without this the axis reads `0-30 days, 31-60 days, 61-90 days, >90 days, Expired`
   (alphabetical), which puts the worst bucket last and makes the chart read backwards.
2. For every numeric column that must never be aggregated by accident, set
   *Column tools* ▸ **Summarization** ▸ **Don't summarize**:
   `utilisation_pct`, `days_of_cover`, `avg_daily_depletion_30`, `src_compliance_pct`,
   `computed_compliance_pct`, `compliance_gap_pct`, `on_time_pct`,
   `avg_lead_time_days`, `avg_delay_days`, `stockout_pct`.
   These are already ratios and averages. Power BI defaults them to `Sum`, which
   produces numbers like "4,812 % on time".
3. **`v_ier_stock_status_day`** → `snapshot_date` → **Data type: Date**, and mark
   nothing as a date table (there is no relationship to maintain).

## 4. Measures

Create these in `v_ier_stock_status_day` unless noted. Each one is here because the
obvious implicit aggregation would be wrong.

```DAX
-- Page 1 -------------------------------------------------------------
-- A balance on the LATEST date in the current filter context. This is the
-- only safe way to aggregate on-hand packs: pick a date, then sum lots.
On Hand Packs (latest) =
VAR d = MAX ( v_ier_stock_status_day[snapshot_date] )
RETURN CALCULATE (
    SUM ( v_ier_stock_status_day[on_hand_packs] ),
    v_ier_stock_status_day[snapshot_date] = d
)

Value At Cost (latest) =
VAR d = MAX ( v_ier_stock_status_day[snapshot_date] )
RETURN CALCULATE (
    SUM ( v_ier_stock_status_day[value_at_cost_usd] ),
    v_ier_stock_status_day[snapshot_date] = d
)

-- Stockout DAYS is a count, so it IS fully additive over time.
Stockout Days = SUM ( v_ier_stock_status_day[stockout_day_count] )

Stockout Rate % =
DIVIDE (
    [Stockout Days],
    COUNTROWS ( v_ier_stock_status_day ),
    BLANK ()
) * 100

-- Days of cover must be re-derived from the two sums, never averaged:
-- AVERAGE(days_of_cover) weights a pair holding 3 packs the same as one
-- holding 30,000.
Days Of Cover =
VAR d = MAX ( v_ier_stock_status_day[snapshot_date] )
VAR onHand = CALCULATE ( SUM ( v_ier_stock_status_day[on_hand_packs] ),
                         v_ier_stock_status_day[snapshot_date] = d )
VAR dep    = CALCULATE ( SUM ( v_ier_stock_status_day[avg_daily_depletion_30] ),
                         v_ier_stock_status_day[snapshot_date] = d )
RETURN DIVIDE ( onHand, dep, BLANK () )

-- Page 2 (in v_ier_near_expiry) --------------------------------------
Value At Risk 90d =
VAR d = MAX ( v_ier_near_expiry[snapshot_date] )
RETURN CALCULATE (
    SUM ( v_ier_near_expiry[value_at_risk_90d_usd] ),
    v_ier_near_expiry[snapshot_date] = d
)

Packs Near Expiry =
VAR d = MAX ( v_ier_near_expiry[snapshot_date] )
RETURN CALCULATE ( SUM ( v_ier_near_expiry[packs] ),
                   v_ier_near_expiry[snapshot_date] = d )

-- Page 3 (in v_ier_fefo_month) ---------------------------------------
-- SUM/SUM, never AVERAGE of the percentages: a warehouse-month with 40
-- lot-days must not count as much as one with 4,000.
FEFO Compliance % (source) =
DIVIDE ( SUM ( v_ier_fefo_month[src_compliant_lot_days] ),
         SUM ( v_ier_fefo_month[src_total_lot_days] ) ) * 100

FEFO Compliance % (computed) =
DIVIDE (
    SUM ( v_ier_fefo_month[applicable_lot_days] )
      - SUM ( v_ier_fefo_month[computed_violation_days] ),
    SUM ( v_ier_fefo_month[applicable_lot_days] )
) * 100

FEFO Gap pp =
[FEFO Compliance % (source)] - [FEFO Compliance % (computed)]

-- Page 4 (in v_ier_supply_month) -------------------------------------
On Time % =
DIVIDE ( SUM ( v_ier_supply_month[on_time_lines] ),
         SUM ( v_ier_supply_month[shipment_lines] ) ) * 100

Released Packs = SUM ( v_ier_supply_month[released_packs] )
Shipped Packs  = SUM ( v_ier_supply_month[shipped_packs] )

-- Fill rate: how much of what was released actually moved.
Pipeline Fill % = DIVIDE ( [Shipped Packs], [Released Packs] ) * 100
```

## 5. Page 1 — Inventory Health

*Canvas 1280×720, 4 columns. Visuals left to right, top to bottom.*

| # | Visual | Field / measure | Notes |
|---|---|---|---|
| 1 | Card | `v_ier_kpi_latest[on_hand_packs]` | Title **"On-hand packs"**, subtitle = `snapshot_date`. The card reads the single-row view, so it cannot be mis-aggregated. |
| 2 | Card | `v_ier_kpi_latest[value_at_cost_usd]` | Format **$ #,0** . "Value at cost" — packs × the batch's own `CostPerReleasedPackUSD`. |
| 3 | Card | `v_ier_kpi_latest[stockout_pairs]` | **"Stocked-out combinations"**. Conditional format: red if > 0. |
| 4 | Card | `v_ier_kpi_latest[at_risk_pairs]` | **"At risk"** — cover shorter than the median replenishment lead time. |
| 5 | Line chart | X `snapshot_date`, Y `[Stockout Days]` | **"Stockout days per day"**. This is the visual that only exists because of the dense aggregate. |
| 6 | Line chart | X `snapshot_date`, Y `sum(on_hand_packs)` **filtered to one medicine** via the slicer | Add a note in the subtitle: *"one medicine at a time — a balance must not be summed across dates"*. |
| 7 | Table | `v_ier_warehouse_health`: warehouse, city, on hand, capacity, util %, stockout / at risk / overstock medicines | Data bars on `utilisation_pct`. |
| 8 | Matrix | Rows `warehouse_name`, Columns `stock_status`, Values `COUNT` of medicine | Shows the four status buckets per warehouse at a glance. |
| 9 | Slicers | `warehouse_name` (dropdown), `therapeutic_class` (dropdown), `cold_chain_flag` (tile), `snapshot_date` (between) | Sync to pages 2–4 via **View ▸ Sync slicers**. |

Footer text box, every page:
`Data as of [snapshot_date] · last refresh [v_ier_refresh_status[finished_at]] · status [status]`

## 6. Page 2 — Expiry & Write-off Risk

| # | Visual | Field / measure | Notes |
|---|---|---|---|
| 1 | Card | `[Value At Risk 90d]` | **"Value expiring within 90 days"**, $ #,0. |
| 2 | Card | `[Packs Near Expiry]` filtered `expiry_bucket <> ">90 days"` | |
| 3 | Stacked column | X `expiry_bucket` (sorted by `bucket_sort`), Y `packs`, Legend `warehouse_name` | The write-off ladder. |
| 4 | Treemap | Group `medicine_name`, Values `value_at_risk_90d_usd` | Which medicines carry the exposure. |
| 5 | Table | medicine, warehouse, bucket, lot count, packs, value | Sort by value descending; this is the action list. |
| 6 | Line chart | X `snapshot_date`, Y `[Value At Risk 90d]` | Is the exposure growing or being worked off? |

Colour the buckets deliberately: `Expired` dark red, `0-30` red, `31-60` amber,
`61-90` yellow, `>90` grey. The grey matters — most of the inventory lives there and a
bright colour makes a healthy report look alarming.

## 7. Page 3 — FEFO Compliance

This page exists to show **two honest numbers that disagree**, so lay it out as a
comparison, not as a single KPI.

| # | Visual | Field / measure | Notes |
|---|---|---|---|
| 1 | Card | `[FEFO Compliance % (source)]` | **"WMS-reported compliance"**, 2 dp. |
| 2 | Card | `[FEFO Compliance % (computed)]` | **"Compliance on days with a choice"**. |
| 3 | Card | `[FEFO Gap pp]` | **"Gap (percentage points)"**. |
| 4 | Card | `sum(applicable_lot_days)` / `sum(src_total_lot_days)` as `applicable_share_pct` | **"Share of lot-days where FEFO could be violated"** — the number that explains the gap. |
| 5 | Clustered column | X `month_start`, Y both compliance measures | Two series, same axis, 0–100 %. |
| 6 | Column | X `warehouse_name`, Y `fefo_violation_packs` | Where the wrong lot actually went out. |
| 7 | Table | year, month, warehouse, source %, computed %, gap, applicable days, violation packs | |
| 8 | Text box | The explanation, verbatim | See below — the page is misleading without it. |

Text for visual 8:

> **Why there are two numbers.** The warehouse system sets `FEFOComplianceFlag` on every
> lot-day it records, including the lot-days when only one lot of that medicine was in
> that warehouse — days when there was no earlier-expiring lot to pick instead, so FEFO
> could not be violated. Those days are counted as compliant and inflate the figure.
> Our measure counts only the **applicable** lot-days: days when two or more lots of the
> same medicine were in stock in the same warehouse. A violation is a day when packs
> left a lot while a lot with an earlier expiry date still had stock. Both numbers are
> published with their own denominators.
>
> Our measure is also the **stricter** of the two: it counts a violation even when the
> earlier-expiring lot was being picked on the same day, which a system that only asks
> "was the earliest lot touched at all" would not flag. On the baseline that is why the
> figures are ~97 % and ~50 %. Neither is the "true" number — they answer different
> questions, and both are shown with the denominator they were computed on.

## 8. Page 4 — Replenishment Pipeline

| # | Visual | Field / measure | Notes |
|---|---|---|---|
| 1 | Card | `[Released Packs]` | |
| 2 | Card | `[Shipped Packs]` | |
| 3 | Card | `[On Time %]` | |
| 4 | Card | `avg(avg_lead_time_days)` | Label **"Avg lead time (days)"**. |
| 5 | Line + clustered column | X `month_start`, Columns `[Released Packs]`, `[Shipped Packs]`, Line `[On Time %]` | The pipeline over time. |
| 6 | Column | X `plant_name`, Y `[Released Packs]`, Legend `side` | `side` splits manufacturing from delivery — see the warning below. |
| 7 | Scatter | X `avg_lead_time_days`, Y `avg_delay_days`, Size `shipped_packs`, Legend `warehouse_name` | Which lanes are slow *and* unreliable. |
| 8 | Table | month, medicine, plant, warehouse, released, shipped, received, lines, on time %, freight $ | |

> **Why `v_ier_supply_month` has a `side` column.** A released batch has no destination
> warehouse — the destination only exists once a shipment line draws on it. Joining the
> manufacturing and delivery facts on month × medicine × plant would repeat
> `released_packs` once per destination warehouse, and `SUM` would quietly multiply it.
> The aggregate therefore keeps the two sides as separate rows: manufacturing rows carry
> `warehouse_id = 'UNKNOWN'` (the −1 member, used in its exact meaning: *this measure has
> no warehouse*) and `side = 'Manufacturing'`. If you slice this page by warehouse,
> released packs will correctly drop to zero.

## 9. Save, refresh, verify

1. **File ▸ Save as** → `Milestone-3-Deliverables/ier_inventory.pbix`.
2. **Home ▸ Refresh** and watch the status bar; a failure here is almost always the WSL
   IP having changed (see §1).
3. Verify against the warehouse, not against the report:
   ```bash
   PGPASSWORD=<bi_reader pwd> psql -h localhost -U bi_reader -d ida_staging \
     -c "SELECT on_hand_packs, value_at_cost_usd, stockout_pairs FROM mart_ier.v_ier_kpi_latest;"
   ```
   The three cards on page 1 must match these three numbers exactly. If they do not,
   a visual is aggregating across dates — go back to §0.
4. Check one cross-phase number as well: `mart_ier."DimMedicine"` must have the same row
   count as `mart."DimMedicine"`. They are the same conformed dimension, published
   twice, and if they ever differ the two reports are telling different stories about
   the same medicine.

## 10. What to screenshot for the report

One screenshot per page, plus one of the Grafana `IER — Inventory Operations` dashboard
and one of `IER — Query Performance`. Capture them with the slicers cleared, so the
numbers in the report body match the ones a reader reproduces from `v_ier_kpi_latest`.
