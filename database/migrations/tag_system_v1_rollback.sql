-- Rollback for tag_system_v1. Run only after taking a fresh database backup.
-- This removes the new source/candidate/audit tables and added nullable/defaulted
-- taxonomy columns. It does not touch existing concepts, relations, evidence,
-- tier1/tier2 rows, or feature_original_tags.
BEGIN IMMEDIATE;
DROP TABLE IF EXISTS standard_feature_tag_audit_log;
DROP TABLE IF EXISTS standard_feature_tag_candidates;
DROP TABLE IF EXISTS standard_feature_source_tags;
ALTER TABLE standard_feature_concepts DROP COLUMN applicability_genres;
ALTER TABLE standard_feature_concepts DROP COLUMN review_status;
ALTER TABLE standard_feature_concepts DROP COLUMN source_type;
ALTER TABLE standard_feature_concepts DROP COLUMN description;
ALTER TABLE standard_feature_tier2_categories DROP COLUMN updated_at;
ALTER TABLE standard_feature_tier2_categories DROP COLUMN review_status;
ALTER TABLE standard_feature_tier1_categories DROP COLUMN description;
ALTER TABLE standard_feature_tier1_categories DROP COLUMN review_status;
COMMIT;
