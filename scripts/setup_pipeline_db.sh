#!/usr/bin/env bash
# Creates the pipeline tables in ida_staging as ida_user (no sudo needed).
# Run after setup_wsl_admin.sh:  bash ~/pipeline/scripts/setup_pipeline_db.sh
# Safe to run more than once (every file is IF NOT EXISTS).
set -euo pipefail
: "${IDA_PG_PASSWORD:?set IDA_PG_PASSWORD before running (see config/pg_dsn.example)}"
export PGPASSWORD="$IDA_PG_PASSWORD"
# Every phase's migrations, in order. Each file is IF NOT EXISTS / idempotent,
# so re-running is safe. Phase 2 = 08-11, Phase 3 = 12-15, Phase 4 = 16-19.
for f in 01_meta_tables 02_ods_tables 03_rejected_rows 04_query_storage_meta 05_generation_log 06_ods_indexes 07_bi_views \
         08_generation_log_ier 09_ods_ier_tables 10_bi_views_ier 11_query_storage_ier \
         12_ods_iot 13_mart_eet_access 14_bi_views_eet 15_eet_excursion_alert \
         16_mart_ai_access 17_bi_views_ai 18_meta_ai 19_meta_test_results; do
  echo "==> $f.sql"
  psql -v ON_ERROR_STOP=1 -q -h localhost -U ida_user -d ida_staging -f "$HOME/pipeline/sql/postgres/$f.sql"
done
mkdir -p /mnt/c/IDA-data/{landing,archive,marts,backups,airflow/logs}
echo "==> Tables ready; runtime folders are in C:\\IDA-data"
