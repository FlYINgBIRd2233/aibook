-- Reversible schema rollback; this drops provenance columns, not tag rows.
BEGIN IMMEDIATE;
ALTER TABLE standard_feature_source_tags DROP COLUMN detection_confidence;
ALTER TABLE standard_feature_source_tags DROP COLUMN detection_method;
ALTER TABLE standard_feature_source_tags DROP COLUMN block_end;
ALTER TABLE standard_feature_source_tags DROP COLUMN block_start;
ALTER TABLE standard_feature_source_tags DROP COLUMN original_item;
ALTER TABLE standard_feature_source_tags DROP COLUMN original_block;
COMMIT;
