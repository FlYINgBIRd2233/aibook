-- Schema additions for tiered male tag management and separated raw sources.
-- Existing 6 tier1, 51 tier2, 522 concepts and all relations are retained.
CREATE TABLE IF NOT EXISTS standard_feature_source_tags (
 source_tag_id INTEGER PRIMARY KEY,
 source_type TEXT NOT NULL CHECK(source_type IN ('author_self_tag','platform_original_tag')),
 work_pk INTEGER NOT NULL REFERENCES works(work_pk),
 platform TEXT NOT NULL,
 raw_tag TEXT NOT NULL,
 ordinal INTEGER NOT NULL DEFAULT 0,
 source_field TEXT NOT NULL DEFAULT '',
 evidence_start INTEGER,
 evidence_end INTEGER,
 mapped_tier2_id TEXT REFERENCES standard_feature_tier2_categories(tier2_id),
 standard_concept_id TEXT REFERENCES standard_feature_concepts(standard_concept_id),
 mapping_status TEXT NOT NULL DEFAULT 'unmapped' CHECK(mapping_status IN ('unmapped','mapped','pending')),
 created_at TEXT NOT NULL,
 UNIQUE(source_type,work_pk,raw_tag,ordinal,source_field)
);
CREATE INDEX IF NOT EXISTS idx_std_source_tags_type ON standard_feature_source_tags(source_type,platform,work_pk);
CREATE TABLE IF NOT EXISTS standard_feature_tag_candidates (
 candidate_id TEXT PRIMARY KEY,
 level TEXT NOT NULL CHECK(level IN ('tier2','tier3')),
 name TEXT NOT NULL,
 description TEXT NOT NULL DEFAULT '',
 tier1_id TEXT REFERENCES standard_feature_tier1_categories(tier1_id),
 tier2_id TEXT REFERENCES standard_feature_tier2_categories(tier2_id),
 applicability_genres TEXT NOT NULL DEFAULT '[]',
 proposed_source TEXT NOT NULL CHECK(proposed_source IN ('human','ai_proposed_tag','author_self_tag','platform_original_tag')),
 evidence_text TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
 promoted_id TEXT,
 created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL,
 CHECK((level='tier2' AND tier1_id IS NOT NULL AND tier2_id IS NULL) OR
       (level='tier3' AND tier1_id IS NULL AND tier2_id IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_std_tag_candidate_review ON standard_feature_tag_candidates(status,level);
CREATE TABLE IF NOT EXISTS standard_feature_tag_audit_log (
 audit_id INTEGER PRIMARY KEY,
 target_type TEXT NOT NULL,
 target_id TEXT NOT NULL,
 action TEXT NOT NULL,
 old_value TEXT NOT NULL DEFAULT '{}',
 new_value TEXT NOT NULL DEFAULT '{}',
 reviewer TEXT NOT NULL DEFAULT 'admin',
 created_at TEXT NOT NULL
);
