-- Additive author_self_tag metadata. Existing raw_tag remains the source text.
CREATE INDEX IF NOT EXISTS idx_std_source_tag_candidate_level
 ON standard_feature_source_tags(source_type,candidate_level,review_status,platform);
