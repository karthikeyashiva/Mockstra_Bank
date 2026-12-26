# Mockstra Bank — System Architecture & Output 1 Specification

**Brand:** Mockstra Bank — Your Digital Banking Experience  
**Founder & Administered by:** Karthikeyashivaputtha  
**Mode:** Digital Banking Simulation (fictional account numbers, Mock IFSC codes, mock card numbers, and internal ledger transfers only — no RBI, NEFT, RTGS, IMPS, Visa, or Mastercard connectivity)

> Note: The workspace directory is named `MOCKSTAR_BANK`, while the application brand, code identifiers, UI copy, and documentation strictly use **Mockstra Bank**.

---

## 1. Technology Stack (Locked)

| Layer | Technology |
|---|---|
| Frontend | React 18/19 + TypeScript + Tailwind CSS + React Router + Lucide React + Recharts + React Hook Form + Zod |
| Backend | Python 3.14 + Flask + Flask Blueprints (REST API) + SQLAlchemy 2.x + Pydantic v2 |
| Database | **SQLite 3.50.4 ONLY** (`WAL` mode, `foreign_keys=ON`, `busy_timeout=10000`, `BLOB` media storage, `FTS5` RAG search) |
| Email | **Brevo SMTP ONLY** (`smtp-relay.brevo.com`, port `587`, `STARTTLS`, Python `smtplib` + `email.message.EmailMessage`) |
| Security | Argon2id (preferred; bcrypt fallback only if C-wheel unavailable on Python 3.14), salted hashed 4-digit card PINs, salted hashed 6-digit OTPs, salted hashed recovery answers, server-side revocable sessions (`HttpOnly`, `SameSite=Lax`, `Secure` in HTTPS), CSRF double-submit token, persistent SQLite rate limiting |
| AI / RAG | Configurable LLM provider via backend env vars + SQLite FTS5 + Python cosine-similarity vector search over `ai_document_chunks.embedding_json` + PDF text extraction + OCR hook + STT/TTS integration hooks + optional web-search integration |

No PostgreSQL, MySQL, MongoDB, Firebase, Supabase, Redis, or external vector database is used.

---

## 2. Exact Project Folder Tree

```text
MOCKSTAR_BANK/
├── frontend/
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts
│   ├── postcss.config.js
│   ├── tailwind.config.js
│   └── src/
│       ├── main.tsx
│       ├── App.tsx
│       ├── assets/
│       │   └── (derived vector icons & brand marks)
│       ├── styles/
│       │   ├── index.css
│       │   └── theme.ts
│       ├── types/                    # [Output 1]
│       │   ├── index.ts
│       │   ├── common.ts
│       │   ├── auth.ts
│       │   ├── customer.ts
│       │   ├── account.ts
│       │   ├── card.ts
│       │   ├── transaction.ts
│       │   ├── analytics.ts
│       │   ├── notification.ts
│       │   └── ai.ts
│       ├── utils/
│       │   ├── currency.ts           # Paise ↔ INR formatting + Indian words engine
│       │   ├── validation.ts         # Zod schemas
│       │   ├── files.ts              # Safe preview, MIME & size checks
│       │   └── dates.ts              # DD/MM/YYYY helpers & age calculation
│       ├── services/
│       │   ├── apiClient.ts          # Fetch wrapper w/ credentials, CSRF, idempotency
│       │   ├── authService.ts
│       │   ├── emailService.ts
│       │   ├── customerService.ts
│       │   ├── dashboardService.ts
│       │   ├── transactionService.ts
│       │   ├── atmService.ts
│       │   ├── cardService.ts
│       │   ├── analyticsService.ts
│       │   ├── notificationService.ts
│       │   └── aiService.ts
│       ├── context/
│       │   ├── AuthContext.tsx
│       │   ├── RegistrationContext.tsx  # Shared state across Create / Review / Modify
│       │   ├── CardApplicationContext.tsx # Shared state across Apply / Review / Modify
│       │   ├── NotificationContext.tsx
│       │   └── ToastContext.tsx
│       ├── hooks/
│       │   ├── useDebounce.ts
│       │   ├── useIdempotencyKey.ts
│       │   └── useVoiceIO.ts
│       ├── components/
│       │   ├── brand/
│       │   │   ├── MockstraLogo.tsx
│       │   │   ├── BankIcon.tsx
│       │   │   ├── FounderCredit.tsx
│       │   │   └── CircleArrowButton.tsx
│       │   ├── ui/
│       │   │   ├── Button.tsx
│       │   │   ├── Card.tsx
│       │   │   ├── Input.tsx
│       │   │   ├── PinBoxes.tsx
│       │   │   ├── AccountNumberBoxes.tsx  # Exactly 16 boxes
│       │   │   ├── Badge.tsx
│       │   │   ├── Modal.tsx
│       │   │   ├── Skeleton.tsx
│       │   │   ├── EmptyState.tsx
│       │   │   ├── AlertBanner.tsx
│       │   │   └── PasswordStrengthBar.tsx
│       │   ├── banking/
│       │   │   ├── DenominationTable.tsx   # Shared engine (Deposit/Withdraw/ATM/Transfer)
│       │   │   ├── SignaturePad.tsx        # Type / Draw / Upload
│       │   │   ├── PhotoPdfUploader.tsx    # Upload Image vs Upload PDF chooser
│       │   │   ├── CardPreview.tsx
│       │   │   ├── ReceiptModal.tsx
│       │   │   └── StatusChip.tsx
│       │   └── navigation/
│       │       ├── Sidebar.tsx
│       │       ├── TopHeader.tsx
│       │       ├── NotificationBell.tsx
│       │       └── ProfileDropdown.tsx
│       ├── layouts/
│       │   ├── EntryLayout.tsx       # Welcome, Experience, Entry, Auth
│       │   └── BankingLayout.tsx     # Authenticated Sidebar + TopHeader shell
│       ├── routes/
│       │   ├── AppRouter.tsx
│       │   └── ProtectedRoute.tsx
│       └── pages/
│           ├── Welcome/WelcomePage.tsx
│           ├── Experience/ExperiencePage.tsx
│           ├── Auth/
│           │   ├── BankEntryPage.tsx
│           │   ├── SignInPage.tsx
│           │   └── ForgotPasswordPage.tsx
│           ├── Registration/
│           │   ├── CreateAccountPage.tsx
│           │   └── RegistrationReviewPage.tsx
│           ├── Dashboard/DashboardPage.tsx
│           ├── Profile/ProfilePage.tsx
│           ├── Deposit/DepositPage.tsx
│           ├── Withdrawal/WithdrawalPage.tsx
│           ├── ATM/AtmPage.tsx
│           ├── Cards/
│           │   ├── CardsManagementPage.tsx
│           │   ├── CardApplicationPage.tsx
│           │   └── CardRecoveryModal.tsx
│           ├── Transfer/MoneyTransferPage.tsx
│           ├── Analytics/AnalyticsPage.tsx
│           ├── History/TransactionHistoryPage.tsx
│           ├── Notifications/NotificationsPage.tsx
│           └── AI/AiAssistantPage.tsx
│
├── backend/
│   ├── run.py
│   ├── requirements.txt
│   ├── .env.example
│   ├── instance/                     # Runtime SQLite DB (gitignored)
│   │   └── mockstra_bank.db
│   ├── migrations/
│   │   └── README.md
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_schema_constraints.py
│   │   ├── test_identifiers.py
│   │   ├── test_auth_otp.py
│   │   ├── test_transactions.py
│   │   ├── test_atm_cards.py
│   │   ├── test_analytics_notifications.py
│   │   └── test_ai_rag.py
│   └── app/
│       ├── __init__.py               # Flask app factory
│       ├── config.py
│       ├── extensions.py
│       ├── database/
│       │   └── schema.sql            # [Output 1] Complete SQLite DDL
│       ├── models/                   # [Output 1] SQLAlchemy 2.x ORM models
│       │   ├── __init__.py
│       │   ├── base.py
│       │   ├── customer.py
│       │   ├── account.py
│       │   ├── card.py
│       │   ├── transaction.py
│       │   ├── system.py
│       │   └── ai.py
│       ├── schemas/                  # Pydantic v2 request/response validators
│       │   ├── auth_schema.py
│       │   ├── email_schema.py
│       │   ├── customer_schema.py
│       │   ├── card_schema.py
│       │   ├── transaction_schema.py
│       │   ├── analytics_schema.py
│       │   └── ai_schema.py
│       ├── security/
│       │   ├── hashing.py            # Argon2id / bcrypt / SHA-256 token digests
│       │   ├── sessions.py           # Revocable DB sessions + CSRF tokens
│       │   ├── rate_limit.py         # SQLite-backed rate limits & lockouts
│       │   ├── file_validation.py    # Magic-byte sniffing & size caps
│       │   └── decorators.py         # require_auth, require_active_account
│       ├── services/
│       │   ├── identifier_service.py # Atomic 16-digit Acct# + MOCK0000001 generator
│       │   ├── email_service.py      # Brevo SMTP STARTTLS port 587
│       │   ├── otp_service.py
│       │   ├── auth_service.py
│       │   ├── customer_service.py
│       │   ├── account_service.py
│       │   ├── denomination_service.py
│       │   ├── transaction_service.py # Atomic ledger + idempotency
│       │   ├── atm_service.py
│       │   ├── card_service.py
│       │   ├── receipt_service.py    # PDF receipt generator (no PIN/full card#)
│       │   ├── analytics_service.py
│       │   ├── notification_service.py
│       │   ├── audit_service.py
│       │   ├── rag_service.py        # Extract + OCR + chunk + embed + FTS5/cosine
│       │   ├── llm_service.py        # Configurable LLM + optional web search
│       │   └── voice_service.py      # STT / TTS backend hooks
│       ├── routes/                   # Flask Blueprints
│       │   ├── auth_routes.py
│       │   ├── email_routes.py
│       │   ├── customer_routes.py
│       │   ├── dashboard_routes.py
│       │   ├── deposit_routes.py
│       │   ├── withdrawal_routes.py
│       │   ├── atm_routes.py
│       │   ├── card_routes.py
│       │   ├── transfer_routes.py
│       │   ├── analytics_routes.py
│       │   ├── notification_routes.py
│       │   ├── transaction_routes.py
│       │   └── ai_routes.py
│       ├── utils/
│       │   ├── indian_words.py       # Paise/Rupees to Indian English words
│       │   ├── sqlite_tx.py          # BEGIN IMMEDIATE retry helper
│       │   └── errors.py             # Unified JSON error envelope
│       └── seeds/
│           └── dev_seed.py           # Strictly development-only, gated by env flag
│
├── docs/
│   ├── architecture.md               # [Output 1]
│   ├── database-schema.md            # [Output 1]
│   ├── api-documentation.md
│   ├── smtp-setup.md
│   └── testing-report.md
└── README.md
```

---

## 3. Unique Bank Account Number & Mock IFSC Specifications (Mandatory)

### 3.1 16-Digit Account Number Generator

| Property | Specification |
|---|---|
| Total Length | **Exactly 16 numeric digits** |
| Approved Prefix | `482916375028` (12 digits, configurable via `ACCOUNT_NUMBER_PREFIX`, never auto-changed) |
| Unique Suffix | 4-digit zero-padded sequential integer (`0001` through `9999`) |
| First Account | `4829163750280001` |
| Second Account | `4829163750280002` |
| Capacity | 9,999 accounts per prefix. At exhaustion (`last_value == 9999`), mark `is_exhausted = 1` and halt new issuance with HTTP `503` (`ACCOUNT_SEQUENCE_EXHAUSTED`). **Never wrap around or reuse.** |
| Generation Site | Flask backend ONLY, inside `BEGIN IMMEDIATE` SQLite transaction |
| Uniqueness | `PRIMARY KEY` on sequence prefix + `UNIQUE` constraint + regex `CHECK` on `customer_accounts.account_number` |
| Prohibited Sources | Never derived from phone number, timestamp, random JS, or frontend state |

Atomic allocation statement (SQLite ≥ 3.35; verified on 3.50.4):

```sql
UPDATE account_number_sequences
SET last_value = last_value + 1,
    is_exhausted = CASE WHEN last_value + 1 >= max_value THEN 1 ELSE 0 END,
    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
WHERE prefix = :prefix
  AND is_active = 1
  AND is_exhausted = 0
  AND last_value < max_value
RETURNING last_value;
-- Format: f"{prefix}{last_value:04d}"
```

### 3.2 Mockstra IFSC-Style Routing Code Generator

| Property | Specification |
|---|---|
| Total Length | **Exactly 11 uppercase characters** |
| Prefix | `MOCK` (4 chars, configurable via `MOCK_IFSC_PREFIX`) |
| Separator Digit | Literal `0` (1 char, matching RBI-style 5th character zero convention) |
| Unique Suffix | 6-digit zero-padded sequential integer (`000001` through `999999`) |
| First Code | `MOCK0000001` |
| Second Code | `MOCK0000002` |
| Capacity | 999,999 codes per prefix; halts cleanly on exhaustion (`IFSC_SEQUENCE_EXHAUSTED`) |
| Generation Site | Flask backend ONLY, inside the **same** `BEGIN IMMEDIATE` transaction as account number allocation and customer creation |
| Uniqueness | `UNIQUE` constraint + `CHECK` on `customer_accounts.mock_ifsc_code` |
| UI Labeling | Label `IFSC Code` with subtle context badge `"Mockstra Simulation"` (never implies real RBI IFSC) |

Atomic allocation statement:

```sql
UPDATE mock_ifsc_sequences
SET last_value = last_value + 1,
    is_exhausted = CASE WHEN last_value + 1 >= max_value THEN 1 ELSE 0 END,
    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
WHERE prefix = :prefix
  AND is_active = 1
  AND is_exhausted = 0
  AND last_value < max_value
RETURNING last_value;
-- Format: f"{prefix}0{last_value:06d}"
```

### 3.3 Simulated Card Numbers

- Prefix uses private/unassigned `9000` BIN range (`9000` + 12 digits = 16 digits) so no generated mock number collides with Visa (`4...`) or Mastercard (`51–55`, `2221–2720`).
- Only `masked_number` (`9000 •••• •••• 1234`), `card_last4`, and `card_number_hash` are persisted in `cards` — avoiding exposure of full PANs.

---

## 4. Reference PDF Alignment (All 18 Pages) & Discrepancy Log

| PDF Page | Interface | Route | Notes |
|---|---|---|---|
| 1 | Mockstra Welcome | `/` | Gradient logo, Founder credit, circular `→` button |
| 2 | Choose Your Experience | `/experience` | `Mockstra hub` pill, `Mockstra Bank` card |
| 3 | Mockstra Bank Entry | `/bank` | `Create Account` gradient pill, `Sign In` outlined pill |
| 4 | Create Account | `/register` | Steps 1–6 + Photo/PDF modal + optional Mobile + Recovery Qs |
| 5 | Review Registration Details | `/register/review` | Exact entered data, photo/PDF, signature, verified badge, no plaintext password |
| 6 | Modify Registration Details | `/register/modify` | Prefilled shared state; email change invalidates OTP verification |
| 7 | Sign In | `/sign-in` | **Discrepancy resolved:** PDF p.7 shows graduation cap icon; UI uses Mockstra Bank building icon |
| 8 | Forgot Password | `/forgot-password` | Brevo SMTP OTP primary + 3 recovery questions fallback on daily OTP limit; spelling normalized to `Forgot Password` |
| 9 | Customer Dashboard | `/dashboard` | Exact header, sidebar (+ `Transaction Analytics`), Bank Account card, ATM Cards card, 5 KPI cards + detailed sub-breakdowns |
| 10 | Cash Deposit | `/deposit` | Shared `DenominationTable`, **16** digit boxes, Auto/Manual, watermark |
| 11 | Cash Withdrawal | `/withdraw` | Exact twin of Deposit with balance/limit enforcement & **16** digit boxes |
| 12 | ATM Interface | `/atm` | Active/Deactive counts, Card Select, 4 masked PIN boxes, 3-strike lock per card only, Deposit/Withdraw/Balance Enquiry, PDF receipt |
| 13 | Cards Management | `/cards` | Activated/Deactivated dropdowns, 4 categories (Debit, Credit, Shopping, Prepaid), live card preview, daily limit slider |
| 14 | Card Application | `/cards/apply/:category` | **Discrepancy resolved:** PDF p.14 says "14-digit" and shows OTP button; spec enforces **16-digit** and skips redundant OTP (shows Verified badge) |
| 15 | Card Review Details | `/cards/review` | Exact entered data + masked PIN status (never shows real PIN) |
| 16 | Card Modify Details | `/cards/modify` | Prefilled shared state updating Review immediately |
| 17 | Money Transfer | `/transfer` | Sender auto-filled, Recipient backend-verified, shared `DenominationTable`, atomic debit+credit w/ idempotency |
| 18 | AI Assistant | `/ai` | Chat History left, online indicator, New Chat, Voice Assistant, Image/PDF uploads, Source References, Audio Response player |

---

## 5. Sub-Domain Data Model Summaries

### 5.1 Authentication & Security Data Model
- `customers` holds identity, role (`customer`, `admin`, `operator`), normalized unique email, Argon2id/bcrypt `password_hash`, and `email_verified`.
- `auth_sessions` stores SHA-256 digests of opaque session tokens and CSRF tokens so password resets and logouts revoke sessions server-side immediately.
- `email_verification_otps` stores salted hash of 6-digit `secrets` OTP, 5-minute `expires_at`, 60-second `resend_available_at`, single-use `status`, `attempts`, and Brevo SMTP delivery status (`smtp_accepted` ≠ inbox delivery guaranteed).
- `customer_recovery_questions` stores the 3 mandatory questions with normalized, salted answer hashes and per-question lockout metadata.
- `security_rate_limits` enforces persistent SQLite-backed throttling across restarts without Redis.

### 5.2 Transaction & Ledger Data Model
- Currency is **integer paise everywhere** (`₹100.50 = 10050`). Floating-point types are forbidden for financial math.
- `transactions` is append-only (enforced by SQLite `BEFORE DELETE` and `BEFORE UPDATE` immutability triggers). Corrections use `adjustment` or `reversal` entries referencing `reversal_of_transaction_id`.
- `transaction_denominations` enforces `line_total_paise = denomination_paise * note_count` at the database level across `₹2000`, `₹500`, `₹200`, `₹100`, `₹50`, `₹20`, `₹10`, `₹5`, and optional `₹1`.
- `transaction_idempotency` prevents duplicate debits/credits per `(customer_id, endpoint, idempotency_key)`.
- Money transfers write **two linked rows** (`transfer_sent` debit + `transfer_received` credit) sharing one `transfer_pair_id` inside one `BEGIN IMMEDIATE` transaction.
- `customer_balance_enquiries` records ATM balance enquiries for audit without mutating `transactions`.

### 5.3 Card Data Model
- `cards` supports `debit`, `credit`, `shopping`, and `prepaid` cards; initial counts are `0`.
- `pin_hash` stores salted hash of the 4-digit PIN. `consecutive_pin_failures` increments on wrong ATM PIN and sets `status = 'blocked_pin'` at `3`, leaving unrelated cards and the bank account untouched.
- `card_security_attempts` keeps full audit trail of PIN verifications, blocks, resets, and reactivations.
- `card_application_records` logs application lifecycle (`draft` → `reviewed` → `approved` / `rejected`) without storing plaintext PINs.

### 5.4 AI & RAG Data Model
- `ai_conversations` and `ai_messages` persist chat history, attachment metadata, source references, model metadata, and optional synthesized audio BLOBs.
- `ai_documents` stores uploaded PDFs/images and global Mockstra knowledge-base documents (`customer_id IS NULL`) as SQLite BLOBs with `extracted_text` and ingestion status.
- `ai_document_chunks` holds chunked text with page numbers and optional `embedding_json` for Python-side cosine similarity.
- `ai_document_chunks_fts` (SQLite FTS5 external-content virtual table) stays synchronized via `AFTER INSERT / UPDATE / DELETE` triggers for fast hybrid lexical + vector retrieval.
- Tenant isolation rule: queries always filter `(customer_id = :current_customer_id OR customer_id IS NULL)`.

---

## 6. Environment Configuration Contract (No Secrets Committed)

```env
# Flask / Security
FLASK_ENV=development
SECRET_KEY=replace-with-strong-random-secret
SESSION_COOKIE_SECURE=false
CORS_ALLOWED_ORIGINS=http://localhost:5173
MAX_UPLOAD_BYTES=10485760

# SQLite
SQLITE_DB_PATH=instance/mockstra_bank.db
SQLITE_BUSY_TIMEOUT_MS=10000

# Identifiers (Locked approved prefixes)
ACCOUNT_NUMBER_PREFIX=482916375028
MOCK_IFSC_PREFIX=MOCK

# Brevo SMTP ONLY (port 587 STARTTLS)
SMTP_HOST=smtp-relay.brevo.com
SMTP_PORT=587
SMTP_USERNAME=YOUR_BREVO_SMTP_LOGIN
SMTP_PASSWORD=YOUR_BREVO_SMTP_KEY
SMTP_SENDER_EMAIL=YOUR_VERIFIED_SENDER
SMTP_SENDER_NAME=Mockstra Bank
SMTP_USE_TLS=true

# OTP Controls
OTP_LENGTH=6
OTP_EXPIRY_MINUTES=5
OTP_RESEND_COOLDOWN=60
OTP_MAX_ATTEMPTS=5
OTP_DAILY_LIMIT_PER_EMAIL=5

# AI / LLM / Optional Web Search
LLM_PROVIDER=unconfigured
LLM_API_KEY=
LLM_MODEL=
EMBEDDING_MODEL=
OCR_PROVIDER=local
VOICE_STT_PROVIDER=
VOICE_TTS_PROVIDER=
WEB_SEARCH_PROVIDER=
WEB_SEARCH_API_KEY=

# Development Seed Gate (never enable in production)
ALLOW_DEV_SEED=false
```
