-- Add a curator-only description without replacing the author's source text.
ALTER TABLE standard_feature_source_tags
    ADD COLUMN review_description TEXT NOT NULL DEFAULT '';
