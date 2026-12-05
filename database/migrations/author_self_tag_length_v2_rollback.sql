-- Take a fresh SQLite backup before rollback. raw_tag/source rows are retained.
BEGIN IMMEDIATE;
DROP INDEX IF EXISTS idx_std_source_tag_candidate_level;
ALTER TABLE standard_feature_source_tags DROP COLUMN review_status;
ALTER TABLE standard_feature_source_tags DROP COLUMN candidate_level;
ALTER TABLE standard_feature_source_tags DROP COLUMN character_type;
ALTER TABLE standard_feature_source_tags DROP COLUMN character_count;
ALTER TABLE standard_feature_source_tags DROP COLUMN other_char_count;
ALTER TABLE standard_feature_source_tags DROP COLUMN chinese_char_count;
ALTER TABLE standard_feature_source_tags DROP COLUMN normalized_text;
COMMIT;
