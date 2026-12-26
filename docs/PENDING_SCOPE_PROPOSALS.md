# Pending Scope Proposals & Architecture Designs (Approval Required)

> [!IMPORTANT]
> **NO MUTATIONS EXECUTED — APPROVAL GATE ACTIVE**
> Per scope boundaries, **no database schema migrations, DDL changes, or filesystem deletions/moves** have been executed for `MB-26`, `MB-27`, or `MB-04`.
> Live databases (`backend/instance/mockstra_bank.db` and `backend/instance/mockstra_admin_security.db`) and all existing backup/scratch files remain completely untouched pending explicit user sign-off.

---

## Summary Matrix

| Scope ID | Title | Target Domain | DB Schema Impact | Approval Needed For |
|---|---|---|---|---|
| **MB-26** | Credit Card Revolving Credit Limit, Billing Cycle, Statements & Repayment Engine | Customer Banking (DB1), Cards, Ledger, UI | Additive tables + triggers in DB1 | DDL approval, business rules (grace period/APR bps/min-due), migration execution |
| **MB-27** | Formal KYC Verification Status & Admin Approve/Reject Review Workflow | Customer Onboarding/Profile (DB1) & Admin (DB2) | Additive table/column in DB1 + DB2 audit actions | Grandfathering policy for existing users, transaction gating rules, Admin mutation approval |
| **MB-04** | Safe Archive & Cleanup of Stale Scratch & Duplicate DB Backups in `backend/instance/` | Local SQLite Instance Storage (`backend/instance/`) | None (filesystem cleanup only) | Sign-off on quarantine archive & retention list before moving/removing stale files |

---

## 1. MB-26: Credit Card Revolving Credit Limit, Billing Cycle, Statements & Repayment Engine

### 1.1 Current Baseline Observed in Codebase
- [schema.sql](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/database/schema.sql) defines `cards` with `card_category IN ('debit', 'credit', 'shopping', 'prepaid')` and `daily_limit_paise`.
- [card_service.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/services/card_service.py) issues a `credit` card identically to debit/shopping/prepaid cards (using `daily_limit_paise` and 4-digit PIN hashing).
- [atm_service.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/services/atm_service.py) marks `cashAdvanceEnabled = (c.card_category == "credit")` in `get_eligible_atm_cards`, while ATM deposits/withdrawals settle directly against `customer_accounts.balance_paise`.
- **Gap:** There is no revolving credit limit, available credit tracking, billing cycle schedule, monthly credit card statement generation, minimum-due calculation, or repayment workflow debiting the customer's savings account.

### 1.2 Proposed Additive SQLite Schema (Database 1)
All monetary amounts strictly use **integer `paise`** (`INTEGER`), and rates use **integer basis points (`bps`)** — never `REAL`/`FLOAT`.

```sql
-- 1. Revolving Credit Account linked 1:1 to a Credit Card in `cards`
CREATE TABLE IF NOT EXISTS credit_card_accounts (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id                   INTEGER NOT NULL UNIQUE
                                      REFERENCES cards(id) ON DELETE RESTRICT,
    customer_id               INTEGER NOT NULL
                                      REFERENCES customers(id) ON DELETE RESTRICT,
    account_id                INTEGER NOT NULL
                                      REFERENCES customer_accounts(id) ON DELETE RESTRICT,
    credit_limit_paise        INTEGER NOT NULL CHECK (credit_limit_paise > 0),
    available_credit_paise    INTEGER NOT NULL CHECK (available_credit_paise >= 0),
    outstanding_balance_paise INTEGER NOT NULL DEFAULT 0
                                      CHECK (outstanding_balance_paise >= 0),
    billing_cycle_day         INTEGER NOT NULL DEFAULT 1
                                      CHECK (billing_cycle_day BETWEEN 1 AND 28),
    grace_period_days         INTEGER NOT NULL DEFAULT 20
                                      CHECK (grace_period_days BETWEEN 10 AND 45),
    annual_interest_bps       INTEGER NOT NULL DEFAULT 3600
                                      CHECK (annual_interest_bps >= 0 AND annual_interest_bps <= 6000),
    min_due_bps               INTEGER NOT NULL DEFAULT 500
                                      CHECK (min_due_bps BETWEEN 100 AND 10000),
    min_due_floor_paise       INTEGER NOT NULL DEFAULT 20000
                                      CHECK (min_due_floor_paise >= 0),
    status                    TEXT    NOT NULL DEFAULT 'active'
                                      CHECK (status IN ('active', 'frozen', 'closed')),
    last_billed_end_date      TEXT,
    created_at                TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at                TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK (available_credit_paise + outstanding_balance_paise <= credit_limit_paise)
);

-- 2. Immutable Credit Card Ledger (append-only, protected by DELETE/UPDATE triggers)
CREATE TABLE IF NOT EXISTS credit_card_transactions (
    id                            INTEGER PRIMARY KEY AUTOINCREMENT,
    cc_tx_uid                     TEXT    NOT NULL UNIQUE,
    credit_card_account_id        INTEGER NOT NULL
                                          REFERENCES credit_card_accounts(id) ON DELETE RESTRICT,
    card_id                       INTEGER NOT NULL
                                          REFERENCES cards(id) ON DELETE RESTRICT,
    customer_id                   INTEGER NOT NULL
                                          REFERENCES customers(id) ON DELETE RESTRICT,
    statement_id                  INTEGER REFERENCES credit_card_statements(id) ON DELETE RESTRICT,
    linked_savings_transaction_id INTEGER REFERENCES transactions(id) ON DELETE RESTRICT,
    entry_type                    TEXT    NOT NULL
                                          CHECK (entry_type IN ('purchase', 'cash_advance', 'repayment', 'fee', 'interest', 'reversal')),
    direction                     TEXT    NOT NULL CHECK (direction IN ('charge', 'credit')),
    amount_paise                  INTEGER NOT NULL CHECK (amount_paise > 0),
    outstanding_before_paise      INTEGER NOT NULL CHECK (outstanding_before_paise >= 0),
    outstanding_after_paise       INTEGER NOT NULL CHECK (outstanding_after_paise >= 0),
    merchant_or_description       TEXT    NOT NULL DEFAULT '',
    value_date                    TEXT    NOT NULL
                                          CHECK (length(value_date) = 10
                                                 AND value_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    idempotency_key               TEXT,
    created_at                    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK (
        (direction = 'charge' AND outstanding_after_paise = outstanding_before_paise + amount_paise)
        OR (direction = 'credit' AND outstanding_after_paise = outstanding_before_paise - amount_paise)
    )
);

-- Immutability triggers mirroring `transactions`
CREATE TRIGGER IF NOT EXISTS trg_cc_tx_no_delete
BEFORE DELETE ON credit_card_transactions
BEGIN
    SELECT RAISE(ABORT, 'Credit card ledger entries cannot be deleted; post a reversal entry.');
END;

CREATE TRIGGER IF NOT EXISTS trg_cc_tx_immutable
BEFORE UPDATE ON credit_card_transactions
WHEN OLD.cc_tx_uid != NEW.cc_tx_uid
  OR OLD.credit_card_account_id != NEW.credit_card_account_id
  OR OLD.entry_type != NEW.entry_type
  OR OLD.direction != NEW.direction
  OR OLD.amount_paise != NEW.amount_paise
  OR OLD.outstanding_before_paise != NEW.outstanding_before_paise
  OR OLD.outstanding_after_paise != NEW.outstanding_after_paise
  OR OLD.created_at != NEW.created_at
BEGIN
    SELECT RAISE(ABORT, 'Credit card ledger financial columns are immutable.');
END;

-- 3. Monthly Billing Cycle Statements
CREATE TABLE IF NOT EXISTS credit_card_statements (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    statement_uid           TEXT    NOT NULL UNIQUE,
    credit_card_account_id  INTEGER NOT NULL
                                    REFERENCES credit_card_accounts(id) ON DELETE RESTRICT,
    card_id                 INTEGER NOT NULL
                                    REFERENCES cards(id) ON DELETE RESTRICT,
    customer_id             INTEGER NOT NULL
                                    REFERENCES customers(id) ON DELETE RESTRICT,
    cycle_start_date        TEXT    NOT NULL,
    cycle_end_date          TEXT    NOT NULL,
    due_date                TEXT    NOT NULL,
    previous_balance_paise  INTEGER NOT NULL CHECK (previous_balance_paise >= 0),
    total_charges_paise     INTEGER NOT NULL CHECK (total_charges_paise >= 0),
    total_payments_paise    INTEGER NOT NULL CHECK (total_payments_paise >= 0),
    interest_charged_paise  INTEGER NOT NULL DEFAULT 0 CHECK (interest_charged_paise >= 0),
    closing_balance_paise   INTEGER NOT NULL CHECK (closing_balance_paise >= 0),
    minimum_due_paise       INTEGER NOT NULL CHECK (minimum_due_paise >= 0),
    paid_toward_cycle_paise INTEGER NOT NULL DEFAULT 0 CHECK (paid_toward_cycle_paise >= 0),
    status                  TEXT    NOT NULL DEFAULT 'billed'
                                    CHECK (status IN ('billed', 'partially_paid', 'paid', 'overdue')),
    generated_at            TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (credit_card_account_id, cycle_start_date, cycle_end_date)
);
```

### 1.3 Linkage with Primary Savings Ledger (`transactions`)
- Option A (Recommended — Zero Trigger/Table Rebuild Risk on `transactions`): Record credit-card bill repayment in `transactions` using `tx_type = 'adjustment'` (or `'withdrawal'`) with `channel = 'online_transfer'` and `description = 'Credit Card Repayment ({masked_number})'`, linked by `credit_card_transactions.linked_savings_transaction_id`.
- Option B (Requires Controlled Rebuild of `transactions`): Add `'card_repayment'` to `transactions.tx_type` `CHECK` constraint by recreating `transactions` under `PRAGMA foreign_keys = OFF` inside `BEGIN IMMEDIATE` after an online backup. Option A avoids touching immutable historical rows until a dedicated maintenance window is scheduled.

### 1.4 Security & Financial Integrity Implications
1. **Atomic Dual-Ledger Repayment:** Repayments MUST run inside `execute_immediate_tx` (`BEGIN IMMEDIATE`), verifying `customer_accounts.status = 'active'`, `balance_paise >= repayment_paise`, `repayment_paise <= outstanding_balance_paise` (preventing negative outstanding balance), and honoring `transaction_idempotency` (`POST:/api/cards/credit/repay`).
2. **No Secret Exposure:** Full PAN, CVV, and `cards.pin_hash` remain excluded from `credit_card_accounts` and statement PDFs; only `cards.masked_number` and `card_last4` appear.
3. **Simulated Card Spend Isolation:** Simulated merchant spend endpoints must verify `cards.status == 'active'`, `credit_card_accounts.status == 'active'`, and `amount_paise <= available_credit_paise` as well as `daily_limit_paise`.
4. **Deterministic Integer Rounding:** Interest `round_half_up` over integer `paise * annual_interest_bps * days / (365 * 10000)` using Python `Decimal` or integer arithmetic — never IEEE-754 floats.

### 1.5 Additive Migration Plan
1. Take verified online backup via `python backend/scripts/sqlite_backup.py backup --source <DB1>`.
2. Create `credit_card_accounts`, `credit_card_transactions`, `credit_card_statements`, indexes, and triggers (`CREATE TABLE IF NOT EXISTS` / `CREATE TRIGGER IF NOT EXISTS`).
3. Backfill `credit_card_accounts` rows for any existing `cards` where `card_category = 'credit'` (defaulting `credit_limit_paise = max(daily_limit_paise, 10_000_000)`, `available_credit_paise = credit_limit_paise`, `outstanding_balance_paise = 0`).
4. Run `PRAGMA foreign_key_check;` and `PRAGMA quick_check;`, update `database_identity.schema_version`, and verify in staging before cutover.

### 1.6 Proposed API & UI Scope + Test Plan
- **API Endpoints:** `GET /api/cards/<card_uid>/credit-summary`, `POST /api/cards/<card_uid>/simulate-purchase` (CSRF + active card), `POST /api/cards/<card_uid>/close-cycle`, `GET /api/cards/<card_uid>/statements`, `GET /api/cards/<card_uid>/statements/<statement_uid>/pdf`, `POST /api/cards/<card_uid>/repay` (CSRF + Idempotency-Key).
- **Tests:** Credit limit enforcement, overpayment rejection, cycle closing & minimum due calculation, atomic repayment debiting savings & restoring `available_credit_paise`, idempotency replay protection, `trg_cc_tx_no_delete` / `trg_cc_tx_immutable` trigger tests, cross-customer 403/404 isolation, and Vitest + Playwright UI flow tests.

---

## 2. MB-27: Formal KYC Verification Status & Admin Approve/Reject Review Workflow

### 2.1 Current Baseline Observed in Codebase
- `customers` tracks `email_verified` and `is_active` ([schema.sql](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/database/schema.sql)).
- `customer_documents` already accepts `doc_category IN ('profile_photo', 'pdf_attachment', 'signature_upload', 'kyc_document')` storing SHA-256 checksummed BLOBs validated by `validate_image_upload` / `validate_pdf_upload` ([file_validation.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/security/file_validation.py)).
- [admin_routes.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/routes/admin_routes.py) and [owner_service.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/services/owner_service.py) currently implement a **strictly read-only** Admin Dashboard backed by Database 2 (`owner_identity`, `owner_verification_sessions`, `owner_audit_logs`).

### 2.2 Proposed Additive SQLite Schema (Database 1)
To preserve the strict DB1 / DB2 physical separation, **no DB2 PII or secret keys** are stored in DB1; DB1 stores only the non-secret `owner_principal_id` string (`MOWN-...`) as reviewer attribution.

```sql
-- 1. Additive column on `customers` (nullable-safe backfill via ALTER TABLE)
ALTER TABLE customers
    ADD COLUMN kyc_status TEXT NOT NULL DEFAULT 'pending_review'
    CHECK (kyc_status IN ('pending_review', 'under_review', 'approved', 'rejected', 'resubmission_required'));

-- 2. Formal KYC Review & Decision Audit Table in Database 1
CREATE TABLE IF NOT EXISTS customer_kyc_reviews (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    review_uid               TEXT    NOT NULL UNIQUE,
    customer_id              INTEGER NOT NULL
                                     REFERENCES customers(id) ON DELETE RESTRICT,
    document_id              INTEGER REFERENCES customer_documents(id) ON DELETE SET NULL,
    status                   TEXT    NOT NULL
                                     CHECK (status IN ('pending_review', 'under_review', 'approved', 'rejected', 'resubmission_required')),
    submission_note          TEXT    NOT NULL DEFAULT '',
    decision_reason          TEXT,
    reviewed_by_principal_id TEXT,
    reviewed_at              TEXT,
    submitted_at             TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at               TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_customer_kyc_reviews_lookup
    ON customer_kyc_reviews(customer_id, status, submitted_at);
```

### 2.3 Security & Authorization Implications
1. **Triple Gate on Admin KYC Decisions (`POST /api/admin/kyc/<review_uid>/decision`):**
   - Must enforce `@require_auth(require_csrf=True)` (active customer session + valid `X-CSRF-Token`).
   - Must enforce `require_eligible_owner(cust_db, admin_db, g.current_customer)` AND `require_active_owner_session(admin_db, owner, required_level="full")` (`X-Owner-Session-Token`).
   - Must block self-review conflicts or log elevated audit warnings if `customer_id == owner["customerId"]` (policy decision for user approval).
2. **Safe KYC Document Inspection (`GET /api/admin/kyc/documents/<int:document_id>`):**
   - Stream ONLY `doc_category IN ('kyc_document', 'pdf_attachment', 'profile_photo')` with validated `mime_type` (`application/pdf`, `image/png`, `image/jpeg`, `image/webp`), `X-Content-Type-Options: nosniff`, `Cache-Control: private, no-store`, and `Content-Disposition: attachment` for PDFs (never rendering arbitrary uploaded HTML/SVG inline).
3. **Dual-Database Audit Trail:**
   - Record decision in DB1 `audit_logs` (`actor_type = 'admin'`, `action = 'kyc_approved' | 'kyc_rejected' | 'kyc_resubmission_requested'`), insert customer `notifications` record (`event_type` extended or `'account_status_changed'`), AND record in DB2 `owner_audit_logs`.
4. **Explicit Policy Decisions Requiring User Approval:**
   - *Grandfathering:* Should existing verified customers (`email_verified = 1`) be backfilled as `'approved'` or `'pending_review'` during migration?
   - *Financial Gating:* Should `pending_review` / `rejected` KYC block Money Transfers or Credit Card Applications, or display a non-blocking verification badge on Dashboard & Profile?

### 2.4 Additive Migration Plan
1. Online backup of **both** DB1 and DB2 (`python backend/scripts/sqlite_backup.py backup`).
2. Execute `ALTER TABLE customers ADD COLUMN kyc_status ...` (guarded by `PRAGMA table_info(customers)` check so migration is idempotent) and `CREATE TABLE IF NOT EXISTS customer_kyc_reviews`.
3. Backfill initial `customer_kyc_reviews` rows for customers who uploaded `pdf_attachment` or `kyc_document` records.
4. Verify `PRAGMA foreign_key_check` & `PRAGMA quick_check` on both DB1 and DB2.

### 2.5 Test Plan
- Non-owner customer calling `/api/admin/kyc/*` receives `403 ADMIN_FORBIDDEN`.
- Owner without fresh `X-Owner-Session-Token` or missing `X-CSRF-Token` receives `401`/`403`.
- Valid Owner approve/reject transitions update `customers.kyc_status`, `customer_kyc_reviews`, DB1 `audit_logs`, DB1 `notifications`, and DB2 `owner_audit_logs`.
- Customer resubmitting a KYC document (`doc_category = 'kyc_document'`) transitions `'rejected'`/`'resubmission_required'` back to `'pending_review'` cleanly.
- Frontend tests for Customer Profile KYC status card + upload and Admin Dashboard KYC review queue modal.

---

## 3. MB-04: Safe Archive & Cleanup Plan for Stale Scratch & Duplicate Backups in `backend/instance/`

### 3.1 Observed File Inventory in `backend/instance/` (Read-Only Inspection)
Active paths configured in `backend/.env`:
- **Active Customer Banking DB1:** `backend/instance/mockstra_bank.db` (`7,753,728` bytes, plus `-shm` / `-wal`)
- **Active Owner/Admin Security DB2:** `backend/instance/mockstra_admin_security.db` (`94,208` bytes, plus `-shm` / `-wal`)

Non-active scratch & historical snapshot files currently present in `backend/instance/`:

| File Group | Files Observed | Classification | Recommended Action (Pending Approval) |
|---|---|---|---|
| **Scratch Test DB** | `mockstra-browser-test.db` (`5,181,440` B), `-shm`, `-wal` | Stale manual/browser test scratch DB | Move to quarantine archive (`_archive_pending_signoff/`), delete after verification |
| **Root Pre-Migration / Browser Backups** | `mockstra_bank.db.backup-20261223-190839` (+`-shm`/`-wal`), `mockstra_bank.db.pre-browser-20261223-192845` (+`-shm`/`-wal`), `mockstra_bank.pre-migration-20261224T122240Z.db`, `mockstra_bank.pre-v20261224-2.backup.db` (+`-shm`/`-wal`) | Duplicate root-level backups cluttering `backend/instance/` | Consolidate to archive folder; retain only latest verified golden pair |
| **Historical `backups/` Snapshots** | `mockstra_bank.pre-cutover-20261224.backup.db*`, `mockstra_bank.pre-part21-cutover.backup.db*`, `mockstra_bank.pre-owner-setup.db*`, `mockstra_bank.pre-name-update-20261224T175409Z.backup.db*`, `mockstra_bank.pre-final-name-update-20261224T175643Z.backup.db*`, `mockstra_admin_security.pre-owner-setup.db*`, `mockstra_admin_security.pre-pending-fix-20261224T170437Z.backup.db*`, `mockstra_admin_security.pre-rotation-20261224T181007Z.backup.db*` | Pre-cutover/pre-rotation incremental snapshots (+ stray `-shm`/`-wal` sidecars created when opened) | Archive older pre-cutover files; keep `mockstra_bank.verified.db` and `mockstra_admin_security.verified.db` (or fresh `sqlite3.backup()` golden copies) |

### 3.2 Safe Two-Phase Archive & Cleanup Procedure (Await Approval)
1. **Pre-Flight Lock & Integrity Check:**
   - Ensure no Flask dev server or SQLite browser holds open locks on `backend/instance/*.db`.
   - Run `python backend/scripts/sqlite_backup.py verify --db backend/instance/mockstra_bank.db` and `--db backend/instance/mockstra_admin_security.db`.
   - Create a fresh golden verified backup of both active DBs using `sqlite_backup.py backup` (produces clean single-file SQLite snapshots without un-checkpointed WAL sidecars) and record SHA-256 checksums.
2. **Phase 1 — Non-Destructive Quarantine (Reversible):**
   - Move `mockstra-browser-test.db*` and the older timestamped backup/sidecar files out of `backend/instance/` and `backend/instance/backups/` into `backend/instance/_archive_20261224/` along with a `MANIFEST_SHA256.txt` file.
   - Re-run `sqlite_backup.py verify` on the two active DBs and run `pytest` + smoke check to prove zero dependency on archived files.
3. **Phase 2 — Permanent Purge (Requires Second Explicit User Sign-Off):**
   - After confirming the live application boots cleanly and all data is intact, remove `backend/instance/_archive_20261224/` while retaining the single verified golden backup pair in `backend/instance/backups/`.

### 3.3 Rollback Plan
- Because Phase 1 only moves non-active files to `_archive_20261224/` and never modifies `mockstra_bank.db` or `mockstra_admin_security.db`, rollback is an instant `Move-Item` back to the original path, or an online restore via `python backend/scripts/sqlite_backup.py restore`.
