BEGIN IMMEDIATE;
ALTER TABLE standard_feature_source_tags DROP COLUMN review_description;
COMMIT;
