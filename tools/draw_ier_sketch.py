"""
draw_ier_sketch.py  —  hand-sketch style wireframe of the 4 IER Power BI pages.

Milestone 3, Phase 2 (IER). Answers the "sketch your dashboard" step in
Milestone-3-Deliverables/Milestone.3.IER.BI.Excel.xlsx, in the same style as the
Milestone 2 SDI sketch (sidebar with nav + filters, 4 cards, one wide trend,
two charts below).

    python tools/draw_ier_sketch.py [out.png]

Pure Pillow. Handwriting font: Ink Free (Windows); falls back to DejaVu Sans.
"""
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "docs" / "ier_dashboard_sketch.png"

HAND = next((p for p in ["C:/Windows/Fonts/Inkfree.ttf",
                         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"] if Path(p).exists()))
random.seed(7)

INK = (74, 38, 26)        # dark brown pen
ORANGE = (214, 106, 50)   # accent pen
DARK = (110, 45, 25)      # second series
PEACH = (240, 190, 160)
PAPER = (255, 255, 255)

PW, PH, GAP = 1120, 640, 60
W, H = 2 * PW + 3 * GAP, 2 * PH + 3 * GAP
img = Image.new("RGB", (W, H), PAPER)
d = ImageDraw.Draw(img)


def F(size):
    return ImageFont.truetype(HAND, size)


def jit(a=1.6):
    return random.uniform(-a, a)


def wline(p, q, color=INK, width=3, wob=1.6):
    """A slightly wobbly hand-drawn line from p to q (with a little overshoot)."""
    (x0, y0), (x1, y1) = p, q
    n = max(2, int(math.hypot(x1 - x0, y1 - y0) / 18))
    pts = [(x0 + (x1 - x0) * i / n + jit(wob), y0 + (y1 - y0) * i / n + jit(wob))
           for i in range(n + 1)]
    d.line(pts, fill=color, width=width, joint="curve")


def wrect(x0, y0, x1, y1, color=INK, width=3):
    o = 4
    wline((x0 - o, y0), (x1 + o, y0), color, width)
    wline((x1, y0 - o), (x1, y1 + o), color, width)
    wline((x1 + o, y1), (x0 - o, y1), color, width)
    wline((x0, y1 + o), (x0, y0 - o), color, width)


def text(x, y, s, size=20, color=INK):
    d.text((x, y), s, font=F(size), fill=color)


def wcurve(pts, color, width=3):
    d.line([(x + jit(0.8), y + jit(0.8)) for x, y in pts], fill=color, width=width, joint="curve")


def hbar(x, y, w, h, color):
    """A filled bar with a slightly uneven edge, like a marker stroke."""
    if w < 2 or h < 2:
        return
    d.polygon([(x + jit(1), y + jit(1)), (x + w + jit(1.5), y + jit(1)),
               (x + w + jit(1.5), y + h + jit(1)), (x + jit(1), y + h + jit(1))], fill=color)


def vbar(x, y, w, h, color):
    hbar(x, y, w, h, color)


def axes(x0, y0, x1, y1, xl, yl):
    wline((x0, y0), (x0, y1), INK, 2)
    wline((x0, y1), (x1, y1), INK, 2)
    text((x0 + x1) // 2 - 30, y1 + 6, xl, 16, ORANGE)
    lbl = Image.new("RGBA", (160, 24), (0, 0, 0, 0))
    ImageDraw.Draw(lbl).text((0, 0), yl, font=F(16), fill=ORANGE)
    lbl = lbl.rotate(90, expand=True)
    img.paste(lbl, (x0 - 30, (y0 + y1) // 2 - 70), lbl)


def legend(x, y, items):
    for i, (c, s) in enumerate(items):
        d.ellipse((x, y + i * 24, x + 13, y + i * 24 + 13), fill=c)
        text(x + 20, y + i * 24 - 5, s, 16)


NAV = ["Stock Health", "Expiry Risk", "FEFO Compliance", "Replenishment"]


def sidebar(ox, oy, active, filters):
    x0, y0, x1, y1 = ox + 20, oy + 20, ox + 230, oy + PH - 20
    wrect(x0, y0, x1, y1, ORANGE, 4)
    text(x0 + 16, y0 + 16, "IER MART", 34, ORANGE)
    y = y0 + 80
    for i, n in enumerate(NAV):
        if i == active:
            d.rectangle((x0 + 8, y - 2, x1 - 8, y + 26), fill=(246, 200, 175))
        text(x0 + 18, y, n, 20)
        y += 34
    y += 14
    text(x0 + 14, y, "Filters", 20, ORANGE)
    y += 32
    for name, kind in filters:
        text(x0 + 14, y, name, 17, ORANGE)
        y += 26
        if kind == "check":
            for item in ["Select all", "Midwest DC" if "Ware" in name else "5-HT3 ...",
                         "New England" if "Ware" in name else "ACE inhib.", "..."]:
                d.rectangle((x0 + 18, y + 5, x0 + 30, y + 17), outline=INK, width=2)
                text(x0 + 38, y, item, 15)
                y += 22
        else:  # period: two date boxes + slider
            for k, dt in enumerate(["1/1/2023", "28/2/2026"]):
                wrect(x0 + 16, y, x0 + 130, y + 26, INK, 2)
                text(x0 + 24, y + 2, dt, 15)
                y += 34
            wline((x0 + 26, y + 10), (x0 + 170, y + 10), ORANGE, 3)
            for cx in (x0 + 26, x0 + 170):
                d.ellipse((cx - 9, y + 1, cx + 9, y + 19), outline=ORANGE, width=3, fill=PAPER)
            y += 30
        y += 10


def page(col, row, idx, title, cards, top, bl, br, filters):
    ox, oy = GAP + col * (PW + GAP), GAP + row * (PH + GAP)
    wrect(ox, oy, ox + PW, oy + PH, INK, 3)
    sidebar(ox, oy, idx, filters)
    cx = ox + 260
    text(cx, oy + 22, title, 34)
    cw = (PW - 260 - 30 - 3 * 18) // 4
    for i, c in enumerate(cards):
        x = cx + i * (cw + 18)
        wrect(x, oy + 80, x + cw, oy + 170)
        text(x + 14, oy + 90, c, 18, ORANGE)
    # top: wide trend
    tx0, ty0, tx1, ty1 = cx, oy + 192, ox + PW - 30, oy + 410
    wrect(tx0, ty0, tx1, ty1, INK, 4)
    text(tx0 + 14, ty0 + 8, top[0], 22)
    axes(tx0 + 50, ty0 + 46, tx1 - 30, ty1 - 34, top[1], top[2])
    top[3](tx0 + 52, ty0 + 50, tx1 - 34, ty1 - 36)
    # bottom row
    bw = (tx1 - tx0 - 20)
    lx1 = tx0 + int(bw * 0.6)
    for (bx0, bx1, spec) in ((tx0, lx1, bl), (lx1 + 20, tx1, br)):
        wrect(bx0, oy + 430, bx1, oy + PH - 20)
        text(bx0 + 12, oy + 438, spec[0], 18)
        axes(bx0 + 46, oy + 476, bx1 - 20, oy + PH - 56, spec[1], spec[2])
        spec[3](bx0 + 48, oy + 480, bx1 - 24, oy + PH - 58)


# ---- chart doodles (x0, y0, x1, y1 = plot area) ----------------------------
def hump(x0, y0, x1, y1):
    pts = [(x0 + (x1 - x0) * t / 60,
            y1 - (y1 - y0) * 0.85 * math.sin(math.pi * min(1, max(0, (t - 3) / 54))) ** 1.3)
           for t in range(61)]
    wcurve(pts, DARK)


def spikes(x0, y0, x1, y1):
    vals = [0] * 28 + [0.55, 0.5, 0.35, 0.1, 0.05, 0, 0.2, 0.7, 1, 0.8, 0.45, 0.15, 0.1]
    pts = [(x0 + (x1 - x0) * i / (len(vals) - 1), y1 - (y1 - y0) * 0.9 * v) for i, v in enumerate(vals)]
    wcurve(pts, DARK)


def two_flat(x0, y0, x1, y1):
    n = 38
    wcurve([(x0 + (x1 - x0) * i / n, y0 + 8 + random.uniform(-2, 2)) for i in range(n + 1)], DARK)
    wcurve([(x0 + (x1 - x0) * i / n, (y0 + y1) / 2 + 20 + random.uniform(-8, 8)) for i in range(n + 1)], ORANGE)
    legend(x1 - 140, y0 + 50, [(DARK, "WMS flag %"), (ORANGE, "Computed %")])


def zigzag(x0, y0, x1, y1):
    n = 38
    base = [random.uniform(0.15, 0.9) for _ in range(n + 1)]
    wcurve([(x0 + (x1 - x0) * i / n, y1 - (y1 - y0) * v) for i, v in enumerate(base)], DARK)
    wcurve([(x0 + (x1 - x0) * i / n, y1 - (y1 - y0) * min(1, v + random.uniform(-0.12, 0.12)))
            for i, v in enumerate(base)], ORANGE)
    legend(x1 - 120, y0 - 4, [(DARK, "Released"), (ORANGE, "Shipped")])


def stacked(n, labels=None):
    def f(x0, y0, x1, y1):
        step = (x1 - x0) / n
        for i in range(n):
            x = x0 + step * i + step * 0.2
            y = y1
            for c in (DARK, ORANGE, PEACH):
                h = (y1 - y0) * random.uniform(0.15, 0.28)
                vbar(x, y - h, step * 0.6, h, c)
                y -= h
            if labels:
                text(x - 4, y1 + 2, labels[i], 13)
    return f


def clustered(n):
    def f(x0, y0, x1, y1):
        step = (x1 - x0) / n
        for i in range(n):
            x = x0 + step * i + step * 0.15
            vbar(x, y0 + 6, step * 0.32, y1 - y0 - 6, DARK)
            vbar(x + step * 0.34, (y0 + y1) / 2, step * 0.32, (y1 - y0) / 2, ORANGE)
    return f


def columns(vals, color=ORANGE):
    def f(x0, y0, x1, y1):
        step = (x1 - x0) / len(vals)
        for i, v in enumerate(vals):
            h = (y1 - y0) * v
            vbar(x0 + step * i + step * 0.2, y1 - h, step * 0.6, h, color)
    return f


def hbars(labels, vals):
    def f(x0, y0, x1, y1):
        step = (y1 - y0) / len(vals)
        for i, (lb, v) in enumerate(zip(labels, vals)):
            y = y0 + step * i + step * 0.2
            hbar(x0 + 70, y, (x1 - x0 - 80) * v, step * 0.55, DARK)
            text(x0 + 2, y - 4, lb, 14)
    return f


WH = ("check",)
page(0, 0, 0, "Stock Health: Stockout vs Overstock",
     ["On-hand packs", "Value at cost", "Stocked-out", "At risk"],
     ("Stockout days per day", "Snapshot date", "Stockout days", hump),
     ("Stock status per warehouse", "Warehouse", "Pairs", stacked(6)),
     ("Pairs by stock status", "Pairs", "Status",
      hbars(["Overstock", "Healthy", "No move", "Stockout"], [0.95, 0.65, 0.4, 0.05])),
     [("Warehouse", "check"), ("Therapeutic class", "check")])
page(1, 0, 1, "Near-Expiry Risk Matrix",
     ["Value <= 90 d", "Packs <= 90 d", "Lots <= 90 d", "Total at cost"],
     ("Value expiring within 90 days", "Snapshot date", "Value (USD)", spikes),
     ("Action list: <= 90 days by medicine", "Medicine", "Value at risk", columns([0.9, 0.6, 0.15])),
     ("Packs by expiry bucket", "Bucket", "Packs", columns([0.03, 0.03, 0.03, 0.95], DARK)),
     [("Warehouse", "check"), ("Therapeutic class", "check")])
page(0, 1, 2, "FEFO Compliance per Warehouse",
     ["WMS flag %", "Computed %", "Gap (pp)", "Lot-days w/ choice"],
     ("FEFO by month: WMS flag vs computed", "Month", "Compliance %", two_flat),
     ("FEFO by warehouse", "Warehouse", "%", clustered(6)),
     ("Packs shipped out of FEFO order", "Violation packs", "Warehouse",
      hbars(["New Eng.", "Midwest", "Southern", "N.East"], [0.85, 0.6, 0.58, 0.55])),
     [("Warehouse", "check"), ("Period", "slider")])
page(1, 1, 3, "Replenishment & Supply Pipeline",
     ["Batches released", "Packs shipped", "On-time %", "Avg lead time"],
     ("Packs released vs shipped per month", "Month", "Packs", zigzag),
     ("Packs shipped per plant, by warehouse", "Plant", "Shipped", stacked(4)),
     ("On-time % by warehouse", "On time %", "Warehouse",
      hbars(["New Eng.", "Southern", "Midwest", "Western"], [0.92, 0.93, 0.94, 0.95])),
     [("Therapeutic class", "check"), ("Period", "slider")])

OUT.parent.mkdir(parents=True, exist_ok=True)
img.save(OUT)
print(f"wrote {OUT} ({W}x{H})")
