# Mockstra Bank — Local & Production Deployment Guide

> **Disclaimer:** Mockstra Bank is a digital banking simulation platform (Founder & Administered by **Karthikeyashivaputtha**). Account numbers (`4829163750280001+`), Mockstra IFSC codes (`MOCK0000001+`), and cards (`9000`-series) are fictional educational simulation identifiers only.

---

## 1. Architecture Summary
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, React Router, Lucide React, Recharts, Zod.
- **Backend:** Python 3.14+, Flask REST API, SQLAlchemy 2.x, Pydantic v2, Argon2id (`argon2-cffi`), AES-256-GCM + HKDF + HMAC-SHA256 (`cryptography`), ReportLab (`receipt PDFs`), Waitress WSGI (`waitress-serve`).
- **Databases (SQLite ONLY — 2 Physically Separate Files):**
  - **Database 1 (`Customer Banking`):** [schema.sql](../backend/app/database/schema.sql) (`SQLITE_CUSTOMER_DB_PATH` / legacy alias `SQLITE_DB_PATH`) — customers, accounts, ledger transactions, cards, customer OTPs, BLOB documents/signatures, notifications, `support_requests`, AI chat & `FTS5` RAG search.
  - **Database 2 (`Owner & Admin Security`):** [admin_schema.sql](../backend/app/database/admin_schema.sql) (`SQLITE_ADMIN_DB_PATH`) — singleton `owner_identity` (AES-256-GCM encrypted PII + HMAC verifiers + Argon2id bootstrap secret), `owner_recovery_questions`, `admin_otp_records`, `admin_rate_limits`, `owner_verification_attempts`, `owner_verification_sessions`, and `owner_audit_logs`.
  - Both enforce `PRAGMA foreign_keys = ON`, `WAL` mode, `BEGIN IMMEDIATE` write transactions, and independent `database_identity` UUID verification.
- **Email:** Brevo SMTP ONLY (`smtp-relay.brevo.com`, port `587`, `STARTTLS`).

---

## 2. Environment Configuration (`backend/.env`)

- **Local Development:** Copy [backend/.env.example](../backend/.env.example) to `backend/.env` (excluded from Git via [.gitignore](../.gitignore)).
- **Production Deployment:** Copy [backend/.env.production.example](../backend/.env.production.example) to `backend/.env` (or inject variables via your process manager/secrets manager; `build_config()` in [config.py](../backend/app/config.py) loads `backend/.env` with `override=False`, so process environment variables take precedence). Replace every `CHANGE_TO_...` and `<YOUR_...>` placeholder before starting the server.

1. **Security & Dual SQLite Databases (Mandatory):**
   - `FLASK_ENV=production` (or `development` locally)
   - `SECRET_KEY=<64+ char cryptographically random secret>` (**never reuse `REPLACE_WITH_*` or `CHANGE_TO_*` placeholders in production**)
   - `OWNER_ENCRYPTION_KEY=<64+ char secret outside DB for Owner PII AES-256-GCM encryption>` (**rotating this requires re-encrypting DB2 via [rotate_owner_encryption_key.py](../backend/scripts/rotate_owner_encryption_key.py)**)
   - `SESSION_COOKIE_SECURE=true` in HTTPS production (`false` for `http://127.0.0.1` local dev; defaults to `true` when `FLASK_ENV=production`). `SESSION_COOKIE_HTTPONLY=True` and `SESSION_COOKIE_SAMESITE='Lax'` are enforced in [config.py](../backend/app/config.py).
   - `CORS_ALLOWED_ORIGINS=https://<YOUR_PRODUCTION_DOMAIN>` (exact frontend origin(s), comma-separated; defaults to empty `[]` in production when unset so localhost dev origins are never implicitly trusted, and unmatched origins receive no `Access-Control-Allow-Origin` header)
   - `TRUST_PROXY_HEADERS=false` by default (prevents `X-Forwarded-*` IP/scheme spoofing on direct connections and tests). Set `TRUST_PROXY_HEADERS=true` **only** when Waitress sits behind a trusted TLS reverse proxy, and configure hop counts `PROXY_FIX_X_FOR=1`, `PROXY_FIX_X_PROTO=1`, `PROXY_FIX_X_HOST=1`, `PROXY_FIX_X_PREFIX=0` (`PROXY_FIX_X_FOR=2` if behind Cloudflare + Nginx).
   - `SQLITE_CUSTOMER_DB_PATH=/abs/path/to/mockstra_customer_banking.db` (authoritative DB1 path; legacy alias `SQLITE_DB_PATH` supported as fallback)
   - `SQLITE_ADMIN_DB_PATH=/abs/path/to/mockstra_owner_admin_security.db` (must resolve to a distinct physical file)
   - `ALLOW_AUTO_DB_INIT=false` in production (fail-closed default)
   - `ALLOW_DEV_SEED=false`

2. **`FLASK_ENV=production` Fail-Closed Guards:**
   When `FLASK_ENV=production` (and `TESTING=False`), startup in [config.py](../backend/app/config.py), [extensions.py](../backend/app/extensions.py), and [run.py](../backend/run.py) fails closed if any of the following occur:
   - `SECRET_KEY` is blank or starts with `REPLACE_WITH_` or `CHANGE_TO_` (covering `.env.example` and `.env.production.example` placeholders).
   - `OWNER_ENCRYPTION_KEY` is blank or starts with `REPLACE_WITH_` or `CHANGE_TO_`.
   - `SQLITE_CUSTOMER_DB_PATH` or `SQLITE_ADMIN_DB_PATH` is blank, `:memory:`, or a relative filesystem path (both must be explicit **absolute** paths).
   - `SQLITE_CUSTOMER_DB_PATH` and `SQLITE_ADMIN_DB_PATH` resolve to the same physical file.
   - `ALLOW_AUTO_DB_INIT` defaults to `false`: if either SQLite file is missing, `0` bytes, or uninitialized (missing sentinel tables `customers` / `owner_identity`), the app aborts boot cleanly instead of creating an empty replacement database.
   - `python run.py --seed-dev` (and `run_dev_seed()`) raises `RuntimeError` in production.

3. **Brevo SMTP Email OTP:**
   - `SMTP_HOST=smtp-relay.brevo.com`
   - `SMTP_PORT=587`
   - `SMTP_USE_TLS=true`
   - `SMTP_USERNAME=<Brevo SMTP login>`
   - `SMTP_PASSWORD=<Brevo SMTP Key, NOT REST API key>`
   - `SMTP_SENDER_EMAIL=<Brevo-verified sender email>`
   - `SMTP_SENDER_NAME=Mockstra Bank`

4. **Terminal One-Time Owner Setup (No Owner PII in `.env` or source code):**
   - Owner identity is provisioned **once per environment** directly in the terminal (`cd backend && python run.py --setup-owner`) via [setup_owner.py](../backend/scripts/setup_owner.py).
   - For usability and accurate entry, `--setup-owner` uses **visible** interactive terminal prompts (`input()`) with inline step-by-step validation across 7 inputs (Owner Full Name matching DB1 `First + Middle + Last`, `YYYY-MM-DD` DOB, Registered Email, Bootstrap Authorization Secret min 12 chars + confirmation check, Owner Principal ID `MOWN-...`, and all 3 recovery question answers), an early DB1 3-HMAC match check, and a final `SAVE / REDO / CANCEL` review screen.
   - **Privacy & Secret Safety:** Despite visible entry for usability, the Bootstrap Authorization Secret is verified in memory and **redacted from terminal status/review output**, recovery answers display only character lengths on the final review screen, Owner PII is encrypted inside Database 2 (`owner_identity`) via AES-256-GCM + HKDF + HMAC-SHA256, and secrets/answers are Argon2id-hashed before storage. Admin access **never** uses customer Account Numbers or IFSC codes.

5. **AI / LLM / RAG Embeddings / OCR / Voice / Web Search Integrations:**
   - **Chat LLM:** `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, and optional `LLM_BASE_URL` (remains `unconfigured` until set).
   - **Semantic RAG Embeddings (`EMBEDDING_PROVIDER`, `EMBEDDING_MODEL`):**
     - `EMBEDDING_PROVIDER`: optional semantic embedding backend (`openai`, `openai_compatible`, `groq`, `gemini`, `ollama`). When blank or `unconfigured`, RAG operates cleanly via SQLite `FTS5` keyword search + local deterministic hashed BoW similarity (`local-hashed-bow-128`).
     - `EMBEDDING_MODEL`: optional embedding model override (defaults when blank: `text-embedding-3-small` for `openai`/`openai_compatible`, `nomic-embed-text` for `groq`/`ollama`, `text-embedding-004` for `gemini`). Changing `EMBEDDING_PROVIDER` or `EMBEDDING_MODEL` triggers re-indexing detection during RAG sync.
   - **Document & Image OCR (`OCR_PROVIDER`, `TESSERACT_CMD`):**
     - `OCR_PROVIDER`: `local` (default; enables local OCR for scanned PDFs and image uploads via `pytesseract` + `Pillow`) or `disabled` (`off` / `none` / `unconfigured`).
     - `TESSERACT_CMD`: optional explicit path to the `tesseract` executable (e.g., `/usr/bin/tesseract` on Linux or `C:\Program Files\Tesseract-OCR\tesseract.exe` on Windows). If blank, [rag_service.py](../backend/app/services/rag_service.py) checks `PATH` (`shutil.which("tesseract")`) and standard Windows install paths.
   - **Voice & Web Search:** `VOICE_STT_PROVIDER`, `VOICE_STT_API_KEY`, `VOICE_TTS_PROVIDER`, `VOICE_TTS_API_KEY`, `WEB_SEARCH_PROVIDER`, `WEB_SEARCH_API_KEY`.

---

## 3. Secret-Safe Logging & Production Error Handling

- **Clean JSON Error Envelopes (Zero Stack Traces or Secrets):** [errors.py](../backend/app/utils/errors.py) registers global handlers (`ApiError`, Pydantic `ValidationError`, `404`, `405`, `413`, `500`) that return uniform JSON envelopes (`{"success": false, "error": {"code": ..., "message": ...}}`) without tracebacks, file paths, `SECRET_KEY`, `OWNER_ENCRYPTION_KEY`, or `SMTP_PASSWORD`.
- **Audit & AI Log Redaction:** [audit_service.py](../backend/app/services/audit_service.py) strips sensitive keys (`password`, `pin`, `otp`, `api_key`, `smtp_password`, `owner_encryption_key`, `secret_key`, `bootstrap_secret`, `answer`, `token`, `cvv`, `authorization`, etc.) as `[REDACTED]` before persisting `audit_logs.metadata_json`. [llm_service.py](../backend/app/services/llm_service.py) redacts API key patterns, Bearer/Basic tokens, and accidental OTP/PIN/password strings from stored AI messages.
- **Health Endpoint Privacy:** `GET /api/health` returns only service/database status (`{"status": "ok", "service": "Mockstra Bank API", "database": "sqlite"}`) and never exposes filesystem paths or `databaseInstanceUuid`.
- **Operational Logging Rules:** Never launch production with `python run.py --debug`, never dump `backend/.env` or environment variables to stdout/logs, and configure reverse-proxy/process logs so authorization headers and request bodies are not recorded in plaintext.

---

## 4. SQLite Persistence, Environment Isolation & Backup / Rollback SOP

- **Environment-Specific Absolute Database Paths (Never mix live & test data):**
  - **Local development:** Point `SQLITE_CUSTOMER_DB_PATH` and `SQLITE_ADMIN_DB_PATH` to distinct absolute files under `backend\instance\`.
  - **Isolated QA / automated tests:** Use isolated temporary directories or dedicated QA files (`pytest` fixtures enforce `tmp_path` isolation and never touch `backend/instance/`).
  - **Production / Hosted deployment:** Point both `SQLITE_CUSTOMER_DB_PATH` and `SQLITE_ADMIN_DB_PATH` to **absolute** paths on a single-host mounted persistent block volume with `ALLOW_AUTO_DB_INIT=false`.
- **Database Identity, WAL & Single-Host Rules:**
  - Each initialized database stores an immutable `database_identity` row (`database_instance_uuid`, `environment_name`, `schema_version`, `initialized_at`) verified on boot via `PRAGMA database_list`.
  - Keep both `.db` files and their `-wal`/`-shm` sidecars on a single-host local/block filesystem; never place WAL-mode SQLite databases on multi-host NFS/SMB network mounts.
- **Explicit First-Time Initialization & Safe Additive Migrations:**
  - First-time production initialization requires running `python run.py --init-db` explicitly on the mounted volume (followed once by `python run.py --setup-owner` in a secure terminal).
  - Startup additive schema upgrades automatically create an online pre-migration backup (`*.pre-migration-<timestamp>.db`) and verify `PRAGMA foreign_key_check` + `PRAGMA quick_check`.

### Backup, Read-Only Verification & Rollback SOP

> [!NOTE]
> `backend/scripts/sqlite_backup.py` opens SQLite connections with `sqlite3.connect(str(path))` (not `?mode=ro` URI mode). Run `sqlite_backup.py` during planned maintenance/low-write windows for backups and restores; for strictly zero-mutation inspection of idle WAL databases (without modifying `-wal`/`-shm` sidecars), inspect with SQLite read-only URI mode (`file:...?mode=ro&immutable=1` when `-wal` is 0 bytes) and SHA-256 file hashing. See [DATABASE_ARCHIVE_PLAN.md](./DATABASE_ARCHIVE_PLAN.md) for the local instance archive procedure.

1. **Pre-Deploy / Pre-Migration Backup (Both DB1 & DB2):**

```powershell
cd backend
python scripts/sqlite_backup.py verify --db instance/mockstra_bank.db
python scripts/sqlite_backup.py verify --db instance/mockstra_admin_security.db
python scripts/sqlite_backup.py backup --source instance/mockstra_bank.db --dest instance/backups/mockstra_bank.golden.db
python scripts/sqlite_backup.py backup --source instance/mockstra_admin_security.db --dest instance/backups/mockstra_admin_security.golden.db
```

2. **Two-Step Rollback Procedure (If an Upgrade or Deploy Fails):**
   - **Step A — Quiesce & Restore:** Stop the Waitress service (`waitress-serve`), then restore both golden verified snapshots via `sqlite_backup.py restore` (which automatically creates a `*.pre-restore-<UTC>.db` safety copy of the target before restoring and validates `PRAGMA integrity_check` + `PRAGMA foreign_key_check` afterward):

```powershell
cd backend
python scripts/sqlite_backup.py restore --backup instance/backups/mockstra_bank.golden.db --target instance/mockstra_bank.db
python scripts/sqlite_backup.py restore --backup instance/backups/mockstra_admin_security.golden.db --target instance/mockstra_admin_security.db
```

   - **Step B — Re-Verify & Restart:** Run `verify` on both restored DBs, restart `waitress-serve`, and confirm `GET /api/health` returns HTTP `200` (`"status": "ok"`).

---

## 5. Running Locally (Development)

```powershell
# 1. Install backend dependencies & start Flask (port 5000)
cd backend
pip install -r requirements.txt
python run.py --host 127.0.0.1 --port 5000

# Optional dev-only QA seeding when DB is empty:
# python run.py --host 127.0.0.1 --port 5000 --seed-dev

# 2. Install frontend dependencies & start Vite (port 5173)
cd ..\frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

---

## 6. Production Build, HTTPS Reverse Proxy, DNS & Waitress Serving

Production deployment templates and automation live under [deploy/](../deploy):
- [DNS_RECORDS.example.md](../deploy/DNS_RECORDS.example.md) — Required `A`, `AAAA`, `CNAME`, `CAA`, and Brevo `TXT`/`SPF`/`DKIM` records.
- [Caddyfile.example](../deploy/Caddyfile.example) and [nginx.mockstra.conf.example](../deploy/nginx.mockstra.conf.example) — TLS termination, HTTP-to-HTTPS redirect, HSTS, CSP, `/api/*` Waitress proxy, and SPA fallback routing for `frontend/dist`.
- [mockstra-backend.service.example](../deploy/mockstra-backend.service.example) — Hardened Linux `systemd` service running single-process Waitress (`wsgi.py`).
- [start_production_waitress.ps1](../deploy/start_production_waitress.ps1) — Windows preflight (`wsgi.py --check`) and single-process Waitress launcher.
- [verify_production_https.py](../deploy/verify_production_https.py) — Automated post-deploy DNS, HTTP-to-HTTPS redirect, TLS certificate validity/hostname, security headers, `/api/health`, and mixed-content verifier.

```powershell
# Build static SPA bundle (frontend/dist/)
cd frontend
npm run typecheck
npm run build
```

1. **First-Time Production Volume Initialization:**

```powershell
cd backend
python run.py --init-db
python run.py --setup-owner
```

Knowledge Base documents (`Mockstra_Bank_Policy.md` and `Mockstra_ATM_and_Cards_Guide.md`) are automatically seeded by `python run.py --init-db`.

2. **Start Single-Process Waitress WSGI Server:**
   Use a **single-process, multi-threaded** Waitress instance bound to loopback `127.0.0.1` so SQLite does not hit multi-process write lock contention:

```powershell
cd backend
waitress-serve --host=127.0.0.1 --port=5000 --threads=4 --call app:create_app
```

   - If Waitress sits behind a TLS-terminating proxy and WSGI needs `wsgi.url_scheme=https` (when `TRUST_PROXY_HEADERS=false`), add `--url-scheme=https`. Note Waitress disables client tracebacks by default (`--no-expose-tracebacks`).

3. **HTTPS Reverse Proxy Headers (Nginx / Caddy / Cloudflare):**
   Terminate TLS (`https://<YOUR_PRODUCTION_DOMAIN>`) at the reverse proxy, serve `frontend/dist/` directly for non-API routes, enforce HSTS (`Strict-Transport-Security: max-age=31536000; includeSubDomains`), set `client_max_body_size 12m;` (matching `MAX_UPLOAD_BYTES=10485760` + 1 MB overhead), and proxy `/api/*` to `http://127.0.0.1:5000` with standard forwarding headers:

```nginx
location /api/ {
    proxy_pass http://127.0.0.1:5000;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

   - Flask sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` on `/api/*`, and `Set-Cookie` (`HttpOnly; SameSite=Lax; Secure` when `SESSION_COOKIE_SECURE=true`).
   - [app/__init__.py](../backend/app/__init__.py) wraps `wsgi_app` in `werkzeug.middleware.proxy_fix.ProxyFix` **only when `TRUST_PROXY_HEADERS=true`** (default `false` so direct connections and automated tests cannot spoof `X-Forwarded-For`). Behind Nginx/Caddy (1 proxy hop), set `TRUST_PROXY_HEADERS=true` and `PROXY_FIX_X_FOR=1`, `PROXY_FIX_X_PROTO=1`, `PROXY_FIX_X_HOST=1`, **and pass `--trusted-proxy=127.0.0.1 --trusted-proxy-headers="x-forwarded-for x-forwarded-proto x-forwarded-host"` to `waitress-serve`** (Waitress clears untrusted proxy headers by default unless explicitly allowlisted).
   - For compromised secret response or `OWNER_ENCRYPTION_KEY` rotation, see [SECURITY_REMEDIATION.md](./SECURITY_REMEDIATION.md).

---

## 7. Quality Verification Commands

```powershell
cd backend; python -m pytest -v
cd frontend; npm run typecheck; npx vitest run; npm run build
```
