"""Build the 4-page IER report (PBIR) into a .pbix whose model already holds the
7 mart_ier views + measures (see ier_model_spec.py).

Usage: python build_ier_report.py <model.pbix> <v5_extracted_dir> <out.pbix>

Every styled element is CLONED from the SDI v5 report (sidebar, nav, header, KPI
card shell, hover button, story panel, as-of panel, chart/table/slicer defaults),
so both business reports look like one product. Only text, positions and data
bindings are changed here."""
import copy, json, sys, zipfile
from pathlib import Path

MODEL, TPL, OUT = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
T = TPL / "Report/definition/pages/page1/visuals"

K, SD, WH = "v_ier_kpi_latest", "v_ier_stock_status_day", "v_ier_warehouse_health"
NE, FM, SM, RS = "v_ier_near_expiry", "v_ier_fefo_month", "v_ier_supply_month", "v_ier_refresh_status"


def L(v): return {"expr": {"Literal": {"Value": v}}}
def S(s): return L("'" + s.replace("'", "''") + "'")
def col(c): return {"solid": {"color": S(c)}}
def mref(entity, prop):
    return {"expr": {"Measure": {"Expression": {"SourceRef": {"Entity": entity}}, "Property": prop}}}


def tpl(name):
    return json.loads((T / name / "visual.json").read_text(encoding="utf-8"))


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


# ---------------------------------------------------------------- pages ------
PAGES = [
    ("page1", "Stock Health", "◈   Stock Health"),
    ("page2", "Expiry Risk", "◷   Expiry Risk"),
    ("page3", "FEFO Compliance", "⇅   FEFO Compliance"),
    ("page4", "Replenishment", "➜   Replenishment"),
]
NAV_Y = [116, 162, 208, 254]
HOVER_COLORS = ["#C8643B", "#3E7D4F", "#1F7A72", "#A8452B"]
LEFT, GAP, KPI_Y, KPI_H = 244, 16, 102, 116
CARD_W = (1020 - 3 * GAP) // 4          # 243

SPEC = {
    "page1": dict(
        title="Stock Health: Stockout vs Overstock",
        subtitle="Latest warehouse snapshot · days of cover vs median replenishment lead time",
        cards=[("ON-HAND PACKS", K, "KPI On Hand Packs", "Hover On Hand"),
               ("VALUE AT COST", K, "KPI Value At Cost", "Hover Value At Cost"),
               ("STOCKED-OUT PAIRS", K, "KPI Stockout Pairs", "Hover Stockout"),
               ("AT RISK (COVER < LEAD TIME)", K, "KPI At Risk Pairs", "Hover At Risk")],
        slicers=[(SD, "warehouse_name", "WAREHOUSE"), (SD, "therapeutic_class", "THERAPEUTIC CLASS")],
        rows_measure=(SD, "Rows Loaded P1"),
        story=("WHY A DENSE AGGREGATE", "Stockouts are missing rows",
               "A lot that runs out simply stops appearing in the warehouse snapshot, so a "
               "stockout cannot be found by filtering the fact. The trend below reads "
               "agg_wh_med_day, which fills every missing warehouse × medicine day with "
               "zero. Status compares days of cover with the median replenishment lead time "
               "(computed from the delivery data) and flags > 90 days as overstock."),
        how="Filter by warehouse or class. Cards show the latest snapshot."),
    "page2": dict(
        title="Near-Expiry Risk Matrix",
        subtitle="30 / 60 / 90-day buckets · value at batch cost (CostPerReleasedPackUSD)",
        cards=[("VALUE EXPIRING ≤ 90 DAYS", NE, "Value At Risk 90d", "Hover Value At Risk"),
               ("PACKS EXPIRING ≤ 90 DAYS", NE, "Packs Near Expiry", "Hover Packs Near Expiry"),
               ("LOTS EXPIRING ≤ 90 DAYS", NE, "Lots Near Expiry", "Hover Lots Near Expiry"),
               ("TOTAL STOCK AT COST", NE, "Value (latest)", "Hover Total Value")],
        slicers=[(NE, "warehouse_name", "WAREHOUSE"), (NE, "therapeutic_class", "THERAPEUTIC CLASS")],
        rows_measure=(NE, "Rows Loaded P2"),
        story=("WRITE-OFF LADDER", "What expires next",
               "Each lot is placed in a bucket by DaysToExpiry on the latest snapshot. Value is "
               "packs × the batch's own cost per released pack (assumption: the other cost "
               "bases in the source give values about 3× higher). Most stock sits in the "
               "> 90 days bucket; the action list below shows only lots expiring within 90 days."),
        how="Cards and bucket chart: latest snapshot. Line: daily trend."),
    "page3": dict(
        title="FEFO Compliance per Warehouse",
        subtitle="What the WMS reports vs what we measure on days with a real choice",
        cards=[("WMS-REPORTED COMPLIANCE %", FM, "FEFO Compliance % (source)", "Hover FEFO Source"),
               ("COMPUTED COMPLIANCE %", FM, "FEFO Compliance % (computed)", "Hover FEFO Computed"),
               ("GAP (PERCENTAGE POINTS)", FM, "FEFO Gap pp", "Hover FEFO Gap"),
               ("LOT-DAYS WITH A CHOICE %", FM, "Applicable Share %", "Hover FEFO Applicable")],
        slicers=[(FM, "warehouse_name", "WAREHOUSE"), (FM, "month_start", "PERIOD")],
        rows_measure=(FM, "Rows Loaded P3"),
        story=("WHY TWO NUMBERS", "Same flag, different denominators",
               "The WMS flag is set on every lot-day, including days when only one lot of a "
               "medicine was in the warehouse and FEFO could not be broken. Our measure only "
               "counts days with 2+ lots, and calls it a violation when a later-expiring lot "
               "shipped while an earlier one still had stock. Neither is “true”: both are "
               "shown with their own denominator."),
        how="Filter by warehouse or year. % are recomputed from counts."),
    "page4": dict(
        title="Replenishment & Supply Pipeline",
        subtitle="Batches released → shipped → received · on-time % and lead time",
        cards=[("BATCHES RELEASED", SM, "Batches Released", "Hover Batches"),
               ("PACKS SHIPPED", SM, "Shipped Packs", "Hover Shipped"),
               ("ON-TIME DELIVERY %", SM, "On Time %", "Hover On Time"),
               ("AVG LEAD TIME (DAYS)", SM, "Avg Lead Time Days", "Hover Lead Time")],
        slicers=[(SM, "therapeutic_class", "THERAPEUTIC CLASS"), (SM, "month_start", "PERIOD")],
        rows_measure=(SM, "Rows Loaded P4"),
        story=("READING THIS PAGE", "Two sides, never joined",
               "A released batch has no destination until a shipment line draws on it, so the "
               "manufacturing side and the delivery side are separate rows (side column). "
               "Slicing by warehouse correctly drops released packs to zero. Lead time is the "
               "line-weighted average of dispatch → actual delivery."),
        how="Filter by class or year. Each refresh adds one month."),
}


def build_page(pid, display, idx):
    sp = SPEC[pid]
    V = {}

    def add(d):
        V[d["name"]] = d

    # --- sidebar -----------------------------------------------------------
    add(place(tpl("sb_bg"), "sb_bg", 0, 0, 220, 720, 0))
    logo = place(tpl("sb_logo"), "sb_logo", 16, 18, 190, 80, 2)
    set_text(logo, [{"textRuns": [run("PHARMA COLD CHAIN", 8, "#B9A59C", True)]},
                    {"textRuns": [run("IER Mart", 22, "#C8643B", font="Georgia")]}])
    add(logo)
    pill = place(tpl("nav_pill"), "nav_pill", 12, NAV_Y[idx], 196, 38, 2)
    add(pill)
    for j, (opid, _, label) in enumerate(PAGES):
        t = place(tpl("nav_txt_page1"), f"nav_txt_{opid}", 12, NAV_Y[j], 196, 38, 4)
        active = j == idx
        set_text(t, [{"textRuns": [run(label, 11, "#FFFFFF" if active else "#B9A59C", bold=active)]}])
        add(t)
        lk = place(tpl("nav_lnk_page2"), f"nav_lnk_{opid}", 12, NAV_Y[j], 196, 38, 6)
        lk["visual"]["visualContainerObjects"]["visualLink"][0]["properties"]["navigationSection"] = S(opid)
        add(lk)

    # --- filters: slicers live in the sidebar, in a panel styled like "DATA LOADED".
    # Category slicers are checkbox lists (Select all / one / several); date slicers
    # are a month-range timeline ("Between" mode: drag the start and end).
    fp = place(tpl("asof_bg"), "filters_bg", 16, 300, 188, 284, 1)
    set_text(fp, [{"textRuns": [run("FILTERS", 8, "#B9A59C", True)]}])
    add(fp)
    for j, (ent, column, label) in enumerate(sp["slicers"]):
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
        if column == "month_start":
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

    # --- data loaded panel (under the filters) ----------------------------------
    a = place(tpl("asof_bg"), "asof_bg", 16, 590, 188, 122, 1)
    set_text(a, [{"textRuns": [run("DATA LOADED", 8, "#B9A59C", True)]}])
    add(a)
    for name, ent, meas, y, h, size in [("asof_val", K, "Snapshot As Of", 604, 38, "10D"),
                                        ("rows_val", *sp["rows_measure"], 634, 38, "8D"),
                                        ("refresh_val", RS, "Last Refresh", 664, 38, "8D")]:
        c = place(tpl("asof_val"), name, 22, y, 176, h, 3)
        c["visual"]["query"]["queryState"]["Values"]["projections"] = [proj(ent, meas, measure=True)]
        c["visual"]["objects"]["labels"][0]["properties"]["fontSize"] = L(size)
        alt(c, meas)
        add(c)

    # --- header (full width now that the slicers moved to the sidebar) ---------
    hdr = place(tpl("hdr_title"), "hdr_title", 238, 8, 1026, 78, 2)
    set_text(hdr, [{"textRuns": [run(sp["title"], 22, "#2B1D18", font="Georgia")]},
                   {"textRuns": [run(sp["subtitle"], 10, "#6B5A53")]}])
    add(hdr)
    add(place(tpl("hdr_rule"), "hdr_rule", 244, 90, 1020, 3, 2))

    # --- KPI cards (label shell + value + hover button) -----------------------
    for i, (label, ent, meas, hover) in enumerate(sp["cards"]):
        x = LEFT + i * (CARD_W + GAP)
        bg = place(tpl("card_kpi_0_bg"), f"card_{pid}_{i}_bg", x, KPI_Y, CARD_W, KPI_H, 1)
        para = bg["visual"]["objects"]["general"][0]["properties"]["paragraphs"][0]
        para["textRuns"][0]["value"] = label
        add(bg)
        v = place(tpl("card_kpi_0_val"), f"card_{pid}_{i}_val", x + 8, KPI_Y + 34, CARD_W - 16, 64, 3, i + 1)
        v["visual"]["query"]["queryState"]["Values"]["projections"] = [proj(ent, meas, measure=True)]
        v["visual"]["objects"]["labels"][0]["properties"]["fontSize"] = L("26D")
        # exact values (683,906 / $1,408,726): the demo compares them with Postgres
        v["visual"]["objects"]["labels"][0]["properties"]["labelDisplayUnits"] = L("1D")
        alt(v, f"{label}: {meas}")
        add(v)
        hb = place(tpl("card_kpi_0_hover"), f"card_{pid}_{i}_hover", x, KPI_Y, CARD_W, KPI_H, 20, 50 + i)
        colr = HOVER_COLORS[i % 4]
        for f in hb["visual"]["objects"]["fill"]:
            f["properties"]["fillColor"] = col(colr)
        hb["visual"]["objects"]["text"][1]["properties"]["text"] = mref(ent, hover)
        add(hb)

    # --- body: two rows -----------------------------------------------------
    story = place(tpl("story"), "story", 924, 232, 340, 250, 2)
    kicker, head, body = sp["story"]
    set_text(story, [{"textRuns": [run(kicker, 9, "#E0A080", True)]},
                     {"textRuns": [run(head, 18, "#FFFFFF", font="Georgia")]},
                     {"textRuns": [run(" ", 6, "#FFFFFF")]},
                     {"textRuns": [run(body, 9, "#EADBD3")]}])
    add(story)
    for d in body_visuals(pid):
        add(d)
    return V


def chart(kind, name, pos, ttl, alt_text, category=None, series=None, ys=(), sort=None):
    d = tpl("combo_rev_margin" if kind in ("lineChart",) else "bar_rev_channel")
    d = place(d, name, *pos)
    d["visual"]["visualType"] = kind
    qs = {}
    if category:
        qs["Category"] = {"projections": [proj(*category, active=True)]}
    if series:
        qs["Series"] = {"projections": [proj(*series)]}
    qs["Y"] = {"projections": [proj(e, m, measure=True, display=disp) for e, m, disp in ys]}
    d["visual"]["query"] = {"queryState": qs}
    if sort:
        e, p, is_measure, direction = sort
        kindk = "Measure" if is_measure else "Column"
        d["visual"]["query"]["sortDefinition"] = {"sort": [{"field": {kindk: {
            "Expression": {"SourceRef": {"Entity": e}}, "Property": p}}, "direction": direction}]}
    else:
        d["visual"]["query"]["sortDefinition"] = {"isDefaultSort": True}
    title(d, ttl)
    alt(d, alt_text)
    return d


def table(name, pos, ttl, alt_text, cols):
    d = place(tpl("tbl_margin_detail"), name, *pos)
    d["visual"]["query"] = {"queryState": {"Values": {"projections": [
        proj(e, p, measure=m, display=disp) for e, p, m, disp in cols]}}}
    title(d, ttl)
    alt(d, alt_text)
    return d


ROW2 = (244, 232, 664, 250, 1, 20)
ROW3L = (244, 498, 664, 206, 1, 21)
ROW3R = (924, 498, 340, 206, 1, 22)


def body_visuals(pid):
    if pid == "page1":
        return [
            chart("lineChart", "line_stockout_days", ROW2, "Stockout days per day (dense warehouse × medicine aggregate)",
                  "Line chart: number of warehouse x medicine pairs with zero stock on each day.",
                  category=(SD, "snapshot_date"), ys=[(SD, "Stockout Days", "Stockout days")]),
            chart("columnChart", "col_wh_status", ROW3L, "Stock status per warehouse (latest day, warehouse × medicine pairs)",
                  "Stacked column chart: warehouse x medicine pairs per warehouse on the latest snapshot, split by stock status.",
                  category=(SD, "warehouse_name"), series=(SD, "stock_status"),
                  ys=[(SD, "Pairs (latest)", "Pairs")]),
            chart("clusteredBarChart", "bar_status", ROW3R, "Pairs by stock status (latest day)",
                  "Bar chart: warehouse x medicine pairs per stock status on the latest snapshot.",
                  category=(SD, "stock_status"), ys=[(SD, "Pairs (latest)", "Pairs")],
                  sort=(SD, "Pairs (latest)", True, "Descending")),
        ]
    if pid == "page2":
        return [
            chart("lineChart", "line_var", ROW2, "Value expiring within 90 days, per snapshot day (USD)",
                  "Line chart: value at cost of stock expiring within 90 days on each snapshot day.",
                  category=(NE, "snapshot_date"), ys=[(NE, "Value At Risk 90d (by day)", "Value at risk")]),
            chart("columnChart", "col_action", ROW3L, "Action list: value expiring within 90 days, by medicine (latest snapshot)",
                  "Stacked column chart: value at cost of lots expiring within 90 days per medicine, split by expiry bucket.",
                  category=(NE, "medicine_name"), series=(NE, "expiry_bucket"),
                  ys=[(NE, "Action Value", "Value at risk")],
                  sort=(NE, "Action Value", True, "Descending")),
            chart("clusteredColumnChart", "col_bucket", ROW3R, "Packs by expiry bucket (latest snapshot)",
                  "Column chart: packs per expiry bucket on the latest snapshot, worst bucket first.",
                  category=(NE, "expiry_bucket"), ys=[(NE, "Packs (latest)", "Packs")],
                  sort=(NE, "expiry_bucket", False, "Ascending")),
        ]
    if pid == "page3":
        return [
            chart("lineChart", "line_fefo", ROW2, "FEFO compliance by month: WMS flag vs computed (%)",
                  "Line chart: monthly FEFO compliance from the WMS flag and from our computed measure.",
                  category=(FM, "month_start"),
                  ys=[(FM, "FEFO Compliance % (source)", "WMS flag %"),
                      (FM, "FEFO Compliance % (computed)", "Computed %")]),
            chart("clusteredColumnChart", "col_fefo_wh", ROW3L, "FEFO compliance by warehouse: WMS flag vs computed (%)",
                  "Column chart: source and computed FEFO compliance percent per warehouse.",
                  category=(FM, "warehouse_name"),
                  ys=[(FM, "FEFO Compliance % (source)", "WMS flag %"),
                      (FM, "FEFO Compliance % (computed)", "Computed %")]),
            chart("clusteredBarChart", "bar_fefo_viol", ROW3R, "Packs shipped out of FEFO order",
                  "Bar chart: packs that left a later-expiring lot while an earlier lot had stock, per warehouse.",
                  category=(FM, "warehouse_name"), ys=[(FM, "FEFO Violation Packs", "Violation packs")],
                  sort=(FM, "FEFO Violation Packs", True, "Descending")),
        ]
    return [
        chart("lineChart", "line_supply", ROW2, "Packs released vs shipped per month",
              "Line chart: packs released by manufacturing and packs shipped to warehouses per month.",
              category=(SM, "month_start"),
              ys=[(SM, "Released Packs", "Released"), (SM, "Shipped Packs", "Shipped")]),
        chart("columnChart", "col_plant", ROW3L, "Packs shipped per plant, by destination warehouse",
              "Stacked column chart: packs shipped from each manufacturing plant, split by destination warehouse.",
              category=(SM, "plant_name"), series=(SM, "warehouse_name"),
              ys=[(SM, "Shipped Packs", "Shipped packs")],
              sort=(SM, "Shipped Packs", True, "Descending")),
        chart("clusteredBarChart", "bar_ontime_wh", ROW3R, "On-time delivery % by destination warehouse",
              "Bar chart: percent of shipment lines delivered on time, per destination warehouse.",
              category=(SM, "warehouse_name"), ys=[(SM, "On Time %", "On time %")],
              sort=(SM, "On Time %", True, "Ascending")),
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
