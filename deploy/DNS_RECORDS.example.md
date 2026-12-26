# Mockstra Bank — Production Domain & DNS Record Specification

> Replace `<YOUR_PRODUCTION_DOMAIN>`, `<YOUR_PUBLIC_IPV4>`, `<YOUR_PUBLIC_IPV6>`, and `<MANAGED_HOST_TARGET>` with your registered domain and hosting endpoint.
> **Important:** Mockstra Bank stores no hardcoded domain or DNS provider credentials in source control. Configure records in your DNS registrar (Cloudflare, Route 53, Namecheap, GoDaddy, etc.).

---

## 1. Required DNS Records

### Option A — Single-Host VPS / VM (Nginx or Caddy terminating HTTPS)

| Record Type | Host / Name | Value / Target | TTL | Purpose |
|---|---|---|---|---|
| **A** | `@` (`<YOUR_PRODUCTION_DOMAIN>`) | `<YOUR_PUBLIC_IPV4>` | `300` | Routes apex domain IPv4 traffic to reverse proxy (:80 / :443). |
| **AAAA** | `@` (if IPv6 enabled) | `<YOUR_PUBLIC_IPV6>` | `300` | Routes apex domain IPv6 traffic (omit if server lacks IPv6). |
| **CNAME** | `www` | `<YOUR_PRODUCTION_DOMAIN>` | `300` | Redirects `www` subdomain cleanly to canonical apex domain. |
| **CNAME** (optional) | `api` (only if splitting subdomains) | `<YOUR_PRODUCTION_DOMAIN>` | `300` | Recommended default is single-origin `/api/*` on `<YOUR_PRODUCTION_DOMAIN>` to keep cookies `SameSite=Lax` first-party. |
| **CAA** | `@` | `0 issue "letsencrypt.org"` | `3600` | Restricts public TLS issuance to Let's Encrypt (or your chosen CA). |

### Option B — Managed Edge / PaaS Reverse Proxy

| Record Type | Host / Name | Value / Target | TTL | Purpose |
|---|---|---|---|---|
| **CNAME** / **ALIAS** | `@` or `app` | `<MANAGED_HOST_TARGET>` | `300` | Routes HTTPS traffic through managed CDN/TLS ingress. |
| **A** (if apex CNAME unsupported) | `@` | `<HOST_PROVIDED_IPV4>` | `300` | Registrar ANAME/ALIAS or A record pointing to edge IPv4. |

### Brevo SMTP Deliverability DNS Records (On Sender Domain if Using Custom Domain)

| Record Type | Host / Name | Value | Purpose |
|---|---|---|---|
| **TXT** | `@` | `v=spf1 include:spf.brevo.com ~all` | Authorizes Brevo SMTP relay for transactional OTP emails. |
| **TXT** | `mail._domainkey` | `<BREVO_DKIM_PUBLIC_KEY_RECORD>` | DKIM signature verification configured in Brevo Senders & Domains. |
| **TXT** | `_dmarc` | `v=DMARC1; p=quarantine; rua=mailto:<DMARC_EMAIL>` | DMARC policy alignment for OTP email deliverability. |

---

## 2. Production API Routing & CORS Contract

1. **Same-Origin Reverse Proxy (Recommended):**
   - Frontend static bundle (`frontend/dist`) served at `https://<YOUR_PRODUCTION_DOMAIN>/`
   - Backend Flask WSGI API (`127.0.0.1:5000`) proxied under `https://<YOUR_PRODUCTION_DOMAIN>/api/*`
   - Set `CORS_ALLOWED_ORIGINS=https://<YOUR_PRODUCTION_DOMAIN>` in `backend/.env`
   - Set `SESSION_COOKIE_SECURE=true`, `TRUST_PROXY_HEADERS=true`, `PROXY_FIX_X_FOR=1`, `PROXY_FIX_X_PROTO=1`, `PROXY_FIX_X_HOST=1`
2. **Backend Startup Command Behind Proxy:**
   - Linux/macOS/Windows single-process Waitress:
     `python wsgi.py --host 127.0.0.1 --port 5000 --threads 4`

---

## 3. Live Verification Commands (After DNS Propagation)

### Windows PowerShell

```powershell
Resolve-DnsName <YOUR_PRODUCTION_DOMAIN> -Type A
Resolve-DnsName <YOUR_PRODUCTION_DOMAIN> -Type AAAA
python deploy/verify_production_https.py https://<YOUR_PRODUCTION_DOMAIN>
```

### Linux / macOS

```bash
dig +short A <YOUR_PRODUCTION_DOMAIN>
dig +short AAAA <YOUR_PRODUCTION_DOMAIN>
python deploy/verify_production_https.py https://<YOUR_PRODUCTION_DOMAIN>
```
