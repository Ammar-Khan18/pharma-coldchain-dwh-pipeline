"""
eet_generate.py  —  Phase 3 (EET) stream simulator for 07_iot_streaming_data.

The IoT stream for an EET refresh month: emit sensor readings for the
shipments dispatched that month and the warehouse lot-days present on the
snapshots of that month, synthesised from the per-device historical
distribution of 07, paced as small CSV files into data/stream_landing/ so
the eet_stream_ingest micro-batch DAG picks them up as a continuous stream.

Design (`docs/eet_design.md` §4):
  - One vehicle logger per shipment (867 devices, 1:1 with shipments in 07).
  - 24 permanent zone loggers (6 warehouses x 4 zones).
  - Per-device Gaussian temperature distribution fitted from history.
  - Humidity around the midpoint, clipped to [0, 100].
  - Injectable `bad_rows` (schema violations) and `excursions` (readings
    nudged outside the allowed range) per refresh - so the dashboards
    visibly move during a 2-minute live demo.
  - Deterministic: seed = int(YYYYMM).

Output:
  data/stream_landing/
      stream_<period>_<batch_seq>_<ts>.csv       # one micro-batch
      _DONE_<period>.marker                      # written last

Usage:
  python generator/eet_generate.py --period 2026-03 --stream-seconds 90
  python generator/eet_generate.py --period 2026-03 --dry-run
"""
from __future__ import annotations

import argparse
import csv
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg2
import psycopg2.extras

# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[1]
HISTORY_CSV = REPO_ROOT / "data" / "07_iot_streaming_data.csv"

def _default_pg_dsn() -> str:
    """Postgres DSN from the environment; never from the repo. See
    config/pg_dsn.example. IDA_PG_DSN is honoured if set; otherwise one is
    built from IDA_PG_PASSWORD (required) and optional IDA_PG_HOST / PORT /
    USER / DB. Raises if no password is set, so an unconfigured import
    fails loudly instead of falling back to a hardcoded password."""
    dsn = os.environ.get("IDA_PG_DSN")
    if dsn:
        return dsn
    pw = os.environ.get("IDA_PG_PASSWORD")
    if not pw:
        raise RuntimeError(
            "Set IDA_PG_PASSWORD (or IDA_PG_DSN directly) in the environment "
            "before using this module; see config/pg_dsn.example.")
    return (f"host={os.environ.get('IDA_PG_HOST','localhost')} "
            f"port={os.environ.get('IDA_PG_PORT','5432')} "
            f"dbname={os.environ.get('IDA_PG_DB','ida_staging')} "
            f"user={os.environ.get('IDA_PG_USER','ida_user')} "
            f"password={pw}")


PG_DSN = _default_pg_dsn()
STREAM_LANDING_DIR = Path(os.environ.get(
    "STREAM_LANDING_DIR", str(REPO_ROOT / "data" / "stream_landing")))

# Column order of 07 (the raw CSV) — reused for the micro-batch files so
# ods.iot_readings can COPY them directly.
COLS = [
    "SensorReadingID", "DeviceID", "DeviceType", "AssetType",
    "ShipmentID", "SSCC18", "WarehouseID", "StorageZoneID",
    "EventTimestampUTC", "IngestionTimestampUTC", "EventSequenceNumber",
    "TemperatureC", "RelativeHumidityPct", "Latitude", "Longitude",
    "DoorOpenFlag", "ShockG", "BatteryLevelPct", "SignalStrengthDbm",
    "StorageMinTempC", "StorageMaxTempC", "MaxHumidityPct",
    "TemperatureBreachFlag", "HumidityBreachFlag", "ThresholdBreachFlag",
    "AlertSeverity", "ReadingQuality", "DataLatencySeconds",
    "LateArrivalFlag", "SourceStream",
]

# Zone loggers: one permanent device per zone, named after it.
ZONES = [(f"WH{i:03d}", z) for i in range(1, 7)
         for z in ("AMB-01", "AMB-02", "COLD-01", "COLD-02")]


# ---------------------------------------------------------------------------
# learn per-device params from history
# ---------------------------------------------------------------------------
def learn_profiles() -> dict:
    """One profile per device, from the historical 07. For each device:
        temp_mean, temp_std, hum_mean, hum_std, storage_min, storage_max,
        max_hum, device_type, asset_type. Keyed by DeviceID."""
    profiles = {}
    with open(HISTORY_CSV, newline="", encoding="utf-8") as fh:
        rdr = csv.DictReader(fh)
        for row in rdr:
            d = row["DeviceID"]
            p = profiles.setdefault(d, {
                "n": 0, "t_sum": 0.0, "t_sq": 0.0, "h_sum": 0.0, "h_sq": 0.0,
                "storage_min": row["StorageMinTempC"],
                "storage_max": row["StorageMaxTempC"],
                "max_hum":     row["MaxHumidityPct"],
                "device_type": row["DeviceType"],
                "asset_type":  row["AssetType"],
                "warehouse":   row["WarehouseID"],
                "zone":        row["StorageZoneID"],
            })
            try:
                t = float(row["TemperatureC"]); h = float(row["RelativeHumidityPct"])
            except (TypeError, ValueError):
                continue
            p["n"] += 1
            p["t_sum"] += t; p["t_sq"] += t*t
            p["h_sum"] += h; p["h_sq"] += h*h
    for d, p in profiles.items():
        n = max(p["n"], 1)
        p["t_mean"] = p["t_sum"] / n
        p["t_var"]  = max(p["t_sq"] / n - p["t_mean"]**2, 0.01)
        p["t_std"]  = p["t_var"] ** 0.5
        p["h_mean"] = p["h_sum"] / n
        p["h_var"]  = max(p["h_sq"] / n - p["h_mean"]**2, 0.1)
        p["h_std"]  = p["h_var"] ** 0.5
    return profiles


# ---------------------------------------------------------------------------
# find the period's shipments (for the vehicle sensors)
# ---------------------------------------------------------------------------
def fetch_period_shipments(period: str) -> list[dict]:
    """ShipmentID + metadata for shipments dispatched in <period> (YYYY-MM)."""
    y, m = map(int, period.split("-"))
    start = datetime(y, m, 1, tzinfo=timezone.utc)
    end = (datetime(y + (m == 12), (m % 12) + 1, 1, tzinfo=timezone.utc))
    with psycopg2.connect(PG_DSN) as conn, conn.cursor(
            cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT DISTINCT "ShipmentID", "SSCC18", "OriginPlantID",
                   "DestinationWarehouseID", "CarrierID", "TransportMode",
                   "DispatchDate", "ActualDeliveryDate", "MedicineID"
            FROM ods.manufacturer_delivery
            WHERE CAST("DispatchDate" AS DATE) >= %s
              AND CAST("DispatchDate" AS DATE) <  %s
            ORDER BY "ShipmentID"
        """, (start.date(), end.date()))
        return cur.fetchall()


# ---------------------------------------------------------------------------
# generate one reading
# ---------------------------------------------------------------------------
def make_reading(rng: random.Random, seq: int, device_id: str, profile: dict,
                 ts: datetime, shipment: dict | None, inject_excursion: bool,
                 inject_bad: bool) -> dict:
    """Synthesize one reading row (dict keyed by COLS)."""
    temp = rng.gauss(profile["t_mean"], profile["t_std"])
    hum  = rng.gauss(profile["h_mean"], profile["h_std"])
    hum  = max(0.0, min(100.0, hum))

    s_min = float(profile["storage_min"])
    s_max = float(profile["storage_max"])
    max_h = float(profile["max_hum"])

    if inject_excursion:
        if rng.random() < 0.7:
            temp = s_max + rng.uniform(1.0, 5.0)   # too hot
        else:
            temp = s_min - rng.uniform(1.0, 3.0)   # too cold

    temp_breach = "Y" if (temp < s_min or temp > s_max) else "N"
    hum_breach  = "Y" if hum > max_h else "N"
    any_breach  = "Y" if temp_breach == "Y" or hum_breach == "Y" else "N"
    severity = "Critical" if (temp_breach == "Y" and abs(temp - (s_min if temp < s_min else s_max)) > 3) \
               else ("Warning" if any_breach == "Y" else "Normal")

    in_transit = shipment is not None
    lat = 40.0 + rng.uniform(-5, 5)
    lon = -75.0 + rng.uniform(-10, 10)

    row = {c: "" for c in COLS}
    row["SensorReadingID"]       = f"IOTR-SIM-{seq:010d}"
    row["DeviceID"]              = device_id
    row["DeviceType"]            = profile["device_type"]
    row["AssetType"]             = profile["asset_type"]
    row["ShipmentID"]            = shipment["ShipmentID"] if in_transit else ""
    row["SSCC18"]                = shipment["SSCC18"] if in_transit else ""
    row["WarehouseID"]           = "" if in_transit else profile["warehouse"]
    row["StorageZoneID"]         = "" if in_transit else profile["zone"]
    row["EventTimestampUTC"]     = ts.strftime("%Y-%m-%dT%H:%M:%SZ")
    row["IngestionTimestampUTC"] = (ts + timedelta(seconds=rng.randint(1, 120))).strftime("%Y-%m-%dT%H:%M:%SZ")
    row["EventSequenceNumber"]   = str(seq)
    row["TemperatureC"]          = f"{temp:.2f}"
    row["RelativeHumidityPct"]   = f"{hum:.2f}"
    row["Latitude"]              = f"{lat:.4f}"
    row["Longitude"]             = f"{lon:.4f}"
    row["DoorOpenFlag"]          = "Y" if rng.random() < 0.012 else "N"
    row["ShockG"]                = f"{abs(rng.gauss(0.1, 0.3)):.3f}"
    row["BatteryLevelPct"]       = str(rng.randint(85, 100))
    row["SignalStrengthDbm"]     = str(rng.randint(-70, -45))
    row["StorageMinTempC"]       = profile["storage_min"]
    row["StorageMaxTempC"]       = profile["storage_max"]
    row["MaxHumidityPct"]        = profile["max_hum"]
    row["TemperatureBreachFlag"] = temp_breach
    row["HumidityBreachFlag"]    = hum_breach
    row["ThresholdBreachFlag"]   = any_breach
    row["AlertSeverity"]         = severity
    row["ReadingQuality"]        = "Suspect" if rng.random() < 0.007 else "Valid"
    row["DataLatencySeconds"]    = str(rng.randint(5, 300))
    row["LateArrivalFlag"]       = "Y" if rng.random() < 0.016 else "N"
    row["SourceStream"]          = "mqtt/pharma/warehouse/environment" if not in_transit \
                                   else "mqtt/pharma/shipment/transit"

    if inject_bad:
        # Pick one of: non-numeric temp, bad timestamp, missing device.
        kind = rng.choice(["temp", "ts", "dev"])
        if kind == "temp":
            row["TemperatureC"] = "NaN"
        elif kind == "ts":
            row["EventTimestampUTC"] = "2026-13-45T99:99:99Z"
        else:
            row["DeviceID"] = ""
    return row


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def write_batch(rows: list[dict], out_dir: Path, period: str, batch_seq: int,
                atomic: bool = True) -> Path:
    """Write one micro-batch of stream rows.

    atomic=True (Milestone 5) writes to '<name>.part' and renames. The stream
    ingest DAG polls this folder every 90 seconds, so without it a batch can be
    read mid-write and the tail of the file lost.
    """
    fname = f"stream_{period}_{batch_seq:04d}_{int(time.time()*1000)}.csv"
    path = out_dir / fname
    target = path.with_suffix(path.suffix + ".part") if atomic else path
    with open(target, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    if atomic:
        os.replace(target, path)
    return path


def run(period: str, stream_seconds: int, bad_rows: int, excursions: int,
        dry_run: bool, seed: int | None, max_rows_per_batch: int,
        write_interval_s: float) -> dict:
    """Emit one period's worth of simulated readings as micro-batch files.
    Returns a summary dict used by the DAG and the progress log."""
    rng = random.Random(seed if seed is not None else int(period.replace("-", "")))

    print(f"[eet_generate] period={period} seed={seed} stream_seconds={stream_seconds} "
          f"bad_rows={bad_rows} excursions={excursions} dry_run={dry_run}")

    profiles = learn_profiles()
    shipments = fetch_period_shipments(period)
    print(f"[eet_generate] learned {len(profiles)} device profiles; "
          f"{len(shipments)} in-transit shipments in {period}")

    # Pick N shipment devices for the period: prefer the ones whose DeviceID
    # exists in history. (In the simulator we mint fresh SensorReadingIDs
    # so there is no collision with historical rows.)
    available_vehicles = [d for d, p in profiles.items() if p["asset_type"] == "Shipment"]
    shipment_devices = []
    for i, s in enumerate(shipments):
        if available_vehicles:
            shipment_devices.append((available_vehicles[i % len(available_vehicles)], s))

    zone_devices = [(d, p) for d, p in profiles.items()
                    if p["asset_type"] == "WarehouseZone"]

    # Scratch for dry-run: a subdir that isn't the live landing path.
    out_dir = (REPO_ROOT / "data" / "stream_dryrun"
               if dry_run else STREAM_LANDING_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Budget: emit a reading every ~10-20 s of wall-clock per device in the
    # 60-120 s window, cap files at max_rows_per_batch.
    n_readings_per_vehicle = 3
    n_readings_per_zone    = 5
    total_readings = (n_readings_per_vehicle * len(shipment_devices)
                      + n_readings_per_zone * len(zone_devices))
    total_bad   = bad_rows
    total_excur = excursions

    print(f"[eet_generate] will emit ~{total_readings} readings over {stream_seconds} s "
          f"into {out_dir}")

    seq_start = int(time.time())
    seq = seq_start
    rows: list[dict] = []
    batch_seq = 0
    written_files: list[str] = []
    rows_emitted = 0
    rows_bad = 0
    rows_excursion = 0
    t_start = time.time()
    y, m = map(int, period.split("-"))

    def should_be_bad() -> bool:
        nonlocal rows_bad
        if total_bad > 0 and rng.random() < total_bad / max(total_readings, 1):
            rows_bad += 1
            return True
        return False

    def should_be_excursion() -> bool:
        nonlocal rows_excursion
        if total_excur > 0 and rng.random() < total_excur / max(total_readings, 1):
            rows_excursion += 1
            return True
        return False

    def emit_file():
        nonlocal rows, batch_seq
        if not rows:
            return
        p = write_batch(rows, out_dir, period, batch_seq)
        written_files.append(str(p))
        print(f"[eet_generate] wrote {p.name} ({len(rows)} rows)")
        rows = []
        batch_seq += 1

    # Spread readings over the stream_seconds window.
    plan: list[tuple[datetime, str, dict, dict | None]] = []
    for dev, ship in shipment_devices:
        prof = profiles[dev]
        for k in range(n_readings_per_vehicle):
            ts = datetime(y, m, 1, tzinfo=timezone.utc) + timedelta(
                days=rng.randint(0, 27), hours=rng.randint(0, 23),
                minutes=rng.randint(0, 59))
            plan.append((ts, dev, prof, ship))
    for dev, prof in zone_devices:
        for k in range(n_readings_per_zone):
            ts = datetime(y, m, 1, tzinfo=timezone.utc) + timedelta(
                days=rng.randint(0, 27), hours=rng.randint(0, 23),
                minutes=rng.randint(0, 59))
            plan.append((ts, dev, prof, None))

    rng.shuffle(plan)

    # Pace emission so the whole batch takes `stream_seconds`.
    inter = max(0.001, stream_seconds / max(len(plan), 1))
    emit_every_rows = max_rows_per_batch

    for i, (ts, dev, prof, ship) in enumerate(plan):
        rows.append(make_reading(rng, seq, dev, prof, ts, ship,
                                 inject_excursion=should_be_excursion(),
                                 inject_bad=should_be_bad()))
        rows_emitted += 1
        seq += 1
        # Write a file every ~emit_every_rows readings OR every write_interval_s.
        if len(rows) >= emit_every_rows:
            emit_file()
        # Pace (skip in dry_run so unit-tests don't hang).
        if not dry_run and i % 20 == 0 and i > 0:
            time.sleep(min(write_interval_s, inter * 20))

    emit_file()

    # The end-of-period marker tells eet_stream_ingest to fire the Asset.
    marker = out_dir / f"_DONE_{period}.marker"
    marker.write_text(datetime.now(timezone.utc).isoformat() + "\n",
                      encoding="utf-8")
    print(f"[eet_generate] marker written: {marker}")

    duration = round(time.time() - t_start, 2)
    summary = {
        "period": period, "rows_emitted": rows_emitted,
        "rows_bad_injected": rows_bad, "rows_excursion_injected": rows_excursion,
        "files_written": len(written_files), "duration_sec": duration,
        "out_dir": str(out_dir), "marker": str(marker),
        "dry_run": dry_run,
    }
    print(f"[eet_generate] done: {summary}")

    # Log to meta.generation_log (unless dry run).
    if not dry_run:
        with psycopg2.connect(PG_DSN) as conn, conn.cursor() as cur:
            cur.execute("""
                INSERT INTO meta.generation_log
                   (mart, period, source_file, rows_generated, bad_rows, notes)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, ("eet", period,
                  f"stream_{period}_*.csv ({len(written_files)} files)",
                  rows_emitted, rows_bad,
                  f"excursions={rows_excursion}; duration_sec={duration}; "
                  f"seed={seed if seed is not None else int(period.replace('-', ''))}"))
    return summary


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--period", required=True, help="YYYY-MM")
    p.add_argument("--stream-seconds", type=int, default=90)
    p.add_argument("--bad-rows", type=int, default=5)
    p.add_argument("--excursions", type=int, default=6)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--max-rows-per-batch", type=int, default=300)
    p.add_argument("--write-interval-seconds", type=float, default=3.0)
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args()


if __name__ == "__main__":
    a = parse_args()
    run(a.period, a.stream_seconds, a.bad_rows, a.excursions,
        a.dry_run, a.seed, a.max_rows_per_batch, a.write_interval_seconds)
