# Source this before using Airflow:  source ~/pipeline/scripts/airflow_env.sh
#
# Files you create or look at live on Windows under C:\IDA-data (/mnt/c/IDA-data):
#   landing/  archive/  marts/ (DuckDB)  backups/ (pg_dump)  airflow/logs/
# Only Airflow's own SQLite metadata DB and the Python venv stay in Ubuntu,
# because SQLite locking and Python imports are unreliable/slow on /mnt/c.
export IDA_DATA=/mnt/c/IDA-data
export AIRFLOW_HOME="$HOME/airflow"
export AIRFLOW__CORE__DAGS_FOLDER="$HOME/pipeline/dags"
export AIRFLOW__CORE__LOAD_EXAMPLES=False
export AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_USERS="admin:admin"
export AIRFLOW__LOGGING__BASE_LOG_FOLDER="$IDA_DATA/airflow/logs"

# Pipeline locations and the Postgres login (read by the DAGs and helper modules).
export DUCKDB_DIR="$IDA_DATA/marts"
export LANDING_DIR="$IDA_DATA/landing"
export ARCHIVE_DIR="$IDA_DATA/archive"
export IDA_PG_DSN="host=localhost port=5432 dbname=ida_staging user=ida_user password=ida_pass"

# Airflow connection + variables (WBS 1.3.4), supplied as environment variables.
export AIRFLOW_CONN_IDA_POSTGRES="postgresql://ida_user:ida_pass@localhost:5432/ida_staging"
export AIRFLOW_VAR_DUCKDB_DIR="$DUCKDB_DIR"
export AIRFLOW_VAR_LANDING_DIR="$LANDING_DIR"
export AIRFLOW_VAR_ARCHIVE_DIR="$ARCHIVE_DIR"

. "$HOME/airflow-venv/bin/activate"
