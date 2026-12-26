-- Mockstra Bank — Dedicated Owner & Admin Security SQLite Schema (Database 2)
-- Strictly separated physical SQLite file from Customer Banking (Database 1).
-- Zero customer financial balances, card numbers, or transaction ledgers are stored here.

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA busy_timeout = 10000;
PRAGMA temp_store = MEMORY;

-- 1. Authoritative Database 2 Identity & Schema Version
CREATE TABLE IF NOT EXISTS database_identity (
    id                     INTEGER PRIMARY KEY CHECK (id = 1),
    database_instance_uuid TEXT    NOT NULL UNIQUE,
    environment_name       TEXT    NOT NULL,
    schema_version         TEXT    NOT NULL,
    initialized_at         TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- 2. Singleton Owner Principal Identity (AES-GCM encrypted PII + keyed HMAC verifiers + Argon2id bootstrap secret)
CREATE TABLE IF NOT EXISTS owner_identity (
    id                    INTEGER PRIMARY KEY CHECK (id = 1),
    owner_principal_id    TEXT    NOT NULL UNIQUE,
    mapped_customer_id    INTEGER UNIQUE,
    mapped_customer_code  TEXT,
    full_name_enc         TEXT    NOT NULL,
    email_enc             TEXT    NOT NULL,
    dob_enc               TEXT    NOT NULL,
    full_name_hmac        TEXT    NOT NULL,
    email_hmac            TEXT    NOT NULL UNIQUE,
    dob_hmac              TEXT    NOT NULL,
    bootstrap_secret_hash TEXT    NOT NULL,
    role                  TEXT    NOT NULL DEFAULT 'OWNER_ADMIN'
                                  CHECK (role = 'OWNER_ADMIN'),
    status                TEXT    NOT NULL DEFAULT 'pending_provisioning'
                                  CHECK (status IN ('pending_provisioning', 'ACTIVE', 'REVOKED')),
    provisioned_at        TEXT,
    created_at            TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at            TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- 3. Owner Recovery Questions (salted Argon2id hashes stored in Database 2 only)
CREATE TABLE IF NOT EXISTS owner_recovery_questions (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_principal_id TEXT    NOT NULL
                               REFERENCES owner_identity(owner_principal_id) ON DELETE CASCADE,
    question_number    INTEGER NOT NULL CHECK (question_number IN (1, 2, 3)),
    question_text      TEXT    NOT NULL,
    answer_hash        TEXT    NOT NULL,
    failed_attempts    INTEGER NOT NULL DEFAULT 0 CHECK (failed_attempts >= 0),
    locked_until       TEXT,
    updated_at         TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (owner_principal_id, question_number)
);

-- 4. Dedicated Admin OTP Records & Independent Per-Owner Quota Tracking (5/hr, 10/day, 5min, 60s, 5 attempts)
CREATE TABLE IF NOT EXISTS admin_otp_records (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_principal_id  TEXT    NOT NULL
                                REFERENCES owner_identity(owner_principal_id) ON DELETE CASCADE,
    email_hmac          TEXT    NOT NULL,
    email_masked        TEXT    NOT NULL,
    purpose             TEXT    NOT NULL
                                CHECK (purpose IN ('owner_verification', 'owner_provisioning', 'owner_recovery')),
    otp_hash            TEXT    NOT NULL,
    attempts            INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts        INTEGER NOT NULL DEFAULT 5 CHECK (max_attempts > 0),
    status              TEXT    NOT NULL DEFAULT 'pending'
                                CHECK (status IN ('pending', 'verified', 'expired', 'invalidated', 'exhausted')),
    expires_at          TEXT    NOT NULL,
    resend_available_at TEXT    NOT NULL,
    verified_at         TEXT,
    delivery_status     TEXT    NOT NULL DEFAULT 'queued'
                                CHECK (delivery_status IN ('queued', 'smtp_accepted', 'failed')),
    smtp_error_code     TEXT,
    request_ip          TEXT,
    created_at          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_admin_otp_principal_created
    ON admin_otp_records(owner_principal_id, created_at);
CREATE INDEX IF NOT EXISTS idx_admin_otp_email_created
    ON admin_otp_records(email_hmac, purpose, created_at);

-- 5. Dedicated Rate-Limit & Lockout State for Database 2
CREATE TABLE IF NOT EXISTS admin_rate_limits (
    bucket_key    TEXT    PRIMARY KEY,
    window_start  TEXT    NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    locked_until  TEXT,
    updated_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- 6. Owner Verification Attempts
CREATE TABLE IF NOT EXISTS owner_verification_attempts (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_principal_id TEXT    NOT NULL,
    mapped_customer_id INTEGER,
    method             TEXT    NOT NULL
                               CHECK (method IN ('email_otp', 'recovery_questions', 'bootstrap_secret')),
    succeeded          INTEGER NOT NULL CHECK (succeeded IN (0, 1)),
    ip_address         TEXT,
    created_at         TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- 7. Short-Lived Revocable Admin Sessions (full vs restricted step-1 recovery authorization)
CREATE TABLE IF NOT EXISTS owner_verification_sessions (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_principal_id TEXT    NOT NULL,
    mapped_customer_id INTEGER NOT NULL,
    token_hash         TEXT    NOT NULL UNIQUE,
    auth_level         TEXT    NOT NULL DEFAULT 'full'
                               CHECK (auth_level IN ('full', 'recovery_step1')),
    expires_at         TEXT    NOT NULL,
    revoked_at         TEXT,
    created_at         TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_owner_sessions_principal_active
    ON owner_verification_sessions(owner_principal_id, revoked_at, expires_at);

-- 8. Immutable Admin Security Audit Trail
CREATE TABLE IF NOT EXISTS owner_audit_logs (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_principal_id TEXT    NOT NULL,
    mapped_customer_id INTEGER,
    action             TEXT    NOT NULL,
    entity_type        TEXT,
    entity_id          TEXT,
    metadata_json      TEXT    NOT NULL DEFAULT '{}',
    ip_address         TEXT,
    created_at         TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_owner_audit_principal_created
    ON owner_audit_logs(owner_principal_id, created_at);
