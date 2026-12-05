"""
draw_ier_kpi_tree.py  —  draw the IER stock-status KPI tree as a PNG.

Milestone 3, Phase 2 (IER). Answers "Draw the KPI Tree" in
Milestone-3-Deliverables/Milestone.3.IER.BI.Excel.xlsx. The rules follow
sql/ier/ier_50_aggregates.sql (StockStatus CASE) and config/ier_thresholds.yaml.

    python tools/draw_ier_kpi_tree.py [out.png]

Pure Pillow. Uses Segoe UI on Windows, DejaVu Sans on Linux.
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "docs" / "ier_kpi_tree.png"

FONTS = [("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf"),
         ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
          "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")]
REG, BOLD = next(p for p in FONTS if Path(p[0]).exists())


def font(bold, size):
    return ImageFont.truetype(BOLD if bold else REG, size)


W, H = 2400, 1250
BG = (250, 247, 244)
INK = (40, 28, 24)
MUTED = (120, 100, 92)
LINE = (170, 140, 125)
STYLES = {  # fill, edge, title colour, body colour
    "root": ((60, 40, 34), (60, 40, 34), (255, 255, 255), (234, 219, 211)),
    "kpi": ((200, 100, 59), (200, 100, 59), (255, 255, 255), (255, 240, 232)),
    "thr": ((255, 255, 255), (200, 100, 59), INK, INK),
    "base": ((255, 255, 255), (140, 115, 105), INK, INK),
}

f_title = font(True, 46)
f_sub = font(False, 24)
f_head = font(True, 27)
f_body = font(False, 21)
f_src = font(False, 18)
f_legend = font(False, 20)

img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)


def box(cx, top, w, title, lines, source, style):
    """Draw a node centred on cx; returns (cx, top, bottom)."""
    fill, edge, tcol, bcol = STYLES[style]
    h = 30 + 38 + 30 * len(lines) + (34 if source else 0) + 14
    x0, x1 = cx - w // 2, cx + w // 2
    d.rounded_rectangle((x0, top, x1, top + h), 16, fill=fill, outline=edge, width=3)
    d.text((x0 + 24, top + 22), title, font=f_head, fill=tcol)
    y = top + 68
    for ln in lines:
        if isinstance(ln, tuple):  # (rule, condition) in two aligned columns
            d.text((x0 + 24, y), ln[0], font=f_body, fill=bcol)
            d.text((x0 + 300, y), ln[1], font=f_body, fill=bcol)
        else:
            d.text((x0 + 24, y), ln, font=f_body, fill=bcol)
        y += 30
    if source:
        scol = (200, 180, 170) if style in ("root", "kpi") else MUTED
        d.text((x0 + 24, y + 6), "Source: " + source, font=f_src, fill=scol)
    return cx, top, top + h


def link(parent, child, label=None):
    px, _, pb = parent
    cx, ct, _ = child
    mid = pb + (ct - pb) // 2
    d.line([(px, pb), (px, mid), (cx, mid), (cx, ct)], fill=LINE, width=4)
    d.polygon([(cx - 9, ct - 14), (cx + 9, ct - 14), (cx, ct)], fill=LINE)
    if label:
        tw = d.textlength(label, font=f_src)
        d.rectangle((cx - tw / 2 - 8, mid + 8, cx + tw / 2 + 8, mid + 34), fill=BG)
        d.text((cx - tw / 2, mid + 10), label, font=f_src, fill=MUTED)


d.text((60, 40), "IER KPI tree: stock status per warehouse × medicine", font=f_title, fill=INK)
d.text((60, 102), "How the Stock Health page's status is built from the facts. "
       "Rules checked top to bottom; the first match wins.", font=f_sub, fill=MUTED)

root = box(W // 2, 160, 960, "Stock status (latest snapshot day)", [
    ("1. Stockout", "on-hand packs = 0"),
    ("2. Insufficient history", "fewer than 7 days observed"),
    ("3. No movement", "avg daily depletion ≤ 0 (cover undefined)"),
    ("4. Stockout risk", "days of cover < computed lead time"),
    ("5. Overstock", "days of cover > 90"),
    ("6. Healthy", "everything else"),
], "mart_ier.agg_wh_med_day.StockStatus", "root")

L1 = 560
cover = box(620, L1, 760, "Days of cover", [
    "= On-hand packs / Avg daily depletion (30d)",
    "NULL (not ∞) when depletion ≤ 0 or < 7 days",
], "agg_wh_med_day.DaysOfCover", "kpi")
risk = box(1440, L1, 640, "Stockout-risk threshold", [
    "= median ActualLeadTimeDays",
    "computed each transform, not typed in",
    "(2 days on this data; clamped to 1–60)",
], "stg._ier_thresholds", "thr")
over = box(2040, L1, 520, "Overstock threshold", [
    "= 90 days of cover",
    "one quarter, the planning horizon",
], "config/ier_thresholds.yaml", "thr")
for c in (cover, risk, over):
    link(root, c)

L2 = 900
onhand = box(330, L2, 600, "On-hand packs", [
    "= SUM(ClosingQuantityPacks) over lots",
    "on ONE snapshot date",
    "semi-additive: never summed over dates",
], "FactInventorySnapshot", "base")
depl = box(980, L2, 640, "Avg daily depletion (30d)", [
    "= SUM(Opening − Closing) / 30",
    "over the DENSE warehouse × medicine series",
    "(a stocked-out day counts as 0, not missing)",
    "needs ≥ 7 observed days",
], "FactInventorySnapshot → agg_wh_med_day", "base")
lead = box(1640, L2, 560, "Actual lead time (days)", [
    "= actual delivery − dispatch date",
    "per shipment line",
], "FactShipmentLine (03 delivery data)", "base")
link(cover, onhand)
link(cover, depl)
link(risk, lead)

# legend
ly = H - 66
x = 60
for style, text in [("root", "Status (the dashboard's traffic light)"),
                    ("kpi", "Derived KPI"), ("thr", "Threshold / business rule"),
                    ("base", "Base measure from a fact")]:
    fill, edge, _, _ = STYLES[style]
    d.rounded_rectangle((x, ly, x + 36, ly + 26), 6, fill=fill, outline=edge, width=3)
    d.text((x + 48, ly), text, font=f_legend, fill=INK)
    x += 70 + int(d.textlength(text, font=f_legend)) + 40

OUT.parent.mkdir(parents=True, exist_ok=True)
img.save(OUT)
print(f"wrote {OUT} ({W}x{H})")
