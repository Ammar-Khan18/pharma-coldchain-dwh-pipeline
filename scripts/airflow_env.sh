# Source this before using Airflow:  source ~/pipeline/scripts/airflow_env.sh
#
# Everything the pipeline reads or writes lives under the repo itself
# (~/pipeline, a symlink to the Windows checkout):
#   landing/  archive/  marts/ (the DuckDB file)  data/stream_landing/
# Only Airflow's own SQLite metadata DB, its logs and the Python venv stay in
# Ubuntu, because SQLite locking and Python imports are unreliable/slow on
# /mnt/c and /mnt/d.
#
# Milestone 5 note: this script used to export a C:\IDA-data layout
# (DUCKDB_DIR=/mnt/c/IDA-data/marts and so on) that no longer exists on this
# machine -- the pipeline has been running on the ~/pipeline defaults baked
# into transform/transform_lib.py, ingestion/*.py and the DAGs. Sourcing the
# old version made every transform fail with
#   IO Error: Cannot open file ".../IDA-data/marts/sdi_mart.duckdb"
# because it redirected DUCKDB_DIR at an empty folder. The exports below now
# match those defaults, so sourcing this file changes nothing but the Airflow
# settings.
export PIPELINE_HOME="${PIPELINE_HOME:-$HOME/pipeline}"
export AIRFLOW_HOME="$HOME/airflow"
export AIRFLOW__CORE__DAGS_FOLDER="$PIPELINE_HOME/dags"
export AIRFLOW__CORE__LOAD_EXAMPLES=False
export AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_USERS="admin:admin"

# Pipeline locations (identical to the in-code defaults) and the Postgres login.
# Each one can be overridden before sourcing (e.g. in ~/.bashrc) on a machine
# that keeps its data outside the repo, such as DUCKDB_DIR=/mnt/c/IDA-data/marts.
export DUCKDB_DIR="${DUCKDB_DIR:-$PIPELINE_HOME/marts}"
export LANDING_DIR="${LANDING_DIR:-$PIPELINE_HOME/landing}"
export ARCHIVE_DIR="${ARCHIVE_DIR:-$PIPELINE_HOME/archive}"
export STREAM_LANDING_DIR="${STREAM_LANDING_DIR:-$PIPELINE_HOME/data/stream_landing}"

# Credentials come from the environment, never from the repo. Set IDA_PG_PASSWORD
# in your shell (or ~/.bashrc, which is not tracked) before sourcing this file.
# IDA_BI_PASSWORD is the read-only bi_reader login used by Grafana and Power BI;
# it is optional here (the pipeline does not need it) but conventional to set
# alongside IDA_PG_PASSWORD. See config/pg_dsn.example.
: "${IDA_PG_PASSWORD:?set IDA_PG_PASSWORD before sourcing (see config/pg_dsn.example)}"
export IDA_PG_DSN="host=localhost port=5432 dbname=ida_staging user=ida_user password=$IDA_PG_PASSWORD"

# Airflow connection + variables (WBS 1.3.4), supplied as environment variables.
export AIRFLOW_CONN_IDA_POSTGRES="postgresql://ida_user:$IDA_PG_PASSWORD@localhost:5432/ida_staging"
export AIRFLOW_VAR_DUCKDB_DIR="$DUCKDB_DIR"
export AIRFLOW_VAR_LANDING_DIR="$LANDING_DIR"
export AIRFLOW_VAR_ARCHIVE_DIR="$ARCHIVE_DIR"

# Never let Python write .pyc next to the sources: the repo is on DrvFS, where
# mtime-based invalidation is unreliable and Airflow can run a stale DAG.
export PYTHONDONTWRITEBYTECODE=1

# The project venv. (This used to point at ~/airflow-venv, which does not exist
# on this machine, so the last line of the script always failed.)
# Override with IDA_VENV (e.g. in ~/.bashrc) if your venv lives elsewhere; the
# second default covers machines set up before Milestone 5 (~/airflow-venv).
IDA_VENV="${IDA_VENV:-$HOME/ida-project/.venv}"
[ -f "$IDA_VENV/bin/activate" ] || IDA_VENV="$HOME/airflow-venv"
. "$IDA_VENV/bin/activate"
