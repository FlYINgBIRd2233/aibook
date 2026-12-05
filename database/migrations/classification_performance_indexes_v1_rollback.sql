-- Rollback for classification_performance_indexes_v1.sql.
-- This file was validated only against an isolated database copy.
-- Do not apply to the formal database without separate authorization.
DROP INDEX IF EXISTS idx_appearances_identity_latest;
DROP INDEX IF EXISTS idx_rank_appearances_work_channel;
DROP INDEX IF EXISTS idx_rank_appearances_work_latest;
