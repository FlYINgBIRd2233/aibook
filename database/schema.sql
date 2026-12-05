-- MySQL 8 schema for multi-platform novel trend analysis.
-- Timestamps ending in _utc are stored in UTC. Application code must convert
-- source-local timestamps explicitly and preserve the original source text.

CREATE DATABASE IF NOT EXISTS aibook_trend
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

USE aibook_trend;

CREATE TABLE IF NOT EXISTS platform (
  platform_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  platform_code VARCHAR(40) NOT NULL,
  platform_name VARCHAR(100) NOT NULL,
  base_url VARCHAR(500) NULL,
  is_active TINYINT(1) NOT NULL DEFAULT 1,
  created_at_utc DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
  PRIMARY KEY (platform_id),
  UNIQUE KEY uq_platform_code (platform_code)
) ENGINE=InnoDB COMMENT='小说来源平台';

CREATE TABLE IF NOT EXISTS platform_work (
  platform_work_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  platform_id BIGINT UNSIGNED NOT NULL,
  source_work_id VARCHAR(128) NULL,
  canonical_url VARCHAR(1000) NULL,
  identity_method VARCHAR(30) NOT NULL DEFAULT 'source_id',
  identity_confidence DECIMAL(4,3) NULL,
  first_seen_at_utc DATETIME(6) NOT NULL,
  last_seen_at_utc DATETIME(6) NOT NULL,
  created_at_utc DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
  PRIMARY KEY (platform_work_id),
  UNIQUE KEY uq_platform_source_work (platform_id, source_work_id),
  UNIQUE KEY uq_platform_canonical_url (platform_id, canonical_url(500)),
  KEY ix_platform_work_last_seen (platform_id, last_seen_at_utc),
  CONSTRAINT fk_platform_work_platform FOREIGN KEY (platform_id)
    REFERENCES platform (platform_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT ck_platform_work_confidence CHECK
    (identity_confidence IS NULL OR identity_confidence BETWEEN 0 AND 1)
) ENGINE=InnoDB COMMENT='平台内作品身份；跨平台同名作品不合并';

CREATE TABLE IF NOT EXISTS rank_definition (
  rank_definition_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  platform_id BIGINT UNSIGNED NOT NULL,
  definition_code VARCHAR(100) NOT NULL,
  board_name VARCHAR(200) NOT NULL,
  board_type VARCHAR(50) NULL,
  period_type VARCHAR(30) NOT NULL DEFAULT 'unknown',
  channel VARCHAR(100) NULL,
  source_url VARCHAR(1000) NOT NULL,
  source_semantics_status VARCHAR(30) NOT NULL DEFAULT 'confirmed',
  notes VARCHAR(1000) NULL,
  is_active TINYINT(1) NOT NULL DEFAULT 1,
  created_at_utc DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
  PRIMARY KEY (rank_definition_id),
  UNIQUE KEY uq_rank_definition_code (platform_id, definition_code),
  KEY ix_rank_definition_active (platform_id, is_active),
  CONSTRAINT fk_rank_definition_platform FOREIGN KEY (platform_id)
    REFERENCES platform (platform_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB COMMENT='平台榜单定义，不代表一次采集';

CREATE TABLE IF NOT EXISTS crawl_task (
  crawl_task_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  platform_id BIGINT UNSIGNED NOT NULL,
  task_type VARCHAR(40) NOT NULL,
  idempotency_key VARCHAR(191) NOT NULL,
  source_file VARCHAR(1000) NULL,
  source_file_sha256 CHAR(64) NULL,
  started_at_utc DATETIME(6) NOT NULL,
  completed_at_utc DATETIME(6) NULL,
  task_status VARCHAR(30) NOT NULL DEFAULT 'running',
  quality_status VARCHAR(30) NOT NULL DEFAULT 'unknown',
  source_timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Shanghai',
  input_row_count INT UNSIGNED NULL,
  success_count INT UNSIGNED NOT NULL DEFAULT 0,
  skipped_count INT UNSIGNED NOT NULL DEFAULT 0,
  failed_count INT UNSIGNED NOT NULL DEFAULT 0,
  task_config JSON NULL,
  error_summary TEXT NULL,
  created_at_utc DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
  PRIMARY KEY (crawl_task_id),
  UNIQUE KEY uq_crawl_task_idempotency (platform_id, idempotency_key),
  KEY ix_crawl_task_status_time (task_status, started_at_utc),
  KEY ix_crawl_task_quality_time (quality_status, started_at_utc),
  CONSTRAINT ck_crawl_task_quality_status CHECK
    (quality_status IN ('complete', 'partial', 'pending_review', 'unknown')),
  CONSTRAINT fk_crawl_task_platform FOREIGN KEY (platform_id)
    REFERENCES platform (platform_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB COMMENT='导入或采集批次';

CREATE TABLE IF NOT EXISTS crawl_record (
  crawl_record_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  crawl_task_id BIGINT UNSIGNED NOT NULL,
  platform_work_id BIGINT UNSIGNED NULL,
  source_record_key VARCHAR(191) NOT NULL,
  record_status VARCHAR(30) NOT NULL DEFAULT 'success',
  quality_status VARCHAR(30) NOT NULL DEFAULT 'unknown',
  missing_fields JSON NULL,
  error_message TEXT NULL,
  raw_record JSON NULL,
  recorded_at_utc DATETIME(6) NOT NULL,
  created_at_utc DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
  PRIMARY KEY (crawl_record_id),
  UNIQUE KEY uq_crawl_record_batch_key (crawl_task_id, source_record_key),
  KEY ix_crawl_record_work_time (platform_work_id, recorded_at_utc),
  KEY ix_crawl_record_status (record_status, recorded_at_utc),
  KEY ix_crawl_record_quality_time (quality_status, recorded_at_utc),
  CONSTRAINT ck_crawl_record_quality_status CHECK
    (quality_status IN ('complete', 'partial', 'pending_review', 'unknown')),
  CONSTRAINT fk_crawl_record_task FOREIGN KEY (crawl_task_id)
    REFERENCES crawl_task (crawl_task_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_crawl_record_work FOREIGN KEY (platform_work_id)
    REFERENCES platform_work (platform_work_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB COMMENT='批次内单条数据及错误、缺失字段和原始载荷';

CREATE TABLE IF NOT EXISTS rank_snapshot (
  rank_snapshot_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  rank_definition_id BIGINT UNSIGNED NOT NULL,
  crawl_task_id BIGINT UNSIGNED NOT NULL,
  captured_at_utc DATETIME(6) NOT NULL,
  rank_period_start_utc DATETIME(6) NULL,
  rank_period_end_utc DATETIME(6) NULL,
  source_period_text VARCHAR(255) NULL,
  snapshot_status VARCHAR(30) NOT NULL DEFAULT 'complete',
  source_batch_key VARCHAR(191) NOT NULL,
  raw_metadata JSON NULL,
  created_at_utc DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
  PRIMARY KEY (rank_snapshot_id),
  UNIQUE KEY uq_rank_snapshot_batch (rank_definition_id, source_batch_key),
  UNIQUE KEY uq_rank_snapshot_task (rank_definition_id, crawl_task_id),
  KEY ix_rank_snapshot_time (rank_definition_id, captured_at_utc),
  CONSTRAINT fk_rank_snapshot_definition FOREIGN KEY (rank_definition_id)
    REFERENCES rank_definition (rank_definition_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_rank_snapshot_task FOREIGN KEY (crawl_task_id)
    REFERENCES crawl_task (crawl_task_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT ck_rank_snapshot_period CHECK
    (rank_period_start_utc IS NULL OR rank_period_end_utc IS NULL OR
     rank_period_start_utc <= rank_period_end_utc)
) ENGINE=InnoDB COMMENT='一次榜单采集快照';

CREATE TABLE IF NOT EXISTS rank_item (
  rank_item_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  rank_snapshot_id BIGINT UNSIGNED NOT NULL,
  platform_work_id BIGINT UNSIGNED NOT NULL,
  crawl_record_id BIGINT UNSIGNED NULL,
  rank_position INT UNSIGNED NOT NULL,
  displayed_metrics JSON NULL,
  raw_record JSON NULL,
  created_at_utc DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
  PRIMARY KEY (rank_item_id),
  UNIQUE KEY uq_rank_item_position (rank_snapshot_id, rank_position),
  UNIQUE KEY uq_rank_item_work (rank_snapshot_id, platform_work_id),
  KEY ix_rank_item_work (platform_work_id, rank_snapshot_id),
  CONSTRAINT fk_rank_item_snapshot FOREIGN KEY (rank_snapshot_id)
    REFERENCES rank_snapshot (rank_snapshot_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_rank_item_work FOREIGN KEY (platform_work_id)
    REFERENCES platform_work (platform_work_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_rank_item_record FOREIGN KEY (crawl_record_id)
    REFERENCES crawl_record (crawl_record_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT ck_rank_item_position CHECK (rank_position > 0)
) ENGINE=InnoDB COMMENT='作品在具体榜单快照中的名次';

CREATE TABLE IF NOT EXISTS work_snapshot (
  work_snapshot_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  platform_work_id BIGINT UNSIGNED NOT NULL,
  crawl_record_id BIGINT UNSIGNED NOT NULL,
  captured_at_utc DATETIME(6) NOT NULL,
  title VARCHAR(500) NULL,
  author VARCHAR(300) NULL,
  description MEDIUMTEXT NULL,
  word_count BIGINT UNSIGNED NULL,
  word_count_raw VARCHAR(100) NULL,
  serial_status VARCHAR(100) NULL,
  serial_status_raw VARCHAR(100) NULL,
  latest_chapter VARCHAR(1000) NULL,
  platform_updated_at_utc DATETIME(6) NULL,
  platform_updated_at_raw VARCHAR(255) NULL,
  source_timezone VARCHAR(64) NULL,
  raw_attributes JSON NULL,
  created_at_utc DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
  PRIMARY KEY (work_snapshot_id),
  UNIQUE KEY uq_work_snapshot_record (crawl_record_id),
  KEY ix_work_snapshot_work_time (platform_work_id, captured_at_utc),
  CONSTRAINT fk_work_snapshot_work FOREIGN KEY (platform_work_id)
    REFERENCES platform_work (platform_work_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_work_snapshot_record FOREIGN KEY (crawl_record_id)
    REFERENCES crawl_record (crawl_record_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB COMMENT='作品名称、简介、字数、状态和标签来源快照';

CREATE TABLE IF NOT EXISTS tag (
  tag_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  canonical_name VARCHAR(200) NOT NULL,
  tag_type VARCHAR(50) NOT NULL DEFAULT 'unclassified',
  review_status VARCHAR(30) NOT NULL DEFAULT 'approved',
  created_at_utc DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
  PRIMARY KEY (tag_id),
  UNIQUE KEY uq_tag_canonical_name (canonical_name)
) ENGINE=InnoDB COMMENT='标准化标签字典';

CREATE TABLE IF NOT EXISTS tag_alias (
  tag_alias_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  platform_id BIGINT UNSIGNED NOT NULL,
  raw_label VARCHAR(200) NOT NULL,
  tag_id BIGINT UNSIGNED NULL,
  mapping_status VARCHAR(30) NOT NULL DEFAULT 'pending_review',
  mapping_notes VARCHAR(1000) NULL,
  created_at_utc DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
  PRIMARY KEY (tag_alias_id),
  UNIQUE KEY uq_tag_alias_platform_raw (platform_id, raw_label),
  KEY ix_tag_alias_tag (tag_id, mapping_status),
  CONSTRAINT fk_tag_alias_platform FOREIGN KEY (platform_id)
    REFERENCES platform (platform_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_tag_alias_tag FOREIGN KEY (tag_id)
    REFERENCES tag (tag_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB COMMENT='平台原始标签到标准标签的可审核映射';

CREATE TABLE IF NOT EXISTS work_tag (
  work_tag_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  work_snapshot_id BIGINT UNSIGNED NOT NULL,
  tag_id BIGINT UNSIGNED NULL,
  raw_label VARCHAR(200) NOT NULL,
  source_order SMALLINT UNSIGNED NOT NULL,
  mapping_status VARCHAR(30) NOT NULL DEFAULT 'pending_review',
  created_at_utc DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
  PRIMARY KEY (work_tag_id),
  UNIQUE KEY uq_work_tag_snapshot_order (work_snapshot_id, source_order),
  UNIQUE KEY uq_work_tag_snapshot_label (work_snapshot_id, raw_label),
  KEY ix_work_tag_tag (tag_id, mapping_status),
  CONSTRAINT fk_work_tag_snapshot FOREIGN KEY (work_snapshot_id)
    REFERENCES work_snapshot (work_snapshot_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_work_tag_tag FOREIGN KEY (tag_id)
    REFERENCES tag (tag_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB COMMENT='作品标签的逐次历史记录，保留平台原文和顺序';

CREATE TABLE IF NOT EXISTS metric_definition (
  metric_definition_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  platform_id BIGINT UNSIGNED NOT NULL,
  metric_code VARCHAR(100) NOT NULL,
  metric_name VARCHAR(200) NOT NULL,
  unit VARCHAR(50) NULL,
  period_type VARCHAR(30) NOT NULL DEFAULT 'unknown',
  comparability_group VARCHAR(100) NULL,
  semantic_status VARCHAR(30) NOT NULL DEFAULT 'confirmed',
  description VARCHAR(1000) NULL,
  created_at_utc DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
  PRIMARY KEY (metric_definition_id),
  UNIQUE KEY uq_metric_definition_code (platform_id, metric_code),
  KEY ix_metric_definition_comparability (comparability_group),
  CONSTRAINT fk_metric_definition_platform FOREIGN KEY (platform_id)
    REFERENCES platform (platform_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB COMMENT='按平台定义指标语义、单位和统计周期';

CREATE TABLE IF NOT EXISTS metric_observation (
  metric_observation_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  metric_definition_id BIGINT UNSIGNED NOT NULL,
  platform_work_id BIGINT UNSIGNED NOT NULL,
  crawl_record_id BIGINT UNSIGNED NOT NULL,
  observed_at_utc DATETIME(6) NOT NULL,
  period_start_utc DATETIME(6) NULL,
  period_end_utc DATETIME(6) NULL,
  numeric_value DECIMAL(28,6) NULL,
  raw_value VARCHAR(255) NULL,
  value_status VARCHAR(30) NOT NULL DEFAULT 'parsed',
  source_timezone VARCHAR(64) NULL,
  created_at_utc DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
  PRIMARY KEY (metric_observation_id),
  UNIQUE KEY uq_metric_observation_record (crawl_record_id, metric_definition_id),
  KEY ix_metric_observation_work_time (platform_work_id, metric_definition_id, observed_at_utc),
  KEY ix_metric_observation_time (metric_definition_id, observed_at_utc),
  CONSTRAINT fk_metric_observation_definition FOREIGN KEY (metric_definition_id)
    REFERENCES metric_definition (metric_definition_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_metric_observation_work FOREIGN KEY (platform_work_id)
    REFERENCES platform_work (platform_work_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_metric_observation_record FOREIGN KEY (crawl_record_id)
    REFERENCES crawl_record (crawl_record_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT ck_metric_observation_period CHECK
    (period_start_utc IS NULL OR period_end_utc IS NULL OR
     period_start_utc <= period_end_utc),
  CONSTRAINT ck_metric_observation_value_status CHECK
    (value_status IN ('parsed', 'missing', 'parse_failed', 'not_loaded', 'crawl_failed', 'pending_review'))
) ENGINE=InnoDB COMMENT='保留数值、单位定义、统计窗口和来源原文的指标观测';
