# Mockstra Bank — Owner Activation Final Report

**Generated:** 2026-12-25 (Stage 2 Ready / Stage 3 Owner Interactive Execution Pending)  
**Stage Status:** `IMPLEMENTATION COMPLETE` · `AWAITING OWNER ACTION` *(for live Stage 3 interactive activation on `/admin`)*  
**Primary Authoritative Agents:** Agent 1 (Owner Identity & Security), Agent 3 (Owner Activation Workflow), Agent 5 (Integration & QA)

---

## 1. Executive Classification Matrix

| Capability / Control | Status | Verification Summary |
|---|---|---|
| Dual Physical SQLite Architecture (`DB1` + `DB2`) | `LIVE VERIFIED` | `backend/instance/mockstra_bank.db` (`7,753,728` B) and `backend/instance/mockstra_admin_security.db` (`94,208` B) verified physically separated, `PRAGMA integrity_check = ok`, zero FK violations, SHA-256 unchanged pre/post verification. |
| Singleton Owner Principal Preservation (`MOWN-B41FEBC53CF16B0E`) | `LIVE VERIFIED` | DB2 singleton `owner_identity` (`id = 1`) preserves `MOWN-B41FEBC53CF16B0E`, `role = 'OWNER_ADMIN'`, `status = 'pending_provisioning'`, `mapped_customer_id = NULL`, `mapped_customer_code = NULL`. |
| 3-HMAC Customer Match Eligibility (`MCUST000001`) | `LIVE VERIFIED` | Live read-only HMAC comparison confirms DB2 `full_name_hmac`, `email_hmac`, and `dob_hmac` uniquely match DB1 active/verified customer `MCUST000001` (`verify_db2_encryption()` `ok = True`, `decryptionValidUtf8 = True`, `hmacSelfMatch = True`, `customerRecordMatched = True`). |
| Bootstrap Secret Hardening (`validate_owner_bootstrap_secret`) | `IMPLEMENTATION COMPLETE` | Enforced in `backend/app/services/owner_service.py` (`validate_owner_bootstrap_secret`) and `backend/scripts/setup_owner.py`: rejects `< 12` chars, outer whitespace, missing character classes, `4+` repeats, common words/sequences, DOB variants (`YYYY-MM-DD`, `YYYYMMDD`, `DDMMYYYY`, `MMDDYYYY`), and non-generic PII/email tokens (`len >= 4`). Verified in `test_owner_setup_cli.py` and `test_owner_activation_e2e.py`. |
| Argon2id Hashing & Recovery Question Enrollment | `LIVE VERIFIED` (DB2 Read-Only) / `IMPLEMENTATION COMPLETE` | `bootstrap_secret_hash` and all `3/3` `owner_recovery_questions` hashes in live DB2 begin with `$argon2id$` (`failed_attempts = [0, 0, 0]`, `anyLocked = False`). |
| End-to-End Owner Provisioning Flow & Atomic Rollback | `IMPLEMENTATION COMPLETE` | `provision_owner()` enforces DB2 `X-Owner-Session-Token` (`auth_level = 'full'`), brute-force rate limiting (`owner_boot:{principal}` 5 attempts / 15m lockout), explicit `approveProvisioning = True`, atomic `UPDATE owner_identity ... WHERE id = 1 AND status = 'pending_provisioning'` with `rowcount == 1`, `owner_audit_logs`, and `try/except rollback`. |
| Pre-Activation Secret Rotation CLI (`python run.py --setup-owner`) | `IMPLEMENTATION COMPLETE` | Preserves `MOWN-B41FEBC53CF16B0E` when pressing Enter on step `[6/7]` while `pending_provisioning`, blocks duplicate setup once `ACTIVE`, and verifies 3-HMAC match cleanly. |
| Interactive Live Owner Provisioning in `/admin` (`pending_provisioning` -> `ACTIVE`) | `AWAITING OWNER ACTION` | Deliberately blocked from automation. Awaits the real Owner (`MCUST000001`) signing in, verifying a genuine Brevo inbox OTP, entering their private Bootstrap Secret, checking explicit approval, and clicking **Approve Provisioning & Continue to Admin Dashboard**. |
| `FAILED — WITH EXACT ERROR AND FIX` | None remaining | Previous test-fixture PII secret overlaps and Flask `PROPAGATE_EXCEPTIONS` rollback assertion in `test_owner_activation_e2e.py` were resolved prior to final `109/109` pytest pass. |

---

## 2. Live Database 1 & Database 2 State (Read-Only `?mode=ro&immutable=1`)

Inspected directly before and after all final verification suites without modifying either live file:

- **DB1 (`backend/instance/mockstra_bank.db`)**
  - File size: `7,753,728` bytes (`-wal = 0` bytes)
  - SHA-256: `ac18b503d61e7e721b6ab589bb30f597d00a0320d2ecbfd62d9fda38e721694c`
  - `PRAGMA integrity_check`: `ok` | `PRAGMA foreign_key_check`: `0` violations
  - `database_identity`: UUID `f964d144-3d09-49fa-8d78-faa3a43b60f1`, env `development`, schema `2026.12.24.3`
  - Customer records: `2` active verified customers; `MCUST000001` (`id = 1`) uniquely matches all 3 DB2 Owner HMACs (`full_name`, `email`, `dob`). Zero `owner_*` / `admin_*` tables in DB1.

- **DB2 (`backend/instance/mockstra_admin_security.db`)**
  - File size: `94,208` bytes (`-wal = 0` bytes)
  - SHA-256: `5544dbb69fec0794ad3370df2a22b050684c87c23d7e7edd9f9d703fb34da6a9`
  - `PRAGMA integrity_check`: `ok` | `PRAGMA foreign_key_check`: `0` violations
  - `database_identity`: UUID `b7697a11-70e5-4bfc-b49f-84b76f5672e0`, env `development`, schema `2026.12.24.3`
  - `owner_identity` (`id = 1`): `owner_principal_id = MOWN-B41FEBC53CF16B0E`, `role = OWNER_ADMIN`, `status = pending_provisioning`, `mapped_customer_id = NULL`, `mapped_customer_code = NULL`, `provisioned_at = NULL`, `bootstrap_secret_hash` Argon2id populated, AES-256-GCM encrypted PII envelopes (`v1:`), 64-char HKDF HMACs.
  - Child tables: `owner_recovery_questions = 3`, `admin_otp_records = 0`, `owner_verification_sessions = 0`, `owner_verification_attempts = 0`, `admin_rate_limits = 0`, `owner_audit_logs = 3` (`owner_terminal_setup_saved`).

---

## 3. Architecture & Code Verification

- **Backend Identity & Activation Pipeline:**
  - [backend/app/routes/admin_routes.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/routes/admin_routes.py): All 18 `/api/admin/*` routes compose `@require_auth` ([backend/app/security/decorators.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/security/decorators.py)) with `require_eligible_owner` and `require_active_owner_session` ([backend/app/services/owner_service.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/services/owner_service.py)). Operational routes enforce `allow_setup=False` (`403 OWNER_NOT_PROVISIONED` before activation).
  - [backend/app/services/owner_service.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/services/owner_service.py): `setup_owner_identity`, `validate_owner_bootstrap_secret`, `require_eligible_owner`, `provision_owner`, `_record_admin_audit`.
  - [backend/app/security/hashing.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/security/hashing.py): `_ARGON2` (`Type.ID`, `time_cost=2`, `memory_cost=65536`, `parallelism=2`, `hash_len=32`, `salt_len=16`), `digest_token`, `hash_otp`.
  - [backend/scripts/setup_owner.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/scripts/setup_owner.py) & [backend/run.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/run.py): Visible CLI setup/rotation flow preserving `MOWN-B41FEBC53CF16B0E`.
- **Frontend Onboarding & Activation UI:**
  - [frontend/src/pages/Admin/AdminPage.tsx](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/frontend/src/pages/Admin/AdminPage.tsx): Displays **Owner Setup & Identity Provisioning** readiness cards, read-only Owner fields, Brevo **Send OTP**, 6-digit `PinBoxes`, DB2 recovery fallback (unlocked on daily quota exhaustion), terminal **Bootstrap Authorization Secret** password input, explicit approval checkbox, and **Approve Provisioning & Continue to Admin Dashboard**, transitioning cleanly into **Summary** and **End Admin Session**.

---

## 4. Stage 3 — Owner Live Interactive Activation Checklist (`AWAITING OWNER ACTION`)

1. *(Optional, only if rotating an exposed secret prior to activation)* Run `C:\Users\putth\AppData\Local\Programs\Python\Python314\python.exe run.py --setup-owner` in `backend/`, press **Enter** at `[6/7]` to keep `MOWN-B41FEBC53CF16B0E`, enter new strong secret + recovery answers, and type `SAVE`.
2. Start Flask backend (`backend/`: `python run.py` -> `http://127.0.0.1:5000`) and Vite frontend (`frontend/`: `npm run dev` -> `http://localhost:5173`).
3. Open `http://localhost:5173/sign-in` and sign in as verified customer `MCUST000001`.
4. Click **Admin** (`/admin`) -> verify **Owner Setup & Identity Provisioning** is displayed.
5. Click **Send OTP** -> read the 6-digit OTP from the registered Owner email inbox -> enter OTP -> click **Confirm**.
6. After **Owner Verification Successful.** appears, enter your private Bootstrap Authorization Secret, check **I approve controlled one-time Owner provisioning for this active SQLite database.**, and click **Approve Provisioning & Continue to Admin Dashboard**.
7. Verify **Mockstra Bank Admin Dashboard** loads live DB1/DB2 data across all 8 modules, click **End Admin Session** when finished, and notify the assistant to run Stage 4 read-only post-activation verification.
