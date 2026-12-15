-- =====================================================================
-- 19_meta_test_results.sql — Milestone 5: data-test results in Postgres.
-- Safe to re-run. Applied automatically by ida_dag_utils.log_test_results()
-- the first time a transform logs its tests, and can be run by hand:
--
--   psql -h 127.0.0.1 -U ida_user -d ida_staging \
--       -f ~/pipeline/sql/postgres/19_meta_test_results.sql
--
-- Why: every transform (sdi 20, ier 25, eet 8, ai 16 tests) only PRINTED its
-- test results into the Airflow task log, which Grafana cannot read. The
-- unified DE observability dashboard needs "data-quality tests pass % per
-- mart", so each data_tests task now also writes one row per test here.
-- meta.dq_log is a different thing: it counts rows rejected/warned by the
-- R-rules during validation, not the post-build data tests.
-- =====================================================================

CREATE TABLE IF NOT EXISTS meta.test_result_log (
    test_result_id  BIGSERIAL PRIMARY KEY,
    logged_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    etl_batch_id    TEXT,
    mart            TEXT NOT NULL,          -- sdi | ier | eet | ai
    test_id         TEXT,                   -- e.g. AI-T6; NULL where a mart names tests only
    test_name       TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('PASS', 'FAIL', 'INFO', 'WARN')),
    detail          TEXT
);

CREATE INDEX IF NOT EXISTS ix_test_result_log_mart
    ON meta.test_result_log (mart, logged_at);

GRANT SELECT ON meta.test_result_log TO bi_reader;
