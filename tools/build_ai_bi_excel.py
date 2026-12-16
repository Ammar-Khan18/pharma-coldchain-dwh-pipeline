"""
build_ai_bi_excel.py — generate the Milestone 5 AI BI Excel workbook.

Same recipe as tools/build_eet_bi_excel.py: copy the already-built AI DWH
workbook (so the DWH sheets stay identical), then write a BI.Dynamics sheet
with the layout of the Milestone 3 BI template, filled with the AI 360 content.

    python tools/build_ai_bi_excel.py

Numbers quoted below are the measured baseline (as of 31 May 2026) from
mart_ai and the rehearsal; see docs/milestone5_progress.md.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.styles import Alignment

REPO = Path(__file__).resolve().parents[1]
SRC_M3_BI = REPO / "Milestone-3-Deliverables" / "Milestone.3.IER.BI.Excel.xlsx"
AI_DWH    = REPO / "Milestone-5-Deliverables" / "Milestone.5.AI.DWH.Excel.xlsx"
DST       = REPO / "Milestone-5-Deliverables" / "Milestone.5.AI.BI.Excel.xlsx"


def put(ws, r: int, c: int, v):
    cell = ws.cell(r, c)
    if isinstance(cell, MergedCell):
        for mr in ws.merged_cells.ranges:
            if mr.min_row <= r <= mr.max_row and mr.min_col <= c <= mr.max_col:
                ws.cell(mr.min_row, mr.min_col).value = v
                return
        return
    cell.value = v
    cell.alignment = Alignment(wrap_text=True, vertical="top")


BI_DYNAMICS = {
    (2, 2): "List your stakeholders (Same as DWH):",
    (2, 3): (
        "Executives:\nCOO\nCFO\nVP Supply Chain\nHead of Quality (QA/RA)\n"
        "Chief Compliance Officer\n"
        "Supporting users: demand planners, distribution-centre managers, "
        "procurement buyers, cold-chain compliance officers, recall "
        "coordinators — the users of the SDI, IER and EET dashboards, now "
        "looking at one surface."
    ),
    (5, 2): "Which problem will your dashboard solve?",
    (5, 3): (
        "Inventory decisions are taken from three separate marts that each "
        "tell part of the truth. SDI knows what was sold and demanded, IER "
        "knows what is on the shelf and what is about to expire, EET knows "
        "which stock was exposed to a temperature excursion. No single screen "
        "says, per medicine and warehouse: reorder, reduce, expedite, push "
        "sales, transfer or quarantine — and why. The AI 360 report answers "
        "that from the fact constellation, with a unified Grafana board that "
        "shows whether every pipeline feeding it is healthy."
    ),
    (8, 2): "Turn this problem into a business question",
    (8, 3): (
        "Primary business question:\n"
        "For every medicine at every warehouse, as of the latest day: is "
        "supply keeping up with demand, how much stock is at risk of "
        "stock-out, overstock, expiry or cold-chain exposure, and what is the "
        "one action to take now?\n\n"
        "Secondary (DE) question: are all four marts fresh, tested and fast "
        "enough to trust that answer — and what does a wrong multi-fact join "
        "cost?"
    ),
    (11, 2): "Google Images: Paste images of dashboards which solve similar problems",
    (11, 3): (
        "Reference dashboards reviewed: SAP IBP supply-chain control tower "
        "(exception list ranked by impact); Kinaxis RapidResponse inventory "
        "health (days of cover vs target band); Power BI community "
        "'inventory 360' templates (stock value by ABC class, ageing "
        "buckets); Grafana 'data platform health' boards (traffic light per "
        "pipeline layer). Images in Milestone-5-Deliverables/screenshots/ "
        "once captured."
    ),
    (14, 2): "Your Analysis? (facts/dimensions etc.)",
    (14, 3): (
        "Every reference dashboard ends in an EXCEPTION LIST ranked by money "
        "or urgency, with a small set of headline cards above it and one "
        "trend. Our constellation maps directly:\n"
        "- FactInventoryPosition360 (medicine x warehouse x day) -> the action "
        "list, stock-out / overstock / expiry flags, days of cover.\n"
        "- FactMedicineMonth360 (medicine x warehouse x month) -> demand vs "
        "received vs closing stock (supply & demand page).\n"
        "- FactBatchLifecycle (accumulating snapshot per batch) -> release -> "
        "dispatch -> delivery -> stock -> sale lags, and which batches were "
        "exposed.\n"
        "- The conformed dimensions (DimMedicineDurable, DimWarehouse, "
        "DimDate, DimBatch) let SDI, IER and EET facts be drilled across "
        "without the fan-out of a naive join."
    ),
    (17, 2): "AI: Give your data points to AI, your business question, and your business guardrails — ask it to generate a simple, interactive dashboard and keep refining",
    (17, 3): (
        "The prompt used:\n"
        "\"Here are the mart_ai views (overview KPI, action list, action "
        "trend, supply-demand by month, expiry risk, cold-chain impact, batch "
        "lifecycle, recall exposure, refresh status). Design a five-page "
        "Power BI report for an inventory manager. Guardrails: same shell and "
        "palette as the SDI/IER/EET reports; exact numbers, never '1.5M'; a "
        "data-as-of panel on every page; one action per medicine-warehouse "
        "pair, ranked; hospitals only at warehouse level because hospital "
        "demand carries no lot.\"\n\n"
        "Kept from the AI layout: overview -> supply & demand -> expiry -> "
        "cold chain -> action list, each with four headline cards."
    ),
    (20, 2): "Your Analysis? (facts/dimensions etc.)",
    (20, 3): (
        "Kept: the four-card header per page, the ranked action table, the "
        "warehouse x expiry-bucket heatmap.\n"
        "Changed: the AI proposed a gauge for 'in-stock %'; replaced by the "
        "count of pairs at risk of stock-out, because a manager acts on a "
        "count of rows, not a needle. The AI's combined 'risk score' was "
        "dropped: the action flag with its plain-English 'why' column is "
        "auditable, a blended score is not."
    ),
    (23, 2): "KPIs you will use on your dashboard",
    (23, 3): (
        "Business KPIs:\n"
        "A1  Pairs at risk of stock-out (baseline 207)\n"
        "A2  Overstock value USD ($1,486,048)\n"
        "A3  Value expiring within 90 days USD ($1,742)\n"
        "A4  Stock value in unmonitored zones USD ($1,343,574)\n"
        "A5  Demand vs received vs closing packs (7,011,115 / 11,058,951 / "
        "739,021) and the received/demand ratio (1.58)\n"
        "A6  Packs expiring in 90 d (1,205), at risk of waste (627)\n"
        "A7  FEFO compliance % (76.9)\n"
        "A8  Excursions (269), minutes out of range (16,380), packs sold "
        "from exposed batches (5,384), pharmacies affected (44)\n"
        "A9  Pairs needing action (286), reorder now (209), suggested "
        "reorder packs (35,198), value behind the actions ($1,487,214)\n\n"
        "DE KPIs (Grafana 'AI - Unified Pipeline Observability'):\n"
        "D1  Traffic light per layer (generation, batch, stream, transforms, "
        "query, publish)\n"
        "D2  Data freshness per mart\n"
        "D3  Query median ms: naive vs drill-across vs aggregate\n"
        "D4  Fan-out error of the naive multi-fact join\n"
        "D5  DQ pass % per mart, retries/failures, SLA checks and misses\n"
        "D6  Storage per schema / store"
    ),
    (26, 2): "Specify contract of each KPI",
    (26, 3): (
        "A1 = count of FactInventoryPosition360 rows on the latest day with "
        "IsStockoutFlag = 1; latest day only, NOT additive over time.\n"
        "A2-A4 = SUM of the value columns on the latest day; additive across "
        "medicine and warehouse, semi-additive over time (a balance).\n"
        "A5 = SUM over months of FactMedicineMonth360; demand and received "
        "are flows (additive over time), closing stock is the latest month "
        "only. Hospital demand is monthly, so the monthly grain is the only "
        "honest one.\n"
        "A6-A7 from agg_expiry_waste_vs_velocity; FEFO % is a ratio, "
        "recomputed from its parts, never averaged.\n"
        "A8 from agg_coldchain_stock_impact; only excursions that resolve to "
        "a durable medicine are counted (269 of 793 — stated on the page).\n"
        "A9 from v_ai_action_list; thresholds come from "
        "config/ai_thresholds.yaml, one place for Power BI, SQL and Grafana.\n"
        "D3/D4 read meta.query_log and meta.test_result_log WHERE mart='ai'."
    ),
    (29, 2): "Draw the KPI Tree (if applicable)",
    (29, 3): (
        "Root: RIGHT STOCK, RIGHT PLACE, SAFE\n"
        "├── Availability\n"
        "│   ├── Pairs at risk of stock-out (A1)\n"
        "│   └── Demand vs received (A5)\n"
        "├── Working capital\n"
        "│   ├── Overstock value (A2)\n"
        "│   └── Value expiring in 90 d (A3, A6)\n"
        "├── Product safety\n"
        "│   ├── Excursions / minutes out of range (A8)\n"
        "│   ├── Unmonitored-zone value (A4)\n"
        "│   └── Exposed packs sold, pharmacies affected (A8)\n"
        "└── Action\n"
        "    └── Pairs needing action, reorder packs, value (A9)\n\n"
        "Root: PLATFORM TRUST (DE)\n"
        "├── Freshness (D2) and traffic lights (D1)\n"
        "├── Correctness: DQ % and tests (D5), fan-out error (D4)\n"
        "└── Speed: query medians (D3), SLA (D5)"
    ),
    (32, 2): "Other fact table attributes (from dimension tables) that you will use on your dashboard",
    (32, 3): (
        "DimDate: FullDate, MonthKey — the as-of day and the month axis.\n"
        "DimMedicineDurable: MedicineID, GenericName, TherapeuticClass, "
        "ColdChainFlag — the stable medicine across SCD2 versions, which is "
        "what makes SDI, IER and EET comparable.\n"
        "DimWarehouse: WarehouseName — slicer on every page.\n"
        "DimBatch: ProductionBatchID, ExpiryDate — lifecycle and recall pages.\n"
        "DimSeverity: severity band of an excursion.\n"
        "DimPharmacy: count of pharmacies that bought exposed packs."
    ),
    (35, 2): "Pen down any KPIs which were not in your DWH but now you found out about them. Include them in your DWH and refresh DWH pipeline",
    (35, 3): (
        "Three surfaced while building the report, all now in the warehouse:\n"
        "1. Data freshness of the AI refresh itself — the DATA LOADED panel "
        "needed 'last refresh', so mart_ai.v_ai_refresh_status was added "
        "(latest successful ai_transform from meta.pipeline_run).\n"
        "2. Received/demand ratio — a planner reads 1.58 faster than two "
        "seven-digit numbers; added as a measure on the supply page.\n"
        "3. Unmonitored-zone value — stock held where no sensor reports; it "
        "came out of the EET coverage gap and is now a column of "
        "FactInventoryPosition360."
    ),
    (38, 2): "Which type of dashboard are you building (strategic, operational, analytical)",
    (38, 3): (
        "Operational with an analytical middle. The overview and the action "
        "list are OPERATIONAL (what to do this morning). Supply & demand, "
        "expiry and cold chain are ANALYTICAL (why the action list says what "
        "it says). The Grafana board is OPERATIONAL for the data team."
    ),
    (41, 2): "What is the dashboard task: Monitor, compare, diagnose, prioritize, forecast, or explain?",
    (41, 3): (
        "Page 1 360 Overview: MONITOR.\n"
        "Page 2 Supply & Demand: COMPARE (demand vs received per month).\n"
        "Page 3 Expiry & Velocity: DIAGNOSE (will this stock sell in time?).\n"
        "Page 4 Cold-Chain Risk: EXPLAIN (which batches, which pharmacies).\n"
        "Page 5 Action List: PRIORITIZE.\n"
        "Grafana: MONITOR (DE)."
    ),
    (44, 2): "How often and quickly the stakeholders need to make the decision (from the dashboard)",
    (44, 3): (
        "DAILY for the action list: reorders are placed each morning, so the "
        "report must reflect yesterday's close. MONTHLY for supply & demand "
        "and expiry, which move on the business-month refresh that ai_master "
        "drives. IMMEDIATE for cold chain, which is why the excursion detail "
        "stays on the EET report and this report carries the impact."
    ),
    (47, 2): "What would they check first? What would make them take action?",
    (47, 3): (
        "First: the DATA LOADED panel (is this today's data?), then the four "
        "cards on page 1. A non-zero stock-out count or a 'Reorder now' / "
        "'Expedite' row is the trigger; the action list gives the suggested "
        "packs, so the buyer can place the order straight from the table."
    ),
    (50, 2): "Ensure that the stakeholders understand the data",
    (50, 3): (
        "1. A DATA LOADED panel on every page: data as of, rows loaded, last "
        "refresh.\n"
        "2. A 'why' column on every action row in plain English (e.g. "
        "'Available 0 + inbound 0 below reorder point 73.69').\n"
        "3. Page subtitles state the limits honestly: hospitals appear as "
        "warehouse-level exposure only; only resolvable excursions count.\n"
        "4. Exact numbers everywhere; no K/M abbreviation."
    ),
    (53, 2): "Tablet/Mobile or Desktop dashboard?",
    (53, 3): (
        "Desktop, 16:9 — the action table needs the width. The Grafana board "
        "is laptop / wall display."
    ),
    (56, 2): "What detail must be visible (main view), and what can be one click away (reporting stuff like tables)?",
    (56, 3): (
        "Main view: the four cards, one trend or comparison chart, and a "
        "ranked table. One click away: the full action list (page 5), batch "
        "lifecycle detail (click a batch to filter), the source marts' own "
        "reports for drill-down to the transaction."
    ),
    (59, 2): "Convert problem to tasks",
    (59, 3): (
        "T1 See how many pairs need action and how that changed over time.\n"
        "T2 Compare demand, receipts and closing stock per month.\n"
        "T3 Find stock that will expire before it sells.\n"
        "T4 Trace excursions to the batches and pharmacies they reached.\n"
        "T5 Get the ranked list of what to order, reduce or move.\n"
        "T6 (DE) Check every pipeline is fresh, tested and fast."
    ),
    (62, 2): "Convert tasks to charts/tables",
    (62, 3): (
        "T1 -> line (pairs per action flag over days) + bars by warehouse.\n"
        "T2 -> line (demand / received / closing by month) + cover table.\n"
        "T3 -> table (near-expiry vs expected demand) + warehouse x bucket "
        "heatmap + verdict bar.\n"
        "T4 -> stacked column (excursions per month by warehouse) + "
        "lifecycle and recall tables.\n"
        "T5 -> ranked table with flag, why, days of cover, reorder point, "
        "suggested packs.\n"
        "T6 -> Grafana stat traffic lights, tables, bar charts, bar gauges."
    ),
    (65, 2): "Determine the filters and justify them",
    (65, 3): (
        "Warehouse (6) — each DC manager owns one.\n"
        "Therapeutic class — category managers buy by class.\n"
        "Action flag — the buyer filters to 'Reorder now', the controller to "
        "'Reduce orders'.\n"
        "Period (date range) on the cold-chain page — excursions are history.\n"
        "Grafana: $mart (sdi, ier, eet, ai) on every panel."
    ),
    (68, 2): "Draw the dashboard with hand - Paste it here:",
    (68, 3): "[SKETCH: Milestone-5-Deliverables/screenshots/ai_dashboard_sketch.png]",
    (71, 2): "Verify dashboard solves the business question",
    (71, 3): (
        "Yes, on the baseline (31 May 2026): 441 medicine-warehouse pairs get "
        "exactly one action each — 209 Reorder now, 74 Reduce orders "
        "($1,486,048 tied up), 1 Expedite, 1 Push sales, 1 Transfer, 155 OK. "
        "Closing stock on the supply page (739,021 packs) equals "
        "ier.FactInventorySnapshot on the same day, and units sold equal "
        "sdi.FactPharmacySales (16,080 in May) — the cross-mart checks pass, "
        "so the 360 view agrees with the marts it integrates. After each "
        "ai_master refresh the as-of date and the action counts move."
    ),
    (74, 2): "Verify visual hierarchy",
    (74, 3): (
        "Title and one-line story, then the four cards, then the primary "
        "chart, then supporting visuals; slicers and DATA LOADED in the left "
        "sidebar on every page. On Grafana the traffic-light row is first."
    ),
    (77, 2): "Verify color selection logic, no clutter/ample whitespace, contrast, context, appropriate chart scales, appropriate titles, no uncertainty, good aesthetics",
    (77, 3): (
        "The v5 shell and palette shared with SDI/IER/EET, so the four "
        "reports read as one product. Warm accent only on the active page "
        "and on the heatmap's high cells. Bars start at zero. Every visual "
        "title is a sentence that says what to read. Limits of the data are "
        "stated in subtitles rather than hidden."
    ),
}


def main():
    DST.parent.mkdir(exist_ok=True)
    shutil.copy(AI_DWH, DST)

    wb_m3 = load_workbook(SRC_M3_BI)
    wb_new = load_workbook(DST)
    if "BI.Dynamics" in wb_new.sheetnames:
        del wb_new["BI.Dynamics"]
    src = wb_m3["BI.Dynamics"]
    dst = wb_new.create_sheet("BI.Dynamics")
    for col_letter, dim in src.column_dimensions.items():
        dst.column_dimensions[col_letter].width = dim.width
    for r in range(1, src.max_row + 1):
        if r in src.row_dimensions:
            dst.row_dimensions[r].height = src.row_dimensions[r].height
    for (r, c), v in BI_DYNAMICS.items():
        put(dst, r, c, v)
    wb_new.save(DST)
    print(f"Wrote {DST}")


if __name__ == "__main__":
    main()
