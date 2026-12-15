-- =====================================================================
-- 18_meta_ai.sql — Milestone 5 observability tables and column widenings.
-- Run once as ida_user; safe to re-run.
--
--   PGPASSWORD=<db-password> psql -h localhost -U ida_user -d ida_staging \
--       -f ~/pipeline/sql/postgres/18_meta_ai.sql
--
-- Why these tables exist at all: Grafana reads Postgres, but Airflow's own
-- metadata database on this install is SQLite (sql_alchemy_conn =
-- sqlite:////home/lenovo/airflow/airflow.db), which Grafana cannot query.
-- Every run-level fact a DE dashboard needs therefore has to be written into
-- meta.* by the DAGs themselves.
--
-- Column lists match the Orchestration sheet, section 5, of
-- Milestone-5-Deliverables/Milestone.5.AI.DWH.Excel.xlsx.
-- =====================================================================

-- ---------------------------------------------------------------------
-- meta.task_event_log — one row per task attempt, written by the
-- on_failure / on_retry / on_success callbacks in dags/ida_dag_utils.py.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS meta.task_event_log (
    task_event_id   BIGSERIAL PRIMARY KEY,
    dag_id          TEXT NOT NULL,
    task_id         TEXT NOT NULL,
    run_id          TEXT,
    try_number      INTEGER,
    state           TEXT NOT NULL
                    CHECK (state IN ('SUCCESS', 'FAILED', 'UP_FOR_RETRY', 'SKIPPED')),
    started_at      TIMESTAMPTZ,
    ended_at        TIMESTAMPTZ,
    duration_sec    NUMERIC(12,3),
    pool            TEXT,
    mart            TEXT,
    period          TEXT,
    notes           TEXT,
    logged_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_task_event_log_dag
    ON meta.task_event_log (dag_id, logged_at DESC);
CREATE INDEX IF NOT EXISTS ix_task_event_log_state
    ON meta.task_event_log (state, logged_at DESC);

-- ---------------------------------------------------------------------
-- meta.dag_run_log — one row per finished DAG run, written by the
-- finish task of each DAG.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS meta.dag_run_log (
    dag_run_log_id  BIGSERIAL PRIMARY KEY,
    dag_id          TEXT NOT NULL,
    run_id          TEXT NOT NULL,
    state           TEXT NOT NULL
                    CHECK (state IN ('SUCCESS', 'FAILED')),
    started_at      TIMESTAMPTZ,
    ended_at        TIMESTAMPTZ,
    duration_sec    NUMERIC(12,3),
    tasks_total     INTEGER,
    tasks_succeeded INTEGER,
    tasks_failed    INTEGER,
    tasks_retried   INTEGER,
    mart            TEXT,
    period          TEXT,
    logged_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (dag_id, run_id)
);
CREATE INDEX IF NOT EXISTS ix_dag_run_log_dag
    ON meta.dag_run_log (dag_id, started_at DESC);

-- ---------------------------------------------------------------------
-- meta.sla_log — one row per SLA check, written by the check_sla task and
-- by the DeadlineAlert callback on ai_master.
--   scope 'dag'       -> whole DAG run duration vs threshold
--   scope 'task'      -> one task's duration vs threshold
--   scope 'freshness' -> now() - last loaded business date, per source
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS meta.sla_log (
    sla_log_id      BIGSERIAL PRIMARY KEY,
    checked_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    scope           TEXT NOT NULL
                    CHECK (scope IN ('dag', 'task', 'freshness')),
    target          TEXT NOT NULL,          -- dag_id, dag_id.task_id, or source name
    threshold_sec   NUMERIC(12,3),
    actual_sec      NUMERIC(12,3),
    breached        BOOLEAN NOT NULL,
    mart            TEXT,
    period          TEXT,
    notes           TEXT
);
CREATE INDEX IF NOT EXISTS ix_sla_log_breached
    ON meta.sla_log (breached, checked_at DESC);

-- ---------------------------------------------------------------------
-- meta.query_log — the AI query layer runs the same logical question three
-- ways, so the existing `optimized` BOOLEAN is not enough to tell them apart.
-- ---------------------------------------------------------------------
ALTER TABLE meta.query_log
    ADD COLUMN IF NOT EXISTS variant TEXT;   -- 'naive' | 'drill_across' | 'agg'

-- ---------------------------------------------------------------------
-- meta.generation_log — the AI generator runs seven threads, so one row per
-- source file is no longer enough to describe a run.
-- ---------------------------------------------------------------------
ALTER TABLE meta.generation_log ADD COLUMN IF NOT EXISTS thread        TEXT;
ALTER TABLE meta.generation_log ADD COLUMN IF NOT EXISTS files_written INTEGER;
ALTER TABLE meta.generation_log ADD COLUMN IF NOT EXISTS sim_days      INTEGER;
ALTER TABLE meta.generation_log ADD COLUMN IF NOT EXISTS wall_sec      NUMERIC(12,3);
ALTER TABLE meta.generation_log ADD COLUMN IF NOT EXISTS rows_per_sec  NUMERIC(12,2);
ALTER TABLE meta.generation_log ADD COLUMN IF NOT EXISTS scenarios     TEXT;

-- ---------------------------------------------------------------------
-- Widen the `mart` CHECK constraints so 'ai' and 'ai_catchup' are accepted.
-- 'ai_catchup' labels the three IER months and the one EET stream month that
-- Milestone 5 generated to bring every source onto the common calendar; it is
-- part of the baseline and ai_reset_to_baseline.sh must not remove it.
-- storage_snapshot.mart and query_log.mart carry no CHECK constraint.
-- ---------------------------------------------------------------------
ALTER TABLE meta.generation_log DROP CONSTRAINT IF EXISTS generation_log_mart_chk;
ALTER TABLE meta.generation_log ADD  CONSTRAINT generation_log_mart_chk
    CHECK (mart IN ('sdi', 'ier', 'eet', 'ai', 'ai_catchup'));

ALTER TABLE meta.stream_log DROP CONSTRAINT IF EXISTS stream_log_mart_chk;
ALTER TABLE meta.stream_log ADD  CONSTRAINT stream_log_mart_chk
    CHECK (mart IN ('sdi', 'ier', 'eet', 'ai', 'ai_catchup'));

-- ---------------------------------------------------------------------
-- Grafana reads these as bi_reader.
-- ---------------------------------------------------------------------
GRANT SELECT ON meta.task_event_log, meta.dag_run_log, meta.sla_log TO bi_reader;
