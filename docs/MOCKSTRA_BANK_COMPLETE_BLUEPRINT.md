# Mockstra Bank — Complete 5-Level Application Blueprint & Technical Knowledge Base

- **KB Version:** `2026.12.26.2`
- **Last Verified:** `2026-12-26`
- **Application Name:** Mockstra Bank — Your Digital Banking Experience
- **Founder & Platform Administrator:** Karthikeyashivaputtha
- **Simulation Notice:** Mockstra Bank is an educational digital banking simulation platform backed exclusively by SQLite. Account numbers (`482916375028xxxx`), routing codes (`MOCK0xxxxxx`), and simulated cards (`9000`-series) are fictional educational identifiers and are not real RBI, NEFT, RTGS, IMPS, Visa, or Mastercard instruments.

---

## Level 1 — Application Architecture & Implementation Status Matrix

### 1.1 Technology Stack
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, React Router (`BrowserRouter`), Lucide React icons, Recharts data visualization, Zod schema validation, Vitest + Testing Library.
- **Backend:** Python 3.14+, Flask REST API (`create_app()`), SQLAlchemy 2.x ORM, Pydantic v2 validation, Argon2id password/PIN/recovery hashing (`argon2-cffi`), AES-256-GCM + HKDF-SHA256 + HMAC-SHA256 cryptography (`cryptography`), ReportLab (`build_transaction_receipt_pdf`), Waitress single-process multi-threaded WSGI (`backend/wsgi.py`).
- **Database Engine (SQLite ONLY — Two Physically Separate Files):**
  1. **Database 1 (`mockstra_bank.db`, `SQLITE_CUSTOMER_DB_PATH`):** Customer banking, accounts, immutable transaction ledger, cash denominations, idempotency records, cards, card security attempts, card recovery authorizations, BLOB documents/signatures, notifications, `support_requests`, AI conversations/messages/documents/chunks, `FTS5` RAG index, and durable `rag_sync_jobs`.
  2. **Database 2 (`mockstra_admin_security.db`, `SQLITE_ADMIN_DB_PATH`):** Strictly physically separated Owner & Admin Security database storing encrypted singleton `owner_identity`, `owner_recovery_questions`, `admin_otp_records`, `admin_rate_limits`, `owner_verification_attempts`, short-lived `owner_verification_sessions`, and immutable `owner_audit_logs`.
- **External & Optional Local Providers:**
  - **Email Delivery:** Brevo SMTP (`smtp-relay.brevo.com`, port `587`, `STARTTLS`).
  - **LLM & Embeddings:** Configurable via `LLM_PROVIDER` (`gemini` supported natively), `LLM_MODEL`, `LLM_API_KEY` (backend-only), plus optional `EMBEDDING_PROVIDER` (`gemini`, `openai`, `openai_compatible`, `groq`, `ollama`) and standalone `EMBEDDING_API_KEY` with fallback to `LLM_API_KEY` or deterministic local `local-hashed-bow-128` + SQLite `FTS5`.
  - **Live Web Search:** `WEB_SEARCH_PROVIDER=tavily` or `serper` via backend `WEB_SEARCH_API_KEY`.
  - **Document OCR:** Tesseract OCR (`OCR_PROVIDER=local|auto`) and optional isolated PaddleOCR worker (`backend/scripts/ocr_worker.py`).
  - **Voice I/O:** Configurable STT (`gemini`, `openai`, `groq`, `faster_whisper`, `indicconformer`) and TTS (`gemini`, `openai`, `piper`).

### 1.2 Global Navigation, Screens (1–18) & 4 Supporting Modules
- **Onboarding & Auth Routes (Screens 1–8):**
  - Screen 1: Welcome (`/`, `WelcomePage`)
  - Screen 2: Experience (`/experience`, `ExperiencePage`)
  - Screen 3: Bank Entry (`/bank`, `BankEntryPage`)
  - Screen 4: Create Account Form (`/register`, `CreateAccountPage` `mode="create"`)
  - Screen 5: Registration Review (`/register/review`, `RegistrationReviewPage`)
  - Screen 6: Modify Registration Details (`/register/modify`, `CreateAccountPage` `mode="modify"`)
  - Screen 7: Customer Sign In (`/sign-in`, `SignInPage`)
  - Screen 8: Forgot Password (`/forgot-password`, `ForgotPasswordPage`)
- **Authenticated Banking Platform Routes (`ProtectedRoute`, Screens 9–18 + 4 Supporting Modules):**
  - Screen 9: Dashboard (`/dashboard`, `DashboardPage`)
  - Screen 10: Cash Deposit (`/deposit`, `DepositPage`)
  - Screen 11: Cash Withdrawal (`/withdraw`, `WithdrawalPage`)
  - Screen 12: ATM Interface (`/atm`, `AtmPage`)
  - Screen 13: Cards Management (`/cards`, `CardsManagementPage`)
  - Screen 14: Apply Card Form (`/cards/apply/:category`, `CardApplicationPage` `step="apply"`)
  - Screen 15: Card Review Details (`/cards/review`, `CardApplicationPage` `step="review"`)
  - Screen 16: Modify Card Details (`/cards/modify`, `CardApplicationPage` `step="modify"`)
  - Screen 17: Money Transfer (`/transfer`, `MoneyTransferPage`)
  - Screen 18: AI Assistant (`/ai`, `AiAssistantPage`)
  - Supporting Module 1: Transaction Analytics (`/analytics`, `AnalyticsPage`)
  - Supporting Module 2: Transaction History & Receipts (`/transactions`, `TransactionHistoryPage`)
  - Supporting Module 3: Profile, Account Security & Support Tickets (`/profile`, `ProfilePage`)
  - Supporting Module 4: Notifications Center (`/notifications`, `NotificationsPage`)
  - Admin & Owner Portal (8 Sub-modules): `/admin/*` (`AdminPage` — visible in TopHeader Profile dropdown & Sidebar ONLY to the DB1↔DB2 3-HMAC matched Owner)

### 1.3 Authoritative Feature & Infrastructure Status Distinction
- **Implemented & Verified:** Customer Onboarding, Email OTP (`registration`, `forgot_password`, `account_reactivation`, `card_reactivation`), Sign In + Lockout, Dashboard KPIs + Unified Card Counts, Deposit, Withdrawal, ATM + 3-Wrong-PIN Card Blocking, Card Application/Deactivation/Recovery/PIN Reset, Money Transfer + Idempotency + Dual Notifications, Transaction History + Statement PDF/CSV + Receipt PDF, Analytics, Profile + Recovery Questions Re-enrollment + Support Tickets, Notifications, Admin 8 Modules + RBAC Gating, AI Assistant RAG + Runtime IST Date + EN/TE Bilingual Support + Web Search + Image/Video Analysis, Waitress WSGI & Reverse Proxy Templates.
- **Ready for Owner Action (Legitimate Human Authorization Required):** Live Database 2 Owner Activation (`pending_provisioning` -> `ACTIVE`) requires the authorized Owner to verify their real Email OTP, enter their private Bootstrap Authorization Secret, check the approval box, and click `Approve Provisioning & Continue to Admin Dashboard` inside `/admin/activation`.
- **Ready for Customer Action (Cardholder Authorization Required):** Reactivating an existing live blocked card (`blocked_pin`) requires the cardholder to complete Email OTP or 3 Recovery Questions verification and set a new 4-digit PIN in `CardRecoveryModal`.
- **Ready for External Configuration (Outside Workspace):** Purchasing/connecting a public domain name, configuring live DNS records at registrar, provisioning public CA SSL/TLS certificates (e.g., Let's Encrypt via Caddy/Nginx), and rotating/revoking Gemini keys inside Google AI Studio.

---

## Level 2 — Module 1: Entry, Onboarding & Customer Registration

### Level 3 — Submodule 1.1: Landing Flow & Registration Draft Session
- **Level 4 Feature:** Welcome, Experience Selector, Bank Entry & Draft Persistence
- **Level 5 Technical Workflow:**
  - **Purpose:** Guide new or returning visitors into account registration or sign-in while storing temporary photo/PDF/signature binary uploads safely on the backend prior to form completion.
  - **User Role:** Unauthenticated Visitor.
  - **Screen Location & Navigation Path:** `/` -> `/experience` -> `/bank` -> clicking **Create Account** opens `/register`; clicking **Review Details** opens `/register/review`; clicking **Modify Details** opens `/register/modify`.
  - **Frontend Components & Services:** `WelcomePage`, `ExperiencePage`, `BankEntryPage`, `CreateAccountPage`, `RegistrationReviewPage`, `PhotoPdfUploader`, `SignaturePad`, `RegistrationContext`, `authService.ts`, `emailService.ts`.
  - **Backend Routes & HTTP Methods:**
    - `POST /api/auth/session` — creates/resumes temporary 6-hour `RegistrationSession` (`registration_sessions`) returning `registrationSessionToken`.
    - `POST /api/auth/registration-media` — accepts multipart/form-data (`mediaKind` = `photo` | `pdf` | `signature`, optional `remove=true`) storing lossless binary BLOBs separately (`temp_photo_blob`, `temp_pdf_blob`, `temp_signature_blob`) after magic-byte + Pillow image/pypdf validation (max 10 MB `MAX_UPLOAD_BYTES`).
  - **Validation Rules:** Images must pass magic bytes & Pillow integrity (`> 0` bytes, `<= MAX_UPLOAD_BYTES`); PDFs must start with `%PDF-`, be unencrypted, and parse cleanly via `pypdf`.

### Level 3 — Submodule 1.2: Email OTP Verification, Recovery Enrollment & Account Provisioning
- **Level 4 Feature:** Complete Customer Registration (`POST /api/auth/register`)
- **Level 5 Technical Workflow:**
  - **Purpose:** Verify applicant email via Brevo SMTP OTP, enroll 3 salted Argon2id recovery questions, validate strong password, generate deterministic unique 16-digit Account Number + 11-character `MOCK` IFSC, and open an Active INR Savings Account at ₹0.00 balance.
  - **Input Fields & Validation (`RegisterCustomerPayload`):**
    - `firstName` (1–80), `middleName` (optional, 0–80), `lastName` (1–80), `gender` (`Male`, `Female`, `Prefer not to say / Not specified`).
    - `dateOfBirth` (`YYYY-MM-DD`, year >= 1900 and <= today), `email` (RFC format, lowercase trimmed, unique per customer).
    - `currentAddress` & `permanentAddress` (`houseNumber`, `streetArea`, `city`, `district`, `state`; or `sameAsCurrentAddress: true`).
    - `signatureType` (`type`, `draw`, `upload`) + `signatureTypedText` (if typed) or drawn/uploaded signature image BLOB.
    - `password` & `confirmPassword`: minimum 12 chars, at least 1 uppercase, 1 lowercase, 1 digit, 1 special character (`validate_strong_password`).
    - `recoveryAnswers`: all 3 canonical questions (`1: What is your school name?`, `2: What is your favourite hero or heroine name?`, `3: Who is your best friend?`) hashed via `hash_recovery_answer()` (NFKC Unicode + collapsed spaces + casefold + Argon2id).
  - **Backend Execution & Business Logic:**
    - `POST /api/email/send-otp` (`purpose="registration"`) sends a cryptographically random 6-digit OTP via Brevo STARTTLS (`email_service.send_otp_via_brevo_smtp`), stores salted HMAC-SHA256 hash (`email_verification_otps`), enforces 5-min expiry, 60-sec resend cooldown, max 5 wrong attempts, and per-person quota (`5/hour`, `10/day`).
    - `POST /api/email/verify-otp` marks registration session `email_verified = 1`.
    - `complete_customer_registration` in `auth_service.py` runs inside `BEGIN IMMEDIATE` (`execute_immediate_tx`): inserts `customers`, `customer_profiles`, `customer_addresses`, separate `customer_documents` (`profile_photo`, `pdf_attachment`, `signature_upload`), `customer_signatures`, `customer_recovery_questions`, and `customer_accounts` (allocating sequential `482916375028xxxx` + `MOCK0xxxxxx` via `identifier_service.py`), sends welcome notification (`account_status_changed`), records `audit_logs`, clears temp draft blobs, and sets `HttpOnly; SameSite=Lax` session cookie + `csrfToken`.
  - **Common Errors & Troubleshooting:**
    - `OTP_COOLDOWN` (`429`): Wait 60 seconds before resending.
    - `EMAIL_ALREADY_REGISTERED` (`409`): Use Sign In or Forgot Password instead.
    - `EMAIL_NOT_VERIFIED` (`400`): Verify the 6-digit email OTP before clicking Complete Registration.
  - **Automated Tests:** `backend/tests/test_auth_otp_routes.py`, `backend/tests/test_identifiers_concurrency.py`, `frontend/src/__tests__/pages-flows.test.tsx`.

---

## Level 2 — Module 2: Customer Authentication & Password Recovery

### Level 3 — Submodule 2.1: Sign In, Session Cookies & Lockout Protection
- **Level 4 Feature:** Password Sign In & CSRF-Protected Session (`POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/logout`)
- **Level 5 Technical Workflow:**
  - **Screen Location:** `/sign-in` (`SignInPage`).
  - **Business Logic (`login_customer` in `auth_service.py`):** Normalizes email lowercase; enforces per-email/IP `security_rate_limits` and per-customer `failed_login_count` (5 failures -> 15-minute `login_locked_until`); verifies Argon2id password hash; creates `auth_sessions` record storing SHA-256 `session_token_hash` & `csrf_token_hash`, issues `HttpOnly` cookie, returns `csrfToken` for `X-CSRF-Token` mutation headers. On page refresh, `AuthContext` calls `GET /api/auth/me` to restore session + rotate fresh CSRF token.
  - **Error Conditions:** `INVALID_CREDENTIALS` (`401`), `LOGIN_LOCKED` (`429`), `CUSTOMER_DISABLED` (`403`).

### Level 3 — Submodule 2.2: Forgot Password & Reset Authorization
- **Level 4 Feature:** Privacy-Safe Password Reset (`POST /api/auth/forgot-password`, `POST /api/email/verify-otp`, `POST /api/auth/reset-password`)
- **Level 5 Technical Workflow:**
  - **Screen Location:** `/forgot-password` (`ForgotPasswordPage`).
  - **Privacy Rule:** `get_forgot_password_options` never leaks whether an email is registered before daily OTP exhaustion (`fallbackAvailable: false` until daily quota exhausted) and never exposes recovery questions for arbitrary unverified emails.
  - **Workflow:** Send `forgot_password` OTP via Brevo -> verify 6-digit OTP (`POST /api/email/verify-otp`) which mints a single-use short-lived `resetToken` (`password_reset_authorizations`, 15-min TTL) -> submit `newPassword` + `resetToken` to `POST /api/auth/reset-password` -> atomically updates Argon2id `password_hash`, clears `failed_login_count = 0` & `login_locked_until = NULL`, resets rate limits, revokes all active `auth_sessions`, emits `password_updated` notification, and clears cookie so customer signs in cleanly.

---

## Level 2 — Module 3: Customer Dashboard, Profile, Account Security & Support

### Level 3 — Submodule 3.1: Customer Dashboard & KPI Aggregation
- **Level 4 Feature:** Account Overview & Card Status Sync (`GET /api/dashboard/summary`)
- **Level 5 Technical Workflow:**
  - **Screen Location:** `/dashboard` (`DashboardPage`).
  - **Data Returned (`get_dashboard_summary` in `customer_service.py`):** Full profile, masked/formatted account summary (`16`-digit Account Number & `MOCK0...` IFSC), real SQLite KPI sums (`balancePaise`, `totalDepositPaise`, `totalWithdrawalPaise`, `totalAtmDepositPaise`, `totalAtmWithdrawalPaise`, `totalMoneySentPaise`, `totalMoneyReceivedPaise`, `totalCardCount`, `moneyTransactionCount`), `unreadNotifications`, and unified `cardCounts` from `compute_card_status_counts()` (`activeCards`, `deactivatedCards = deactivatedOnly + blockedPin`, `blockedPinCards`, `totalCards`).
  - **Consistency Guarantee:** `DashboardPage`, `CardsManagementPage`, and `AtmPage` all consume `compute_card_status_counts()` — a `blocked_pin` card is never counted as active.

### Level 3 — Submodule 3.2: Profile Media, Account Deactivate/Reactivate & Recovery Questions Re-enrollment
- **Level 4 Feature:** Customer Profile & Security Settings (`GET/PUT /api/customer/profile`, `GET/POST/DELETE /api/customer/documents`, `POST /api/customer/recovery-questions`, `POST /api/customer/account-status`)
- **Level 5 Technical Workflow:**
  - **Screen Location:** `/profile` and `/profile?tab=security` (`ProfilePage`).
  - **Profile & Media:** View/update editable fields & addresses; upload/preview/download/remove lossless BLOB documents (`profile_photo`, `pdf_attachment`) via `/api/customer/documents/<id>` and signature via `/api/customer/signature/blob`.
  - **Recovery Questions Re-enrollment (`update_customer_recovery_questions`):** When a customer forgets or wants to update their 3 security recovery answers, they verify BOTH their current account password AND a fresh 6-digit Brevo Email OTP (`account_reactivation` purpose), enter 3 new answers, and save new salted Argon2id hashes — resetting `failed_attempts = 0` & `locked_until = NULL`, clearing `recovery_q:<id>` rate limits, and logging `recovery_questions_reenrolled` (with zero plaintext answers in logs).
  - **Account Status Control:** Customers may deactivate their bank account anytime (preserves balance & existing cards while blocking deposits, withdrawals, transfers, ATM, and card applications) and reactivate via Brevo Email OTP (or 3 recovery questions if daily OTP quota exhausted).

### Level 3 — Submodule 3.3: Customer Support Requests
- **Level 4 Feature:** Persistent Customer Support Tickets (`GET/POST /api/customer/support-requests`, `PATCH /api/customer/support-requests/<request_uid>/close`)
- **Level 5 Technical Workflow:**
  - **Screen Location:** `/profile?tab=support` (`ProfilePage` Support tab).
  - **Workflow:** Customer selects category (`account`, `card`, `transaction`, `otp_security`, `general`), subject (3–140 chars), description (10–2000 chars); backend (`support_service.py`) generates `SUP-xxxxxxxxxxxx`, persists row in `support_requests` (`customer_id` foreign key), emits notification and audit log. Owners inspect tickets in Admin -> Support Tickets.

---

## Level 2 — Module 4: Cash Deposit & Cash Withdrawal

### Level 3 — Submodule 4.1: Cash Deposit
- **Level 4 Feature:** Denomination-Backed Atomic Cash Deposit (`POST /api/deposit`, `GET /api/deposit/history`)
- **Level 5 Technical Workflow:**
  - **Purpose & Role:** Authenticated customer credits INR cash into their own verified Active savings account.
  - **Screen Location:** Sidebar -> **Deposit** (`/deposit`, `DepositPage` + `TransactionSlipScaffold`).
  - **Inputs & Validation (`DepositPayload`):** Value date (`DD/MM/YYYY` -> ISO), own 16-digit `targetAccountNumber` + 11-char `targetIfscCode` (ownership verified `403` on mismatch), currency note counts (`₹2000, ₹500, ₹200, ₹100, ₹50, ₹20, ₹10, ₹5, ₹1`), and optional `Transaction Description` (max 200 chars, with an inline `X` Clear button `"Clear transaction description"` that clears only the draft text input and never deletes or cancels any transaction).
  - **Backend & DB Execution (`execute_cash_deposit` in `transaction_service.py`):** Checks idempotency cache (`transaction_idempotency`), recalculates `amount_paise` server-side from denominations (`<= SINGLE_DEPOSIT_MAX_PAISE`, default ₹5,00,000), locks in `BEGIN IMMEDIATE` transaction, increments `customer_accounts.balance_paise`, inserts append-only `transactions` row (`tx_type='deposit'`, `direction='credit'`) + `transaction_denominations` lines, creates `deposit_completed` notification and `cash_deposit_completed` audit log, returns serialized transaction + opens `ReceiptModal`.

### Level 3 — Submodule 4.2: Cash Withdrawal
- **Level 4 Feature:** Sufficient-Balance Atomic Cash Withdrawal (`POST /api/withdraw`, `GET /api/withdraw/history`)
- **Level 5 Technical Workflow:**
  - **Screen Location:** Sidebar -> **Withdraw** (`/withdraw`, `WithdrawalPage` + `TransactionSlipScaffold`).
  - **Business Logic & Safeguards (`execute_cash_withdrawal`):** Enforces active account, valid denominations `> 0`, single-transaction limit (`SINGLE_WITHDRAWAL_MAX_PAISE`, default ₹1,00,000), daily withdrawal limit (`daily_withdrawal_limit_paise`), and strict non-negative balance check (`INSUFFICIENT_BALANCE` `400` if `amount_paise > balance_paise`; SQLite `CHECK (balance_paise >= 0)` also enforces invariance at DB level). Debits account, records `tx_type='withdrawal'`, `direction='debit'`, creates `withdrawal_completed` notification, and provides receipt viewing & PDF download.

---

## Level 2 — Module 5: Money Transfer

### Level 3 — Submodule 5.1: Privacy-Safe Beneficiary Verification & Atomic P2P Transfer
- **Level 4 Feature:** Two-Step Verified Money Transfer (`POST /api/transfer/verify-recipient`, `POST /api/transfer`, `GET /api/transfer/history`, `GET /api/transfer/recipient-photo` [`403`])
- **Level 5 Technical Workflow:**
  - **Purpose & Role:** Authenticated customer transfers INR from their Active account to another verified Active Mockstra Bank customer account.
  - **Screen Location:** Sidebar (`ArrowLeftRight` Money Transfer icon) -> **Money Transfer** (`/transfer`, `MoneyTransferPage`).
  - **Step 1 — Recipient Verification (`verify_transfer_recipient` in `transfer_service.py`):**
    - Inputs: `accountNumber` (16 digits) + `mockIfscCode` (11 chars `MOCK0...`). Rate-limited (`30/300s`).
    - Rejects self-transfer (`SELF_TRANSFER_NOT_ALLOWED` `400`), missing target (`404 RECIPIENT_NOT_FOUND`), or deactivated target (`RECIPIENT_ACCOUNT_INACTIVE` / returns `accountStatus` & `verified: account.status == 'active'`).
    - Returns **only privacy-safe fields**: `maskedAccountNumber`, `mockIfscCode`, `recipientName`, `recipientEmailMasked` (`mask_email`), `accountStatus`, `verified`. Recipient photographs are explicitly blocked (`403 RECIPIENT_PHOTO_RESTRICTED`).
  - **Step 2 — Atomic Transfer Execution (`execute_money_transfer` in `transfer_service.py`):**
    - Requires manual positive INR amount (`amountPaise > 0`, `<= SINGLE_TRANSFER_MAX_PAISE`, default ₹2,50,000) and optional description (with non-destructive `X` clear button).
    - **Idempotency First:** Checks `transaction_idempotency` BEFORE recipient status re-checks so a network retry with the same `Idempotency-Key` returns cached `200` receipt even if beneficiary later changed status; altered payload with same key raises `409 IDEMPOTENCY_CONFLICT`.
    - Inside `BEGIN IMMEDIATE`: validates active sender & beneficiary accounts, enforces non-negative sender balance, debits `sender_account.balance_paise` & credits `recipient_account.balance_paise`, inserts paired ledger entries linked by `transfer_pair_id` (`tx_type='transfer_sent'` for sender, `'transfer_received'` for recipient), creates dual notifications (`transfer_sent` for sender, `transfer_received` for beneficiary), records `money_transfer_completed` audit log, and returns complete transfer receipt metadata (`senderName`, `beneficiaryName`, masked accounts) for `ReceiptModal` & PDF generation.

---

## Level 2 — Module 6: ATM Simulator & Card PIN Security

### Level 3 — Submodule 6.1: Card Selection, 3-Wrong-PIN Card Blocking & ATM Operations
- **Level 4 Feature:** PIN-Gated ATM Interface (`GET /api/atm/cards`, `POST /api/atm/verify-pin`, `POST /api/atm/transaction`, `GET /api/atm/balance`, `GET /api/atm/mini-statement`)
- **Level 5 Technical Workflow:**
  - **Screen Location:** Sidebar -> **ATM** (`/atm`, `AtmPage`).
  - **Card Eligibility:** Only Active `debit` and `credit` cards appear selectable in ATM card selector; header shows unified `Active` and `Deactive` card counts.
  - **Step 1 — PIN Verification (`verify_atm_card_pin` in `atm_service.py`):**
    - Verifies 4-digit PIN via Argon2id `verify_pin()`. Blocked or deactivated cards are immediately rejected (`403 CARD_BLOCKED_PIN` / `403 CARD_NOT_ACTIVE`).
    - **3-Wrong-PIN Lockout Rule:** Each wrong PIN increments `cards.consecutive_pin_failures` and logs `card_security_attempts` (`attempt_type='atm_pin_verify'`, `success=0`). On the **3rd consecutive failure**, `cards.status` transitions atomically to `'blocked_pin'`, `blocked_at` is set, a `'security_warning'` notification is created (`"<Card> Blocked (3 Wrong PINs)"`), audit log `atm_card_blocked_pin` is recorded, HTTP `403 CARD_PIN_BLOCKED` is returned, and UI immediately refreshes card counts across ATM, Dashboard, Cards Management, and Notifications. The bank account and other cards remain unaffected.
    - On valid PIN: resets `consecutive_pin_failures = 0`, issues signed short-lived `X-ATM-Session-Token` (10-min TTL, bound via HMAC-SHA256 to `customer_id`, `card_id`, `pin_hash` prefix).
  - **Step 2 — ATM Transactions (`execute_atm_transaction`):** Supports `deposit` (`atm_deposit`), `withdraw` (`atm_withdrawal`, checks account balance + card `dailyLimitPaise` + `SINGLE_ATM_MAX_PAISE`), and `balance_enquiry` (inserts audit snapshot in `customer_balance_enquiries` without altering financial ledger; mini-statement lists last ATM channel transactions).

---

## Level 2 — Module 7: Cards Management, Application & Card Recovery

### Level 3 — Submodule 7.1: Card Categories, Application Flow, Limits & Deactivation
- **Level 4 Feature:** Card Lifecycle Management (`GET /api/cards`, `/api/cards/active`, `/api/cards/deactivated`, `POST /api/cards/apply`, `PATCH /api/cards/limit`, `POST /api/cards/deactivate`)
- **Level 5 Technical Workflow:**
  - **Screen Locations:** Sidebar -> **Cards** (`/cards`, `CardsManagementPage`) -> **+ Apply Card** (`/cards/apply/:category` -> `/cards/review` -> `/cards/modify`, `CardApplicationPage`).
  - **Categories & Identifiers:** Supports `debit`, `credit`, `shopping`, `prepaid`. Application requires customer account active state, Email OTP (`card_reactivation` or verified customer flow as enforced), 4-digit PIN + Confirm PIN, and review confirmation (`Review Details` / `Modify Details`). Backend generates simulated `9000`-series PAN (hashed via SHA-256 `card_number_hash`, storing only `card_last4` + `masked_number`), sets `status='active'`, creates `card_application_records`, `card_created` notification, and audit log.
  - **Unified Counts:** `list_customer_cards` returns `{ activeCards, deactivatedCards (includes deactivated + blocked_pin), counts: { activated, deactivated, blockedPin, total } }`. Active cards allow updating `dailyLimitPaise` (`<= ₹5,00,000`) or manual deactivation (`status='deactivated'`, does not affect bank account).

### Level 3 — Submodule 7.2: Card Recovery & Secure PIN Reset
- **Level 4 Feature:** 2-Step Authorized Card Reactivation & PIN Reset (`POST /api/cards/recovery/verify`, `POST /api/cards/recovery/invalidate`, `POST /api/cards/reactivate`, `POST /api/cards/reset-pin`)
- **Level 5 Technical Workflow:**
  - **Screen Location:** `CardsManagementPage` -> **Card Recovery** (or **Reactivate** / **Reset PIN**) -> `CardRecoveryModal`.
  - **Step 1 — Identity Verification (`verify_card_recovery_identity` in `card_service.py`):**
    - Two recovery modes for blocked/deactivated cards:
      1. **Email OTP (`otp`):** Send 6-digit OTP (`purpose="card_reactivation"`) via Brevo SMTP (`POST /api/email/send-otp`), enter OTP and confirm -> verifies HMAC-SHA256 OTP (`verify_email_otp`) + mints single-use 15-min `recoveryToken` (`card_recovery_authorizations` table, scoped to `customer_id` + `card_id` + `verification_method`).
      2. **Security Recovery Questions (`recovery_questions`):** Enter answers to all 3 questions -> normalized via NFKC Unicode + collapsed spaces + casefold + verified against Argon2id hashes (`verify_three_recovery_questions` with 5-attempt / 30-min lockout in `security_rate_limits`). If answers fail (`"Verification failed: recovery details could not be verified."`), the modal offers immediate one-click switch to **Email OTP** or direct navigation to **Profile Security (`/profile?tab=security`)** to re-enroll recovery questions using current password + Brevo OTP.
  - **Step 2 — New PIN Policy & Activation (`reactivate_customer_card` / `reset_card_pin`):**
    - New 4-digit PIN inputs unlock **only after** Step 1 verification token is issued.
    - `_validate_new_card_pin` strictly rejects: reusing the blocked/previous PIN (`PIN_REUSE_FORBIDDEN`), weak patterns (`1111`, `1212`, `1234`, `2580`, etc. — `WEAK_CARD_PIN`), and DOB-derived digits (`YYYY`, `DDMM`, `MMDD`, `YYMM`, etc. — `DOB_DERIVED_CARD_PIN`).
    - Inside `BEGIN IMMEDIATE`: atomically consumes single-use recovery token (`used_at`), updates Argon2id `pin_hash`, sets `status='active'`, resets `consecutive_pin_failures = 0`, sets `reactivated_at`, logs `card_security_attempts`, emits `card_reactivated` notification + `audit_logs`, and UI refreshes `CardsManagementPage`, `DashboardPage`, and `NotificationsPage`.

---

## Level 2 — Module 8: Transaction History, Receipts & Analytics

### Level 3 — Submodule 8.1: Searchable Transaction Ledger, PDF Receipts & Statements
- **Level 4 Feature:** Transaction Ledger, ReceiptModal, Receipt PDF & Statements (`GET /api/transactions`, `GET /api/transactions/<uid>`, `GET /api/transactions/<uid>/receipt`, `GET /api/transactions/statement`)
- **Level 5 Technical Workflow:**
  - **Screen Location:** Header Profile dropdown -> **Transaction History** (`/transactions`, `TransactionHistoryPage`) and **View / Download Receipt** buttons across Deposit, Withdraw, ATM, and Transfer (`ReceiptModal`).
  - **Receipt PDF (`build_transaction_receipt_pdf` in `receipt_service.py`):** Renders A4 ReportLab PDF exclusively from committed SQLite ledger rows (`customer_id`-scoped), converting `"₹"` to Type1 WinAnsi-safe `"INR "` with Indian comma grouping so symbols never render as black boxes, showing masked accounts, IFSC, amount in digits & Indian words, closing balance, description, optional masked card info, and denomination table.
  - **Statements (`statement_service.py`):** Exports filtered ledger in PDF or CSV (`format=pdf|csv`, with CSV formula injection protection).

### Level 3 — Submodule 8.2: Financial Analytics
- **Level 4 Feature:** Daily, Monthly, Yearly & Custom Range Analytics (`GET /api/analytics/daily|monthly|yearly|custom`)
- **Level 5 Technical Workflow:**
  - **Screen Location:** Sidebar -> **Transaction Analytics** (`/analytics`, `AnalyticsPage`).
  - **Business Logic (`analytics_service.py`):** Aggregates completed customer ledger rows into category totals (`deposit`, `withdrawal`, `atm_withdrawal`, `atm_deposit`, `transfer_sent`, `transfer_received`), opening/closing balances, credit/debit/net flow buckets, rendered via Recharts bar charts.

---

## Level 2 — Module 9: Persistent Notifications System

- **Screen Location:** TopHeader notification bell + `/notifications` (`NotificationsPage`).
- **Backend Routes & Service:** `GET /api/notifications`, `PATCH /api/notifications/<id>/read`, `PATCH /api/notifications/read-all` (`notification_service.py`).
- **Tracked Event Types (`notifications` CHECK constraint):** `deposit_completed`, `withdrawal_completed`, `atm_withdrawal_completed`, `atm_deposit_completed`, `transfer_sent`, `transfer_received`, `card_created`, `card_deactivated`, `card_reactivated`, `card_pin_reset`, `account_status_changed`, `security_warning`, `password_updated`.

---

## Level 2 — Module 10: Owner Activation & Eight-Module Admin Portal

### Level 3 — Submodule 10.1: Dual-DB Owner Architecture & Terminal Pre-Setup
- **Separation Architecture:** Customer Banking resides in DB1 (`mockstra_bank.db`). Owner identity & Admin security logs reside exclusively in DB2 (`mockstra_admin_security.db`). Neither customer Account Numbers nor IFSC codes grant Admin privilege.
- **Terminal Setup (`python run.py --setup-owner`, `backend/scripts/setup_owner.py`):**
  - Captures visible terminal inputs: Owner Full Name (`First + Middle + Last`), DOB (`YYYY-MM-DD`), Registered Email, Bootstrap Authorization Secret (min 12 chars, non-PII, non-weak) + Confirmation, Owner Principal ID (`MOWN-...` auto-generated on Enter or preserved on update/rotation), and 3 Recovery Question answers.
  - Verifies 3-factor keyed HMAC-SHA256 match against DB1 active verified customer (`full_name_hmac`, `email_hmac`, `dob_hmac`), encrypts Owner PII into DB2 using AES-256-GCM + HKDF-SHA256 (`OWNER_ENCRYPTION_KEY`), Argon2id-hashes bootstrap secret & recovery answers, and saves singleton `owner_identity` (`id = 1`, `role = 'OWNER_ADMIN'`, `status = 'pending_provisioning'`).

### Level 3 — Submodule 10.2: Web Owner Activation & Provisioning Workflow
- **Backend Routes:** `GET /api/admin/access-status`, `GET /api/admin/identity`, `GET /api/admin/session-status`, `POST /api/admin/send-otp`, `POST /api/admin/verify-otp`, `POST /api/admin/provision`, `GET /api/admin/recovery-options`, `POST /api/admin/recovery-verify`, `POST /api/admin/recovery-complete`, `POST /api/admin/logout`.
- **Fail-Closed Security:** Before legitimate provisioning (`status='pending_provisioning'`) or without a valid short-lived DB2 session token (`X-Owner-Session-Token`), **all operational Admin endpoints fail closed** with `403 OWNER_NOT_PROVISIONED` or `401 OWNER_SESSION_REQUIRED`, and unauthorized customers receive `403 ADMIN_FORBIDDEN`. Sidebar & TopHeader Admin links appear (`route_owner_access_status`) **only** when the authenticated session passes DB1↔DB2 3-HMAC verification.
- **Legitimate Provisioning Steps (`/admin/activation`):**
  1. Owner signs in cleanly as their matched DB1 customer and navigates to `/admin/activation`.
  2. Clicks **Send OTP** -> Brevo SMTP delivers 6-digit Owner OTP (`purpose='owner_verification'`, stored encrypted/HMACed in DB2 `admin_otp_records`, 5-min expiry, 60-sec cooldown, 5 wrong-attempt cap, independent `5/hr` & `10/day` quota).
  3. Enters OTP and clicks **Confirm** -> DB2 verifies OTP and issues short-lived `X-Owner-Session-Token`.
  4. Enters private terminal **Owner Bootstrap Authorization Secret**, checks explicit approval checkbox (`"I approve controlled one-time Owner provisioning for this active SQLite database."`), and clicks responsive **Approve Provisioning & Continue to Admin Dashboard**.
  5. `provision_owner()` (`owner_service.py`) verifies DB1 3-HMAC match + Argon2id bootstrap secret + explicit approval inside DB2 transaction, transitions `status` from `'pending_provisioning'` to `'ACTIVE'`, maps `mapped_customer_id` / `mapped_customer_code`, sets `provisioned_at`, writes `owner_audit_logs`, refreshes frontend `identity` + dispatches `'mockstra-owner-updated'`, and navigates to `/admin/summary`.

### Level 3 — Submodule 10.3: All Eight Admin Portal Modules (`/admin/*`)
1. **Owner Activation (`/admin/activation`):** Identity 3-HMAC badge, provisioning status, Brevo OTP verify, Bootstrap secret approval, or 2-step DB2 recovery fallback (3 recovery Qs + Bootstrap secret when daily Owner OTP quota is exhausted).
2. **Summary Dashboard (`/admin/summary`, `GET /api/admin/dashboard`):** Live DB1+DB2 aggregate totals (customers, active accounts, total deposits/withdrawals/transfers volume, active/blocked cards, open support requests).
3. **Customer Directory (`/admin/customers`, `GET /api/admin/customers`, `/api/admin/customers/<id>`):** Searchable/filterable read-only customer & account directory + detail modal + CSV export (`GET /api/admin/export?type=customers`).
4. **Transactions (`/admin/transactions`, `GET /api/admin/transactions`):** Searchable/filterable platform-wide ledger across types/statuses/date ranges + CSV export.
5. **Analytics (`/admin/analytics`, `GET /api/admin/analytics/<daily|monthly|yearly>`):** Platform-wide credit/debit volume & customer registration charts (Recharts) + CSV export.
6. **Support Tickets (`/admin/support`, `GET /api/admin/support-requests`):** Customer support ticket queue synced from `support_requests` + CSV export.
7. **Security Logs (`/admin/security`, `GET /api/admin/platform-audit`):** DB1 customer security/authentication/card/transaction `audit_logs` + CSV export.
8. **Owner Audit Log (`/admin/audit`, `GET /api/admin/audit`):** Immutable DB2 `owner_audit_logs` (OTP challenges, provisioning, exports, session revocations) + CSV export (with formula injection sanitization).

---

## Level 2 — Module 11: Intelligent AI Assistant, RAG, Search & Multimodal Services

### Level 3 — Submodule 11.1: Live Provider Status, Knowledge Base Indexing & Retrieval
- **Backend Routes (`ai_routes.py`):**
  - `GET /api/ai/status` (supports `?verify=true&refresh=true` to execute live bounded `probe_ai_provider_health()` against Gemini/LLM/TTS rather than guessing readiness solely from key presence).
  - `GET /api/ai/conversations`, `GET /api/ai/conversations/<id>`, `DELETE /api/ai/conversations/<id>`.
  - `POST /api/ai/upload` (PDF, JPG/JPEG/PNG/WebP images, TXT/MD documents, MP4/WebM/MOV videos; magic-byte + size validated, saved strictly scoped by `customer_id`).
  - `GET /api/ai/documents/<id>/content` (customer-scoped binary streaming + HTTP `Range` `206` support for HTML5 video/image preview).
  - `GET /api/ai/rag/sync-status`, `POST /api/ai/rag/sync` (`RagSyncJob` durable queue supporting `EMBEDDING_PROVIDER` + standalone `EMBEDDING_API_KEY` or `LLM_API_KEY` fallback + `local-hashed-bow-128` fallback).
  - `POST /api/ai/chat`, `GET /api/ai/messages/<id>/audio`, `POST /api/ai/transcribe`.
- **Knowledge Base & Hybrid Retrieval (`knowledge_base_service.py` + `rag_service.py`):**
  - Indexes versioned Mockstra Bank Blueprint sections & official docs into `ai_documents` (`customer_id IS NULL`) + `ai_document_chunks` + `ai_document_chunks_fts` (`FTS5`), replacing superseded older KB versions cleanly so stale docs never override current behavior and duplicate chunks never accumulate.
  - Private customer PII, balances, OTPs, passwords, PINs, recovery answers, Bootstrap Secrets, API keys, and `OWNER_ENCRYPTION_KEY` are **never** indexed into shared KB documents.
  - `retrieve_relevant_chunks` combines SQLite `FTS5` BM25 keyword search (with English + Telugu domain keyword expansion) and cosine vector similarity across ALL shared KB chunks + authorized customer chunks, returning structured metadata citations (`fileName`, `moduleName`, `section`, `kbVersion`, `pageNumber`).

### Level 3 — Submodule 11.2: Live Gemini, Runtime IST Date/Time, Web Search & Media
- **Bilingual English & Telugu Support:** Automatically detects Telugu script (`\u0C00-\u0C7F`) or explicit language preference and responds fluently in Telugu for Telugu queries or English for English queries.
- **Authoritative Runtime Date & Time:** Every `POST /api/ai/chat` injects live `Asia/Kolkata` (`IST`, `+05:30`) date, weekday, and time from Python `datetime.now(_get_ist_timezone())`, preventing stale model training cutoffs or old chunks from misstating today's date/weekday.
- **Web Search (`web_search_service.py`):** When **Web Search** is enabled (or time-sensitive queries need current events and search is configured), calls Tavily/Serper with current date context, extracts clickable `https://` source URLs & publication dates, and distinguishes publication date from event date. Rejects non-HTTP(S) URLs.
- **Image Understanding & OCR:** Images sent via `POST /api/ai/upload` + `/api/ai/chat` are passed inline (`inlineData` base64 for Gemini / vision providers) for real vision analysis AND scanned via Tesseract/PaddleOCR (`extract_image_ocr_text` / `extract_pdf_pages`) for text retrieval.
- **Video Understanding:** `.mp4`, `.webm`, `.mov` files validate magic bytes, stream safely with HTTP `206` preview in `AiAssistantPage`, and pass to `gemini` (`videoSupported: true`) for multimodal frame+audio summary. Non-Gemini providers honestly return `400 VIDEO_UNSUPPORTED_BY_PROVIDER`.
- **AI Security & Role Guardrails (`llm_service.py`):**
  - `scrub_secret_patterns()` redacts accidental OTPs, PINs, passwords, Bearer tokens, and API key literals before saving user/assistant messages.
  - Customer chat context sees ONLY the authenticated customer's own masked summary — never another customer's balance/data, never raw secrets, and never Owner-only DB2 details unless authorized.
  - Prompt injection cannot execute financial transfers, change PINs, reveal secrets, or approve Owner provisioning from chat; UI confirmation in the authenticated workflow is always mandatory.

---

## Level 2 — Module 12: Production Deployment, HTTPS, Security & Comprehensive Q&A Reference

### Level 3 — Submodule 12.1: Production Serving, HTTPS, DNS & Key Rotation
- **WSGI & Reverse Proxy:** `backend/wsgi.py` runs single-process multi-threaded Waitress (`--threads=4`) bound to `127.0.0.1:5000` behind Caddy (`deploy/Caddyfile.example`) or Nginx (`deploy/nginx.mockstra.conf.example`) terminating TLS, enforcing HTTP->HTTPS redirect, `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cache-Control: no-store`, and CSP.
- **Fail-Closed Production Guards (`config.py`, `extensions.py`):** Rejects placeholder `SECRET_KEY`/`OWNER_ENCRYPTION_KEY`, rejects relative or `:memory:` or identical SQLite DB1/DB2 paths, defaults `ALLOW_AUTO_DB_INIT=false`, disables `--seed-dev`, enforces `SESSION_COOKIE_SECURE=true`, `HttpOnly`, `SameSite=Lax`, and gates `ProxyFix` behind `TRUST_PROXY_HEADERS=true`.
- **Verification & Backup Tools:** `deploy/verify_production_https.py`, `deploy/DNS_RECORDS.example.md`, `deploy/mockstra-backend.service.example`, `deploy/start_production_waitress.ps1`, `backend/scripts/sqlite_backup.py`, `backend/scripts/rotate_owner_encryption_key.py`.

### Level 3 — Submodule 12.2: Direct Q&A & Troubleshooting Guide (All Common Scenarios)
1. **Why am I unable to sign in?** Check email casing/spelling, confirm registration completed (`email_verified = 1`), verify password (min 12 chars), or wait 15 minutes if `LOGIN_LOCKED` (`429`) triggered after 5 wrong attempts; resetting password via `/forgot-password` clears the login lockout and revokes stale sessions.
2. **Why did my OTP not arrive?** Confirm email address spelling, check spam/junk, wait out the 60-second resend cooldown (`OTP_COOLDOWN`), verify you have not exceeded 5 OTP requests/hour or 10/day across purposes, and verify backend Brevo SMTP settings (`SMTP_HOST=smtp-relay.brevo.com`, port `587`, authorized outbound IP in Brevo).
3. **Why is Owner provisioning not complete or Admin access unavailable?** Only the DB1↔DB2 3-HMAC matched customer sees Admin navigation (`/admin/*`). Before Owner verification and activation (`status='pending_provisioning'`), all operational Admin APIs fail closed (`403 OWNER_NOT_PROVISIONED`). Complete terminal `--setup-owner` (if not yet run), then sign in as the matched customer, verify the Brevo Owner Email OTP in `/admin/activation`, enter your private Bootstrap Authorization Secret, check the approval checkbox, and submit **Approve Provisioning & Continue to Admin Dashboard**.
4. **Why is my ATM card blocked?** Entering an incorrect 4-digit card PIN 3 consecutive times in ATM or Reset PIN transitions the card status to `blocked_pin`, emits a `security_warning` notification, and blocks ATM use on that card while leaving your bank account and other cards unaffected. Reactivate the card in **Cards Management -> Card Recovery** using Brevo Email OTP or all 3 Security Recovery Questions and set a new non-weak, non-DOB, non-reused 4-digit PIN.
5. **Why did recovery verification fail ("Verification failed: recovery details could not be verified.")?** Answers must match all three enrolled Security Recovery Questions from registration (`NFKC` Unicode, collapsed spacing, case-insensitive). Repeated failures (5 attempts) trigger a 30-minute lockout (`recovery_q:<id>`). Inside the Card Recovery dialog, click **Use Email OTP** for immediate OTP recovery or **Re-enroll in Profile Security** (`/profile?tab=security`) where current account password + Brevo Email OTP safely enroll 3 fresh answers.
6. **Why did money transfer fail or why is my balance not refreshing?** Ensure both sender and recipient accounts are `active`, account number is 16 digits (`482916375028xxxx`), Mockstra IFSC is 11 chars (`MOCK0xxxxxx`), transfer is not self-transfer, entered INR amount is `> 0`, `<= balance`, and `<= SINGLE_TRANSFER_MAX_PAISE` (`₹2,50,000`). Retry with a new `Idempotency-Key` if parameters changed (`409 IDEMPOTENCY_CONFLICT`). On success, UI calls `refreshAccountData()` and `refreshNotifications()`; use browser refresh or `/dashboard` if stale.
7. **Why is the receipt not downloading?** Confirm pop-up/download permissions, ensure transaction succeeded (`status='completed'`, note ATM Balance Enquiry does not generate a monetary ledger receipt), and download PDF from `ReceiptModal` (`View / Download Receipt`) or `/transactions` (`/api/transactions/<uid>/receipt`).
8. **Why is Gemini not responding / Web Search unavailable / server timeout?** Verify `GET /api/ai/status?verify=true` on the backend (`LLM_PROVIDER=gemini`, valid backend `LLM_API_KEY`, valid `WEB_SEARCH_PROVIDER=tavily` + `WEB_SEARCH_API_KEY`, network connectivity). HTTP `429` or `502`/`504` responses trigger a bounded retry before surfacing an honest upstream error; customers can also click the UI **Cancel** button during generation and **Retry** afterward.
