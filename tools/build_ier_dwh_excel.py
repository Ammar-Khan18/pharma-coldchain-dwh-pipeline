#!/usr/bin/env python3
"""
Build Milestone-3-Deliverables/Milestone.3.IER.DWH.Excel.xlsx.

The Milestone-1 workbook is used as a STYLE TEMPLATE only: it is opened,
every cell style we need is cloned out of it, the sheets are emptied and
re-filled with the Phase-2 (IER) design that lives in tools/ier_model.py.

Milestone-1-Deliverables/ is NEVER written to - we save to a new path.

Run:  ~/ida-project/.venv/bin/python tools/build_ier_dwh_excel.py
"""
import copy
import os
import re
import sys

import openpyxl
from openpyxl.drawing.image import Image as XLImage
from openpyxl.utils import get_column_letter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import ier_model as M  # noqa: E402

TPL = os.path.join(ROOT, "Milestone-1-Deliverables", "Milestone.1.SDI.DWH.Excel.xlsx")
OUTDIR = os.path.join(ROOT, "Milestone-3-Deliverables")
OUT = os.path.join(OUTDIR, "Milestone.3.IER.DWH.Excel.xlsx")
STAR_PNG = os.path.join(ROOT, "docs", "ier_star_schema.png")

wb = openpyxl.load_workbook(TPL)

# ---------------------------------------------------------------- styles
def S(sheet, coord):
    return copy.copy(wb[sheet][coord]._style)


ST = {
    "title":       S("Dim.Tables", "A1"),
    "banner":      S("Dim.Tables", "A67"),
    "dimname":     S("Dim.Tables", "A2"),
    "label":       S("Dim.Tables", "A3"),
    "labelval":    S("Dim.Tables", "B3"),
    "dhdr":        S("Dim.Tables", "A6"),
    "dbody":       S("Dim.Tables", "A7"),
    "dbodyc":      S("Dim.Tables", "C7"),
    "dbodyg":      S("Dim.Tables", "G7"),
    "bq_title":    S("Business.Req.XRay", "A1"),
    "bq_members":  S("Business.Req.XRay", "G1"),
    "bq_label":    S("Business.Req.XRay", "A2"),
    "bq_val":      S("Business.Req.XRay", "C2"),
    "ox_title":    S("OLTP.XRay", "A1"),
    "ox_label":    S("OLTP.XRay", "A2"),
    "ox_val":      S("OLTP.XRay", "C2"),
    "ox_hdr":      S("OLTP.XRay", "A4"),
    "ox_body":     S("OLTP.XRay", "A5"),
    "ox_bodyf":    S("OLTP.XRay", "F5"),
    "tr_title":    S("Transform.OLTP", "A1"),
    "tr_banner":   S("Transform.OLTP", "A47"),
    "tr_hdr":      S("Transform.OLTP", "A2"),
    "tr_body":     S("Transform.OLTP", "A3"),
    "tr_bodyg":    S("Transform.OLTP", "G3"),
    "ft_title":    S("Fact.Table", "A1"),
    "ft_banner":   S("Fact.Table", "A27"),
    "ft_label":    S("Fact.Table", "A2"),
    "ft_val":      S("Fact.Table", "B2"),
    "ft_hdr":      S("Fact.Table", "A8"),
    "ft_body":     S("Fact.Table", "A9"),
    "ft_bodyh":    S("Fact.Table", "H9"),
    "ss_title":    S("Star.Schema", "A1"),
    "ss_sub":      S("Star.Schema", "A4"),
    "ss_hdr":      S("Star.Schema", "L5"),
    "ss_body":     S("Star.Schema", "L6"),
    "ss_bodym":    S("Star.Schema", "M6"),
}


# ---------------------------------------------------------------- helpers
def clear(ws):
    for rng in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(rng))
    if ws.max_row:
        ws.delete_rows(1, ws.max_row + 2)
    for rd in list(ws.row_dimensions):
        ws.row_dimensions[rd].height = None
    ws._images = []
    ws._charts = []


def widths(ws, spec):
    for col, w in spec.items():
        ws.column_dimensions[col].width = w


def put(ws, r, c, val, st, merge_to=None):
    for cc in range(c, (merge_to or c) + 1):
        ws.cell(row=r, column=cc)._style = copy.copy(st)
    ws.cell(row=r, column=c, value=val)
    if merge_to and merge_to > c:
        ws.merge_cells(start_row=r, start_column=c, end_row=r, end_column=merge_to)


def row(ws, r, vals, st, col_styles=None):
    """vals: list of (col_index, value) or a flat list starting at column 1."""
    if vals and not isinstance(vals[0], tuple):
        vals = list(enumerate(vals, start=1))
    for c, v in vals:
        s = (col_styles or {}).get(c, st)
        put(ws, r, c, v, s)


def fit(ws, r, items, base=15.0, per=13.5, cap=400.0):
    """items: (width_in_chars, text). Sets an approximate wrapped row height."""
    lines = 1
    for w, t in items:
        if t is None:
            continue
        n = 0
        for part in str(t).split("\n"):
            chars = max(6, int(w * 1.05))
            n += max(1, -(-len(part) // chars))
        lines = max(lines, n)
    ws.row_dimensions[r].height = min(cap, max(base, per * lines))


W_OX = {"A": 11.3, "B": 45.7, "C": 46.2, "D": 35.3, "E": 44.8, "F": 71.0}
W_TR = {"A": 5.7, "B": 30.0, "C": 24.0, "D": 14.0, "E": 30.0, "F": 30.0, "G": 61.3}
W_DT = {"A": 30.0, "B": 18.0, "C": 12.9, "D": 15.7, "E": 24.0, "F": 16.0, "G": 61.4}
W_FT = {"A": 25.8, "B": 34.0, "C": 13.0, "D": 9.1, "E": 16.0, "F": 13.0, "G": 21.7, "H": 62.0}


# ================================================================ 1. ReadMe
# left exactly as the Milestone-1 template (course instructions + colour key)


# ====================================================== 2. Business.Req.XRay
ws = wb["Business.Req.XRay"]
clear(ws)
widths(ws, {"A": 12.3, "B": 30.3, "C": 40.3, "D": 31.7, "E": 30.0, "F": 16.7, "G": 39.0})
put(ws, 1, 1, "X-Ray of Business Requirements to build the DWH", ST["bq_title"], merge_to=6)
put(ws, 1, 7, M.GROUP_MEMBERS, ST["bq_members"])
fit(ws, 1, [(39, M.GROUP_MEMBERS)], base=30, per=16)
r = 2
for label, answer in M.BUSINESS_XRAY:
    put(ws, r, 1, label, ST["bq_label"], merge_to=2)
    put(ws, r, 3, answer, ST["bq_val"], merge_to=6)
    fit(ws, r, [(42, label), (118, answer)])
    r += 1

# ============================================================ 3. OLTP.XRay
ws = wb["OLTP.XRay"]
clear(ws)
widths(ws, W_OX)
put(ws, 1, 1, "X-Ray of OLTP Tables to identify data for DWH", ST["ox_title"], merge_to=6)
put(ws, 2, 1, "The reason I am building the DWH:", ST["ox_label"], merge_to=2)
put(ws, 2, 3, "Inventory, Expiry & Replenishment Dashboard (Phase 2 data mart)",
    ST["ox_val"], merge_to=6)
put(ws, 3, 1, "List of all OLTP tables which will feed DWH\n"
              "(can be easily identified after Business Xray)", ST["ox_label"], merge_to=2)
put(ws, 3, 3, M.SOURCES + "   +   the CONFORMED DimMedicine / DimDate / DimLocation "
              "already built in Phase 1 (SDI)", ST["ox_val"], merge_to=6)
fit(ws, 3, [(57, "x" * 90), (160, ws.cell(row=3, column=3).value)])
hdr = ["Sno.", "Your selected OLTP Table",
       "This table will become the data source for which DimTable?",
       " Attributes from this OLTP table which will export to the DimTable ",
       "Any facts/KPIs of OLTP Table which you will export to the OLTP table", "Comments"]
row(ws, 4, hdr, ST["ox_hdr"])
fit(ws, 4, [(w, h) for w, h in zip([11, 45, 46, 35, 44, 71], hdr)])
r = 5
for sno, table, blocks in M.OLTP_XRAY:
    first_of_table = True
    for dim_table, attrs, facts in blocks:
        first_of_dim = True
        for attr, comment in attrs:
            put(ws, r, 1, sno if first_of_table else None, ST["ox_body"])
            put(ws, r, 2, table if first_of_table else None, ST["ox_body"])
            put(ws, r, 3, dim_table if first_of_dim else None, ST["ox_body"])
            put(ws, r, 4, attr, ST["ox_body"])
            put(ws, r, 5, None, ST["ox_body"])
            put(ws, r, 6, comment, ST["ox_bodyf"])
            fit(ws, r, [(35, attr), (71, comment)])
            first_of_table = first_of_dim = False
            r += 1
        for fact_attr, comment in facts:
            put(ws, r, 1, sno if first_of_table else None, ST["ox_body"])
            put(ws, r, 2, table if first_of_table else None, ST["ox_body"])
            put(ws, r, 3, dim_table if first_of_dim else None, ST["ox_body"])
            put(ws, r, 4, None, ST["ox_body"])
            put(ws, r, 5, fact_attr, ST["ox_body"])
            put(ws, r, 6, comment, ST["ox_bodyf"])
            fit(ws, r, [(44, fact_attr), (71, comment)])
            first_of_table = first_of_dim = False
            r += 1
    r += 1  # blank spacer between source files

# ======================================================== 4. Transform.OLTP
FK_RE = re.compile(r"FK (Dim\w+)")
ROLE_RE = re.compile(r"\[ROLE: (\w+)\]")


def action_for(table, col, comment, is_fact, dim=None):
    key = "%s.%s" % (table, col)
    if key in M.TRANSFORM_ACTIONS:
        return M.TRANSFORM_ACTIONS[key]
    if col in M.LPAD_COLUMNS:
        return "Keep as TEXT, lpad to %d digits (leading zeros are significant)" % M.LPAD_COLUMNS[col]
    if is_fact:
        if col.endswith("DateKey"):
            role = ROLE_RE.search(comment or "")
            src = role.group(1) if role else col[:-3]
            return "Make from %s as YYYYMMDD; -1 when the date is missing" % src
        if col.endswith("Key"):
            fk = FK_RE.search(comment or "")
            tgt = fk.group(1) if fk else "Dim" + col[:-3]
            return "Lookup the natural key in %s; COALESCE to -1 (Unknown)" % tgt
        return "No change (carried from %s)" % table
    # dimension attribute
    if dim is not None and col == dim.pk.split(" ")[0]:
        return "Auto increment (DuckDB sequence); the -1 Unknown member is seeded first"
    if col.endswith("Key"):
        return "Lookup the natural key in Dim%s" % col[:-3]
    if col.endswith("Flag"):
        return "No change (Y/N as given by the source)"
    return "No change"


ws = wb["Transform.OLTP"]
clear(ws)
widths(ws, W_TR)
put(ws, 1, 1, "Specify Transformation actions of all Attributes to be exported into "
              "Dimension Tables", ST["tr_title"], merge_to=7)
hdr = ["Sno", "Attrb.Name", "DimTable Name", "Data.Type", "Transformation Action", None, "Comments"]
row(ws, 2, hdr, ST["tr_hdr"], {7: ST["tr_hdr"]})
ws.merge_cells("E2:F2")
r, n = 3, 0
for dim in M.DIMS:
    for attr, dtype, scd, hier, comment in dim.columns:
        n += 1
        act = action_for(dim.name, attr, comment, False, dim)
        put(ws, r, 1, n, ST["tr_body"])
        put(ws, r, 2, attr, ST["tr_body"])
        put(ws, r, 3, dim.name, ST["tr_body"])
        put(ws, r, 4, dtype, ST["tr_body"])
        put(ws, r, 5, act, ST["tr_body"], merge_to=6)
        put(ws, r, 7, comment, ST["tr_bodyg"])
        fit(ws, r, [(60, act), (61, comment)])
        r += 1

r += 1
put(ws, r, 1, "Specify Transformation Actions of all Facts to be exported into the Fact Table",
    ST["tr_banner"], merge_to=7)
r += 1
hdr = ["Sno", "Attrb.Name", "FactTable name", "Data.Type", "Transformation Action", None, "Comments"]
row(ws, r, hdr, ST["tr_hdr"], {7: ST["tr_hdr"]})
ws.merge_cells(start_row=r, start_column=5, end_row=r, end_column=6)
r += 1
n = 0
for fact in M.FACTS:
    for name, dtype, fk, mtype, degen, src, comment in fact.columns:
        n += 1
        act = action_for(fact.name, name, comment, True)
        put(ws, r, 1, n, ST["tr_body"])
        put(ws, r, 2, name, ST["tr_body"])
        put(ws, r, 3, fact.name, ST["tr_body"])
        put(ws, r, 4, dtype, ST["tr_body"])
        put(ws, r, 5, act, ST["tr_body"], merge_to=6)
        put(ws, r, 7, comment, ST["tr_bodyg"])
        fit(ws, r, [(60, act), (61, comment)])
        r += 1

r += 1
put(ws, r, 1, "Transform pipeline - one numbered SQL file per step, run by the ier_transform DAG "
              "(the same shape as Phase 1)", ST["tr_banner"], merge_to=7)
r += 1
row(ws, r, ["Sno", "SQL file", "Step", None, "What the step does", None, "Comments"], ST["tr_hdr"])
ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=4)
ws.merge_cells(start_row=r, start_column=5, end_row=r, end_column=6)
r += 1
for i, (fname, step, what) in enumerate(M.TRANSFORM_STEPS, start=1):
    put(ws, r, 1, i, ST["tr_body"])
    put(ws, r, 2, fname, ST["tr_body"])
    put(ws, r, 3, step, ST["tr_body"], merge_to=4)
    put(ws, r, 5, what, ST["tr_body"], merge_to=6)
    put(ws, r, 7, None, ST["tr_bodyg"])
    fit(ws, r, [(60, what)])
    r += 1

r += 1
put(ws, r, 1, "Validation rules applied in ier_10_validate.sql - REJECT quarantines the row to "
              "ods.rejected_rows, WARN loads the row and logs a count to meta.dq_log",
    ST["tr_banner"], merge_to=7)
r += 1
row(ws, r, ["Sno", "Rule", "Source file", "Action", "Rule definition", None, "Comments"], ST["tr_hdr"])
ws.merge_cells(start_row=r, start_column=5, end_row=r, end_column=6)
r += 1
for i, (rule, src, action, text) in enumerate(M.VALIDATION_RULES, start=1):
    put(ws, r, 1, i, ST["tr_body"])
    put(ws, r, 2, rule, ST["tr_body"])
    put(ws, r, 3, {"02": "02_manufacturing_data", "03": "03_manufacturer_delivery_data",
                   "04": "04_warehouse_data"}.get(src, src), ST["tr_body"])
    put(ws, r, 4, action, ST["tr_body"])
    put(ws, r, 5, text, ST["tr_body"], merge_to=6)
    put(ws, r, 7, None, ST["tr_bodyg"])
    fit(ws, r, [(60, text)])
    r += 1

r += 1
put(ws, r, 1, "Data tests run by ier_40_tests.sql after every load - any FAIL stops the DAG",
    ST["tr_banner"], merge_to=7)
r += 1
row(ws, r, ["Sno", "Test name", None, "What it asserts", None, None, "Comments"], ST["tr_hdr"])
ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=3)
ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=6)
r += 1
for i, (tname, what) in enumerate(M.TESTS, start=1):
    put(ws, r, 1, i, ST["tr_body"])
    put(ws, r, 2, tname, ST["tr_body"], merge_to=3)
    put(ws, r, 4, what, ST["tr_body"], merge_to=6)
    put(ws, r, 7, None, ST["tr_bodyg"])
    fit(ws, r, [(54, tname), (74, what)])
    r += 1

# =========================================================== 5. Dim.Tables
ws = wb["Dim.Tables"]
clear(ws)
widths(ws, W_DT)
put(ws, 1, 1, "Fully Specify all attributes of all Dimension Tables", ST["title"], merge_to=7)


def dim_block(ws, r, dim):
    put(ws, r, 1, dim.name, ST["dimname"], merge_to=7)
    fit(ws, r, [(200, dim.name)])
    r += 1
    for label, value in [("Primary/Surrogate Key:", dim.pk),
                         ("Natural Key:", dim.nk),
                         ("Dim Table Type:", dim.dim_type),
                         ("Rows / members:", "%s   |   source: %s" % (dim.members, dim.source)),
                         ("Conformance:", dim.conformance),
                         ("Notes:", dim.note)]:
        put(ws, r, 1, label, ST["label"])
        put(ws, r, 2, value, ST["labelval"], merge_to=7)
        fit(ws, r, [(175, value)])
        r += 1
    row(ws, r, ["Attribute", "Data.Type", "SCD Strategy", None, None, "Hierarchy", "Comments"],
        ST["dhdr"])
    ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=5)
    r += 1
    for attr, dtype, scd, hier, comment in dim.columns:
        put(ws, r, 1, attr, ST["dbody"])
        put(ws, r, 2, dtype, ST["dbody"])
        put(ws, r, 3, scd, ST["dbodyc"], merge_to=5)
        put(ws, r, 6, hier, ST["dbody"])
        put(ws, r, 7, comment, ST["dbodyg"])
        fit(ws, r, [(53, scd), (61, comment)])
        r += 1
    return r + 1


r = 2
JUNK = [d for d in M.DIMS if "Junk" in d.dim_type]
PLAIN = [d for d in M.DIMS if d not in JUNK]
for dim in PLAIN:
    r = dim_block(ws, r, dim)

put(ws, r, 1, "Specify Other Dimension Types: Role-Playing, Outrigger, Junk, Bridge Table, "
              "Snowflaked", ST["banner"], merge_to=7)
r += 1
for dim in JUNK:
    r = dim_block(ws, r, dim)

summary = [
    ("Role-Playing",
     "DimDate plays 10 roles across the IER facts: OrderDate, PlannedCompletionDate, "
     "ActualCompletionDate, BatchReleaseDate, ExpiryDate (manufacturing); DispatchDate, "
     "PromisedDeliveryDate, ActualDeliveryDate, StockedDate (shipment); ReceiptDate and "
     "SnapshotDate (warehouse). Implemented as views over the one physical DimDate, exactly as "
     "in Phase 1."),
    ("Conformed",
     "Reused unchanged from Phase 1: DimDate (range extended to 2029, no key re-mapped), "
     "DimMedicine (SCD2, joined point-in-time), DimLocation (4 new City+State members inserted). "
     "Conformed FORWARD to Phase 3: DimWarehouse, DimStorageZone, DimPlant, DimCarrier, DimBatch, "
     "DimDeliveryStatus."),
    ("Degenerate",
     "ManufacturingOrderID and ProductionBatchID (FactManufacturingBatch); ShipmentID, "
     "ShipmentLineNumber, SSCC18, SealNumber (FactShipmentLine); WarehouseLotID, "
     "InventorySnapshotID, InboundShipmentID + InboundShipmentLineNumber (the inventory facts). "
     "They stay in the fact as operating-system identifiers - there is no DimLot."),
    ("Junk / Bridge",
     "Three junk dimensions collapse 24 low-cardinality flags and codes: DimMfgStatus (8), "
     "DimDeliveryStatus (10) and DimInventoryStatus (6). Only the combinations that actually "
     "occur are stored. No bridge table is needed: every IER relationship is many-to-one."),
    ("Outrigger / Snowflake",
     "DimStorageZone -> DimWarehouse -> DimLocation is a deliberate outrigger chain: zone and "
     "warehouse attributes are kept normalised one level so Phase 3 (sensor readings at zone "
     "level) can reuse them without duplicating the warehouse descriptors."),
]
for label, text in summary:
    put(ws, r, 1, label, ST["label"])
    put(ws, r, 2, text, ST["labelval"], merge_to=7)
    fit(ws, r, [(175, text)])
    r += 1

# =========================================================== 6. Fact.Table
ws = wb["Fact.Table"]
clear(ws)
widths(ws, W_FT)
put(ws, 1, 1, "Fully Specify all attributes of Fact Table", ST["ft_title"], merge_to=8)
r = 2
for i, fact in enumerate(M.FACTS, start=1):
    if i > 1:
        put(ws, r, 1, "Fact Table %d" % i, ST["ft_banner"], merge_to=8)
        r += 1
    for label, value in [("Fact Table Name", fact.name),
                         ("Grain:", fact.grain),
                         ("Type:", fact.fact_type),
                         ("Primary/Surrogate Key", fact.pk),
                         ("Partitioning:", fact.partitioning),
                         ("Indexing:", fact.indexing),
                         ("Source / rows:", "%s   |   %s rows in the baseline load"
                                            % (fact.source, "{:,}".format(fact.rows))),
                         ("Notes:", fact.note)]:
        put(ws, r, 1, label, ST["ft_label"])
        put(ws, r, 2, value, ST["ft_val"], merge_to=8)
        fit(ws, r, [(195, value)])
        r += 1
    row(ws, r, ["S.No", "Name", "Data.Type", "FK (Y/N)", "Measure Type \n(Fully, Semi, Non)",
                "Degenerate (Y/N)", "OLTP Source Table", "Comments"], ST["ft_hdr"])
    fit(ws, r, [(16, "Measure Type (Fully, Semi, Non)")])
    r += 1
    for j, (name, dtype, fk, mtype, degen, src, comment) in enumerate(fact.columns, start=1):
        put(ws, r, 1, j, ST["ft_body"])
        put(ws, r, 2, name, ST["ft_body"])
        put(ws, r, 3, dtype, ST["ft_body"])
        put(ws, r, 4, fk, ST["ft_body"])
        put(ws, r, 5, mtype, ST["ft_body"])
        put(ws, r, 6, degen, ST["ft_body"])
        put(ws, r, 7, {"02": "02_manufacturing_data", "03": "03_manufacturer_delivery_data",
                       "04": "04_warehouse_data"}.get(src, src), ST["ft_body"])
        put(ws, r, 8, comment, ST["ft_bodyh"])
        fit(ws, r, [(62, comment)])
        r += 1
    r += 1

# ========================================================== 7. Star.Schema
ws = wb["Star.Schema"]
clear(ws)
widths(ws, {c: 17.5 for c in "ABCDEFGHIJ"})
widths(ws, {"K": 3.0, "L": 7.3, "M": 60.0, "N": 70.0, "O": 20.0})
put(ws, 1, 1, "Star Schema - Phase 2 (IER) fact constellation", ST["ss_title"], merge_to=15)
put(ws, 4, 1, "Star Schema Image  (docs/ier_star_schema.png)", ST["ss_sub"], merge_to=10)
put(ws, 4, 12, "%d Solvable Dimensional Queries" % len(M.SOLVABLE_QUERIES),
    ST["ss_hdr"], merge_to=15)
row(ws, 5, [(12, "Sno"), (13, "Query (English)"), (14, "Prove it solves the business problem")],
    ST["ss_hdr"])
ws.merge_cells("N5:O5")
r = 6
for i, (q, proof) in enumerate(M.SOLVABLE_QUERIES, start=1):
    put(ws, r, 12, i, ST["ss_body"])
    put(ws, r, 13, q, ST["ss_bodym"])
    put(ws, r, 14, proof, ST["ss_bodym"], merge_to=15)
    fit(ws, r, [(60, q), (90, proof)], per=14.0)
    r += 1

if os.path.exists(STAR_PNG):
    img = XLImage(STAR_PNG)
    img.width, img.height = 1360, 829   # 2560x1560 scaled to fit columns A..J
    ws.add_image(img, "A5")

# ========================================================== 8. Bus.Matrix
if "Bus.Matrix" in wb.sheetnames:
    del wb["Bus.Matrix"]
ws = wb.create_sheet("Bus.Matrix", wb.sheetnames.index("Star.Schema") + 1)
widths(ws, {"A": 26.0, "B": 32.0})
for i, _ in enumerate(M.BUS_DIMS):
    widths(ws, {get_column_letter(3 + i): 17.0})
last = 2 + len(M.BUS_DIMS)
put(ws, 1, 1, "Enterprise Bus Matrix - which business process uses which conformed dimension",
    ST["title"], merge_to=last)
row(ws, 3, ["Business process", "Fact table"] + M.BUS_DIMS, ST["dhdr"])
fit(ws, 3, [(17, d) for d in M.BUS_DIMS], per=13.5)
r = 4
for process, fact, uses in M.BUS_MATRIX:
    put(ws, r, 1, process, ST["dbody"])
    put(ws, r, 2, fact, ST["dbody"])
    for i, d in enumerate(M.BUS_DIMS):
        put(ws, r, 3 + i, uses.get(d, ""), ST["dbody"])
    fit(ws, r, [(17, uses.get(d, "")) for d in M.BUS_DIMS] + [(32, fact)])
    r += 1
r += 1
put(ws, r, 1, "Conformance notes", ST["banner"], merge_to=last)
r += 1
row(ws, r, ["Dimension", "How it is conformed"], ST["dhdr"])
ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=last)
r += 1
for dim, note in M.CONFORMANCE_NOTES:
    put(ws, r, 1, dim, ST["dbody"])
    put(ws, r, 2, note, ST["dbodyg"], merge_to=last)
    fit(ws, r, [(200, note)])
    r += 1

# ========================================================= 9. Query.Layer
if "Query.Layer" in wb.sheetnames:
    del wb["Query.Layer"]
ws = wb.create_sheet("Query.Layer", wb.sheetnames.index("Bus.Matrix") + 1)
widths(ws, {"A": 5.7, "B": 24.0, "C": 34.0, "D": 46.0, "E": 54.0, "F": 46.0, "G": 44.0})
put(ws, 1, 1, "Query layer - aggregate tables, the business question each one answers, and how "
              "the speed-up is measured", ST["title"], merge_to=7)
hdr = ["Sno", "Aggregate table", "Grain", "Business question it answers",
       "How it is built", "Columns", "How the timing is measured"]
row(ws, 2, hdr, ST["dhdr"])
fit(ws, 2, [(w, h) for w, h in zip([6, 24, 34, 46, 54, 46, 44], hdr)])
r = 3
for i, agg in enumerate(M.AGGREGATES, start=1):
    put(ws, r, 1, i, ST["dbody"])
    put(ws, r, 2, agg["name"], ST["dbody"])
    put(ws, r, 3, agg["grain"], ST["dbodyg"])
    put(ws, r, 4, agg["question"], ST["dbodyg"])
    put(ws, r, 5, agg["builds"], ST["dbodyg"])
    put(ws, r, 6, agg["columns"], ST["dbodyg"])
    put(ws, r, 7, agg["timing"], ST["dbodyg"])
    fit(ws, r, [(34, agg["grain"]), (46, agg["question"]), (54, agg["builds"]),
                (46, agg["columns"]), (44, agg["timing"])])
    r += 1
r += 1
put(ws, r, 1, "Parquet partitioning", ST["banner"], merge_to=7)
r += 1
row(ws, r, ["Fact", "Path", "Partition key", "How it is benchmarked"], ST["dhdr"],
    {4: ST["dhdr"]})
ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=7)
r += 1
fact, path, key, bench = M.PARTITIONS
put(ws, r, 1, fact, ST["dbody"])
put(ws, r, 2, path, ST["dbody"])
put(ws, r, 3, key, ST["dbody"])
put(ws, r, 4, bench, ST["dbodyg"], merge_to=7)
fit(ws, r, [(140, bench)])
r += 2
put(ws, r, 1, "Business requirements -> the fact or aggregate that answers each one",
    ST["banner"], merge_to=7)
r += 1
row(ws, r, ["Req", "Business requirement", None, "Answered by", None, "Verdict", None], ST["dhdr"])
ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=3)
ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=5)
ws.merge_cells(start_row=r, start_column=6, end_row=r, end_column=7)
r += 1
for rid, req, answered_by, verdict in M.REQUIREMENTS:
    put(ws, r, 1, rid, ST["dbody"])
    put(ws, r, 2, req, ST["dbodyg"], merge_to=3)
    put(ws, r, 4, answered_by, ST["dbodyg"], merge_to=5)
    put(ws, r, 6, verdict, ST["dbodyg"], merge_to=7)
    fit(ws, r, [(58, req), (100, answered_by), (90, verdict)])
    r += 1
r += 1
put(ws, r, 1, "Timing method: every widget query is run through query/query_runner.py in both a "
              "raw (base-table) and an optimised (aggregate / indexed) variant, 5 repetitions "
              "each, and both timings are written to meta.query_log tagged mart = 'ier'. The "
              "report publishes the measured numbers, including the cases where the optimised "
              "variant is NOT faster.", ST["labelval"], merge_to=7)
fit(ws, r, [(260, ws.cell(row=r, column=1).value)])

# ======================================================== 10. Assumptions
if "Assumptions" in wb.sheetnames:
    del wb["Assumptions"]
ws = wb.create_sheet("Assumptions", wb.sheetnames.index("Query.Layer") + 1)
widths(ws, {"A": 34.0, "B": 110.0})
put(ws, 1, 1, "Design assumptions and open issues", ST["title"], merge_to=2)
row(ws, 2, ["Assumption", "What we assumed, and why"], ST["dhdr"])
r = 3
for title, text in M.ASSUMPTIONS:
    put(ws, r, 1, title, ST["dbody"])
    put(ws, r, 2, text, ST["dbodyg"])
    fit(ws, r, [(34, title), (112, text)])
    r += 1
r += 1
put(ws, r, 1, "Open issues carried into Phase 3 / Phase 4", ST["banner"], merge_to=2)
r += 1
row(ws, r, ["Open issue", "Detail and the decision we are asking for"], ST["dhdr"])
r += 1
for oid, title, text in M.OPEN_ISSUES:
    put(ws, r, 1, "%s  %s" % (oid, title), ST["dbody"])
    put(ws, r, 2, text, ST["dbodyg"])
    fit(ws, r, [(34, "%s  %s" % (oid, title)), (112, text)])
    r += 1

# ---------------------------------------------------------------- save
os.makedirs(OUTDIR, exist_ok=True)
wb.save(OUT)
print("wrote %s" % OUT)
for name in wb.sheetnames:
    s = wb[name]
    print("   %-20s %s" % (name, s.dimensions))
