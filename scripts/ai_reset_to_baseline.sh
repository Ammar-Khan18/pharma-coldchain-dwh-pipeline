#!/usr/bin/env bash
# =====================================================================
# ai_reset_to_baseline.sh  -  Milestone 5: put the WHOLE platform back to the
# M5 baseline (every mart at the common end month, 2026-05) so an ai_master
# rehearsal can be run again from exactly the same starting point.
#
# WHY THIS RESTORES BACKUPS INSTEAD OF DELETING ROWS
# The M3 and M4 resets (ier_/eet_reset_to_baseline.sh) are surgical: each one
# undoes a single mart. An ai_master refresh is not like that. One run for
# 2026-06 loads rows into ods.*, rebuilds sdi, ier, eet and ai in DuckDB, and
# republishes mart, mart_ier, mart_eet and mart_ai. SCD2 closes old dimension
# rows, facts carry the etl_batch_id of whichever run wrote them, and the first
# rehearsal showed what a half-undone state looks like (M31/M33: a month loaded
# twice, tripled demand). A row-level undo here would be a second source of
# bugs. The baseline is therefore a PAIR OF BACKUPS taken before the rehearsal,
# and "reset" means restoring that pair:
#
#   $BACKUP_DIR/sdi_mart_<TAG>.duckdb      the DuckDB file (sdi, ier, eet, ai)
#   $BACKUP_DIR/ida_staging_<TAG>.dump     pg_dump -Fc of ida_staging
#                                          (ods, mart*, meta, mart_ai ...)
#
# WHAT IT DOES, IN ORDER
#   0. Safety checks: both backups exist and the dump is readable; no process
#      holds the DuckDB file; no Postgres session is running a statement.
#   1. SAFETY BACKUP of the state it is about to overwrite, in
#      $BACKUP_DIR/pre_reset_<timestamp>/ (full pg_dump + DuckDB copy + census).
#      This is where the rehearsal's evidence lives afterwards: restoring
#      ida_staging also rewinds meta.task_event_log / meta.sla_log / ... to
#      their baseline contents, so copy the numbers you need for the report
#      BEFORE running this with --confirm.
#   2. Postgres: pg_restore --clean --if-exists of the baseline dump, ANALYZE.
#   3. DuckDB: copy the baseline file over $DUCKDB_DIR/sdi_mart.duckdb, remove
#      a stale .wal.
#   4. Files: everything the rehearsal added is MOVED (not deleted) into
#      pre_reset_<timestamp>/removed/ -
#        landing/, archive/        *__gen_<period>*.csv, _DONE_ai_<period>.marker
#        stream_landing/, _archive stream_<period>_*.csv, _DONE_<period>.marker
#        marts/partitions/**       Year=Y/Month=M directories
#      where <period> / Y-M is LATER THAN the baseline period (2026-05).
#      Baseline and catch-up files (01..07 originals and every __gen_ month up
#      to 2026-05) stay exactly where they are.
#   5. Proof: ai_census.py snaps the platform and diffs it against the baseline
#      census. Exit code 0 only if there are 0 differences.
#
# WHAT IT NEVER TOUCHES
#   * Airflow's own metadata DB (SQLite, ~/airflow): DAG run history, pause
#     flags and the Asset event queue are NOT rewound. Pause ai_master and every
#     *_ingest / *_transform / eet_* DAG first (and stop the file watcher), or a
#     stale Asset event can start a transform on the freshly restored data.
#   * The baseline CSVs in data/, and anything in the repo.
#   * Anything outside the paths above. There is no --force and no way to
#     point it at another schema.
#
# Dry run is the default: it checks everything (backups, locks, sessions) and
# lists exactly which files and partitions would be moved, but changes nothing.
#
# Usage (Ubuntu / WSL):
#   bash ~/pipeline/scripts/ai_reset_to_baseline.sh                  # dry run
#   bash ~/pipeline/scripts/ai_reset_to_baseline.sh --confirm        # do it
#   ... --backup-tag pre_rehearsal_20261216_0212     (the default)
#   ... --baseline-period 2026-05                    (the default)
#   ... --census-baseline /path/census_before.json   (default:
#                                       $BACKUP_DIR/census_<TAG>.json)
#   ... --no-safety-backup     skip step 1 (only if the state is disposable)
#
# The baseline census is the snapshot taken AT the baseline:
#   python scripts/ai_census.py snap $BACKUP_DIR/census_<TAG>.json
# Without it the reset still runs, writes census_after_reset.json, and tells
# you the diff command; it cannot say VERIFIED on its own.
#
# Environment (the password is never in the file):
#   PGPASSWORD or IDA_PG_PASSWORD (one must be set)
#   PGHOST (localhost) PGPORT (5432) PGDATABASE (ida_staging) PGUSER (ida_user)
#   DUCKDB_DIR LANDING_DIR ARCHIVE_DIR STREAM_LANDING_DIR STREAM_ARCHIVE_DIR
#   BACKUP_DIR (/mnt/c/IDA-data/backups)  VENV_PY
# =====================================================================
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PGHOST="${PGHOST:-localhost}"
PGPORT="${PGPORT:-5432}"
PGDATABASE="${PGDATABASE:-ida_staging}"
PGUSER="${PGUSER:-ida_user}"
export PGPASSWORD="${PGPASSWORD:-${IDA_PG_PASSWORD:-}}"
: "${PGPASSWORD:?set PGPASSWORD (or IDA_PG_PASSWORD) before running}"

DUCKDB_DIR="${DUCKDB_DIR:-$HOME/pipeline/marts}"
DUCK="${DUCKDB_DIR}/sdi_mart.duckdb"
LANDING_DIR="${LANDING_DIR:-$HOME/pipeline/landing}"
ARCHIVE_DIR="${ARCHIVE_DIR:-$HOME/pipeline/archive}"
STREAM_LANDING_DIR="${STREAM_LANDING_DIR:-$HOME/pipeline/data/stream_landing}"
STREAM_ARCHIVE_DIR="${STREAM_ARCHIVE_DIR:-$HOME/pipeline/data/stream_archive}"
BACKUP_DIR="${BACKUP_DIR:-/mnt/c/IDA-data/backups}"
VENV_PY="${VENV_PY:-$HOME/ida-project/.venv/bin/python}"
[ -x "$VENV_PY" ] || VENV_PY="$(command -v python3 || command -v python)"

TAG="pre_rehearsal_20261216_0212"
BASELINE_PERIOD="2026-05"
CENSUS_BASELINE=""
CONFIRM=0
SAFETY_BACKUP=1

usage() {
  echo "usage: $(basename "$0") [--confirm] [--backup-tag TAG] [--baseline-period YYYY-MM]" >&2
  echo "                         [--census-baseline FILE] [--no-safety-backup]" >&2
}
while [ $# -gt 0 ]; do
  case "$1" in
    --confirm)          CONFIRM=1 ;;
    --no-safety-backup) SAFETY_BACKUP=0 ;;
    --backup-tag)       TAG="${2:?--backup-tag needs a value}"; shift ;;
    --baseline-period)  BASELINE_PERIOD="${2:?--baseline-period needs a value}"; shift ;;
    --census-baseline)  CENSUS_BASELINE="${2:?--census-baseline needs a value}"; shift ;;
    -h|--help)          usage; exit 0 ;;
    *) echo "unknown argument: $1" >&2; usage; exit 2 ;;
  esac
  shift
done
[[ "$BASELINE_PERIOD" =~ ^[0-9]{4}-[0-9]{2}$ ]] || {
  echo "--baseline-period must look like 2026-05" >&2; exit 2; }
[[ "$TAG" =~ ^[A-Za-z0-9_.-]+$ ]] || { echo "bad --backup-tag: $TAG" >&2; exit 2; }

BK_DUCK="${BACKUP_DIR}/sdi_mart_${TAG}.duckdb"
BK_DUMP="${BACKUP_DIR}/ida_staging_${TAG}.dump"
[ -n "$CENSUS_BASELINE" ] || CENSUS_BASELINE="${BACKUP_DIR}/census_${TAG}.json"
STAMP="$(date +%Y%m%d_%H%M%S)"
SAFE="${BACKUP_DIR}/pre_reset_${STAMP}"
REMOVED="${SAFE}/removed"

PSQL=(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -v ON_ERROR_STOP=1 -At)

die() { echo "ERROR: $*" >&2; exit 1; }

# ---- period helpers -------------------------------------------------------
# period_of <file name>  ->  prints YYYY-MM if the name carries a business
# period, nothing otherwise. Covers the four shapes the generators write:
#   05_pharmacy_sales_data__gen_2026-06.csv                    (landing)
#   05_pharmacy_sales_data__gen_2026-06.20261216T141947.csv    (archive)
#   stream_2026-06_0000_<epoch>.csv   and   _DONE_2026-06.marker   (stream)
#   _DONE_ai_2026-06.marker                                    (landing)
period_of() {
  local b="$1"
  if   [[ "$b" =~ __gen_([0-9]{4}-[0-9]{2})[._] ]];           then echo "${BASH_REMATCH[1]}"
  elif [[ "$b" =~ ^stream_([0-9]{4}-[0-9]{2})_ ]];            then echo "${BASH_REMATCH[1]}"
  elif [[ "$b" =~ ^_DONE_(ai_)?([0-9]{4}-[0-9]{2})\.marker$ ]]; then echo "${BASH_REMATCH[2]}"
  fi
}
# YYYY-MM strings sort correctly as text.
after_baseline() { [[ "$1" > "$BASELINE_PERIOD" ]]; }

# list_rehearsal_files <dir>  ->  full paths of files whose period is later
# than the baseline.
list_rehearsal_files() {
  local d="$1" f p
  [ -d "$d" ] || return 0
  for f in "$d"/*; do
    [ -f "$f" ] || continue
    p="$(period_of "$(basename "$f")")"
    if [ -n "$p" ] && after_baseline "$p"; then printf '%s\n' "$f"; fi
  done
}

# list_rehearsal_partitions  ->  Month=M directories later than the baseline
# under marts/partitions (Year=Y/Month=M, zero-padded or not).
list_rehearsal_partitions() {
  local d y m key
  [ -d "${DUCKDB_DIR}/partitions" ] || return 0
  while IFS= read -r d; do
    y="$(basename "$(dirname "$d")")"; y="${y#Year=}"
    m="$(basename "$d")";              m="${m#Month=}"
    [[ "$y" =~ ^[0-9]+$ && "$m" =~ ^[0-9]+$ ]] || continue
    key="$(printf '%04d-%02d' "$((10#$y))" "$((10#$m))")"
    if after_baseline "$key"; then printf '%s\n' "$d"; fi
  done < <(find "${DUCKDB_DIR}/partitions" -type d -name 'Month=*' | sort)
}

# move_into_removed <label> <root> <path...>   keeps the path relative to root.
move_into_removed() {
  local label="$1" root="$2" p rel; shift 2
  for p in "$@"; do
    rel="${p#"$root"/}"
    mkdir -p "${REMOVED}/${label}/$(dirname "$rel")"
    mv "$p" "${REMOVED}/${label}/${rel}"
  done
}

mapfile -t F_LANDING   < <(list_rehearsal_files "$LANDING_DIR")
mapfile -t F_ARCHIVE   < <(list_rehearsal_files "$ARCHIVE_DIR")
mapfile -t F_STREAM_L  < <(list_rehearsal_files "$STREAM_LANDING_DIR")
mapfile -t F_STREAM_A  < <(list_rehearsal_files "$STREAM_ARCHIVE_DIR")
mapfile -t F_PARTS     < <(list_rehearsal_partitions)

# ---- the plan -------------------------------------------------------------
show_list() {  # <title> <path...>
  local title="$1"; shift
  printf '    %-28s %s\n' "$title" "$#"
  local p; for p in "$@"; do [ -n "$p" ] && printf '        %s\n' "$p"; done
  return 0
}

cat <<PLAN

  AI reset to baseline (restore of a backup pair)
  ------------------------------------------------
  Baseline          : backup tag ${TAG}, business period ${BASELINE_PERIOD}
  Postgres          : ${PGUSER}@${PGHOST}:${PGPORT}/${PGDATABASE}
                      restore from ${BK_DUMP}
  DuckDB            : ${DUCK}
                      restore from ${BK_DUCK}
  Safety backup     : $([ "$SAFETY_BACKUP" -eq 1 ] && echo "${SAFE}/" || echo "SKIPPED (--no-safety-backup)")
  Census baseline   : ${CENSUS_BASELINE}

  Will MOVE (to ${REMOVED}/), periods after ${BASELINE_PERIOD} only:
PLAN
show_list "landing/"                 "${F_LANDING[@]}"
show_list "archive/"                 "${F_ARCHIVE[@]}"
show_list "stream_landing/"          "${F_STREAM_L[@]}"
show_list "stream_archive/"          "${F_STREAM_A[@]}"
show_list "marts/partitions/ Month="  "${F_PARTS[@]}"
cat <<PLAN

  Will NOT touch    Airflow metadata (run history, pause flags, Asset queue),
                    baseline / catch-up files up to ${BASELINE_PERIOD}, data/, the repo.
  Will REWIND       every meta.* table to its baseline content (the rehearsal's
                    task_event_log / sla_log / test_result_log rows). They are
                    kept in the safety backup; copy what the report needs first.

PLAN

# ---- step 0: checks (read-only, so they also run in the dry run) ----------
echo "[0] Checks ..."
[ -f "$BK_DUCK" ] && [ -f "$BK_DUMP" ] || {
  echo "  backup pair for tag '${TAG}' not found in ${BACKUP_DIR}:" >&2
  ls -1 "${BACKUP_DIR}"/ida_staging_*.dump 2>/dev/null | sed 's/^/    /' >&2 \
    || echo "    (no dumps there at all)" >&2
  die "pass --backup-tag with one of the tags above (or set BACKUP_DIR)"
}
pg_restore -l "$BK_DUMP" >/dev/null 2>&1 \
  || die "${BK_DUMP} is not a readable pg_dump -Fc archive"
echo "    backup pair present; dump readable"

"$VENV_PY" - "$DUCK" <<'PY' || die "cannot open ${DUCK} read-only: a transform (or another process) holds it. Stop Airflow / the DuckDB writers and retry."
import sys, duckdb
duckdb.connect(sys.argv[1], read_only=True).close()
PY
echo "    DuckDB file is free"

busy="$("${PSQL[@]}" -c "SELECT count(*) FROM pg_stat_activity
         WHERE datname = current_database() AND pid <> pg_backend_pid()
           AND state IN ('active','idle in transaction','idle in transaction (aborted)')")"
[ "$busy" = "0" ] || die "${busy} Postgres session(s) are running a statement on ${PGDATABASE} (an ingest or transform is active)"
echo "    no active Postgres sessions"

if pgrep -f "airflow (scheduler|dag-processor)" >/dev/null 2>&1 \
   || pgrep -f "file_watcher.py" >/dev/null 2>&1; then
  echo "    WARNING: the Airflow scheduler or the file watcher is running. Make sure"
  echo "             ai_master and all *_ingest / *_transform / eet_* DAGs are paused,"
  echo "             or a queued Asset event will start a transform on the restored data."
fi

if [ "$CONFIRM" -ne 1 ]; then
  echo
  echo "DRY RUN  (nothing was changed; re-run with --confirm to do it)"
  exit 0
fi

# ---- census helpers (the census reads its settings from the environment) --
export IDA_PG_HOST="$PGHOST" IDA_PG_PORT="$PGPORT" IDA_PG_DB="$PGDATABASE"
export IDA_PG_USER="$PGUSER" IDA_PG_PASSWORD="$PGPASSWORD"
export DUCKDB_DIR LANDING_DIR ARCHIVE_DIR STREAM_LANDING_DIR

# ---- step 1: safety backup ------------------------------------------------
if [ "$SAFETY_BACKUP" -eq 1 ]; then
  echo "[1/5] Safety backup of the current state -> ${SAFE}/ ..."
  mkdir -p "$SAFE"
  pg_dump -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -Fc -f "${SAFE}/ida_staging.dump"
  cp "$DUCK" "${SAFE}/sdi_mart.duckdb"
  [ -f "${DUCK}.wal" ] && cp "${DUCK}.wal" "${SAFE}/sdi_mart.duckdb.wal"
  "$VENV_PY" "$REPO/scripts/ai_census.py" snap "${SAFE}/census_before_reset.json" \
    || echo "    (census of the current state failed; the backups above are still good)"
else
  echo "[1/5] Safety backup SKIPPED (--no-safety-backup)"
  mkdir -p "$SAFE"          # still needed for the moved files
fi

# ---- step 2: Postgres -----------------------------------------------------
echo "[2/5] Postgres: pg_restore --clean from ${BK_DUMP} ..."
RESTORE_LOG="${SAFE}/pg_restore.log"
set +e
pg_restore -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" \
           --clean --if-exists --no-owner -j 4 "$BK_DUMP" 2>"$RESTORE_LOG"
rc=$?
set -e
if [ "$rc" -ne 0 ]; then
  echo "    pg_restore exited ${rc}; last lines of ${RESTORE_LOG}:"
  tail -n 8 "$RESTORE_LOG" | sed 's/^/      /'
  echo "    (a nonzero exit is often only 'errors ignored on restore'; the census"
  echo "     below is the judge of whether the restore is complete)"
fi
"${PSQL[@]}" -c "ANALYZE" >/dev/null
echo "    restored and analysed"

# ---- step 3: DuckDB -------------------------------------------------------
echo "[3/5] DuckDB: restore ${BK_DUCK} ..."
cp "$BK_DUCK" "${DUCK}.restoring"
rm -f "${DUCK}.wal"
mv -f "${DUCK}.restoring" "$DUCK"
echo "    ${DUCK} replaced"

# ---- step 4: files --------------------------------------------------------
echo "[4/5] Moving rehearsal files aside -> ${REMOVED}/ ..."
[ "${#F_LANDING[@]}"  -gt 0 ] && [ -n "${F_LANDING[0]}"  ] && move_into_removed landing        "$LANDING_DIR"        "${F_LANDING[@]}"
[ "${#F_ARCHIVE[@]}"  -gt 0 ] && [ -n "${F_ARCHIVE[0]}"  ] && move_into_removed archive        "$ARCHIVE_DIR"        "${F_ARCHIVE[@]}"
[ "${#F_STREAM_L[@]}" -gt 0 ] && [ -n "${F_STREAM_L[0]}" ] && move_into_removed stream_landing  "$STREAM_LANDING_DIR" "${F_STREAM_L[@]}"
[ "${#F_STREAM_A[@]}" -gt 0 ] && [ -n "${F_STREAM_A[0]}" ] && move_into_removed stream_archive  "$STREAM_ARCHIVE_DIR" "${F_STREAM_A[@]}"
[ "${#F_PARTS[@]}"    -gt 0 ] && [ -n "${F_PARTS[0]}"    ] && move_into_removed partitions      "${DUCKDB_DIR}/partitions" "${F_PARTS[@]}"
echo "    done"

# ---- step 5: proof --------------------------------------------------------
echo "[5/5] Census after reset ..."
AFTER="${SAFE}/census_after_reset.json"
"$VENV_PY" "$REPO/scripts/ai_census.py" snap "$AFTER"

echo
if [ -f "$CENSUS_BASELINE" ]; then
  if "$VENV_PY" "$REPO/scripts/ai_census.py" diff "$CENSUS_BASELINE" "$AFTER"; then
    echo
    echo "RESET VERIFIED: the census matches the baseline on every table (0 differences)."
    echo "Safety backup and moved files: ${SAFE}/"
    echo "Next: unpause the DAGs you paused, then start the rehearsal."
  else
    echo
    echo "RESET NOT VERIFIED: the census differs from the baseline (see above)." >&2
    echo "Nothing was lost: the pre-reset state is in ${SAFE}/" >&2
    exit 1
  fi
else
  echo "Reset done, but there is no baseline census at ${CENSUS_BASELINE}, so it"
  echo "cannot be verified here. Compare against a snapshot taken at the baseline:"
  echo "  python scripts/ai_census.py diff <baseline.json> ${AFTER}"
  echo "Safety backup and moved files: ${SAFE}/"
  exit 3
fi
