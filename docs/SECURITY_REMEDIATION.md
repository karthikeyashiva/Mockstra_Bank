# Mockstra Bank — Credential Exposure Remediation & Key Rotation Playbook

> [!CAUTION]
> **No secrets are stored, echoed, or invented in this playbook.**
> Every replacement value must be generated locally using a CSPRNG (`secrets.token_hex(32)` / `secrets.token_urlsafe(48)`) or freshly issued in the upstream provider dashboard, injected exclusively into `backend/.env` (excluded via [.gitignore](../.gitignore)) or your production secrets manager, and **never** committed or pasted into logs.

---

## 1. Compromised Credential Inventory & Immediate Priority Matrix

| # | Credential / Secret | Storage / Config Location | Immediate Action | Requires DB2 Crypto Rewrite? | Blast Radius Summary |
|---|---|---|---|---|---|
| **1** | `SECRET_KEY` | `backend/.env` | Rotate immediately + revoke active sessions & pending OTPs | No (HMAC-SHA256 runtime signing key) | Forgery of `X-ATM-Session-Token` (if card PIN hash prefix known); offline OTP HMAC checking if DB obtained |
| **2** | Brevo SMTP Key (`SMTP_PASSWORD`) | `backend/.env` + Brevo Dashboard | **Revoke** exposed key in Brevo immediately; issue new SMTP key | No | Unauthorized email relay via `SMTP_SENDER_EMAIL`, quota exhaustion, phishing/reputation risk |
| **3** | Gemini API Key (`LLM_API_KEY`) | `backend/.env` + Google AI Studio / Cloud Console | **Delete/revoke** exposed key in Google Console; issue API-restricted replacement | No | Unauthorized Gemini LLM/embedding API billing & quota/rate-limit exhaustion |
| **4** | Tavily API Key (`WEB_SEARCH_API_KEY`) | `backend/.env` + Tavily Dashboard | **Revoke/regenerate** exposed key in Tavily Dashboard | No | Unauthorized Tavily search credit consumption & `429`/`502` Web Search failures |
| **5** | `OWNER_ENCRYPTION_KEY` | `backend/.env` | Generate 64+ hex char key + run [rotate_owner_encryption_key.py](../backend/scripts/rotate_owner_encryption_key.py) atomically on DB2 | **YES** (`owner_identity` + `admin_otp_records`) | Decryption of DB2 `owner_identity` PII (`full_name_enc`, `email_enc`, `dob_enc`) & HMAC computation if DB2 is also obtained |
| **6** | Owner Bootstrap Secret | DB2 `owner_identity.bootstrap_secret_hash` (Argon2id) | Replace Argon2id hash inside quiesced DB2 transaction + revoke admin sessions | Yes (Argon2id hash update in DB2) | Completes step-2 recovery (`POST /api/admin/recovery-complete`) if attacker already holds customer auth + 3 recovery answers + 10/day OTP exhaustion |
| **7** | Owner Recovery Answers (Q1–Q3) | DB2 `owner_recovery_questions.answer_hash` (Argon2id) | Replace all 3 normalized Argon2id hashes inside quiesced DB2 transaction | Yes (Argon2id hashes in DB2; check DB1 if reused) | Satisfies step-1 recovery (`POST /api/admin/recovery-verify`) after 10/day Admin OTP exhaustion |

---

## 2. Detailed Per-Credential Remediation Procedures

### 2.1 `SECRET_KEY` (Flask Signing, OTP Digests & ATM Tokens)

- **Codebase Usage:**
  - Loaded in [config.py](../backend/app/config.py) (`build_config`; production rejects blank, `REPLACE_WITH_*`, and `CHANGE_TO_*` values).
  - Consumed in [otp_service.py](../backend/app/services/otp_service.py) (`hash_otp` / `verify_otp` salted HMAC-SHA256 for customer OTPs), [owner_service.py](../backend/app/services/owner_service.py) (`send_admin_otp` / `verify_admin_otp_and_issue_session` for Admin OTPs), and [atm_service.py](../backend/app/services/atm_service.py) (`_issue_atm_token` / `verify_atm_token` HMAC-SHA256 signatures for `X-ATM-Session-Token`).
  - Note: Customer login cookies (`auth_sessions.session_token_hash`) and Admin tokens (`owner_verification_sessions.token_hash`) store SHA-256 `digest_token()` hashes rather than `SECRET_KEY` signatures, so rotating `SECRET_KEY` alone does not automatically expire existing login cookies unless you also revoke active session rows.
- **Blast Radius:** With `SECRET_KEY`, an attacker holding a `customer_id`, `card_id`, and `pin_hash` prefix could forge `X-ATM-Session-Token`, or brute-force short 6-digit OTPs offline if they exfiltrate `email_verification_otps` / `admin_otp_records`. (In non-production dev environments without `OWNER_ENCRYPTION_KEY`, `owner_service.py` falls back to `SECRET_KEY`, which production blocks.)
- **Safe Replacement Procedure:**
  1. Stop the Waitress/Flask server (`waitress-serve` / `run.py`).
  2. Back up DB1 and DB2 via `python scripts/sqlite_backup.py backup`.
  3. Generate a fresh secret (minimum 64 hex chars): `python -c "import secrets; print(secrets.token_hex(32))"`.
  4. Update `SECRET_KEY` in `backend/.env` (or production secret store).
  5. Invalidate any unverified pending OTPs and revoke active login/admin sessions during the maintenance cutover:
     - DB1: `UPDATE email_verification_otps SET status = 'invalidated' WHERE status = 'pending';` and `UPDATE auth_sessions SET revoked_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE revoked_at IS NULL;`
     - DB2: `UPDATE admin_otp_records SET status = 'invalidated' WHERE status = 'pending';` and `UPDATE owner_verification_sessions SET revoked_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE revoked_at IS NULL;`
  6. Restart Waitress.
- **Verification:** Confirm production boot rejects empty/placeholder `SECRET_KEY` (`tests/test_production_config_and_wsgi.py`), confirm previously captured OTPs or ATM tokens fail verification, and verify fresh login + OTP + ATM PIN verification succeed.

---

### 2.2 Brevo SMTP Key (`SMTP_PASSWORD`)

- **Codebase Usage:** [config.py](../backend/app/config.py) (`SMTP_HOST=smtp-relay.brevo.com`, `SMTP_PORT=587`, `SMTP_USE_TLS=true`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_SENDER_EMAIL`, `SMTP_SENDER_NAME`) -> consumed by [email_service.py](../backend/app/services/email_service.py) (`send_otp_via_brevo_smtp`) for customer OTPs (`otp_service.py`) and Admin OTPs (`owner_service.py`).
- **Blast Radius:** Unauthorized email sending under the verified Brevo sender address, quota exhaustion, phishing/reputation damage. Does **not** expose SQLite database contents.
- **Safe Replacement Procedure:**
  1. Log in to **Brevo -> Transactional / SMTP & API -> SMTP -> SMTP Keys**.
  2. **Delete/Revoke** the exposed SMTP key immediately.
  3. Create a new SMTP Key (note: Brevo requires an **SMTP key**, not a v3 REST API key). Also review Brevo **Authorized IPs** if IP allowlisting is enabled.
  4. Replace `SMTP_PASSWORD` in `backend/.env` / secrets manager and restart Waitress.
- **Verification:** Confirm the old SMTP key is absent in Brevo and run a controlled staging OTP request (`POST /api/email/send-otp`), verifying `status: "smtp_accepted"` without `SMTP_AUTHENTICATION_FAILED` (`502`).

---

### 2.3 Gemini API Key (`LLM_API_KEY`)

- **Codebase Usage:** [config.py](../backend/app/config.py) (`LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_BASE_URL`, `EMBEDDING_PROVIDER`, `EMBEDDING_MODEL`) -> consumed by [llm_service.py](../backend/app/services/llm_service.py) (`invoke_configured_llm` via `x-goog-api-key` header) and [rag_service.py](../backend/app/services/rag_service.py) (`generate_real_embedding` when `EMBEDDING_PROVIDER=gemini`).
- **Blast Radius:** Unauthorized Generative Language API calls billed to the owner's project/quota and potential `502`/`503` AI service disruptions. Does **not** expose SQLite DB1/DB2 files directly.
- **Safe Replacement Procedure:**
  1. Open **Google AI Studio / Google Cloud Console -> APIs & Services -> Credentials**.
  2. **Delete/Revoke** the exposed Gemini API key immediately.
  3. Create a new key and restrict its API scope strictly to the **Generative Language API**.
  4. Update `LLM_API_KEY` in `backend/.env` / secrets manager and restart Waitress.
- **Verification:** Sign in to a test account, verify `GET /api/ai/status` reports `llmConfigured: true`, execute a safe `POST /api/ai/chat` query (plus `POST /api/ai/rag/sync` if `EMBEDDING_PROVIDER=gemini`), and confirm zero key substrings appear in `audit_logs` or `ai_messages` (`scrub_secret_patterns`).

---

### 2.4 Tavily API Key (`WEB_SEARCH_API_KEY`)

- **Codebase Usage:** [config.py](../backend/app/config.py) (`WEB_SEARCH_PROVIDER=tavily`, `WEB_SEARCH_API_KEY`) -> consumed by [web_search_service.py](../backend/app/services/web_search_service.py) (`perform_web_search` posting to `https://api.tavily.com/search`) and [ai_routes.py](../backend/app/routes/ai_routes.py) (`GET /api/ai/status`).
- **Blast Radius:** Unauthorized Tavily search consumption and `429 WEB_SEARCH_RATE_LIMITED` / `502 WEB_SEARCH_ERROR` disruptions on AI web-search requests.
- **Safe Replacement Procedure:**
  1. Open the **Tavily Dashboard -> API Keys**.
  2. **Revoke/Delete** the compromised key and generate a new API key.
  3. Update `WEB_SEARCH_API_KEY` in `backend/.env` / secrets manager and restart Waitress.
- **Verification:** Confirm `GET /api/ai/status` returns `webSearchConfigured: true` and test `POST /api/ai/chat` with `useWebSearch: true` on a benign query.

---

### 2.5 `OWNER_ENCRYPTION_KEY` (DB2 AES-256-GCM & HMAC-SHA256 Master Key)

- **Codebase Usage:** [config.py](../backend/app/config.py) -> [owner_service.py](../backend/app/services/owner_service.py) (`_derive_owner_keys`) derives two 256-bit HKDF-SHA256 subkeys (`salt=b"mockstra-owner-db2-salt"`):
  - **AES-256-GCM encryption key** (`info=b"mockstra-owner-aes256gcm-v1"`, AAD `b"mockstra-db2-owner"`) encrypting `owner_identity.{full_name_enc, email_enc, dob_enc}`.
  - **HMAC-SHA256 key** (`info=b"mockstra-owner-hmac-v1"`) computing `owner_identity.{full_name_hmac, email_hmac, dob_hmac}` and `admin_otp_records.email_hmac`.
- **Critical Warning:** Never change `OWNER_ENCRYPTION_KEY` in `backend/.env` alone without rotating DB2 first — doing so breaks Owner decryption (`InvalidTag`) and Admin login (`403 ADMIN_FORBIDDEN`).
- **Blast Radius:** An attacker possessing **both** `OWNER_ENCRYPTION_KEY` and a copy of DB2 (`mockstra_admin_security.db`) can decrypt the Owner's stored name, email, and DOB, and compute matching HMACs. It does **not** expose `bootstrap_secret_hash` or `owner_recovery_questions.answer_hash` (Argon2id-hashed), nor customer credentials in DB1.
- **Safe Replacement & Rotation Procedure (Using [rotate_owner_encryption_key.py](../backend/scripts/rotate_owner_encryption_key.py)):**
  1. **Stop Waitress/Flask** cleanly so no concurrent writers hold locks on DB2.
  2. **Stage keys in process-only environment variables** (never pass keys on the CLI command line so they never enter shell history):
     - Export `OLD_OWNER_ENCRYPTION_KEY` (current key) and generate `NEW_OWNER_ENCRYPTION_KEY` (`python -c "import secrets; print(secrets.token_hex(32))"`).
  3. **Run approval-gated rotation** (automatically creates a verified online backup via `sqlite_backup.py`, validates old key, atomically re-encrypts `full_name_enc`/`email_enc`/`dob_enc`, recomputes `full_name_hmac`/`email_hmac`/`dob_hmac` + `admin_otp_records.email_hmac`, revokes active `owner_verification_sessions`, writes an `owner_audit_logs` record, and verifies post-commit read-back against DB1):
     ```powershell
     cd backend
     python scripts/rotate_owner_encryption_key.py rotate `
       --db instance/mockstra_admin_security.db `
       --customer-db instance/mockstra_bank.db
     ```
     Type exact approval phrase `ROTATE-DB2-OWNER-KEY` when prompted.
  4. **Update `backend/.env`:** Replace `OWNER_ENCRYPTION_KEY` with the new key, clear temporary shell variables (`Remove-Item Env:OLD_OWNER_ENCRYPTION_KEY, Env:NEW_OWNER_ENCRYPTION_KEY`), and restart Waitress.
  5. **Retire Old Backups:** Pre-rotation DB2 snapshots (`.verified.db`, `.pre-key-rotation-*.db`) are still encrypted under the old compromised key; after confirming healthy Admin sign-in, capture a fresh golden DB2 backup under the new key and securely purge old backups per [DATABASE_ARCHIVE_PLAN.md](./DATABASE_ARCHIVE_PLAN.md).
- **Emergency Rollback Procedure:**
  ```powershell
  cd backend
  python scripts/rotate_owner_encryption_key.py rollback `
    --db instance/mockstra_admin_security.db `
    --backup instance/backups/<pre-key-rotation-backup>.db `
    --customer-db instance/mockstra_bank.db
  ```
  Restore the previous `OWNER_ENCRYPTION_KEY` in `backend/.env` if rolling back.
- **Verification:** Covered automatically by `test_owner_encryption_key_rotation_and_rollback_isolated` in [test_authoritative_db_consistency.py](../backend/tests/test_authoritative_db_consistency.py) (proves old key fails decryption & HMACs, new key succeeds on PII + HMACs + `admin_otp_records`, and rollback restores old key cleanly). Run `python scripts/rotate_owner_encryption_key.py verify --db <path> --customer-db <path>` post-cutover (boolean/non-PII output only).

---

### 2.6 Owner Bootstrap Authorization Secret (`owner_identity.bootstrap_secret_hash`)

- **Codebase Usage:** Provisioned via `python run.py --setup-owner` ([setup_owner.py](../backend/scripts/setup_owner.py)), hashed via Argon2id (`hash_password` in [hashing.py](../backend/app/security/hashing.py)), stored in DB2 `owner_identity.bootstrap_secret_hash`, and verified in [owner_service.py](../backend/app/services/owner_service.py) during `provision_owner()` and fallback step-2 recovery `complete_owner_recovery_with_bootstrap()`.
- **Blast Radius:** If an attacker also compromises the Owner's customer login + passes all 3 Owner Recovery Questions (after exhausting 10/day Admin OTPs), they can obtain a short-lived `X-Owner-Session-Token` (read-only Admin Dashboard). By itself it cannot authenticate as a customer or bypass step 1.
- **Safe Replacement Procedure:**
  - Note: `setup_owner_identity()` intentionally blocks re-running `--setup-owner` once `owner_identity.status == 'ACTIVE'` (`409 OWNER_ALREADY_PROVISIONED`). Replace the hash cleanly in an offline maintenance window:
  1. Stop Waitress and create a verified DB2 backup (`python scripts/sqlite_backup.py backup --source instance/mockstra_admin_security.db`).
  2. In Python (using `getpass.getpass()` so the secret never enters shell history), generate a fresh Argon2id hash (`app.security.hashing.hash_password(new_secret)`, min 12+ random chars, recommended 24+ chars) and inside `BEGIN IMMEDIATE` on DB2:
     - `UPDATE owner_identity SET bootstrap_secret_hash = :new_hash, updated_at = :now WHERE id = 1;`
     - `UPDATE owner_verification_sessions SET revoked_at = :now WHERE revoked_at IS NULL;`
     - `DELETE FROM admin_rate_limits WHERE bucket_key LIKE 'owner_boot:%';`
     - Insert an `owner_audit_logs` entry (`action = 'owner_bootstrap_secret_rotated'`).
  3. Verify `PRAGMA integrity_check` & `PRAGMA foreign_key_check`, then restart Waitress.
- **Verification:** Confirm `bootstrap_secret_hash` begins with `$argon2id$`, old secret fails `verify_password()` (`403 INVALID_BOOTSTRAP_SECRET`), and new secret passes `verify_password()`.

---

### 2.7 Owner Recovery Question Answers (Q1–Q3 in `owner_recovery_questions`)

- **Codebase Usage:** 3 answers (`RECOVERY_QUESTION_TEXTS` Q1–Q3 in [auth_schema.py](../backend/app/schemas/auth_schema.py)) normalized (`trim`, collapsed spaces, lowercase via `normalize_recovery_answer`) and Argon2id-hashed (`hash_recovery_answer` in [hashing.py](../backend/app/security/hashing.py)), stored in DB2 `owner_recovery_questions.answer_hash`, and verified in [owner_service.py](../backend/app/services/owner_service.py) (`verify_owner_recovery_step1`) only after Admin OTP daily quota (`10/day`) is reached.
- **Blast Radius:** Satisfies step-1 Owner fallback recovery (`recovery_step1` token) if the attacker already holds the Owner's customer login and reaches 10/day OTP exhaustion (still requires the Bootstrap Secret for step 2). If the mapped customer account (`MCUST000001` in DB1) reused the same recovery answers, customer self-service recovery (`forgot_password`, `account_reactivation`, `card_reactivation`) is also weakened until rotated.
- **Safe Replacement Procedure:**
  1. Stop Waitress and back up DB2 (and DB1 if updating customer recovery questions too).
  2. Choose 3 high-entropy, non-public passphrase-style answers (distinct from DB1 customer answers if used).
  3. Via a hidden `getpass.getpass()` Python maintenance snippet inside `BEGIN IMMEDIATE` on DB2:
     - Compute `hash_recovery_answer(ans)` for `question_number IN (1, 2, 3)`.
     - `UPDATE owner_recovery_questions SET answer_hash = :h, failed_attempts = 0, locked_until = NULL, updated_at = :now WHERE owner_principal_id = :pid AND question_number = :q;`
     - Revoke active/step-1 `owner_verification_sessions` (`SET revoked_at = :now WHERE revoked_at IS NULL`) and clear `owner_rec:%` from `admin_rate_limits`.
     - Record `owner_audit_logs` (`action = 'owner_recovery_answers_rotated'`).
  4. If DB1 `customer_recovery_questions` shared the exposed answers, update those Argon2id hashes for `MCUST000001` inside `BEGIN IMMEDIATE` on DB1 as well.
  5. Verify `PRAGMA integrity_check` & `PRAGMA foreign_key_check`, then restart Waitress.
- **Verification:** Confirm old answers fail `verify_recovery_answer()`, new answers pass `verify_recovery_answer()`, and `owner_recovery_questions` has `3` active rows (`question_number` `1, 2, 3`) with `failed_attempts = 0`.

---

## 3. Post-Remediation Verification Checklist

1. **Automated Security & Consistency Suite:**
   ```powershell
   cd backend
   python -m pytest tests/test_production_config_and_wsgi.py tests/test_authoritative_db_consistency.py tests/test_dev_seed.py -v
   ```
2. **Production Secrets Scan:** Confirm `.gitignore` excludes `backend/.env` and zero hardcoded/live keys exist in tracked files (`backend/app/`, `backend/scripts/`, `docs/`, `frontend/`).
3. **Database Integrity Verification:** Run `python scripts/sqlite_backup.py verify` on both DB1 and DB2, and `python scripts/rotate_owner_encryption_key.py verify --db <DB2> --customer-db <DB1>` confirming boolean success without PII output.
