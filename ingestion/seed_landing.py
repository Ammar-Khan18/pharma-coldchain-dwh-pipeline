"""
seed_landing.py  —  seed the initial Phase 1 load.

Copies the three Phase 1 source CSVs from SOURCE_DIR into LANDING_DIR so the
file-watcher (or a manual DAG trigger) picks them up, exactly as if they had
just arrived. Use this for the very first load and for demo refreshes.

    01_master_data.csv
    05_pharmacy_sales_data.csv
    06_hospital_demand_data.csv

Phase 2 (IER) adds a second set, seeded the same way:

    02_manufacturing_data.csv
    03_manufacturer_delivery_data.csv
    04_warehouse_data.csv

RUN (Ubuntu/WSL, venv active):
    python ~/pipeline/ingestion/seed_landing.py            # phase1 (default)
    python ~/pipeline/ingestion/seed_landing.py phase2     # the IER baseline
    python ~/pipeline/ingestion/seed_landing.py all

Env vars:
    SOURCE_DIR    where the master CSVs live  (default: ~/pipeline/data)
    LANDING_DIR   the landing zone to fill    (default: ~/pipeline/landing)
"""
import os
import shutil
import sys
from pathlib import Path

SOURCE_DIR = Path(os.environ.get("SOURCE_DIR", str(Path.home() / "pipeline" / "data")))
LANDING_DIR = Path(os.environ.get("LANDING_DIR", str(Path.home() / "pipeline" / "landing")))

PHASE1_FILES = [
    "01_master_data.csv",
    "05_pharmacy_sales_data.csv",
    "06_hospital_demand_data.csv",
]

# Phase 2 (IER) baseline sources, in dependency order: 02 feeds 03 feeds 04.
PHASE2_FILES = [
    "02_manufacturing_data.csv",
    "03_manufacturer_delivery_data.csv",
    "04_warehouse_data.csv",
]

# Phase 3 (EET) baseline source: the 293k-row IoT history.
PHASE3_FILES = ["07_iot_streaming_data.csv"]

FILE_SETS = {"phase1": PHASE1_FILES, "phase2": PHASE2_FILES,
             "phase3": PHASE3_FILES,
             "sdi": PHASE1_FILES, "ier": PHASE2_FILES, "eet": PHASE3_FILES,
             "all": PHASE1_FILES + PHASE2_FILES + PHASE3_FILES}


def seed(which: str = "phase1") -> list[Path]:
    files = FILE_SETS.get(which)
    if files is None:
        raise SystemExit(f"unknown file set '{which}' (choose one of: "
                         f"{', '.join(sorted(FILE_SETS))})")
    LANDING_DIR.mkdir(parents=True, exist_ok=True)
    copied = []
    for name in files:
        src = SOURCE_DIR / name
        if not src.exists():
            print(f"MISSING  {src} — skipped", file=sys.stderr)
            continue
        dest = LANDING_DIR / name
        shutil.copy2(src, dest)              # copy, so the master data stays in SOURCE_DIR
        size_mb = dest.stat().st_size / 1_048_576
        print(f"SEEDED   {name:32s} -> {dest}  ({size_mb:.1f} MB)")
        copied.append(dest)
    print(f"\nSeeded {len(copied)} file(s) into {LANDING_DIR}.")
    return copied


if __name__ == "__main__":
    seed(sys.argv[1] if len(sys.argv) > 1 else "phase1")
