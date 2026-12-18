-- =====================================================================
-- ePerolehan Account Creation Agent - local database (XAMPP / MariaDB)
-- =====================================================================
CREATE DATABASE IF NOT EXISTS eperolehan_accounts
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE eperolehan_accounts;

SET FOREIGN_KEY_CHECKS = 0;
DROP VIEW  IF EXISTS v_account_progress, v_phase_failures;
DROP TABLE IF EXISTS screenshots, phase_runs, pipeline_runs,
  account_credentials, account_category_codes, accounts,
  business_type_availability, state_defaults, business_types,
  account_types, environments;
SET FOREIGN_KEY_CHECKS = 1;

-- =====================================================================
-- LOOKUP TABLES
-- =====================================================================
CREATE TABLE environments (
  id          TINYINT UNSIGNED PRIMARY KEY,
  code        VARCHAR(10)  NOT NULL UNIQUE,
  name        VARCHAR(60)  NOT NULL
) ENGINE=InnoDB;

CREATE TABLE account_types (
  id                       TINYINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  type_key                 VARCHAR(30)  NOT NULL UNIQUE,
  display_name             VARCHAR(120) NOT NULL,
  portal_account_type      VARCHAR(10)  NOT NULL,          -- 'Basic' | 'MOF'
  portal_supplier_type     VARCHAR(20)  NOT NULL DEFAULT '',
  requires_category_code   TINYINT(1)   NOT NULL DEFAULT 0,
  recommended_bidang_range VARCHAR(60)  NULL,
  default_category_code    CHAR(6)      NULL
) ENGINE=InnoDB;

CREATE TABLE business_types (
  id                       SMALLINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  type_key                 VARCHAR(30)  NOT NULL UNIQUE,
  label                    VARCHAR(120) NOT NULL,
  region                   ENUM('peninsular','sabah','sarawak') NOT NULL,
  reg_no_rule              VARCHAR(20)  NOT NULL,
  personnel_shape          VARCHAR(30)  NOT NULL,
  capital_shape            VARCHAR(30)  NOT NULL,
  default_state            VARCHAR(60)  NOT NULL,
  default_division         VARCHAR(40)  NULL,
  default_district         VARCHAR(60)  NOT NULL,
  default_city             VARCHAR(60)  NOT NULL,
  default_postcode         CHAR(5)      NOT NULL,
  default_local_authority  VARCHAR(80)  NULL
) ENGINE=InnoDB;

CREATE TABLE state_defaults (
  id               TINYINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  state_name       VARCHAR(60) NOT NULL UNIQUE,
  division         VARCHAR(40) NULL,
  district         VARCHAR(60) NOT NULL,
  city             VARCHAR(60) NOT NULL,
  postcode         CHAR(5)     NOT NULL,
  tel_area         VARCHAR(4)  NOT NULL,
  local_authority  VARCHAR(80) NULL
) ENGINE=InnoDB;

-- Which business types are valid for which account type, per environment
CREATE TABLE business_type_availability (
  account_type_id  TINYINT UNSIGNED  NOT NULL,
  business_type_id SMALLINT UNSIGNED NOT NULL,
  environment_id   TINYINT UNSIGNED  NOT NULL,
  PRIMARY KEY (account_type_id, business_type_id, environment_id),
  FOREIGN KEY (account_type_id)  REFERENCES account_types(id),
  FOREIGN KEY (business_type_id) REFERENCES business_types(id),
  FOREIGN KEY (environment_id)   REFERENCES environments(id)
) ENGINE=InnoDB;

-- =====================================================================
-- CORE TABLES
-- =====================================================================
CREATE TABLE accounts (
  id               BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  environment_id   TINYINT UNSIGNED  NOT NULL,
  account_type_id  TINYINT UNSIGNED  NOT NULL,
  business_type_id SMALLINT UNSIGNED NOT NULL,
  username_ic      VARCHAR(20)  NOT NULL,       -- text: keeps leading zeros
  company_name     VARCHAR(255) NOT NULL,
  owner_name       VARCHAR(150) NOT NULL DEFAULT 'Pengarah Ujian',
  reg_no           VARCHAR(40)  NOT NULL,
  state_name       VARCHAR(60)  NOT NULL,
  email            VARCHAR(150) NOT NULL,
  application_no   VARCHAR(30)  NULL,
  target_state     ENUM('full','registered','activated','declared',
                        'mof_approved','pending_softcert') NOT NULL DEFAULT 'full',
  overall_status   ENUM('in_progress','pending_softcert_issuance',
                        'fully_completed','incomplete','failed') NOT NULL DEFAULT 'in_progress',
  created_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uq_env_username (environment_id, username_ic),
  KEY idx_company (company_name),
  KEY idx_status (overall_status),
  FOREIGN KEY (environment_id)   REFERENCES environments(id),
  FOREIGN KEY (account_type_id)  REFERENCES account_types(id),
  FOREIGN KEY (business_type_id) REFERENCES business_types(id)
) ENGINE=InnoDB;

CREATE TABLE account_category_codes (
  account_id         BIGINT UNSIGNED PRIMARY KEY,
  mode               ENUM('not_applicable','default','exact_code','explicit_parts') NOT NULL,
  requested_code     VARCHAR(20)  NOT NULL,
  lvl1               VARCHAR(10)  NULL,
  lvl2               VARCHAR(10)  NULL,
  lvl3               VARCHAR(10)  NULL,
  selected_category  VARCHAR(255) NULL,           -- e.g. '22 - ... > 15 - ... > 01 - ...'
  FOREIGN KEY (account_id) REFERENCES accounts(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- Test credentials only. Plain text, same as the current JSON checkpoints.
-- Drop or restrict this table before sharing the database with anyone.
CREATE TABLE account_credentials (
  account_id   BIGINT UNSIGNED PRIMARY KEY,
  password     VARCHAR(100) NOT NULL,
  softcert_pin VARCHAR(50)  NULL,
  updated_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  FOREIGN KEY (account_id) REFERENCES accounts(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- =====================================================================
-- RUN HISTORY
-- =====================================================================
CREATE TABLE pipeline_runs (
  id                    BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  account_id            BIGINT UNSIGNED NOT NULL,
  target_state          VARCHAR(20) NOT NULL DEFAULT 'full',
  headless              TINYINT(1)  NOT NULL DEFAULT 0,
  complete_digicert_pin TINYINT(1)  NOT NULL DEFAULT 1,
  resume_from_checkpoint TINYINT(1) NOT NULL DEFAULT 1,
  status                ENUM('running','ok','partial_success','error','validation_error')
                        NOT NULL DEFAULT 'running',
  failed_phase          VARCHAR(40) NULL,
  warnings              JSON        NULL,
  checkpoint_file       VARCHAR(500) NULL,
  started_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  finished_at           TIMESTAMP NULL,
  KEY idx_account (account_id),
  KEY idx_status (status),
  FOREIGN KEY (account_id) REFERENCES accounts(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE phase_runs (
  id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  run_id        BIGINT UNSIGNED NOT NULL,
  account_id    BIGINT UNSIGNED NOT NULL,        -- denormalised for simple queries
  phase         ENUM('phase1_registered','phase2_activated',
                     'phase3_post_login','phase4_digicert_enroled') NOT NULL,
  status        ENUM('ok','error','skipped') NOT NULL,
  error_message TEXT        NULL,
  result_json   JSON        NULL,                -- raw output from the phase
  started_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  finished_at   TIMESTAMP NULL,
  KEY idx_account_phase (account_id, phase, status),
  FOREIGN KEY (run_id)     REFERENCES pipeline_runs(id) ON DELETE CASCADE,
  FOREIGN KEY (account_id) REFERENCES accounts(id)      ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE screenshots (
  id           BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  account_id   BIGINT UNSIGNED NOT NULL,
  phase_run_id BIGINT UNSIGNED NULL,
  kind         VARCHAR(30)  NOT NULL,            -- page1, admin, result, declare, approved, final, digicert
  file_path    VARCHAR(500) NOT NULL,
  created_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  KEY idx_account (account_id),
  FOREIGN KEY (account_id)   REFERENCES accounts(id)   ON DELETE CASCADE,
  FOREIGN KEY (phase_run_id) REFERENCES phase_runs(id) ON DELETE SET NULL
) ENGINE=InnoDB;

-- =====================================================================
-- SEED DATA
-- =====================================================================
INSERT INTO environments (id, code, name) VALUES
  (1, 'UAT', 'User Acceptance Testing'),
  (2, 'SIT', 'System Integration Testing');

INSERT INTO account_types
  (type_key, display_name, portal_account_type, portal_supplier_type,
   requires_category_code, recommended_bidang_range, default_category_code) VALUES
  ('basic',          'Basic Account',                                                   'Basic', '',           0, NULL,              NULL),
  ('mof_contractor', 'MOF Contractor (Kontraktor - Supply & Services)',                 'MOF',   'Contractor', 1, '01xxxx - 22xxxx', '040101'),
  ('mof_consultant', 'MOF Consultant (Perunding - Physical / Non-Physical Consultancy)','MOF',   'Consultant', 1, '33xxxx - 34xxxx', '340101');

INSERT INTO business_types
  (type_key, label, region, reg_no_rule, personnel_shape, capital_shape,
   default_state, default_division, default_district, default_city,
   default_postcode, default_local_authority) VALUES
  ('rob_sole',          'ROB - Sole-Proprietorship',                        'peninsular','rob',          'sole_prop',          'single_owner',        'SELANGOR','',        'GOMBAK',      'GOMBAK SETIA','53100',NULL),
  ('rob_partnership',   'ROB - Partnership',                                'peninsular','rob',          'partnership',        'two_owners',          'JOHOR',   NULL,      'JOHOR BAHRU', 'JOHOR BAHRU', '80000',NULL),
  ('roc_sdn_bhd',       'ROC - Sdn Bhd',                                    'peninsular','roc',          'company_2_directors','two_owners',          'JOHOR',   NULL,      'JOHOR BAHRU', 'JOHOR BAHRU', '80000',NULL),
  ('roc_bhd',           'ROC - Bhd',                                        'peninsular','roc',          'company_2_directors','two_owners',          'JOHOR',   NULL,      'JOHOR BAHRU', 'JOHOR BAHRU', '80000',NULL),
  ('sabah_sole',        'Business Registration In Sabah (Sole-Proprietorship)','sabah', 'sabah_sarawak', 'sole_prop',          'single_owner',        'SABAH',   NULL,      'BEAUFORT',    'BEAUFORT',    '88000','Majlis Perbandaran Tawau'),
  ('sabah_partnership', 'Business Registration In Sabah (Partnership)',     'sabah',     'sabah_sarawak','partnership',        'two_owners',          'SABAH',   NULL,      'BEAUFORT',    'BEAUFORT',    '88000','Majlis Perbandaran Tawau'),
  ('sarawak_sole',      'Business Registration In Sarawak (Sole-Proprietorship)','sarawak','sabah_sarawak','sole_prop',        'single_owner',        'SARAWAK', 'KUCHING', 'KUCHING',     'KUCHING',     '93000','DBKU'),
  ('sarawak_partnership','Business Registration In Sarawak (Partnership)',  'sarawak',   'sabah_sarawak','partnership',        'two_owners',          'SARAWAK', 'KUCHING', 'KUCHING',     'KUCHING',     '93000','DBKU'),
  ('llp',               'Limited Liability Partnership (LLP)',              'peninsular','llp',          'partnership',        'two_owners',          'JOHOR',   NULL,      'JOHOR BAHRU', 'JOHOR BAHRU', '80000',NULL),
  ('cooperative',       'Cooperative (Registered With SKM)',                'peninsular','cooperative',  'member_body',        'cooperative_totals',  'JOHOR',   NULL,      'JOHOR BAHRU', 'JOHOR BAHRU', '80000',NULL),
  ('society',           'Society',                                          'peninsular','sabah_sarawak','member_body',        'cooperative_totals',  'JOHOR',   NULL,      'JOHOR BAHRU', 'JOHOR BAHRU', '80000',NULL),
  ('ros',               'ROS - Organization (Registered With JPPM)',        'peninsular','ros',          'member_body',        'bumi_only',           'JOHOR',   NULL,      'JOHOR BAHRU', 'JOHOR BAHRU', '80000',NULL),
  ('organization',      'Organization (Others)',                            'peninsular','sabah_sarawak','member_body',        'bumi_only',           'JOHOR',   NULL,      'JOHOR BAHRU', 'JOHOR BAHRU', '80000',NULL),
  ('individual',        'Individual',                                       'peninsular','sabah_sarawak','sole_prop',          'single_owner',        'JOHOR',   NULL,      'JOHOR BAHRU', 'JOHOR BAHRU', '80000',NULL),
  ('professional_body', 'Professional Body',                                'peninsular','sabah_sarawak','consultant_4_tier',  'single_owner',        'JOHOR',   NULL,      'JOHOR BAHRU', 'JOHOR BAHRU', '80000',NULL);
UPDATE business_types SET default_division = NULL WHERE default_division = '';

INSERT INTO state_defaults
  (state_name, division, district, city, postcode, tel_area, local_authority) VALUES
  ('SABAH',                            NULL,     'BEAUFORT',          'BEAUFORT',          '88000','088','Majlis Perbandaran Tawau'),
  ('SARAWAK',                          'KUCHING','KUCHING',           'KUCHING',           '93000','082','DBKU'),
  ('SELANGOR',                         NULL,     'GOMBAK',            'GOMBAK SETIA',      '53100','03', NULL),
  ('JOHOR',                            NULL,     'JOHOR BAHRU',       'JOHOR BAHRU',       '80000','07', NULL),
  ('WILAYAH PERSEKUTUAN KUALA LUMPUR', NULL,     'W.P. KUALA LUMPUR', 'KUALA LUMPUR',      '50000','03', NULL),
  ('KEDAH',                            NULL,     'BALING',            'BALING',            '09100','04', NULL),
  ('KELANTAN',                         NULL,     'KOTA BHARU',        'KOTA BHARU',        '15000','09', NULL),
  ('PULAU PINANG',                     NULL,     'TIMUR LAUT',        'GEORGETOWN',        '10000','04', NULL),
  ('PERAK',                            NULL,     'KINTA',             'IPOH',              '30000','05', NULL),
  ('PAHANG',                           NULL,     'KUANTAN',           'KUANTAN',           '25000','09', NULL),
  ('MELAKA',                           NULL,     'MELAKA TENGAH',     'MELAKA',            '75000','06', NULL),
  ('NEGERI SEMBILAN',                  NULL,     'SEREMBAN',          'SEREMBAN',          '70000','06', NULL),
  ('TERENGGANU',                       NULL,     'KUALA TERENGGANU',  'KUALA TERENGGANU',  '20000','09', NULL),
  ('PERLIS',                           NULL,     'KANGAR',            'KANGAR',            '01000','04', NULL);

-- Availability matrix (mirrors allowed_by_account + sit_contractor_available)
INSERT INTO business_type_availability (account_type_id, business_type_id, environment_id)
SELECT a.id, b.id, e.id
FROM account_types a
JOIN business_types b
JOIN environments e
WHERE (a.type_key = 'basic' AND b.type_key IN (
         'sabah_partnership','sabah_sole','sarawak_partnership','sarawak_sole',
         'rob_partnership','rob_sole','roc_bhd','roc_sdn_bhd','llp',
         'cooperative','society','ros','organization','individual'))
   OR (a.type_key = 'mof_contractor' AND b.type_key IN (
         'sabah_partnership','sabah_sole','sarawak_partnership','sarawak_sole',
         'rob_partnership','rob_sole','roc_bhd','roc_sdn_bhd','llp',
         'cooperative','society','ros','organization')
       AND NOT (e.code = 'SIT' AND b.type_key IN ('ros','organization')))
   OR (a.type_key = 'mof_consultant' AND b.type_key IN (
         'sabah_partnership','sabah_sole','sarawak_partnership','sarawak_sole',
         'rob_partnership','rob_sole','roc_bhd','roc_sdn_bhd','llp',
         'professional_body'));

-- =====================================================================
-- VIEWS
-- =====================================================================
-- Progress is derived from phase history, so it can never drift out of sync.
CREATE VIEW v_account_progress AS
SELECT
  a.id                AS account_id,
  e.code              AS environment,
  at.display_name     AS account_type,
  bt.label            AS business_type,
  a.username_ic,
  a.company_name,
  a.application_no,
  a.target_state,
  a.overall_status,
  (SELECT GROUP_CONCAT(DISTINCT p.phase ORDER BY p.phase)
     FROM phase_runs p WHERE p.account_id = a.id AND p.status = 'ok') AS completed_phases,
  (SELECT COUNT(DISTINCT p.phase)
     FROM phase_runs p WHERE p.account_id = a.id AND p.status = 'ok') AS completed_count,
  CASE a.target_state
    WHEN 'registered' THEN 1
    WHEN 'activated'  THEN 2
    WHEN 'full'       THEN 4
    ELSE 3
  END                 AS expected_count,
  a.updated_at
FROM accounts a
JOIN environments   e  ON e.id  = a.environment_id
JOIN account_types  at ON at.id = a.account_type_id
JOIN business_types bt ON bt.id = a.business_type_id;

-- How often each phase fails, per environment
CREATE VIEW v_phase_failures AS
SELECT e.code AS environment, p.phase,
       COUNT(*) AS error_count,
       MAX(p.finished_at) AS last_error_at
FROM phase_runs p
JOIN accounts a     ON a.id = p.account_id
JOIN environments e ON e.id = a.environment_id
WHERE p.status = 'error'
GROUP BY e.code, p.phase;
-- Sync additions
ALTER TABLE accounts
  ADD COLUMN job_snapshot JSON NULL AFTER overall_status;

ALTER TABLE phase_runs
  ADD COLUMN result_hash CHAR(32) NULL AFTER result_json,
  ADD UNIQUE KEY uq_run_phase (run_id, phase),
  ADD KEY idx_hash (account_id, phase, result_hash);