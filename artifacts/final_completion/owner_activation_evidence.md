# Mockstra Bank — Owner Identity, Activation & Provisioning Evidence

**SPEC Coverage:** SPEC-33 (Real Admin OTP), SPEC-34 (Owner OTP Verification), SPEC-37 (Controlled Owner Activation)  
**Project & Isolated E2E Status:** `PASS` (CLI setup, DB2 storage, OTP lifecycle, Bootstrap Secret validation, approval UX, session persistence, and fail-closed gating)  
**Live DB2 Activation Status:** `READY FOR OWNER AUTHORIZATION` (Live DB2 preserves `MOWN-B41FEBC53CF16B0E` as `pending_provisioning` without bypassing the Owner's private OTP & Bootstrap Secret)

---

## 1. Read-Only Live DB2 Status (`backend/instance/mockstra_admin_security.db`)

Inspected via read-only SQLite URI (`file:...?mode=ro`) with ZERO mutations:
- `owner_identity`: `1` singleton row
  - Principal ID: `MOWN-B41FEBC53CF16B0E`
  - Role: `OWNER_ADMIN`
  - Status: `pending_provisioning` (`is_provisioned=0`, `provisioned_at=None`)
  - Bootstrap Secret Hash: populated (`has_bootstrap_hash=1`, Argon2id hashed; never logged or exported)
  - Encrypted PII & Verifiers: `full_name_enc`, `email_enc`, `dob_enc`, `full_name_hmac`, `email_hmac`, `dob_hmac` stored inside DB2 separately from DB1
- `owner_recovery_questions`: `3` rows (`question_number = 1,2,3`), all hashed with **`argon2id`**
- `admin_otp_records`: `3` verified records (`('verified', 'smtp_accepted')`), zero raw OTPs retained
- `owner_audit_logs`: `13` immutable records (`owner_terminal_setup_saved`: 4, `owner_otp_sent_smtp`: 3, `owner_otp_challenge_reset`: 3, `owner_verification_succeeded`: 3)
- `PRAGMA integrity_check`: `ok` | `PRAGMA foreign_key_check`: `0` violations

---

## 2. Verified Owner Setup & Activation Controls

1. **Terminal Setup CLI (`python backend/run.py --setup-owner` / `backend/scripts/setup_owner.py`):**
   - Visible inputs while typing (full name, `YYYY-MM-DD` DOB, email, visible Bootstrap Secret + confirmation match status, auto-generated `MOWN-...` Principal ID when pressing Enter, and 3 recovery answers).
   - Preserves existing `MOWN-B41FEBC53CF16B0E` on rerun for rotation without creating duplicates and matches all 3 identity HMACs against DB1 before saving under active FK enforcement.
2. **Owner OTP & Session Issuance (`/api/admin/send-otp`, `/api/admin/verify-otp`):**
   - Delivers real 6-digit OTP via Brevo SMTP (port 587 STARTTLS) to verified Owner email.
   - Enforces 60s resend cooldown (`OTP_COOLDOWN`), 5-minute expiry, single-use (`OTP_REUSED`), 5 wrong-attempt lockout, and aggregate per-person quotas (5/hour `OTP_HOURLY_LIMIT_REACHED`, 10/day `OTP_DAILY_LIMIT_REACHED` unlocking 3 Recovery Questions fallback `/api/admin/recovery-verify` + `/api/admin/recovery-complete`).
   - Returns short-lived `X-Owner-Session-Token` stored in `owner_verification_sessions` in DB2.
3. **One-Time Provisioning & UI Layout (`/api/admin/provision`, `AdminPage.tsx`):**
   - Requires verified Owner session + matching Bootstrap Authorization Secret + explicit checkbox (`approveProvisioning: true`).
   - Pressing Enter inside the Bootstrap Secret field submits provisioning rather than re-submitting OTP.
   - `Approve Provisioning & Continue to Admin Dashboard` button uses multi-line wrapping (`!h-auto min-h-11 py-2.5 px-5 !whitespace-normal`) with zero clipping or horizontal overflow on desktop & mobile.

---

## 3. Automated & Visual Verification Results

- `pytest tests/test_owner_activation_e2e.py tests/test_admin_security.py tests/test_owner_setup_cli.py -v` -> **18/18 PASSED** (`8 + 4 + 6`)
- `pytest tests/test_browser_e2e_pw.py -v` -> **PASSED** (isolated DB2 Owner setup -> OTP -> Bootstrap Secret -> approval -> Admin Dashboard across Desktop `1440x900` & Mobile `390x844`)
- Frontend Vitest (`src/__tests__/admin-access-nav.test.tsx` **10/10 PASSED**): verifies F5 reload session restoration, Enter-key provisioning submit, approval button wrapping, and fail-closed non-owner gating.
- Visual Evidence: `final_screenshots/03_isolated_owner_activation.png` & `final_screenshots/04_isolated_admin_dashboard_and_8_modules.png`.

---

## 4. Single Final Action Required by Owner (`READY FOR OWNER AUTHORIZATION`)

1. Sign in as the matching DB1 customer at `http://localhost:5173/sign-in` (`127.0.0.1:5000` backend running).
2. Open **Admin** (`/admin/activation`), click **Send OTP**, enter the real 6-digit Gmail OTP, and click **Confirm**.
3. Enter your private **Owner Bootstrap Authorization Secret**, check **I approve controlled one-time Owner provisioning for this active SQLite database.**, and click **Approve Provisioning & Continue to Admin Dashboard**.
