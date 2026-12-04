#!/usr/bin/env bash
# Creates the pipeline tables in ida_staging as ida_user (no sudo needed).
# Run after setup_wsl_admin.sh:  bash ~/pipeline/scripts/setup_pipeline_db.sh
# Safe to run more than once (every file is IF NOT EXISTS).
set -euo pipefail
export PGPASSWORD=ida_pass
for f in 01_meta_tables 02_ods_tables 03_rejected_rows 04_query_storage_meta 05_generation_log 06_ods_indexes; do
  echo "==> $f.sql"
  psql -v ON_ERROR_STOP=1 -q -h localhost -U ida_user -d ida_staging -f "$HOME/pipeline/sql/postgres/$f.sql"
done
mkdir -p /mnt/c/IDA-data/{landing,archive,marts,backups,airflow/logs}
echo "==> Tables ready; runtime folders are in C:\\IDA-data"
