#!/usr/bin/env python3
"""
Build Milestone-3-Deliverables/Milestone.3.IER.BI.Excel.xlsx

The BI workbook is the DWH workbook plus one sheet, exactly as Milestone 2 was:
Milestone.2.SDI.BI.Excel.xlsx is Milestone.1's workbook with a `BI.Dynamics`
sheet appended. So this script:

  1. opens Milestone-3-Deliverables/Milestone.3.IER.DWH.Excel.xlsx (built by
     tools/build_ier_dwh_excel.py from tools/ier_model.py),
  2. appends a `BI.Dynamics` sheet with the SAME questions as Milestone 2's -
     they are the course template, so they are copied verbatim - answered for
     the IER dashboard,
  3. clones the Milestone-2 sheet's cell styles, column widths and row heights
     so the two workbooks look like one piece of work,
  4. saves it as Milestone.3.IER.BI.Excel.xlsx.

Milestone-2-Deliverables/ is opened READ-ONLY, as a style template. Nothing in
it is written to.

Run:  ~/ida-project/.venv/bin/python tools/build_ier_bi_excel.py
"""
import os
import sys
from copy import copy

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DWH = os.path.join(ROOT, "Milestone-3-Deliverables", "Milestone.3.IER.DWH.Excel.xlsx")
TEMPLATE = os.path.join(ROOT, "Milestone-2-Deliverables", "Milestone.2.SDI.BI.Excel.xlsx")
OUT = os.path.join(ROOT, "Milestone-3-Deliverables", "Milestone.3.IER.BI.Excel.xlsx")

sys.path.insert(0, HERE)

# ---------------------------------------------------------------------------
# The sheet content: (question, answer). A question with answer None is a
# paste-an-image prompt, which is left blank with a [SCREENSHOT] note, exactly
# as the Milestone-2 sheet does.
# ---------------------------------------------------------------------------
STAKEHOLDERS = (
    "Executives:\nCOO\nCFO\nChief Supply Chain Officer\n"
    "Supporting users: warehouse managers (one per DC), inventory planners, "
    "the QA / regulatory lead (expiry and cold chain), and the replenishment "
    "planners who raise the orders."
)

PROBLEM = (
    "Nobody can answer \"what is on the shelf, and is it about to become a "
    "problem?\" from one screen. Stock levels live in the warehouse system, "
    "expiry dates live with the batch records, and what is on its way lives "
    "with the delivery notes - so a stockout is noticed when a pharmacy calls, "
    "and expiring stock is noticed when it is written off.\n\n"
    "Two specific blind spots:\n"
    "1. A stockout leaves NO ROW anywhere. When a warehouse runs out of a "
    "medicine the lot records simply stop, so no report built by filtering the "
    "warehouse data can count stockout days - the rows that answer the question "
    "are the ones that do not exist.\n"
    "2. The warehouse system reports ~97% FEFO compliance, which nobody "
    "believes but nobody can contradict, because the figure cannot be "
    "recomputed from the data the system exposes."
)

QUESTION = (
    "Primary business question\n\n"
    "For each warehouse and medicine: how much cover do we have, how much of it "
    "is about to expire, and is replenishment arriving in time to stop a "
    "stockout?\n\n"
    "Supporting questions\n"
    "Q1. Which warehouse x medicine combinations are stocked out, at risk, "
    "healthy or overstocked today, and how have stockout days trended?\n"
    "Q2. How many packs, and how much money at cost, sit within 30 / 60 / 90 "
    "days of expiry in each warehouse?\n"
    "Q3. Is FEFO actually being followed - and by how much does our own "
    "measure differ from the warehouse system's own flag?\n"
    "Q4. What is in the replenishment pipeline: batches released, packs "
    "shipped, share arriving on time, and how long it takes?"
)

SIMILAR_ANALYSIS = (
    "The inventory dashboards we looked at (Kinaxis, Blue Yonder and a Power BI "
    "community \"warehouse stock\" template) all do the same three things. "
    "First, a row of cards pinned to ONE date - never a date range - because "
    "stock on hand is a balance and summing it over a date range is "
    "meaningless. Second, a status breakdown (healthy / at risk / stocked out) "
    "rather than a raw pack count, because a planner acts on the status, not on "
    "the number. Third, an expiry or ageing ladder in fixed buckets.\n\n"
    "What none of them showed, and what this data forced us to add, is the "
    "stockout TREND - because every one of those dashboards is built on a "
    "current-stock table and therefore cannot see a day on which stock was "
    "absent. That is the gap decision D10 (the dense aggregate) exists to fill."
)

AI_PROMPT = (
    "The prompt we used:\n"
    "\"Here are four fact tables from a pharmaceutical warehouse: a daily lot "
    "snapshot (opening/closing packs, available, reserved, quarantine, "
    "shipped, damaged, expired, days to expiry, by date, warehouse, zone, "
    "medicine and production batch), a receipt transaction, a shipment line "
    "(dispatch/promised/actual delivery dates, packs, freight cost) and a "
    "manufacturing batch (released packs, cost, expiry). The snapshot is SPARSE "
    "- a lot has rows only while it is open. Design a four-page dashboard that "
    "answers: cover and stockout status, expiry exposure, FEFO compliance, and "
    "the replenishment pipeline. Guardrails: never sum a stock balance across "
    "dates; a stockout is the absence of rows; show cost in USD; the audience "
    "is a warehouse manager in a monthly review.\""
)

AI_ANALYSIS = (
    "The AI produced a sensible four-page layout and we kept most of it: cards "
    "pinned to the latest date, a status matrix by warehouse, the expiry ladder, "
    "and a pipeline page. Three things it got wrong, and all three were the "
    "grain:\n"
    "1. It put `SUM(ClosingQuantityPacks)` on a month axis - the exact "
    "semi-additive error the guardrail warned against. Every balance measure in "
    "the report now pins a single date in DAX.\n"
    "2. It proposed counting stockouts with `WHERE ClosingQuantityPacks = 0` on "
    "the snapshot. Those rows mostly do not exist; the number would have been "
    "silently far too low. The report reads the dense aggregate instead.\n"
    "3. It put `AVG(DockToStockHours)` on the snapshot page. That column is "
    "non-empty on 964 of 112,184 rows, so the average would have been over "
    "111,220 blanks. It lives on FactInventoryReceipt, its own fact.\n"
    "Useful lesson: the AI was good at layout and bad at grain, which is "
    "precisely the half a data warehouse is supposed to protect you from."
)

KPIS = (
    "K1: On-hand packs (latest snapshot date)\n"
    "K2: Value at cost, USD\n"
    "K3: Days of cover\n"
    "K4: Stocked-out combinations (and stockout rate %)\n"
    "K5: At-risk combinations\n"
    "K6: Overstocked combinations\n"
    "K7: Packs and value expiring within 90 days\n"
    "K8: FEFO compliance % - source (WMS flag)\n"
    "K9: FEFO compliance % - computed, applicable days only\n"
    "K10: On-time delivery %\n"
    "K11: Average actual lead time, days\n"
    "K12: Warehouse utilisation %"
)

KPI_CONTRACTS = (
    "K1 On-hand packs: SUM(ClosingQuantityPacks) ON ONE SnapshotDate. "
    "SEMI-ADDITIVE - additive across lots, medicines and warehouses, never "
    "across dates.\n"
    "K2 Value at cost: SUM(ClosingQuantityPacks x "
    "DimBatch.CostPerReleasedPackUSD), same single date. The join to money runs "
    "through DimBatch - that is why DimBatch exists.\n"
    "K3 Days of cover: OnHandPacks / AvgDailyDepletion30, where daily depletion "
    "= SUM(Opening - Closing) and the average is the trailing 30 days over the "
    "DENSE series. NULL (not infinity, not a huge number) when nothing is "
    "moving or there are fewer than 7 observed days.\n"
    "K4 Stocked out: COUNT of warehouse x medicine pairs with OnHandPacks = 0 "
    "on that date, from agg_wh_med_day. Stockout DAYS is a count and IS "
    "additive over time.\n"
    "K5 At risk: cover < the median ActualLeadTimeDays computed from the "
    "delivery fact (2 days on the baseline). Not a typed-in 7.\n"
    "K6 Overstocked: cover > 90 days (one quarter). From "
    "config/ier_thresholds.yaml.\n"
    "K7 Near expiry: SUM(packs) and SUM(value) where ExpiryBucket is Expired / "
    "0-30 / 31-60 / 61-90, on one date.\n"
    "K8 FEFO % (source): compliant lot-days / ALL lot-days, straight from "
    "FEFOComplianceFlag. SUM/SUM, never an average of percentages.\n"
    "K9 FEFO % (computed): (applicable days - violation days) / APPLICABLE "
    "days, where applicable means 2+ lots of that medicine were in that "
    "warehouse that day. Different denominator from K8 on purpose; both are "
    "published with their denominators.\n"
    "K10 On-time %: SUM(OnTimeCount) / COUNT(lines). OnTimeCount is stored as "
    "1/0 so it can be summed.\n"
    "K11 Avg lead time: AVG(ActualLeadTimeDays) over shipment lines.\n"
    "K12 Utilisation: on-hand packs / DimWarehouse.WarehouseTotalCapacityPacks, "
    "per warehouse, one date."
)

OTHER_ATTRS = (
    "DimDate: FullDate, Year, Month, MonthName - and it plays TEN roles across "
    "the four facts (order, planned completion, actual completion, batch "
    "release, expiry, dispatch, promised delivery, actual delivery, stocked, "
    "snapshot). Each role is a separate key on the fact, so the report can ask "
    "\"released in January\" and \"expiring in March\" in one query.\n"
    "DimWarehouse: WarehouseID, WarehouseName, capacity, zone counts, "
    "ColdChainCapableFlag, and LocationKey into DimLocation.\n"
    "DimLocation: City, State - the conformed Phase-1 dimension, extended with "
    "the warehouse cities.\n"
    "DimMedicine: MedName, TherapeuticClass, ColdChainFlag - the conformed "
    "Phase-1 SCD2 dimension, joined point-in-time so a 2024 lot-day shows the "
    "medicine as it was in 2024.\n"
    "DimStorageZone: ZoneType, StorageCondition (an outrigger: zone -> "
    "warehouse -> location).\n"
    "DimBatch: ProductionBatchID, ExpiryDate, ShelfLifeDays, "
    "CostPerReleasedPackUSD - the traceability spine from the plant to the "
    "shelf, and the only path from packs to money.\n"
    "DimPlant / DimCarrier: for the pipeline page.\n"
    "The three junk dimensions (DimMfgStatus, DimDeliveryStatus, "
    "DimInventoryStatus) carry the 24 source flags, including the untouched "
    "FEFOComplianceFlag the FEFO page compares against."
)

NEW_KPIS = (
    "Four came up while building the dashboard, and all four are now in the "
    "warehouse rather than in a Power BI measure:\n"
    "1. Days of cover and stock status. These are not in any source file. They "
    "need a trailing 30-day average over a DENSE series, which is the whole "
    "reason agg_wh_med_day exists. Computing them in DAX would have meant "
    "re-deriving the dense spine on every click.\n"
    "2. A computed FEFO measure (FEFOApplicableFlag / FEFOViolationFlag / "
    "FEFOViolationPacks). The source only gives a flag; the measure needs each "
    "lot compared with the OTHER lots of the same medicine in the same "
    "warehouse on the same day, which is a second pass over the fact "
    "(ier_35_fefo_measures.sql), not a visual-level calculation.\n"
    "3. Value at risk within 90 days. Needed the expiry bucket on the fact and "
    "DimBatch's cost per pack, so the bucket is now a stored column.\n"
    "4. Day-over-day deltas for the cards. Added to v_ier_kpi_latest rather "
    "than to DAX, so Grafana and Power BI show the same arrow.\n"
    "The pipeline was re-run after each of these; all 25 data tests still pass."
)

DASH_TYPE = (
    "Operational, with an analytical second half. Pages 1 and 2 are "
    "operational: they are read to decide what to do this week (which "
    "combination to expedite, which lot to move before it expires). Pages 3 and "
    "4 are analytical: FEFO compliance and lead-time behaviour are reviewed "
    "monthly to change a process, not to act today. It is deliberately not "
    "strategic - there is no target-vs-plan on it, because the planning targets "
    "are not in these three source files."
)

DASH_TASK = (
    "Page 1 Inventory health: MONITOR and PRIORITIZE (which combinations need "
    "attention first).\n"
    "Page 2 Expiry: PRIORITIZE and act (which lots to move or discount, in "
    "value order).\n"
    "Page 3 FEFO: EXPLAIN (why two compliance numbers differ, and what each "
    "one's denominator is).\n"
    "Page 4 Pipeline: DIAGNOSE and COMPARE (which lanes are slow and "
    "unreliable).\n"
    "No forecasting. The data supports a trailing average, not a forecast, and "
    "presenting one would be inventing confidence we do not have."
)

CADENCE = (
    "Two cadences. Daily-to-weekly for pages 1 and 2: a planner checks cover "
    "and expiry and acts within days, because a replenishment takes a median of "
    "2 days and an expiry write-off cannot be undone. Monthly for pages 3 and 4, "
    "at the supply review. The pipeline refreshes monthly, so the Grafana "
    "footer and v_ier_refresh_status show the data's own as-of date on every "
    "page - a stale dashboard that looks fresh is worse than no dashboard."
)

FIRST_CHECK = (
    "The four cards, left to right: on-hand packs, value at cost, stocked-out "
    "combinations, value expiring within 90 days. Stocked-out combinations is "
    "the one that makes someone act - it is conditionally formatted red above "
    "zero, and the delta under it says whether it got better or worse since "
    "yesterday. Second look is the expiry ladder on page 2: anything in the "
    "Expired or 0-30 day bucket is money already lost or about to be.\n"
    "On the BASELINE LOAD (as-of 2025-12-31, before the 2026-01 and 2026-02 "
    "refreshes) the cards read: 683,906 packs, $1,408,726 at cost, 1 "
    "stocked-out combination of 120 tracked (0.83%), $11,267 expiring within "
    "90 days. Every refresh moves all four, so these are the reference "
    "point, not a target."
)

UNDERSTANDING = (
    "Three things are done so the numbers cannot be misread:\n"
    "1. Every page carries the as-of date in the footer, from "
    "v_ier_refresh_status, with the pipeline run status next to it.\n"
    "2. The FEFO page carries a written explanation of why there are two "
    "compliance numbers and what each denominator is. Without it the page is "
    "misleading, so the text box is part of the page, not a footnote.\n"
    "3. The semi-additive rule is enforced in the model, not left to the "
    "reader: the balance measures pin a date in DAX, and the views the report "
    "reads either pin a date or carry it as a required grouping column. A user "
    "cannot drag on-hand packs onto a month axis and get a plausible wrong "
    "number."
)

DEVICE = (
    "Desktop, 16:9. It is read in a supply review on a laptop or a projector, "
    "and the warehouse x medicine matrix and the pipeline table need the width. "
    "The Grafana version of the same content is the one that gets looked at on "
    "a phone, and it is deliberately only the cards and two trends."
)

DETAIL = (
    "On screen immediately: the four cards, the stockout-days trend, the status "
    "matrix by warehouse, and the expiry ladder.\n"
    "One click away: cross-filtering - clicking a warehouse filters the whole "
    "page; clicking an expiry bucket filters the lot table underneath it.\n"
    "Drill-through: v_ier_lot_trace gives one row per warehouse lot, from the "
    "plant that made the batch to the day it was stocked, with cost and freight "
    "attached. That is the page that proves the star joins end to end "
    "(02 -> 03 -> 04 through DimBatch) and it is where an auditor goes."
)

TASKS = (
    "T1. See today's position per warehouse x medicine at a glance, as a status "
    "and not as a raw pack count.\n"
    "T2. Count stockout DAYS over time - the thing the source data cannot "
    "answer.\n"
    "T3. Rank expiry exposure by value, so the biggest write-off risk is worked "
    "first.\n"
    "T4. Compare the WMS's FEFO claim against an independently computed one, "
    "with both denominators visible.\n"
    "T5. See whether replenishment is arriving on time, and which plant -> "
    "warehouse lanes are slow.\n"
    "T6. Trace one lot end to end, for an audit or a recall."
)

TASKS_TO_CHARTS = (
    "T1 -> KPI cards (one date) + a warehouse x status matrix. A matrix, not a "
    "pie: the question is \"which cell is bad\", and a matrix is scannable.\n"
    "T2 -> line chart of stockout days per day. Counts, so it is safe to sum "
    "over time; this is the one visual that is impossible without the dense "
    "aggregate.\n"
    "T3 -> stacked column by expiry bucket (sorted by bucket_sort, not "
    "alphabetically - otherwise 'Expired' sorts last) + a treemap by medicine + "
    "a value-ordered table.\n"
    "T4 -> clustered column, the two compliance percentages on one 0-100 axis, "
    "plus a card for the applicable-day share, which is what explains the gap.\n"
    "T5 -> line-and-column (released and shipped packs as columns, on-time % as "
    "the line) + a scatter of lead time against delay, sized by packs.\n"
    "T6 -> drill-through table on v_ier_lot_trace.\n"
    "No donuts on the status page: 'how many are stocked out' is a count to be "
    "compared, not a share of a whole."
)

FILTERS = (
    "Warehouse (6 members) - the primary unit of action; a warehouse manager "
    "only cares about their own DC.\n"
    "Therapeutic class - how a planner groups medicines, and the level at which "
    "substitution is possible.\n"
    "Cold chain flag (Y/N) - cold-chain medicines have a different expiry risk "
    "and only ship to WH006, so they are worth isolating in one click.\n"
    "Snapshot date (between) - needed because every balance measure is pinned "
    "to a date; the slicer is how a user moves that date.\n"
    "Month (on pages 3 and 4) - those pages are monthly by grain.\n"
    "Deliberately NOT a medicine filter on page 1: there are 72 medicines and "
    "the matrix already shows them; a 72-item dropdown is a worse way to find "
    "the bad one than looking at the matrix."
)

VERIFY_QUESTION = (
    "Q1 (cover and status): yes. On the BASELINE LOAD (as-of 2025-12-31) the "
    "matrix and cards classify all 120 tracked combinations into stocked out "
    "(1), at risk (4), healthy (40) and overstocked (38), and the trend counts "
    "stockout days over the full 1,096 days of history. Every figure quoted in "
    "this sheet is a baseline figure; each refresh moves it.\n"
    "Q2 (expiry): yes. On the baseline load $11,267 of stock is inside 90 days "
    "of expiry, broken down by warehouse, medicine and bucket.\n"
    "Q3 (FEFO): yes, and this is the most useful answer on the report. The WMS "
    "reports 96.3-98.0% per warehouse; our computed measure on applicable days "
    "reports 43.9-54.1%. Both are shown with their denominators and the "
    "applicable-day share (11.7-33.7%), so the gap is explained rather than "
    "argued about.\n"
    "Q4 (pipeline): yes - released and shipped packs, on-time share and average "
    "lead time by month, plant and destination warehouse.\n"
    "What it does NOT answer: anything about future demand. These three source "
    "files contain no forecast, and the report does not pretend otherwise."
)

VERIFY_HIERARCHY = (
    "Top to bottom, left to right: page title, then the card row (the four "
    "numbers that decide whether to read on), then the two main charts, then "
    "the detail table, then the footer with the as-of date. The most "
    "action-triggering number - stocked-out combinations - is the third card, in "
    "the position the eye reaches after the two context numbers, and it is the "
    "only one that changes colour. Tables are always lowest: they are for "
    "working, not for scanning."
)

VERIFY_DESIGN = (
    "Colour: one neutral palette, with colour reserved for meaning. The expiry "
    "ladder runs dark red (Expired) -> red -> amber -> yellow -> GREY (>90 "
    "days). Grey for the healthy bucket is deliberate: most of the inventory "
    "lives there, and a bright colour would make a healthy warehouse look "
    "alarming. Status uses the same four colours everywhere.\n"
    "Clutter: no pies, no 3D, no gradients, no second y-axis except on the one "
    "line-and-column chart where the units genuinely differ.\n"
    "Scales: the two FEFO percentages share a single 0-100 axis, so the gap is "
    "read as a gap and not as a chart trick. Pack axes start at zero.\n"
    "Titles: every visual says what it shows and over what period. The Parquet "
    "benchmark panel in Grafana is titled \"storage/access benefit, NOT a "
    "speed-up\", because it is 3.58x slower and a chart that let someone infer "
    "otherwise would be dishonest.\n"
    "Uncertainty: days of cover is blank, not zero and not a huge number, when "
    "it is undefined (nothing moving, or fewer than 7 observed days). A blank "
    "that says \"no movement\" is more honest than a number."
)

ROWS = [
    ("List your stakeholders (Same as DAWH):", STAKEHOLDERS),
    ("Which problem will your dashboard solve?", PROBLEM),
    ("Turn this problem into a business question", QUESTION),
    ("Google Images: Paste images of dashboards which solve similar problems",
     "[SCREENSHOT: three reference inventory dashboards - Kinaxis inventory "
     "health, Blue Yonder stock cover, Power BI community warehouse-stock "
     "template]"),
    ("Your Analysis? (facts/dimensions etc.)", SIMILAR_ANALYSIS),
    ("AI: Give your data points to AI, your business question, and your business "
     "guardrails - ask it to generate a simple, interactive dashboard according "
     "to your business question", AI_PROMPT),
    ("Your Analysis? (facts/dimensions etc.)", AI_ANALYSIS),
    ("KPIs you will use on your dashboard", KPIS),
    ("Specify contract of each KPI", KPI_CONTRACTS),
    ("Draw the KPI Tree (if applicable)",
     "[SCREENSHOT: KPI tree - Days of cover = On-hand packs / Avg daily "
     "depletion (30d); On-hand packs = SUM(Closing) over lots; Avg daily "
     "depletion = SUM(Opening - Closing) / 30 over the DENSE series; Stock "
     "status = f(cover, computed lead time, overstock threshold)]"),
    ("Other fact table attributes (from dimension tables) that you will use on "
     "your dashboard", OTHER_ATTRS),
    ("Pen down any KPIs which were not in your DWH but now you found out about "
     "them. Include them in your DWH and refresh DWH pipeline", NEW_KPIS),
    ("Which type of dashboard are you building (strategic, operational, "
     "analytical)", DASH_TYPE),
    ("What is the dashboard task: Monitor, compare, diagnose, prioritize, "
     "forecast, or explain?", DASH_TASK),
    ("How often and quickly the stakeholders need to make the decision (from "
     "the dashboard)", CADENCE),
    ("What would they check first? What would make them take action?", FIRST_CHECK),
    ("Ensure that the stakeholders understand the data", UNDERSTANDING),
    ("Tablet/Mobile or Desktop dashboard?", DEVICE),
    ("What detail must be visible (main view), and what can be one click away "
     "(reporting stuff like tables)?", DETAIL),
    ("Convert problem to tasks", TASKS),
    ("Convert tasks to charts/tables", TASKS_TO_CHARTS),
    ("Determine the filters and justify them", FILTERS),
    ("Draw the dashboard with hand - Paste it here:",
     "[SCREENSHOT: hand sketch of the four pages - page 1 four cards over a "
     "stockout-days line and a warehouse x status matrix; page 2 the expiry "
     "ladder plus a value-ordered lot table; page 3 the two FEFO percentages "
     "side by side; page 4 released/shipped columns with an on-time line]"),
    ("Verify dashboard solves the business question", VERIFY_QUESTION),
    ("Verify visual hierarchy", VERIFY_HIERARCHY),
    ("Verify color selection logic, no clutter/ample whitespace, contrast, "
     "context, appropiate chart scales, appropriate titles, no uncertainty, "
     "gestalt grouping", VERIFY_DESIGN),
]


def main():
    for path in (DWH, TEMPLATE):
        if not os.path.exists(path):
            sys.exit("missing input: %s" % path)

    wb = openpyxl.load_workbook(DWH)
    tpl = openpyxl.load_workbook(TEMPLATE)
    tws = tpl["BI.Dynamics"]

    if "BI.Dynamics" in wb.sheetnames:
        del wb["BI.Dynamics"]
    ws = wb.create_sheet("BI.Dynamics")

    # column widths from the template, so the text wraps the same way
    for key, dim in tws.column_dimensions.items():
        if dim.width:
            ws.column_dimensions[key].width = dim.width

    # The template puts a question every 3rd row starting at row 2. Styles are
    # cloned from the template's own B/C cells so the sheet matches Milestone 2.
    style_q = tws["B2"]._style
    style_a = tws["C2"]._style

    row = 2
    for question, answer in ROWS:
        qc = ws.cell(row=row, column=2, value=question)
        qc._style = copy(style_q)
        if answer is not None:
            ac = ws.cell(row=row, column=3, value=answer)
            ac._style = copy(style_a)
        # a question's answer can be long; give the row room to show it
        lines = max(question.count("\n"), (answer or "").count("\n")) + 1
        ws.row_dimensions[row].height = max(18, min(15 * lines, 380))
        row += 3

    wb.save(OUT)
    print("wrote %s" % OUT)
    print("  sheets: %s" % ", ".join(wb.sheetnames))
    print("  BI.Dynamics: %d questions, %d rows"
          % (len(ROWS), ws.max_row))
    blanks = [q for q, a in ROWS if a and a.startswith("[SCREENSHOT")]
    print("  %d image placeholders to paste by hand:" % len(blanks))
    for q in blanks:
        print("    - %s" % q[:70])


if __name__ == "__main__":
    main()
