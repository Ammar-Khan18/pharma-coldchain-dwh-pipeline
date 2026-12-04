-- =====================================================================
-- 11_query_storage_ier.sql  —  Milestone 3: tag the observability tables with
-- the mart they describe. Run as ida_user. Safe to re-run.
--
-- WHY
-- Phase 1 (SDI) and Phase 2 (IER) share meta.query_log, meta.storage_snapshot
-- and meta.generation_log. Without a mart column the Grafana panels and the
-- report would mix a Phase-1 benchmark with a Phase-2 one and the "before vs
-- after" numbers would be meaningless. Every existing row IS Phase 1, which is
-- why the default is 'sdi' - that makes the migration additive: nothing is
-- rewritten, no Phase-1 code has to change, and the existing panels keep
-- working unchanged (they just start filtering on a column that is 'sdi' for
-- every row they already had).
--
-- meta.generation_log already got its mart column in 08_generation_log_ier.sql.
--
-- Also widens the storage_snapshot layer CHECK to allow 'parquet', so the
-- Parquet partition footprint can be measured as its own layer instead of being
-- filed under 'duckdb'.
--
-- Ubuntu (WSL):
--   PGPASSWORD=ida_pass psql -h localhost -U ida_user -d ida_staging -f ~/pipeline/sql/postgres/11_query_storage_ier.sql
-- =====================================================================

ALTER TABLE meta.query_log
    ADD COLUMN IF NOT EXISTS mart TEXT NOT NULL DEFAULT 'sdi';
ALTER TABLE meta.storage_snapshot
    ADD COLUMN IF NOT EXISTS mart TEXT NOT NULL DEFAULT 'sdi';

CREATE INDEX IF NOT EXISTS ix_query_log_mart        ON meta.query_log (mart, executed_at);
CREATE INDEX IF NOT EXISTS ix_storage_snapshot_mart ON meta.storage_snapshot (mart, snapshot_at);

-- Allow layer = 'parquet' as well (ods / meta / mart / duckdb were the only ones).
ALTER TABLE meta.storage_snapshot DROP CONSTRAINT IF EXISTS storage_snapshot_layer_check;
ALTER TABLE meta.storage_snapshot DROP CONSTRAINT IF EXISTS storage_snapshot_layer_chk;
ALTER TABLE meta.storage_snapshot
    ADD CONSTRAINT storage_snapshot_layer_chk
    CHECK (layer IN ('ods', 'meta', 'mart', 'duckdb', 'parquet'));
