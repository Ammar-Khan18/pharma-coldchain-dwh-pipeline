"""Build the 4-page EET report (PBIR) into a .pbix whose model already holds the
mart_eet views + measures (see eet_model_spec.py).

Usage: python build_eet_report.py <model.pbix> <v5_extracted_dir> <out.pbix>

Same method as build_ier_report.py: every styled element is CLONED from the SDI
v5 report (sidebar, nav, header, KPI card shell, hover button, as-of panel,
chart/table/matrix/slicer defaults), so the three business reports look like one
product. Only text, positions and data bindings are changed here.

Pages
  1 Storage Zones   heatmap zone x hour of day (minutes out of range)   WBS 5.5.1
  2 In Transit      heatmap carrier x hour of day (minutes out of range) WBS 5.5.1
  3 Carriers        OTIF %, freight cost per pack / per mile            WBS 5.5.2
  4 Traceability    one batch: release -> dispatch -> delivery ->
                    receipt -> excursions, and its cold-chain verdict    WBS 5.4.3
"""
import json, sys, zipfile
from pathlib import Path

MODEL, TPL, OUT = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
HEATMAP_MODE = sys.argv[4] if len(sys.argv) > 4 else "gradient"   # "plain" = no colouring (debug)
PAGES_DIR = TPL / "Report/definition/pages"

K, Z, V, E = "v_eet_kpi_latest", "v_eet_excursion_zone", "v_eet_excursion_vehicle", "v_eet_excursion_episode"
C, LT, J, RS = "v_eet_carrier_line", "v_eet_lot_trace", "v_eet_batch_journey", "v_eet_refresh_status"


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
    ("page1", "Storage Zones", "❄   Storage Zones"),
    ("page2", "In Transit", "➜   In Transit"),
    ("page3", "Carriers", "◈   Carriers"),
    ("page4", "Traceability", "⇅   Traceability"),
]
NAV_Y = [116, 162, 208, 254]
HOVER_COLORS = ["#C8643B", "#3E7D4F", "#1F7A72", "#A8452B"]
LEFT, GAP, KPI_Y, KPI_H = 244, 16, 102, 116
CARD_W = (1020 - 3 * GAP) // 4          # 243
DATE_COLS = {"FullDate", "month_start"}

SPEC = {
    "page1": dict(
        title="Cold-Chain Excursions in Storage Zones",
        subtitle="24 zone loggers · minutes out of the allowed range, by zone and hour of day",
        cards=[("MINUTES OUT OF RANGE", Z, "Zone Minutes Out", "Hover Zone Minutes"),
               ("READINGS OUT OF RANGE", Z, "Zone Readings Out", "Hover Zone Out"),
               ("ZONES WITH A BREACH", Z, "Zones Breached", "Hover Zones Breached"),
               ("PEAK DEVIATION (°C)", Z, "Zone Peak Deviation", "Hover Zone Peak")],
        slicers=[(Z, "warehouse_name", "WAREHOUSE"), (Z, "FullDate", "PERIOD")],
        rows_measure=(Z, "Rows Loaded P1")),
    "page2": dict(
        title="Cold-Chain Excursions In Transit",
        subtitle="One logger per shipment · minutes out of range, by carrier and hour of day",
        cards=[("MINUTES OUT IN TRANSIT", V, "Transit Minutes Out", "Hover Transit Minutes"),
               ("READINGS OUT OF RANGE", V, "Transit Readings Out", "Hover Transit Out"),
               ("SHIPMENTS MONITORED", V, "Shipments Monitored", "Hover Shipments"),
               ("BREACH RATE % OF READINGS", V, "Transit Breach Rate %", "Hover Transit Peak")],
        slicers=[(V, "carrier_name", "CARRIER"), (V, "FullDate", "PERIOD")],
        rows_measure=(V, "Rows Loaded P2")),
    "page3": dict(
        title="Carrier OTIF & Freight Cost",
        subtitle="Computed from dates and quantities (not the source flag) · cost per pack and per mile",
        cards=[("OTIF %", C, "OTIF %", "Hover OTIF"),
               ("ON-TIME %", C, "On Time %", "Hover On Time"),
               ("FREIGHT COST PER PACK", C, "Freight Per Pack", "Hover Per Pack"),
               ("FREIGHT COST PER MILE", C, "Freight Per Mile", "Hover Per Mile")],
        slicers=[(C, "carrier_name", "CARRIER"), (C, "month_start", "PERIOD")],
        rows_measure=(C, "Rows Loaded P3")),
    "page4": dict(
        title="Batch Traceability: Plant to Zone",
        subtitle="Pick a batch · its release, shipment, delivery, put-away and every excursion it saw",
        cards=[("LOTS MONITORED", LT, "Lots Monitored", "Hover Lots"),
               ("QUARANTINE CANDIDATES", LT, "Quarantine Lots", "Hover Quarantine"),
               ("AT RISK", LT, "At Risk Lots", "Hover At Risk"),
               ("EXCURSIONS ON THESE LOTS", LT, "Lot Excursions", "Hover Lot Excursions")],
        slicers=[(LT, "status", "COLD-CHAIN STATUS"), (LT, "ProductionBatchID", "BATCH", "single")],
        rows_measure=(J, "Rows Loaded P4")),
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
                    {"textRuns": [run("EET Mart", 22, "#C8643B", font="Georgia")]}])
    add(logo)
    add(place(tpl("nav_pill"), "nav_pill", 12, NAV_Y[idx], 196, 38, 2))
    for j, (opid, _, label) in enumerate(PAGES):
        t = place(tpl("nav_txt_page1"), f"nav_txt_{opid}", 12, NAV_Y[j], 196, 38, 4)
        active = j == idx
        set_text(t, [{"textRuns": [run(label, 11, "#FFFFFF" if active else "#B9A59C", bold=active)]}])
        add(t)
        lk = place(tpl("nav_lnk_page2"), f"nav_lnk_{opid}", 12, NAV_Y[j], 196, 38, 6)
        lk["visual"]["visualContainerObjects"]["visualLink"][0]["properties"]["navigationSection"] = S(opid)
        add(lk)

    # --- filters in the sidebar: checkbox lists, date ranges as "Between" sliders
    fp = place(tpl("asof_bg"), "filters_bg", 16, 300, 188, 284, 1)
    set_text(fp, [{"textRuns": [run("FILTERS", 8, "#B9A59C", True)]}])
    add(fp)
    for j, sl in enumerate(sp["slicers"]):
        ent, column, label = sl[:3]
        single = len(sl) > 3 and sl[3] == "single"
        s = place(tpl("slc_p1_month"), f"slc_{pid}_{j}", 22, 318 + j * 134, 176, 128, 5, 10 + j)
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
                                              "singleSelect": L("true" if single else "false"),
                                              "selectAllCheckboxEnabled": L("false" if single else "true")}}]
        add(s)

    # --- data loaded panel ---------------------------------------------------
    a = place(tpl("asof_bg"), "asof_bg", 16, 590, 188, 122, 1)
    set_text(a, [{"textRuns": [run("DATA LOADED", 8, "#B9A59C", True)]}])
    add(a)
    for name, ent, meas, y, h, size in [("asof_val", K, "Readings As Of", 604, 38, "10D"),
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
                # inside a FillRule the literals are bare (no "expr" wrapper)
                "min": {"color": {"Literal": {"Value": f"'{low}'"}}},
                "max": {"color": {"Literal": {"Value": f"'{high}'"}}},
                "nullColoringStrategy": {"strategy": {"Literal": {"Value": "'asZero'"}}}}}}}}}}},
            "selector": {"data": [{"dataViewWildcard": {"matchingOption": 1}}], "metadata": f"{e}.{m}"}}],
    }
    if HEATMAP_MODE == "plain":
        d["visual"].pop("objects")
    title(d, ttl)
    alt(d, alt_text)
    return d


ROW2 = (244, 232, 1020, 250, 1, 20)
ROW3L = (244, 498, 664, 206, 1, 21)
ROW3R = (924, 498, 340, 206, 1, 22)


def body_visuals(pid):
    if pid == "page1":
        return [
            heatmap("mtx_zone_hour", (244, 232, 700, 472, 1, 20),
                    "Heatmap: minutes out of range by zone and hour of day",
                    "Matrix heatmap: minutes out of the allowed temperature range for each storage zone (rows) "
                    "and hour of day 0-23 (columns); darker cells are worse.",
                    rows=(Z, "zone_label"), columns=(Z, "HourOfDay"),
                    value=(Z, "Zone Minutes Out", "Minutes out")),
            chart("clusteredBarChart", "bar_zone_wh", (960, 232, 304, 228, 1, 21),
                  "Minutes out of range per warehouse",
                  "Bar chart: minutes out of range per warehouse, worst first.",
                  category=(Z, "warehouse_name"), ys=[(Z, "Zone Minutes Out", "Minutes out")],
                  sort=(Z, "Zone Minutes Out", True, "Descending")),
            chart("lineChart", "line_zone_month", (960, 476, 304, 228, 1, 22),
                  "Monthly minutes out: cold-chain vs ambient",
                  "Line chart: minutes out of range per month, one line for cold-chain zones and one for "
                  "ambient zones.",
                  category=(Z, "month_start"), series=(Z, "ZoneType"),
                  ys=[(Z, "Zone Minutes Out", "Minutes out")]),
        ]
    if pid == "page2":
        return [
            heatmap("mtx_carrier_hour", ROW2,
                    "Heatmap: minutes out of range in transit by carrier and hour of day",
                    "Matrix heatmap: minutes out of the allowed range for each carrier (rows) and hour of "
                    "day 0-23 (columns); darker cells are worse.",
                    rows=(V, "carrier_name"), columns=(V, "HourOfDay"),
                    value=(V, "Transit Minutes Out", "Minutes out")),
            # breaches in transit are rare (none in the 07 baseline), so a daily line is a flat
            # zero with one spike: show monitored vs breached shipments per month instead
            chart("clusteredColumnChart", "col_transit_month", ROW3L,
                  "Shipments monitored vs shipments with a breach, per month",
                  "Column chart: per dispatch month, shipments with a logger and shipments with at least one "
                  "reading out of range.",
                  category=(V, "month_start"),
                  ys=[(V, "Shipments Monitored", "Monitored"), (V, "Shipments Breached", "With a breach")]),
            chart("clusteredBarChart", "bar_mode", ROW3R, "Breach rate % of readings by transport mode",
                  "Bar chart: percent of in-transit readings out of range, per transport mode.",
                  category=(V, "TransportMode"), ys=[(V, "Transit Breach Rate %", "Breach rate %")],
                  sort=(V, "Transit Breach Rate %", True, "Descending")),
        ]
    if pid == "page3":
        return [
            chart("lineChart", "line_otif", ROW2, "OTIF % and on-time % by month (computed)",
                  "Line chart: monthly OTIF percent and on-time percent across carriers.",
                  category=(C, "month_start"),
                  ys=[(C, "OTIF %", "OTIF %"), (C, "On Time %", "On time %")]),
            chart("clusteredColumnChart", "col_cost_carrier", ROW3L, "Freight cost per pack by carrier (USD)",
                  "Column chart: freight cost per shipped pack for each carrier.",
                  category=(C, "carrier_name"), ys=[(C, "Freight Per Pack", "Cost per pack")],
                  sort=(C, "Freight Per Pack", True, "Descending")),
            chart("clusteredBarChart", "bar_otif_carrier", ROW3R, "OTIF % by carrier",
                  "Bar chart: percent of shipment lines on time and in full, per carrier, worst first.",
                  category=(C, "carrier_name"), ys=[(C, "OTIF %", "OTIF %")],
                  sort=(C, "OTIF %", True, "Ascending")),
        ]
    return [
        chart("columnChart", "col_journey_month", ROW2,
              "Batch timeline: events per month by stage (pick a batch in the sidebar)",
              "Stacked column chart: events of the selected batch per month, coloured by stage: released, "
              "dispatched, delivered, received into a zone, and each temperature excursion.",
              category=(J, "event_month"), series=(J, "stage"),
              ys=[(J, "Journey Events", "Events")]),
        chart("barChart", "bar_lot_minutes", ROW3L,
              "Minutes out of range per batch, coloured by status (worst first)",
              "Stacked bar chart: minutes out of the allowed range for each monitored batch, coloured by its "
              "cold-chain status, worst first.",
              category=(LT, "ProductionBatchID"), series=(LT, "status"),
              ys=[(LT, "Lot Minutes Out", "Minutes out")],
              sort=(LT, "Lot Minutes Out", True, "Descending")),
        chart("clusteredBarChart", "bar_lot_status", ROW3R, "Lots by cold-chain status",
              "Bar chart: number of monitored lots per cold-chain status.",
              category=(LT, "status"), ys=[(LT, "Lots Monitored", "Lots")],
              sort=(LT, "Lots Monitored", True, "Descending")),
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
