#!/usr/bin/env bash
# WBS 1.3.1: create the venv, install Airflow with its constraints file, init the DB.
# Run from an Ubuntu terminal, after setup_wsl_admin.sh:  bash scripts/setup_airflow.sh
set -euo pipefail

AIRFLOW_VERSION=3.4.0
PYTHON_VERSION="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
CONSTRAINTS="https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-${PYTHON_VERSION}.txt"

[ -d "$HOME/airflow-venv" ] || python3 -m venv "$HOME/airflow-venv"
# shellcheck disable=SC1091
. "$HOME/pipeline/scripts/airflow_env.sh"

pip install --upgrade pip
pip install "apache-airflow[postgres]==${AIRFLOW_VERSION}" --constraint "$CONSTRAINTS"
pip install duckdb

airflow db migrate
airflow version
