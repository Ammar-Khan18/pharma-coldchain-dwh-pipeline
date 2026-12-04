#!/usr/bin/env bash
# =====================================================================
# ier_reset_to_baseline.sh  —  put Phase 2 (IER) back to its baseline.
#
# WHAT THIS IS FOR
# Rehearsing the monthly refresh. Each rehearsal appends a month to the IER
# mart, so the second rehearsal starts from a different place than the first and
# the numbers in the report stop being reproducible. This script winds Phase 2
# back to "baseline only" - the 561 / 999 / 112,184 rows that came out of
# 02 / 03 / 04 as handed to us - so a refresh can be demonstrated from the same
# starting point every time.
#
# WHAT IT TOUCHES, EXHAUSTIVELY
#   ods.manufacturing, ods.manufacturer_delivery, ods.warehouse   TRUNCATE
#   ods.rejected_rows            DELETE WHERE source_table IN (those three)
#   meta.batch_log               DELETE WHERE etl_batch_id LIKE 'ie%'
#   meta.dq_log                  DELETE WHERE etl_batch_id LIKE 'ie%'
#   meta.query_log               DELETE WHERE mart = 'ier'
#   meta.storage_snapshot        DELETE WHERE mart = 'ier'
#   meta.generation_log          DELETE WHERE mart = 'ier'
#   meta.pipeline_run            DELETE WHERE phase = 'P2_IER'
#   DuckDB schema ier            sql/ier/ier_00_drop_legacy.sql (ier.* only)
#   Postgres schema mart_ier     DROP SCHEMA mart_ier CASCADE
#   marts/partitions/ier/        rm -rf
#   landing/ and archive/        only the 02 / 03 / 04 files
#
# WHAT IT MUST NEVER TOUCH, AND DOES NOT
#   * anything in Phase 1: ods.master_data / pharmacy_sales / hospital_demand,
#     DuckDB schema `sdi`, Postgres schema `mart`, and every meta row whose
#     etl_batch_id does NOT start with 'ie' (Phase-1 ids are sdi_ / sdt_ / sdq_ /
#     sstor_ / manual_, and the mart columns default to 'sdi').
#   * sdi."DimDate" and sdi."DimLocation". Phase 2 EXTENDED those two conformed
#     dimensions (decisions D4 / D5) and the extension is deliberately NOT undone:
#     it is insert-only, nothing in Phase 1 depends on the extra rows being
#     absent, and removing dates that an IER fact will reference again two
#     minutes later would be the more dangerous operation. The script says so
#     out loud rather than pretending the reset is total.
#   * the baseline CSVs in data/. They are the input, never the output.
#
# It refuses to run without --confirm, and it prints exactly what it is about to
# do first. There is no --force and no way to point it at another schema.
#
# Usage (Ubuntu / WSL):
#   bash ~/pipeline/scripts/ier_reset_to_baseline.sh            # dry run: prints the plan
#   bash ~/pipeline/scripts/ier_reset_to_baseline.sh --confirm   # actually does it
#   bash ~/pipeline/scripts/ier_reset_to_baseline.sh --confirm --reseed
#       ... and also re-seeds landing/ with the three baseline files, ready for
#           a fresh ingest.
#
# Environment: IDA_PG_DSN-style settings are read from these, with the project
# defaults; the password is NEVER hard-coded in the file.
#   PGHOST (localhost)  PGPORT (5432)  PGDATABASE (ida_staging)
#   PGUSER (ida_user)   PGPASSWORD (must be exported)
#   DUCKDB_DIR ($HOME/pipeline/marts)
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
# Machines with a different venv path: fall back to the python on PATH (the
# activated venv), so the script does not die half-way at step 3.
[ -x "$VENV_PY" ] || VENV_PY="$(command -v python3 || command -v python)"
# Same env vars the DAGs read (scripts/airflow_env.sh sets them on machines whose
# data lives outside ~/pipeline, e.g. /mnt/c/IDA-data).
LANDING_DIR="${LANDING_DIR:-$HOME/pipeline/landing}"
ARCHIVE_DIR="${ARCHIVE_DIR:-$HOME/pipeline/archive}"

CONFIRM=0
RESEED=0
for arg in "$@"; do
  case "$arg" in
    --confirm) CONFIRM=1 ;;
    --reseed)  RESEED=1 ;;
    *) echo "unknown argument: $arg" >&2
       echo "usage: $(basename "$0") [--confirm] [--reseed]" >&2
       exit 2 ;;
  esac
done

PSQL=(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -v ON_ERROR_STOP=1)

cat <<PLAN

  IER reset to baseline
  ---------------------
  Postgres : ${PGUSER}@${PGHOST}:${PGPORT}/${PGDATABASE}
  DuckDB   : ${DUCK}

  Will TRUNCATE   ods.manufacturing, ods.manufacturer_delivery, ods.warehouse
  Will DELETE     ods.rejected_rows   (only rows from those three sources)
                  meta.batch_log, meta.dq_log   (only etl_batch_id LIKE 'ie%')
                  meta.query_log, meta.storage_snapshot, meta.generation_log
                                      (only mart = 'ier')
                  meta.pipeline_run   (only phase = 'P2_IER')
  Will DROP       DuckDB schema ier   (via sql/ier/ier_00_drop_legacy.sql)
                  Postgres schema mart_ier  (CASCADE)
  Will REMOVE     marts/partitions/ier/
                  the 02 / 03 / 04 files in landing/ and archive/

  Will NOT touch  Phase 1: ods.master_data / pharmacy_sales / hospital_demand,
                  DuckDB schema sdi, Postgres schema mart, and every meta row
                  that is not Phase 2's.
  Will NOT undo   the insert-only extensions to sdi."DimDate" (out to 2029) and
                  sdi."DimLocation" (warehouse cities). See the header.
  Will NOT touch  the baseline CSVs in data/.

PLAN

if [ "$CONFIRM" -ne 1 ]; then
  echo "  DRY RUN - nothing was changed. Re-run with --confirm to do it."
  echo
  exit 0
fi

if [ -z "${PGPASSWORD:-}" ]; then
  echo "PGPASSWORD is not set. export it first (it is never stored in this file)." >&2
  exit 1
fi

echo "=== 1/6  Postgres: ODS + the Phase-2 meta rows"
"${PSQL[@]}" <<'SQL'
BEGIN;
TRUNCATE ods.manufacturing, ods.manufacturer_delivery, ods.warehouse;

DELETE FROM ods.rejected_rows
 WHERE source_table IN ('ods.manufacturing', 'ods.manufacturer_delivery', 'ods.warehouse');

-- batch_log and dq_log have no mart column; every Phase-2 run id starts with
-- 'ie' (ier_ ingest, iet_ transform, ieq_ query, iestor_ storage) and no
-- Phase-1 or manual id does.
DELETE FROM meta.batch_log       WHERE etl_batch_id LIKE 'ie%';
DELETE FROM meta.dq_log          WHERE etl_batch_id LIKE 'ie%';

DELETE FROM meta.query_log        WHERE mart = 'ier';
DELETE FROM meta.storage_snapshot WHERE mart = 'ier';
DELETE FROM meta.generation_log   WHERE mart = 'ier';
DELETE FROM meta.pipeline_run     WHERE phase = 'P2_IER';
-- the failure-callback rows, which carry no phase
DELETE FROM meta.pipeline_run     WHERE etl_batch_id LIKE 'fail_ier%';
COMMIT;
SQL

echo "=== 2/6  Postgres: drop schema mart_ier"
"${PSQL[@]}" -c 'DROP SCHEMA IF EXISTS mart_ier CASCADE;'

echo "=== 3/6  DuckDB: drop schema ier"
"$VENV_PY" - "$REPO" "$DUCK" <<'PY'
import sys
from pathlib import Path
repo, duck = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(repo / "transform"))
import duckdb
con = duckdb.connect(str(duck))
try:
    con.execute((repo / "sql" / "ier" / "ier_00_drop_legacy.sql").read_text(encoding="utf-8"))
    left = con.execute("SELECT count(*) FROM information_schema.tables "
                       "WHERE table_schema = 'ier'").fetchone()[0]
    sdi = con.execute("SELECT count(*) FROM information_schema.tables "
                      "WHERE table_schema = 'sdi'").fetchone()[0]
    con.execute("CHECKPOINT")
    print(f"    ier tables left: {left}   (sdi tables still present: {sdi})")
finally:
    con.close()
PY

echo "=== 4/6  Parquet partitions"
rm -rf "${DUCKDB_DIR}/partitions/ier"
echo "    removed ${DUCKDB_DIR}/partitions/ier"

echo "=== 5/6  landing/ and archive/: only the 02 / 03 / 04 files"
for dir in "$LANDING_DIR" "$ARCHIVE_DIR"; do
  [ -d "$dir" ] || continue
  n=0
  for f in "$dir"/02_manufacturing_data*.csv \
           "$dir"/03_manufacturer_delivery_data*.csv \
           "$dir"/04_warehouse_data*.csv; do
    [ -e "$f" ] || continue
    rm -f "$f"; n=$((n + 1))
  done
  echo "    ${dir}: removed ${n} file(s)"
done

echo "=== 6/6  verify"
"${PSQL[@]}" -tA <<'SQL'
SELECT '    ods.manufacturing=' || (SELECT count(*) FROM ods.manufacturing)
    || '  ods.manufacturer_delivery=' || (SELECT count(*) FROM ods.manufacturer_delivery)
    || '  ods.warehouse=' || (SELECT count(*) FROM ods.warehouse);
SELECT '    meta rows left for P2: pipeline_run='
    || (SELECT count(*) FROM meta.pipeline_run WHERE phase = 'P2_IER')
    || '  query_log=' || (SELECT count(*) FROM meta.query_log WHERE mart = 'ier')
    || '  storage=' || (SELECT count(*) FROM meta.storage_snapshot WHERE mart = 'ier')
    || '  generation=' || (SELECT count(*) FROM meta.generation_log WHERE mart = 'ier');
SELECT '    PHASE 1 UNTOUCHED: mart."FactPharmacySales"='
    || (SELECT count(*) FROM mart."FactPharmacySales")
    || '  mart."FactHospitalDemand"=' || (SELECT count(*) FROM mart."FactHospitalDemand")
    || '  meta.pipeline_run(P1)=' || (SELECT count(*) FROM meta.pipeline_run WHERE phase = 'P1_SDI');
SELECT '    mart_ier exists? ' || (SELECT count(*) FROM information_schema.schemata
                                    WHERE schema_name = 'mart_ier');
SQL

if [ "$RESEED" -eq 1 ]; then
  echo "=== re-seeding landing/ with the three baseline files"
  "$VENV_PY" "$REPO/ingestion/seed_landing.py" phase2
fi

cat <<'DONE'

  Done. Phase 2 is back to empty; Phase 1 is as it was.

  To rebuild the baseline:
      python ingestion/seed_landing.py phase2     # if you did not pass --reseed
      airflow dags trigger ier_ingest             # transform/query follow on their Assets

DONE
