"""
draw_eet_sketch.py  —  hand-sketch style wireframe of the 4 EET Power BI pages.

Milestone 4 (EET cold chain). Same pen style and layout grammar as
tools/draw_ier_sketch.py (M3): sidebar with nav + filters, 4 cards, one wide
visual, two charts below. The real pages live in bi/powerbi/eet_cold_chain.pbix.

    python tools/draw_eet_sketch.py [out.png]

Pure Pillow. Handwriting font: Ink Free (Windows); falls back to DejaVu Sans.
"""
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "docs" / "eet_dashboard_sketch.png"

HAND = next((p for p in ["C:/Windows/Fonts/Inkfree.ttf",
                         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"] if Path(p).exists()))
random.seed(11)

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


NAV = ["Storage Zones", "In Transit", "Carriers", "Traceability"]


def sidebar(ox, oy, active, filters):
    x0, y0, x1, y1 = ox + 20, oy + 20, ox + 230, oy + PH - 20
    wrect(x0, y0, x1, y1, ORANGE, 4)
    text(x0 + 16, y0 + 16, "EET MART", 34, ORANGE)
    y = y0 + 80
    for i, n in enumerate(NAV):
        if i == active:
            d.rectangle((x0 + 8, y - 2, x1 - 8, y + 26), fill=(246, 200, 175))
        text(x0 + 18, y, n, 20)
        y += 34
    y += 14
    text(x0 + 14, y, "Filters", 20, ORANGE)
    y += 32
    for name, items in filters:
        text(x0 + 14, y, name, 17, ORANGE)
        y += 26
        if items:
            for item in ["Select all"] + items + ["..."]:
                d.rectangle((x0 + 18, y + 5, x0 + 30, y + 17), outline=INK, width=2)
                text(x0 + 38, y, item, 15)
                y += 22
        else:  # period: two date boxes + slider
            for dt in ["1/1/2023", "28/2/2026"]:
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
    tx0, ty0, tx1, ty1 = cx, oy + 192, ox + PW - 30, oy + 410
    wrect(tx0, ty0, tx1, ty1, INK, 4)
    text(tx0 + 14, ty0 + 8, top[0], 22)
    if top[1] is not None:
        axes(tx0 + 50, ty0 + 46, tx1 - 30, ty1 - 34, top[1], top[2])
    top[3](tx0 + 52, ty0 + 50, tx1 - 34, ty1 - 36)
    bw = (tx1 - tx0 - 20)
    lx1 = tx0 + int(bw * 0.6)
    for (bx0, bx1, spec) in ((tx0, lx1, bl), (lx1 + 20, tx1, br)):
        wrect(bx0, oy + 430, bx1, oy + PH - 20)
        text(bx0 + 12, oy + 438, spec[0], 18)
        axes(bx0 + 46, oy + 476, bx1 - 20, oy + PH - 56, spec[1], spec[2])
        spec[3](bx0 + 48, oy + 480, bx1 - 24, oy + PH - 58)


# ---- chart doodles (x0, y0, x1, y1 = plot area) ----------------------------
def heatmap(rows, hot):
    """Matrix: row labels down the left, hour 0..23 across, a few hot cells."""
    def f(x0, y0, x1, y1):
        lx = x0 + 150
        text(x0 - 40, y0 - 22, "rows: " + rows[0], 15, ORANGE)
        text(lx, y0 - 22, "hour of day  0 . . . . . . . . . . . . 23", 15, ORANGE)
        n = len(rows) - 1
        rh = (y1 - y0) / n
        cwid = (x1 - lx) / 24
        for r, lb in enumerate(rows[1:]):
            y = y0 + r * rh
            text(x0 - 40, y + rh * 0.15, lb, 15)
            for c in range(24):
                fill = ORANGE if (r, c) in hot else (DARK if (r, c + 100) in hot else (252, 236, 226))
                hbar(lx + c * cwid + 2, y + 3, cwid - 4, rh - 6, fill)
            wline((x0 - 40, y + rh), (x1, y + rh), (200, 180, 170), 1, 0.6)
    return f


def two_lines(a, b):
    def f(x0, y0, x1, y1):
        n = 36
        wcurve([(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * random.uniform(0.15, 0.6)) for i in range(n + 1)], DARK)
        wcurve([(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * random.uniform(0.5, 0.9)) for i in range(n + 1)], ORANGE)
        legend(x1 - 130, y0 - 42, [(DARK, a), (ORANGE, b)])
    return f


def otif_lines(x0, y0, x1, y1):
    n = 38
    ot = [random.uniform(0.05, 0.3) for _ in range(n + 1)]
    wcurve([(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * v) for i, v in enumerate(ot)], ORANGE)
    wcurve([(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * min(0.95, v + random.choice([0.02, 0.05, 0.1, 0.5])))
            for i, v in enumerate(ot)], DARK)
    legend(x1 - 300, y0 - 40, [(DARK, "OTIF %")]); legend(x1 - 150, y0 - 40, [(ORANGE, "On time %")])


def monitored_vs_breached(x0, y0, x1, y1):
    n = 20
    step = (x1 - x0) / n
    for i in range(n):
        h = (y1 - y0) * random.uniform(0.3, 0.9)
        vbar(x0 + step * i + step * 0.15, y1 - h, step * 0.45, h, DARK)
        if i == n - 1:
            vbar(x0 + step * i + step * 0.62, y1 - 10, step * 0.3, 10, ORANGE)
    legend(x1 - 140, y0 - 6, [(DARK, "Monitored"), (ORANGE, "Breached")])


def stacked_month(x0, y0, x1, y1):
    n = 30
    step = (x1 - x0) / n
    cols = [DARK, ORANGE, PEACH, (150, 90, 70), (215, 205, 200)]
    for i in range(n):
        y = y1
        for c in cols:
            h = (y1 - y0) * random.uniform(0.06, 0.17)
            vbar(x0 + step * i + step * 0.15, y - h, step * 0.7, h, c)
            y -= h
    legend(x1 - 130, y0 - 8, [(DARK, "Delivered"), (ORANGE, "Dispatched"), (PEACH, "Excursion")])


def columns(vals, color=DARK):
    def f(x0, y0, x1, y1):
        step = (x1 - x0) / len(vals)
        for i, v in enumerate(vals):
            h = (y1 - y0) * v
            vbar(x0 + step * i + step * 0.2, y1 - h, step * 0.6, h, color)
    return f


def hbars(labels, vals, color=DARK):
    def f(x0, y0, x1, y1):
        step = (y1 - y0) / len(vals)
        for i, (lb, v) in enumerate(zip(labels, vals)):
            y = y0 + step * i + step * 0.2
            hbar(x0 + 80, y, (x1 - x0 - 90) * v, step * 0.55, color)
            text(x0 + 2, y - 4, lb, 14)
    return f


PERIOD = ("Period", None)
page(0, 0, 0, "Cold-Chain Excursions in Storage",
     ["Zone minutes out", "Readings out", "Zones breached", "Peak deviation C"],
     ("Heatmap: minutes out by zone x hour", None, None,
      heatmap(["zone", "WH001-COLD-01", "WH002-AMB-01", "WH006-AMB-01", "WH004-COLD-02", "..."],
              {(0, 3), (1, 14), (1, 15), (2, 9), (2, 102), (3, 20), (0, 104)})),
     ("Monthly minutes out: cold vs ambient", "Month", "Minutes", two_lines("Cold-chain", "Ambient")),
     ("Minutes out per warehouse", "Minutes", "Warehouse",
      hbars(["WH006", "WH002", "WH001", "WH004"], [0.95, 0.7, 0.5, 0.3])),
     [("Warehouse", ["WH001", "WH002"]), PERIOD])
page(1, 0, 1, "Cold-Chain Excursions In Transit",
     ["Minutes in transit", "Readings out", "Shipments", "Breach rate %"],
     ("Heatmap: minutes out by carrier x hour", None, None,
      heatmap(["carrier", "BlueLine", "Continental", "MedExpress", "NorthStar", "SecureCold"],
              {(0, 0), (0, 14), (2, 1), (2, 7), (2, 14)})),
     ("Shipments monitored vs breached / month", "Month", "Shipments", monitored_vs_breached),
     ("Breach rate by transport mode", "Rate %", "Mode",
      hbars(["Air", "Road", "Reefer"], [0.95, 0.5, 0.45])),
     [("Carrier", ["BlueLine", "MedExpress"]), PERIOD])
page(0, 1, 2, "Carrier OTIF & Freight Cost",
     ["OTIF %", "On-time %", "Cost per pack", "Cost per mile"],
     ("OTIF % and on-time % by month (computed)", "Month", "%", otif_lines),
     ("Freight cost per pack by carrier", "Carrier", "USD / pack", columns([0.9, 0.5, 0.38, 0.35, 0.33])),
     ("OTIF % by carrier", "OTIF %", "Carrier",
      hbars(["Contin.", "BlueLine", "SecureC.", "NorthSt."], [0.86, 0.87, 0.88, 0.92])),
     [("Carrier", ["BlueLine", "MedExpress"]), PERIOD])
page(1, 1, 3, "Batch Traceability: Plant to Zone",
     ["Lots monitored", "Quarantine", "At risk", "Excursions"],
     ("Batch timeline: events / month by stage", "Month", "Events", stacked_month),
     ("Minutes out per batch (worst first)", "Minutes", "Batch",
      hbars(["B23-..064", "B23-..528", "B24-..291"], [0.95, 0.4, 0.38], PEACH)),
     ("Lots by cold-chain status", "Lots", "Status",
      hbars(["Compliant", "Quarant.", "At risk"], [0.95, 0.92, 0.9])),
     [("Cold-chain status", ["Compliant", "At risk"]), ("Batch", ["B23-PLT01-..."])])

OUT.parent.mkdir(parents=True, exist_ok=True)
img.save(OUT)
print(f"wrote {OUT} ({W}x{H})")
