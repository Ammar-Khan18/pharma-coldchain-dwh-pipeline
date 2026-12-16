"""
eet_stream_ingest  —  Phase 3 micro-batch stream ingestion DAG.

Scheduled every 90 s (config/eet_thresholds.yaml.stream.poll_seconds). Each
run:
  1. lists every *.csv in data/stream_landing/
  2. for each file: parse row-by-row, validate schema/types, COPY good rows
     into ods.iot_readings (source_ts preserved, ingest_path='stream'),
     move file to data/stream_archive/
  3. writes one meta.stream_log heartbeat row even when the folder is empty
     (so the Grafana line never breaks)
  4. if a _DONE_<period>.marker is present, produces the EET ODS Asset,
     which triggers eet_transform.

Writes to Postgres only — never touches the DuckDB file — so it does NOT
need the duckdb_writer pool slot. Transforms and this DAG run concurrently.
"""
import csv
import io
import os
import re
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg2
from airflow.sdk import Asset, Connection, Variable, dag, get_current_context, task

REPO_ROOT = Path(__file__).resolve().parents[1]

DAG_ID = "eet_stream_ingest"
PHASE  = "P3_EET"
EET_STREAM_ASSET = Asset(name="eet_stream_complete", uri="eet://stream/phase3")

# Each micro-batch is logged with stream_name = 'eet_iot_micro'.
STREAM_NAME = "eet_iot_micro"

# Schema the CSV files must have (same column order as 07).
EXPECTED_COLS = [
    "SensorReadingID","DeviceID","DeviceType","AssetType",
    "ShipmentID","SSCC18","WarehouseID","StorageZoneID",
    "EventTimestampUTC","IngestionTimestampUTC","EventSequenceNumber",
    "TemperatureC","RelativeHumidityPct","Latitude","Longitude",
    "DoorOpenFlag","ShockG","BatteryLevelPct","SignalStrengthDbm",
    "StorageMinTempC","StorageMaxTempC","MaxHumidityPct",
    "TemperatureBreachFlag","HumidityBreachFlag","ThresholdBreachFlag",
    "AlertSeverity","ReadingQuality","DataLatencySeconds",
    "LateArrivalFlag","SourceStream",
]

TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


default_args = {
    "owner": "ida", "retries": 1, "retry_delay": timedelta(seconds=30),
    "execution_timeout": timedelta(minutes=5),
}


def _pg_dsn() -> str:
    c = Connection.get("ida_postgres")
    return (f"host={c.host} port={c.port or 5432} dbname={c.schema} "
            f"user={c.login} password={c.password}")


def _stream_landing() -> Path:
    try:
        d = Variable.get("STREAM_LANDING_DIR")
    except Exception:
        d = None
    return Path(d or (REPO_ROOT / "data" / "stream_landing"))


def _stream_archive() -> Path:
    try:
        d = Variable.get("STREAM_ARCHIVE_DIR")
    except Exception:
        d = None
    return Path(d or (REPO_ROOT / "data" / "stream_archive"))


def _validate_row(row: dict) -> tuple[bool, str]:
    """Quick parse-time checks (the deeper R1..R12 rules run at transform)."""
    if not row.get("SensorReadingID"):
        return False, "missing_SensorReadingID"
    if not row.get("DeviceID"):
        return False, "missing_DeviceID"
    try:
        float(row["TemperatureC"])
    except (TypeError, ValueError):
        return False, "bad_TemperatureC"
    ts = row.get("EventTimestampUTC", "")
    if not TS_RE.match(ts):
        return False, "bad_EventTimestampUTC"
    return True, ""


@dag(
    dag_id=DAG_ID,
    start_date=datetime(2026, 12, 1),
    schedule=timedelta(seconds=90),
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    tags=["phase3", "eet", "stream", "ingestion"],
)
def eet_stream_ingest():

    @task
    def drain_landing() -> dict:
        landing = _stream_landing()
        archive = _stream_archive()
        landing.mkdir(parents=True, exist_ok=True)
        archive.mkdir(parents=True, exist_ok=True)

        etl_batch_id = "eets_" + datetime.now().strftime("%Y%m%dT%H%M%S")
        window_start = datetime.now(timezone.utc)
        t0 = time.time()

        files = sorted([p for p in landing.glob("*.csv") if p.name.startswith("stream_")])
        markers = sorted(landing.glob("_DONE_*.marker"))

        if not files:
            # heartbeat row so the dashboard never shows a gap
            window_end = datetime.now(timezone.utc)
            with psycopg2.connect(_pg_dsn()) as conn, conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO meta.stream_log
                       (mart, etl_batch_id, stream_name, source_file,
                        window_start, window_end,
                        events_received, events_inserted, events_dropped,
                        throughput_eps, avg_latency_sec, p95_latency_sec, max_latency_sec,
                        rows_per_batch)
                    VALUES ('eet', %s, %s, 'idle', %s, %s, 0, 0, 0, 0, 0, 0, 0, 0)
                """, (etl_batch_id, STREAM_NAME, window_start, window_end))
            print(f"[eet_stream_ingest] idle: no files in {landing}")
            return {"files": 0, "rows_inserted": 0, "markers": [m.name for m in markers]}

        totals = {"files": 0, "received": 0, "inserted": 0, "dropped": 0,
                  "latencies": [], "dropped_reasons": {}}
        pg = psycopg2.connect(_pg_dsn())
        try:
            for fpath in files:
                print(f"[eet_stream_ingest] draining {fpath.name}")
                received = 0; inserted = 0; dropped = 0
                reasons: dict[str, int] = {}
                good_rows: list[list] = []
                source_ts = datetime.fromtimestamp(fpath.stat().st_mtime, tz=timezone.utc)

                with open(fpath, newline="", encoding="utf-8") as fh:
                    rdr = csv.DictReader(fh)
                    if rdr.fieldnames != EXPECTED_COLS:
                        print(f"[eet_stream_ingest] bad header in {fpath.name} — skipping to archive")
                        shutil.move(str(fpath), str(archive / fpath.name))
                        continue
                    for r in rdr:
                        received += 1
                        ok, why = _validate_row(r)
                        if not ok:
                            dropped += 1
                            reasons[why] = reasons.get(why, 0) + 1
                            continue
                        good_rows.append([r.get(c, "") for c in EXPECTED_COLS])

                # COPY the good rows
                if good_rows:
                    buf = io.StringIO()
                    w = csv.writer(buf)
                    for r in good_rows:
                        w.writerow(r)
                    buf.seek(0)
                    with pg, pg.cursor() as cur:
                        col_list = ", ".join(f'"{c}"' for c in EXPECTED_COLS)
                        cur.copy_expert(
                            f"COPY ods.iot_readings ({col_list}) "
                            f"FROM STDIN WITH (FORMAT csv)", buf)
                        cur.execute("""
                            UPDATE ods.iot_readings
                               SET etl_batch_id = %s,
                                   source_file  = %s,
                                   source_ts    = %s,
                                   ingest_path  = 'stream'
                             WHERE etl_batch_id IS NULL
                        """, (etl_batch_id, fpath.name, source_ts))
                        inserted = len(good_rows)

                # Measure per-file latencies: db_insert_ts - source_ts
                db_insert_ts = datetime.now(timezone.utc)
                lat_s = (db_insert_ts - source_ts).total_seconds()
                totals["latencies"].extend([lat_s] * max(inserted, 1))

                totals["files"]    += 1
                totals["received"] += received
                totals["inserted"] += inserted
                totals["dropped"]  += dropped
                for k, v in reasons.items():
                    totals["dropped_reasons"][k] = totals["dropped_reasons"].get(k, 0) + v

                # Move file to archive
                dest = archive / fpath.name
                shutil.move(str(fpath), str(dest))

            # Log one stream_log row per micro-batch run (one row per file is
            # noisier; one per run is what Grafana plots as the "events/sec" line).
            window_end = datetime.now(timezone.utc)
            win_secs = max((window_end - window_start).total_seconds(), 0.001)
            throughput = totals["inserted"] / win_secs
            lats = sorted(totals["latencies"]) or [0]
            avg = sum(lats) / len(lats)
            p95 = lats[int(len(lats) * 0.95) - 1] if lats else 0
            mx  = max(lats)

            with pg, pg.cursor() as cur:
                import json
                cur.execute("""
                    INSERT INTO meta.stream_log
                       (mart, etl_batch_id, stream_name, source_file,
                        window_start, window_end,
                        events_received, events_inserted, events_dropped,
                        throughput_eps, avg_latency_sec, p95_latency_sec, max_latency_sec,
                        rows_per_batch, dropped_reason_json)
                    VALUES ('eet', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, (etl_batch_id, STREAM_NAME,
                      f"{totals['files']} files",
                      window_start, window_end,
                      totals["received"], totals["inserted"], totals["dropped"],
                      round(throughput, 2), round(avg, 3), round(p95, 3), round(mx, 3),
                      totals["inserted"] // max(totals["files"], 1),
                      json.dumps(totals["dropped_reasons"])))
        finally:
            pg.close()

        print(f"[eet_stream_ingest] {totals['files']} files, "
              f"{totals['inserted']}/{totals['received']} rows inserted, "
              f"{totals['dropped']} dropped, throughput "
              f"{round(totals['inserted'] / max(time.time() - t0, 0.001), 2)} eps")

        return {"files": totals["files"],
                "rows_inserted": totals["inserted"],
                "markers": [m.name for m in markers],
                "etl_batch_id": etl_batch_id}

    @task(outlets=[EET_STREAM_ASSET])
    def maybe_emit_asset(result: dict) -> None:
        if not result.get("markers"):
            # Skip, not return (problem M34): a task with outlets that ends in
            # SUCCESS records an Asset event, so returning here emitted
            # eet_stream_complete every 90 s. A skipped task emits nothing.
            from airflow.sdk.exceptions import AirflowSkipException
            raise AirflowSkipException(
                "[eet_stream_ingest] no _DONE_* marker this run; Asset not emitted")
        # Archive the markers so we don't double-trigger
        archive = _stream_archive()
        for mname in result["markers"]:
            src = _stream_landing() / mname
            if src.exists():
                shutil.move(str(src), str(archive / mname))
        print(f"[eet_stream_ingest] emitting EET stream Asset; markers archived: {result['markers']}")

    r = drain_landing()
    maybe_emit_asset(r)


eet_stream_ingest()
