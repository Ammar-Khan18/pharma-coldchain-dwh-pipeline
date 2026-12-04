"""
draw_ier_star.py  —  draw the IER fact-constellation diagram as a PNG.

Milestone 3, Phase 2 (IER). The PNG is embedded in the Star.Schema sheet of
Milestone-3-Deliverables/Milestone.3.IER.DWH.Excel.xlsx and referenced by
docs/ier_design.md.

    python tools/draw_ier_star.py [out.png]

Pure Pillow (no matplotlib / graphviz in the project venv).
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "docs" / "ier_star_schema.png"

W, H = 2560, 1560
BG = (255, 255, 255)
INK = (23, 37, 54)

FACT_FILL = (31, 61, 92)
FACT_TEXT = (255, 255, 255)
CONF_FILL = (214, 240, 214)
CONF_EDGE = (86, 150, 86)
DIM_FILL = (226, 236, 247)
DIM_EDGE = (100, 135, 175)
JUNK_FILL = (250, 236, 214)
JUNK_EDGE = (190, 150, 80)
LINE = (150, 165, 180)
LINE_CONF = (120, 175, 120)

F = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FB = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
f_title = ImageFont.truetype(FB, 44)
f_sub = ImageFont.truetype(F, 24)
f_box = ImageFont.truetype(FB, 22)
f_box_fact = ImageFont.truetype(FB, 20)
f_small = ImageFont.truetype(F, 17)
f_edge = ImageFont.truetype(F, 15)
f_legend = ImageFont.truetype(F, 19)

# ---------------------------------------------------------------- boxes
# name -> (x, y, w, h, kind, header, lines)
BOXES = {}


def box(name, x, y, w, kind, header, lines, sub=""):
    h = 34 + 12 + len(lines) * 21 + (20 if sub else 0)
    BOXES[name] = dict(x=x, y=y, w=w, h=h, kind=kind, header=header, lines=lines, sub=sub)


# --- conformed dimensions (left) -------------------------------------
box("DimDate", 40, 60, 400, "conf", "DimDate  (conformed)",
    ["DateKey (PK, YYYYMMDD)", "FullDate, Day, DayName", "Month, MonthName, Quarter, Year"],
    "10 role-playing roles; extended to 2029")
box("DimMedicine", 40, 300, 400, "conf", "DimMedicine  (conformed, SCD2)",
    ["MedicineKey (PK)", "InternalSKU (NK), MedicineID, GTIN14", "MedName, TherapeuticClass, ...",
     "PresClass*, ProductStatus*  (*SCD2)", "EffectiveFrom / To, IsCurrent"],
    "point-in-time join on the business date")
box("DimLocation", 1680, 700, 840, "conf", "DimLocation  (conformed)",
    ["LocationKey (PK)", "City + State (NK), Country"],
    "18 -> 22 members (4 warehouse cities)")
box("DimPlant", 40, 640, 400, "dim", "DimPlant  (conformed fwd)",
    ["PlantKey (PK)", "PlantID (NK), PlantGLN, PlantName"])
box("DimCarrier", 40, 850, 400, "dim", "DimCarrier  (conformed fwd)",
    ["CarrierKey (PK)", "CarrierID (NK), CarrierName"])
box("DimMfgStatus", 40, 1030, 400, "junk", "DimMfgStatus  (junk)",
    ["MfgStatusKey (PK)", "PlanningRunType, ManufacturingPriority",
     "DemandSignalSource, BatchStatus,", "QualityTestStatus, DeviationFlag,",
     "DeviationCategory, DelayReason"])

# --- facts (middle) ---------------------------------------------------
box("FactManufacturingBatch", 820, 70, 700, "fact", "FactManufacturingBatch   —  TRANSACTION",
    ["GRAIN: one manufacturing order = one batch",
     "FK: OrderDateKey, PlannedCompletionDateKey,",
     "     ActualCompletionDateKey, BatchReleaseDateKey,",
     "     ExpiryDateKey, MedicineKey, PlantKey,",
     "     BatchKey, MfgStatusKey",
     "DD: ManufacturingOrderID (PK), ProductionBatchID",
     "M : Planned/Actual/Rejected/ReleasedQuantityPacks,",
     "     YieldPct~, Setup/Run/DowntimeHours, DelayDays~,",
     "     Labor/Material/Overhead/TotalCostUSD,",
     "     CostPerReleasedPackUSD~, ShelfLifeDays~"],
    "561 rows")
box("FactShipmentLine", 820, 410, 700, "fact", "FactShipmentLine   —  ACCUMULATING SNAPSHOT",
    ["GRAIN: ShipmentID + ShipmentLineNumber",
     "FK: DispatchDateKey, PromisedDeliveryDateKey,",
     "     ActualDeliveryDateKey, StockedDateKey,",
     "     MedicineKey, PlantKey, WarehouseKey,",
     "     CarrierKey, BatchKey, DeliveryStatusKey",
     "DD: ShipmentID, ShipmentLineNumber, SSCC18, SealNumber",
     "M : Shipped/Received/Damaged/ShortQuantityPacks,",
     "     FreightCostUSD, FreightCostPerPackUSD~,",
     "     DistanceMiles, TransitHours~, Promised/Actual",
     "     LeadTimeDays~, DelayDays~, OnTime/InFull/OTIFCount,",
     "     StockedFlag, DaysDispatchToStocked~"],
    "999 rows   —  4 milestones")
box("FactInventoryReceipt", 820, 810, 700, "fact", "FactInventoryReceipt   —  TRANSACTION",
    ["GRAIN: one warehouse lot on its receipt day",
     "FK: ReceiptDateKey, ExpiryDateKey, MedicineKey,",
     "     WarehouseKey, StorageZoneKey, BatchKey",
     "DD: WarehouseLotID (PK), InboundShipmentID + LineNumber",
     "M : Received/Putaway/QuarantineQuantityPacks,",
     "     DockToStockHours~, DaysToExpiryAtReceipt~,",
     "     ValueAtCostUSD"],
    "964 rows  (the receipt-day-only columns)")
box("FactInventorySnapshot", 820, 1080, 700, "fact",
    "FactInventorySnapshot   —  PERIODIC SNAPSHOT (sparse)",
    ["GRAIN: one LOT x SnapshotDate (InventorySnapshotID)",
     "FK: SnapshotDateKey, ExpiryDateKey, MedicineKey,",
     "     WarehouseKey, StorageZoneKey, BatchKey, InventoryStatusKey",
     "DD: InventorySnapshotID (PK), WarehouseLotID,",
     "     InboundShipmentID + LineNumber",
     "M : Opening/Closing/Available/Reserved/Quarantine§,",
     "     Picked/Shipped/TransferIn/Out/Damaged/Expired/",
     "     Adjustment/CycleCountVariance/DepletionPacks,",
     "     DaysToExpiry~, ExpiryBucket~, ValueAtCostUSD§,",
     "     OrderPickingAccuracyPct~, AllocatedBinCapacity~,",
     "     LotsInStockSameWhMed~, FEFOApplicable/ViolationFlag,",
     "     FEFOViolationPacks"],
    "112,184 rows   §semi-additive  ~non-additive")

# --- right-hand dimensions -------------------------------------------
box("DimBatch", 1680, 90, 840, "dim", "DimBatch  (conformed fwd — traceability spine)",
    ["BatchKey (PK)", "ProductionBatchID (NK), ManufacturingOrderID",
     "MedicineID, GTIN14, PlantID",
     "BatchReleaseDate, ExpiryDate, ShelfLifeDays",
     "ReleasedQuantityPacks,", "CostPerReleasedPackUSD   <- value-at-risk basis",
     "BatchStatus, QualityTestStatus"])
box("DimWarehouse", 1680, 430, 840, "dim", "DimWarehouse  (conformed fwd)",
    ["WarehouseKey (PK)", "WarehouseID (NK), WarehouseGLN, WarehouseName",
     "LocationKey  -> DimLocation", "WarehouseTotalCapacityPacks",
     "StorageZoneCount, ColdZoneCount, ColdChainCapableFlag"])
box("DimStorageZone", 1680, 870, 840, "dim", "DimStorageZone  (conformed fwd)",
    ["StorageZoneKey (PK)", "StorageZoneID (NK), WarehouseKey",
     "ZoneType (AMB/COLD), StorageCondition"])
box("DimDeliveryStatus", 1680, 1070, 840, "junk", "DimDeliveryStatus  (junk)",
    ["DeliveryStatusKey (PK)", "ShipmentStatus, TransportMode,",
     "ColdChainRequiredFlag, TemperatureMonitoringRequiredFlag,",
     "TemperatureExcursionFlag, ProofOfDeliveryFlag,",
     "OnTime/InFull/OTIFFlag, DeliveryExceptionReason"])
box("DimInventoryStatus", 1680, 1300, 840, "junk", "DimInventoryStatus  (junk — SOURCE flags)",
    ["InventoryStatusKey (PK)", "InventoryStatus, StockoutFlag, NearExpiryFlag,",
     "FEFOComplianceFlag, CycleCountPerformedFlag,", "WarehouseActivityStatus"])

# ---------------------------------------------------------------- edges
# (dim, fact, label, side)  side: 'L' dim is left of fact, 'R' dim is right
EDGES = [
    ("DimDate", "FactManufacturingBatch", "5 date roles", "L"),
    ("DimDate", "FactShipmentLine", "4 date roles", "L"),
    ("DimDate", "FactInventoryReceipt", "2 roles", "L"),
    ("DimDate", "FactInventorySnapshot", "Snapshot + Expiry", "L"),
    ("DimMedicine", "FactManufacturingBatch", "PIT SCD2", "L"),
    ("DimMedicine", "FactShipmentLine", "PIT SCD2", "L"),
    ("DimMedicine", "FactInventoryReceipt", "PIT SCD2", "L"),
    ("DimMedicine", "FactInventorySnapshot", "PIT SCD2", "L"),
    ("DimLocation", "DimWarehouse", "warehouse location", "V"),
    ("DimPlant", "FactManufacturingBatch", "", "L"),
    ("DimPlant", "FactShipmentLine", "origin", "L"),
    ("DimCarrier", "FactShipmentLine", "", "L"),
    ("DimMfgStatus", "FactManufacturingBatch", "", "L"),
    ("DimBatch", "FactManufacturingBatch", "", "R"),
    ("DimBatch", "FactShipmentLine", "", "R"),
    ("DimBatch", "FactInventoryReceipt", "", "R"),
    ("DimBatch", "FactInventorySnapshot", "cost per pack", "R"),
    ("DimWarehouse", "FactShipmentLine", "destination", "R"),
    ("DimWarehouse", "FactInventoryReceipt", "", "R"),
    ("DimWarehouse", "FactInventorySnapshot", "", "R"),
    ("DimStorageZone", "FactInventoryReceipt", "", "R"),
    ("DimStorageZone", "FactInventorySnapshot", "", "R"),
    ("DimDeliveryStatus", "FactShipmentLine", "", "R"),
    ("DimInventoryStatus", "FactInventorySnapshot", "", "R"),
]


def anchor(b, side):
    if side == "left":
        return (b["x"], b["y"] + b["h"] // 2)
    if side == "right":
        return (b["x"] + b["w"], b["y"] + b["h"] // 2)
    return (b["x"] + b["w"] // 2, b["y"] + b["h"] // 2)


def main():
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    # title
    d.text((40, 8), "Phase 2 — Inventory, Expiry & Replenishment (IER) mart: fact constellation",
           font=f_title, fill=INK)
    d.text((44, 1500),
           "FK = foreign key   DD = degenerate dimension   M = measures   "
           "§ semi-additive (never SUM across SnapshotDate)   ~ non-additive   "
           "PIT = point-in-time SCD2 join",
           font=f_legend, fill=(90, 100, 115))

    # edges first, so boxes sit on top
    for dim, fact, label, side in EDGES:
        a = BOXES[dim]
        b = BOXES[fact]
        if side == "V":
            p1 = (a["x"] + a["w"] // 2, a["y"])
            p2 = (b["x"] + b["w"] // 2, b["y"] + b["h"])
        elif side == "L":
            p1 = anchor(a, "right")
            p2 = anchor(b, "left")
        else:
            p1 = anchor(a, "left")
            p2 = anchor(b, "right")
        col = LINE_CONF if a["kind"] == "conf" else LINE
        d.line([p1, p2], fill=col, width=2)
        # crow's foot: small dot at the fact end
        d.ellipse([p2[0] - 5, p2[1] - 5, p2[0] + 5, p2[1] + 5], fill=col)
        if label:
            t = 0.72 if side == 'L' else 0.28
            mx, my = int(p1[0] + t * (p2[0] - p1[0])), int(p1[1] + t * (p2[1] - p1[1]))
            tw = d.textlength(label, font=f_edge)
            d.rectangle([mx - tw / 2 - 4, my - 11, mx + tw / 2 + 4, my + 10], fill=BG)
            d.text((mx - tw / 2, my - 9), label, font=f_edge, fill=(110, 120, 135))

    # boxes
    for name, b in BOXES.items():
        fill, edge, tcol = {
            "fact": (FACT_FILL, FACT_FILL, FACT_TEXT),
            "conf": (CONF_FILL, CONF_EDGE, INK),
            "dim": (DIM_FILL, DIM_EDGE, INK),
            "junk": (JUNK_FILL, JUNK_EDGE, INK),
        }[b["kind"]]
        x, y, w, h = b["x"], b["y"], b["w"], b["h"]
        d.rounded_rectangle([x, y, x + w, y + h], radius=10, fill=fill, outline=edge, width=2)
        # header band
        hdr = (255, 255, 255) if b["kind"] == "fact" else edge
        d.line([x + 1, y + 34, x + w - 1, y + 34], fill=hdr, width=1)
        d.text((x + 12, y + 8), b["header"], font=(f_box_fact if b["kind"] == "fact" else f_box), fill=tcol)
        yy = y + 42
        for ln in b["lines"]:
            d.text((x + 12, yy), ln, font=f_small, fill=tcol)
            yy += 21
        if b["sub"]:
            d.text((x + 12, yy + 2), b["sub"], font=f_small,
                   fill=(210, 220, 235) if b["kind"] == "fact" else (95, 105, 120))

    # legend
    lx, ly = 60, 1330
    for label, fill, edge in [("Fact table", FACT_FILL, FACT_FILL),
                              ("Conformed dimension (reused from Phase 1)", CONF_FILL, CONF_EDGE),
                              ("New IER dimension (conformed forward to Phase 3)", DIM_FILL, DIM_EDGE),
                              ("Junk dimension", JUNK_FILL, JUNK_EDGE)]:
        d.rectangle([lx, ly, lx + 26, ly + 18], fill=fill, outline=edge, width=2)
        d.text((lx + 36, ly), label, font=f_sub, fill=INK)
        ly += 30

    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(OUT, "PNG")
    print(f"wrote {OUT}  ({OUT.stat().st_size / 1024:.0f} KB, {W}x{H})")


if __name__ == "__main__":
    main()
