# Mockstra Bank — Production Domain, DNS & Hosting Evidence

**SPEC Coverage:** SPEC-52 (Production Domain, DNS, Hosting & Reverse Proxy Readiness)  
**Overall Project Status:** `PASS` (Application, CORS/Proxy/WSGI config, and DNS/Deployment specs)  
**External Cutover Status:** `READY FOR EXTERNAL CONFIGURATION` (Public domain registration & external DNS record creation occur outside the local repository)

---

## 1. Verified Code & Deployment Assets

| Asset | Purpose | Verified State |
|---|---|---|
| `deploy/DNS_RECORDS.example.md` | DNS specification (`A`, `AAAA`, `CNAME` `www`/`api`, `CAA`, Brevo `SPF`/`DKIM`/`DMARC`) & live lookup commands | Present & verified (placeholder-only, zero hardcoded domains/IPs) |
| `deploy/Caddyfile.example` | Automatic Let's Encrypt HTTPS proxy routing `/` -> `frontend/dist` and `/api/*` -> `127.0.0.1:5000` with `X-Forwarded-*` headers & security headers | Present & verified |
| `deploy/nginx.mockstra.conf.example` | HTTP -> HTTPS `301` redirect, TLSv1.2/1.3, HSTS, CSP, `client_max_body_size 12m`, `/api/` reverse proxy & SPA fallback | Present & verified |
| `deploy/mockstra-backend.service.example` | Linux systemd single-process Waitress unit (`wsgi.py --check` preflight, `ProtectSystem=strict`, `ReadWritePaths=/var/lib/mockstra-bank`) | Present & verified |
| `deploy/start_production_waitress.ps1` | Windows Waitress preflight + single-process WSGI launcher (`--host`, `--port`, `--threads`) | Present & verified |
| `deploy/verify_production_https.py` | Automated verifier for DNS `A`/`AAAA`, TLS cert validity/SNI/expiry, HTTP->HTTPS redirect, HSTS/headers, `/api/health`, mixed content | Present & tested (`test_verify_production_https_verifier_script` PASS) |
| `backend/wsgi.py` | PEP 3333 WSGI callable (`application`), `--check` preflight verifying DB1/DB2 physical separation + integrity, Waitress trusted proxy allowlist | Present & verified |
| `backend/.env.production.example` & `backend/.env.production` | Strict `FLASK_ENV=production` configuration template (no committed live secrets; `ALLOW_AUTO_DB_INIT=false`, `ALLOW_DEV_SEED=false`) | Verified (187-file secret scan = 0 hits) |
| `frontend/src/services/apiClient.ts` | Same-origin `/api/*` relative requests by default with optional `VITE_API_BASE_URL` override | Verified (0 hardcoded API URLs in `frontend/dist`) |
| `docs/DEPLOYMENT.md` | End-to-end Linux & Windows reverse proxy, SQLite path separation, and verification runbook | Present & updated |

---

## 2. Host & Tooling Audit (Local Windows Machine)

Inspected locally during coordination audit:
- `waitress-serve.exe`: **FOUND** (`Python314\Scripts\waitress-serve.exe`)
- `caddy`, `nginx`, `certbot`, `openssl`, `cloudflared`, `tailscale`, `ngrok`, `vercel`, `netlify`, `flyctl`, `railway`, `render`, `heroku`, `aws`, `az`, `gcloud`, `docker`: **`NOT_FOUND`** on local workstation
- Public DNS domain in `backend/.env.production`: `CORS_ALLOWED_ORIGINS=https://<YOUR_PRODUCTION_DOMAIN>` (unassigned external placeholder)
- `frontend/dist/index.html`: **Built & verified** (`npx vite build` -> 2095 modules, 24.14s, exit=0)

---

## 3. Automated Production Config & WSGI Test Evidence

`pytest tests/test_production_config_and_wsgi.py -v` -> **11/11 PASSED (39.87s)**, including:
- `test_production_rejects_missing_and_placeholder_secrets_and_invalid_sqlite_paths` — `PASSED`
- `test_production_init_db_security_defaults_cors_cookies_and_seed_dev_rejection` — `PASSED`
- `test_waitress_create_server_serves_health_in_production_mode` — `PASSED`
- `test_waitress_serve_cli_boots_and_serves_health_on_isolated_temp_dbs` — `PASSED`
- `test_production_cors_defaults_empty_and_sqlite_alias_precedence` — `PASSED`
- `test_proxy_fix_opt_in_disabled_by_default_and_works_behind_waitress` — `PASSED`
- `test_verify_production_https_verifier_script` — `PASSED`

---

## 4. Exact Remaining External Owner/Operator Action (`READY FOR EXTERNAL CONFIGURATION`)

1. Register/select public domain name and provision hosting VM/VPS or PaaS target.
2. Add DNS `A` / `AAAA` / `CNAME` / `CAA` (and optional Brevo `SPF` / `DKIM` / `DMARC`) records at registrar pointing to the public host IP.
3. Populate real host secrets (`SECRET_KEY`, `OWNER_ENCRYPTION_KEY`, `CORS_ALLOWED_ORIGINS=https://<YOUR_DOMAIN>`, absolute persistent DB1/DB2 paths, SMTP/AI keys) into host-local `backend/.env`, initialize empty volumes via `python run.py --init-db`, run `python deploy/start_production_waitress.ps1` (or systemd unit), and configure Caddy or Nginx per `deploy/`.
4. Verify live domain resolution & HTTPS end-to-end:
   ```powershell
   Resolve-DnsName <YOUR_PRODUCTION_DOMAIN> -Type A
   python deploy/verify_production_https.py https://<YOUR_PRODUCTION_DOMAIN>
   ```
