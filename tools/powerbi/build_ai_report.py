"""Build the 5-page AI report (PBIR), the 360-Degree Inventory Intelligence
report, into a .pbix whose model already holds the mart_ai views + measures
(see ai_model_spec.py).

Usage: python build_ai_report.py <model.pbix> <v5_extracted_dir> <out.pbix>

Same method as build_eet_report.py: every styled element is CLONED from the SDI
v5 report (sidebar, nav, header, KPI card shell, hover button, as-of panel,
chart/table/matrix/slicer defaults), so all four business reports look like one
product. Only text, positions and data bindings are changed here.

Pages (Milestone 5, HANDOFF section 4.6)
  1 360 Overview       one KPI per pillar, ActionFlag mix, the trend across refreshes
  2 Supply & Demand    demand vs supply vs closing stock; cover vs reorder point
  3 Expiry & Velocity  near-expiry stock against expected demand; waste risk
  4 Cold-Chain Risk    excursions vs stock, batch lifecycle, recall exposure
  5 Action List        medicine x warehouse: flag, reason, numbers, suggested qty
"""
import json, sys, zipfile
from pathlib import Path

MODEL, TPL, OUT = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
PAGES_DIR = TPL / "Report/definition/pages"

O, A, T = "v_ai_overview_kpi", "v_ai_action_list", "v_ai_action_trend"
SD, X, CC = "v_ai_supply_demand", "v_ai_expiry_risk", "v_ai_coldchain_impact"
BL, R, RS = "v_ai_batch_lifecycle", "v_ai_recall_exposure", "v_ai_refresh_status"


def L(v): return {"expr": {"Literal": {"Value": v}}}
def S(s): return L("'" + s.replace("'", "''") + "'")
def col(c): return {"solid": {"color": S(c)}}
def mfield(entity, prop):
    return {"Measure": {"Expression": {"SourceRef": {"Entity": entity}}, "Property": prop}}
def mref(entity, prop): return {"expr": mfield(entity, prop)}


def tpl(name, page="page1"):
    return json.loads((PAGES_DIR / page / "visuals" / name / "visual.json").read_text(encoding="utf-8"))


def proj(entity, prop, measure=False, display=None, active=False):
    kind = "Measure" if measure else "Column"
    p = {"field": {kind: {"Expression": {"SourceRef": {"Entity": entity}}, "Property": prop}},
         "queryRef": f"{entity}.{prop}", "nativeQueryRef": prop}
    if display:
        p["displayName"] = display
    if active:
        p["active"] = True
    return p


def place(d, name, x, y, w, h, z=None, tab=0):
    d["name"] = name
    d["position"] = {"x": x, "y": y, "z": d["position"].get("z", 1) if z is None else z,
                     "height": h, "width": w, "tabOrder": tab}
    return d


def set_text(d, paragraphs):
    d["visual"]["objects"]["general"][0]["properties"]["paragraphs"] = paragraphs


def run(text, size, color, bold=False, font=None):
    st = {"fontSize": f"{size}pt", "color": color}
    if bold:
        st["fontWeight"] = "bold"
    if font:
        st["fontFamily"] = font
    return {"value": text, "textStyle": st}


def alt(d, text):
    d["visual"].setdefault("visualContainerObjects", {})["general"] = [
        {"properties": {"altText": S(text)}}]


def title(d, text):
    d["visual"].setdefault("visualContainerObjects", {})["title"] = [
        {"properties": {"show": L("true"), "text": S(text)}}]


def sort_def(d, sort):
    if sort:
        e, p, is_measure, direction = sort
        kindk = "Measure" if is_measure else "Column"
        d["visual"]["query"]["sortDefinition"] = {"sort": [{"field": {kindk: {
            "Expression": {"SourceRef": {"Entity": e}}, "Property": p}}, "direction": direction}]}
    else:
        d["visual"]["query"]["sortDefinition"] = {"isDefaultSort": True}


# ---------------------------------------------------------------- pages ------
PAGES = [
    ("page1", "360 Overview", "◎   360 Overview"),
    ("page2", "Supply & Demand", "⇄   Supply & Demand"),
    ("page3", "Expiry & Velocity", "⌛   Expiry & Velocity"),
    ("page4", "Cold-Chain Risk", "❄   Cold-Chain Risk"),
    ("page5", "Action List", "✓   Action List"),
]
NAV_Y = [110, 150, 190, 230, 270]
NAV_H = 36
HOVER_COLORS = ["#C8643B", "#3E7D4F", "#1F7A72", "#A8452B"]
LEFT, GAP, KPI_Y, KPI_H = 244, 16, 102, 116
CARD_W = (1020 - 3 * GAP) // 4          # 243
DATE_COLS = {"FullDate", "month_start"}

SPEC = {
    "page1": dict(
        title="360-Degree Inventory Intelligence",
        subtitle="Sales, inventory, supply and cold chain on one grain: medicine x warehouse x day",
        cards=[("PAIRS AT STOCKOUT", O, "KPI Stockout Pairs", "Hover Stockout"),
               ("OVERSTOCK VALUE", O, "KPI Overstock Value", "Hover Overstock"),
               ("EXPIRY VALUE AT RISK (90 D)", O, "KPI Expiry Value At Risk", "Hover Expiry"),
               ("STOCK IN UNMONITORED ZONES", O, "KPI Unmonitored Zone Value", "Hover Unmonitored")],
        slicers=[(T, "FullDate", "PERIOD"), (A, "warehouse_label", "WAREHOUSE")],
        rows_measure=(T, "Rows Loaded P1")),
    "page2": dict(
        title="Supply vs Demand vs Stock",
        subtitle="Demand = pharmacy sales + hospital consumption · supply = receipts · national totals per month",
        cards=[("DEMAND (PACKS)", SD, "Demand Packs", "Hover Demand"),
               ("RECEIVED (PACKS)", SD, "Received Packs", "Hover Received"),
               ("CLOSING STOCK, LATEST MONTH", SD, "Closing Stock (latest month)", "Hover Closing"),
               ("SUPPLY / DEMAND RATIO", SD, "Supply Demand Ratio", "Hover Ratio")],
        slicers=[(SD, "MedName", "MEDICINE"), (SD, "month_start", "PERIOD")],
        rows_measure=(SD, "Rows Loaded P2")),
    "page3": dict(
        title="Expiry Waste vs Sales Velocity",
        subtitle="Near-expiry stock against the demand expected before it expires · as of the latest day",
        cards=[("PACKS EXPIRING IN 90 DAYS", X, "Near Expiry 90 Packs", "Hover Near Expiry"),
               ("VALUE EXPIRING IN 90 DAYS", X, "Near Expiry 90 Value", "Hover Expiry Value"),
               ("PACKS AT RISK OF WASTE", X, "Waste Risk Packs", "Hover Waste"),
               ("FEFO COMPLIANCE %", X, "FEFO Compliance %", "Hover FEFO")],
        slicers=[(X, "WarehouseName", "WAREHOUSE"), (X, "TherapeuticClass", "THERAPEUTIC CLASS")],
        rows_measure=(X, "Rows Loaded P3")),
    "page4": dict(
        title="Cold-Chain Risk Impact on Inventory",
        subtitle="Excursions vs the stock they touched · hospitals appear as warehouse-level exposure only "
                 "(hospital demand carries no lot)",
        cards=[("EXCURSIONS", CC, "Excursion Count", "Hover Excursions"),
               ("MINUTES OUT OF RANGE", CC, "Minutes Out Of Range", "Hover Minutes"),
               ("PACKS SOLD FROM EXPOSED BATCHES", R, "Exposed Packs", "Hover Exposed"),
               ("PHARMACIES AFFECTED", R, "Pharmacies Affected", "Hover Pharmacies")],
        slicers=[(CC, "WarehouseName", "WAREHOUSE"), (CC, "month_start", "PERIOD")],
        rows_measure=(CC, "Rows Loaded P4")),
    "page5": dict(
        title="Action List",
        subtitle="One row per medicine x warehouse on the latest day · the flag, why, and what to order",
        cards=[("PAIRS NEEDING ACTION", A, "Action Required Pairs", "Hover Action Pairs"),
               ("REORDER NOW", A, "Reorder Now Pairs", "Hover Reorder"),
               ("SUGGESTED REORDER (PACKS)", A, "Suggested Reorder Packs", "Hover Suggested"),
               ("VALUE BEHIND THE ACTIONS", A, "Action Value", "Hover Action Value")],
        slicers=[(A, "ActionFlag", "ACTION"), (A, "warehouse_label", "WAREHOUSE")],
        rows_measure=(A, "Rows Loaded P5")),
}


def build_page(pid, display, idx):
    sp = SPEC[pid]
    out = {}

    def add(d):
        out[d["name"]] = d

    # --- sidebar -----------------------------------------------------------
    add(place(tpl("sb_bg"), "sb_bg", 0, 0, 220, 720, 0))
    logo = place(tpl("sb_logo"), "sb_logo", 16, 18, 190, 80, 2)
    set_text(logo, [{"textRuns": [run("PHARMA COLD CHAIN", 8, "#B9A59C", True)]},
                    {"textRuns": [run("AI 360", 22, "#C8643B", font="Georgia")]}])
    add(logo)
    add(place(tpl("nav_pill"), "nav_pill", 12, NAV_Y[idx], 196, NAV_H, 2))
    for j, (opid, _, label) in enumerate(PAGES):
        t = place(tpl("nav_txt_page1"), f"nav_txt_{opid}", 12, NAV_Y[j], 196, NAV_H, 4)
        active = j == idx
        set_text(t, [{"textRuns": [run(label, 11, "#FFFFFF" if active else "#B9A59C", bold=active)]}])
        add(t)
        lk = place(tpl("nav_lnk_page2"), f"nav_lnk_{opid}", 12, NAV_Y[j], 196, NAV_H, 6)
        lk["visual"]["visualContainerObjects"]["visualLink"][0]["properties"]["navigationSection"] = S(opid)
        add(lk)

    # --- filters in the sidebar ------------------------------------------------
    fp = place(tpl("asof_bg"), "filters_bg", 16, 318, 188, 266, 1)
    set_text(fp, [{"textRuns": [run("FILTERS", 8, "#B9A59C", True)]}])
    add(fp)
    for j, sl in enumerate(sp["slicers"]):
        ent, column, label = sl[:3]
        s = place(tpl("slc_p1_month"), f"slc_{pid}_{j}", 22, 336 + j * 122, 176, 118, 5, 10 + j)
        s["visual"]["query"]["queryState"]["Values"]["projections"] = [proj(ent, column, active=True)]
        o = s["visual"]["objects"]
        hp = o["header"][0]["properties"]
        hp["text"] = S(label)
        hp["fontColor"] = col("#B9A59C")
        ip = o["items"][0]["properties"]
        ip["fontColor"] = col("#EADBD3")
        ip.pop("background", None)
        ip["textSize"] = L("9D")
        if column in DATE_COLS:
            o["data"] = [{"properties": {"mode": S("Between")}}]
            o["date"] = [{"properties": {"fontColor": col("#EADBD3"), "textSize": L("9D")}}]
            o["slider"] = [{"properties": {"color": col("#C8643B")}}]
            o.pop("selection", None)
        else:
            o["data"] = [{"properties": {"mode": S("Basic")}}]
            o["selection"] = [{"properties": {"strictSingleSelect": L("false"),
                                              "singleSelect": L("false"),
                                              "selectAllCheckboxEnabled": L("true")}}]
        add(s)

    # --- data loaded panel ("Data as of" / rows loaded / last refresh) --------
    a = place(tpl("asof_bg"), "asof_bg", 16, 590, 188, 122, 1)
    set_text(a, [{"textRuns": [run("DATA LOADED", 8, "#B9A59C", True)]}])
    add(a)
    for name, ent, meas, y, h, size in [("asof_val", O, "Data As Of", 604, 38, "10D"),
                                        ("rows_val", *sp["rows_measure"], 634, 38, "8D"),
                                        ("refresh_val", RS, "Last Refresh", 664, 38, "8D")]:
        c = place(tpl("asof_val"), name, 22, y, 176, h, 3)
        c["visual"]["query"]["queryState"]["Values"]["projections"] = [proj(ent, meas, measure=True)]
        c["visual"]["objects"]["labels"][0]["properties"]["fontSize"] = L(size)
        alt(c, meas)
        add(c)

    # --- header ---------------------------------------------------------------
    hdr = place(tpl("hdr_title"), "hdr_title", 238, 8, 1026, 78, 2)
    set_text(hdr, [{"textRuns": [run(sp["title"], 22, "#2B1D18", font="Georgia")]},
                   {"textRuns": [run(sp["subtitle"], 10, "#6B5A53")]}])
    add(hdr)
    add(place(tpl("hdr_rule"), "hdr_rule", 244, 90, 1020, 3, 2))

    # --- KPI cards (label shell + value + hover button) -----------------------
    for i, (label, ent, meas, hover) in enumerate(sp["cards"]):
        x = LEFT + i * (CARD_W + GAP)
        bg = place(tpl("card_kpi_0_bg"), f"card_{pid}_{i}_bg", x, KPI_Y, CARD_W, KPI_H, 1)
        bg["visual"]["objects"]["general"][0]["properties"]["paragraphs"][0]["textRuns"][0]["value"] = label
        add(bg)
        v = place(tpl("card_kpi_0_val"), f"card_{pid}_{i}_val", x + 8, KPI_Y + 34, CARD_W - 16, 64, 3, i + 1)
        v["visual"]["query"]["queryState"]["Values"]["projections"] = [proj(ent, meas, measure=True)]
        v["visual"]["objects"]["labels"][0]["properties"]["fontSize"] = L("26D")
        v["visual"]["objects"]["labels"][0]["properties"]["labelDisplayUnits"] = L("1D")
        alt(v, f"{label}: {meas}")
        add(v)
        hb = place(tpl("card_kpi_0_hover"), f"card_{pid}_{i}_hover", x, KPI_Y, CARD_W, KPI_H, 20, 50 + i)
        for f in hb["visual"]["objects"]["fill"]:
            f["properties"]["fillColor"] = col(HOVER_COLORS[i % 4])
        hb["visual"]["objects"]["text"][1]["properties"]["text"] = mref(ent, hover)
        add(hb)

    for d in body_visuals(pid):
        add(d)
    return out


def chart(kind, name, pos, ttl, alt_text, category=None, series=None, ys=(), sort=None):
    d = place(tpl("combo_rev_margin" if kind == "lineChart" else "bar_rev_channel"), name, *pos)
    d["visual"]["visualType"] = kind
    qs = {}
    if category:
        qs["Category"] = {"projections": [proj(*category, active=True)]}
    if series:
        qs["Series"] = {"projections": [proj(*series)]}
    qs["Y"] = {"projections": [proj(e, m, measure=True, display=disp) for e, m, disp in ys]}
    d["visual"]["query"] = {"queryState": qs}
    sort_def(d, sort)
    title(d, ttl)
    alt(d, alt_text)
    return d


def table(name, pos, ttl, alt_text, cols, sort=None):
    d = place(tpl("tbl_margin_detail"), name, *pos)
    d["visual"]["query"] = {"queryState": {"Values": {"projections": [
        proj(e, p, measure=m, display=disp) for e, p, m, disp in cols]}}}
    sort_def(d, sort)
    title(d, ttl)
    alt(d, alt_text)
    return d


def heatmap(name, pos, ttl, alt_text, rows, columns, value, low="#FBF4EF", high="#A8452B"):
    """Matrix rows x columns with a white->rust background gradient on the value."""
    d = place(tpl("mtx_accuracy", "page2"), name, *pos)
    e, m, disp = value
    d["visual"]["query"] = {"queryState": {
        "Rows": {"projections": [proj(*rows, active=True)]},
        "Columns": {"projections": [proj(*columns)]},
        "Values": {"projections": [proj(e, m, measure=True, display=disp)]}},
        "sortDefinition": {"isDefaultSort": True}}
    d["visual"]["objects"] = {
        "values": [{"properties": {"backColor": {"solid": {"color": {"expr": {"FillRule": {
            "Input": mfield(e, m),
            "FillRule": {"linearGradient2": {
                "min": {"color": {"Literal": {"Value": f"'{low}'"}}},
                "max": {"color": {"Literal": {"Value": f"'{high}'"}}},
                "nullColoringStrategy": {"strategy": {"Literal": {"Value": "'asZero'"}}}}}}}}}}},
            "selector": {"data": [{"dataViewWildcard": {"matchingOption": 1}}], "metadata": f"{e}.{m}"}}],
    }
    title(d, ttl)
    alt(d, alt_text)
    return d


ROW2 = (244, 232, 1020, 250, 1, 20)
ROW3L = (244, 498, 664, 206, 1, 21)
ROW3R = (924, 498, 340, 206, 1, 22)
FULL = (244, 232, 1020, 472, 1, 20)


def body_visuals(pid):
    if pid == "page1":
        return [
            chart("lineChart", "line_action_trend", ROW2,
                  "Medicine-warehouse pairs per action flag, day by day (each refresh adds days)",
                  "Line chart: number of medicine-warehouse pairs in each action flag per day; a new "
                  "refresh extends every line to the right.",
                  category=(T, "FullDate"), series=(T, "ActionFlag"), ys=[(T, "Trend Pairs", "Pairs")]),
            chart("clusteredBarChart", "bar_wh_value", ROW3L, "Stock value at cost by warehouse (latest day)",
                  "Bar chart: stock value at cost per warehouse on the latest day, largest first.",
                  category=(A, "warehouse_label"), ys=[(A, "Stock Value", "Stock value")],
                  sort=(A, "Stock Value", True, "Descending")),
            chart("clusteredBarChart", "bar_flag_pairs", ROW3R, "Pairs per action flag (latest day)",
                  "Bar chart: number of medicine-warehouse pairs per action flag on the latest day.",
                  category=(A, "ActionFlag"), ys=[(A, "Pairs", "Pairs")],
                  sort=(A, "Pairs", True, "Descending")),
        ]
    if pid == "page2":
        return [
            chart("lineChart", "line_supply_demand", ROW2,
                  "Demand vs received vs closing stock per month (packs, national)",
                  "Line chart: monthly demand, packs received and closing stock, national totals.",
                  category=(SD, "month_start"),
                  ys=[(SD, "Demand Packs", "Demand"), (SD, "Received Packs", "Received"),
                      (SD, "Closing Stock Packs", "Closing stock")]),
            table("tbl_cover", ROW3L, "Days of cover vs reorder point, soonest projected stockout first",
                  "Table: per medicine and warehouse, available stock, days of cover, reorder point and the "
                  "projected stockout date.",
                  cols=[(A, "warehouse_label", False, "Warehouse"), (A, "MedName", False, "Medicine"),
                        (A, "AvailableForDecision", False, "Available"), (A, "DaysOfCover", False, "Days of cover"),
                        (A, "ReorderPointPacks", False, "Reorder point"),
                        (A, "ProjectedStockoutDate", False, "Projected stockout"),
                        (A, "ActionFlag", False, "Action")],
                  sort=(A, "ProjectedStockoutDate", False, "Ascending")),
            chart("clusteredBarChart", "bar_below_rop", ROW3R, "Pairs below reorder point by warehouse",
                  "Bar chart: medicine-warehouse pairs whose available stock plus inbound is below the "
                  "reorder point, per warehouse.",
                  category=(A, "warehouse_label"), ys=[(A, "Pairs Below Reorder", "Pairs")],
                  sort=(A, "Pairs Below Reorder", True, "Descending")),
        ]
    if pid == "page3":
        return [
            table("tbl_expiry", ROW2, "Near-expiry stock vs expected demand, biggest waste risk first",
                  "Table: per medicine and warehouse, packs expiring within 90 days, demand expected in that "
                  "time, packs at risk of waste, their value and the verdict.",
                  cols=[(X, "MedName", False, "Medicine"), (X, "WarehouseName", False, "Warehouse"),
                        (X, "expiry_bucket", False, "Expires in"),
                        (X, "NearExpiry90Packs", False, "Packs <= 90 d"),
                        (X, "ExpectedDemand90Packs", False, "Expected demand 90 d"),
                        (X, "Waste90RiskPacks", False, "Waste risk packs"),
                        (X, "Waste90RiskValueUSD", False, "Waste risk value"),
                        (X, "waste_verdict", False, "Verdict"), (X, "ActionFlag", False, "Action")],
                  sort=(X, "Waste90RiskValueUSD", False, "Descending")),
            heatmap("mtx_wh_bucket", ROW3L, "On-hand packs by warehouse and time to expiry",
                    "Matrix heatmap: on-hand packs per warehouse (rows) and expiry bucket (columns); darker "
                    "cells hold more stock.",
                    rows=(X, "WarehouseName"), columns=(X, "expiry_bucket"),
                    value=(X, "On Hand Packs", "On hand")),
            chart("clusteredBarChart", "bar_verdict", ROW3R, "On-hand packs by waste verdict",
                  "Bar chart: on-hand packs per waste verdict (will sell, at risk, ...).",
                  category=(X, "waste_verdict"), ys=[(X, "On Hand Packs", "On hand")],
                  sort=(X, "On Hand Packs", True, "Descending")),
        ]
    if pid == "page4":
        return [
            chart("columnChart", "col_exc_month", ROW2, "Excursions per month by warehouse",
                  "Stacked column chart: temperature excursions per month, coloured by warehouse.",
                  category=(CC, "month_start"), series=(CC, "WarehouseName"),
                  ys=[(CC, "Excursion Count", "Excursions")]),
            table("tbl_lifecycle", ROW3L, "Batch lifecycle, most excursions first (click a batch to filter)",
                  "Table: per production batch, its lifecycle stage, days between milestones, shelf life "
                  "left when stocked, excursions and worst severity.",
                  cols=[(BL, "ProductionBatchID", False, "Batch"), (BL, "MedName", False, "Medicine"),
                        (BL, "LifecycleStage", False, "Stage"),
                        (BL, "ReleaseToDispatchDays", False, "Release->dispatch d"),
                        (BL, "DispatchToDeliveryDays", False, "Dispatch->delivery d"),
                        (BL, "DeliveryToStockedDays", False, "Delivery->stocked d"),
                        (BL, "ShelfLifeRemainingAtStockDays", False, "Shelf life left d"),
                        (BL, "ExcursionCount", False, "Excursions"),
                        (BL, "WorstSeverityBand", False, "Worst severity")],
                  sort=(BL, "ExcursionCount", False, "Descending")),
            table("tbl_recall", ROW3R, "Recall exposure: batches sold after an excursion",
                  "Table: per excursion on a batch, the severity, pharmacies that sold it afterwards and "
                  "packs and sales exposed.",
                  cols=[(R, "ProductionBatchID", False, "Batch"), (R, "SeverityBand", False, "Severity"),
                        (R, "PharmaciesAffected", False, "Pharmacies"),
                        (R, "ExposedPacks", False, "Packs"), (R, "ExposedNetSalesUSD", False, "Sales")]),
        ]
    return [
        table("tbl_actions", FULL, "What to do, per medicine and warehouse (most urgent first)",
              "Table: one row per medicine and warehouse with the action flag, the reason, available stock, "
              "days of cover, reorder point, suggested reorder quantity, projected stockout date and value.",
              cols=[(A, "ActionPriority", False, "#"), (A, "ActionFlag", False, "Action"),
                    (A, "warehouse_label", False, "Warehouse"), (A, "MedName", False, "Medicine"),
                    (A, "ActionReason", False, "Why"),
                    (A, "AvailableForDecision", False, "Available"),
                    (A, "DaysOfCover", False, "Days of cover"),
                    (A, "ReorderPointPacks", False, "Reorder point"),
                    (A, "SuggestedReorderPacks", False, "Suggested order"),
                    (A, "ProjectedStockoutDate", False, "Projected stockout"),
                    (A, "ActionValueUSD", False, "Value")],
              sort=(A, "ActionPriority", False, "Ascending")),
    ]


# ------------------------------------------------------------------ write ------
zin = zipfile.ZipFile(MODEL)
PREFIX = "Report/definition/pages/"
out_files = {}
for idx, (pid, display, _) in enumerate(PAGES):
    page = {"$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/1.3.0/schema.json",
            "name": pid, "displayName": display, "displayOption": "FitToPage",
            "height": 720, "width": 1280,
            "objects": {"outspacePane": [{"properties": {"width": L("185L")}}]}}
    out_files[f"{PREFIX}{pid}/page.json"] = page
    for name, d in build_page(pid, display, idx).items():
        out_files[f"{PREFIX}{pid}/visuals/{name}/visual.json"] = d
out_files[PREFIX + "pages.json"] = {
    "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.1.0/schema.json",
    "pageOrder": [p[0] for p in PAGES], "activePageName": "page1"}

with zipfile.ZipFile(OUT, "w") as zout:
    for info in zin.infolist():
        n = info.filename
        if n.startswith(PREFIX) or n == "SecurityBindings":
            continue   # pages are regenerated; SecurityBindings is rebuilt by Desktop on save
        zout.writestr(n, zin.read(n), compress_type=info.compress_type)
    for n, d in out_files.items():
        zout.writestr(n, json.dumps(d, indent=2, ensure_ascii=False).encode("utf-8"),
                      compress_type=zipfile.ZIP_DEFLATED)
print(f"wrote {OUT}: {len(PAGES)} pages, {sum(1 for n in out_files if n.endswith('visual.json'))} visuals")
