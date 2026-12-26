-- Mockstra Bank — Canonical SQLite Schema (Version 2.0)
-- Engine: SQLite 3.35+ (verified on 3.50.4 with FTS5)
-- Currency: Integer paise ONLY (INR 100.50 = 10050). Never REAL/FLOAT.
-- Timestamps: ISO-8601 UTC strings.

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA busy_timeout = 10000;
PRAGMA temp_store = MEMORY;

-- ============================================================================
-- 1. CUSTOMERS & IDENTITY
-- ============================================================================

CREATE TABLE IF NOT EXISTS customers (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_code       TEXT    NOT NULL UNIQUE,
    email               TEXT    NOT NULL UNIQUE
                                CHECK (email = lower(email) AND instr(email, '@') > 1),
    password_hash       TEXT    NOT NULL,
    role                TEXT    NOT NULL DEFAULT 'customer'
                                CHECK (role IN ('customer', 'admin', 'operator')),
    is_active           INTEGER NOT NULL DEFAULT 1
                                CHECK (is_active IN (0, 1)),
    email_verified      INTEGER NOT NULL DEFAULT 0
                                CHECK (email_verified IN (0, 1)),
    email_verified_at   TEXT,
    failed_login_count  INTEGER NOT NULL DEFAULT 0
                                CHECK (failed_login_count >= 0),
    login_locked_until  TEXT,
    last_login_at       TEXT,
    created_at          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_customers_email ON customers(email);

-- 2. customer_profiles
CREATE TABLE IF NOT EXISTS customer_profiles (
    customer_id     INTEGER PRIMARY KEY
                            REFERENCES customers(id) ON DELETE CASCADE,
    first_name      TEXT    NOT NULL CHECK (length(trim(first_name)) > 0),
    middle_name     TEXT    NOT NULL DEFAULT '',
    last_name       TEXT    NOT NULL CHECK (length(trim(last_name)) > 0),
    gender          TEXT    NOT NULL CHECK (gender IN ('Male', 'Female', 'Prefer not to say', 'Not specified', 'Prefer not to say / Not specified')),
    date_of_birth   TEXT    NOT NULL
                            CHECK (length(date_of_birth) = 10
                                   AND date_of_birth GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    mobile_number   TEXT    CHECK (mobile_number IS NULL OR length(trim(mobile_number)) BETWEEN 7 AND 20),
    updated_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- 3. customer_addresses
CREATE TABLE IF NOT EXISTS customer_addresses (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id     INTEGER NOT NULL
                            REFERENCES customers(id) ON DELETE CASCADE,
    address_type    TEXT    NOT NULL CHECK (address_type IN ('current', 'permanent')),
    house_number    TEXT    NOT NULL CHECK (length(trim(house_number)) > 0),
    street_area     TEXT    NOT NULL CHECK (length(trim(street_area)) > 0),
    city            TEXT    NOT NULL CHECK (length(trim(city)) > 0),
    district        TEXT    NOT NULL CHECK (length(trim(district)) > 0),
    state           TEXT    NOT NULL CHECK (length(trim(state)) > 0),
    same_as_current INTEGER NOT NULL DEFAULT 0 CHECK (same_as_current IN (0, 1)),
    updated_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (customer_id, address_type)
);

CREATE INDEX IF NOT EXISTS idx_customer_addresses_customer ON customer_addresses(customer_id);

-- 4. customer_documents (SQLite BLOB persistence; separates profile_photo & pdf_attachment)
CREATE TABLE IF NOT EXISTS customer_documents (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id       INTEGER NOT NULL
                              REFERENCES customers(id) ON DELETE CASCADE,
    doc_category      TEXT    NOT NULL
                              CHECK (doc_category IN ('profile_photo', 'pdf_attachment', 'signature_upload', 'kyc_document')),
    original_filename TEXT    NOT NULL,
    mime_type         TEXT    NOT NULL,
    byte_size         INTEGER NOT NULL CHECK (byte_size > 0),
    sha256_hex        TEXT    NOT NULL CHECK (length(sha256_hex) = 64),
    content_blob      BLOB    NOT NULL,
    is_active         INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    uploaded_at       TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_customer_documents_lookup
    ON customer_documents(customer_id, doc_category, is_active);

-- 5. customer_signatures
CREATE TABLE IF NOT EXISTS customer_signatures (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id     INTEGER NOT NULL UNIQUE
                            REFERENCES customers(id) ON DELETE CASCADE,
    signature_type  TEXT    NOT NULL CHECK (signature_type IN ('type', 'draw', 'upload')),
    typed_text      TEXT,
    font_family     TEXT,
    image_blob      BLOB,
    image_mime_type TEXT,
    document_id     INTEGER REFERENCES customer_documents(id) ON DELETE SET NULL,
    created_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK (
        (signature_type = 'type' AND typed_text IS NOT NULL AND length(trim(typed_text)) > 0)
        OR (signature_type = 'draw' AND image_blob IS NOT NULL)
        OR (signature_type = 'upload' AND (image_blob IS NOT NULL OR document_id IS NOT NULL))
    )
);

-- 6. customer_recovery_questions (normalized salted hashes only; never plaintext)
CREATE TABLE IF NOT EXISTS customer_recovery_questions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id     INTEGER NOT NULL
                            REFERENCES customers(id) ON DELETE CASCADE,
    question_number INTEGER NOT NULL CHECK (question_number IN (1, 2, 3)),
    question_text   TEXT    NOT NULL,
    answer_hash     TEXT    NOT NULL,
    failed_attempts INTEGER NOT NULL DEFAULT 0 CHECK (failed_attempts >= 0),
    locked_until    TEXT,
    updated_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (customer_id, question_number)
);

-- ============================================================================
-- 2. ACCOUNTS & ATOMIC IDENTIFIER SEQUENCES
-- ============================================================================

-- 8. account_number_sequences (Locked prefix: 482916375028, 0001..9999)
CREATE TABLE IF NOT EXISTS account_number_sequences (
    prefix       TEXT    PRIMARY KEY
                         CHECK (length(prefix) = 12 AND prefix GLOB '[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]'),
    last_value   INTEGER NOT NULL DEFAULT 0
                         CHECK (last_value >= 0 AND last_value <= max_value),
    max_value    INTEGER NOT NULL DEFAULT 9999
                         CHECK (max_value = 9999),
    is_exhausted INTEGER NOT NULL DEFAULT 0 CHECK (is_exhausted IN (0, 1)),
    is_active    INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    updated_at   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- 9. mock_ifsc_sequences (Locked prefix: MOCK + '0' + 000001..999999 -> 11 chars)
CREATE TABLE IF NOT EXISTS mock_ifsc_sequences (
    prefix       TEXT    PRIMARY KEY
                         CHECK (length(prefix) = 4 AND prefix = upper(prefix) AND prefix GLOB '[A-Z][A-Z][A-Z][A-Z]'),
    last_value   INTEGER NOT NULL DEFAULT 0
                         CHECK (last_value >= 0 AND last_value <= max_value),
    max_value    INTEGER NOT NULL DEFAULT 999999
                         CHECK (max_value = 999999),
    is_exhausted INTEGER NOT NULL DEFAULT 0 CHECK (is_exhausted IN (0, 1)),
    is_active    INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    updated_at   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- Seed mandatory initial sequences (starts at 0 so first allocation produces 0001 & 000001)
INSERT OR IGNORE INTO account_number_sequences (prefix, last_value, max_value, is_exhausted, is_active)
VALUES ('482916375028', 0, 9999, 0, 1);

INSERT OR IGNORE INTO mock_ifsc_sequences (prefix, last_value, max_value, is_exhausted, is_active)
VALUES ('MOCK', 0, 999999, 0, 1);

-- 7. customer_accounts
CREATE TABLE IF NOT EXISTS customer_accounts (
    id                           INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id                  INTEGER NOT NULL
                                         REFERENCES customers(id) ON DELETE RESTRICT,
    account_number               TEXT    NOT NULL UNIQUE
                                         CHECK (length(account_number) = 16
                                                AND account_number GLOB '[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]'),
    mock_ifsc_code               TEXT    NOT NULL UNIQUE
                                         CHECK (length(mock_ifsc_code) = 11
                                                AND mock_ifsc_code = upper(mock_ifsc_code)
                                                AND mock_ifsc_code GLOB '[A-Z][A-Z][A-Z][A-Z]0[0-9][0-9][0-9][0-9][0-9][0-9]'),
    account_type                 TEXT    NOT NULL DEFAULT 'savings'
                                         CHECK (account_type IN ('savings')),
    currency                     TEXT    NOT NULL DEFAULT 'INR'
                                         CHECK (currency = 'INR'),
    balance_paise                INTEGER NOT NULL DEFAULT 0
                                         CHECK (balance_paise >= 0),
    status                       TEXT    NOT NULL DEFAULT 'active'
                                         CHECK (status IN ('active', 'deactivated')),
    deactivated_at               TEXT,
    deactivation_reason          TEXT,
    daily_withdrawal_limit_paise INTEGER NOT NULL DEFAULT 10000000
                                         CHECK (daily_withdrawal_limit_paise > 0),
    daily_transfer_limit_paise   INTEGER NOT NULL DEFAULT 25000000
                                         CHECK (daily_transfer_limit_paise > 0),
    created_at                   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at                   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_customer_accounts_customer ON customer_accounts(customer_id);
CREATE INDEX IF NOT EXISTS idx_customer_accounts_lookup ON customer_accounts(account_number, mock_ifsc_code);

-- ============================================================================
-- 3. REGISTRATION SESSIONS, EMAIL OTPS, AUTH SESSIONS & RATE LIMITS
-- ============================================================================

-- 11. registration_sessions (never stores plaintext password/PIN/recovery answers)
CREATE TABLE IF NOT EXISTS registration_sessions (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    session_token_hash    TEXT    NOT NULL UNIQUE,
    email                 TEXT    CHECK (email IS NULL OR email = lower(email)),
    email_verified        INTEGER NOT NULL DEFAULT 0 CHECK (email_verified IN (0, 1)),
    verified_otp_id       INTEGER,
    draft_payload_json    TEXT    NOT NULL DEFAULT '{}',
    temp_photo_blob       BLOB,
    temp_photo_mime       TEXT,
    temp_photo_name       TEXT,
    temp_pdf_blob         BLOB,
    temp_pdf_mime         TEXT,
    temp_pdf_name         TEXT,
    temp_signature_type   TEXT    CHECK (temp_signature_type IS NULL OR temp_signature_type IN ('type', 'draw', 'upload')),
    temp_signature_text   TEXT,
    temp_signature_blob   BLOB,
    temp_signature_mime   TEXT,
    status                TEXT    NOT NULL DEFAULT 'active'
                                  CHECK (status IN ('active', 'completed', 'expired', 'abandoned')),
    expires_at            TEXT    NOT NULL,
    created_at            TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at            TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_registration_sessions_email ON registration_sessions(email, status);

-- 10. email_verification_otps (Brevo SMTP OTPs; hashed only)
CREATE TABLE IF NOT EXISTS email_verification_otps (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    email                   TEXT    NOT NULL CHECK (email = lower(email)),
    purpose                 TEXT    NOT NULL
                                    CHECK (purpose IN ('registration', 'forgot_password', 'account_reactivation', 'card_reactivation', 'owner_verification')),
    registration_session_id INTEGER REFERENCES registration_sessions(id) ON DELETE SET NULL,
    customer_id             INTEGER REFERENCES customers(id) ON DELETE CASCADE,
    otp_hash                TEXT    NOT NULL,
    attempts                INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts            INTEGER NOT NULL DEFAULT 5 CHECK (max_attempts > 0),
    status                  TEXT    NOT NULL DEFAULT 'pending'
                                    CHECK (status IN ('pending', 'verified', 'expired', 'invalidated', 'exhausted')),
    expires_at              TEXT    NOT NULL,
    resend_available_at     TEXT    NOT NULL,
    verified_at             TEXT,
    delivery_status         TEXT    NOT NULL DEFAULT 'queued'
                                    CHECK (delivery_status IN ('queued', 'smtp_accepted', 'failed')),
    smtp_error_code         TEXT,
    request_ip              TEXT,
    created_at              TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_otps_email_purpose_created
    ON email_verification_otps(email, purpose, created_at);
CREATE INDEX IF NOT EXISTS idx_otps_customer_created
    ON email_verification_otps(customer_id, created_at);
CREATE INDEX IF NOT EXISTS idx_otps_ip_created
    ON email_verification_otps(request_ip, created_at);
CREATE INDEX IF NOT EXISTS idx_otps_session_status
    ON email_verification_otps(registration_session_id, status);

-- 24. [Supporting] auth_sessions (server-side revocable authenticated sessions)
CREATE TABLE IF NOT EXISTS auth_sessions (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id        INTEGER NOT NULL
                               REFERENCES customers(id) ON DELETE CASCADE,
    session_token_hash TEXT    NOT NULL UNIQUE,
    csrf_token_hash    TEXT    NOT NULL,
    ip_address         TEXT,
    user_agent         TEXT,
    expires_at         TEXT    NOT NULL,
    revoked_at         TEXT,
    created_at         TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_auth_sessions_customer_active
    ON auth_sessions(customer_id, revoked_at, expires_at);

-- 24b. [Supporting] Short-lived single-use customer-bound password reset tokens
CREATE TABLE IF NOT EXISTS password_reset_authorizations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL
                        REFERENCES customers(id) ON DELETE CASCADE,
    email       TEXT    NOT NULL CHECK (email = lower(email)),
    otp_id      INTEGER NOT NULL
                        REFERENCES email_verification_otps(id) ON DELETE CASCADE,
    token_hash  TEXT    NOT NULL UNIQUE,
    expires_at  TEXT    NOT NULL,
    used_at     TEXT,
    revoked_at  TEXT,
    request_ip  TEXT,
    created_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS card_recovery_authorizations (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id         INTEGER NOT NULL
                                REFERENCES customers(id) ON DELETE CASCADE,
    card_id             INTEGER NOT NULL
                                REFERENCES cards(id) ON DELETE CASCADE,
    verification_method TEXT    NOT NULL CHECK (verification_method IN ('otp', 'recovery_questions')),
    otp_id              INTEGER
                                REFERENCES email_verification_otps(id) ON DELETE SET NULL,
    token_hash          TEXT    NOT NULL UNIQUE,
    expires_at          TEXT    NOT NULL,
    used_at             TEXT,
    revoked_at          TEXT,
    request_ip          TEXT,
    created_at          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_card_recovery_auth_lookup
    ON card_recovery_authorizations (customer_id, card_id, created_at);

CREATE INDEX IF NOT EXISTS idx_pw_reset_auth_customer
    ON password_reset_authorizations(customer_id, used_at, revoked_at, expires_at);

-- 25. [Supporting] security_rate_limits (persistent SQLite throttling without Redis)
CREATE TABLE IF NOT EXISTS security_rate_limits (
    bucket_key    TEXT    PRIMARY KEY,
    window_start  TEXT    NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    locked_until  TEXT,
    updated_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- ============================================================================
-- 4. CARDS & CARD SECURITY
-- ============================================================================

-- 12. cards (fictional Mockstra 9000-series numbers; hashed PAN & PIN)
CREATE TABLE IF NOT EXISTS cards (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    card_uid                 TEXT    NOT NULL UNIQUE,
    customer_id              INTEGER NOT NULL
                                     REFERENCES customers(id) ON DELETE RESTRICT,
    account_id               INTEGER NOT NULL
                                     REFERENCES customer_accounts(id) ON DELETE RESTRICT,
    card_category            TEXT    NOT NULL
                                     CHECK (card_category IN ('debit', 'credit', 'shopping', 'prepaid')),
    display_name             TEXT    NOT NULL,
    card_number_hash         TEXT    NOT NULL UNIQUE,
    card_last4               TEXT    NOT NULL
                                     CHECK (length(card_last4) = 4 AND card_last4 GLOB '[0-9][0-9][0-9][0-9]'),
    masked_number            TEXT    NOT NULL,
    card_network_label       TEXT    NOT NULL DEFAULT 'Mockstra Sim',
    expiry_month             INTEGER NOT NULL CHECK (expiry_month BETWEEN 1 AND 12),
    expiry_year              INTEGER NOT NULL CHECK (expiry_year >= 2026),
    pin_hash                 TEXT    NOT NULL,
    daily_limit_paise        INTEGER NOT NULL DEFAULT 5000000
                                     CHECK (daily_limit_paise > 0),
    status                   TEXT    NOT NULL DEFAULT 'active'
                                     CHECK (status IN ('active', 'deactivated', 'blocked_pin')),
    consecutive_pin_failures INTEGER NOT NULL DEFAULT 0
                                     CHECK (consecutive_pin_failures >= 0),
    blocked_at               TEXT,
    reactivated_at           TEXT,
    created_at               TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at               TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_cards_customer_status ON cards(customer_id, status);
CREATE INDEX IF NOT EXISTS idx_cards_account_category ON cards(account_id, card_category);

-- 13. card_security_attempts
CREATE TABLE IF NOT EXISTS card_security_attempts (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id             INTEGER NOT NULL
                                REFERENCES cards(id) ON DELETE CASCADE,
    customer_id         INTEGER NOT NULL
                                REFERENCES customers(id) ON DELETE CASCADE,
    attempt_type        TEXT    NOT NULL
                                CHECK (attempt_type IN ('atm_pin_verify', 'pin_reset', 'card_reactivate', 'card_deactivate')),
    success             INTEGER NOT NULL CHECK (success IN (0, 1)),
    failure_count_after INTEGER NOT NULL CHECK (failure_count_after >= 0),
    ip_address          TEXT,
    user_agent          TEXT,
    created_at          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_card_security_attempts_card
    ON card_security_attempts(card_id, created_at);

-- 14. card_application_records (never stores plaintext PIN)
CREATE TABLE IF NOT EXISTS card_application_records (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    application_uid TEXT    NOT NULL UNIQUE,
    customer_id     INTEGER NOT NULL
                            REFERENCES customers(id) ON DELETE RESTRICT,
    account_id      INTEGER NOT NULL
                            REFERENCES customer_accounts(id) ON DELETE RESTRICT,
    card_category   TEXT    NOT NULL
                            CHECK (card_category IN ('debit', 'credit', 'shopping', 'prepaid')),
    card_id         INTEGER REFERENCES cards(id) ON DELETE SET NULL,
    status          TEXT    NOT NULL DEFAULT 'approved'
                            CHECK (status IN ('draft', 'reviewed', 'approved', 'rejected')),
    submitted_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_card_apps_customer ON card_application_records(customer_id, submitted_at);

-- ============================================================================
-- 5. IMMUTABLE FINANCIAL LEDGER, DENOMINATIONS & IDEMPOTENCY
-- ============================================================================

-- 15. transactions (integer paise; append-only enforced by triggers)
CREATE TABLE IF NOT EXISTS transactions (
    id                         INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_uid            TEXT    NOT NULL UNIQUE,
    account_id                 INTEGER NOT NULL
                                       REFERENCES customer_accounts(id) ON DELETE RESTRICT,
    customer_id                INTEGER NOT NULL
                                       REFERENCES customers(id) ON DELETE RESTRICT,
    card_id                    INTEGER REFERENCES cards(id) ON DELETE RESTRICT,
    counterparty_account_id    INTEGER REFERENCES customer_accounts(id) ON DELETE RESTRICT,
    counterparty_account_number TEXT,
    counterparty_ifsc          TEXT,
    counterparty_name          TEXT,
    transfer_pair_id           TEXT,
    reversal_of_transaction_id INTEGER REFERENCES transactions(id) ON DELETE RESTRICT,
    tx_type                    TEXT    NOT NULL
                                       CHECK (tx_type IN (
                                           'deposit',
                                           'withdrawal',
                                           'atm_deposit',
                                           'atm_withdrawal',
                                           'transfer_sent',
                                           'transfer_received',
                                           'adjustment',
                                           'reversal'
                                       )),
    direction                  TEXT    NOT NULL CHECK (direction IN ('credit', 'debit')),
    amount_paise               INTEGER NOT NULL CHECK (amount_paise > 0),
    balance_before_paise       INTEGER NOT NULL CHECK (balance_before_paise >= 0),
    balance_after_paise        INTEGER NOT NULL CHECK (balance_after_paise >= 0),
    amount_in_words            TEXT    NOT NULL,
    channel                    TEXT    NOT NULL
                                       CHECK (channel IN ('branch_sim', 'atm', 'online_transfer', 'system')),
    entry_mode                 TEXT    NOT NULL
                                       CHECK (entry_mode IN ('auto', 'manual', 'atm')),
    value_date                 TEXT    NOT NULL
                                       CHECK (length(value_date) = 10
                                              AND value_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    description                TEXT    NOT NULL DEFAULT '',
    status                     TEXT    NOT NULL DEFAULT 'completed'
                                       CHECK (status IN ('completed', 'reversed')),
    idempotency_key            TEXT,
    created_at                 TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK (
        (direction = 'credit' AND balance_after_paise = balance_before_paise + amount_paise)
        OR (direction = 'debit' AND balance_after_paise = balance_before_paise - amount_paise)
    )
);

CREATE INDEX IF NOT EXISTS idx_tx_account_date ON transactions(account_id, value_date, created_at);
CREATE INDEX IF NOT EXISTS idx_tx_customer_type ON transactions(customer_id, tx_type, created_at);
CREATE INDEX IF NOT EXISTS idx_tx_transfer_pair ON transactions(transfer_pair_id);

-- Immutability Triggers on transactions
CREATE TRIGGER IF NOT EXISTS trg_transactions_no_delete
BEFORE DELETE ON transactions
BEGIN
    SELECT RAISE(ABORT, 'Historical transaction records cannot be deleted; post a reversal entry.');
END;

CREATE TRIGGER IF NOT EXISTS trg_transactions_immutable_fields
BEFORE UPDATE ON transactions
WHEN OLD.transaction_uid != NEW.transaction_uid
  OR OLD.account_id != NEW.account_id
  OR OLD.customer_id != NEW.customer_id
  OR COALESCE(OLD.card_id, -1) != COALESCE(NEW.card_id, -1)
  OR OLD.tx_type != NEW.tx_type
  OR OLD.direction != NEW.direction
  OR OLD.amount_paise != NEW.amount_paise
  OR OLD.balance_before_paise != NEW.balance_before_paise
  OR OLD.balance_after_paise != NEW.balance_after_paise
  OR OLD.value_date != NEW.value_date
  OR OLD.created_at != NEW.created_at
  OR (OLD.status = 'reversed' AND NEW.status != 'reversed')
BEGIN
    SELECT RAISE(ABORT, 'Historical transaction financial fields are immutable; post a reversal entry.');
END;

-- 16. transaction_denominations
CREATE TABLE IF NOT EXISTS transaction_denominations (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id     INTEGER NOT NULL
                               REFERENCES transactions(id) ON DELETE RESTRICT,
    denomination_paise INTEGER NOT NULL
                               CHECK (denomination_paise IN (200000, 50000, 20000, 10000, 5000, 2000, 1000, 500, 100)),
    note_count         INTEGER NOT NULL CHECK (note_count >= 0),
    line_total_paise   INTEGER NOT NULL CHECK (line_total_paise = denomination_paise * note_count),
    UNIQUE (transaction_id, denomination_paise)
);

CREATE INDEX IF NOT EXISTS idx_tx_denoms_tx ON transaction_denominations(transaction_id);

-- 17. transaction_idempotency
CREATE TABLE IF NOT EXISTS transaction_idempotency (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id     INTEGER NOT NULL
                            REFERENCES customers(id) ON DELETE CASCADE,
    endpoint        TEXT    NOT NULL,
    idempotency_key TEXT    NOT NULL,
    request_hash    TEXT    NOT NULL,
    response_status INTEGER NOT NULL,
    response_json   TEXT    NOT NULL,
    transaction_id  INTEGER REFERENCES transactions(id) ON DELETE SET NULL,
    created_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    expires_at      TEXT    NOT NULL,
    UNIQUE (customer_id, endpoint, idempotency_key)
);

-- 27. [Supporting] customer_balance_enquiries (ATM balance enquiry audit without altering ledger)
CREATE TABLE IF NOT EXISTS customer_balance_enquiries (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    enquiry_uid            TEXT    NOT NULL UNIQUE,
    customer_id            INTEGER NOT NULL
                                   REFERENCES customers(id) ON DELETE CASCADE,
    account_id             INTEGER NOT NULL
                                   REFERENCES customer_accounts(id) ON DELETE CASCADE,
    card_id                INTEGER NOT NULL
                                   REFERENCES cards(id) ON DELETE CASCADE,
    balance_snapshot_paise INTEGER NOT NULL CHECK (balance_snapshot_paise >= 0),
    created_at             TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_balance_enquiries_customer
    ON customer_balance_enquiries(customer_id, created_at);

-- ============================================================================
-- 6. NOTIFICATIONS & AUDIT LOGS
-- ============================================================================

-- 18. notifications
CREATE TABLE IF NOT EXISTS notifications (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id         INTEGER NOT NULL
                                REFERENCES customers(id) ON DELETE CASCADE,
    event_type          TEXT    NOT NULL
                                CHECK (event_type IN (
                                    'deposit_completed',
                                    'withdrawal_completed',
                                    'atm_withdrawal_completed',
                                    'atm_deposit_completed',
                                    'transfer_sent',
                                    'transfer_received',
                                    'card_created',
                                    'card_deactivated',
                                    'card_reactivated',
                                    'card_pin_reset',
                                    'account_status_changed',
                                    'security_warning',
                                    'password_updated'
                                )),
    title               TEXT    NOT NULL,
    message             TEXT    NOT NULL,
    related_entity_type TEXT,
    related_entity_id   TEXT,
    is_read             INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0, 1)),
    read_at             TEXT,
    created_at          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_notifications_customer_unread
    ON notifications(customer_id, is_read, created_at);

-- 19. audit_logs (never store plaintext passwords, OTPs, PINs, API keys)
CREATE TABLE IF NOT EXISTS audit_logs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id   INTEGER REFERENCES customers(id) ON DELETE SET NULL,
    actor_type    TEXT    NOT NULL CHECK (actor_type IN ('customer', 'admin', 'operator', 'system')),
    action        TEXT    NOT NULL,
    entity_type   TEXT    NOT NULL,
    entity_id     TEXT,
    metadata_json TEXT    NOT NULL DEFAULT '{}',
    ip_address    TEXT,
    user_agent    TEXT,
    created_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_customer_created ON audit_logs(customer_id, created_at);
CREATE INDEX IF NOT EXISTS idx_audit_logs_action_created ON audit_logs(action, created_at);

-- ============================================================================
-- 7. AI ASSISTANT & SQLITE FTS5 RAG
-- ============================================================================

-- 20. ai_conversations
CREATE TABLE IF NOT EXISTS ai_conversations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL
                        REFERENCES customers(id) ON DELETE CASCADE,
    title       TEXT    NOT NULL,
    is_archived INTEGER NOT NULL DEFAULT 0 CHECK (is_archived IN (0, 1)),
    created_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_ai_conversations_customer
    ON ai_conversations(customer_id, is_archived, updated_at);

-- 21. ai_messages
CREATE TABLE IF NOT EXISTS ai_messages (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id        INTEGER NOT NULL
                                   REFERENCES ai_conversations(id) ON DELETE CASCADE,
    role                   TEXT    NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content_text           TEXT    NOT NULL,
    attachments_json       TEXT    NOT NULL DEFAULT '[]',
    source_references_json TEXT    NOT NULL DEFAULT '[]',
    audio_mime_type        TEXT,
    audio_blob             BLOB,
    audio_duration_sec     INTEGER CHECK (audio_duration_sec IS NULL OR audio_duration_sec >= 0),
    model_provider         TEXT,
    model_name             TEXT,
    created_at             TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_ai_messages_conv ON ai_messages(conversation_id, created_at);

-- 22. ai_documents (customer_id IS NULL = shared Mockstra knowledge base document)
CREATE TABLE IF NOT EXISTS ai_documents (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id       INTEGER REFERENCES customers(id) ON DELETE CASCADE,
    conversation_id   INTEGER REFERENCES ai_conversations(id) ON DELETE SET NULL,
    original_filename TEXT    NOT NULL,
    mime_type         TEXT    NOT NULL,
    doc_kind          TEXT    NOT NULL
                              CHECK (doc_kind IN ('pdf', 'image', 'text', 'knowledge_base', 'video')),
    byte_size         INTEGER NOT NULL CHECK (byte_size > 0),
    sha256_hex        TEXT    NOT NULL CHECK (length(sha256_hex) = 64),
    content_blob      BLOB    NOT NULL,
    extracted_text    TEXT    NOT NULL DEFAULT '',
    page_count        INTEGER NOT NULL DEFAULT 1 CHECK (page_count >= 1),
    ingestion_status  TEXT    NOT NULL DEFAULT 'pending'
                              CHECK (ingestion_status IN ('pending', 'processed', 'failed')),
    error_message     TEXT,
    created_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_ai_documents_owner ON ai_documents(customer_id, ingestion_status);

-- 23. ai_document_chunks
CREATE TABLE IF NOT EXISTS ai_document_chunks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id     INTEGER NOT NULL
                            REFERENCES ai_documents(id) ON DELETE CASCADE,
    customer_id     INTEGER REFERENCES customers(id) ON DELETE CASCADE,
    chunk_index     INTEGER NOT NULL CHECK (chunk_index >= 0),
    page_number     INTEGER NOT NULL DEFAULT 1 CHECK (page_number >= 1),
    chunk_text      TEXT    NOT NULL,
    token_count     INTEGER NOT NULL DEFAULT 0 CHECK (token_count >= 0),
    embedding_json  TEXT,
    embedding_model TEXT,
    created_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (document_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_ai_chunks_owner_doc ON ai_document_chunks(customer_id, document_id);

-- 26. [Supporting] FTS5 external-content virtual table & sync triggers for RAG
CREATE VIRTUAL TABLE IF NOT EXISTS ai_document_chunks_fts USING fts5(
    chunk_text,
    content='ai_document_chunks',
    content_rowid='id',
    tokenize='porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS trg_ai_chunks_fts_ai
AFTER INSERT ON ai_document_chunks
BEGIN
    INSERT INTO ai_document_chunks_fts(rowid, chunk_text)
    VALUES (NEW.id, NEW.chunk_text);
END;

CREATE TRIGGER IF NOT EXISTS trg_ai_chunks_fts_ad
AFTER DELETE ON ai_document_chunks
BEGIN
    INSERT INTO ai_document_chunks_fts(ai_document_chunks_fts, rowid, chunk_text)
    VALUES ('delete', OLD.id, OLD.chunk_text);
END;

CREATE TRIGGER IF NOT EXISTS trg_ai_chunks_fts_au
AFTER UPDATE ON ai_document_chunks
BEGIN
    INSERT INTO ai_document_chunks_fts(ai_document_chunks_fts, rowid, chunk_text)
    VALUES ('delete', OLD.id, OLD.chunk_text);
    INSERT INTO ai_document_chunks_fts(rowid, chunk_text)
    VALUES (NEW.id, NEW.chunk_text);
END;

-- 27. [Supporting] Durable RAG synchronization jobs
CREATE TABLE IF NOT EXISTS rag_sync_jobs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type     TEXT NOT NULL CHECK (source_type IN ('knowledge_base', 'document', 'external')),
    source_key      TEXT NOT NULL,
    sha256_hex      TEXT NOT NULL CHECK (length(sha256_hex) = 64),
    status          TEXT NOT NULL DEFAULT 'pending'
                            CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    attempts        INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts    INTEGER NOT NULL DEFAULT 5 CHECK (max_attempts > 0),
    next_attempt_at TEXT,
    error_message   TEXT,
    checkpoint_json TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (source_type, source_key, sha256_hex)
);

CREATE INDEX IF NOT EXISTS idx_rag_sync_jobs_status
    ON rag_sync_jobs(status, next_attempt_at, created_at);

-- Note: Owner & Admin security tables live strictly in Database 2 (admin_schema.sql).

-- 29. Authoritative SQLite database instance identity & schema version tracking
CREATE TABLE IF NOT EXISTS database_identity (
    id                     INTEGER PRIMARY KEY CHECK (id = 1),
    database_instance_uuid TEXT NOT NULL UNIQUE,
    environment_name       TEXT NOT NULL,
    schema_version         TEXT NOT NULL,
    initialized_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- 30. Customer-owned Support Requests (persisted across restarts & isolated per customer)
CREATE TABLE IF NOT EXISTS support_requests (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    request_uid     TEXT    NOT NULL UNIQUE,
    customer_id     INTEGER NOT NULL REFERENCES customers(id) ON DELETE RESTRICT,
    category        TEXT    NOT NULL
                            CHECK (category IN ('account', 'card', 'transaction', 'otp_security', 'general')),
    subject         TEXT    NOT NULL CHECK (length(trim(subject)) >= 3),
    description     TEXT    NOT NULL CHECK (length(trim(description)) >= 10),
    status          TEXT    NOT NULL DEFAULT 'open'
                            CHECK (status IN ('open', 'in_review', 'resolved', 'closed')),
    resolution_note TEXT,
    created_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_support_requests_customer
    ON support_requests(customer_id, created_at);
