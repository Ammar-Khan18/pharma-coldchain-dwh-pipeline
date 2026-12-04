-- =====================================================================
-- 08_generation_log_ier.sql  —  tag meta.generation_log by mart (Milestone 3)
-- File: sql/postgres/08_generation_log_ier.sql    Run as ida_user. Safe to re-run.
--
-- Phase 2 adds a SECOND generator (generator/ier_generate.py) that writes the
-- 02 / 03 / 04 files, so every refresh row now has to say WHICH mart it fed.
-- Purely additive and backward compatible:
--   * mart defaults to 'sdi', so every existing Phase-1 row keeps its meaning
--     and generator/generate.py keeps working without a change;
--   * notes is free text (which lots were carried forward, which rules the
--     deliberately-bad rows break).
--
-- Ubuntu (WSL):
--   PGPASSWORD=ida_pass psql -h localhost -U ida_user -d ida_staging -f ~/pipeline/sql/postgres/08_generation_log_ier.sql
-- =====================================================================

ALTER TABLE meta.generation_log ADD COLUMN IF NOT EXISTS mart  TEXT NOT NULL DEFAULT 'sdi';
ALTER TABLE meta.generation_log ADD COLUMN IF NOT EXISTS notes TEXT;

CREATE INDEX IF NOT EXISTS ix_generation_log_mart ON meta.generation_log (mart, period);

GRANT SELECT ON meta.generation_log TO bi_reader;
