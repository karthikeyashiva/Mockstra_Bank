# Mockstra Bank — Production HTTPS, SSL/TLS & Security Headers Evidence

**SPEC Coverage:** SPEC-52 (HTTPS, TLS/SSL Termination, Cookies, CSP/HSTS Headers, Zero Mixed Content)  
**Overall Project Status:** `PASS`  
**External Cutover Status:** `READY FOR EXTERNAL CONFIGURATION` (Public CA / Let's Encrypt certificate requires public domain & ports 80/443 ingress on target host)

---

## 1. Verified HTTPS & Security Header Controls in Codebase

1. **`backend/app/__init__.py`:**
   - Wraps `wsgi_app` in `werkzeug.middleware.proxy_fix.ProxyFix` only when `TRUST_PROXY_HEADERS=true` (respecting `PROXY_FIX_X_FOR=1`, `PROXY_FIX_X_PROTO=1`, `PROXY_FIX_X_HOST=1`, `PROXY_FIX_X_PREFIX=0`).
   - Emits security headers across responses:
     - `X-Content-Type-Options: nosniff`
     - `X-Frame-Options: DENY`
     - `Referrer-Policy: no-referrer`
     - `Permissions-Policy: camera=(), geolocation=()`
     - `X-Permitted-Cross-Domain-Policies: none`
     - `Cache-Control: no-store` & `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'` on `/api/*` JSON responses
     - `Strict-Transport-Security: max-age=31536000; includeSubDomains` automatically when `FLASK_ENV=production` and `request.is_secure` (direct TLS or trusted `X-Forwarded-Proto: https`).
2. **Cookies & Error Envelopes (`backend/app/config.py`, `backend/app/security/sessions.py`, `backend/app/utils/errors.py`):**
   - `SESSION_COOKIE_SECURE` defaults `True` when `FLASK_ENV=production` alongside `SESSION_COOKIE_HTTPONLY=True` and `SESSION_COOKIE_SAMESITE='Lax'`.
   - Production 404/500 JSON error handlers omit stack traces and secrets.
   - `CORS_ALLOWED_ORIGINS` fails closed (empty allowlist in production unless explicitly configured).
3. **Reverse Proxy Templates (`deploy/Caddyfile.example`, `deploy/nginx.mockstra.conf.example`):**
   - Caddy provides automated ACME / Let's Encrypt TLS certificate issuance and HTTPS-only serving.
   - Nginx configures `listen 80 -> 301 https://$host$request_uri`, `TLSv1.2 TLSv1.3`, HSTS, CSP, `client_max_body_size 12m`, and forwarding headers to `127.0.0.1:5000`.
4. **Static Bundle & Mixed Content Check:**
   - `frontend/dist/` has no hardcoded `http://` backend URLs or exposed credentials (verified by secret scan and relative `/api/*` routing in `apiClient.ts`).

---

## 2. Automated HTTPS/TLS Test Results (`backend/tests/test_production_config_and_wsgi.py`)

- `test_production_cookie_flags_default_secure_and_login_set_cookie` — **PASSED** (`SESSION_COOKIE_SECURE=True`, `HttpOnly`, `SameSite=Lax`)
- `test_production_error_envelopes_omit_stack_traces_and_secrets_on_404_and_500` — **PASSED**
- `test_proxy_fix_opt_in_disabled_by_default_and_works_behind_waitress` — **PASSED** (`X-Forwarded-Proto: https` over Waitress triggers `request.is_secure` + HSTS header)
- `test_production_security_headers_csp_permissions_and_hsts` — **PASSED**
- `test_verify_production_https_verifier_script` — **PASSED** (verifies DNS `ipv4`/`ipv6`, `TLSv1.3` handshake/SNI/expiry check, `HTTP 80 -> 301 HTTPS`, all security headers, `apiNoStoreCache`, `/api/health` SQLite `ok`, `mixedContentCount == 0`).

---

## 3. Live Certificate & External Cutover Requirement (`READY FOR EXTERNAL CONFIGURATION`)

Because public hosting, DNS pointing to a public IPv4/IPv6, and inbound ports `80`/`443` do not exist on this local Windows development machine, no public CA TLS certificate is stored or forged in the repository (non-dependency `.pem`/`.crt`/`.key` repository certs = `0`).

Once the reverse proxy (Caddy/Nginx) and domain DNS are active:
```powershell
python deploy/verify_production_https.py https://<YOUR_PRODUCTION_DOMAIN>
```
Exit code `0` and JSON `"ok": true` confirm live CA-signed TLS, HTTP->HTTPS redirection, HSTS, security headers, zero mixed content, and healthy `/api/health`.
