"""
build_ai_dwh_excel.py — generate the Milestone 5 AI (All-Integrated) DWH design
workbook.

Starts from the Milestone-4-Deliverables EET workbook (which already follows the
M1 SDI template, via M3) so EVERY style, column width, merged region, font and
border is inherited for free. Then overwrites cell VALUES with AI content, and
APPENDS two extra sheets (Query.Layer, Orchestration) that Phase 1 items 5 and 6
of the Milestone-5 brief ask for -- the seven template sheets keep their names,
order and styling exactly.

Content source of truth: docs/milestone5_discovery.md (Phase 0) and
docs/ai_design.md. Every number here was measured on 2026-12-15 against the live
DuckDB mart and Postgres ODS; see the discovery doc for the queries.

Run:
    python tools/build_ai_dwh_excel.py

Output:
    Milestone-5-Deliverables/Milestone.5.AI.DWH.Excel.xlsx
"""
from __future__ import annotations

import shutil
from copy import copy
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils import get_column_letter

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "Milestone-4-Deliverables" / "Milestone.4.EET.DWH.Excel.xlsx"
DST = REPO / "Milestone-5-Deliverables" / "Milestone.5.AI.DWH.Excel.xlsx"

GROUP = "Zainab Irfan Ansari - 29091 \nAmmar Khan - 29296\nSumaiya Batool - 29295"


# ---------------------------------------------------------------------------
# helpers (identical to tools/build_eet_dwh_excel.py -- M4 problems E1 and E2)
# ---------------------------------------------------------------------------
def clear_sheet_body(ws, start_row: int, start_col: int = 1):
    """Blank out values from (start_row, start_col) to the sheet's extent.
    Merged cells are skipped: openpyxl raises 'MergedCell.value is read-only'."""
    for r in range(start_row, ws.max_row + 1):
        for c in range(start_col, ws.max_column + 1):
            cell = ws.cell(r, c)
            if isinstance(cell, MergedCell):
                continue
            cell.value = None


def put(ws, r: int, c: int, v):
    """Write a value, routing a merged cell to the anchor of its merge.
    MergedCellRange.__contains__ wants a coord string, not a tuple, so the
    bounds check is hand-rolled."""
    cell = ws.cell(r, c)
    if isinstance(cell, MergedCell):
        for mr in ws.merged_cells.ranges:
            if mr.min_row <= r <= mr.max_row and mr.min_col <= c <= mr.max_col:
                ws.cell(mr.min_row, mr.min_col).value = v
                return
        return
    cell.value = v


def style_like(dst_cell, src_cell):
    dst_cell.font = copy(src_cell.font)
    dst_cell.fill = copy(src_cell.fill)
    dst_cell.border = copy(src_cell.border)
    dst_cell.alignment = copy(src_cell.alignment)
    dst_cell.number_format = src_cell.number_format


# ---------------------------------------------------------------------------
# Business.Req.XRay
# ---------------------------------------------------------------------------
BRQ = {
    (1, 1): "X-Ray of Business Requirements to build the DWH",
    (1, 7): GROUP,
    (2, 1): "Name of business domain of DWH",
    (2, 3): (
        "Pharmaceutical cold-chain supply network, end to end: manufacturing "
        "plants -> cold-chain shipments -> distribution-centre storage -> "
        "pharmacy and hospital demand. The All-Integrated (AI) mart is the "
        "ENTERPRISE FACT CONSTELLATION that unifies the three marts already "
        "built - SDI (sales & demand), IER (inventory, expiry & replenishment) "
        "and EET (traceability & cold chain) - through their conformed "
        "dimensions."
    ),
    (3, 1): "Name of business process within the domain",
    (3, 3): (
        "INVENTORY MANAGEMENT across the whole network: deciding, every day, "
        "for every medicine at every warehouse, whether to reorder, expedite, "
        "transfer, push sales, reduce orders or quarantine - so that stockouts, "
        "overstock, expiry write-offs and cold-chain losses are all prevented "
        "from the same single view."
    ),
    (4, 1): "How does this business process run? (show ur knowledge and understanding) ",
    (4, 3): (
        "A planner opens the day with four questions that no single system can "
        "answer. (1) Will I run out? On-hand sits in the WMS (04), but real "
        "demand sits in the POS (05) and the hospital formulary system (06), "
        "and replenishment lead time sits in the TMS (03). (2) Am I holding too "
        "much? Days of cover is on-hand divided by DEMAND - not by warehouse "
        "depletion, which also contains transfers, damage and write-offs. "
        "(3) Will near-expiry stock sell in time? That compares the expiry "
        "ladder in 04 against sales velocity in 05. (4) Is any of my stock "
        "already unsellable? Temperature excursions live in the IoT stream "
        "(07), and only the lot id links them to packs and dollars.\n"
        "The AI mart answers all four at once. Each source fact is first "
        "aggregated to the conformed grain (durable medicine x warehouse x "
        "day) - DRILL-ACROSS - and only then joined, so the fan-out that a "
        "direct transaction-level join would cause cannot happen. On top of "
        "the joined position the mart computes average daily demand, safety "
        "stock, reorder point, days of cover, projected stockout date and "
        "expiry-waste risk, and collapses them into ONE ActionFlag per "
        "medicine x warehouse x day. A 24/7 multi-threaded generator "
        "simulates all seven sources moving together on a compressed clock, "
        "and one master Airflow DAG orchestrates generation, the three mart "
        "pipelines, the cross-mart sensors, the integrated transform, the "
        "benchmarks and the SLA checks."
    ),
    (5, 1): "List of Stakeholders who will use the DWH",
    (5, 3): (
        "Executives:\nCOO\nCFO\nVP Supply Chain\nChief Supply Chain Officer\n"
        "Head of Quality (QA/RA)\nSupporting users: demand planners, "
        "replenishment planners, distribution-centre managers, cold-chain "
        "compliance officers, recall coordinators, finance (working capital), "
        "and the data-engineering team who own the pipeline itself."
    ),
    (6, 1): "How are your competitors faring?\n(those with and without DWH) ",
    (6, 3): (
        "With DWH:\n McKesson - one integrated supply-chain data platform "
        "across distribution centres; publicly reports service levels above "
        "99 % with inventory turns well ahead of the sector.\n Zoetis / "
        "Novo Nordisk - integrated demand-and-supply planning where cold-chain "
        "telemetry feeds the same planning system as the demand signal, so a "
        "breached lot is written down the day it breaches, not at the next "
        "stock count.\n Amazon Pharmacy - demand sensing at SKU x node x day, "
        "the same grain this constellation uses.\n"
        "Without DWH:\n Distributors running three disconnected systems "
        "reconcile them in monthly spreadsheets: a stockout is seen after it "
        "has happened, expiry write-offs are discovered at the write-off, and "
        "an excursion is matched to the affected packs by hand, weeks later. "
        "Typical published pharma waste from expiry alone is 2-5 % of "
        "inventory value - essentially the cost of not having this view."
    ),
    (7, 1): "List and Summarize Case Studies with Successful DWH solutions",
    (7, 3): (
        "McKesson (DSCSA + supply-chain analytics): lot-level traceability "
        "joined to inventory and demand across the US network.\n"
        "Takeaway: the lot is the unit that links cold chain to money. Our "
        "BridgeRecallImpact uses exactly that - 100 % of our 568,010 sales "
        "rows carry WarehouseLotID.\n"
        "Pfizer BioNTech COVID-19 vaccine (2020-21): temperature telemetry "
        "wired into distribution decisions, not just into a compliance file.\n"
        "Takeaway: cold-chain data must SUBTRACT from available stock, or it "
        "changes nothing. Our AvailableForDecision does that.\n"
        "Zara / Inditex (outside pharma, the classic demand-sensing case): "
        "replenishment driven by point-of-sale demand at store x SKU x day "
        "instead of by warehouse outflow.\n"
        "Takeaway: cover must be measured against DEMAND. Measuring it against "
        "depletion is what IER was forced to do (its R12/R14 were marked NOT "
        "ANSWERABLE), and it is exactly what this phase fixes."
    ),
    (8, 1): (
        "List of business questions (requirements) the DWH must answer\n"
        "(group them, and mark the ones that need more than one mart)"
    ),
    (8, 3): (
        "STOCKOUT\n"
        "A1 Which medicines will stock out at which warehouse, and when? "
        "[SDI+IER+EET]\n"
        "A2 Which medicine x warehouse pairs are below their reorder point "
        "today? [SDI+IER]\n"
        "A3 A TRUE reorder point / safety-stock breach (IER R12, previously "
        "NOT ANSWERABLE) [SDI+IER]\n"
        "A4 Inventory cover against ACTUAL pharmacy and hospital demand "
        "(IER R14, previously PHASE 4) [SDI+IER]\n"
        "A5 Projected stockouts (IER R15, previously PHASE 4) [SDI+IER]\n"
        "OVERSTOCK\n"
        "A6 Where is capital sitting still, and how much? [SDI+IER]\n"
        "A7 Can a surplus at one warehouse cover another's risk? [IER+SDI]\n"
        "EXPIRY WASTE\n"
        "A8 Which near-expiry packs will demand NOT absorb in time? [SDI+IER]\n"
        "A9 Expiry value at risk by 30/60/90 bucket, warehouse and medicine "
        "[IER]\n"
        "A10 Is the waste caused by FEFO non-compliance? [IER]\n"
        "COLD-CHAIN BREACH\n"
        "A11 How much stock is unsellable because the chain broke, in packs "
        "and USD? [EET+IER]\n"
        "A12 Which pharmacies sold packs from a breached lot? [EET+IER+SDI]\n"
        "A13 How much stock sits in zones with NO sensor at all? [EET+IER]\n"
        "A14 Excursions on a shipment or in a zone (EET R13) [EET]\n"
        "SUPPLY / DEMAND BALANCE\n"
        "A15 Demand vs supply vs closing stock per medicine per month "
        "[SDI+IER]\n"
        "A16 Hospital forecast vs consumed, and forecast accuracy [SDI]\n"
        "A17 OTIF % and freight cost per unit for a medicine's shipments "
        "[IER+EET]\n"
        "A18 A batch's full journey with the lag at every step [IER+EET+SDI]\n"
        "STILL NOT ANSWERABLE (stated honestly)\n"
        "A19 Hospital-side LOT traceability - 06 carries no lot, batch or "
        "shipment column\n"
        "A20 Pack-level (serial) chain of custody - nothing exists below "
        "SSCC18\n"
        "A21 A statistical demand forecast - out of scope for a dimensional "
        "mart; 06's own ForecastDemandPacks is used instead\n"
        "A22 Freight cost per kg - no pack weight anywhere in the data\n"
        "A23 Reconciling warehouse outflow with customer demand - the source "
        "systems do not share a demand process (measured correlation 0.004); "
        "published as a coherence indicator instead of hidden"
    ),
    (9, 1): "What is the measurable benefit?",
    (9, 3): (
        "One ActionFlag per medicine x warehouse x day replaces four "
        "spreadsheets. Concretely, against the live baseline: 104 of the 342 "
        "medicine x warehouse pairs hold stock on the latest snapshot day and "
        "only 104 rows exist in the IER daily aggregate for that day - so a "
        "stockout on the newest day is INVISIBLE today. The 360 snapshot's "
        "dense spine (63 active medicines x 6 warehouses x every day = ~11,718 "
        "rows per month) makes every zero visible. Value expiring within 90 "
        "days was $7,618 at the IER baseline and FEFO was violated on 49.5 % "
        "of lot-days with a choice; the expiry-waste rule turns both into a "
        "ranked redistribute list instead of a write-off."
    ),
    (10, 1): "Scope: what is IN and what is OUT",
    (10, 3): (
        "IN: all seven sources on ONE common calendar; the conformed "
        "dimensions unified (four real gaps fixed at source); three integrated "
        "facts + one recall bridge; the four inventory pillars with one KPI, "
        "one aggregate and one visual each; a 24/7 multi-threaded generator; "
        "one master orchestrated Airflow workflow with cross-mart sensors, "
        "retries and SLA monitoring; a unified DE observability dashboard; the "
        "360-Degree Inventory Intelligence Power BI report; two refreshes with "
        "visible change.\n"
        "OUT: statistical forecasting; pack-level serialisation; hospital-side "
        "lot traceability; freight cost per kg; rewriting the IER depletion "
        "engine to be demand-driven (it would invalidate three years of "
        "history and every M3/M4 number)."
    ),
    (11, 1): "Risks / open issues",
    (11, 3): (
        "R1 Calendar: SDI ran 3 months ahead of IER. A one-time CATCH-UP "
        "(IER 2026-03/04/05, EET 07 stream 2026-05) brings every source to "
        "2026-05 before the baseline. Nothing is wiped.\n"
        "R2 Hospital demand is monthly and warehouse-blind; it is allocated "
        "(see Transform.OLTP step 7). Totals are preserved exactly, and test "
        "AI-T6 enforces it.\n"
        "R3 DuckDB takes one writer; the cross-mart sensors are in RESCHEDULE "
        "mode so they never hold the duckdb_writer slot.\n"
        "R4 Airflow's metadata DB is SQLite, so Grafana cannot read DAG "
        "history; callbacks write meta.task_event_log / dag_run_log / sla_log "
        "instead.\n"
        "R5 Airflow 3 removed the sla= parameter. We use DeadlineAlert (which "
        "3.3.2 does support) plus our own SLA-check task, because deadline "
        "callbacks need a triggerer process this install does not run."
    ),
}


# ---------------------------------------------------------------------------
# OLTP.XRay
# ---------------------------------------------------------------------------
# (sno, source table, dim/fact, attribute, fact/KPI, comment)
OLTP_ROWS = [
    (1, "01_master_data (SDI)", "DimMedicine (CONFORMED, reused)", "MedicineID", None,
     "[NaturalKey] 63 medicines -> 73 SCD2 version rows. Verified identical in sdi / ier / eet: 0 key mismatches either way"),
    (None, None, "DimMedicineDurable (NEW in M5)", "DurableMedicineKey", None,
     "NEW conformed dim. dense_rank() over MedicineID -> 63 members + (-1). THE fix for cross-mart comparison: 50,355 sales + 10,272 inventory + 7,930 sensor rows sit on NON-CURRENT medicine versions, so GROUP BY MedicineKey answers 'per medicine-version', not 'per medicine'"),
    (None, None, None, "MedicineID", None, "[NaturalKey] stable across all SCD2 versions"),
    (None, None, None, "MedName, TherapeuticClass, DiseaseCategory, ICD10Category", None,
     "Carried on the durable row: profiling shows only PresClass changes across versions"),
    (None, None, None, "ColdChainFlag, PackSize, BaseUOM, ShelfLife", None, "Unchanged across versions"),
    (None, None, None, "StorageMinTempC, StorageMaxTempC, MaxHumidityPct", None,
     "The allowed range; used by the cold-chain flag"),
    (None, None, None, "CurrentMedicineKey", None, "FK back to the current SCD2 version, for point-in-time attributes"),

    (2, "05_pharmacy_sales_data (SDI)", "FactPharmacySales (EXTENDED in M5)", "SourceWarehouseID", None,
     "[DEGENERATE, ADDED IN M5] 100 % populated on all 568,010 ODS rows (WH001 94,538 / WH002 96,060 / WH003 85,022 / WH004 104,706 / WH005 80,276 / WH006 107,408) but DROPPED by the Phase-1 transform. Adding it is THE conformance fix of this milestone"),
    (None, None, None, "WarehouseLotID", None, "[DEGENERATE, ADDED IN M5] 100 % populated. Feeds BridgeRecallImpact"),
    (None, None, None, "ProductionBatchID", None, "[DEGENERATE, ADDED IN M5] 100 % populated. Feeds FactBatchLifecycle's 'sold through' milestone"),
    (None, None, "(measures already present)", None, "QuantitySold", "[PRIMARY.FACT] additive - the real demand signal"),
    (None, None, None, None, "NetSales, GrossMargin, COGS", "Additive - the value of demand"),
    (None, None, None, None, "DaysToExpiryAtSale", "Non-additive - how fresh stock was when it sold"),

    (3, "06_hospital_demand_data (SDI)", "FactHospitalDemand (reused)", "DemandMonth", None,
     "MONTHLY grain, stored on the 1st of the month. 30,996 rows, 2023-01 .. 2026-05, 756 rows/month"),
    (None, None, None, "HospitalID -> DimHospital -> DimLocation", None,
     "City/state only. NO warehouse column anywhere in 06 - hence the allocation assumption"),
    (None, None, "(measures)", None, "ConsumedQty, DispensedQty", "[PRIMARY.FACT] additive; ALLOCATED to warehouse x day in the 360 fact"),
    (None, None, None, None, "ForecastDemand, RequestedQty, ApprovedQty", "Additive; kept UNALLOCATED on FactMedicineMonth360"),
    (None, None, None, None, "UnfulfilledDemand, StockoutDays, ServiceLevelPct", "The hospital-side stockout evidence"),

    (4, "02_manufacturing_data (IER)", "FactManufacturingBatch (reused)", "ProductionBatchID", None,
     "601 batches. ALL FOUR date keys (order / planned / actual completion / release) and ExpiryDate populated on 100 % of rows - so the lifecycle's first four milestones are complete"),
    (None, None, "DimBatch (CONFORMED, reused)", "BatchKey", None,
     "602 members, at ProductionBatchID grain - NOT at WarehouseLotID grain (M4 transform fix 2). There is NO DimLot in any schema"),
    (None, None, "DimPlant (CONFORMED, reused)", "PlantKey", None, "5 members, identical ier vs eet"),
    (None, None, "(measures)", None, "ReleasedQuantityPacks", "[PRIMARY.FACT] additive - the supply signal"),

    (5, "03_manufacturer_delivery_data (IER + EET)", "FactShipmentLine (reused)", "DestinationWarehouseID -> WarehouseKey", None,
     "1,071 lines. Already a real FK - the supply side reaches the integration grain natively"),
    (None, None, None, "ActualLeadTimeDays", None,
     "MEASURED median 2 days, sigma 1.63, range 1-10. Drives the reorder point; never a typed-in number"),
    (None, None, "DimCarrier (CONFORMED, reused)", "CarrierKey", None, "6 members, identical ier vs eet"),
    (None, None, "(measures)", None, "ShippedQuantityPacks, ReceivedQuantityPacks", "Additive - shipped and received"),
    (None, None, None, None, "OnTimeCount / InFullCount / OTIFCount", "Additive 0/1 counters -> OTIF % on FactMedicineMonth360"),
    (None, None, None, None, "FreightCostUSD, DistanceMiles", "Additive -> freight cost per unit and per mile"),
    (None, None, None, None, "StockedFlag, DaysDispatchToStocked", "The accumulating snapshot's 4th milestone; also gives IN-TRANSIT as at any day"),

    (6, "04_warehouse_data (IER + EET)", "FactInventorySnapshot (reused)", "WarehouseID -> WarehouseKey", None,
     "120,304 lot-days. Native warehouse grain. On the latest day: 140 lot rows across 104 (warehouse, medicine) pairs"),
    (None, None, "DimWarehouse (CONFORMED, reused)", "WarehouseKey", None,
     "6 members + Unknown, identical ier vs eet. Every warehouse's STATE also has pharmacies and hospitals (CA, GA, IL, MA, PA, TX); only 2 of 6 share a CITY"),
    (None, None, "DimStorageZone (IER-local)", "StorageZoneKey", None,
     "84 members + Unknown (12 / 12 / 12 / 24 / 12 / 12 per warehouse). NOT conformed with eet.DimZone - see Dim.Tables"),
    (None, None, "(measures)", None, "ClosingQuantityPacks, AvailableQuantityPacks", "[PRIMARY.FACT] semi-additive - the stock signal"),
    (None, None, None, None, "QuarantineQuantityPacks", "Semi-additive - SUBTRACTED from available-for-decision"),
    (None, None, None, None, "ExpiryBucket, DaysToExpiry, ValueAtCostUSD", "The expiry ladder and the money at risk"),
    (None, None, None, None, "DepletionPacks", "Opening - Closing, SIGNED. Sums to -828,815 over the history (stock is net GROWING). NOT demand - correlation with sales+hospital is 0.004"),
    (None, None, None, None, "FEFOApplicableFlag / FEFOViolationFlag", "49.5 % violation on 30,633 applicable lot-days -> drives 'redistribute' vs 'reduce orders'"),
    (None, None, None, "WarehouseLotID", None, "[DEGENERATE] the lot. Joins 05's WarehouseLotID in the recall bridge"),

    (7, "07_iot_streaming_data (EET)", "FactThermalExposureHourly (reused)", "WarehouseKey", None,
     "262,349 device-hours. Already carries WarehouseKey - rolls up to the integration grain"),
    (None, None, "FactExcursion (EXTENDED in M5)", "WarehouseKey", None,
     "[ADDED IN M5] 781 episodes. The fact had ZoneKey and VehicleKey only, so a breach could not be drilled across to warehouse. Resolved from DimZone for storage episodes and from the shipment destination for transit episodes"),
    (None, None, "DimZone (EET-local, EXTENDED in M5)", "WarehouseKey", None,
     "[ADDED IN M5] 24 zones + Unknown; warehouse was held as TEXT. Only 15 of 24 StorageZoneIDs also exist in ier.DimStorageZone's 84 -> conform at WAREHOUSE, and publish the 24/84 (28.6 %) instrumentation gap as a KPI"),
    (None, None, "(measures)", None, "MinutesOutOfRange, DegreeMinutes", "[PRIMARY.FACT] additive - the breach exposure"),
    (None, None, None, None, "ExcursionCount, SeverityBand, PeakDeviationC", "Drives the cold-chain flag (Major / >120 degC-min in 30 d) and the quarantine candidate (Critical)"),
    (None, None, None, None, "MKT_C", "Non-additive; recomputed on roll-up, never averaged"),
    (None, None, None, "LotKey", None, "-> DimBatch. 80 distinct batches have at least one excursion"),

    (8, "(cross-source, NEW in M5)", "FactInventoryPosition360 (NEW)", None, None,
     "PERIODIC SNAPSHOT at durable medicine x warehouse x DAY, on a DENSE spine. Built by DRILL-ACROSS: each source fact is reduced to this grain FIRST, then the eight aggregates are joined. Never a transaction-level multi-fact join"),
    (None, None, "FactMedicineMonth360 (NEW)", None, None,
     "PERIODIC SNAPSHOT at durable medicine x warehouse x MONTH (warehouse -1 = national), for the measures that only exist monthly: hospital forecast vs consumed, forecast accuracy, OTIF %, freight cost per unit, gross margin"),
    (None, None, "FactBatchLifecycle (NEW)", None, None,
     "ACCUMULATING SNAPSHOT, one row per production batch, 8 role-playing dates. Coverage measured: manufactured/released/expiry 601 (100 %), shipped 596, received 580, first stored 580, first excursion 80, sold through via 05"),
    (None, None, "BridgeRecallImpact (NEW)", None, None,
     "FACTLESS bridge excursion -> lot -> warehouse -> pharmacy -> sale day. Possible because 100 % of 568,010 sales rows carry WarehouseLotID + ProductionBatchID + SourceWarehouseID. 06 is excluded: it has no lot"),
]


# ---------------------------------------------------------------------------
# Transform.OLTP
# ---------------------------------------------------------------------------
TRANSFORM_ROWS = [
    (1, "DurableMedicineKey", "DimMedicineDurable (NEW)", "INTEGER",
     "dense_rank() OVER (ORDER BY MedicineID) over sdi.DimMedicine where MedicineKey > 0, GROUP BY MedicineID; attributes taken with any_value() because only PresClass differs between versions; CurrentMedicineKey = max(MedicineKey) FILTER (IsCurrent='Y'); plus the (-1,'UNKNOWN') member",
     "", "63 members + Unknown. THE durable key (D4)"),
    (2, "SourceWarehouseID", "FactPharmacySales (SDI, EXTENDED)", "VARCHAR",
     "Carried through from ods.pharmacy_sales unchanged, as a DEGENERATE column. NOT resolved to WarehouseKey inside sdi: that would make sdi_transform read ier.DimWarehouse, which ier_28 copies FROM sdi - a build cycle. ai resolves it in one join",
     "", "100 % populated. Keeps SDI standalone-buildable"),
    (3, "WarehouseLotID / ProductionBatchID", "FactPharmacySales (SDI, EXTENDED)", "VARCHAR",
     "Same: degenerate columns carried through from the ODS",
     "", "Feed the recall bridge and the lifecycle's 'sold through' milestone"),
    (4, "WarehouseKey", "FactExcursion (EET, EXTENDED)", "INTEGER",
     "Storage episodes: DimZone.WarehouseKey. Transit episodes: the shipment's DestinationWarehouseID via DimVehicle. -1 where neither applies",
     "", "Without it a breach cannot reach the integration grain"),
    (5, "WarehouseKey", "DimZone (EET, EXTENDED)", "INTEGER",
     "Resolve the text WarehouseID against ier.DimWarehouse at build time in eet_20_dims.sql",
     "", "The dim carried warehouse as TEXT, so EET could not roll up by key"),
    (6, "the dense spine", "ai._spine", "composite",
     "CROSS JOIN DimDate (the window) x DimMedicineDurable (ACTIVE only: manufactured, shipped, stored or sold at least once in the trailing 365 days) x DimWarehouse (WarehouseKey > 0)",
     "", "~11,718 rows per refresh month. Makes a STOCKOUT (a zero row) visible; ier.agg_wh_med_day cannot show one on its newest day"),
    (7, "demand -> the shared grain", "ai._da_demand", "composite",
     "(a) Pharmacy: sum(QuantitySold), sum(NetSales), sum(GrossMargin) GROUP BY durable medicine, SourceWarehouseID -> WarehouseKey, DateKey. (b) Hospital: monthly ConsumedQty / DispensedQty / UnfulfilledDemand divided evenly across the days of the month, then allocated to warehouses by that warehouse's share of the medicine's pharmacy sales in the SAME month; equal shares across stocking warehouses when the medicine had no sales",
     "", "ASSUMPTION. Test AI-T6 asserts the allocated daily values sum back EXACTLY to 06's monthly totals per medicine"),
    (8, "supply -> the shared grain", "ai._da_supply", "composite",
     "Batches released: count(*) and sum(ReleasedQuantityPacks) by BatchReleaseDateKey. Shipped: sum(ShippedQuantityPacks) by DispatchDateKey and destination warehouse. In transit AS AT a day: lines whose DispatchDateKey <= day and (StockedDateKey IS NULL OR StockedDateKey > day). Received: sum(ReceivedQuantityPacks) by ReceiptDateKey",
     "", "In-transit is SEMI-ADDITIVE: never summed across days"),
    (9, "stock -> the shared grain", "ai._da_stock", "composite",
     "sum of ClosingQuantityPacks, AvailableQuantityPacks, QuarantineQuantityPacks, ExpiredQuantityPacks, ValueAtCostUSD; near-expiry packs and value pivoted by ExpiryBucket (Expired / 0-30 / 31-60 / 61-90 / >90) GROUP BY durable medicine, WarehouseKey, SnapshotDateKey",
     "", "Semi-additive: summed across medicine and warehouse, NEVER across days"),
    (10, "cold chain -> the shared grain", "ai._da_coldchain", "composite",
     "sum(ReadingsCount), sum(MinutesOutOfRange), sum(DegreeMinutes) from FactThermalExposureHourly; count(*) and count(DISTINCT LotKey) from FactExcursion by EpisodeStartDateKey; lots at risk and quarantine candidates from the severity / degree-minute rules in config/ai_thresholds.yaml",
     "", "The ONLY cold-chain numbers the 360 fact carries; the reading grain stays in EET"),
    (11, "FactInventoryPosition360", "FactInventoryPosition360 (NEW)", "composite",
     "LEFT JOIN the four drill-across CTEs onto ai._spine on (DurableMedicineKey, WarehouseKey, DateKey), coalescing every measure to 0",
     "", "PERIODIC SNAPSHOT. PK = the three-part grain key (test AI-T7)"),
    (12, "AvgDailyDemand30", "FactInventoryPosition360", "NUMERIC(14,4)",
     "avg(UnitsSold + HospitalConsumedAlloc) over the trailing 30 days per (DurableMedicineKey, WarehouseKey); NULL when fewer than 7 days are observed",
     "", "Non-additive. Window = config demand.trailing_window_days"),
    (13, "SafetyStockPacks", "FactInventoryPosition360", "NUMERIC(14,4)",
     "z * stddev_samp(daily demand over the trailing 90 days) * sqrt(LeadTimeDays), with z = 1.645 from a 95 % service level",
     "", "Non-additive. Lead time MEASURED (median 2 d), not typed in"),
    (14, "ReorderPointPacks", "FactInventoryPosition360", "NUMERIC(14,4)",
     "AvgDailyDemand30 * LeadTimeDays + SafetyStockPacks",
     "", "Non-additive. Answers IER R12, previously NOT ANSWERABLE"),
    (15, "AvailableForDecisionPacks", "FactInventoryPosition360", "INTEGER",
     "AvailablePacks - QuarantinedPacks - packs on cold-chain-flagged lots (severity >= Major OR > 120 degC-min in the trailing 30 days)",
     "", "Semi-additive. Test AI-T11: <= AvailablePacks and >= 0"),
    (16, "DaysOfCover / ProjectedStockoutDate", "FactInventoryPosition360", "NUMERIC / DATE",
     "AvailableForDecisionPacks / NULLIF(AvgDailyDemand30, 0); the date is SnapshotDate + DaysOfCover days. Published as NULL, never as a huge number, when demand is 0",
     "", "Non-additive. Answers IER R15"),
    (17, "ExpiryWasteRiskPacks", "FactInventoryPosition360", "INTEGER",
     "max(0, NearExpiry90Packs - AvgDailyDemand30 * DaysToExpiry)",
     "", "Near-expiry packs that demand cannot absorb in time"),
    (18, "ActionFlag / ActionReason / SuggestedReorderPacks", "FactInventoryPosition360", "VARCHAR / INTEGER",
     "CASE by priority, first match wins: Quarantine & investigate > Reorder now > Expedite > Transfer > Push sales / redistribute > Reduce orders > OK. ActionReason carries the numbers behind the flag. SuggestedReorderPacks = max(0, ReorderPoint + AvgDailyDemand30 * 7 - AvailableForDecision - InTransit)",
     "", "Exactly one flag per row (test AI-T10). All thresholds from config/ai_thresholds.yaml"),
    (19, "FactMedicineMonth360", "FactMedicineMonth360 (NEW)", "composite",
     "Re-aggregate the daily fact to month end, then LEFT JOIN the measures that only exist monthly: hospital ForecastDemand vs ConsumedQty (UNALLOCATED, warehouse = -1), forecast accuracy = 1 - abs(forecast - consumed)/NULLIF(consumed,0), OTIF % = sum(OTIFCount)/count(*), freight cost per unit = sum(FreightCostUSD)/NULLIF(sum(ShippedQuantityPacks),0), gross margin, worst MKT",
     "", "Keeps monthly measures off the daily fact, so no allocation is forced on them"),
    (20, "FactBatchLifecycle", "FactBatchLifecycle (NEW)", "composite",
     "One row per BatchKey. min() of each milestone's date key across the facts: manufactured and released from FactManufacturingBatch, first shipped from FactShipmentLine, first received from FactInventoryReceipt, first stored from FactInventorySnapshot, first excursion from FactExcursion, depleted = the last day with stock, expiry from the batch. Lags are date-key differences. FinalStatus = Sold through / In stock / Expired / Quarantine candidate",
     "", "ACCUMULATING SNAPSHOT: rows are UPDATEd as later milestones arrive, so a refresh visibly moves batches forward. Test AI-T8: milestone dates non-decreasing"),
    (21, "BridgeRecallImpact", "BridgeRecallImpact (NEW)", "composite",
     "FactExcursion (LotKey -> ProductionBatchID) -> FactInventorySnapshot (WarehouseLotID, WarehouseKey) -> FactPharmacySales on WarehouseLotID (the M5 degenerate column) -> DimPharmacy, DimDate. Measures: PacksSold, NetSalesUSD",
     "", "FACTLESS bridge. 06 excluded - no lot. Hospitals appear as warehouse-level exposure only"),
    (22, "thresholds", "stg._ai_thresholds", "n/a",
     "config/ai_thresholds.yaml loaded into a DuckDB table by transform/transform_lib.load_ai_thresholds(); every rule above reads the values from that table",
     "", "M3 lesson P35: one file, one definition, or two measures disagree"),
    (23, "rejected rows", "ods.rejected_rows", "n/a",
     "Any new AI-side validation matches rows already rejected on natural key AND the raw_row's etl_batch_id, so a bad row is rejected ONCE",
     "", "M3 lesson P27"),
    (24, "generator state", "ai_generate (7 threads)", "n/a",
     "Each thread seeds its state from VALIDATED ODS rows only (pg_input_is_valid for dates, and not in ods.rejected_rows for the same key + batch)",
     "", "M3 lesson P28: a deliberately-bad 2026-13-45 date won max(SnapshotDate) and crashed the generator"),
    (25, "file hand-off", "ai_generate -> landing / stream_landing", "n/a",
     "Every thread writes to a temp name and then renames, so the file-watcher can never pick up a half-written file. Batch files -> landing/, 07 micro-batches -> data/stream_landing/",
     "", "_write_csv(atomic=True); existing routing then carries the files"),
    (26, "query variants", "meta.query_log", "n/a",
     "ALTER TABLE meta.query_log ADD COLUMN variant TEXT. Each business question is run three ways and timed: naive (transaction-grain multi-fact join, which FANS OUT), drill_across, agg",
     "", "The existing 'optimized' BOOLEAN cannot hold three values"),
    (27, "pipeline health", "meta.task_event_log / dag_run_log / sla_log", "n/a",
     "Airflow's metadata DB is SQLite, so Grafana cannot read DAG history. on_failure / on_retry / on_success callbacks on every task write the events to Postgres instead",
     "", "The unified observability dashboard reads these three tables"),
]


# ---------------------------------------------------------------------------
# Dim.Tables
# ---------------------------------------------------------------------------
DIM_SECTIONS = [
    ("DimMedicineDurable  (NEW in M5 - the durable key, decision D4)", [
        ("Primary/Surrogate Key:", "DurableMedicineKey (dense_rank over MedicineID)"),
        ("Natural Key:", "MedicineID"),
        ("Attributes:", "MedicineID, MedName, TherapeuticClass, DiseaseCategory, ICD10Category, ColdChainFlag, ControlledMedFlag, PackSize, BaseUOM, ShelfLife, StorageMinTempC, StorageMaxTempC, MaxHumidityPct, CurrentMedicineKey"),
        ("Grain:", "One row per medicine, across ALL of its SCD2 versions"),
        ("Rows / members:", "63 + (-1 Unknown) = 64   |   source: sdi.DimMedicine (73 version rows for 63 medicines)"),
        ("SCD:", "Type 1 - it carries only attributes that never change. Profiling: only PresClass differs between versions (flips logged in meta.generation_log.presclass_changed: MED022, MED001, MED037, MED017, MED040)"),
        ("Why it exists:", "All three marts join the POINT-IN-TIME version: 50,355 sales rows, 10,272 inventory rows and 7,930 sensor rows sit on non-current MedicineKeys. Any cross-mart GROUP BY MedicineKey therefore answers 'per medicine-version'. The durable key makes 'per medicine' possible without losing point-in-time attributes, which stay reachable through CurrentMedicineKey and through each fact's own MedicineKey"),
        ("Role-playing:", "none"),
    ]),
    ("DimDate  (CONFORMED, reused unchanged)", [
        ("Primary/Surrogate Key:", "DateKey (YYYYMMDD)"),
        ("Natural Key:", "FullDate (DATE)"),
        ("Grain:", "One row per calendar day"),
        ("Rows / members:", "2,557 + (-1) = 2,558   |   2023-01-01 .. 2029-12-31 (verified: max DateKey = 20291231)"),
        ("Conformance audit:", "sdi vs ier: 0 keys missing either way. sdi vs eet: 0 keys missing either way"),
        ("SCD:", "Type 0"),
        ("Role-playing in the AI facts:", "SnapshotDate, MonthEndDate, and on FactBatchLifecycle eight milestones: Manufactured, Released, FirstShipped, FirstReceived, FirstStored, FirstExcursion, Depleted, Expiry"),
        ("Note:", "The catch-up months (2026-03/04/05) and both refresh months (2026-06/07) are already inside the range, so the M3 P30 republish cascade cannot fire"),
    ]),
    ("DimMedicine  (CONFORMED SCD2, reused unchanged)", [
        ("Primary/Surrogate Key:", "MedicineKey"),
        ("Natural Key:", "MedicineID + EffectiveFrom"),
        ("Grain:", "One row per medicine per version"),
        ("Rows / members:", "73 (64 current, 9 superseded) for 63 medicines"),
        ("Conformance audit:", "Identical 20-column structure and identical key set in sdi, ier and eet; 0 mismatches"),
        ("SCD:", "Type 2 on PresClass, with EffectiveFrom / EffectiveTo / IsCurrent"),
        ("Use in the constellation:", "Kept on every integrated fact as a secondary column so point-in-time attributes (PresClass, ProductStatus) stay queryable; the grain key is DurableMedicineKey"),
    ]),
    ("DimWarehouse  (CONFORMED, reused - now reachable from SDI too)", [
        ("Primary/Surrogate Key:", "WarehouseKey"),
        ("Natural Key:", "WarehouseID (WH001..WH006)"),
        ("Attributes:", "WarehouseGLN, WarehouseName, LocationKey, WarehouseTotalCapacityPacks, StorageZoneCount, ColdZoneCount, ColdChainCapableFlag"),
        ("Rows / members:", "6 + (-1) = 7. Identical in ier and eet (0 mismatches)"),
        ("M5 change:", "FactPharmacySales gains a degenerate SourceWarehouseID (100 % populated in 05) that ai resolves to WarehouseKey; FactExcursion gains a real WarehouseKey. Those two additions are what make the integration grain reachable from all four domains"),
        ("Geography:", "WH003 Dallas TX (LocationKey 7), WH005 Atlanta GA (16), WH002 Joliet IL (109), WH006 Worcester MA (112), WH004 Ontario CA (110), WH001 Allentown PA (113). Only Dallas and Atlanta also hold pharmacies; all six STATES do"),
        ("SCD:", "Type 1"),
    ]),
    ("DimLocation  (CONFORMED, reused unchanged)", [
        ("Primary/Surrogate Key:", "LocationKey"),
        ("Natural Key:", "City + State + Country"),
        ("Rows / members:", "22 + (-1) = 23. Identical in sdi, ier and eet (0 mismatches)"),
        ("Coverage:", "LocationKeys 1-18 carry the 109 pharmacies and 13 hospitals; 109/110/112/113 were added by ier_21 for warehouse cities and hold no demand point"),
        ("Use in the constellation:", "Reached by ROLL-UP from DimWarehouse, DimPharmacy and DimHospital. Not a direct FK on any AI fact"),
        ("SCD:", "Type 1, INSERT-only extension"),
    ]),
    ("DimBatch  (CONFORMED, reused - now reachable from SDI too)", [
        ("Primary/Surrogate Key:", "BatchKey"),
        ("Natural Key:", "ProductionBatchID  <-- NOT WarehouseLotID"),
        ("Rows / members:", "601 + (-1) = 602. Identical in ier and eet (0 mismatches)"),
        ("Important:", "There is NO DimLot in any schema. WarehouseLotID is a DEGENERATE column on the IER facts, and eet.*.LotKey points at DimBatch, i.e. at the batch. FactBatchLifecycle is therefore at batch grain; lot-level steps use the degenerate lot id (M4 transform fix 2)"),
        ("M5 change:", "FactPharmacySales gains a degenerate ProductionBatchID, so a batch's 'sold through' milestone and the recall bridge become buildable"),
        ("SCD:", "Type 1"),
    ]),
    ("DimPlant / DimCarrier  (CONFORMED, reused unchanged)", [
        ("Rows / members:", "DimPlant 4 + (-1) = 5 ; DimCarrier 5 + (-1) = 6. Both identical in ier and eet (0 mismatches)"),
        ("Use:", "DimPlant on FactBatchLifecycle and FactMedicineMonth360; DimCarrier on FactMedicineMonth360 (OTIF and freight)"),
        ("SCD:", "Type 1"),
    ]),
    ("DimPharmacy / DimHospital  (SDI-local, reused)", [
        ("Rows / members:", "DimPharmacy 108 + (-1) = 109 ; DimHospital 12 + (-1) = 13"),
        ("Use:", "DimPharmacy is a direct FK on BridgeRecallImpact (which pharmacies sold a breached lot). DimHospital stays on FactHospitalDemand only - 06 has no lot, so hospitals cannot appear in the bridge"),
        ("SCD:", "Type 1"),
    ]),
    ("DimStorageZone (IER) vs DimZone (EET)  -  NOT CONFORMED, and why that is accepted", [
        ("ier.DimStorageZone:", "84 + (-1) = 85 members. Surrogate StorageZoneKey, natural key StorageZoneID, real WarehouseKey. 12 / 12 / 12 / 24 / 12 / 12 zones per warehouse, from 04"),
        ("eet.DimZone:", "24 + (-1) = 25 members. Surrogate ZoneKey, natural key ZoneNaturalKey = WarehouseID-StorageZoneID, warehouse held as TEXT (a real WarehouseKey is ADDED in M5). 4 zones per warehouse, from 07"),
        ("Overlap:", "Only 15 of the 24 EET StorageZoneIDs also exist among IER's 84"),
        ("Decision:", "The constellation conforms at WAREHOUSE, which is the integration grain anyway. Zone stays a mart-local dim in both marts. Forcing one zone dim would mean inventing members on one side or dropping them on the other"),
        ("The business value of the gap:", "Only 24 of 84 storage zones (28.6 %) are instrumented. 'Packs of cold-chain stock held in zones with no sensor' becomes its own KPI on the 360 Executive Overview - unmonitored cold-chain stock is a compliance exposure, not a modelling nuisance"),
    ]),
    ("DimDevice / DimVehicle / DimTime  (EET-local, reused unchanged)", [
        ("Rows / members:", "DimDevice 891 + (-1) = 892 ; DimVehicle 883 + (-1) = 884 ; DimTime 1,440 + (-1) = 1,441"),
        ("Note:", "DimVehicle grew from 867 (M4) and DimDevice from 891 because the M4 stream rehearsal added members. Informational only - no AI fact joins them"),
        ("Use in the constellation:", "None directly. Cold-chain measures reach the 360 fact already aggregated to warehouse x day"),
    ]),
    ("Junk dimensions (reused unchanged, mart-local)", [
        ("IER:", "DimMfgStatus 102, DimDeliveryStatus 33, DimInventoryStatus 28"),
        ("EET:", "DimReadingQuality 25, DimBreachKind 6, DimSeverity 4"),
        ("Use:", "DimSeverity drives the cold-chain flag thresholds; the others stay on their own facts"),
    ]),
]


# ---------------------------------------------------------------------------
# Fact.Table
# ---------------------------------------------------------------------------
FACT_SECTIONS = [
    ("FactInventoryPosition360  (NEW - PERIODIC SNAPSHOT, the heart of the constellation)", [
        ("Grain:", "ONE ROW PER durable medicine x warehouse x DAY. Dense: every active medicine x every warehouse x every day in the window exists, even with zero stock and zero sales - which is the only way a stockout is visible"),
        ("Fact type:", "Periodic snapshot"),
        ("Primary/Surrogate Key:", "(SnapshotDateKey, DurableMedicineKey, WarehouseKey)"),
        ("Keys (FKs):", "SnapshotDateKey (DimDate), DurableMedicineKey (DimMedicineDurable), WarehouseKey (DimWarehouse), MedicineKey (DimMedicine - the current version, for point-in-time attributes)"),
        ("Demand measures (additive):", "UnitsSold, NetSalesUSD, GrossMarginUSD, HospitalConsumedAlloc, HospitalDispensedAlloc, UnfulfilledDemandAlloc"),
        ("Supply measures (additive):", "BatchesReleased, QtyReleasedPacks, QtyShippedPacks, QtyReceivedPacks"),
        ("Supply measures (semi-additive):", "QtyInTransitPacks - an as-at-day balance; summing it across days would double-count the same shipment"),
        ("Stock measures (semi-additive):", "OnHandPacks, AvailablePacks, QuarantinedPacks, ColdChainFlaggedPacks, AvailableForDecisionPacks, NearExpiry30Packs / 60 / 90, ValueAtRiskUSD, ValueAtCostUSD, UnmonitoredZonePacks - summable across medicine and warehouse, NEVER across days"),
        ("Stock measures (additive):", "ExpiredPacks, FEFOViolationPacks"),
        ("Cold-chain measures (additive):", "ReadingsCount, MinutesOutOfRange, DegreeMinutes, ExcursionCount"),
        ("Cold-chain measures (semi-additive):", "LotsAtRisk, QuarantineCandidateLots"),
        ("Derived measures (non-additive):", "AvgDailyDemand30, DemandStdDev90, SafetyStockPacks, ReorderPointPacks, DaysOfCover, ProjectedStockoutDate, ExpiryWasteRiskPacks, SuggestedReorderPacks, ActionFlag, ActionReason, SupplyDemandRatio"),
        ("How it is built:", "DRILL-ACROSS. Each source fact is reduced to the three-part grain in its own CTE first, then the four aggregate sets are LEFT JOINed onto the dense spine. A direct transaction-level join of FactPharmacySales x FactInventorySnapshot would multiply each sales row by every lot of that medicine in every warehouse - the fan-out trap the naive benchmark variant demonstrates on purpose"),
        ("Rows at baseline:", "~63 active medicines x 6 warehouses x ~1,250 days  ~=  160,000 (the spine is restricted to days where at least one domain has data)"),
        ("Rows per AI refresh:", "~11,718 (63 x 6 x 31)"),
        ("Indexes (DuckDB):", "(SnapshotDateKey), (DurableMedicineKey, SnapshotDateKey), (WarehouseKey, SnapshotDateKey), (ActionFlag) "),
        ("Partitioning (Parquet):", "Monthly by SnapshotDate under marts/partitions/ai/ - benchmarked table-vs-Parquet and reported honestly (on WSL/DrvFS, M3 measured Parquet 3.6x SLOWER than the DuckDB table)"),
        ("Tests:", "AI-T1 PK unique; AI-T7 no fan-out; AI-T9 dense; AI-T10 exactly one ActionFlag; AI-T11 AvailableForDecision <= Available and >= 0"),
    ]),
    ("FactMedicineMonth360  (NEW - PERIODIC SNAPSHOT at month grain)", [
        ("Grain:", "ONE ROW PER durable medicine x warehouse x MONTH. WarehouseKey = -1 carries the measures that exist only nationally (the unallocated 06 measures)"),
        ("Fact type:", "Periodic snapshot"),
        ("Primary/Surrogate Key:", "(MonthKey, DurableMedicineKey, WarehouseKey)"),
        ("Keys (FKs):", "MonthKey (DimDate, month end), DurableMedicineKey, WarehouseKey, PlantKey, CarrierKey"),
        ("Why it exists:", "Four measure families have no daily equivalent: hospital forecast vs consumed (06 is monthly), OTIF (a shipment is on time or not, per shipment), freight cost per unit, and gross margin per month. Putting them on the daily fact would force an allocation that has no basis in the data"),
        ("Additive measures:", "UnitsSold, NetSalesUSD, GrossMarginUSD, HospitalForecastPacks, HospitalConsumedPacks, HospitalDispensedPacks, BatchesReleased, PacksShipped, PacksReceived, OnTimeCount, InFullCount, OTIFCount, ShipmentLines, FreightCostUSD"),
        ("Semi-additive:", "ClosingStockPacks, AvailableForDecisionPacks (month end)"),
        ("Non-additive:", "ForecastAccuracyPct, ServiceLevelPct, OTIFPct, FreightCostPerUnitUSD, WorstMKT_C, SupplyDemandRatio, AvgDaysOfCover"),
        ("Baseline numbers available:", "OTIF 889 / 999 = 88.99 % at the IER baseline (pre-computed in 03 and independently recomputed); 756 hospital rows per month x 41 months"),
        ("Rows at baseline:", "~63 x 7 x 41  ~=  18,000"),
        ("Tests:", "AI-T1 PK unique; AI-T6 allocated daily hospital demand sums back to these monthly totals"),
    ]),
    ("FactBatchLifecycle  (NEW - ACCUMULATING SNAPSHOT)", [
        ("Grain:", "ONE ROW PER PRODUCTION BATCH. The row is UPDATEd as later milestones arrive, so a refresh visibly moves batches forward"),
        ("Fact type:", "Accumulating snapshot"),
        ("Primary/Surrogate Key:", "BatchKey"),
        ("Role-playing dates (8):", "ManufacturedDateKey, ReleasedDateKey, FirstShippedDateKey, FirstReceivedDateKey, FirstStoredDateKey, FirstExcursionDateKey, DepletedDateKey, ExpiryDateKey - all DimDate"),
        ("Other keys (FKs):", "DurableMedicineKey, MedicineKey, PlantKey, FirstWarehouseKey, MfgStatusKey"),
        ("Milestone coverage (MEASURED):", "manufactured / released / expiry 601 of 601 (100 %); shipped 596; received 580; first stored 580; first excursion 80; sold through via 05's ProductionBatchID"),
        ("Lag measures (additive):", "DaysOrderToRelease, DaysReleaseToShip, DaysShipToReceive, DaysReceiveToStore, DaysStoreToDeplete, ShelfLifeConsumedDays"),
        ("Quantity measures (additive):", "QtyPlannedPacks, QtyReleasedPacks, QtyShippedPacks, QtyReceivedPacks, QtySoldPacks, QtyExpiredPacks"),
        ("Quantity measures (semi-additive):", "QtyOnHandPacks (as at the latest snapshot)"),
        ("Cold-chain measures:", "ExcursionCount (additive), WorstSeverityBand, WorstMKT_C, TotalDegreeMinutes"),
        ("Non-additive:", "FinalStatus = Sold through / In stock / Expired / Quarantine candidate ; YieldPct ; CostPerReleasedPackUSD"),
        ("What it CANNOT carry:", "A hospital-side milestone (06 has no batch column) and a pack-level chain of custody (nothing exists below SSCC18). Both are stated in the report"),
        ("Rows at baseline:", "601, growing by ~16-24 per refresh month"),
        ("Tests:", "AI-T8 milestone dates non-decreasing, milestone by milestone"),
    ]),
    ("BridgeRecallImpact  (NEW - FACTLESS BRIDGE, the recall chain)", [
        ("Grain:", "excursion episode x lot x warehouse x pharmacy x sale day"),
        ("Fact type:", "Factless bridge (with two additive measures for convenience)"),
        ("Keys (FKs):", "ExcursionKey, BatchKey, WarehouseKey, PharmacyKey, SaleDateKey, DurableMedicineKey; WarehouseLotID as a degenerate lot id"),
        ("Why it is possible:", "100 % of 568,010 ODS sales rows carry WarehouseLotID, ProductionBatchID and SourceWarehouseID. The chain excursion -> lot -> warehouse -> pharmacy -> sale is therefore complete once FactPharmacySales keeps those columns (the M5 conformance fix)"),
        ("Measures (additive):", "PacksSold, NetSalesUSD - the exposure of a recall"),
        ("What is MISSING:", "06 hospital demand carries no lot, batch or shipment, so hospitals cannot appear here. The 360 Cold-Chain page shows pharmacy-level exposure from this bridge and WAREHOUSE-level exposure for hospitals, and says so on the page"),
        ("Rows at baseline:", "driven by the 80 batches that have at least one excursion; estimated 20k-60k pharmacy-lot-day pairs"),
    ]),
    ("The 10 existing facts  (reused, NOT duplicated)", [
        ("Status:", "FactPharmacySales, FactHospitalDemand (SDI); FactManufacturingBatch, FactShipmentLine, FactInventoryReceipt, FactInventorySnapshot (IER); FactSensorReading, FactThermalExposureHourly, FactExcursion, FactLotMonitoring (EET) all stay in their own schemas"),
        ("How ai reaches them:", "ai_10_constellation_views.sql creates v_fact_* views over each one, so the whole 13-fact constellation is queryable from a single schema without copying a single row"),
        ("Extensions made in M5:", "FactPharmacySales + SourceWarehouseID / WarehouseLotID / ProductionBatchID (degenerate); FactExcursion + WarehouseKey. Nothing else in the three marts changes"),
        ("Row counts at baseline:", "567,985 / 30,996 / 601 / 1,071 / 1,041 / 120,304 / 293,584 / 262,349 / 781 / 10,772"),
        ("Regression:", "SDI 19 tests + IER 25 tests + EET 8 tests must stay green on every ai_transform run (test AI-T13), and sdi == mart, ier == mart_ier, eet == mart_eet must still hold"),
    ]),
]


# ---------------------------------------------------------------------------
# Star.Schema (the final bus matrix)
# ---------------------------------------------------------------------------
BUS_FACTS = [
    "FactPharmacySales (SDI)",
    "FactHospitalDemand (SDI)",
    "FactManufacturingBatch (IER)",
    "FactShipmentLine (IER)",
    "FactInventoryReceipt (IER)",
    "FactInventorySnapshot (IER)",
    "FactSensorReading (EET)",
    "FactThermalExposureHourly (EET)",
    "FactExcursion (EET)",
    "FactLotMonitoring (EET)",
    "FactInventoryPosition360 (AI)",
    "FactMedicineMonth360 (AI)",
    "FactBatchLifecycle (AI)",
    "BridgeRecallImpact (AI)",
]

# dim name -> {fact column index (1-based within BUS_FACTS): marker}
BUS_ROWS = [
    ("DimDate", {1: "X", 2: "X", 3: "X", 4: "X", 5: "X", 6: "X", 7: "X", 8: "X", 9: "X", 10: "X", 11: "X", 12: "X", 13: "X", 14: "X"}),
    ("DimMedicine (SCD2)", {1: "X", 2: "X", 3: "X", 4: "X", 5: "X", 6: "X", 7: "X", 8: "X", 9: "X", 10: "X", 11: "X", 12: "X", 13: "X"}),
    ("DimMedicineDurable (NEW M5)", {1: "R", 2: "R", 3: "R", 4: "R", 5: "R", 6: "R", 7: "R", 8: "R", 9: "R", 10: "R", 11: "X", 12: "X", 13: "X", 14: "X"}),
    ("DimWarehouse", {1: "D->X (M5)", 4: "X", 5: "X", 6: "X", 7: "X", 8: "X", 9: "X (M5)", 10: "X", 11: "X", 12: "X", 13: "X", 14: "X"}),
    ("DimLocation", {1: "R", 2: "R", 4: "R", 5: "R", 6: "R", 7: "R", 11: "R", 12: "R"}),
    ("DimBatch", {1: "D (M5)", 3: "X", 4: "X", 5: "X", 6: "X", 8: "X", 9: "X", 10: "X", 11: "R", 13: "X", 14: "X"}),
    ("DimPlant", {3: "X", 4: "X", 11: "R", 12: "X", 13: "X"}),
    ("DimCarrier", {4: "X", 7: "X", 8: "X", 9: "X", 12: "X"}),
    ("DimPharmacy", {1: "X", 14: "X"}),
    ("DimHospital", {2: "X"}),
    ("DimStorageZone (IER-local)", {5: "X", 6: "X", 11: "R"}),
    ("DimZone (EET-local)", {7: "X", 8: "X", 9: "X", 10: "X", 11: "R"}),
    ("DimDevice (EET-local)", {7: "X", 8: "X", 9: "X", 10: "X"}),
    ("DimVehicle (EET-local)", {4: "D", 7: "X", 8: "X", 9: "X", 10: "X"}),
    ("DimTime (EET-local)", {7: "X", 8: "R"}),
    ("DimMfgStatus (IER junk)", {3: "X", 13: "R"}),
    ("DimDeliveryStatus (IER junk)", {4: "X"}),
    ("DimInventoryStatus (IER junk)", {6: "X", 11: "R"}),
    ("DimReadingQuality (EET junk)", {7: "X"}),
    ("DimBreachKind (EET junk)", {7: "X", 8: "X", 9: "X"}),
    ("DimSeverity (EET junk)", {9: "X", 11: "R"}),
]


def star_schema_cells() -> dict:
    cells = {
        (1, 1): "Star Schema - Phase 4 BONUS (AI / All-Integrated): the ENTERPRISE FACT CONSTELLATION and its final conformed-dimension bus matrix (SDI + IER + EET + AI)",
        (3, 1): "The constellation - 13 facts + 1 bridge around one set of conformed dimensions. The 10 existing facts are REUSED, never copied:",
        (4, 1): "SDI   FactPharmacySales (transaction)  .  FactHospitalDemand (periodic snapshot, MONTH)",
        (5, 1): "IER   FactManufacturingBatch (transaction)  .  FactShipmentLine (ACCUMULATING snapshot, 4 milestones)  .  FactInventoryReceipt (transaction)  .  FactInventorySnapshot (periodic snapshot, DAY)",
        (6, 1): "EET   FactSensorReading (transaction)  .  FactThermalExposureHourly (periodic snapshot, HOUR)  .  FactExcursion (event)  .  FactLotMonitoring (factless coverage)",
        (7, 1): "AI    FactInventoryPosition360 (PERIODIC SNAPSHOT: durable medicine x warehouse x DAY)  .  FactMedicineMonth360 (PERIODIC SNAPSHOT: x MONTH)  .  FactBatchLifecycle (ACCUMULATING SNAPSHOT: 1 batch, 8 milestones)  .  BridgeRecallImpact (factless bridge)",
        (9, 1): "FINAL BUS MATRIX     X = direct foreign key   .   D = degenerate / natural key only   .   R = reached by roll-up through another conformed dim   .   (M5) = added or fixed in Milestone 5",
        (11, 1): "Dim \\ Fact",
    }
    for i, f in enumerate(BUS_FACTS, start=2):
        cells[(11, i)] = f
    r = 12
    for dim, marks in BUS_ROWS:
        cells[(r, 1)] = dim
        for col, mark in marks.items():
            cells[(r, col + 1)] = mark
        r += 1

    r += 1
    cells[(r, 1)] = "DIMENSIONS UNIFIED IN MILESTONE 5, AND HOW"
    r += 1
    for text in [
        "DimWarehouse  -  sdi.FactPharmacySales could not reach it at all, although 05 carries SourceWarehouseID on 100 % of 568,010 rows. FIX: degenerate SourceWarehouseID added at the source (sdi_31), resolved to WarehouseKey in ai.",
        "DimWarehouse  -  eet.FactExcursion had no WarehouseKey (only ZoneKey / VehicleKey), so a cold-chain breach could not be drilled across to the integration grain. FIX: WarehouseKey added in eet_01 + eet_33.",
        "DimMedicine   -  all three marts join the POINT-IN-TIME SCD2 version (50,355 + 10,272 + 7,930 fact rows on non-current versions), so a cross-mart per-medicine roll-up split one medicine into several buckets. FIX: DimMedicineDurable on MedicineID; every integrated fact uses it as the grain key and keeps MedicineKey beside it.",
        "DimBatch      -  sdi.FactPharmacySales could not reach it either. FIX: degenerate ProductionBatchID + WarehouseLotID added at the source. This is what makes BridgeRecallImpact and the 'sold through' lifecycle milestone possible.",
        "DimZone / DimStorageZone  -  two member sets (24 vs 84) with incompatible keys and only 15 overlapping natural keys; EET held warehouse as TEXT. FIX: WarehouseKey added to eet.DimZone; the constellation conforms at WAREHOUSE. The 24/84 (28.6 %) instrumentation gap is published as a KPI, not hidden.",
        "DimDate / DimLocation / DimCarrier / DimPlant  -  audited key by key: 0 mismatches in either direction, in all 10 comparisons. Reused unchanged.",
    ]:
        cells[(r, 1)] = text
        r += 1

    r += 1
    cells[(r, 1)] = "5 SOLVABLE DIMENSIONAL QUERIES (one per inventory pillar, plus the balance view)"
    r += 1
    cells[(r, 1)] = "Sno"
    cells[(r, 2)] = "Query (English)"
    cells[(r, 3)] = "Prove it solves the business problem"
    cells[(r, 4)] = "Facts joined (drill-across)"
    r += 1
    for sno, q, proof, facts in [
        (1, "For every medicine at every warehouse today: days of cover, reorder point, and the projected stockout date.",
         "STOCKOUT. Answers IER R12/R14/R15, all three previously marked NOT ANSWERABLE, because cover is now measured against REAL demand (05 + 06) and the reorder point against the MEASURED median lead time (2 days) from 03. agg_360_medicine_status.",
         "FactPharmacySales + FactHospitalDemand + FactInventorySnapshot + FactShipmentLine"),
        (2, "Which medicine x warehouse pairs hold more than 90 days of cover, and what is that capital worth?",
         "OVERSTOCK. On-hand alone cannot say 'too much' - only on-hand divided by demand can. ActionFlag 'Reduce orders' plus ValueAtCostUSD. agg_360_medicine_status.",
         "FactInventorySnapshot + FactPharmacySales + FactHospitalDemand"),
        (3, "Which near-expiry packs will demand NOT absorb before they expire, and where should they go?",
         "EXPIRY WASTE. max(0, NearExpiry90Packs - AvgDailyDemand30 * DaysToExpiry) beside sales velocity; FEFO compliance decides 'redistribute' vs 'reduce orders' (49.5 % of applicable lot-days are violations). agg_expiry_waste_vs_velocity.",
         "FactInventorySnapshot + FactPharmacySales"),
        (4, "How much stock is unsellable because the cold chain broke, and which pharmacies already sold packs from those lots?",
         "COLD-CHAIN BREACH. Excursion severity subtracts packs from AvailableForDecision; BridgeRecallImpact names the pharmacies (100 % lot lineage in 05). Also reports stock in the 60 of 84 zones with no sensor. agg_coldchain_stock_impact.",
         "FactExcursion + FactThermalExposureHourly + FactInventorySnapshot + FactPharmacySales"),
        (5, "Per medicine per month: demand vs supply vs closing stock, with forecast accuracy and OTIF.",
         "SUPPLY / DEMAND BALANCE. The one view that shows whether the network is converging or drifting - and, honestly, that the three source systems do not reconcile (measured correlation 0.004), published as a coherence indicator. agg_supply_demand_month.",
         "FactPharmacySales + FactHospitalDemand + FactManufacturingBatch + FactShipmentLine + FactInventorySnapshot"),
    ]:
        cells[(r, 1)] = sno
        cells[(r, 2)] = q
        cells[(r, 3)] = proof
        cells[(r, 4)] = facts
        r += 1

    r += 1
    cells[(r, 1)] = "Diagrams: docs/ai_constellation.mmd (all 14 facts around the shared dims) and docs/ai_master_dag.mmd (ai_master, the 7 generator threads and the cross-mart sensors). Render with mmdc -i <file>.mmd -o <file>.png -w 2400."
    r += 1
    cells[(r, 1)] = "Phase 0 evidence for every number on this sheet: docs/milestone5_discovery.md. Readable design: docs/ai_design.md. Thresholds: config/ai_thresholds.yaml."
    return cells


# ---------------------------------------------------------------------------
# Query.Layer  (appended sheet - Phase 1 item 5)
# ---------------------------------------------------------------------------
QUERY_LAYER = [
    ("TITLE", "Query layer - the five aggregates, the three benchmark variants, and how timing is measured", None, None),
    ("BLANK", None, None, None),
    ("H2", "1. Aggregate tables built in schema `ai` and published to `mart_ai`", None, None),
    ("HDR", "Aggregate", "Grain", "Answers / columns"),
    ("ROW", "agg_360_medicine_status",
     "latest SnapshotDateKey x DurableMedicineKey x WarehouseKey",
     "DaysOfCover, ReorderPointPacks, AvailableForDecisionPacks, QtyInTransitPacks, NearExpiry90ValueUSD, ColdChainStatus, ActionFlag, ActionReason, SuggestedReorderPacks. The single table behind the Executive Overview and the Action List."),
    ("ROW", "agg_supply_demand_month",
     "MonthKey x DurableMedicineKey (x TherapeuticClass)",
     "DemandPacks (sales + hospital), SupplyPacks (released, received), ClosingStockPacks, ForecastAccuracyPct, SupplyDemandRatio."),
    ("ROW", "agg_expiry_waste_vs_velocity",
     "DurableMedicineKey x WarehouseKey (latest day)",
     "NearExpiry30/60/90Packs, ExpectedDemandBeforeExpiryPacks, ExpiryWasteRiskPacks, ValueAtRiskUSD, SalesVelocityPacksPerDay, FEFOCompliancePct."),
    ("ROW", "agg_coldchain_stock_impact",
     "MonthKey x WarehouseKey x DurableMedicineKey",
     "PacksOnAtRiskLots, PacksOnQuarantineCandidateLots, ValueAffectedUSD, ExcursionCount, MinutesOutOfRange, UnmonitoredZonePacks, PharmaciesAffected (from BridgeRecallImpact)."),
    ("ROW", "agg_action_summary_day",
     "SnapshotDateKey x ActionFlag",
     "MedicineCount, PairCount, PacksAffected, ValueUSD. The trend that makes both refreshes visible on one chart."),
    ("BLANK", None, None, None),
    ("H2", "2. The three variants, per business question (decision D10)", None, None),
    ("HDR", "Variant", "What it is", "What it proves"),
    ("ROW", "naive",
     "ONE multi-fact join at transaction grain, e.g. FactPharmacySales JOIN FactInventorySnapshot ON medicine AND date",
     "The FAN-OUT trap. One sales row is multiplied by every lot of that medicine in every warehouse on that day, so the sales total comes out inflated. The benchmark prints the WRONG total beside the right one, plus the time. This is the single most important thing a constellation has to teach."),
    ("ROW", "drill_across",
     "Aggregate each fact to the conformed grain in its own CTE FIRST, then join the aggregates on (DurableMedicineKey, WarehouseKey, DateKey)",
     "Correct totals, and much faster than naive because each fact is scanned once and reduced before the join."),
    ("ROW", "agg",
     "Read the pre-built ai aggregate",
     "Correct and fastest. The number the dashboard actually reads."),
    ("BLANK", None, None, None),
    ("H2", "3. The five benchmarked questions", None, None),
    ("HDR", "ID", "Question", "Naive join that fans out"),
    ("ROW", "q1", "Days of cover and reorder status per medicine x warehouse on the latest day",
     "FactPharmacySales x FactInventorySnapshot on (MedicineKey, DateKey) - fans out by lots per medicine per warehouse"),
    ("ROW", "q2", "Overstock value per warehouse",
     "FactInventorySnapshot x FactPharmacySales x FactHospitalDemand - the hospital fact is MONTHLY, so joining it on a day key fans out by the days of the month"),
    ("ROW", "q3", "Expiry waste risk vs sales velocity per medicine x warehouse",
     "FactInventorySnapshot x FactPharmacySales at lot grain - every lot multiplied by every sale"),
    ("ROW", "q4", "Stock value on cold-chain-affected lots per warehouse",
     "FactExcursion x FactThermalExposureHourly x FactInventorySnapshot on DeviceKey and LotKey - exactly the per-lot blow-up that M4's e3_lot_status widget hit and had to be rewritten for"),
    ("ROW", "q5", "Demand vs supply vs closing stock per medicine per month",
     "five facts joined on (MedicineKey, DateKey) at their native grains - the worst case, and the clearest demonstration"),
    ("BLANK", None, None, None),
    ("H2", "4. How timing is measured", None, None),
    ("ROW", "Engine", "DuckDB 2.0.0 over marts/sdi_mart.duckdb, one connection per variant, in the ai_query DAG (dags/ai_query.py, pool=duckdb_writer)", None),
    ("ROW", "Clock", "time.perf_counter() around execute() + fetchall(), so fetch time is included - a query that returns 200k rows is not 'fast' because the plan was cheap", None),
    ("ROW", "Warm-up", "Each variant runs once discarded, then three timed runs; the MEDIAN of the three is logged. DuckDB caches, and reporting a cold first run next to a warm one would be dishonest", None),
    ("ROW", "Logged to", "meta.query_log with mart='ai', widget=<question id>, variant IN ('naive','drill_across','agg'), duration_ms, rows_returned, status. NOTE: a migration adds the variant column - the existing 'optimized' BOOLEAN cannot hold three values", None),
    ("ROW", "Correctness", "verify_variants_match() asserts drill_across and agg return identical keys, counts and money; floats compare with the 0.011 tolerance from query/ier_query_runner.py (M3 lesson P31, which failed a demo on a 397.73 vs 397.72 rounding edge). The naive variant is EXPECTED to differ and its difference is recorded as the fan-out error", None),
    ("ROW", "Cross-mart correctness", "Drill-across totals are asserted equal to the per-mart totals for the same period: sales units vs sdi.FactPharmacySales, on-hand packs vs ier.FactInventorySnapshot, readings vs eet.FactSensorReading (tests AI-T3, AI-T4, AI-T5)", None),
    ("ROW", "Partitions", "FactInventoryPosition360 exported monthly to marts/partitions/ai/ and benchmarked table-vs-Parquet. Reported honestly: M3 measured Parquet 3.6x SLOWER than the DuckDB table on WSL/DrvFS, and the partition's value is storage and selective access, not speed", None),
    ("ROW", "Indexes", "(SnapshotDateKey), (DurableMedicineKey, SnapshotDateKey), (WarehouseKey, SnapshotDateKey), (ActionFlag) on the 360 fact; (BatchKey) on the lifecycle; (ExcursionKey, PharmacyKey) on the bridge", None),
]


# ---------------------------------------------------------------------------
# Orchestration  (appended sheet - Phase 1 item 6)
# ---------------------------------------------------------------------------
ORCHESTRATION = [
    ("TITLE", "Orchestration - the master DAG, the cross-mart sensors, retries, SLA monitoring and the 7 generator threads", None, None),
    ("BLANK", None, None, None),
    ("H2", "1. ai_master - the single orchestrated workflow", None, None),
    ("ROW", "Trigger", "airflow dags trigger ai_master --conf '{\"period\":\"2026-06\",\"scenarios\":[\"demand_spike\",\"shipment_delay\"],\"bad_rows\":5}'", None),
    ("ROW", "Guard", "validate_conf REFUSES to run without a period. A constellation refresh that does not name its month would advance some sources and not others", None),
    ("ROW", "Task graph", "validate_conf -> ai_generate(period mode, 7 threads) -> [wait_sdi(period), wait_ier(period), wait_eet(period)] -> join(all_success) -> ai_transform -> [ai_query, ai_storage_metrics] -> check_sla -> finish", None),
    ("ROW", "Modularity", "The per-mart DAGs are NOT duplicated. ai_master drives them exactly the way they are already driven: files land in landing/ and data/stream_landing/, the watcher routes them, and each mart's existing Asset chain (ingest -> transform -> query/storage) runs on its own", None),
    ("ROW", "Why generation first", "An empty landing folder does not cascade (the trap hit in M3/M4). Starting the master with generation means the demo is ONE trigger", None),
    ("ROW", "Expected wall time", "8-14 minutes end to end, from the M3/M4 measured durations: ier_transform 59-288 s, sdi_transform 70-96 s, eet_transform 24-60 s, each query DAG 32-44 s, each storage DAG 17-27 s, plus ai_transform and the sensor poll intervals", None),
    ("BLANK", None, None, None),
    ("H2", "2. Cross-mart dependency sensors", None, None),
    ("HDR", "Option", "Mechanism", "Verdict"),
    ("ROW", "Asset conditions", "schedule=(sdi_mart_published & ier_mart_published & eet_mart_published) via AssetAll",
     "REJECTED as the primary gate: an Asset event carries NO period, so an event from a different month would satisfy it. Kept as the SECONDARY trigger so the mart DAGs keep cascading on their own"),
    ("ROW", "Deferrable ExternalTaskSensor", "ExternalTaskSensor(deferrable=True)",
     "REJECTED: a deferrable sensor needs the airflow triggerer process, which this install does not run (scheduler + api-server + dag-processor only)"),
    ("ROW", "Reschedule-mode task sensor", "@task.sensor(mode='reschedule', poke_interval=30) polling meta.pipeline_run for dag_id=<mart>_transform AND status='SUCCESS' AND the run's period",
     "CHOSEN. Period-aware, so it cannot be satisfied by the wrong month; reads Postgres, so Grafana sees the same evidence; and reschedule mode RELEASES the worker slot between pokes, which matters because the duckdb_writer pool has exactly one slot"),
    ("BLANK", None, None, None),
    ("H2", "3. Retries - shared default_args on every DAG", None, None),
    ("ROW", "Already in place", "retries 1-2, retry_delay 1 min, execution_timeout 10-60 min on every DAG except eet_refresh; dags/ida_dag_utils.py already writes a FAILED row to meta.pipeline_run on failure", None),
    ("ROW", "Added in M5", "retry_exponential_backoff=True, max_retry_delay=10 min, on_retry_callback and on_success_callback beside the existing on_failure_callback, and an 'eet'/'ai' branch in ida_dag_utils' phase derivation (it currently maps everything that is not 'ier' to P1_SDI)", None),
    ("ROW", "Deliberate retry", "One harmless, scripted retry is forced during the rehearsal (a task that fails its first attempt on a sentinel file) so the observability dashboard has a REAL retry to display rather than an empty panel", None),
    ("BLANK", None, None, None),
    ("H2", "4. SLA monitoring - two mechanisms, deliberately", None, None),
    ("ROW", "Airflow 3 reality", "The sla= parameter and sla_miss_callback= are still accepted by the signatures but the Airflow source marks both 'DEPRECATED - the SLA feature is removed in Airflow 3.0, to be replaced with DeadlineAlerts in 3.1'. They do nothing. We never use them", None),
    ("ROW", "DeadlineAlert", "Airflow 3.3.2 DOES support it: DAG(..., deadline=DeadlineAlert(reference=DeadlineReference.DAGRUN_QUEUED_AT, interval=timedelta(minutes=20), callback=AsyncCallback(sla_breach_callback))). Declared on ai_master. The callback MUST be `async def` - AsyncCallback.verify_callable() rejects a plain function with \"not awaitable\" and the DAG then fails to import", None),
    ("ROW", "check_sla task", "An ordinary task that reads config/ai_sla.yaml and compares (a) DAG run durations, (b) per-task durations, (c) data freshness = now() - the last loaded business date per source, against the configured thresholds, writing one row per check to meta.sla_log", None),
    ("ROW", "Why both", "Deadline callbacks are executed through the triggerer, which the start routine now starts (Milestone 5 added `airflow triggerer` to it); and meta.sla_log is what Grafana can actually read, since Airflow's metadata DB is SQLite. The check_sla task works whether or not a triggerer is running, so the SLA evidence never depends on one process being up", None),
    ("ROW", "Deliberate breach", "One scripted SLA breach during the rehearsal (a deliberately tight freshness threshold on one source) so the SLA panel shows a real miss", None),
    ("BLANK", None, None, None),
    ("H2", "5. New meta tables (Grafana cannot read Airflow's SQLite metadata DB)", None, None),
    ("HDR", "Table", "Written by", "Columns"),
    ("ROW", "meta.task_event_log", "on_failure / on_retry / on_success callbacks, every task of every DAG",
     "task_event_id, dag_id, task_id, run_id, try_number, state, started_at, ended_at, duration_sec, pool, mart, period, notes"),
    ("ROW", "meta.dag_run_log", "the finish task of each DAG",
     "dag_run_log_id, dag_id, run_id, state, started_at, ended_at, duration_sec, tasks_total, tasks_succeeded, tasks_failed, tasks_retried, mart, period"),
    ("ROW", "meta.sla_log", "check_sla, and the DeadlineAlert callback",
     "sla_log_id, checked_at, scope ('dag'|'task'|'freshness'), target, threshold_sec, actual_sec, breached, mart, period, notes"),
    ("ROW", "meta.query_log (ALTERed)", "ai_query", "+ variant TEXT ('naive'|'drill_across'|'agg')"),
    ("ROW", "meta.generation_log (reused)", "each generator thread", "mart='ai' plus a thread column: rows emitted, files written, simulated days, wall time, rows/sec"),
    ("BLANK", None, None, None),
    ("H2", "6. The 7 generator threads and their hand-offs (decision D7)", None, None),
    ("HDR", "Thread", "Source and reused function", "Hand-off"),
    ("ROW", "T01 master data", "01 - generate.generate_master() (the SCD2 PresClass flips, exactly as in SDI)", "-> T05: new or changed SKUs enter the sales mix"),
    ("ROW", "T02 manufacturing releases", "02 - ier_generate.generate_manufacturing()", "-> queue 'released batch' -> T03"),
    ("ROW", "T03 shipments", "03 - ier_generate.generate_delivery()", "-> queue 'delivered line' -> T04 ; -> queue 'in-transit shipment' -> T07"),
    ("ROW", "T04 warehouse snapshots", "04 - ier_generate.generate_warehouse() / _step()", "-> queue 'stored lot' -> T07"),
    ("ROW", "T05 pharmacy sales", "05 - generate.generate_sales()", "writes landing/05_*.csv"),
    ("ROW", "T06 hospital demand", "06 - generate.generate_demand()", "writes landing/06_*.csv"),
    ("ROW", "T07 IoT stream", "07 - eet_generate.make_reading() / write_batch()", "writes data/stream_landing/ micro-batches + _DONE_<period>.marker"),
    ("ROW", "Shared clock", "One SimClock: 1 business day = N seconds (config). Threads synchronise on a per-sim-day barrier, so no thread can emit day D+1 before every thread has finished day D", None),
    ("ROW", "No copy-paste", "Two additive refactors only: prepare_state(period, ...) extracted from generate_ier()/generate() so the per-source functions are callable alone, and _write_csv(atomic=True) (temp name then rename) so the watcher never sees a half-written file. sdi_generate and ier_generate keep working byte-identically", None),
    ("ROW", "Why threads, not processes", "Every thread is I/O-bound - CSV writes, psycopg2 round-trips, sleep() on the simulated clock - and all three release the GIL. The CPU-heavy work is DuckDB, which lives in the transform, not the generator", None),
    ("ROW", "Modes", "period = bounded, emits exactly one business month for all 7 sources then writes the end-of-period markers (used for both refreshes). continuous = keeps advancing month after month until a stop flag or max_duration (demonstrated against a SCRATCH folder, so it adds no real data)", None),
    ("ROW", "Determinism", "Seed per (period, thread), so a period regenerates identically and the demo reproduces the rehearsal numbers", None),
    ("ROW", "Dry run", "--dry-run writes to a scratch folder and checks linkage, the 04 identities from M3 and the distributions WITHOUT touching landing or the ODS, so the real refresh months stay unused until the rehearsal", None),
    ("BLANK", None, None, None),
    ("H2", "7. Scenario injection - why the dashboard visibly moves", None, None),
    ("HDR", "Refresh", "Scenarios", "Expected effect"),
    ("ROW", "2026-06 (refresh 1)", "demand_spike on one medicine + shipment_delay on one lane",
     "That medicine's AvgDailyDemand30 jumps, DaysOfCover falls below the reorder point, and it moves to 'Reorder now'; the delayed lane leaves stock in transit, so a second medicine moves to 'Expedite' instead"),
    ("ROW", "2026-07 (refresh 2)", "coldchain_excursion making one lot a quarantine candidate + near_expiry_glut",
     "'Quarantine & investigate' appears for the first time and AvailableForDecision drops below Available; 'Push sales / redistribute' rises as the near-expiry glut outruns demand"),
    ("ROW", "Also every refresh", "bad_rows per file and malformed stream rows, as in every earlier phase", "The validation and data-quality panels move too, proving the rules still reject what they should"),
    ("BLANK", None, None, None),
    ("H2", "8. Single-writer discipline (decision D9)", None, None),
    ("ROW", "duckdb_writer pool", "1 slot. EVERY DuckDB-writing task in sdi, ier, eet and ai carries pool='duckdb_writer'. DuckDB takes one writer at a time, so the four marts queue instead of colliding", None),
    ("ROW", "What takes no slot", "eet_stream_ingest (writes Postgres only) and the three cross-mart sensors (reschedule mode). A sensor holding the single slot while waiting for the transform that needs it would deadlock the whole master run", None),
]


# ---------------------------------------------------------------------------
def write_appendix_sheet(wb, title: str, spec: list, style_src_ws):
    """Create an appended sheet and style it from the template's Star.Schema."""
    ws = wb.create_sheet(title)
    title_style = style_src_ws.cell(1, 1)
    hdr_style = style_src_ws.cell(11, 1)
    body_style = style_src_ws.cell(13, 1)

    widths = [34, 62, 62, 52]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    r = 1
    for row in spec:
        kind = row[0]
        if kind == "BLANK":
            r += 1
            continue
        vals = row[1:]
        if kind == "TITLE":
            ws.cell(r, 1, vals[0])
            style_like(ws.cell(r, 1), title_style)
        elif kind == "H2":
            ws.cell(r, 1, vals[0])
            style_like(ws.cell(r, 1), hdr_style)
        elif kind == "HDR":
            for c, v in enumerate(vals, start=1):
                if v is None:
                    continue
                ws.cell(r, c, v)
                style_like(ws.cell(r, c), hdr_style)
        else:  # ROW
            for c, v in enumerate(vals, start=1):
                if v is None:
                    continue
                cell = ws.cell(r, c, v)
                style_like(cell, body_style)
                cell.alignment = copy(body_style.alignment)
        r += 1

    for row in ws.iter_rows():
        for cell in row:
            al = copy(cell.alignment)
            al.wrap_text = True
            al.vertical = "top"
            cell.alignment = al
    return ws


def main() -> None:
    DST.parent.mkdir(exist_ok=True)
    shutil.copy(SRC, DST)
    wb = load_workbook(DST)

    # ----- ReadMe: inherited untouched (the same instructions) -----

    # ----- Business.Req.XRay -----
    ws = wb["Business.Req.XRay"]
    for (r, c), v in BRQ.items():
        put(ws, r, c, v)

    # ----- OLTP.XRay -----
    ws = wb["OLTP.XRay"]
    put(ws, 2, 3, "All-Integrated (AI) Enterprise Fact Constellation - Phase 4 BONUS: "
                  "unify SDI (01/05/06), IER (02/03/04) and EET (03/04/07) through their "
                  "conformed dimensions, to SOLVE THE INVENTORY MANAGEMENT PROBLEM "
                  "(stockout, overstock, expiry waste, cold-chain breach)")
    put(ws, 3, 3, (
        "ALL SEVEN sources, on ONE common calendar: 01_master_data, 02_manufacturing_data, "
        "03_manufacturer_delivery_data, 04_warehouse_data, 05_pharmacy_sales_data, "
        "06_hospital_demand_data, 07_iot_streaming_data. No new source file is added. "
        "What IS added: one new conformed dimension (DimMedicineDurable), three degenerate "
        "columns recovered on sdi.FactPharmacySales, a WarehouseKey on eet.FactExcursion and "
        "on eet.DimZone, three integrated facts and one recall bridge. "
        "Conformance audit: DimDate / DimMedicine / DimLocation identical across sdi, ier and "
        "eet; DimWarehouse / DimBatch / DimCarrier / DimPlant identical across ier and eet - "
        "0 key mismatches in all 10 comparisons."
    ))
    clear_sheet_body(ws, start_row=5)
    r = 5
    for sno, tbl, dim, attr, fact, comment in OLTP_ROWS:
        if sno is not None:
            put(ws, r, 1, sno)
        if tbl is not None:
            put(ws, r, 2, tbl)
        if dim is not None:
            put(ws, r, 3, dim)
        if attr is not None:
            put(ws, r, 4, attr)
        if fact is not None:
            put(ws, r, 5, fact)
        if comment is not None:
            put(ws, r, 6, comment)
        r += 1

    # ----- Transform.OLTP -----
    ws = wb["Transform.OLTP"]
    clear_sheet_body(ws, start_row=3)
    r = 3
    for sno, attr, dim, dtype, action, _, comment in TRANSFORM_ROWS:
        put(ws, r, 1, sno)
        put(ws, r, 2, attr)
        put(ws, r, 3, dim)
        put(ws, r, 4, dtype)
        put(ws, r, 5, action)
        put(ws, r, 7, comment)
        r += 1

    # ----- Dim.Tables -----
    ws = wb["Dim.Tables"]
    clear_sheet_body(ws, start_row=2)
    r = 2
    for title, rows in DIM_SECTIONS:
        put(ws, r, 1, title)
        r += 1
        for label, value in rows:
            put(ws, r, 1, label)
            put(ws, r, 2, value)
            r += 1
        r += 1

    # ----- Fact.Table -----
    ws = wb["Fact.Table"]
    clear_sheet_body(ws, start_row=2)
    r = 2
    for title, rows in FACT_SECTIONS:
        put(ws, r, 1, "Fact Table Name")
        put(ws, r, 2, title)
        r += 1
        for label, value in rows:
            put(ws, r, 1, label)
            put(ws, r, 2, value)
            r += 1
        r += 1

    # ----- Star.Schema -----
    star_ws = wb["Star.Schema"]
    clear_sheet_body(star_ws, start_row=1)
    for (r, c), v in star_schema_cells().items():
        put(star_ws, r, c, v)

    # ----- appended sheets (Phase 1 items 5 and 6) -----
    for name in ("Query.Layer", "Orchestration"):
        if name in wb.sheetnames:
            del wb[name]
    write_appendix_sheet(wb, "Query.Layer", QUERY_LAYER, star_ws)
    write_appendix_sheet(wb, "Orchestration", ORCHESTRATION, star_ws)

    wb.save(DST)
    print(f"Wrote {DST}")
    print(f"Sheets: {wb.sheetnames}")


if __name__ == "__main__":
    main()
