# Mockstra Bank — Dual-SQLite Database Preservation & Integrity Report

**Audit Method:** Strict read-only SQLite URI (`file:<path>?mode=ro`) + runtime pragma verification  
**Live Database Mutation Policy:** ZERO live DB writes/resets/merges during final verification (`before_live == after_live` asserted across E2E & unit tests)  
**Overall Status:** `PASS`

---

## 1. Physical Two-Database Architecture Separation

Mockstra Bank maintains **two physically separated SQLite databases** per environment, with distinct schemas, distinct UUID identities, and zero table overlap:

1. **Database 1 — Customer Banking (`mockstra_bank.db`)**
   - Absolute Path: `C:\Users\putth\Desktop\MOCKSTAR_BANK\backend\instance\mockstra_bank.db`
   - Env Keys: `SQLITE_CUSTOMER_DB_PATH` (`len=70`), legacy alias `SQLITE_DB_PATH` (`len=70`)
   - Observed Size: `11,304,960` bytes (`2026-12-25T18:04:28.444522+00:00`)
   - `PRAGMA integrity_check`: **`[('ok',)]`**
   - `PRAGMA foreign_key_check`: **`0` violations** (`[]`)
   - `PRAGMA journal_mode`: **`wal`**
   - `database_identity`: UUID `f964d144-3d09-49fa-8d78-faa3a43b60f1` | Environment: `development` | Schema Version: `2026.12.24.3` | Initialized: `2026-12-24T12:22:40.908783Z`

2. **Database 2 — Owner & Admin Security (`mockstra_admin_security.db`)**
   - Absolute Path: `C:\Users\putth\Desktop\MOCKSTAR_BANK\backend\instance\mockstra_admin_security.db`
   - Env Key: `SQLITE_ADMIN_DB_PATH` (`len=80`)
   - Observed Size: `94,208` bytes (`2026-12-25T17:00:02.995362+00:00`)
   - `PRAGMA integrity_check`: **`[('ok',)]`**
   - `PRAGMA foreign_key_check`: **`0` violations** (`[]`)
   - `PRAGMA journal_mode`: **`wal`**
   - `database_identity`: UUID `b7697a11-70e5-4bfc-b49f-84b76f5672e0` | Environment: `development` | Schema Version: `2026.12.24.3` | Initialized: `2026-12-24T12:22:40.989756Z`

---

## 2. Live DB1 Read-Only Table & Record Verification

| Table | Verified Row Count | Notes |
|---|---|---|
| `customers` | `2` | Preserved intact |
| `customer_accounts` | `2` | Preserved intact (`482916375028xxxx`, `MOCK...`) |
| `customer_profiles` | `2` | Preserved intact |
| `customer_addresses` | `4` | Preserved intact |
| `customer_documents` | `4` | Preserved intact (BLOB storage) |
| `customer_signatures` | `2` | Preserved intact |
| `customer_recovery_questions` | `6` | Distinct customers: `2`; hash algorithm: `$argon2id$` (all 6) |
| `cards` | `2` | `active`: `1`, `blocked_pin`: `1`; card PIN hash: `$argon2id$` (2/2), card number hash: `hex_64` (2/2) |
| `card_application_records` | `2` | Preserved intact |
| `card_security_attempts` | `20` | Immutable audit trail of PIN attempts |
| `card_recovery_authorizations` | `1` | Preserved intact |
| `transactions` | `10` | Immutable financial ledger rows preserved |
| `transaction_denominations` | `11` | Preserved intact |
| `transaction_idempotency` | `10` | Preserved intact |
| `customer_balance_enquiries` | `2` | Preserved intact |
| `email_verification_otps` | `8` | Hashed single-use OTPs preserved |
| `notifications` | `18` | Preserved intact |
| `audit_logs` | `82` | Preserved intact |
| `auth_sessions` | `11` | Preserved intact |
| `security_rate_limits` | `4` | Preserved intact |
| `support_requests` | `0` | Ready for customer support tickets |
| `ai_conversations` / `ai_messages` | `1` / `26` | Preserved intact |
| `ai_documents` / `ai_document_chunks` / `fts` | `19` / `54` / `54` | Shared Blueprint KB: `15` docs / `46` chunks (`KB_VERSION = 2026.12.26.2`) |
| `rag_sync_jobs` | `1` | Preserved intact |
| `database_identity` | `1` | UUID `f964d144-3d09-49fa-8d78-faa3a43b60f1` |

---

## 3. Live DB2 Read-Only Table & Owner Record Verification (Sanitized)

| Table | Verified Row Count | Notes |
|---|---|---|
| `owner_identity` | `1` | Principal ID: `MOWN-B41FEBC53CF16B0E`, Role: `OWNER_ADMIN`, Status: `pending_provisioning`, `has_bootstrap_hash=True` (1), `provisioned_at=None` |
| `owner_recovery_questions` | `3` | Principal `MOWN-B41FEBC53CF16B0E`, questions `1,2,3`, Argon2id hashed (`argon2id`) |
| `admin_otp_records` | `3` | `('verified', 'smtp_accepted')`: 3 (no raw OTPs stored) |
| `admin_rate_limits` | `1` | Active rate-limit state preserved |
| `owner_audit_logs` | `13` | `owner_terminal_setup_saved` (4), `owner_otp_sent_smtp` (3), `owner_otp_challenge_reset` (3), `owner_verification_succeeded` (3) |
| `owner_verification_attempts` | `7` | Attempt trail preserved |
| `owner_verification_sessions` | `3` | Session audit history preserved |
| `database_identity` | `1` | UUID `b7697a11-70e5-4bfc-b49f-84b76f5672e0` |

---

## 4. Verified Backup Inventory (`backend/instance/backups/`)

Latest verified backup pairs confirmed on disk:
- `mockstra_bank.pre_kb_20261226_145749.db` (`11,833,344` bytes) & `mockstra_admin_security.pre_kb_20261226_145749.db` (`94,208` bytes)
- `mockstra_bank.pre_five_agent_fix_20261225T181716Z.db` (`11,309,056` bytes) & `mockstra_admin_security.pre_five_agent_fix_20261225T181716Z.db` (`94,208` bytes)
- `mockstra_bank.golden.db` (`7,753,728` bytes) & `mockstra_admin_security.golden.db` (`94,208` bytes)
- `mockstra_bank.verified.db` (`7,753,728` bytes) & `mockstra_admin_security.verified.db` (`94,208` bytes)
- Plus pre-cutover, pre-owner-setup, pre-name-update, and pre-rotation timestamped backups preserved cleanly.
