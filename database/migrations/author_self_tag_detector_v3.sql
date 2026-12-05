-- Add provenance for structured author_self_tag block detection.
-- Apply with scripts/migrate_author_self_tag_detector_v3.py.
ALTER TABLE standard_feature_source_tags ADD COLUMN original_block TEXT NOT NULL DEFAULT '';
ALTER TABLE standard_feature_source_tags ADD COLUMN original_item TEXT NOT NULL DEFAULT '';
ALTER TABLE standard_feature_source_tags ADD COLUMN block_start INTEGER;
ALTER TABLE standard_feature_source_tags ADD COLUMN block_end INTEGER;
ALTER TABLE standard_feature_source_tags ADD COLUMN detection_method TEXT NOT NULL DEFAULT '';
ALTER TABLE standard_feature_source_tags ADD COLUMN detection_confidence TEXT NOT NULL DEFAULT '';
