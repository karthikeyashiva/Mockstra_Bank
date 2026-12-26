# Mockstra Bank — Your Digital Banking Experience

**Founder & Administered by:** Karthikeyashivaputtha  
**Repository Workspace:** `MOCKSTAR_BANK` (Application Brand: **Mockstra Bank**)

> **Simulation Disclaimer:** Mockstra Bank is a digital banking simulation platform for software engineering and educational use. Generated 16-digit account numbers (`482916375028xxxx`), Mockstra IFSC codes (`MOCKxxxxxxx`), simulated card numbers (`9000`-series), and internal ledger transfers are fictional and have no connection to real banks, RBI, NEFT, RTGS, IMPS, Visa, or Mastercard networks.

---

## Key Capabilities

- **Dual-Database SQLite Architecture (`WAL` + `PRAGMA foreign_keys = ON`):**
  - **Database 1 (Customer Banking):** Accounts, double-entry-style transfers, cash deposits/withdrawals, ATM simulator, debit/credit/shopping/prepaid cards, PIN security, receipts/statements, notifications, KYC BLOB documents, support requests, and AI/RAG tables (`schema.sql`).
  - **Database 2 (Owner & Admin Security):** Physically separate SQLite file storing singleton encrypted `owner_identity` (AES-256-GCM + HKDF + HMAC-SHA256), Argon2id-hashed bootstrap secret & recovery answers, Admin OTPs, verification sessions, and immutable Owner audit logs (`admin_schema.sql`).
- **Complete Digital Banking Flows:**
  - Customer registration with photo, KYC PDF, drawn/typed signature, 3 recovery questions, and Brevo STARTTLS email OTP verification (`5/hour`, `10/day` quotas).
  - Real-time denomination-based Cash Deposit & Cash Withdrawal, internal Money Transfer with recipient verification and `Idempotency-Key` protection, and PDF receipt/statement generation via ReportLab.
  - ATM Simulator with 3-wrong-PIN card lock (`blocked_pin`), balance enquiry, limits, and self-service card recovery via Email OTP or recovery questions.
  - Protected Owner Activation & Eight-Module Admin Portal (`/admin/*`) isolated from normal customer accounts.
- **Multimodal AI Assistant & Intent-Aware RAG:**
  - Supports configurable LLM backends (Gemini, OpenAI, Groq, Anthropic, Ollama, OpenAI-compatible, Azure/Microsoft, Perplexity), SQLite `FTS5` + semantic embeddings, Tesseract/PaddleOCR PDF/image extraction, video analysis (`Range` streaming), STT/TTS voice hooks, optional live web search (Tavily/Serper), and bilingual English + Telugu responses with authoritative `Asia/Kolkata` runtime time.
  - **Context Isolation & Live Balance Validation:** Intent classification across 6 document categories (`BANKING_BLUEPRINT`, `BANKING_POLICY`, `PERSONAL_DOCUMENT`, `RESUME`, `CERTIFICATE`, `GENERAL_REFERENCE`) keeps personal files, prior conversation history, and stale web results isolated across topics. Live balance queries read strictly from the authenticated customer's DB1 account record (`live_account_record` source indicator) with cross-customer denial and anti-fabrication guards.

---

## Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 18, TypeScript, Vite 6, Tailwind CSS, React Router v6, React Hook Form, Zod, Lucide React, Recharts |
| **Backend** | Python 3.14+, Flask 3, SQLAlchemy 2.0, Pydantic v2, Argon2id (`argon2-cffi`), `cryptography`, ReportLab, `pypdf`, `pytesseract`, Pillow, Waitress WSGI |
| **Database** | **SQLite ONLY** (two physically isolated SQLite files per environment; zero PostgreSQL/MySQL/MongoDB/Redis dependencies) |
| **Email** | **Brevo SMTP** (`smtp-relay.brevo.com:587`, STARTTLS) |

---

## Project Structure

```text
MOCKSTAR_BANK/
├── backend/
│   ├── app/
│   │   ├── database/        # schema.sql (DB1) & admin_schema.sql (DB2)
│   │   ├── models/          # SQLAlchemy ORM models
│   │   ├── routes/          # 14 REST API blueprints (/api/*)
│   │   ├── schemas/         # Pydantic v2 validation schemas
│   │   ├── security/        # Sessions, CSRF, rate limits, Argon2id, file validation
│   │   ├── services/        # Auth, OTP, ledger/transfer, ATM, cards, Owner/Admin, RAG & LLM
│   │   └── utils/           # Error envelopes, dev seed helpers, SQLite tx & INR formatting
│   ├── scripts/             # setup_owner.py, sqlite_backup.py, rotate_owner_encryption_key.py, OCR/voice workers
│   ├── tests/               # Pytest backend, security, RAG/AI & Playwright E2E suites
│   ├── .env.example         # Local environment template (secrets excluded from Git)
│   ├── .env.production.example
│   ├── requirements.txt
│   ├── run.py               # Development server & CLI (--init-db, --setup-owner)
│   └── wsgi.py              # Waitress production WSGI entrypoint
├── frontend/
│   ├── src/
│   │   ├── components/      # Brand, UI controls, banking widgets, navigation
│   │   ├── context/         # Auth, Registration, CardApplication, Notification, Toast providers
│   │   ├── hooks/           # useDebounce, useIdempotencyKey, useVoiceIO
│   │   ├── layouts/         # EntryLayout & BankingLayout
│   │   ├── pages/           # All application & Admin screens
│   │   ├── routes/          # AppRouter & ProtectedRoute
│   │   ├── services/        # Typed API clients
│   │   ├── types/           # TypeScript DTO definitions
│   │   └── __tests__/       # Vitest + Testing Library + axe-core accessibility suites
│   └── package.json
├── deploy/                  # Waitress, Nginx, Caddy & systemd deployment templates
└── docs/                    # Blueprint, system architecture, deployment & verification reports
```

---

## Implemented Routes & API Blueprints

- **Frontend Screens (`frontend/src/routes/AppRouter.tsx`):**
  - Public/Onboarding: `/`, `/experience`, `/bank`, `/register`, `/register/review`, `/register/modify`, `/sign-in`, `/forgot-password`
  - Banking & Account: `/dashboard`, `/deposit`, `/withdraw`, `/atm`, `/cards`, `/cards/apply/:category`, `/cards/review`, `/cards/modify`, `/transfer`, `/analytics`, `/transactions`, `/profile`, `/notifications`, `/ai`
  - Owner Portal: `/admin/*`
- **Backend REST Blueprints (`backend/app/routes/`):**
  - `/api/auth`, `/api/email`, `/api/customer`, `/api/dashboard`, `/api/deposit`, `/api/withdraw`, `/api/atm`, `/api/cards`, `/api/transfer`, `/api/transactions`, `/api/analytics`, `/api/notifications`, `/api/ai`, `/api/admin`

---

## Local Setup & Running

### 1. Backend Setup

1. Create `backend/.env` from `backend/.env.example`:
   ```powershell
   cd backend
   Copy-Item .env.example .env
   ```
2. Edit `backend/.env` and set your local values (never commit `backend/.env`):
   - `SECRET_KEY` and `OWNER_ENCRYPTION_KEY` (strong random secrets)
   - Absolute paths for `SQLITE_CUSTOMER_DB_PATH` and `SQLITE_ADMIN_DB_PATH`
   - Brevo SMTP credentials (`SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_SENDER_EMAIL`)
   - Optional AI/OCR/Voice/Web Search keys (`LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`, `EMBEDDING_PROVIDER`, `WEB_SEARCH_PROVIDER`, etc.)
3. Install dependencies and initialize databases:
   ```powershell
   py -3.14 -m pip install -r requirements.txt
   py -3.14 run.py --init-db
   ```
4. *(Optional, for Owner Portal activation)* Provision encrypted Owner identity in DB2:
   ```powershell
   py -3.14 run.py --setup-owner
   ```
5. Start the Flask API (`http://127.0.0.1:5000`):
   ```powershell
   py -3.14 run.py
   ```

### 2. Frontend Setup

```powershell
cd frontend
npm install
npm run dev
```
Open the Vite dev server at `http://localhost:5173`.

---

## Running Tests & Verification

- **Backend (isolated temporary SQLite DBs; external live APIs skipped unless opt-in env flags are enabled):**
  ```powershell
  cd backend
  py -3.14 -m pytest tests -v
  ```
- **Frontend (TypeScript typecheck, Vitest + axe-core tests, and production bundle):**
  ```powershell
  cd frontend
  npx tsc --noEmit
  npm test
  npm run build
  ```

---

## Further Documentation

- [System Architecture](docs/architecture.md)
- [Database Schema](docs/database-schema.md)
- [Deployment Guide](docs/DEPLOYMENT.md)
- [Integrations Setup](docs/INTEGRATIONS_SETUP.md)
- [Complete Application Blueprint](docs/MOCKSTRA_BANK_COMPLETE_BLUEPRINT.md)
