#!/usr/bin/env python3
"""
verify_ier_generate.py - prove that generator/ier_generate.py produces data the
IER pipeline will accept.

It generates TWO chained refreshes (2026-01, then 2026-02 on top of it, which is
what the ODS carry-forward will do once ier_ingest exists), then re-checks every
identity and format rule the design relies on - the same assertions that
sql/ier/ier_10_validate.sql and ier_40_tests.sql will make inside the warehouse.

Nothing is written to ~/pipeline/landing and nothing is logged to Postgres: the
files go to a temporary directory.

Run:  ~/ida-project/.venv/bin/python tools/verify_ier_generate.py
Exit code 0 = every check passed.
"""
import collections
import csv
import os
import shutil
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "generator"))
import ier_generate as G  # noqa: E402

SRC = ROOT / "data"
FAILS = []
CHECKS = [0]


def check(name, ok, detail=""):
    CHECKS[0] += 1
    if ok:
        print(f"  PASS  {name}")
    else:
        print(f"  FAIL  {name}   {detail}")
        FAILS.append(name)


def read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def D(s):
    return date.fromisoformat(s)


def main():
    tmp = Path(tempfile.mkdtemp(prefix="ier_verify_"))
    src1 = tmp / "src1"
    src1.mkdir()
    for f in (G.MFG_SRC, G.DELIVERY_SRC, G.WAREHOUSE_SRC):
        shutil.copy(SRC / f, src1 / f)
    land1 = tmp / "land1"
    land2 = tmp / "land2"

    print("refresh 1 -> 2026-01")
    G.generate_ier("2026-01", bad_rows=6, dsn=None, dry_run=False,
                   source_dir=src1, landing_dir=land1)
    # Chain: append refresh 1 to the source copy, exactly as the ODS will hold it.
    src2 = tmp / "src2"
    src2.mkdir()
    for base, gen in ((G.MFG_SRC, "02_manufacturing_data__gen_2026-01.csv"),
                      (G.DELIVERY_SRC, "03_manufacturer_delivery_data__gen_2026-01.csv"),
                      (G.WAREHOUSE_SRC, "04_warehouse_data__gen_2026-01.csv")):
        rows = read(src1 / base)
        new = [r for r in read(land1 / gen)]
        hdr = list(rows[0].keys())
        with open(src2 / base, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=hdr, lineterminator="\n")
            w.writeheader()
            for r in rows + new:
                w.writerow({k: r.get(k, "") for k in hdr})
    print("refresh 2 -> 2026-02 (chained on refresh 1)")
    G.generate_ier("2026-02", bad_rows=0, dsn=None, dry_run=False,
                   source_dir=src2, landing_dir=land2)

    # ---------------------------------------------------------------- load
    mfg_base = read(SRC / G.MFG_SRC)
    dlv_base = read(SRC / G.DELIVERY_SRC)
    wh_base = read(SRC / G.WAREHOUSE_SRC)
    mfg_g = (read(land1 / "02_manufacturing_data__gen_2026-01.csv")
             + read(land2 / "02_manufacturing_data__gen_2026-02.csv"))
    dlv_g = (read(land1 / "03_manufacturer_delivery_data__gen_2026-01.csv")
             + read(land2 / "03_manufacturer_delivery_data__gen_2026-02.csv"))
    wh_g = (read(land1 / "04_warehouse_data__gen_2026-01.csv")
            + read(land2 / "04_warehouse_data__gen_2026-02.csv"))
    # drop the deliberately-bad rows before checking the identities
    bad_mo = {"", None}
    mfg_good = [r for r in mfg_g if r["ManufacturingOrderID"] and r["GTIN14"]
                and len(r["GTIN14"]) == 14 and int(r["PlannedQuantityPacks"]) >= 0
                and _parsable(r["OrderDate"])]
    dlv_good = [r for r in dlv_g if r["ShipmentID"] and r["MedicineID"]
                and int(r["ShippedQuantityPacks"]) > 0
                and D(r["ActualDeliveryDate"]) >= D(r["DispatchDate"])]
    wh_good = [r for r in wh_g if _parsable(r["SnapshotDate"])
               and int(r["ClosingQuantityPacks"]) >= 0
               and int(r["DaysToExpiry"]) < 9000
               and int(r["AvailableQuantityPacks"]) <= int(r["ClosingQuantityPacks"])]
    print(f"\ngenerated: 02 = {len(mfg_g)} rows ({len(mfg_good)} good), "
          f"03 = {len(dlv_g)} ({len(dlv_good)}), 04 = {len(wh_g)} ({len(wh_good)})")
    print(f"bad rows removed: {len(mfg_g) - len(mfg_good)} / "
          f"{len(dlv_g) - len(dlv_good)} / {len(wh_g) - len(wh_good)}")

    print("\n02 manufacturing")
    I = lambda r, c: int(r[c])  # noqa: E731
    F = lambda r, c: float(r[c])  # noqa: E731
    check("columns match the baseline header",
          list(mfg_g[0].keys()) == list(mfg_base[0].keys()))
    ids = [r["ManufacturingOrderID"] for r in mfg_good]
    check("ManufacturingOrderID unique and new",
          len(set(ids)) == len(ids)
          and not (set(ids) & {r["ManufacturingOrderID"] for r in mfg_base}))
    check("MO-<OrderDate year>-<seq> continues the baseline counter",
          all(r["ManufacturingOrderID"][:8] == f"MO-{r['OrderDate'][:4]}-" for r in mfg_good)
          and min(int(r["ManufacturingOrderID"][8:]) for r in mfg_good)
          == max(int(r["ManufacturingOrderID"][8:]) for r in mfg_base) + 1)
    check("ProductionBatchID = B<yy>-<PlantID>-<same seq>",
          all(r["ProductionBatchID"]
              == f"B{r['OrderDate'][2:4]}-{r['PlantID']}-"
                 f"{int(r['ManufacturingOrderID'][8:]):06d}" for r in mfg_good))
    check("B8 TotalManufacturingCost = Labor + Material + Overhead",
          all(abs(F(r, "TotalManufacturingCostUSD")
                  - (F(r, "LaborCostUSD") + F(r, "MaterialCostUSD")
                     + F(r, "OverheadCostUSD"))) < 0.011 for r in mfg_good))
    check("B10 YieldPct = 100 x Released / Actual",
          all(abs(F(r, "YieldPct") - 100.0 * I(r, "ReleasedQuantityPacks")
                  / max(1, I(r, "ActualQuantityPacks"))) < 0.011 for r in mfg_good))
    check("B11 DelayDays = max(ActualCompletion - PlannedCompletion, 0)",
          all(I(r, "DelayDays") == max((D(r["ActualCompletionDate"])
                                        - D(r["PlannedCompletionDate"])).days, 0)
              for r in mfg_good))
    check("B13 ExpiryDate > BatchReleaseDate", all(D(r["ExpiryDate"]) > D(r["BatchReleaseDate"])
                                                   for r in mfg_good))
    check("every date lands in or after the simulated month",
          all(r["OrderDate"][:7] in ("2026-01", "2026-02") for r in mfg_good))
    check("B3 MedicineID is one that already exists",
          {r["MedicineID"] for r in mfg_good} <= {r["MedicineID"] for r in mfg_base})

    print("\n03 delivery")
    check("columns match the baseline header",
          list(dlv_g[0].keys()) == list(dlv_base[0].keys()))
    keys = [(r["ShipmentID"], r["ShipmentLineNumber"]) for r in dlv_good]
    check("(ShipmentID, ShipmentLineNumber) unique and new",
          len(set(keys)) == len(keys)
          and not (set(keys) & {(r["ShipmentID"], r["ShipmentLineNumber"]) for r in dlv_base}))
    check("SSCC18 = 095060010008 + shipment seq + GS1 check digit",
          all(r["SSCC18"] == G.make_sscc(int(r["ShipmentID"][8:])) for r in dlv_good))
    check("SealNumber = SEAL-<800000 + shipment seq>",
          all(r["SealNumber"] == f"SEAL-{800000 + int(r['ShipmentID'][8:]):08d}"
              for r in dlv_good))
    check("one SSCC18 and seal per shipment",
          all(len({r["SSCC18"] for r in v}) == 1
              for v in _group(dlv_good, "ShipmentID").values()))
    check("D3 parent ManufacturingOrderID exists in 02",
          {r["ManufacturingOrderID"] for r in dlv_good}
          <= {r["ManufacturingOrderID"] for r in mfg_base + mfg_good})
    check("D8 OnTimeDeliveryFlag = (Actual <= Promised)",
          all(r["OnTimeDeliveryFlag"]
              == ("Y" if D(r["ActualDeliveryDate"]) <= D(r["PromisedDeliveryDate"]) else "N")
              for r in dlv_good))
    check("D9 InFullDeliveryFlag = (Short = 0 and Damaged = 0)",
          all(r["InFullDeliveryFlag"]
              == ("Y" if I(r, "ShortQuantityPacks") == 0 and I(r, "DamagedQuantityPacks") == 0
                  else "N") for r in dlv_good))
    check("D10 OTIFFlag = OnTime and InFull",
          all(r["OTIFFlag"] == ("Y" if r["OnTimeDeliveryFlag"] == "Y"
                                and r["InFullDeliveryFlag"] == "Y" else "N")
              for r in dlv_good))
    check("D11 FreightCostPerPack = FreightCost / Shipped",
          all(abs(F(r, "FreightCostPerPackUSD")
                  - F(r, "FreightCostUSD") / I(r, "ShippedQuantityPacks")) < 0.0002
              for r in dlv_good))
    check("D14 ColdChainRequiredFlag = TemperatureMonitoringRequiredFlag",
          all(r["ColdChainRequiredFlag"] == r["TemperatureMonitoringRequiredFlag"]
              for r in dlv_good))
    check("cold-chain lines only go to the cold-chain hub WH006",
          all(r["DestinationWarehouseID"] == "WH006"
              for r in dlv_good if r["ColdChainRequiredFlag"] == "Y"))
    check("sum(Shipped) per order = ReleasedQuantityPacks",
          _shipped_matches(dlv_good, mfg_good))
    check("D5 ActualDeliveryDate >= DispatchDate",
          all(D(r["ActualDeliveryDate"]) >= D(r["DispatchDate"]) for r in dlv_good))
    check("DistanceMiles is the baseline distance for that plant -> warehouse",
          _distance_matches(dlv_good, dlv_base))

    print("\n04 warehouse (the chained daily snapshot)")
    check("columns match the baseline header",
          list(wh_g[0].keys()) == list(wh_base[0].keys()))
    inv = [r["InventorySnapshotID"] for r in wh_good]
    check("InventorySnapshotID unique and new",
          len(set(inv)) == len(inv)
          and not (set(inv) & {r["InventorySnapshotID"] for r in wh_base}))
    grain = [(r["WarehouseLotID"], r["SnapshotDate"]) for r in wh_good]
    check("W2 (WarehouseLotID, SnapshotDate) is unique", len(set(grain)) == len(grain))
    check("W7 Closing = Opening + Received + TransferIn + Adjustment "
          "- Shipped - TransferOut - Damaged - Expired",
          all(I(r, "ClosingQuantityPacks")
              == I(r, "OpeningQuantityPacks") + I(r, "ReceivedQuantityPacks")
              + I(r, "TransferInQuantityPacks") + I(r, "AdjustmentQuantityPacks")
              - I(r, "ShippedQuantityPacks") - I(r, "TransferOutQuantityPacks")
              - I(r, "DamagedQuantityPacks") - I(r, "ExpiredQuantityPacks")
              for r in wh_good))
    check("W8 Available + Reserved + Quarantine = Closing",
          all(I(r, "AvailableQuantityPacks") + I(r, "ReservedQuantityPacks")
              + I(r, "QuarantineQuantityPacks") == I(r, "ClosingQuantityPacks")
              for r in wh_good))
    check("W9 DaysToExpiry = BatchExpiryDate - SnapshotDate",
          all(I(r, "DaysToExpiry")
              == (D(r["BatchExpiryDate"]) - D(r["SnapshotDate"])).days for r in wh_good))
    check("W6 no negative quantity (except Adjustment / CycleCountVariance)",
          all(all(I(r, c) >= 0 for c in
                  ("OpeningQuantityPacks", "ReceivedQuantityPacks", "PutawayQuantityPacks",
                   "QuarantineQuantityPacks", "AvailableQuantityPacks",
                   "ReservedQuantityPacks", "PickedQuantityPacks", "ShippedQuantityPacks",
                   "TransferInQuantityPacks", "TransferOutQuantityPacks",
                   "DamagedQuantityPacks", "ExpiredQuantityPacks",
                   "ClosingQuantityPacks")) for r in wh_good))
    check("W11 NearExpiryFlag = 'Y' implies 1 <= DaysToExpiry <= 180",
          all(1 <= I(r, "DaysToExpiry") <= 180
              for r in wh_good if r["NearExpiryFlag"] == "Y"))
    check("W12 StockoutFlag = 'Y' implies Available = 0 and Closing = 0",
          all(I(r, "AvailableQuantityPacks") == 0 and I(r, "ClosingQuantityPacks") == 0
              for r in wh_good if r["StockoutFlag"] == "Y"))
    check("W17 InventoryStatus follows the profiled precedence rule",
          all(r["InventoryStatus"] == G._status(I(r, "QuarantineQuantityPacks"),
                                                I(r, "ClosingQuantityPacks"),
                                                I(r, "DaysToExpiry")) for r in wh_good))
    check("W15 StorageZoneID matches WH<nnn>-{AMB|COLD}-<nn> and the condition agrees",
          all(r["StorageZoneID"].startswith(r["WarehouseID"] + "-")
              and ((r["StorageCondition"] == "2-8 C") == ("-COLD-" in r["StorageZoneID"]))
              for r in wh_good))
    check("all COLD zones are in WH006",
          all(r["WarehouseID"] == "WH006" for r in wh_good if "-COLD-" in r["StorageZoneID"]))

    # chained checks need the baseline rows too (the carry-forward lots started there)
    allwh = wh_base + wh_good
    lots = _group(allwh, "WarehouseLotID")
    for v in lots.values():
        v.sort(key=lambda r: r["SnapshotDate"])
    touched = {r["WarehouseLotID"] for r in wh_good}
    chained = {k: v for k, v in lots.items() if k in touched}
    check("W10 Opening(day) = Closing(previous day) inside every touched lot",
          all(I(v[i], "OpeningQuantityPacks") == I(v[i - 1], "ClosingQuantityPacks")
              for v in chained.values() for i in range(1, len(v))))
    check("every touched lot's days are contiguous (no gaps)",
          all(D(v[i]["SnapshotDate"]) - D(v[i - 1]["SnapshotDate"]) == timedelta(days=1)
              for v in chained.values() for i in range(1, len(v))))
    check("the generated calendar has no missing day",
          _no_missing_days(wh_good))
    check("W18 AllocatedBinCapacityPacks constant per lot and >= the received quantity",
          all(len({r["AllocatedBinCapacityPacks"] for r in v}) == 1
              and int(v[0]["AllocatedBinCapacityPacks"])
              >= max(I(r, "ReceivedQuantityPacks") for r in v) for v in chained.values()))
    check("W14 BatchExpiryDate constant inside a lot",
          all(len({r["BatchExpiryDate"] for r in v}) == 1 for v in chained.values()))
    check("receipts only ever happen on a lot's first day",
          all(all(I(r, "ReceivedQuantityPacks") == 0 for r in v[1:])
              for v in chained.values()))
    check("W5 every lot's InboundShipmentID + line exists in 03",
          {(r["InboundShipmentID"], r["InboundShipmentLineNumber"]) for r in wh_good}
          <= {(r["ShipmentID"], r["ShipmentLineNumber"]) for r in dlv_base + dlv_good})
    check("W13 BatchExpiryDate = 02.ExpiryDate for the same batch",
          _expiry_matches(wh_good, mfg_base + mfg_good))
    check("a depleted lot stops producing rows",
          all(all(I(r, "ClosingQuantityPacks") > 0 for r in v[:-1]) for v in chained.values()))
    check("DockToStockHours and OrderPickingAccuracyPct appear only where the baseline has them",
          all((r["DockToStockHours"] != "") == (I(r, "ReceivedQuantityPacks") > 0)
              and (r["OrderPickingAccuracyPct"] != "")
              == (r["WarehouseActivityStatus"] == "Pick and dispatch") for r in wh_good))

    print("\ndeterminism")
    land3 = tmp / "land3"
    G.generate_ier("2026-01", bad_rows=6, dsn=None, dry_run=False,
                   source_dir=src1, landing_dir=land3)
    same = all((land1 / f).read_bytes() == (land3 / f).read_bytes()
               for f in os.listdir(land1))
    check("re-running the same period gives byte-identical files", same)

    print("\nbad rows")
    check("6 deliberately invalid rows were added to refresh 1",
          (len(mfg_g) - len(mfg_good)) + (len(dlv_g) - len(dlv_good))
          + (len(wh_g) - len(wh_good)) == 6)

    shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{CHECKS[0] - len(FAILS)}/{CHECKS[0]} checks passed")
    if FAILS:
        print("FAILED: " + ", ".join(FAILS))
        return 1
    return 0


def _parsable(s):
    try:
        date.fromisoformat(s)
        return True
    except ValueError:
        return False


def _group(rows, key):
    out = collections.defaultdict(list)
    for r in rows:
        out[r[key]].append(r)
    return out


def _shipped_matches(dlv, mfg):
    rel = {r["ManufacturingOrderID"]: int(r["ReleasedQuantityPacks"]) for r in mfg}
    tot = collections.Counter()
    for r in dlv:
        if r["ManufacturingOrderID"] in rel:
            tot[r["ManufacturingOrderID"]] += int(r["ShippedQuantityPacks"])
    return all(tot[k] == v for k, v in rel.items() if tot[k])


def _distance_matches(dlv, base):
    ref = {(r["OriginPlantID"], r["DestinationWarehouseID"]): r["DistanceMiles"] for r in base}
    return all(ref.get((r["OriginPlantID"], r["DestinationWarehouseID"]),
                       r["DistanceMiles"]) == r["DistanceMiles"] for r in dlv)


def _expiry_matches(wh, mfg):
    exp = {r["ProductionBatchID"]: r["ExpiryDate"] for r in mfg}
    return all(exp.get(r["ProductionBatchID"], r["BatchExpiryDate"]) == r["BatchExpiryDate"]
               for r in wh)


def _no_missing_days(wh):
    days = sorted({D(r["SnapshotDate"]) for r in wh})
    return all(days[i] - days[i - 1] == timedelta(days=1) for i in range(1, len(days)))


if __name__ == "__main__":
    sys.exit(main())
