#!/usr/bin/env bash
# WBS 1.3.1 / 1.3.2: the steps that need admin rights in WSL Ubuntu.
# Run from an Ubuntu terminal:  sudo -E bash ~/pipeline/scripts/setup_wsl_admin.sh
# (note -E, so the two passwords below reach the sudo environment).
# Safe to run more than once. Two Postgres logins are created:
#   ida_user   -> owns database ida_staging (pipeline writes); IDA_PG_PASSWORD
#   bi_reader  -> read-only, used by Grafana and Power BI;     IDA_BI_PASSWORD
# Both passwords MUST be exported before running this script - the script
# refuses to run with defaults, so no password ever lives in the repo.
# See config/pg_dsn.example.
set -euo pipefail
: "${IDA_PG_PASSWORD:?set IDA_PG_PASSWORD (ida_user) before running; see config/pg_dsn.example}"
: "${IDA_BI_PASSWORD:?set IDA_BI_PASSWORD (bi_reader) before running; see config/pg_dsn.example}"

if [ "$(id -u)" -ne 0 ] || [ -z "${SUDO_USER:-}" ]; then
  echo "Run this with sudo from your normal Ubuntu user." >&2
  exit 1
fi

REPO="$(getent passwd "$SUDO_USER" | cut -d: -f6)/pipeline"
cd /tmp

echo "==> Installing packages"
apt-get update -y
DEBIAN_FRONTEND=noninteractive apt-get install -y \
  python3-venv python3-dev build-essential libpq-dev postgresql postgresql-contrib

echo "==> Starting Postgres"
systemctl enable --now postgresql

as_pg() { runuser -u postgres -- psql -v ON_ERROR_STOP=1 "$@"; }

echo "==> Creating ida_user, bi_reader and ida_staging"
# Passwords are passed to psql as :'variables', NEVER baked into the SQL text,
# so they stay out of the postgres server log (which may echo the script).
as_pg -d postgres \
  -v ida_pw="$IDA_PG_PASSWORD" \
  -v bi_pw="$IDA_BI_PASSWORD" <<'SQL'
SELECT 'CREATE ROLE ida_user LOGIN'
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ida_user') \gexec
ALTER ROLE ida_user LOGIN PASSWORD :'ida_pw';
SELECT 'CREATE ROLE bi_reader LOGIN'
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bi_reader') \gexec
ALTER ROLE bi_reader LOGIN PASSWORD :'bi_pw';
SELECT 'CREATE DATABASE ida_staging OWNER ida_user'
 WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'ida_staging') \gexec
SQL

echo "==> Schemas and BI grants (sql/postgres/00_bi_access.sql)"
as_pg -d ida_staging < "$REPO/sql/postgres/00_bi_access.sql"

echo "==> Done. Next, as your normal user: bash ~/pipeline/scripts/setup_pipeline_db.sh"
