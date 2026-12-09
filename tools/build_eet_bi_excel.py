"""
build_eet_bi_excel.py — generate Milestone 4 EET BI Excel workbook.

Copies the already-built EET DWH workbook (so the DWH sheets stay identical)
and then overwrites the BI.Dynamics sheet from the M3 BI template, filled
with EET content.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell

REPO = Path(__file__).resolve().parents[1]
SRC_M3_BI = REPO / "Milestone-3-Deliverables" / "Milestone.3.IER.BI.Excel.xlsx"
EET_DWH   = REPO / "Milestone-4-Deliverables" / "Milestone.4.EET.DWH.Excel.xlsx"
DST       = REPO / "Milestone-4-Deliverables" / "Milestone.4.EET.BI.Excel.xlsx"


def put(ws, r: int, c: int, v):
    cell = ws.cell(r, c)
    if isinstance(cell, MergedCell):
        for mr in ws.merged_cells.ranges:
            if mr.min_row <= r <= mr.max_row and mr.min_col <= c <= mr.max_col:
                ws.cell(mr.min_row, mr.min_col).value = v
                return
        return
    cell.value = v


def clear_body(ws, start_row, start_col=1):
    for r in range(start_row, ws.max_row + 1):
        for c in range(start_col, ws.max_column + 1):
            cell = ws.cell(r, c)
            if isinstance(cell, MergedCell):
                continue
            cell.value = None


BI_DYNAMICS = {
    (2, 2): "List your stakeholders (Same as DWH):",
    (2, 3): (
        "Executives:\nCOO\nCFO\nVP Supply Chain\nHead of Quality (QA/RA)\nChief "
        "Compliance Officer\nSupporting users: cold-chain compliance officers, "
        "distribution-centre managers, logistics planners, carrier-performance "
        "analysts, recall coordinators."
    ),
    (5, 2): "Which problem will your dashboard solve?",
    (5, 3): (
        "Nobody can answer \"is every cold-chain medicine within its allowed "
        "temperature and humidity range, and which lot or shipment is at risk right "
        "now?\" from one screen. Temperature readings sit in the MQTT stream and "
        "a vendor portal, OTIF numbers sit in the TMS, lot-level inventory is in "
        "the WMS, and the thread that ties an excursion back to the pharmacies "
        "that received the lot lives in nobody's system. The EET dashboard puts "
        "the live heatmaps, the carrier scorecard and a lot-level traceability "
        "page on ONE surface, with a DE streaming-health dashboard beside it so "
        "the compliance team knows the surface is trustworthy."
    ),
    (8, 2): "Turn this problem into a business question",
    (8, 3): (
        "Primary business question:\n"
        "For every warehouse zone and in-transit shipment: is temperature and "
        "humidity in the allowed range RIGHT NOW, and if an excursion has "
        "happened, which lot does it affect, which pharmacies received that "
        "lot, and is the carrier involved an outlier on OTIF or on freight cost?\n\n"
        "Secondary (DE) question: is the stream itself healthy — events per "
        "second, end-to-end latency, dropped records?"
    ),
    (11, 2): "Google Images: Paste images of dashboards which solve similar problems",
    (11, 3): (
        "Reference dashboards reviewed: Pfizer BioNTech cold-chain map (route "
        "temperatures per shipment); Marken clinical-trial logistics scorecard "
        "(OTIF x excursion count per lane); AWS IoT Core demo heatmap "
        "(warehouse-zone colour-by-exceedance); Grafana community \"streaming "
        "ingestion\" board. Images in Milestone-4-Deliverables/screenshots/ "
        "when the rehearsal screenshots are captured."
    ),
    (14, 2): "Your Analysis? (facts/dimensions etc.)",
    (14, 3): (
        "The reference dashboards do three things. First: a HEATMAP keyed by "
        "zone or vehicle × hour, coloured by minutes-out-of-range. Second: a "
        "TRACEABILITY page that starts from one lot and follows the thread. "
        "Third: a CARRIER / LANE scorecard that combines OTIF with cold-chain "
        "exceptions, because a carrier that is on-time but excursion-prone is "
        "worse than one that is late. Our four facts map directly:\n"
        "- FactThermalExposureHourly → heatmaps (zone and vehicle).\n"
        "- FactExcursion → alert episodes feeding the traceability page.\n"
        "- FactShipmentLine (extended via v_eet_shipment_otif) → carrier scorecard.\n"
        "- FactLotMonitoring → the \"lot with no coverage\" audit (factless)."
    ),
    (17, 2): "AI: Give your data points to AI, your business question, and your business guardrails — ask it to generate a simple, interactive dashboard and keep refining",
    (17, 3): (
        "The prompt used:\n"
        "\"Here are the four EET facts (sensor-reading transaction, hourly "
        "thermal-exposure snapshot, excursion episode, lot-monitoring coverage) "
        "and the conformed dims (DimDate, DimMedicine, DimLot, DimZone, "
        "DimDevice, DimVehicle, DimCarrier). Design a four-page Power BI report "
        "for cold-chain compliance; constraints: light + dark readable, one "
        "neutral palette with red reserved for breaches, exact numbers (no "
        "'684K'); readings-as-of card on every page; a streaming-health DE page "
        "is handled separately in Grafana.\"\n\n"
        "The AI produced the four-page layout we kept: (1) zone heatmap matrix, "
        "(2) vehicle heatmap matrix + GPS scatter, (3) carrier OTIF scorecard + "
        "scatter, (4) lot traceability with the medicine's allowed band drawn "
        "on the temperature line."
    ),
    (20, 2): "Your Analysis? (facts/dimensions etc.)",
    (20, 3): (
        "Kept: the matrix/line combo on pages 1 and 2 (the question is 'which "
        "cell is bad', so a matrix beats a bar); the scatter on page 3 (cost "
        "vs OTIF visualises the cheap-and-reliable corner); the two reference "
        "lines on page 4 (allowed band is the operator's mental model).\n"
        "Changed: added the lot STATUS band (Compliant / At risk / Quarantine "
        "candidate) as a coloured card — the AI offered a gauge, the operator "
        "doesn't need granularity below three states."
    ),
    (23, 2): "KPIs you will use on your dashboard",
    (23, 3): (
        "Business KPIs:\n"
        "K1  Excursion episode count (new per refresh; cumulative)\n"
        "K2  Minutes out of range (per zone, per vehicle, per lot)\n"
        "K3  Degree-minutes exposure (per zone, per lot)\n"
        "K4  MKT (Mean Kinetic Temperature) per lot\n"
        "K5  Lot status (Compliant / At risk / Quarantine candidate)\n"
        "K6  OTIF % per carrier per month (computed and source)\n"
        "K7  On-time % and In-full % — the two components of OTIF\n"
        "K8  Freight cost per pack USD; freight cost per mile USD\n"
        "K9  Sensor coverage % (monitored lot-days / all lot-days)\n"
        "K10 Alert severity distribution (Normal/Warning/Critical)\n\n"
        "DE KPIs (streaming dashboard, graded separately):\n"
        "S1  Stream throughput (events/sec)\n"
        "S2  Stream latency avg / p95 (seconds)\n"
        "S3  Dropped record count (total + by reason)\n"
        "S4  Rows per micro-batch (running average)\n"
        "S5  Time since last micro-batch (minutes)"
    ),
    (26, 2): "Specify contract of each KPI",
    (26, 3): (
        "K1 Excursion episode count = count of rows in FactExcursion; FILTER by "
        "date / carrier / medicine / lot.\n"
        "K2 Minutes out of range = SUM(FactThermalExposureHourly.MinutesOutOfRange); "
        "ADDITIVE across time, device, zone, vehicle.\n"
        "K3 Degree-minutes = SUM(DegreeMinutes); ADDITIVE.\n"
        "K4 MKT = non-additive. Re-computed from the parent set via the "
        "Arrhenius formula (dH/R = 10,000 K). In Power BI: compute from the "
        "hourly table so the user can slice by lot / medicine.\n"
        "K5 Lot status = business rule in agg_lot_cold_chain_status — "
        "threshold minutes-out and critical-episode-count come from "
        "config/eet_thresholds.yaml.\n"
        "K6-K8 OTIF/freight: derived from the extended FactShipmentLine view "
        "v_eet_shipment_otif, so one definition of OTIF is used in Power BI, "
        "Grafana and the agg table.\n"
        "K9 Coverage = FactLotMonitoring rows with CoverageFlag='Y' ÷ "
        "FactInventorySnapshot lot-days. Reported per month.\n"
        "S1-S5 read meta.stream_log WHERE mart='eet'. All are additive within "
        "a time window; S2 p95 is NOT additive (quantile)."
    ),
    (29, 2): "Draw the KPI Tree (if applicable)",
    (29, 3): (
        "Root: COLD-CHAIN INTEGRITY\n"
        "├── Excursion episodes (K1)\n"
        "│   ├── Minutes out of range (K2)\n"
        "│   └── Degree-minutes exposure (K3)\n"
        "├── MKT per lot (K4)\n"
        "├── Lot status (K5)\n"
        "└── Coverage % (K9)\n\n"
        "Root: DELIVERY PERFORMANCE\n"
        "├── OTIF % (K6)\n"
        "│   ├── On-time % (K7a)\n"
        "│   └── In-full % (K7b)\n"
        "└── Freight efficiency\n"
        "    ├── Cost per pack (K8a)\n"
        "    └── Cost per mile (K8b)\n\n"
        "Root: STREAM HEALTH (DE, graded)\n"
        "├── Throughput (S1)\n"
        "├── Latency (S2)\n"
        "├── Dropped (S3)\n"
        "├── Rows / batch (S4)\n"
        "└── Freshness (S5)"
    ),
    (32, 2): "Other fact table attributes (from dimension tables) that you will use on your dashboard",
    (32, 3): (
        "DimDate: FullDate, Year, Month, MonthName — plays six roles (Reading, "
        "Dispatch, Promised, Actual, EpisodeStart, EpisodeEnd).\n"
        "DimTime: HourOfDay, MinuteOfHour, DayPart (Night/Morning/Afternoon/Evening) "
        "— drives the heatmap x-axis granularity.\n"
        "DimMedicine: GenericName, ColdChainFlag, StorageMinTempC, StorageMaxTempC, "
        "MaxHumidityPct — drives the allowed band drawn on page 4.\n"
        "DimZone: WarehouseID, ZoneCode, StorageCondition, ZoneType — primary "
        "axis on page 1, slicer everywhere.\n"
        "DimDevice: DeviceType, BatteryLevelPct, SignalStrengthDbm — small "
        "device-health tile on the streaming dashboard.\n"
        "DimVehicle: CarrierID, TransportMode, DistanceMiles — page 2 axis + "
        "page 3 join.\n"
        "DimCarrier: CarrierName — page 3 primary axis.\n"
        "DimBatch: WarehouseLotID, ProductionBatchID, ExpiryDate, MedicineKey "
        "— page 4 spine."
    ),
    (35, 2): "Pen down any KPIs which were not in your DWH but now you found out about them. Include them in your DWH and refresh DWH pipeline",
    (35, 3): (
        "Four surfaced while building the dashboard, three are now in the "
        "warehouse:\n"
        "1. Degree-minutes exposure (K3) — originally planned only degrees "
        "outside range per row; the integral over time is what pharmacovigilance "
        "quotes. Now a measure on FactThermalExposureHourly.\n"
        "2. Lot status band (K5) — a Power BI measure felt fragile; moved into "
        "agg_lot_cold_chain_status as a text column so Grafana shows the same "
        "value.\n"
        "3. OTIF_Computed as well as OTIF_Src (K6/K7) — the deck compares both; "
        "columns added to v_eet_shipment_otif.\n"
        "4. Shock events > 2 g per shipment — captured in the sensor fact but "
        "no dashboard tile yet; a Phase-4 candidate."
    ),
    (38, 2): "Which type of dashboard are you building (strategic, operational, analytical)",
    (38, 3): (
        "Operational, with an analytical fourth page and a separate DE "
        "operational dashboard in Grafana. Pages 1 and 2 are OPERATIONAL — a "
        "cold-chain officer is scanning for a red cell NOW and is minutes away "
        "from a phone call to a carrier. Page 3 is OPERATIONAL-strategic — "
        "a quarterly scorecard that drives contract renegotiation. Page 4 is "
        "ANALYTICAL — picking a lot and walking its journey when a recall "
        "candidate has been flagged. The Grafana streaming dashboard is "
        "OPERATIONAL — SRE-style, with 5-second refresh."
    ),
    (41, 2): "What is the dashboard task: Monitor, compare, diagnose, prioritize, forecast, or explain?",
    (41, 3): (
        "Page 1 (zone heatmap): MONITOR + PRIORITIZE.\n"
        "Page 2 (vehicle heatmap): MONITOR + DIAGNOSE (GPS + last reading).\n"
        "Page 3 (carrier OTIF): COMPARE.\n"
        "Page 4 (lot trace): EXPLAIN (why is this lot flagged).\n"
        "Grafana streaming: MONITOR (DE-side)."
    ),
    (44, 2): "How often and quickly the stakeholders need to make the decision (from the dashboard)",
    (44, 3): (
        "Two cadences. REAL-TIME for the compliance officer on pages 1 and 2 "
        "and the Grafana streaming board: a spoiled vaccine can be an hour "
        "away from being dispensed, so the dashboard must refresh within "
        "minutes of a sensor reading landing. We hit that with the 90 s "
        "micro-batch and the 5 s Grafana refresh. QUARTERLY for the carrier "
        "scorecard (page 3): contract reviews move on that cycle. AS-NEEDED "
        "for the traceability page: triggered by a recall notice."
    ),
    (47, 2): "What would they check first? What would make them take action?",
    (47, 3): (
        "The header cards, left to right: Readings As Of (freshness), "
        "Excursion Episodes (any new?), Minutes Out of Range (how big?), OTIF "
        "% (is a carrier the root cause?). A critical episode (band = "
        "Critical, AlertedFlag = Y) in the last 24 h is the hard threshold "
        "that triggers a phone call; the lot is pulled to the Phase-4 "
        "recall-impact view to see which pharmacies received packs from it."
    ),
    (50, 2): "Ensure that the stakeholders understand the data",
    (50, 3): (
        "Four things are done so the numbers cannot be misread:\n"
        "1. Readings-as-of card in every page, from v_eet_kpi_latest, with the "
        "expected cadence stated.\n"
        "2. Allowed band is drawn as reference lines on the temperature chart "
        "— the operator sees the breach, not just the number.\n"
        "3. Source breach flag and computed breach flag are both stored; the "
        "report quotes the disagreement rate (zero at medicine level across "
        "293,425 rows, see milestone4_discovery.md).\n"
        "4. Each page carries a short \"story\" sentence from the audit "
        "trail (etl_batch_id of the publish run)."
    ),
    (53, 2): "Tablet/Mobile or Desktop dashboard?",
    (53, 3): (
        "Desktop, 16:9 — the heatmap matrices and the traceability journey "
        "table need the width. The streaming Grafana board is also laptop/TV: "
        "cold-chain operations teams usually have it on a wall display."
    ),
    (56, 2): "What detail must be visible (main view), and what can be one click away (reporting stuff like tables)?",
    (56, 3): (
        "On screen immediately: the four header cards, the heatmap (or the "
        "scorecard on page 3, the journey on page 4), and a slicer. One click "
        "away: the per-episode detail table (drill-through from a hot cell), "
        "the recall-impact table (drill-through from a lot), and an export-to-"
        "CSV button for an auditor."
    ),
    (59, 2): "Convert problem to tasks",
    (59, 3): (
        "T1 See the hottest zone/vehicle in the last 24 h; as colour, not a "
        "number.\n"
        "T2 Count episodes over time; filter by carrier / medicine / lot.\n"
        "T3 Rank carriers by OTIF; see if cost correlates.\n"
        "T4 For one lot, see the end-to-end temperature line and status.\n"
        "T5 (DE) Watch events/sec, latency, dropped count over the last 15 min."
    ),
    (62, 2): "Convert tasks to charts/tables",
    (62, 3): (
        "T1 → matrix (zone × hour) with conditional format on MinutesOutOfRange.\n"
        "T2 → line chart over FullDate, with slicers.\n"
        "T3 → bar (OTIF by carrier) + scatter (cost/pack vs OTIF).\n"
        "T4 → line (TemperatureC vs time) with band lines; 3 cards; status badge.\n"
        "T5 → Grafana time series, stats and bar-by-reason."
    ),
    (65, 2): "Determine the filters and justify them",
    (65, 3): (
        "Warehouse (6 members) — each DC manager cares about their own.\n"
        "Zone Type (Ambient / Cold-chain) — different allowed bands.\n"
        "Medicine (68 members) — a vaccine officer filters to their SKUs.\n"
        "Carrier (5) — contract review.\n"
        "Period (date range) — default last 24 h on pages 1/2, last 3 months "
        "on page 3, no filter on page 4 (lot picker instead).\n"
        "Severity (3 bands) — page 1/2 default-hides Minor."
    ),
    (68, 2): "Draw the dashboard with hand - Paste it here:",
    (68, 3): "[SKETCH: see Milestone-4-Deliverables/screenshots/eet_dashboard_sketch.png after the rehearsal.]",
    (71, 2): "Verify dashboard solves the business question",
    (71, 3): (
        "Q1 (live cold-chain integrity): yes. On the baseline load, the zone "
        "heatmap classifies every zone × hour over 3 years of history (210,432 "
        "storage readings) with Minutes-Out-of-Range = 0 for the overwhelming "
        "majority of cells and 15–60 min on the 777 episode cells.\n"
        "Q2 (OTIF + cost outliers): yes. The scatter puts CAR03 (MedExpress "
        "Air) and CAR04 (SecureCold) at the high-cost-and-reliable corner; "
        "CAR01 and CAR05 lower OTIF and lower cost — a real trade-off the "
        "scorecard surfaces.\n"
        "Q3 (traceability): yes. The lot picker loads any WarehouseLotID; the "
        "temperature line shows the allowed band and the two or three "
        "excursion runs; the MKT card gives the pharmacovigilance number.\n"
        "Q-DE (stream health): yes. The Grafana board shows events/sec >0 "
        "within 90 s of a landing-file appearing, and the latency panel is "
        "green under 30 s, amber under 120 s."
    ),
    (74, 2): "Verify visual hierarchy",
    (74, 3): (
        "Top to bottom, left to right: page title; the four header cards (the "
        "numbers that decide whether to read on); the primary heatmap / "
        "scorecard; then the slicers; then the drill-through tables under the "
        "fold. On the Grafana board the throughput and latency lines are "
        "in the top row — an on-call engineer sees them first."
    ),
    (77, 2): "Verify color selection logic, no clutter/ample whitespace, contrast, context, appropriate chart scales, appropriate titles, no uncertainty, good aesthetics",
    (77, 3): (
        "Colour: one neutral palette. Red reserved for a breach — the matrix "
        "cells go grey (zero), amber (1–15 min), red (>15 min). Severity "
        "bands follow the same scale on page 4's status card.\n"
        "Scales: temperature lines fix the y-axis to [allowed-band - 5, "
        "allowed-band + 5] so excursions are visually obvious instead of lost "
        "in an auto-scaled axis.\n"
        "Titles: every page states the business question and the as-of date.\n"
        "Uncertainty: when a lot has <20 readings over the window, the MKT "
        "card renders in grey with a tooltip saying so — no false confidence.\n"
        "Clutter: the SDI/IER v5 shell is reused; the only additions are the "
        "allowed-band reference lines and the status badge."
    ),
}


def main():
    DST.parent.mkdir(exist_ok=True)
    # Start from the EET DWH workbook (so the first 7 sheets are already EET).
    shutil.copy(EET_DWH, DST)

    # Copy the BI.Dynamics sheet structure from the M3 BI workbook.
    wb_m3 = load_workbook(SRC_M3_BI)
    wb_new = load_workbook(DST)

    if "BI.Dynamics" in wb_new.sheetnames:
        del wb_new["BI.Dynamics"]
    # openpyxl can't move a styled sheet across files directly — simplest: copy
    # by making a new sheet with the same name and writing the content (styles
    # don't survive that, but column widths / merges on this sheet are minimal).
    src = wb_m3["BI.Dynamics"]
    dst = wb_new.create_sheet("BI.Dynamics")
    # copy column widths
    for col_letter, dim in src.column_dimensions.items():
        dst.column_dimensions[col_letter].width = dim.width
    # Set row heights (approximate)
    for r in range(1, src.max_row + 1):
        if r in src.row_dimensions:
            dst.row_dimensions[r].height = src.row_dimensions[r].height

    # Write our EET content
    for (r, c), v in BI_DYNAMICS.items():
        put(dst, r, c, v)

    wb_new.save(DST)
    print(f"Wrote {DST}")


if __name__ == "__main__":
    main()
