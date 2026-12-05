BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS author_description_operation_candidates (
    candidate_id INTEGER PRIMARY KEY,
    work_pk INTEGER NOT NULL,
    gender TEXT NOT NULL DEFAULT 'unknown',
    platform TEXT NOT NULL DEFAULT '',
    record_kind TEXT NOT NULL CHECK (record_kind IN ('operation_info', 'needs_review')),
    original_block TEXT NOT NULL,
    original_item TEXT NOT NULL,
    normalized_text TEXT NOT NULL,
    operation_type TEXT CHECK (operation_type IN (
        'rating_status', 'contract_status', 'publication_status', 'update_schedule',
        'promotion', 'author_notice', 'other'
    ) OR operation_type IS NULL),
    classification_reason TEXT NOT NULL DEFAULT '',
    detection_confidence TEXT NOT NULL CHECK (detection_confidence IN ('high', 'medium', 'low')),
    detection_method TEXT NOT NULL DEFAULT '',
    review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending', 'approved', 'rejected')),
    start_position INTEGER NOT NULL CHECK (start_position >= 0),
    end_position INTEGER NOT NULL CHECK (end_position >= start_position),
    tag_order INTEGER NOT NULL DEFAULT 0 CHECK (tag_order >= 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (work_pk) REFERENCES works(work_pk) ON DELETE CASCADE,
    UNIQUE (work_pk, record_kind, start_position, end_position, original_item)
);

CREATE INDEX IF NOT EXISTS idx_author_operation_gender_platform
    ON author_description_operation_candidates(gender, platform, record_kind);
CREATE INDEX IF NOT EXISTS idx_author_operation_review_status
    ON author_description_operation_candidates(review_status, record_kind);
CREATE INDEX IF NOT EXISTS idx_author_operation_work
    ON author_description_operation_candidates(work_pk, start_position);

COMMIT;
