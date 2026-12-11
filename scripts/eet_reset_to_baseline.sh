#!/usr/bin/env bash
# =====================================================================
# eet_reset_to_baseline.sh  —  put Phase 3 (EET) back to its baseline.
#
# Follows ier_reset_to_baseline.sh exactly.
#
# WHAT IT TOUCHES
#   ods.iot_readings              DELETE WHERE ingest_path = 'stream'
#                                   (the 293,425 baseline rows stay)
#   ods.rejected_rows             DELETE WHERE source_table = 'ods.iot_readings'
#                                 AND etl_batch_id LIKE 'eet%'
#   meta.batch_log                DELETE WHERE etl_batch_id LIKE 'eet%'
#   meta.stream_log               DELETE WHERE mart = 'eet'
#   meta.query_log                DELETE WHERE mart = 'eet'
#   meta.storage_snapshot         DELETE WHERE mart = 'eet'
#   meta.generation_log           DELETE WHERE mart = 'eet'
#   meta.pipeline_run             DELETE WHERE phase = 'P3_EET'
#   meta.excursion_alert          TRUNCATE (EET-only table; next run re-baselines)
#   DuckDB schema eet             DROP CASCADE
#   Postgres schema mart_eet      DROP SCHEMA mart_eet CASCADE
#   marts/partitions/eet/         rm -rf
#   data/stream_landing/,         flushed (both *.csv and _DONE_*.marker)
#       stream_archive/
#
# WHAT IT NEVER TOUCHES
#   * Phase 1 (SDI) and Phase 2 (IER): any ods table other than iot_readings,
#     the DuckDB `sdi` / `ier` schemas, Postgres `mart` / `mart_ier`, and every
#     meta row whose etl_batch_id does NOT start with 'eet' / 'eets' and whose
#     mart column is not 'eet'.
#   * The 293,425 baseline rows of ods.iot_readings. Only stream-path rows
#     (ingest_path='stream') are deleted, so the batch baseline survives.
#   * The baseline CSV in data/. It is the input, never the output.
#
# Refuses to run without --confirm; prints the plan first.
#
# Usage (Ubuntu / WSL):
#   bash ~/pipeline/scripts/eet_reset_to_baseline.sh              # dry run
#   bash ~/pipeline/scripts/eet_reset_to_baseline.sh --confirm
#   bash ~/pipeline/scripts/eet_reset_to_baseline.sh --confirm --reseed-07
#       ... and also drops 07 back into landing/ for a from-zero rebuild.
#
# Env vars: PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD (must be set),
#           DUCKDB_DIR, LANDING_DIR, ARCHIVE_DIR, STREAM_LANDING_DIR,
#           STREAM_ARCHIVE_DIR.
# =====================================================================
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PGHOST="${PGHOST:-localhost}"
PGPORT="${PGPORT:-5432}"
PGDATABASE="${PGDATABASE:-ida_staging}"
PGUSER="${PGUSER:-ida_user}"
DUCKDB_DIR="${DUCKDB_DIR:-$HOME/pipeline/marts}"
DUCK="${DUCKDB_DIR}/sdi_mart.duckdb"
VENV_PY="${VENV_PY:-$HOME/ida-project/.venv/bin/python}"
[ -x "$VENV_PY" ] || VENV_PY="$(command -v python3 || command -v python)"
LANDING_DIR="${LANDING_DIR:-$HOME/pipeline/landing}"
ARCHIVE_DIR="${ARCHIVE_DIR:-$HOME/pipeline/archive}"
STREAM_LANDING_DIR="${STREAM_LANDING_DIR:-$HOME/pipeline/data/stream_landing}"
STREAM_ARCHIVE_DIR="${STREAM_ARCHIVE_DIR:-$HOME/pipeline/data/stream_archive}"

CONFIRM=0
RESEED_07=0
for arg in "$@"; do
  case "$arg" in
    --confirm)   CONFIRM=1 ;;
    --reseed-07) RESEED_07=1 ;;
    *) echo "unknown argument: $arg" >&2
       echo "usage: $(basename "$0") [--confirm] [--reseed-07]" >&2
       exit 2 ;;
  esac
done

PSQL=(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -v ON_ERROR_STOP=1)

cat <<PLAN

  EET reset to baseline
  ---------------------
  Postgres : ${PGUSER}@${PGHOST}:${PGPORT}/${PGDATABASE}
  DuckDB   : ${DUCK}
  Stream dirs: ${STREAM_LANDING_DIR}
               ${STREAM_ARCHIVE_DIR}

  Will DELETE   ods.iot_readings WHERE ingest_path = 'stream'
                ods.rejected_rows WHERE source_table = 'ods.iot_readings'
                                    AND etl_batch_id LIKE 'eet%'
                meta.batch_log        WHERE etl_batch_id LIKE 'eet%'
                meta.stream_log       WHERE mart = 'eet'
                meta.query_log        WHERE mart = 'eet'
                meta.storage_snapshot WHERE mart = 'eet'
                meta.generation_log   WHERE mart = 'eet'
                meta.pipeline_run     WHERE phase = 'P3_EET'
                meta.excursion_alert  (all rows; EET-only)
  Will DROP     DuckDB schema eet   (schema eet in ${DUCK})
                Postgres schema mart_eet CASCADE
  Will rm -rf   marts/partitions/eet/
                ${STREAM_LANDING_DIR}/*.csv, _DONE_*.marker
                ${STREAM_ARCHIVE_DIR}/*.csv, _DONE_*.marker
  Will NOT      touch sdi/ier/mart/mart_ier/ods.manufacturing/... — those
                are Phases 1 and 2 and must not change.
                The 293,425 baseline rows in ods.iot_readings stay.

PLAN

if [ "$CONFIRM" -ne 1 ]; then
  echo "DRY RUN  (re-run with --confirm to actually do it)"
  exit 0
fi

echo "[1/6] Postgres: DELETEs ..."
"${PSQL[@]}" <<SQL
BEGIN;
DELETE FROM ods.iot_readings      WHERE ingest_path = 'stream';
DELETE FROM ods.rejected_rows     WHERE source_table = 'ods.iot_readings'
                                    AND etl_batch_id LIKE 'eet%';
DELETE FROM meta.batch_log        WHERE etl_batch_id LIKE 'eet%';
DELETE FROM meta.stream_log       WHERE mart = 'eet';
DELETE FROM meta.query_log        WHERE mart = 'eet';
DELETE FROM meta.storage_snapshot WHERE mart = 'eet';
DELETE FROM meta.generation_log   WHERE mart = 'eet';
DELETE FROM meta.pipeline_run     WHERE phase = 'P3_EET';
DO \$\$ BEGIN
  IF to_regclass('meta.excursion_alert') IS NOT NULL THEN
    TRUNCATE meta.excursion_alert RESTART IDENTITY;
  END IF;
END \$\$;
COMMIT;
SQL

echo "[2/6] Postgres: DROP SCHEMA mart_eet CASCADE ..."
"${PSQL[@]}" -c "DROP SCHEMA IF EXISTS mart_eet CASCADE;"

echo "[3/6] DuckDB: DROP SCHEMA eet CASCADE ..."
"$VENV_PY" -c "
import duckdb
con = duckdb.connect('${DUCK}')
try:
    con.execute('DROP SCHEMA IF EXISTS eet CASCADE')
    con.execute('CHECKPOINT')
finally:
    con.close()
print('  schema eet dropped (cascade)')
"

echo "[4/6] Parquet partitions ..."
rm -rf "${DUCKDB_DIR}/partitions/eet"

echo "[5/6] Stream landing/archive ..."
rm -f  "${STREAM_LANDING_DIR}"/*.csv  "${STREAM_LANDING_DIR}"/_DONE_*.marker 2>/dev/null || true
rm -f  "${STREAM_ARCHIVE_DIR}"/*.csv  "${STREAM_ARCHIVE_DIR}"/_DONE_*.marker 2>/dev/null || true

if [ "$RESEED_07" -eq 1 ]; then
  echo "[6/6] Reseed 07 into landing/ ..."
  "$VENV_PY" "$REPO/ingestion/seed_landing.py" phase3
else
  echo "[6/6] Skipping --reseed-07 (pass it to put 07 back in landing/)."
fi

echo
echo "Done. EET is at baseline. SDI and IER are untouched."
echo "Verify: psql -c \"SELECT count(*) FROM ods.iot_readings WHERE ingest_path='batch'\" (expected 293425)"
