# Mockstra Bank — Admin OTP, Owner Activation & Admin Portal Final Report

> **Scope:** Agent 2 — **SPEC-33**, **SPEC-34**, **SPEC-37**, and **SPEC-38**
> **Date:** 2026-12-25
> **Live Database Policy:** Strictly **NO** live DB1/DB2 modifications, **NO** unsolicited live Owner OTP emails, **NO** real Owner auto-activation, and **NO** secret/OTP/PII exposure.

---

## 1. Specification Status Summary (Honest Assessment)

| Spec | Title / Domain | Overall Status | Verification Summary & Notes |
|---|---|---|---|
| **SPEC-33** | Real Admin OTP Sending & Brevo SMTP Security | **IMPLEMENTATION COMPLETE** *(AWAITING OWNER ACTION)* | Live Brevo SMTP `ehlo` -> `starttls` -> `login` -> `noop` passed (`250`/`220`/`250`/`235`/`250`). Full Admin OTP lifecycle (6-digit, 5-min expiry, 60s cooldown, 5 wrong-attempt lockout, 5/hr & 10/day quotas, single-use replay prevention, sanitized SMTP errors) verified on cloned DB2 + full Pytest (`105/105`) + Vitest (`86/86`). Single remaining Owner action: click **Send OTP** interactively on `/admin`. |
| **SPEC-34** | Real Owner OTP Verification & Dual-DB Identity Gate | **IMPLEMENTATION COMPLETE** *(AWAITING OWNER ACTION)* | Confirmed real `MCUST000001` matches `MOWN-B41FEBC53CF16B0E` via live DB2 `verify_db2_encryption()` (`ok=True`, `decryptionValidUtf8=True`, `hmacSelfMatch=True`, `customerRecordMatched=True`) and cloned DB1/DB2 E2E. [AdminPage.tsx](../frontend/src/pages/Admin/AdminPage.tsx), [AppRouter.tsx](../frontend/src/routes/AppRouter.tsx), and [adminService.ts](../frontend/src/services/adminService.ts) completed with full Vitest (`86/86`, `7/7` in `admin-access-nav.test.tsx`) + Pytest (`105/105`) passing. Only interactive Owner OTP entry remains. |
| **SPEC-37** | Owner Activation (Controlled `/admin` Provisioning) | **IMPLEMENTATION COMPLETE** *(AWAITING OWNER ACTION)* | Complete Owner Activation workspace (`/admin`, `/admin/activation`), 4-card readiness checklist, OTP/recovery verification, Argon2id bootstrap verification, zero lock icons, zero unnecessary disabled controls (`Confirm` & `Approve Provisioning` validate inline), and full Pytest (`105/105`) + Vitest (`86/86`) + Playwright E2E all **VERIFIED**. Live `MOWN-B41FEBC53CF16B0E` awaits only the Owner's final OTP + Bootstrap Secret + approval submit. |
| **SPEC-38** | Admin Dashboard Operational Functionality & Visibility | **IMPLEMENTATION COMPLETE** *(AWAITING OWNER ACTION for Live Activation)* | All 8 Admin modules (`Owner Activation`, `Summary`, `Customer Directory`, `Transactions`, `Analytics`, `Support Tickets`, `Security Logs`, `Owner Audit Log`), crisp icons, KPIs, filters, and dedicated `/admin/*` URL routes are always **visible and navigable** even while Owner activation is pending (zero lock icons; `End Admin Session` uses `LogOut` icon). Backend routes strictly enforce `403 OWNER_NOT_PROVISIONED` / `401 OWNER_SESSION_REQUIRED` / `403 ADMIN_FORBIDDEN`. Cloned operational endpoints, 6 CSVs, Pytest (`105/105`), & Vitest (`86/86`) **VERIFIED**. |

---

## 2. Detailed Verification by Specification

### 2.1 SPEC-33 — Admin OTP & Brevo SMTP Security

**Audited Files:** [email_service.py](../backend/app/services/email_service.py), [owner_service.py](../backend/app/services/owner_service.py), [admin_routes.py](../backend/app/routes/admin_routes.py), [AdminPage.tsx](../frontend/src/pages/Admin/AdminPage.tsx).

- **Live Brevo SMTP Verification (`NOOP` only — zero emails sent):**
  - Connected via `smtplib.SMTP("smtp-relay.brevo.com", 587)` with `ssl.create_default_context()` (`use_tls=True`, credentials verified present in runtime config without exposing values).
  - Observed server responses: `ehlo1=250`, `starttls=220`, `ehlo2=250`, `login=235`, `noop=250` (`2.0.0 I have successfully done nothing`).
- **Cloned DB2 OTP Lifecycle (Mocked `send_otp_via_brevo_smtp`, real DB2 `MOWN-B41FEBC53CF16B0E`):**
  - `POST /api/admin/send-otp` returned `200` (`expiresInSeconds=300`, `resendCooldownSeconds=60`) and stored a salted HMAC-SHA256 `otp_hash` in DB2 `admin_otp_records`.
  - Immediate resend rejected with `429 OTP_COOLDOWN`.
  - 5 wrong OTP submissions returned `400 INVALID_OTP` (`attemptsRemaining` decrementing `4 -> 3 -> 2 -> 1 -> 0`); 6th attempt (even with valid OTP) blocked with `429 OTP_EXHAUSTED`.
  - Past-expiry OTP rejected with `400 OTP_EXPIRED` and persisted `status='expired'`.
  - Valid 6-digit OTP returned `200` and issued short-lived DB2 `ownerSessionToken` (`owner_verification_sessions`, SHA-256 hashed via `digest_token()`); immediate reuse rejected with `400 OTP_REUSED`.
  - Verified `5/hr` (`429 OTP_HOURLY_LIMIT_REACHED`) and `10/day` (`429 OTP_DAILY_LIMIT_REACHED`) quotas enforced independently in DB2 (`admin_otp_records`).

### 2.2 SPEC-34 — Dual-DB Owner Identity, Pre-Activation Fail-Closed Gate & Controlled Provisioning

**Audited Files:** [owner_service.py](../backend/app/services/owner_service.py), [admin_routes.py](../backend/app/routes/admin_routes.py), [AdminPage.tsx](../frontend/src/pages/Admin/AdminPage.tsx), [adminService.ts](../frontend/src/services/adminService.ts).

- **Untouched Cloned Live DB1 + DB2 Verification:**
  - `MCUST000002` (non-owner) rejected with `403 ADMIN_FORBIDDEN` across every Admin GET/POST endpoint (`/access-status`, `/identity`, `/recovery-options`, `/send-otp`, `/verify-otp`, `/provision`, `/logout`, `/dashboard`, `/customers`, `/transactions`, `/export`).
  - `MCUST000001` matched `MOWN-B41FEBC53CF16B0E` using real DB2 keyed HMAC-SHA256 (`full_name_hmac`, `dob_hmac`, `email_hmac`) and AES-256-GCM decryption:
    - `GET /api/admin/access-status` -> `200` (`eligible: true, provisioned: false, setupRequired: true`).
    - `GET /api/admin/identity` -> `200` (`customerCode: "MCUST000001"`, `ownerPrincipalId: "MOWN-B41FEBC53CF16B0E"`, `provisioned: false`, `setupRequired: true`, `bootstrapRequired: true`, `recoveryQuestionsConfigured: true`).
  - Operational endpoints (`/dashboard`, `/customers`, `/customers/1`, `/transactions`, `/analytics/monthly`, `/support-requests`, `/platform-audit`, `/audit`, `/export?type=customers`) all failed closed with `403 OWNER_NOT_PROVISIONED` both before and after OTP verification while `status == 'pending_provisioning'`.
- **Synthetic-Clone Provisioning & Recovery Fallback Verification:**
  - With temporary test Argon2id hashes injected exclusively into the disposable temp clone, verified:
    - `approveProvisioning=False` rejected (`400 PROVISION_APPROVAL_REQUIRED`).
    - `provision_owner` (`approveProvisioning=True` + valid Bootstrap Secret) succeeded (`201`, `provisioned=True`).
    - After `10/day` Admin OTP exhaustion, `GET /api/admin/recovery-options` unlocked 3 DB2 recovery questions; `POST /api/admin/recovery-verify` issued a restricted `recovery_step1` token (`401` on `/api/admin/dashboard`), and `POST /api/admin/recovery-complete` with Bootstrap Secret issued a `full` session token (`200` on `/api/admin/dashboard`).
    - DB2 session expiry (`expires_at` past) immediately returned `401`.
- **Defects Found & Fixed (`AdminPage.tsx`):**
  1. **Recovery Step-2 during `pending_provisioning` ([AdminPage.tsx](../frontend/src/pages/Admin/AdminPage.tsx)):** `handleRecoveryCompleteStep2` previously called `openDashboard(res.ownerSessionToken)` unconditionally even when `identity.setupRequired` was `true`, causing an immediate `403 OWNER_NOT_PROVISIONED` error banner right after recovery verification succeeded instead of letting the user submit the explicit provisioning approval box. Fixed to invoke `openDashboard` only when `!identity?.setupRequired`, clear stale recovery state on completion (and clear `recoveryStepToken` if `OWNER_RECOVERY_STEP1_INVALID`/`REQUIRED`), and render context-accurate button text (`Complete Owner Recovery Verification`).
  2. **Cooldown & Input Hygiene ([AdminPage.tsx](../frontend/src/pages/Admin/AdminPage.tsx)):** `sendOtp` now clears stale `otp` digits on successful send and syncs `cooldownSec` from `err.details.retryAfterSeconds` when `OTP_COOLDOWN` occurs; `handleRecoveryVerifyStep1` validates non-empty answers before submitting; extracted shared `resetAdminSessionState` helper across session reset paths.
- **Cross-Agent Service Fix Integrated in Phase 3 ([adminService.ts](../frontend/src/services/adminService.ts)):**
  - Coordinator added `skipUnauthorizedRedirect: true` to `completeRecoveryWithBootstrap` so a `401 OWNER_RECOVERY_STEP1_INVALID` response stays localized inside [AdminPage.tsx](../frontend/src/pages/Admin/AdminPage.tsx) rather than clearing the customer login session. Verified by a new unit test in [admin-access-nav.test.tsx](../frontend/src/__tests__/admin-access-nav.test.tsx).

### 2.3 SPEC-37 — Admin Portal, Live-Schema Queries, CSV Exports & Session Revocation

**Audited Files:** [owner_service.py](../backend/app/services/owner_service.py), [admin_routes.py](../backend/app/routes/admin_routes.py), [AdminPage.tsx](../frontend/src/pages/Admin/AdminPage.tsx), [BankingLayout.tsx](../frontend/src/layouts/BankingLayout.tsx).

- **Cloned Live-Schema Operational Verification (Post-Synthetic-Clone Activation):**
  - `GET /api/admin/dashboard`: `200 OK` (`total_customers=2`, `total_accounts=2`, `total_cards=2`, `total_transactions=7`, `databaseDiagnostics.physicallySeparated=True`).
  - `GET /api/admin/customers`, `/customers/1`, `/customers/2`: `200 OK` (`2` customers, cards & transactions nested cleanly).
  - `GET /api/admin/transactions`: `200 OK` (`total=7`).
  - `GET /api/admin/analytics/{daily,monthly,yearly}`: `200 OK` across all 3 periods.
  - `GET /api/admin/support-requests`: `200 OK`.
  - `GET /api/admin/platform-audit`: `200 OK` (`45` DB1 audit records).
  - `GET /api/admin/audit`: `200 OK` (`>= 5` DB2 owner audit records).
  - `GET /api/admin/export?type={customers,transactions,analytics,support_requests,platform_audit,audit}`: `200 OK` (`text/csv`, valid headers/rows, formula-injection neutralization via `_sanitize_csv_cell`).
  - `POST /api/admin/logout`: `200 OK` (`revoked=True`), immediately revoking `ownerSessionToken` (`401` on subsequent `/api/admin/dashboard`).
- **UI Visibility, Routes & Final Post-Edit Suites (Verified):**
  - [AppRouter.tsx](../frontend/src/routes/AppRouter.tsx) + [AdminPage.tsx](../frontend/src/pages/Admin/AdminPage.tsx) + [admin_routes.py](../backend/app/routes/admin_routes.py): added dedicated navigable `/admin/:section` routes (`/admin/activation`, `/admin/summary`, `/admin/customers`, `/admin/transactions`, `/admin/analytics`, `/admin/support`, `/admin/security`, `/admin/audit`), kept all 8 modules & icons visible regardless of pending provisioning, replaced `<Lock />` / `Lock Session` with `<LogOut />` / `End Admin Session`, removed unnecessary disabled button attributes, and preserved `ADMIN_FORBIDDEN` fail-closed isolation.
  - `npx tsc --noEmit`: **PASS** (`0` errors).
  - `npx vitest run --coverage`: **PASS (`86/86` across `12` test files)** — including `7/7` in `admin-access-nav.test.tsx` (with the new pending-owner 8-module navigation + backend `403 OWNER_NOT_PROVISIONED` test) and `16/16` in `pages-flows.test.tsx`.
  - `npx vite build`: **PASS** (`2094` modules built in `15.39s`).
- **Backend Pytest & DB2 Crypto Status (Verified):**
  - `C:\Users\putth\AppData\Local\Programs\Python\Python314\python.exe -m pytest backend/tests -v` (`RUN_LIVE_TAVILY_TEST=1`): **PASS (`105 passed in 227.22s`)** — including `test_admin_security.py` (`4/4`), `test_owner_activation_e2e.py` (`6/6`), `test_owner_setup_cli.py` (`5/5`), and Playwright Desktop + Mobile `test_browser_e2e_pw.py` (`1/1`).
  - Live DB2 read-only `verify_db2_encryption()` (`OWNER_ENCRYPTION_KEY` from `backend/.env`): `ok=True`, `integrity='ok'`, `foreignKeyViolations=0`, `decryptionValidUtf8=True`, `hmacSelfMatch=True`, `adminOtpCount=0`, `customerRecordMatched=True`.

### 2.4 SPEC-38 — Live Database Preservation & Integrity Verification

Live DB1 and DB2 SHA-256 checksums were captured before all checks and re-verified after all work completed:

| File | Size (Bytes) | Baseline SHA-256 | Final SHA-256 | Status |
|---|---:|---|---|---|
| `backend/instance/mockstra_bank.db` | 7,753,728 | `AC18B503D61E7E721B6AB589BB30F597D00A0320D2ECBFD62D9FDA38E721694C` | `AC18B503D61E7E721B6AB589BB30F597D00A0320D2ECBFD62D9FDA38E721694C` | **UNCHANGED** |
| `backend/instance/mockstra_admin_security.db` | 94,208 | `5544DBB69FEC0794AD3370DF2A22B050684C87C23D7E7EDD9F9D703FB34DA6A9` | `5544DBB69FEC0794AD3370DF2A22B050684C87C23D7E7EDD9F9D703FB34DA6A9` | **UNCHANGED** |

Cloned read-only snapshot verification confirmed live DB2 still holds:
- `owner_identity`: `owner_principal_id = 'MOWN-B41FEBC53CF16B0E'`, `mapped_customer_id = NULL`, `status = 'pending_provisioning'`, `provisioned_at = NULL`.
- `owner_recovery_questions`: `3` rows configured.
- `admin_otp_records`: `0` rows.
- `owner_verification_sessions`: `0` rows.
- `owner_audit_logs`: `3` setup rows (`owner_terminal_setup_saved`).

---

## 3. Exact User-Only Steps to Send Live Owner OTP & Activate Owner on `/admin`

1. **Start Backend & Frontend Servers:**
   - Start Flask / Waitress pointing to `backend/instance/mockstra_bank.db` (DB1) and `backend/instance/mockstra_admin_security.db` (DB2) with `backend/.env` loaded (`OWNER_ENCRYPTION_KEY`, Brevo `SMTP_*`).
   - Start the Vite frontend (`npm run dev`) or serve the built bundle.
2. **Sign In as the Configured Owner Customer (`MCUST000001`):**
   - Navigate to `/sign-in` and sign in with the email and password of `MCUST000001`.
   - Confirm the **Admin** button (`ShieldCheck` icon) appears in the left sidebar (`BankingLayout`).
3. **Open `/admin` & Request Live Brevo Owner OTP:**
   - Click **Admin** in the sidebar to open `/admin` (`Owner Setup & Identity Provisioning`).
   - Confirm the read-only identity fields (Full Name, Age/DOB, Registered Email, Account Number, IFSC Code) match your profile.
   - Click **Send OTP** (`POST /api/admin/send-otp`) to send a real 6-digit OTP via Brevo SMTP (`smtp-relay.brevo.com:587` STARTTLS) to the registered Owner email inbox (check spam/junk if needed).
4. **Verify OTP & Complete Controlled One-Time Provisioning:**
   - Enter the 6-digit OTP within **5 minutes** and click **Confirm** (`POST /api/admin/verify-otp`).
   - In the **Owner Verification Successful.** panel:
     - Enter your **Owner Bootstrap Authorization Secret** (from `python run.py --setup-owner`).
     - Check **"I approve controlled one-time Owner provisioning for this active SQLite database."**
     - Click **Approve Provisioning & Continue to Admin Dashboard** (`POST /api/admin/provision`).
5. **Confirm Active Admin Dashboard & Lock When Finished:**
   - Verify **Mockstra Bank Admin Dashboard** opens showing `Principal: MOWN-B41FEBC53CF16B0E`, physical dual-DB separation verified, and all tabs (`Summary`, `Customer Directory`, `Transactions`, `Analytics`, `Support Tickets`, `Security Logs`, `Owner Audit Log`).
   - Click **End Admin Session** when done (`POST /api/admin/logout`) to revoke the short-lived DB2 Admin session.
