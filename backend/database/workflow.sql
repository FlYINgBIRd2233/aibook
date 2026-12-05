-- Additive web-workflow tables. Existing business/history tables are untouched.
USE aibook_trend;

CREATE TABLE IF NOT EXISTS web_task (
  task_id CHAR(36) NOT NULL,
  task_type VARCHAR(40) NOT NULL,
  entity_id CHAR(36) NOT NULL,
  scope_key VARCHAR(191) NOT NULL,
  active_slot TINYINT NULL DEFAULT 1,
  request_key CHAR(36) NOT NULL,
  status VARCHAR(30) NOT NULL DEFAULT 'queued',
  phase VARCHAR(40) NOT NULL DEFAULT 'queued',
  progress_current INT UNSIGNED NULL,
  progress_total INT UNSIGNED NULL,
  cancel_requested TINYINT(1) NOT NULL DEFAULT 0,
  retry_of_task_id CHAR(36) NULL,
  crawl_task_id BIGINT UNSIGNED NULL,
  result_json JSON NULL,
  error_text TEXT NULL,
  created_at_utc DATETIME(6) NOT NULL,
  started_at_utc DATETIME(6) NULL,
  finished_at_utc DATETIME(6) NULL,
  PRIMARY KEY (task_id),
  UNIQUE KEY uq_web_task_request (request_key),
  UNIQUE KEY uq_web_task_active_scope (scope_key, active_slot),
  KEY ix_web_task_recent (created_at_utc),
  KEY ix_web_task_status (status, created_at_utc),
  KEY ix_web_task_crawl_task (crawl_task_id),
  CONSTRAINT fk_web_task_retry FOREIGN KEY (retry_of_task_id)
    REFERENCES web_task (task_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_web_task_crawl_task FOREIGN KEY (crawl_task_id)
    REFERENCES crawl_task (crawl_task_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB COMMENT='管理后台检查与执行任务状态';

CREATE TABLE IF NOT EXISTS `update_check` (
  check_id CHAR(36) NOT NULL,
  web_task_id CHAR(36) NOT NULL,
  platform_id BIGINT UNSIGNED NOT NULL,
  rank_definition_id BIGINT UNSIGNED NOT NULL,
  check_status VARCHAR(30) NOT NULL DEFAULT 'queued',
  candidate_file VARCHAR(1000) NULL,
  candidate_sha256 CHAR(64) NULL,
  result_json JSON NULL,
  error_text TEXT NULL,
  created_at_utc DATETIME(6) NOT NULL,
  completed_at_utc DATETIME(6) NULL,
  PRIMARY KEY (check_id),
  UNIQUE KEY uq_update_check_task (web_task_id),
  KEY ix_update_check_recent (created_at_utc),
  CONSTRAINT fk_update_check_task FOREIGN KEY (web_task_id)
    REFERENCES web_task (task_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_update_check_platform FOREIGN KEY (platform_id)
    REFERENCES platform (platform_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_update_check_rank FOREIGN KEY (rank_definition_id)
    REFERENCES rank_definition (rank_definition_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB COMMENT='只读业务数据的候选更新检查';

CREATE TABLE IF NOT EXISTS `update_plan` (
  plan_id CHAR(36) NOT NULL,
  check_id CHAR(36) NOT NULL,
  plan_version INT UNSIGNED NOT NULL DEFAULT 1,
  plan_status VARCHAR(30) NOT NULL DEFAULT 'ready',
  candidate_sha256 CHAR(64) NOT NULL,
  expires_at_utc DATETIME(6) NOT NULL,
  payload_json JSON NOT NULL,
  latest_task_id CHAR(36) NULL,
  confirmed_at_utc DATETIME(6) NULL,
  completed_at_utc DATETIME(6) NULL,
  created_at_utc DATETIME(6) NOT NULL,
  PRIMARY KEY (plan_id),
  UNIQUE KEY uq_update_plan_check (check_id),
  KEY ix_update_plan_status_expiry (plan_status, expires_at_utc),
  CONSTRAINT fk_update_plan_check FOREIGN KEY (check_id)
    REFERENCES `update_check` (check_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_update_plan_latest_task FOREIGN KEY (latest_task_id)
    REFERENCES web_task (task_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB COMMENT='待确认的版本化导入计划';

CREATE TABLE IF NOT EXISTS web_task_log (
  task_log_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id CHAR(36) NOT NULL,
  sequence_no INT UNSIGNED NOT NULL,
  log_level VARCHAR(20) NOT NULL DEFAULT 'info',
  message TEXT NOT NULL,
  occurred_at_utc DATETIME(6) NOT NULL,
  PRIMARY KEY (task_log_id),
  UNIQUE KEY uq_web_task_log_sequence (task_id, sequence_no),
  KEY ix_web_task_log_time (task_id, occurred_at_utc),
  CONSTRAINT fk_web_task_log_task FOREIGN KEY (task_id)
    REFERENCES web_task (task_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB COMMENT='后台检查和入库任务的真实日志';
