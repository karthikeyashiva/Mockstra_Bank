# Mockstra Bank — Admin OTP & Owner OTP Verification Report

**Generated:** 2026-12-25  
**Stage Status:** `LIVE VERIFIED` *(Brevo SMTP STARTTLS handshake & DB2 clean pre-activation state)* · `IMPLEMENTATION COMPLETE` *(full OTP security & sanitization pipeline)* · `AWAITING OWNER ACTION` *(live interactive Owner OTP dispatch + inbox confirmation on Stage 3)*  
**Primary Authoritative Agents:** Agent 2 (Admin OTP & Owner OTP), Agent 5 (Integration & QA)

---

## 1. Live & Automated Verification Summary

| Check | Status | Observed Evidence |
|---|---|---|
| Brevo SMTP Configuration Integrity | `LIVE VERIFIED` | `SMTP_HOST = smtp-relay.brevo.com`, `SMTP_PORT = 587`, `SMTP_USE_TLS = True`, non-placeholder `SMTP_USERNAME`, `SMTP_PASSWORD`, and `SMTP_SENDER_EMAIL` loaded cleanly without exposing credentials. OTP config: `OTP_LENGTH = 6`, `OTP_EXPIRY_MINUTES = 5`, `OTP_RESEND_COOLDOWN = 60`, `OTP_MAX_ATTEMPTS = 5`, `OTP_HOURLY_LIMIT_PER_EMAIL = 5`, `OTP_DAILY_LIMIT_PER_EMAIL = 10`. |
| Live Brevo SMTP STARTTLS Handshake & Auth (`NOOP`, Zero Email Sent) | `LIVE VERIFIED` | `smtplib.SMTP('smtp-relay.brevo.com', 587, timeout=15)` -> `ehlo()` (`250`, `STARTTLS`) -> `starttls()` (`220`, `TLSv1.3`) -> `ehlo()` (`250`, `AUTH`) -> `login()` (`235`) -> `noop()` (`250`) -> `quit()` (`221`). |
| Live DB2 Clean Pre-Dispatch State (`?mode=ro&immutable=1`) | `LIVE VERIFIED` | Zero unsolicited live OTPs or active sessions in DB2 (`admin_otp_records = 0`, `owner_verification_sessions = 0`, `owner_verification_attempts = 0`, `admin_rate_limits = 0`); zero `owner_verification` rows in DB1 `email_verification_otps`. |
| Brevo Port 587 / STARTTLS Enforcement & Error Sanitization | `IMPLEMENTATION COMPLETE` | `backend/app/services/email_service.py` (`send_otp_via_brevo_smtp`, `build_otp_email_message`, `_build_smtp_api_error`) enforces `smtp-relay.brevo.com:587` STARTTLS and sanitizes HTTP `502 EMAIL_DELIVERY_FAILED` (`SMTP_AUTHORIZED_IP_RESTRICTION` for `525`, `SMTP_AUTHENTICATION_FAILED` for `535`, `SMTP_TRANSMISSION_ERROR` for network/SMTP exceptions) with zero credential/OTP leakage across JSON, DB audits, or Python `logging`. |
| DB2-Isolated OTP Lifecycle & Quotas | `IMPLEMENTATION COMPLETE` | `admin_otp_records` & `owner_verification_sessions` in `backend/app/database/admin_schema.sql` store 6-digit OTPs as salted `HMAC-SHA256` hashes with 5-minute expiry, 60-second resend cooldown (`429 OTP_COOLDOWN`), 5 wrong-attempt exhaustion (`429 OTP_EXHAUSTED`), aggregated per-principal limits (`5/hr` `OTP_HOURLY_LIMIT_REACHED`, `10/day` `OTP_DAILY_LIMIT_REACHED`), single-use verification (`400 OTP_REUSED`), new-challenge prior-OTP invalidation, and CSRF enforcement (`@require_auth`). |
| Automated Backend & E2E OTP Security Tests | `LIVE VERIFIED` (Isolated Suite) | Passed inside the `109/109` pytest run (`task-6091`): `test_auth_otp_routes.py` (`8/8` incl. `test_smtp_error_sanitization_and_caplog_non_leakage` & `test_admin_db2_otp_controls_and_zero_secret_leakage`) and `test_owner_activation_e2e.py` (`7/7`). |
| Live Interactive Owner Inbox OTP Receipt & `/api/admin/verify-otp` | `AWAITING OWNER ACTION` | Deliberately withheld during Stage 2 to avoid sending unsolicited live emails. Executed by the Owner in Stage 3 via `/admin` -> **Send OTP** -> Gmail inbox OTP -> **Confirm**. |
| `FAILED — WITH EXACT ERROR AND FIX` | None remaining | Previously, `test_smtp_error_sanitization_and_caplog_non_leakage` bypassed `SecretEchoFailingSmtp` because `register_customer_via_http` patched `otp_service.send_otp_via_brevo_smtp` without restoring it; restored real dispatch in test setup before passing `109/109`. |

---

## 2. DB2 Isolation & Secret Hygiene Design

1. **Physical Separation:**
   - [backend/app/routes/email_routes.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/routes/email_routes.py) and [backend/app/services/otp_service.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/services/otp_service.py) reject `purpose="owner_verification"` on customer endpoints (`403 ADMIN_ENDPOINT_REQUIRED`).
   - All Owner OTP records, verification attempts, rate limits, verification sessions (`owner_verification_sessions` storing `SHA-256` token digests with 10-minute TTL), and audit logs persist solely inside `mockstra_admin_security.db` (DB2).
2. **SMTP Failure Handling:**
   - On SMTP exception during `send_admin_otp` ([backend/app/services/owner_service.py](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/services/owner_service.py)), the pending DB2 OTP row is updated to `delivery_status='failed'`, `status='invalidated'`, `smtp_error_code=exc.code`, audited as `owner_otp_delivery_failed`, and committed before raising sanitized `502` JSON — without consuming cooldown or hourly/daily quotas and without invalidating prior valid pending OTPs.
3. **Session & Recovery Integration:**
   - Triggering `/api/admin/send-otp` revokes active `owner_verification_sessions` (`owner_otp_challenge_reset`).
   - Exhausting the 10/day OTP limit unlocks the 3-question DB2 Recovery + Bootstrap Secret fallback (`/api/admin/recovery-options`, `/api/admin/recovery-verify`, `/api/admin/recovery-complete`).
