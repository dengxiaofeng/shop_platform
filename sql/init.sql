-- Mall ERP schema baseline V1.1
-- MySQL 8.4 LTS / InnoDB / utf8mb4
-- 导入：mysql -uroot -p < sql/init.sql
-- 本文件是结构基线。后续变更用 Alembic 增量迁移，不要改历史基线。
-- 补充表：ssj_user_sessions（登录刷新令牌）、ssj_exchange_rates（人民币汇总的汇率来源）。

SET NAMES utf8mb4;

CREATE DATABASE IF NOT EXISTS shop_platform
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

USE shop_platform;

CREATE TABLE IF NOT EXISTS ssj_users (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  username VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  password_hash VARCHAR(255) NOT NULL,
  display_name VARCHAR(128) NOT NULL,
  email VARCHAR(255) NULL,
  phone VARCHAR(32) NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'active',
  must_change_password TINYINT(1) NOT NULL DEFAULT 0,
  last_login_at DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  deleted_at DATETIME(6) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_users_username (username),
  CONSTRAINT chk_users_status CHECK (status IN ('active', 'disabled'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_roles (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  code VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  name VARCHAR(128) NOT NULL,
  description VARCHAR(255) NULL,
  is_system TINYINT(1) NOT NULL DEFAULT 0,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_roles_code (code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_permissions (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  code VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  name VARCHAR(128) NOT NULL,
  perm_type VARCHAR(32) NOT NULL,
  parent_id BIGINT UNSIGNED NULL,
  sort_order INT NOT NULL DEFAULT 0,
  status VARCHAR(16) NOT NULL DEFAULT 'active',
  visible TINYINT(1) NOT NULL DEFAULT 1,
  path VARCHAR(255) NULL,
  icon VARCHAR(64) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_permissions_code (code),
  CONSTRAINT fk_permissions_parent FOREIGN KEY (parent_id) REFERENCES ssj_permissions (id),
  CONSTRAINT chk_permissions_type CHECK (perm_type IN ('menu', 'button', 'api', 'data')),
  CONSTRAINT chk_permissions_status CHECK (status IN ('active', 'disabled'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_user_roles (
  user_id BIGINT UNSIGNED NOT NULL,
  role_id BIGINT UNSIGNED NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (user_id, role_id),
  CONSTRAINT fk_user_roles_user FOREIGN KEY (user_id) REFERENCES ssj_users (id),
  CONSTRAINT fk_user_roles_role FOREIGN KEY (role_id) REFERENCES ssj_roles (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_role_permissions (
  role_id BIGINT UNSIGNED NOT NULL,
  permission_id BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (role_id, permission_id),
  CONSTRAINT fk_role_permissions_role FOREIGN KEY (role_id) REFERENCES ssj_roles (id),
  CONSTRAINT fk_role_permissions_permission FOREIGN KEY (permission_id) REFERENCES ssj_permissions (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_platforms (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  code VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  name VARCHAR(128) NOT NULL,
  capabilities JSON NOT NULL,
  enabled TINYINT(1) NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_platforms_code (code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_platform_accounts (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  platform_id BIGINT UNSIGNED NOT NULL,
  external_shop_id VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  shop_name VARCHAR(255) NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'disabled',
  currency CHAR(3) NOT NULL DEFAULT 'CNY',
  market VARCHAR(64) NULL,
  credentials_ciphertext TEXT NULL,
  credentials_hint VARCHAR(128) NULL,
  token_expires_at DATETIME(6) NULL,
  last_synced_at DATETIME(6) NULL,
  health_status VARCHAR(32) NOT NULL DEFAULT 'unknown',
  config JSON NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_platform_accounts_shop (platform_id, external_shop_id),
  KEY idx_platform_accounts_status (status),
  CONSTRAINT fk_platform_accounts_platform FOREIGN KEY (platform_id) REFERENCES ssj_platforms (id),
  CONSTRAINT chk_platform_accounts_status CHECK (status IN ('enabled', 'disabled', 'expired', 'error')),
  CONSTRAINT chk_platform_accounts_health CHECK (health_status IN ('unknown', 'healthy', 'degraded', 'down'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_user_shop_scopes (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id BIGINT UNSIGNED NOT NULL,
  platform_account_id BIGINT UNSIGNED NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_user_shop_scopes (user_id, platform_account_id),
  CONSTRAINT fk_user_shop_scopes_user FOREIGN KEY (user_id) REFERENCES ssj_users (id),
  CONSTRAINT fk_user_shop_scopes_account FOREIGN KEY (platform_account_id) REFERENCES ssj_platform_accounts (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_user_sessions (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id BIGINT UNSIGNED NOT NULL,
  token_hash CHAR(64) NOT NULL,
  expires_at DATETIME(6) NOT NULL,
  revoked_at DATETIME(6) NULL,
  user_agent VARCHAR(255) NULL,
  ip VARCHAR(64) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_user_sessions_token_hash (token_hash),
  KEY idx_user_sessions_user (user_id, expires_at),
  CONSTRAINT fk_user_sessions_user FOREIGN KEY (user_id) REFERENCES ssj_users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_product_categories (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  parent_id BIGINT UNSIGNED NULL,
  name VARCHAR(128) NOT NULL,
  code VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  sort_order INT NOT NULL DEFAULT 0,
  status VARCHAR(32) NOT NULL DEFAULT 'enabled',
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_product_categories_code (code),
  KEY idx_product_categories_parent (parent_id, sort_order),
  CONSTRAINT fk_product_categories_parent FOREIGN KEY (parent_id) REFERENCES ssj_product_categories (id),
  CONSTRAINT chk_product_categories_status CHECK (status IN ('enabled', 'disabled'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_product_brands (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  name VARCHAR(128) NOT NULL,
  normalized_name VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'enabled',
  logo_object_key VARCHAR(512) NULL,
  logo_mime_type VARCHAR(64) NULL,
  logo_sha256 CHAR(64) NULL,
  logo_size_bytes INT UNSIGNED NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_product_brands_normalized_name (normalized_name),
  CONSTRAINT chk_product_brands_status CHECK (status IN ('enabled', 'disabled'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_products (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  product_no VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  title VARCHAR(255) NOT NULL,
  brand_id BIGINT UNSIGNED NULL,
  category_id BIGINT UNSIGNED NULL,
  series VARCHAR(128) NULL,
  article_no VARCHAR(128) NULL,
  model_name VARCHAR(128) NULL,
  color VARCHAR(64) NULL,
  material VARCHAR(128) NULL,
  specification VARCHAR(255) NULL,
  condition_grade VARCHAR(32) NULL,
  defects TEXT NULL,
  review_status VARCHAR(32) NOT NULL DEFAULT 'draft',
  lifecycle_status VARCHAR(32) NOT NULL DEFAULT 'available',
  description TEXT NULL,
  attributes JSON NULL,
  source_type VARCHAR(32) NULL,
  source_ref VARCHAR(512) NULL,
  version INT UNSIGNED NOT NULL DEFAULT 1,
  created_by BIGINT UNSIGNED NULL,
  updated_by BIGINT UNSIGNED NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  archived_at DATETIME(6) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_products_product_no (product_no),
  KEY idx_products_review (review_status, created_at, id),
  KEY idx_products_lifecycle (lifecycle_status, created_at, id),
  KEY idx_products_brand (brand_id),
  KEY idx_products_category (category_id),
  KEY idx_products_article_no (article_no),
  KEY idx_products_title (title),
  CONSTRAINT fk_products_brand FOREIGN KEY (brand_id) REFERENCES ssj_product_brands (id),
  CONSTRAINT fk_products_category FOREIGN KEY (category_id) REFERENCES ssj_product_categories (id),
  CONSTRAINT fk_products_created_by FOREIGN KEY (created_by) REFERENCES ssj_users (id),
  CONSTRAINT fk_products_updated_by FOREIGN KEY (updated_by) REFERENCES ssj_users (id),
  CONSTRAINT chk_products_review_status CHECK (review_status IN ('draft', 'pending_review', 'approved', 'rejected')),
  CONSTRAINT chk_products_lifecycle_status CHECK (lifecycle_status IN ('available', 'sold', 'archived')),
  CONSTRAINT chk_products_source_type CHECK (source_type IS NULL OR source_type IN ('manual', 'ai', 'collection', 'excel'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_product_skus (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  product_id BIGINT UNSIGNED NOT NULL,
  sku_code VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  attributes JSON NULL,
  cost_price DECIMAL(18, 4) NOT NULL DEFAULT 0,
  sale_price DECIMAL(18, 4) NOT NULL DEFAULT 0,
  currency CHAR(3) NOT NULL DEFAULT 'CNY',
  status VARCHAR(32) NOT NULL DEFAULT 'active',
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_product_skus_sku_code (sku_code),
  KEY idx_product_skus_product (product_id),
  CONSTRAINT fk_product_skus_product FOREIGN KEY (product_id) REFERENCES ssj_products (id),
  CONSTRAINT chk_product_skus_prices CHECK (cost_price >= 0 AND sale_price >= 0),
  CONSTRAINT chk_product_skus_status CHECK (status IN ('active', 'disabled'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_product_images (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  product_id BIGINT UNSIGNED NOT NULL,
  object_key VARCHAR(512) NOT NULL,
  sha256 CHAR(64) NOT NULL,
  mime_type VARCHAR(64) NOT NULL,
  width INT UNSIGNED NULL,
  height INT UNSIGNED NULL,
  size_bytes INT UNSIGNED NOT NULL,
  image_role VARCHAR(32) NOT NULL DEFAULT 'detail',
  sort_order INT NOT NULL DEFAULT 0,
  is_primary TINYINT(1) NOT NULL DEFAULT 0,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_product_images_product (product_id, sort_order),
  KEY idx_product_images_sha (sha256),
  CONSTRAINT fk_product_images_product FOREIGN KEY (product_id) REFERENCES ssj_products (id),
  CONSTRAINT chk_product_images_role CHECK (image_role IN ('primary', 'detail', 'label', 'defect'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_product_reviews (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  product_id BIGINT UNSIGNED NOT NULL,
  product_version INT UNSIGNED NOT NULL,
  reviewer_id BIGINT UNSIGNED NOT NULL,
  decision VARCHAR(32) NOT NULL,
  reason VARCHAR(1000) NULL,
  diff JSON NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_product_reviews_product (product_id, created_at),
  CONSTRAINT fk_product_reviews_product FOREIGN KEY (product_id) REFERENCES ssj_products (id),
  CONSTRAINT fk_product_reviews_reviewer FOREIGN KEY (reviewer_id) REFERENCES ssj_users (id),
  CONSTRAINT chk_product_reviews_decision CHECK (decision IN ('approved', 'rejected'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_warehouses (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  code VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  name VARCHAR(128) NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'enabled',
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_warehouses_code (code),
  CONSTRAINT chk_warehouses_status CHECK (status IN ('enabled', 'disabled'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_jobs (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `type` VARCHAR(32) NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'queued',
  idempotency_key VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  created_by BIGINT UNSIGNED NULL,
  scheduled_at DATETIME(6) NULL,
  started_at DATETIME(6) NULL,
  finished_at DATETIME(6) NULL,
  progress JSON NULL,
  payload JSON NULL,
  error VARCHAR(1000) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_jobs_idempotency_key (idempotency_key),
  KEY idx_jobs_status (status, created_at, id),
  KEY idx_jobs_type_status (`type`, status, created_at),
  CONSTRAINT fk_jobs_created_by FOREIGN KEY (created_by) REFERENCES ssj_users (id),
  CONSTRAINT chk_jobs_type CHECK (`type` IN (
    'recognition', 'collection', 'publish', 'unpublish', 'reconcile',
    'order_sync', 'inventory_sync', 'price_sync', 'import', 'export'
  )),
  CONSTRAINT chk_jobs_status CHECK (status IN (
    'queued', 'running', 'retrying', 'succeeded', 'partially_succeeded',
    'failed', 'cancelled', 'needs_review'
  ))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_scheduled_jobs (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  name VARCHAR(64) NOT NULL,
  job_group VARCHAR(32) NOT NULL DEFAULT 'default',
  task_key VARCHAR(64) NOT NULL,
  parameters JSON NULL,
  cron_expression VARCHAR(64) NOT NULL,
  misfire_policy VARCHAR(16) NOT NULL DEFAULT 'immediate',
  concurrent TINYINT(1) NOT NULL DEFAULT 0,
  status VARCHAR(16) NOT NULL DEFAULT 'paused',
  last_run_at DATETIME(6) NULL,
  next_run_at DATETIME(6) NULL,
  last_status VARCHAR(16) NULL,
  remark VARCHAR(255) NULL,
  created_by BIGINT UNSIGNED NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_scheduled_jobs_name (name),
  KEY idx_scheduled_jobs_status (status, next_run_at),
  CONSTRAINT fk_scheduled_jobs_created_by FOREIGN KEY (created_by) REFERENCES ssj_users (id),
  CONSTRAINT chk_scheduled_jobs_status CHECK (status IN ('running', 'paused')),
  CONSTRAINT chk_scheduled_jobs_misfire CHECK (misfire_policy IN ('immediate', 'skip'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_scheduled_job_logs (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  scheduled_job_id BIGINT UNSIGNED NULL,
  job_name VARCHAR(64) NOT NULL,
  job_group VARCHAR(32) NOT NULL DEFAULT 'default',
  task_key VARCHAR(64) NOT NULL,
  trigger_type VARCHAR(16) NOT NULL DEFAULT 'cron',
  status VARCHAR(16) NOT NULL DEFAULT 'running',
  message VARCHAR(2000) NULL,
  error VARCHAR(1000) NULL,
  started_at DATETIME(6) NULL,
  finished_at DATETIME(6) NULL,
  duration_ms INT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_scheduled_job_logs_job (scheduled_job_id, id),
  KEY idx_scheduled_job_logs_status (status, created_at),
  CONSTRAINT fk_scheduled_job_logs_job FOREIGN KEY (scheduled_job_id) REFERENCES ssj_scheduled_jobs (id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_ai_recognition_tasks (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  job_id BIGINT UNSIGNED NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'queued',
  provider VARCHAR(64) NULL,
  model_version VARCHAR(64) NULL,
  prompt_version VARCHAR(64) NULL,
  input_hash CHAR(64) NULL,
  image_count INT UNSIGNED NOT NULL DEFAULT 0,
  created_by BIGINT UNSIGNED NULL,
  error VARCHAR(1000) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_ai_tasks_status (status, created_at),
  KEY idx_ai_tasks_input_hash (input_hash),
  CONSTRAINT fk_ai_tasks_job FOREIGN KEY (job_id) REFERENCES ssj_jobs (id),
  CONSTRAINT fk_ai_tasks_created_by FOREIGN KEY (created_by) REFERENCES ssj_users (id),
  CONSTRAINT chk_ai_tasks_status CHECK (status IN (
    'queued', 'running', 'retrying', 'succeeded', 'failed', 'cancelled', 'needs_review'
  ))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_ai_recognition_images (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id BIGINT UNSIGNED NOT NULL,
  object_key VARCHAR(512) NOT NULL,
  sha256 CHAR(64) NOT NULL,
  mime_type VARCHAR(64) NOT NULL,
  size_bytes INT UNSIGNED NOT NULL,
  sort_order INT NOT NULL DEFAULT 0,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_ai_images_task (task_id, sort_order),
  CONSTRAINT fk_ai_images_task FOREIGN KEY (task_id) REFERENCES ssj_ai_recognition_tasks (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_ai_recognition_results (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id BIGINT UNSIGNED NOT NULL,
  attempt_no INT UNSIGNED NOT NULL DEFAULT 1,
  raw_result JSON NULL,
  normalized_result JSON NULL,
  image_quality VARCHAR(32) NULL,
  cost DECIMAL(18, 4) NULL,
  latency_ms INT UNSIGNED NULL,
  confirmed_product_id BIGINT UNSIGNED NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_ai_results_attempt (task_id, attempt_no),
  CONSTRAINT fk_ai_results_task FOREIGN KEY (task_id) REFERENCES ssj_ai_recognition_tasks (id),
  CONSTRAINT fk_ai_results_product FOREIGN KEY (confirmed_product_id) REFERENCES ssj_products (id),
  CONSTRAINT chk_ai_results_cost CHECK (cost IS NULL OR cost >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_ai_recognition_fields (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  result_id BIGINT UNSIGNED NOT NULL,
  field_code VARCHAR(64) NOT NULL,
  suggested_value JSON NULL,
  confidence DECIMAL(6, 4) NULL,
  source VARCHAR(32) NOT NULL,
  review_required TINYINT(1) NOT NULL DEFAULT 1,
  confirmed_value JSON NULL,
  reviewer_id BIGINT UNSIGNED NULL,
  confirmed_at DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_ai_fields_result_code (result_id, field_code),
  CONSTRAINT fk_ai_fields_result FOREIGN KEY (result_id) REFERENCES ssj_ai_recognition_results (id),
  CONSTRAINT fk_ai_fields_reviewer FOREIGN KEY (reviewer_id) REFERENCES ssj_users (id),
  CONSTRAINT chk_ai_fields_source CHECK (source IN ('vision', 'ocr', 'vector', 'rule', 'manual', 'inference')),
  CONSTRAINT chk_ai_fields_confidence CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_product_image_embeddings (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  image_id BIGINT UNSIGNED NULL,
  recognition_image_id BIGINT UNSIGNED NULL,
  model_version VARCHAR(64) NOT NULL,
  dimension INT UNSIGNED NOT NULL,
  embedding_format VARCHAR(32) NOT NULL DEFAULT 'float32',
  embedding BLOB NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_embeddings_image_model (image_id, model_version),
  UNIQUE KEY uq_embeddings_recognition_model (recognition_image_id, model_version),
  CONSTRAINT fk_embeddings_image FOREIGN KEY (image_id) REFERENCES ssj_product_images (id),
  CONSTRAINT fk_embeddings_recognition_image FOREIGN KEY (recognition_image_id) REFERENCES ssj_ai_recognition_images (id),
  CONSTRAINT chk_embeddings_owner CHECK (
    (image_id IS NOT NULL AND recognition_image_id IS NULL)
    OR (image_id IS NULL AND recognition_image_id IS NOT NULL)
  ),
  CONSTRAINT chk_embeddings_dimension CHECK (dimension > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_collection_sources (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  code VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  name VARCHAR(128) NOT NULL,
  allowed_domains JSON NOT NULL,
  enabled TINYINT(1) NOT NULL DEFAULT 0,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_collection_sources_code (code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_collection_tasks (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  job_id BIGINT UNSIGNED NULL,
  source_id BIGINT UNSIGNED NOT NULL,
  url VARCHAR(2048) NOT NULL,
  normalized_url VARCHAR(768) NULL,
  url_hash CHAR(64) NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'queued',
  created_by BIGINT UNSIGNED NULL,
  error VARCHAR(1000) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_collection_tasks_status (status, created_at),
  KEY idx_collection_tasks_url_hash (url_hash),
  CONSTRAINT fk_collection_tasks_job FOREIGN KEY (job_id) REFERENCES ssj_jobs (id),
  CONSTRAINT fk_collection_tasks_source FOREIGN KEY (source_id) REFERENCES ssj_collection_sources (id),
  CONSTRAINT fk_collection_tasks_created_by FOREIGN KEY (created_by) REFERENCES ssj_users (id),
  CONSTRAINT chk_collection_tasks_status CHECK (status IN (
    'queued', 'running', 'retrying', 'succeeded', 'failed', 'cancelled', 'needs_review'
  ))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_collection_results (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id BIGINT UNSIGNED NOT NULL,
  external_product_id VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NULL,
  raw_data JSON NULL,
  normalized_data JSON NULL,
  confirmed_product_id BIGINT UNSIGNED NULL,
  collected_at DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_collection_results_task (task_id),
  KEY idx_collection_results_external (external_product_id),
  CONSTRAINT fk_collection_results_task FOREIGN KEY (task_id) REFERENCES ssj_collection_tasks (id),
  CONSTRAINT fk_collection_results_product FOREIGN KEY (confirmed_product_id) REFERENCES ssj_products (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_collection_images (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  result_id BIGINT UNSIGNED NOT NULL,
  object_key VARCHAR(512) NOT NULL,
  source_url VARCHAR(2048) NULL,
  sha256 CHAR(64) NULL,
  sort_order INT NOT NULL DEFAULT 0,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_collection_images_result (result_id, sort_order),
  CONSTRAINT fk_collection_images_result FOREIGN KEY (result_id) REFERENCES ssj_collection_results (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_platform_category_mappings (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  account_id BIGINT UNSIGNED NOT NULL,
  local_key VARCHAR(128) NOT NULL,
  remote_key VARCHAR(128) NOT NULL,
  mapping_rule JSON NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_platform_category_mappings (account_id, local_key),
  CONSTRAINT fk_platform_category_mappings_account FOREIGN KEY (account_id) REFERENCES ssj_platform_accounts (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_platform_field_mappings (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  account_id BIGINT UNSIGNED NOT NULL,
  local_key VARCHAR(128) NOT NULL,
  remote_key VARCHAR(128) NOT NULL,
  mapping_rule JSON NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_platform_field_mappings (account_id, local_key),
  CONSTRAINT fk_platform_field_mappings_account FOREIGN KEY (account_id) REFERENCES ssj_platform_accounts (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_fen95_base_data (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  account_id BIGINT UNSIGNED NOT NULL,
  data_type VARCHAR(16) NOT NULL,
  remote_id BIGINT UNSIGNED NOT NULL,
  biz_line VARCHAR(16) NOT NULL DEFAULT '',
  name VARCHAR(128) NOT NULL,
  parent_remote_id BIGINT UNSIGNED NULL,
  level INT NOT NULL DEFAULT 0,
  sort_order INT NOT NULL DEFAULT 0,
  extra JSON NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_fen95_base_data (account_id, data_type, remote_id, biz_line),
  CONSTRAINT fk_fen95_base_data_account FOREIGN KEY (account_id) REFERENCES ssj_platform_accounts (id),
  CONSTRAINT chk_fen95_base_data_type CHECK (data_type IN ('category', 'brand', 'quality'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_ebay_categories (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  marketplace_id VARCHAR(16) NOT NULL,
  category_tree_id VARCHAR(32) NOT NULL,
  category_id VARCHAR(32) NOT NULL,
  parent_category_id VARCHAR(32) NULL,
  name VARCHAR(255) NOT NULL,
  path VARCHAR(768) NOT NULL DEFAULT '',
  name_zh VARCHAR(255) NOT NULL DEFAULT '',
  path_zh VARCHAR(768) NOT NULL DEFAULT '',
  level INT NOT NULL DEFAULT 0,
  is_leaf BOOL NOT NULL DEFAULT 0,
  tree_version VARCHAR(32) NOT NULL DEFAULT '',
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_ebay_categories (marketplace_id, category_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_ebay_category_aspects (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  marketplace_id VARCHAR(16) NOT NULL,
  category_id VARCHAR(32) NOT NULL,
  aspect_name VARCHAR(128) NOT NULL,
  aspect_name_zh VARCHAR(128) NOT NULL DEFAULT '',
  aspect_required BOOL NOT NULL DEFAULT 0,
  aspect_usage VARCHAR(32) NOT NULL DEFAULT '',
  aspect_data_type VARCHAR(32) NOT NULL DEFAULT '',
  aspect_mode VARCHAR(32) NOT NULL DEFAULT '',
  aspect_values JSON NULL,
  aspect_values_zh JSON NULL,
  synced_at DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_ebay_category_aspects (marketplace_id, category_id, aspect_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_ebay_category_mappings (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  local_category_id BIGINT UNSIGNED NOT NULL,
  marketplace_id VARCHAR(16) NOT NULL,
  ebay_category_id VARCHAR(32) NOT NULL,
  ebay_category_name VARCHAR(255) NOT NULL DEFAULT '',
  ebay_category_path VARCHAR(768) NOT NULL DEFAULT '',
  is_default BOOL NOT NULL DEFAULT 0,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_ebay_category_mappings (local_category_id, marketplace_id),
  CONSTRAINT fk_ebay_category_mappings_local FOREIGN KEY (local_category_id) REFERENCES ssj_product_categories (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_platform_products (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  sku_id BIGINT UNSIGNED NOT NULL,
  account_id BIGINT UNSIGNED NOT NULL,
  external_listing_id VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NULL,
  external_sku VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NULL,
  desired_status VARCHAR(32) NOT NULL DEFAULT 'draft',
  remote_status VARCHAR(32) NOT NULL DEFAULT 'unknown',
  title VARCHAR(255) NULL,
  price DECIMAL(18, 4) NOT NULL DEFAULT 0,
  currency CHAR(3) NOT NULL DEFAULT 'CNY',
  remote_stock INT UNSIGNED NOT NULL DEFAULT 0,
  payload JSON NULL,
  last_synced_at DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_platform_products_account_sku (account_id, sku_id),
  KEY idx_platform_products_listing (account_id, external_listing_id),
  KEY idx_platform_products_remote (account_id, remote_status),
  CONSTRAINT fk_platform_products_sku FOREIGN KEY (sku_id) REFERENCES ssj_product_skus (id),
  CONSTRAINT fk_platform_products_account FOREIGN KEY (account_id) REFERENCES ssj_platform_accounts (id),
  CONSTRAINT chk_platform_products_price CHECK (price >= 0),
  CONSTRAINT chk_platform_products_desired CHECK (desired_status IN (
    'draft', 'publishing', 'active', 'unpublishing', 'inactive', 'sold', 'failed', 'unknown'
  )),
  CONSTRAINT chk_platform_products_remote CHECK (remote_status IN (
    'draft', 'publishing', 'active', 'unpublishing', 'inactive', 'sold', 'ordered', 'failed', 'unknown'
  ))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_platform_product_logs (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  platform_product_id BIGINT UNSIGNED NOT NULL,
  action VARCHAR(32) NOT NULL,
  request_id VARCHAR(64) NULL,
  idempotency_key VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NULL,
  result VARCHAR(32) NOT NULL,
  error_category VARCHAR(64) NULL,
  error VARCHAR(1000) NULL,
  attempt INT UNSIGNED NOT NULL DEFAULT 1,
  actor_id BIGINT UNSIGNED NULL,
  started_at DATETIME(6) NULL,
  finished_at DATETIME(6) NULL,
  request_snapshot JSON NULL,
  response_snapshot JSON NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_platform_product_logs_product (platform_product_id, created_at),
  KEY idx_platform_product_logs_request (request_id),
  CONSTRAINT fk_platform_product_logs_product FOREIGN KEY (platform_product_id) REFERENCES ssj_platform_products (id),
  CONSTRAINT fk_platform_product_logs_actor FOREIGN KEY (actor_id) REFERENCES ssj_users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_orders (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  account_id BIGINT UNSIGNED NOT NULL,
  external_order_id VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  order_no VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  buyer_name_masked VARCHAR(128) NULL,
  buyer_contact_masked VARCHAR(128) NULL,
  payment_status VARCHAR(32) NOT NULL DEFAULT 'unpaid',
  fulfillment_status VARCHAR(32) NOT NULL DEFAULT 'unfulfilled',
  aftersale_status VARCHAR(32) NOT NULL DEFAULT 'none',
  amount DECIMAL(18, 4) NOT NULL DEFAULT 0,
  currency CHAR(3) NOT NULL DEFAULT 'CNY',
  paid_at DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_orders_order_no (order_no),
  UNIQUE KEY uq_orders_account_external (account_id, external_order_id),
  KEY idx_orders_payment (payment_status, paid_at, id),
  KEY idx_orders_fulfillment (fulfillment_status, created_at, id),
  CONSTRAINT fk_orders_account FOREIGN KEY (account_id) REFERENCES ssj_platform_accounts (id),
  CONSTRAINT chk_orders_amount CHECK (amount >= 0),
  CONSTRAINT chk_orders_payment CHECK (payment_status IN (
    'unpaid', 'paid', 'partially_refunded', 'refunded', 'cancelled'
  )),
  CONSTRAINT chk_orders_fulfillment CHECK (fulfillment_status IN (
    'unfulfilled', 'pending_shipment', 'shipped', 'completed', 'cancelled', 'inventory_conflict'
  )),
  CONSTRAINT chk_orders_aftersale CHECK (aftersale_status IN (
    'none', 'requested', 'returning', 'refunding', 'completed', 'rejected'
  ))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_order_items (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  order_id BIGINT UNSIGNED NOT NULL,
  external_line_id VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  sku_id BIGINT UNSIGNED NULL,
  quantity INT UNSIGNED NOT NULL,
  unit_price DECIMAL(18, 4) NOT NULL,
  currency CHAR(3) NOT NULL DEFAULT 'CNY',
  snapshot JSON NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_order_items_line (order_id, external_line_id),
  KEY idx_order_items_sku (sku_id),
  CONSTRAINT fk_order_items_order FOREIGN KEY (order_id) REFERENCES ssj_orders (id),
  CONSTRAINT fk_order_items_sku FOREIGN KEY (sku_id) REFERENCES ssj_product_skus (id),
  CONSTRAINT chk_order_items_qty CHECK (quantity > 0),
  CONSTRAINT chk_order_items_price CHECK (unit_price >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_order_shipments (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  order_id BIGINT UNSIGNED NOT NULL,
  external_reference VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NULL,
  carrier VARCHAR(64) NULL,
  tracking_no VARCHAR(128) NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'pending',
  shipped_at DATETIME(6) NULL,
  payload JSON NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_order_shipments_order (order_id),
  CONSTRAINT fk_order_shipments_order FOREIGN KEY (order_id) REFERENCES ssj_orders (id),
  CONSTRAINT chk_order_shipments_status CHECK (status IN ('pending', 'shipped', 'failed', 'cancelled'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_order_refunds (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  order_id BIGINT UNSIGNED NOT NULL,
  external_reference VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NULL,
  amount DECIMAL(18, 4) NOT NULL,
  currency CHAR(3) NOT NULL DEFAULT 'CNY',
  status VARCHAR(32) NOT NULL DEFAULT 'requested',
  reason VARCHAR(500) NULL,
  payload JSON NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_order_refunds_order (order_id),
  CONSTRAINT fk_order_refunds_order FOREIGN KEY (order_id) REFERENCES ssj_orders (id),
  CONSTRAINT chk_order_refunds_amount CHECK (amount >= 0),
  CONSTRAINT chk_order_refunds_status CHECK (status IN ('requested', 'processing', 'succeeded', 'failed', 'rejected'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_order_sync_logs (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  account_id BIGINT UNSIGNED NOT NULL,
  job_id BIGINT UNSIGNED NULL,
  sync_cursor VARCHAR(255) NULL,
  status VARCHAR(32) NOT NULL,
  error VARCHAR(1000) NULL,
  started_at DATETIME(6) NULL,
  finished_at DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_order_sync_logs_account (account_id, created_at),
  CONSTRAINT fk_order_sync_logs_account FOREIGN KEY (account_id) REFERENCES ssj_platform_accounts (id),
  CONSTRAINT fk_order_sync_logs_job FOREIGN KEY (job_id) REFERENCES ssj_jobs (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_inventories (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  sku_id BIGINT UNSIGNED NOT NULL,
  warehouse_id BIGINT UNSIGNED NOT NULL,
  on_hand INT UNSIGNED NOT NULL DEFAULT 0,
  reserved INT UNSIGNED NOT NULL DEFAULT 0,
  available INT GENERATED ALWAYS AS (CAST(on_hand AS SIGNED) - CAST(reserved AS SIGNED)) VIRTUAL,
  version INT UNSIGNED NOT NULL DEFAULT 0,
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_inventories_sku_warehouse (sku_id, warehouse_id),
  CONSTRAINT fk_inventories_sku FOREIGN KEY (sku_id) REFERENCES ssj_product_skus (id),
  CONSTRAINT fk_inventories_warehouse FOREIGN KEY (warehouse_id) REFERENCES ssj_warehouses (id),
  CONSTRAINT chk_inventories_reserved CHECK (reserved <= on_hand)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_inventory_locks (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  order_item_id BIGINT UNSIGNED NOT NULL,
  inventory_id BIGINT UNSIGNED NOT NULL,
  qty INT UNSIGNED NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'locked',
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  released_at DATETIME(6) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_inventory_locks_item_inventory (order_item_id, inventory_id),
  KEY idx_inventory_locks_inventory (inventory_id, status),
  CONSTRAINT fk_inventory_locks_item FOREIGN KEY (order_item_id) REFERENCES ssj_order_items (id),
  CONSTRAINT fk_inventory_locks_inventory FOREIGN KEY (inventory_id) REFERENCES ssj_inventories (id),
  CONSTRAINT chk_inventory_locks_qty CHECK (qty > 0),
  CONSTRAINT chk_inventory_locks_status CHECK (status IN ('locked', 'released', 'consumed'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_inventory_logs (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  inventory_id BIGINT UNSIGNED NOT NULL,
  event_key VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  `type` VARCHAR(32) NOT NULL,
  qty INT NOT NULL,
  before_on_hand INT UNSIGNED NOT NULL,
  after_on_hand INT UNSIGNED NOT NULL,
  before_reserved INT UNSIGNED NOT NULL,
  after_reserved INT UNSIGNED NOT NULL,
  operator_id BIGINT UNSIGNED NULL,
  remark VARCHAR(500) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_inventory_logs_event_key (event_key),
  KEY idx_inventory_logs_inventory (inventory_id, created_at),
  CONSTRAINT fk_inventory_logs_inventory FOREIGN KEY (inventory_id) REFERENCES ssj_inventories (id),
  CONSTRAINT fk_inventory_logs_operator FOREIGN KEY (operator_id) REFERENCES ssj_users (id),
  CONSTRAINT chk_inventory_logs_type CHECK (`type` IN (
    'inbound', 'outbound', 'adjust', 'stocktake', 'reserve', 'release'
  ))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_suppliers (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  name VARCHAR(128) NOT NULL,
  contact VARCHAR(64) NULL,
  phone VARCHAR(64) NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'active',
  remark VARCHAR(500) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_suppliers_name (name),
  KEY idx_suppliers_status (status, created_at, id),
  CONSTRAINT chk_suppliers_status CHECK (status IN ('active', 'disabled'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_procurement_orders (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  procurement_no VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  product_id BIGINT UNSIGNED NOT NULL,
  sku_id BIGINT UNSIGNED NULL,
  supplier_id BIGINT UNSIGNED NULL,
  supplier_name VARCHAR(128) NOT NULL,
  supplier_contact VARCHAR(128) NULL,
  quantity INT UNSIGNED NOT NULL DEFAULT 1,
  unit_cost DECIMAL(18, 4) NOT NULL DEFAULT 0,
  total_cost DECIMAL(18, 4) NOT NULL DEFAULT 0,
  currency CHAR(3) NOT NULL DEFAULT 'CNY',
  status VARCHAR(32) NOT NULL DEFAULT 'draft',
  warehouse_id BIGINT UNSIGNED NULL,
  expected_at DATETIME(6) NULL,
  received_at DATETIME(6) NULL,
  remark VARCHAR(1000) NULL,
  created_by BIGINT UNSIGNED NULL,
  updated_by BIGINT UNSIGNED NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_procurement_orders_no (procurement_no),
  KEY idx_procurement_orders_status (status, created_at, id),
  KEY idx_procurement_orders_product (product_id),
  KEY idx_procurement_orders_supplier (supplier_name),
  KEY idx_procurement_orders_supplier_id (supplier_id),
  CONSTRAINT fk_procurement_orders_product FOREIGN KEY (product_id) REFERENCES ssj_products (id),
  CONSTRAINT fk_procurement_orders_sku FOREIGN KEY (sku_id) REFERENCES ssj_product_skus (id),
  CONSTRAINT fk_procurement_orders_supplier FOREIGN KEY (supplier_id) REFERENCES ssj_suppliers (id),
  CONSTRAINT fk_procurement_orders_warehouse FOREIGN KEY (warehouse_id) REFERENCES ssj_warehouses (id),
  CONSTRAINT fk_procurement_orders_created_by FOREIGN KEY (created_by) REFERENCES ssj_users (id),
  CONSTRAINT fk_procurement_orders_updated_by FOREIGN KEY (updated_by) REFERENCES ssj_users (id),
  CONSTRAINT chk_procurement_orders_status CHECK (status IN ('draft', 'ordered', 'received', 'cancelled')),
  CONSTRAINT chk_procurement_orders_quantity CHECK (quantity > 0),
  CONSTRAINT chk_procurement_orders_cost CHECK (unit_cost >= 0 AND total_cost >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_job_items (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  job_id BIGINT UNSIGNED NOT NULL,
  target_type VARCHAR(32) NOT NULL,
  target_id BIGINT UNSIGNED NULL,
  account_id BIGINT UNSIGNED NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'queued',
  attempts INT UNSIGNED NOT NULL DEFAULT 0,
  error VARCHAR(1000) NULL,
  next_retry_at DATETIME(6) NULL,
  result JSON NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_job_items_job (job_id, status),
  KEY idx_job_items_retry (status, next_retry_at),
  CONSTRAINT fk_job_items_job FOREIGN KEY (job_id) REFERENCES ssj_jobs (id),
  CONSTRAINT fk_job_items_account FOREIGN KEY (account_id) REFERENCES ssj_platform_accounts (id),
  CONSTRAINT chk_job_items_status CHECK (status IN (
    'queued', 'running', 'retrying', 'succeeded', 'failed', 'cancelled', 'needs_review', 'unknown'
  ))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_task_execution_logs (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  job_item_id BIGINT UNSIGNED NOT NULL,
  request_id VARCHAR(64) NULL,
  attempt INT UNSIGNED NOT NULL,
  result VARCHAR(32) NOT NULL,
  error VARCHAR(1000) NULL,
  payload JSON NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_task_execution_logs_item (job_item_id, attempt),
  CONSTRAINT fk_task_execution_logs_item FOREIGN KEY (job_item_id) REFERENCES ssj_job_items (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_webhook_events (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  account_id BIGINT UNSIGNED NOT NULL,
  external_event_id VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  event_type VARCHAR(64) NOT NULL,
  payload JSON NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'received',
  error VARCHAR(1000) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  processed_at DATETIME(6) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_webhook_events_external (account_id, external_event_id),
  KEY idx_webhook_events_status (status, created_at),
  CONSTRAINT fk_webhook_events_account FOREIGN KEY (account_id) REFERENCES ssj_platform_accounts (id),
  CONSTRAINT chk_webhook_events_status CHECK (status IN ('received', 'processed', 'ignored', 'failed'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_outbox_events (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  event_key VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  event_type VARCHAR(64) NOT NULL,
  payload JSON NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'pending',
  attempts INT UNSIGNED NOT NULL DEFAULT 0,
  next_attempt_at DATETIME(6) NULL,
  last_error VARCHAR(1000) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  published_at DATETIME(6) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_outbox_events_event_key (event_key),
  KEY idx_outbox_events_pending (status, next_attempt_at),
  CONSTRAINT chk_outbox_events_status CHECK (status IN ('pending', 'published', 'failed'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_operation_logs (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  actor_id BIGINT UNSIGNED NULL,
  action VARCHAR(64) NOT NULL,
  object_type VARCHAR(64) NOT NULL,
  object_id VARCHAR(64) NULL,
  changes JSON NULL,
  ip VARCHAR(64) NULL,
  request_id VARCHAR(64) NULL,
  result VARCHAR(32) NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_operation_logs_object (object_type, object_id, created_at),
  KEY idx_operation_logs_actor (actor_id, created_at),
  CONSTRAINT fk_operation_logs_actor FOREIGN KEY (actor_id) REFERENCES ssj_users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_api_traces (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  request_id VARCHAR(64) NOT NULL,
  method VARCHAR(10) NOT NULL,
  path VARCHAR(255) NOT NULL,
  status_code INT NOT NULL,
  duration_ms INT NOT NULL DEFAULT 0,
  user_id BIGINT UNSIGNED NULL,
  username VARCHAR(64) NULL,
  client_ip VARCHAR(64) NULL,
  request_query TEXT NULL,
  request_body TEXT NULL,
  response_body TEXT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_api_traces_created (created_at),
  KEY idx_api_traces_request (request_id),
  KEY idx_api_traces_path (path, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_business_events (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  trace_id VARCHAR(64) NULL,
  entity_type VARCHAR(32) NOT NULL,
  entity_id BIGINT UNSIGNED NULL,
  entity_no VARCHAR(64) NULL,
  action VARCHAR(64) NOT NULL,
  status VARCHAR(16) NOT NULL DEFAULT 'succeeded',
  message VARCHAR(255) NULL,
  detail JSON NULL,
  actor_id BIGINT UNSIGNED NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_business_events_entity (entity_type, entity_id, created_at),
  KEY idx_business_events_trace (trace_id),
  KEY idx_business_events_action (action, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_system_configs (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  config_key VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  `value` JSON NOT NULL,
  description VARCHAR(255) NULL,
  updated_by BIGINT UNSIGNED NULL,
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_system_configs_key (config_key),
  CONSTRAINT fk_system_configs_updated_by FOREIGN KEY (updated_by) REFERENCES ssj_users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_notification_records (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  recipient_id BIGINT UNSIGNED NOT NULL,
  level VARCHAR(32) NOT NULL DEFAULT 'info',
  `type` VARCHAR(64) NOT NULL,
  title VARCHAR(255) NOT NULL,
  read_at DATETIME(6) NULL,
  payload JSON NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_notifications_recipient (recipient_id, read_at, created_at),
  CONSTRAINT fk_notifications_recipient FOREIGN KEY (recipient_id) REFERENCES ssj_users (id),
  CONSTRAINT chk_notifications_level CHECK (level IN ('info', 'warning', 'error'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ssj_exchange_rates (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  base_currency CHAR(3) NOT NULL,
  quote_currency CHAR(3) NOT NULL DEFAULT 'CNY',
  rate DECIMAL(18, 8) NOT NULL,
  source VARCHAR(64) NOT NULL,
  effective_at DATETIME(6) NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_exchange_rates_point (base_currency, quote_currency, effective_at),
  CONSTRAINT chk_exchange_rates_rate CHECK (rate > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

INSERT IGNORE INTO ssj_roles (code, name, description, is_system) VALUES
  ('super_admin', '超级管理员', '全部模块、员工、角色、授权及配置', 1);

INSERT IGNORE INTO ssj_permissions (code, name, perm_type) VALUES
  ('menu.dashboard', '数据概览', 'menu'),
  ('menu.products', '全部商品', 'menu'),
  ('menu.products.create', '新增商品', 'menu'),
  ('menu.categories', '商品分类', 'menu'),
  ('menu.brands', '品牌', 'menu'),
  ('menu.reviews', '商品审核', 'menu'),
  ('menu.products.archived', '归档商品', 'menu'),
  ('menu.procurement', '采购管理', 'menu'),
  ('menu.suppliers', '供应商', 'menu'),
  ('menu.ai.recognition', '图片识别', 'menu'),
  ('menu.ai.records', '识别记录', 'menu'),
  ('menu.collection', 'Job 爬虫', 'menu'),
  ('menu.collection.records', '爬虫 Job 列表', 'menu'),
  ('menu.import', 'Excel 导入', 'menu'),
  ('menu.publishing', '发布向导', 'menu'),
  ('menu.publishing.batch', '批量上架', 'menu'),
  ('menu.publishing.unpublish', '批量下架', 'menu'),
  ('menu.publishing.store_unpublish', '整店下架', 'menu'),
  ('menu.publishing.records', '挂售任务', 'menu'),
  ('menu.platforms', '店铺账号', 'menu'),
  ('menu.platforms.wechat', '小程序', 'menu'),
  ('menu.platforms.fen95', '95分', 'menu'),
  ('menu.platforms.ebay', 'eBay', 'menu'),
  ('menu.platforms.hongbulin', '红布林', 'menu'),
  ('menu.platforms.mappings', '字段映射', 'menu'),
  ('menu.platforms.auth', '授权配置', 'menu'),
  ('menu.orders', '订单管理', 'menu'),
  ('menu.inventory', '库存管理', 'menu'),
  ('menu.tasks', '任务中心', 'menu'),
  ('task.manage', '管理定时任务', 'button'),
  ('menu.system.users', '员工', 'menu'),
  ('menu.system.roles', '角色', 'menu'),
  ('menu.system.permissions', '权限', 'menu'),
  ('menu.system.menus', '菜单管理', 'menu'),
  ('menu.system.logs', '操作日志', 'menu'),
  ('menu.system.settings', '系统设置', 'menu'),
  ('menu.system.notifications', '通知管理', 'menu'),
  ('menu.system.traces', '接口追踪', 'menu'),
  ('menu.system.webhooks', 'Webhook 回调', 'menu'),
  ('product.create', '新建商品', 'button'),
  ('product.update', '编辑商品', 'button'),
  ('product.archive', '归档商品', 'button'),
  ('product.review', '审核商品', 'button'),
  ('product.price.batch', '售价批改', 'button'),
  ('product.cost.view', '查看成本价', 'button'),
  ('product.export', '导出商品', 'button'),
  ('product.import', '导入商品', 'button'),
  ('procurement.create', '新建采购单', 'button'),
  ('procurement.update', '编辑采购单', 'button'),
  ('procurement.receive', '采购入库', 'button'),
  ('procurement.cancel', '取消采购单', 'button'),
  ('publishing.publish', '发布上架', 'button'),
  ('publishing.unpublish', '下架', 'button'),
  ('publishing.store_unpublish', '整店下架', 'button'),
  ('order.ship', '订单发货', 'button'),
  ('order.refund', '订单退款', 'button'),
  ('order.export', '导出订单', 'button'),
  ('inventory.adjust', '库存调整', 'button'),
  ('inventory.stocktake', '库存盘点', 'button'),
  ('account.authorize', '店铺授权', 'button'),
  ('data.export', '导出报表', 'data'),
  ('user.manage', '管理员工', 'button'),
  ('role.manage', '管理角色', 'button'),
  ('menu.manage', '管理菜单', 'button'),
  ('settings.manage', '修改系统配置', 'button');

-- 菜单目录节点（只用于组织菜单/按钮树，不参与前端路由）
INSERT IGNORE INTO ssj_permissions (code, name, perm_type, sort_order) VALUES
  ('group.workspace', '工作台', 'menu', 10),
  ('group.products', '商品管理', 'menu', 20),
  ('group.ai', 'AI 与采集', 'menu', 30),
  ('group.publishing', '发布中心', 'menu', 40),
  ('group.platforms', '平台管理', 'menu', 50),
  ('group.orders', '订单管理', 'menu', 60),
  ('group.tasks', '任务中心', 'menu', 80),
  ('group.system', '系统管理', 'menu', 90);

-- 菜单节点挂到目录下
UPDATE ssj_permissions child
JOIN ssj_permissions parent ON parent.code = CASE
  WHEN child.code = 'menu.dashboard' THEN 'group.workspace'
  WHEN child.code LIKE 'menu.products%' OR child.code IN ('menu.categories', 'menu.brands', 'menu.reviews', 'menu.import', 'menu.procurement', 'menu.suppliers', 'menu.inventory') THEN 'group.products'
  WHEN child.code LIKE 'menu.ai.%' OR child.code LIKE 'menu.collection%' THEN 'group.ai'
  WHEN child.code LIKE 'menu.publishing%' THEN 'group.publishing'
  WHEN child.code LIKE 'menu.platforms%' THEN 'group.platforms'
  WHEN child.code = 'menu.orders' THEN 'group.orders'
  WHEN child.code = 'menu.tasks' THEN 'group.tasks'
  WHEN child.code LIKE 'menu.system%' THEN 'group.system'
  ELSE NULL
END
SET child.parent_id = parent.id
WHERE child.parent_id IS NULL;

-- 按钮节点挂到对应菜单下
UPDATE ssj_permissions child
JOIN ssj_permissions parent ON parent.code = CASE
  WHEN child.code LIKE 'product.%' THEN 'menu.products'
  WHEN child.code LIKE 'procurement.%' THEN 'menu.procurement'
  WHEN child.code LIKE 'publishing.%' THEN 'menu.publishing'
  WHEN child.code LIKE 'order.%' THEN 'menu.orders'
  WHEN child.code LIKE 'inventory.%' THEN 'menu.inventory'
  WHEN child.code = 'account.authorize' THEN 'menu.platforms.auth'
  WHEN child.code = 'data.export' THEN 'menu.dashboard'
  WHEN child.code = 'user.manage' THEN 'menu.system.users'
  WHEN child.code = 'role.manage' THEN 'menu.system.roles'
  WHEN child.code = 'menu.manage' THEN 'menu.system.menus'
  WHEN child.code = 'settings.manage' THEN 'menu.system.settings'
  WHEN child.code = 'task.manage' THEN 'menu.tasks'
  ELSE NULL
END
SET child.parent_id = parent.id
WHERE child.parent_id IS NULL AND child.code NOT LIKE 'menu.%' AND child.code NOT LIKE 'group.%';

INSERT IGNORE INTO ssj_role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM ssj_roles r
CROSS JOIN ssj_permissions p
WHERE r.code = 'super_admin';

INSERT IGNORE INTO ssj_platforms (code, name, capabilities, enabled) VALUES
  ('wechat_mp', '微信小程序', JSON_OBJECT(
    'publish', TRUE, 'unpublish', TRUE, 'update_stock', TRUE, 'orders', TRUE,
    'oauth', FALSE, 'automation_enabled', FALSE, 'mode', 'manual'
  ), 1),
  ('fen95', '95分', JSON_OBJECT(
    'publish', TRUE, 'unpublish', TRUE, 'update_stock', TRUE, 'orders', TRUE,
    'oauth', FALSE, 'automation_enabled', FALSE, 'mode', 'manual'
  ), 1),
  ('ebay', 'eBay', JSON_OBJECT(
    'publish', TRUE, 'unpublish', TRUE, 'update_stock', TRUE, 'update_price', TRUE, 'orders', TRUE,
    'oauth', TRUE, 'automation_enabled', FALSE, 'mode', 'manual'
  ), 1),
  ('hongbulin', '红布林', JSON_OBJECT(
    'publish', TRUE, 'unpublish', TRUE, 'update_stock', TRUE, 'orders', TRUE,
    'oauth', FALSE, 'automation_enabled', FALSE, 'mode', 'manual'
  ), 1);

INSERT IGNORE INTO ssj_collection_sources (code, name, allowed_domains, enabled) VALUES
  ('url', '通用站点爬虫', JSON_ARRAY('95fen.cn', '95fen.com', 'plum.red', 'hongbulin.com', 'erp.zhier.com', 'goofish.com', 'item.taobao.com', 'detail.tmall.com'), 1),
  ('excel', 'Excel 链接', JSON_ARRAY(), 0),
  ('official_api', '官方 API', JSON_ARRAY(), 0);

INSERT IGNORE INTO ssj_warehouses (code, name, status) VALUES
  ('MAIN', '默认仓', 'enabled');

INSERT IGNORE INTO ssj_system_configs (config_key, `value`, description) VALUES
  ('schema.version', JSON_QUOTE('1.1.0'), 'init.sql 基线版本'),
  ('upload.max_files', CAST(20 AS JSON), '单组识别图片数量上限'),
  ('upload.max_bytes', CAST(10485760 AS JSON), '单张图片大小上限，字节'),
  ('upload.allowed_mime', JSON_ARRAY('image/jpeg', 'image/png', 'image/webp'), '允许的图片类型'),
  ('upload.product_storage', JSON_QUOTE('both'), '商品主图默认存储：local 仅本地、cos 仅腾讯云 COS、both 本地与 COS 双写'),
  ('task.batch_sku_limit', CAST(1000 AS JSON), '单批任务 SKU 上限'),
  ('page.default_size', CAST(20 AS JSON), '默认分页大小'),
  ('page.max_size', CAST(100 AS JSON), '最大分页大小'),
  ('fx.quote_currency', JSON_QUOTE('CNY'), '汇总销售额的报价币种，汇率写入 exchange_rates'),
  ('fx.usd_cny_rate', CAST(7.2 AS JSON), 'eBay 挂售人民币转美元的汇率（1 USD = X CNY），exchange_rates 无数据时生效'),
  ('ai.recognition_timeout_seconds', CAST(60 AS JSON), '单次识别超时秒数'),
  ('site.name', JSON_QUOTE('商城运营'), '站点名称，显示在管理端品牌与登录页'),
  ('site.description', JSON_QUOTE('跨境商品采购、刊登与订单运营中枢'), '站点一句话描述'),
  ('site.copyright', JSON_QUOTE('© 2026 商城运营'), '页面底部版权信息'),
  ('site.icp', JSON_QUOTE(''), 'ICP 备案号，留空则不展示'),
  ('ai.model.enabled', CAST(0 AS JSON), '启用模型识别（关闭时识别任务回退演示模式）'),
  ('ai.model.provider', JSON_QUOTE('openai'), '模型服务商：openai / azure / dashscope / deepseek / ollama / custom'),
  ('ai.model.name', JSON_QUOTE('gpt-4o'), '模型名称，如 gpt-4o、qwen-vl-max'),
  ('ai.model.base_url', JSON_QUOTE('https://api.openai.com/v1'), 'API Base URL，OpenAI 兼容接口'),
  ('ai.model.api_key', JSON_QUOTE(''), 'API 密钥，仅保存在服务端'),
  ('ai.model.vision', CAST(1 AS JSON), '启用图片视觉输入，关闭时仅文本识别'),
  ('ai.model.temperature', CAST(0.2 AS JSON), '生成温度 0–2，越高越随机'),
  ('ai.model.max_tokens', CAST(2048 AS JSON), '单次生成的最大输出 tokens');

-- 默认定时任务：由 Celery beat 的调度扫描器（每 30 秒）按 cron 触发
INSERT IGNORE INTO ssj_scheduled_jobs
  (name, job_group, task_key, parameters, cron_expression, misfire_policy, concurrent, status, remark)
VALUES
  ('小程序订单同步', '订单同步', 'orders.sync_miniprogram', NULL, '*/5 * * * *', 'immediate', 1, 'running',
   '每 5 分钟拉取微信小程序订单增量，游标由同步日志维护'),
  ('eBay 订单同步', '订单同步', 'orders.sync_ebay', NULL, '*/5 * * * *', 'immediate', 1, 'running',
   '每 5 分钟拉取 eBay Fulfillment 订单增量，游标由 order_sync_logs 维护');
