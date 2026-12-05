-- NovelScope classification read-path indexes (SQLite).
-- This file was validated only against an isolated database copy.
-- Do not apply to the formal database without separate authorization.
CREATE INDEX IF NOT EXISTS idx_appearances_identity_latest
    ON appearances(platform, json_extract(normalized_json, '$.work_id'), appearance_id DESC);

CREATE INDEX IF NOT EXISTS idx_rank_appearances_work_channel
    ON rank_appearances(work_pk, channel);

CREATE INDEX IF NOT EXISTS idx_rank_appearances_work_latest
    ON rank_appearances(work_pk, (captured_at IS NOT NULL) DESC, captured_at DESC, rank_appearance_id DESC);
