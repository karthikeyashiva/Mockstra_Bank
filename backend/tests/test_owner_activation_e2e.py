"""End-to-end tests for isolated dual-DB Owner Activation (MB-01, MB-02, MB-13) and Admin Portal (MB-14)."""

from __future__ import annotations

import csv
import io
import smtplib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from flask import Flask
from sqlalchemy import text

from app import create_app
from app.extensions import get_admin_db_session, get_db_session
from app.security.hashing import digest_token
from app.services import email_service, owner_service
from app.services.owner_service import setup_owner_identity
from tests.conftest import register_customer_via_http

BOOTSTRAP_SECRET = "OwnerBootstrapSecret#2026E2E"
OWNER_EMAIL = "owner.e2e@example.com"
OWNER_FULL_NAME = "Aarav Platform Owner"
OWNER_DOB = "1997-08-15"
OWNER_PRINCIPAL_ID = "MOWN-E2E-0000000001"
RECOVERY_ANSWERS = [
    (1, "Mockstra Academy"),
    (2, "Iron Man"),
    (3, "Karthik"),
]

OPERATIONAL_ADMIN_ROUTES: list[tuple[str, str]] = [
    ("GET", "/api/admin/dashboard"),
    ("GET", "/api/admin/customers"),
    ("GET", "/api/admin/customers/1"),
    ("GET", "/api/admin/transactions"),
    ("GET", "/api/admin/analytics/daily"),
    ("GET", "/api/admin/analytics/monthly"),
    ("GET", "/api/admin/analytics/yearly"),
    ("GET", "/api/admin/support-requests"),
    ("GET", "/api/admin/platform-audit"),
    ("GET", "/api/admin/audit"),
    ("GET", "/api/admin/export?type=customers"),
]


def _create_isolated_app(tmp_path: Path, prefix: str) -> Flask:
    return create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "testing",
            "SECRET_KEY": f"{prefix}-flask-secret-key-2026-isolated",
            "OWNER_ENCRYPTION_KEY": f"{prefix}-owner-encryption-key-2026-isolated",
            "SQLITE_CUSTOMER_DB_PATH": str(tmp_path / f"{prefix}_db1.db"),
            "SQLITE_ADMIN_DB_PATH": str(tmp_path / f"{prefix}_db2.db"),
            "SMTP_HOST": "smtp-relay.brevo.com",
            "SMTP_PORT": 587,
            "SMTP_USE_TLS": True,
            "SMTP_USERNAME": "brevo-test-login",
            "SMTP_PASSWORD": "brevo-test-smtp-key",
            "SMTP_SENDER_EMAIL": "noreply@mockstra.test",
            "SMTP_SENDER_NAME": "Mockstra Bank",
            "OTP_RESEND_COOLDOWN": 60,
            "OTP_EXPIRY_MINUTES": 5,
            "OTP_MAX_ATTEMPTS": 5,
        }
    )


def _dispose_app(app: Flask) -> None:
    app.extensions["db_engine"].dispose()
    app.extensions["admin_db_engine"].dispose()


def _spy_brevo_owner_otp(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    """Mock Brevo SMTP delivery on owner_service and capture every transmitted OTP call."""
    captured: list[dict[str, str]] = []

    def _mock_send(*, recipient_email: str, otp_code: str, purpose: str) -> None:
        captured.append(
            {
                "recipient_email": recipient_email,
                "otp_code": otp_code,
                "purpose": purpose,
            }
        )

    monkeypatch.setattr(owner_service, "send_otp_via_brevo_smtp", _mock_send)
    return captured


def _setup_pending_owner(app: Flask, *, principal_id: str = OWNER_PRINCIPAL_ID) -> dict[str, Any]:
    with app.app_context():
        return setup_owner_identity(
            get_admin_db_session(),
            get_db_session(),
            full_name=OWNER_FULL_NAME,
            dob=OWNER_DOB,
            email=OWNER_EMAIL,
            bootstrap_secret=BOOTSTRAP_SECRET,
            principal_id=principal_id,
            recovery_answers=RECOVERY_ANSWERS,
        )


def _obtain_owner_session_token(
    client,
    csrf_headers: dict[str, str],
    email: str,
    sent_otps: list[dict[str, str]],
) -> str:
    send_resp = client.post(
        "/api/admin/send-otp",
        headers=csrf_headers,
        json={"email": email, "purpose": "owner_verification"},
    )
    assert send_resp.status_code == 200, send_resp.get_json()
    latest_otp = sent_otps[-1]["otp_code"]
    verify_resp = client.post(
        "/api/admin/verify-otp",
        headers=csrf_headers,
        json={"email": email, "otp": latest_otp, "purpose": "owner_verification"},
    )
    assert verify_resp.status_code == 200, verify_resp.get_json()
    return verify_resp.get_json()["data"]["ownerSessionToken"]


def test_unprovisioned_state_rejects_non_owner_and_blocks_operational_routes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify pending_provisioning behavior: non-owner gets 403 ADMIN_FORBIDDEN, owner sees setupRequired and 403 OWNER_NOT_PROVISIONED on ops."""
    app = _create_isolated_app(tmp_path, "unprov")
    try:
        setup_res = _setup_pending_owner(app)
        assert setup_res["status"] == "pending_provisioning"
        assert setup_res["recoveryQuestionsConfigured"] is True

        non_owner = register_customer_via_http(
            app,
            monkeypatch,
            email="regular.customer@example.com",
            first_name="Regular",
            last_name="Customer",
        )
        nc, nh = non_owner["client"], non_owner["csrfHeaders"]

        # Non-owner customer denied on setup, OTP, recovery, and operational Admin routes
        for route in (
            "/api/admin/access-status",
            "/api/admin/identity",
            "/api/admin/recovery-options",
        ):
            r = nc.get(route)
            assert r.status_code == 403, route
            assert r.get_json()["error"]["code"] == "ADMIN_FORBIDDEN"

        for route, body in (
            ("/api/admin/send-otp", {"email": non_owner["email"], "purpose": "owner_verification"}),
            ("/api/admin/verify-otp", {"email": non_owner["email"], "otp": "123456", "purpose": "owner_verification"}),
            ("/api/admin/provision", {"approveProvisioning": True, "bootstrapSecret": BOOTSTRAP_SECRET}),
            ("/api/admin/recovery-verify", {"recoveryAnswers": [{"questionNumber": 1, "answer": "x"}]}),
            ("/api/admin/recovery-complete", {"recoveryStepToken": "x", "bootstrapSecret": BOOTSTRAP_SECRET}),
            ("/api/admin/logout", {}),
        ):
            r = nc.post(route, headers=nh, json=body)
            assert r.status_code == 403, route
            assert r.get_json()["error"]["code"] == "ADMIN_FORBIDDEN"

        for method, route in OPERATIONAL_ADMIN_ROUTES:
            r = nc.open(route, method=method)
            assert r.status_code == 403, route
            assert r.get_json()["error"]["code"] == "ADMIN_FORBIDDEN"

        # Eligible owner sees setup flags while unprovisioned, but operational routes strictly deny
        owner = register_customer_via_http(
            app,
            monkeypatch,
            email=OWNER_EMAIL,
            first_name="Aarav",
            last_name="Platform Owner",
        )
        oc, oh = owner["client"], owner["csrfHeaders"]

        access_resp = oc.get("/api/admin/access-status")
        assert access_resp.status_code == 200
        assert access_resp.get_json()["data"] == {
            "eligible": True,
            "provisioned": False,
            "setupRequired": True,
        }

        ident_resp = oc.get("/api/admin/identity")
        assert ident_resp.status_code == 200
        ident = ident_resp.get_json()["data"]
        assert ident["provisioned"] is False
        assert ident["setupRequired"] is True
        assert ident["bootstrapRequired"] is True
        assert ident["recoveryQuestionsConfigured"] is True
        assert ident["ownerPrincipalId"] == OWNER_PRINCIPAL_ID

        for method, route in OPERATIONAL_ADMIN_ROUTES:
            r = oc.open(route, method=method)
            assert r.status_code == 403, route
            assert r.get_json()["error"]["code"] == "OWNER_NOT_PROVISIONED"

        # Even AFTER verifying Email OTP and holding an active DB2 session token,
        # operational routes MUST fail closed (403 OWNER_NOT_PROVISIONED) until provision_owner completes!
        sent_otps = _spy_brevo_owner_otp(monkeypatch)
        owner_tok = _obtain_owner_session_token(oc, oh, OWNER_EMAIL, sent_otps)
        sess_pending = oc.get(
            "/api/admin/session-status",
            headers={"X-Owner-Session-Token": owner_tok},
        )
        assert sess_pending.status_code == 200
        assert sess_pending.get_json()["data"] == {
            "active": True,
            "provisioned": False,
            "setupRequired": True,
            "ownerPrincipalId": OWNER_PRINCIPAL_ID,
        }
        for method, route in OPERATIONAL_ADMIN_ROUTES:
            r = oc.open(route, method=method, headers={"X-Owner-Session-Token": owner_tok})
            assert r.status_code == 403, route
            assert r.get_json()["error"]["code"] == "OWNER_NOT_PROVISIONED"

        # Valid provisioning transitions pending_provisioning -> ACTIVE and unlocks all 8 operational modules immediately
        prov_ok = oc.post(
            "/api/admin/provision",
            headers={**oh, "X-Owner-Session-Token": owner_tok},
            json={"approveProvisioning": True, "bootstrapSecret": BOOTSTRAP_SECRET},
        )
        assert prov_ok.status_code == 201
        assert oc.get("/api/admin/access-status").get_json()["data"] == {
            "eligible": True,
            "provisioned": True,
            "setupRequired": False,
        }
        sess_active = oc.get(
            "/api/admin/session-status",
            headers={"X-Owner-Session-Token": owner_tok},
        )
        assert sess_active.status_code == 200
        assert sess_active.get_json()["data"] == {
            "active": True,
            "provisioned": True,
            "setupRequired": False,
            "ownerPrincipalId": OWNER_PRINCIPAL_ID,
        }
        for method, route in OPERATIONAL_ADMIN_ROUTES:
            r = oc.open(route, method=method, headers={"X-Owner-Session-Token": owner_tok})
            assert r.status_code == 200, f"{method} {route} failed: {r.get_json()}"
    finally:
        _dispose_app(app)


def test_admin_otp_lifecycle_brevo_starttls_cooldown_lockout_expiry_replay_mismatch_and_csrf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify MB-01 & MB-02: Brevo STARTTLS, non-exposure of OTP, cooldown, attempt lockout, expiry, replay, email mismatch, CSRF."""
    app = _create_isolated_app(tmp_path, "otp")
    try:
        _setup_pending_owner(app)
        owner = register_customer_via_http(
            app,
            monkeypatch,
            email=OWNER_EMAIL,
            first_name="Aarav",
            last_name="Platform Owner",
        )
        oc, oh = owner["client"], owner["csrfHeaders"]

        # 1. Verify direct Brevo SMTP STARTTLS / port 587 / target email behavior
        smtp_events: list[tuple[str, Any]] = []

        class _FakeSMTP:
            def __init__(self, host: str, port: int, timeout: int = 15) -> None:
                smtp_events.append(("connect", (host, port, timeout)))

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def ehlo(self):
                smtp_events.append(("ehlo", None))

            def starttls(self, context=None):
                smtp_events.append(("starttls", context is not None))

            def login(self, username: str, password: str):
                smtp_events.append(("login", (username, password)))

            def send_message(self, msg):
                smtp_events.append(("send_message", (msg["To"], msg["Subject"], msg.get_content())))
                return {}

        monkeypatch.setattr(smtplib, "SMTP", _FakeSMTP)
        with app.app_context():
            email_service.send_otp_via_brevo_smtp(
                recipient_email=OWNER_EMAIL,
                otp_code="654321",
                purpose="owner_verification",
            )

        assert smtp_events[0] == ("connect", ("smtp-relay.brevo.com", 587, 15))
        assert ("starttls", True) in smtp_events
        starttls_idx = smtp_events.index(("starttls", True))
        login_idx = next(i for i, e in enumerate(smtp_events) if e[0] == "login")
        send_idx = next(i for i, e in enumerate(smtp_events) if e[0] == "send_message")
        assert starttls_idx < login_idx < send_idx
        msg_to, msg_subj, msg_body = smtp_events[send_idx][1]
        assert msg_to == OWNER_EMAIL
        assert "Owner Identity Verification" in msg_subj
        assert "654321" in msg_body

        # 1b. Verify sanitized SMTP 525 vs 535 vs OS error handling (never leaks password, email, or OTP)
        class _Fail525Smtp(_FakeSMTP):
            def login(self, username: str, password: str):
                raise smtplib.SMTPAuthenticationError(
                    525,
                    b"5.7.1 Unauthorized IP for secret-user@example.com",
                )

        monkeypatch.setattr(smtplib, "SMTP", _Fail525Smtp)
        with app.app_context():
            with pytest.raises(email_service.ApiError) as exc_525:
                email_service.send_otp_via_brevo_smtp(
                    recipient_email=OWNER_EMAIL,
                    otp_code="654321",
                    purpose="owner_verification",
                )
        assert exc_525.value.code == "EMAIL_DELIVERY_FAILED"
        assert exc_525.value.status_code == 502
        assert "authorized IP restriction" in exc_525.value.message
        assert exc_525.value.details == {
            "smtpCode": 525,
            "smtpErrorCode": "SMTP_AUTHORIZED_IP_RESTRICTION",
            "reason": "authorized_ip_restriction",
        }
        assert "brevo-test-smtp-key" not in exc_525.value.message
        assert OWNER_EMAIL not in exc_525.value.message
        assert "654321" not in exc_525.value.message

        class _Fail535Smtp(_FakeSMTP):
            def login(self, username: str, password: str):
                raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Authentication failed")

        monkeypatch.setattr(smtplib, "SMTP", _Fail535Smtp)
        with app.app_context():
            with pytest.raises(email_service.ApiError) as exc_535:
                email_service.send_otp_via_brevo_smtp(
                    recipient_email=OWNER_EMAIL,
                    otp_code="654321",
                    purpose="owner_verification",
                )
        assert exc_535.value.code == "EMAIL_DELIVERY_FAILED"
        assert exc_535.value.status_code == 502
        assert "authentication failed" in exc_535.value.message
        assert exc_535.value.details == {
            "smtpCode": 535,
            "smtpErrorCode": "SMTP_AUTHENTICATION_FAILED",
            "reason": "authentication_failed",
        }

        class _FailConnSmtp(_FakeSMTP):
            def ehlo(self):
                raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")

        monkeypatch.setattr(smtplib, "SMTP", _FailConnSmtp)
        fail_send = oc.post(
            "/api/admin/send-otp",
            headers=oh,
            json={"email": OWNER_EMAIL, "purpose": "owner_verification"},
        )
        assert fail_send.status_code == 502
        fail_err = fail_send.get_json()["error"]
        assert fail_err["code"] == "EMAIL_DELIVERY_FAILED"
        assert fail_err["details"]["reason"] == "transmission_failed"
        with app.app_context():
            failed_rec = (
                get_admin_db_session()
                .execute(
                    text(
                        "SELECT delivery_status, status, smtp_error_code FROM admin_otp_records ORDER BY id DESC LIMIT 1"
                    )
                )
                .mappings()
                .one()
            )
            assert failed_rec["delivery_status"] == "failed"
            assert failed_rec["status"] == "invalidated"
            assert failed_rec["smtp_error_code"] == "EMAIL_DELIVERY_FAILED"

        # 2. Verify CSRF enforcement on all mutating Admin endpoints
        for route, body in (
            ("/api/admin/send-otp", {"email": OWNER_EMAIL, "purpose": "owner_verification"}),
            ("/api/admin/verify-otp", {"email": OWNER_EMAIL, "otp": "123456", "purpose": "owner_verification"}),
            ("/api/admin/provision", {"approveProvisioning": True, "bootstrapSecret": BOOTSTRAP_SECRET}),
            ("/api/admin/logout", {}),
        ):
            no_csrf = oc.post(route, json=body)
            assert no_csrf.status_code == 403, route
            assert no_csrf.get_json()["error"]["code"] == "CSRF_INVALID"

            bad_csrf = oc.post(route, headers={"X-CSRF-Token": "invalid-csrf-token"}, json=body)
            assert bad_csrf.status_code == 403, route
            assert bad_csrf.get_json()["error"]["code"] == "CSRF_INVALID"

        # 3. Mock send_otp_via_brevo_smtp and test /api/admin/send-otp + OTP non-exposure
        sent_otps = _spy_brevo_owner_otp(monkeypatch)
        send1 = oc.post(
            "/api/admin/send-otp",
            headers=oh,
            json={"email": OWNER_EMAIL, "purpose": "owner_verification"},
        )
        assert send1.status_code == 200
        send1_json = send1.get_json()
        assert send1_json["data"]["status"] == "smtp_accepted"
        assert send1_json["data"]["resendCooldownSeconds"] == 60
        assert send1_json["data"]["expiresInSeconds"] == 300
        assert len(sent_otps) == 1
        otp1 = sent_otps[-1]["otp_code"]
        assert len(otp1) == 6 and otp1.isdigit()
        assert sent_otps[-1]["recipient_email"] == OWNER_EMAIL
        assert sent_otps[-1]["purpose"] == "owner_verification"
        assert otp1 not in send1.get_data(as_text=True)

        # 4. 60s resend cooldown enforced (429 OTP_COOLDOWN)
        cooldown_resp = oc.post(
            "/api/admin/send-otp",
            headers=oh,
            json={"email": OWNER_EMAIL, "purpose": "owner_verification"},
        )
        assert cooldown_resp.status_code == 429
        cooldown_err = cooldown_resp.get_json()["error"]
        assert cooldown_err["code"] == "OTP_COOLDOWN"
        assert cooldown_err["details"]["retryAfterSeconds"] > 0

        # 5. Email mismatch guard (403 OWNER_EMAIL_MISMATCH)
        mismatch_resp = oc.post(
            "/api/admin/verify-otp",
            headers=oh,
            json={"email": "other.person@example.com", "otp": otp1, "purpose": "owner_verification"},
        )
        assert mismatch_resp.status_code == 403
        assert mismatch_resp.get_json()["error"]["code"] == "OWNER_EMAIL_MISMATCH"

        # 6. Wrong OTP decrements remaining attempts & exhausts/locks on 6th attempt
        wrong_otp = "000000" if otp1 != "000000" else "111111"
        for expected_remaining in (4, 3, 2, 1, 0):
            bad_try = oc.post(
                "/api/admin/verify-otp",
                headers=oh,
                json={"email": OWNER_EMAIL, "otp": wrong_otp, "purpose": "owner_verification"},
            )
            assert bad_try.status_code == 400
            err = bad_try.get_json()["error"]
            assert err["code"] == "INVALID_OTP"
            assert err["details"]["attemptsRemaining"] == expected_remaining

        # Even submitting the real OTP after 5 wrong attempts is blocked with 429 OTP_EXHAUSTED
        exhausted = oc.post(
            "/api/admin/verify-otp",
            headers=oh,
            json={"email": OWNER_EMAIL, "otp": otp1, "purpose": "owner_verification"},
        )
        assert exhausted.status_code == 429
        assert exhausted.get_json()["error"]["code"] == "OTP_EXHAUSTED"

        # 7. Expired OTP rejected (400 OTP_EXPIRED)
        past_iso = (datetime.now(timezone.utc) - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        with app.app_context():
            adb = get_admin_db_session()
            adb.execute(
                text("UPDATE admin_otp_records SET resend_available_at = :past"),
                {"past": past_iso},
            )
            adb.commit()

        send2 = oc.post("/api/admin/send-otp", headers=oh, json={"email": OWNER_EMAIL, "purpose": "owner_verification"})
        assert send2.status_code == 200
        otp2 = sent_otps[-1]["otp_code"]

        with app.app_context():
            adb = get_admin_db_session()
            adb.execute(
                text("UPDATE admin_otp_records SET expires_at = :past, resend_available_at = :past"),
                {"past": past_iso},
            )
            adb.commit()

        expired_resp = oc.post(
            "/api/admin/verify-otp",
            headers=oh,
            json={"email": OWNER_EMAIL, "otp": otp2, "purpose": "owner_verification"},
        )
        assert expired_resp.status_code == 400
        assert expired_resp.get_json()["error"]["code"] == "OTP_EXPIRED"
        with app.app_context():
            exp_status = get_admin_db_session().execute(
                text("SELECT status FROM admin_otp_records ORDER BY id DESC LIMIT 1")
            ).scalar_one()
            assert exp_status == "expired"

        # 8. Valid OTP succeeds & single-use replay is rejected (400 OTP_REUSED)
        send3 = oc.post("/api/admin/send-otp", headers=oh, json={"email": OWNER_EMAIL, "purpose": "owner_verification"})
        assert send3.status_code == 200
        otp3 = sent_otps[-1]["otp_code"]

        valid_resp = oc.post(
            "/api/admin/verify-otp",
            headers=oh,
            json={"email": OWNER_EMAIL, "otp": otp3, "purpose": "owner_verification"},
        )
        assert valid_resp.status_code == 200
        valid_data = valid_resp.get_json()["data"]
        assert valid_data["verified"] is True
        admin_tok = valid_data["ownerSessionToken"]
        assert admin_tok

        replay_resp = oc.post(
            "/api/admin/verify-otp",
            headers=oh,
            json={"email": OWNER_EMAIL, "otp": otp3, "purpose": "owner_verification"},
        )
        assert replay_resp.status_code == 400
        assert replay_resp.get_json()["error"]["code"] == "OTP_REUSED"

        # 9. Verify short-lived DB2 Admin session TTL (~10 min), tampered token, expiry, and OTP challenge reset revocation
        with app.app_context():
            sess_row = (
                get_admin_db_session()
                .execute(
                    text(
                        "SELECT created_at, expires_at, revoked_at FROM owner_verification_sessions WHERE token_hash = :th"
                    ),
                    {"th": digest_token(admin_tok)},
                )
                .mappings()
                .one()
            )
            assert sess_row["revoked_at"] is None
            created_dt = datetime.fromisoformat(str(sess_row["created_at"]).replace("Z", "+00:00"))
            expires_dt = datetime.fromisoformat(str(sess_row["expires_at"]).replace("Z", "+00:00"))
            ttl_seconds = (expires_dt - created_dt).total_seconds()
            assert 540 <= ttl_seconds <= 605

        tampered = oc.post(
            "/api/admin/provision",
            headers={**oh, "X-Owner-Session-Token": "tampered-admin-session-token"},
            json={"approveProvisioning": True, "bootstrapSecret": BOOTSTRAP_SECRET},
        )
        assert tampered.status_code == 401
        assert tampered.get_json()["error"]["code"] == "OWNER_SESSION_EXPIRED"

        with app.app_context():
            adb = get_admin_db_session()
            adb.execute(
                text("UPDATE owner_verification_sessions SET expires_at = :past WHERE token_hash = :th"),
                {"past": past_iso, "th": digest_token(admin_tok)},
            )
            adb.commit()

        expired_sess = oc.post(
            "/api/admin/provision",
            headers={**oh, "X-Owner-Session-Token": admin_tok},
            json={"approveProvisioning": True, "bootstrapSecret": BOOTSTRAP_SECRET},
        )
        assert expired_sess.status_code == 401
        assert expired_sess.get_json()["error"]["code"] == "OWNER_SESSION_EXPIRED"

        # New /api/admin/send-otp revokes any still-active DB2 Admin session via owner_otp_challenge_reset
        with app.app_context():
            adb = get_admin_db_session()
            future_iso = (datetime.now(timezone.utc) + timedelta(minutes=8)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            adb.execute(
                text("UPDATE owner_verification_sessions SET expires_at = :fut WHERE token_hash = :th"),
                {"fut": future_iso, "th": digest_token(admin_tok)},
            )
            adb.execute(
                text("UPDATE admin_otp_records SET resend_available_at = :past"),
                {"past": past_iso},
            )
            adb.commit()

        send4 = oc.post("/api/admin/send-otp", headers=oh, json={"email": OWNER_EMAIL, "purpose": "owner_verification"})
        assert send4.status_code == 200
        with app.app_context():
            revoked_after_reset = get_admin_db_session().execute(
                text("SELECT revoked_at FROM owner_verification_sessions WHERE token_hash = :th"),
                {"th": digest_token(admin_tok)},
            ).scalar_one()
            assert revoked_after_reset is not None
    finally:
        _dispose_app(app)


def test_owner_provisioning_bootstrap_rate_limit_activation_and_idempotency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify MB-13: hashed session storage in DB2, approval/secret validation, DB2 rate limits, activation, audit log, 409 re-provision guard."""
    app = _create_isolated_app(tmp_path, "prov")
    try:
        _setup_pending_owner(app)
        sent_otps = _spy_brevo_owner_otp(monkeypatch)
        owner = register_customer_via_http(
            app,
            monkeypatch,
            email=OWNER_EMAIL,
            first_name="Aarav",
            last_name="Platform Owner",
        )
        oc, oh = owner["client"], owner["csrfHeaders"]
        owner_tok = _obtain_owner_session_token(oc, oh, OWNER_EMAIL, sent_otps)
        admin_headers = {**oh, "X-Owner-Session-Token": owner_tok}

        # Verify ownerSessionToken is stored ONLY as hash in DB2 owner_verification_sessions
        with app.app_context():
            adb = get_admin_db_session()
            sess_rows = adb.execute(
                text(
                    "SELECT owner_principal_id, mapped_customer_id, token_hash, auth_level, revoked_at "
                    "FROM owner_verification_sessions"
                )
            ).mappings().all()
            assert len(sess_rows) == 1
            assert sess_rows[0]["token_hash"] == digest_token(owner_tok)
            assert sess_rows[0]["token_hash"] != owner_tok
            assert sess_rows[0]["auth_level"] == "full"
            assert sess_rows[0]["revoked_at"] is None
            assert sess_rows[0]["mapped_customer_id"] == owner["auth"]["customerId"]

        # Missing X-Owner-Session-Token rejected with 401
        missing_tok = oc.post(
            "/api/admin/provision",
            headers=oh,
            json={"approveProvisioning": True, "bootstrapSecret": BOOTSTRAP_SECRET},
        )
        assert missing_tok.status_code == 401
        assert missing_tok.get_json()["error"]["code"] == "OWNER_SESSION_REQUIRED"

        # approveProvisioning=false rejected with 400
        no_approve = oc.post(
            "/api/admin/provision",
            headers=admin_headers,
            json={"approveProvisioning": False, "bootstrapSecret": BOOTSTRAP_SECRET},
        )
        assert no_approve.status_code == 400
        assert no_approve.get_json()["error"]["code"] == "PROVISION_APPROVAL_REQUIRED"

        # Wrong bootstrap secret -> 403 OWNER_PROVISIONING_INVALID & DB2 rate limit tracking -> 429 RATE_LIMITED
        for _ in range(5):
            wrong_boot = oc.post(
                "/api/admin/provision",
                headers=admin_headers,
                json={"approveProvisioning": True, "bootstrapSecret": "WrongBootstrapSecret!"},
            )
            assert wrong_boot.status_code == 403
            assert wrong_boot.get_json()["error"]["code"] == "OWNER_PROVISIONING_INVALID"

        locked_boot = oc.post(
            "/api/admin/provision",
            headers=admin_headers,
            json={"approveProvisioning": True, "bootstrapSecret": "WrongBootstrapSecret!"},
        )
        assert locked_boot.status_code == 429
        assert locked_boot.get_json()["error"]["code"] == "RATE_LIMITED"

        with app.app_context():
            adb = get_admin_db_session()
            rl_row = adb.execute(
                text(
                    "SELECT attempt_count, locked_until FROM admin_rate_limits WHERE bucket_key = :bk"
                ),
                {"bk": f"owner_boot:{OWNER_PRINCIPAL_ID}"},
            ).mappings().one()
            assert rl_row["attempt_count"] == 5
            assert rl_row["locked_until"] is not None

            failed_attempts = adb.execute(
                text(
                    "SELECT count(*) FROM owner_verification_attempts "
                    "WHERE owner_principal_id = :pid AND method = 'bootstrap_secret' AND succeeded = 0"
                ),
                {"pid": OWNER_PRINCIPAL_ID},
            ).scalar_one()
            assert failed_attempts == 5

            # Expire lockout timestamp so valid provisioning attempt can proceed cleanly
            past_iso = (datetime.now(timezone.utc) - timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            adb.execute(
                text("UPDATE admin_rate_limits SET locked_until = :past WHERE bucket_key = :bk"),
                {"past": past_iso, "bk": f"owner_boot:{OWNER_PRINCIPAL_ID}"},
            )
            adb.commit()

        # Valid bootstrap secret + approveProvisioning=true activates Owner
        prov_resp = oc.post(
            "/api/admin/provision",
            headers=admin_headers,
            json={"approveProvisioning": True, "bootstrapSecret": BOOTSTRAP_SECRET},
        )
        assert prov_resp.status_code == 201, prov_resp.get_json()
        prov_data = prov_resp.get_json()["data"]
        assert prov_data["provisioned"] is True
        assert prov_data["setupRequired"] is False
        assert prov_data["owner"]["provisioned"] is True
        assert prov_data["owner"]["customerId"] == owner["auth"]["customerId"]
        assert prov_data["owner"]["customerCode"] == owner["auth"]["customerCode"]

        with app.app_context():
            adb = get_admin_db_session()
            identity_row = adb.execute(
                text(
                    "SELECT owner_principal_id, mapped_customer_id, mapped_customer_code, status, provisioned_at "
                    "FROM owner_identity WHERE id = 1"
                )
            ).mappings().one()
            assert identity_row["owner_principal_id"] == OWNER_PRINCIPAL_ID
            assert identity_row["status"] == "ACTIVE"
            assert identity_row["mapped_customer_id"] == owner["auth"]["customerId"]
            assert identity_row["mapped_customer_code"] == owner["auth"]["customerCode"]
            assert identity_row["provisioned_at"] is not None

            audit_actions = adb.execute(
                text(
                    "SELECT action FROM owner_audit_logs WHERE owner_principal_id = :pid"
                ),
                {"pid": OWNER_PRINCIPAL_ID},
            ).scalars().all()
            assert "owner_provisioned" in audit_actions

            # Rate-limit bucket cleared on success
            assert (
                adb.execute(
                    text("SELECT count(*) FROM admin_rate_limits WHERE bucket_key = :bk"),
                    {"bk": f"owner_boot:{OWNER_PRINCIPAL_ID}"},
                ).scalar_one()
                == 0
            )

        # Access status and identity now report active/provisioned
        assert oc.get("/api/admin/access-status").get_json()["data"] == {
            "eligible": True,
            "provisioned": True,
            "setupRequired": False,
        }
        assert oc.get("/api/admin/identity").get_json()["data"]["provisioned"] is True

        # Re-provisioning prevented (409 OWNER_ALREADY_PROVISIONED)
        re_prov = oc.post(
            "/api/admin/provision",
            headers=admin_headers,
            json={"approveProvisioning": True, "bootstrapSecret": BOOTSTRAP_SECRET},
        )
        assert re_prov.status_code == 409
        assert re_prov.get_json()["error"]["code"] == "OWNER_ALREADY_PROVISIONED"
    finally:
        _dispose_app(app)


def test_admin_otp_rate_limits_principal_preservation_eligibility_and_recovery_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify MB-02 DB2 OTP hourly/daily limits and MB-13 ID preservation, eligibility, and recovery verification."""
    app = _create_isolated_app(tmp_path, "recov")
    try:
        first_setup = _setup_pending_owner(app)
        assert first_setup["ownerPrincipalId"] == OWNER_PRINCIPAL_ID

        # Re-running setup_owner_identity while pending without a new principal_id preserves OWNER_PRINCIPAL_ID
        with app.app_context():
            second_setup = setup_owner_identity(
                get_admin_db_session(),
                get_db_session(),
                full_name=OWNER_FULL_NAME,
                dob=OWNER_DOB,
                email=OWNER_EMAIL,
                bootstrap_secret=BOOTSTRAP_SECRET,
                principal_id=None,
                recovery_answers=RECOVERY_ANSWERS,
            )
            assert second_setup["ownerPrincipalId"] == OWNER_PRINCIPAL_ID
            assert second_setup["status"] == "pending_provisioning"

        # Register Owner customer once, then verify eligibility guards cleanly via DB1 profile/verification state
        owner = register_customer_via_http(
            app,
            monkeypatch,
            email=OWNER_EMAIL,
            first_name="Aarav",
            last_name="Platform Owner",
        )
        oc, oh = owner["client"], owner["csrfHeaders"]

        # Eligibility: matching email/DOB with mismatched full name is rejected (403 ADMIN_FORBIDDEN)
        with app.app_context():
            cdb = get_db_session()
            cdb.execute(
                text("UPDATE customer_profiles SET first_name = 'Wrong' WHERE customer_id = :cid"),
                {"cid": owner["auth"]["customerId"]},
            )
            cdb.commit()
        assert oc.get("/api/admin/access-status").status_code == 403
        assert oc.get("/api/admin/identity").get_json()["error"]["code"] == "ADMIN_FORBIDDEN"

        # Eligibility: matching name/DOB/email with email_verified=0 -> 403 OWNER_EMAIL_UNVERIFIED
        with app.app_context():
            cdb = get_db_session()
            cdb.execute(
                text("UPDATE customer_profiles SET first_name = 'Aarav' WHERE customer_id = :cid"),
                {"cid": owner["auth"]["customerId"]},
            )
            cdb.execute(
                text("UPDATE customers SET email_verified = 0 WHERE id = :cid"),
                {"cid": owner["auth"]["customerId"]},
            )
            cdb.commit()

        unverified_resp = oc.get("/api/admin/access-status")
        assert unverified_resp.status_code == 403
        assert unverified_resp.get_json()["error"]["code"] == "OWNER_EMAIL_UNVERIFIED"

        with app.app_context():
            cdb = get_db_session()
            cdb.execute(
                text("UPDATE customers SET email_verified = 1 WHERE id = :cid"),
                {"cid": owner["auth"]["customerId"]},
            )
            cdb.commit()

        # Recovery questions remain locked until DB2 daily Admin OTP limit (10) is reached
        opts_before = oc.get("/api/admin/recovery-options").get_json()["data"]
        assert opts_before["otpDailyLimitReached"] is False
        assert opts_before["recoveryConfigured"] is True
        assert opts_before["fallbackAvailable"] is False
        assert opts_before["questions"] == []

        premature_rec = oc.post(
            "/api/admin/recovery-verify",
            headers=oh,
            json={
                "recoveryAnswers": [
                    {"questionNumber": qn, "answer": ans} for qn, ans in RECOVERY_ANSWERS
                ]
            },
        )
        assert premature_rec.status_code == 400
        assert premature_rec.get_json()["error"]["code"] == "OTP_REQUIRED"

        # DB2 Hourly OTP rate limit: 5 accepted requests in past hour block the 6th with 429 OTP_HOURLY_LIMIT_REACHED
        sent_otps = _spy_brevo_owner_otp(monkeypatch)
        past_cooldown = (datetime.now(timezone.utc) - timedelta(minutes=2)).strftime(
            "%Y-%m-%dT%H:%M:%S.000Z"
        )
        for idx in range(5):
            r = oc.post(
                "/api/admin/send-otp",
                headers=oh,
                json={"email": OWNER_EMAIL, "purpose": "owner_verification"},
            )
            assert r.status_code == 200, idx
            with app.app_context():
                adb = get_admin_db_session()
                adb.execute(
                    text("UPDATE admin_otp_records SET resend_available_at = :past"),
                    {"past": past_cooldown},
                )
                adb.commit()

        hourly_blocked = oc.post(
            "/api/admin/send-otp",
            headers=oh,
            json={"email": OWNER_EMAIL, "purpose": "owner_verification"},
        )
        assert hourly_blocked.status_code == 429
        assert hourly_blocked.get_json()["error"]["code"] == "OTP_HOURLY_LIMIT_REACHED"
        assert len(sent_otps) == 5

        # Age first 5 accepted rows >1h ago within same UTC day and add 5 older rows -> daily limit (10) reached
        now = datetime.now(timezone.utc)
        earlier_today = now.strftime("%Y-%m-%dT00:00:01.000Z")
        with app.app_context():
            adb = get_admin_db_session()
            adb.execute(
                text(
                    "UPDATE admin_otp_records SET created_at = :early WHERE owner_principal_id = :pid"
                ),
                {"early": earlier_today, "pid": OWNER_PRINCIPAL_ID},
            )
            for idx in range(5):
                adb.execute(
                    text(
                        """
                        INSERT INTO admin_otp_records (
                            owner_principal_id, email_hmac, email_masked, purpose, otp_hash,
                            status, expires_at, resend_available_at, delivery_status, created_at
                        )
                        VALUES (
                            :pid, 'hmac', 'ow***@example.com', 'owner_verification', :ohash,
                            'invalidated', :exp, :res, 'smtp_accepted', :early
                        )
                        """
                    ),
                    {
                        "pid": OWNER_PRINCIPAL_ID,
                        "ohash": f"salt$daily{idx}",
                        "exp": (now + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                        "res": past_cooldown,
                        "early": earlier_today,
                    },
                )
            adb.commit()

        daily_blocked = oc.post(
            "/api/admin/send-otp",
            headers=oh,
            json={"email": OWNER_EMAIL, "purpose": "owner_verification"},
        )
        assert daily_blocked.status_code == 429
        assert daily_blocked.get_json()["error"]["code"] == "OTP_DAILY_LIMIT_REACHED"

        # Now recovery questions unlock; test wrong answer, step-1 restricted token, bootstrap validation, and activation
        opts_after = oc.get("/api/admin/recovery-options").get_json()["data"]
        assert opts_after["otpDailyLimitReached"] is True
        assert opts_after["fallbackAvailable"] is True
        assert len(opts_after["questions"]) == 3

        bad_rec = oc.post(
            "/api/admin/recovery-verify",
            headers=oh,
            json={
                "recoveryAnswers": [
                    {"questionNumber": 1, "answer": "Wrong School"},
                    {"questionNumber": 2, "answer": "Iron Man"},
                    {"questionNumber": 3, "answer": "Karthik"},
                ]
            },
        )
        assert bad_rec.status_code == 400
        assert bad_rec.get_json()["error"]["code"] == "RECOVERY_ANSWERS_INVALID"
        with app.app_context():
            failed_q = get_admin_db_session().execute(
                text(
                    "SELECT failed_attempts FROM owner_recovery_questions "
                    "WHERE owner_principal_id = :pid AND question_number = 1"
                ),
                {"pid": OWNER_PRINCIPAL_ID},
            ).scalar_one()
            assert failed_q == 1

        step1_resp = oc.post(
            "/api/admin/recovery-verify",
            headers=oh,
            json={
                "recoveryAnswers": [
                    {"questionNumber": qn, "answer": f"  {ans.lower()}  "}
                    for qn, ans in RECOVERY_ANSWERS
                ]
            },
        )
        assert step1_resp.status_code == 200
        step1_tok = step1_resp.get_json()["data"]["recoveryStepToken"]
        assert step1_tok

        # Restricted recovery_step1 token cannot access provisioning or operational Admin routes
        assert (
            oc.post(
                "/api/admin/provision",
                headers={**oh, "X-Owner-Session-Token": step1_tok},
                json={"approveProvisioning": True, "bootstrapSecret": BOOTSTRAP_SECRET},
            ).status_code
            == 401
        )

        bad_boot_rec = oc.post(
            "/api/admin/recovery-complete",
            headers=oh,
            json={"recoveryStepToken": step1_tok, "bootstrapSecret": "WrongBootstrapSecret!"},
        )
        assert bad_boot_rec.status_code == 403
        assert bad_boot_rec.get_json()["error"]["code"] == "INVALID_BOOTSTRAP_SECRET"

        step2_resp = oc.post(
            "/api/admin/recovery-complete",
            headers=oh,
            json={"recoveryStepToken": step1_tok, "bootstrapSecret": BOOTSTRAP_SECRET},
        )
        assert step2_resp.status_code == 200
        recovered_tok = step2_resp.get_json()["data"]["ownerSessionToken"]
        assert recovered_tok

        prov_resp = oc.post(
            "/api/admin/provision",
            headers={**oh, "X-Owner-Session-Token": recovered_tok},
            json={"approveProvisioning": True, "bootstrapSecret": BOOTSTRAP_SECRET},
        )
        assert prov_resp.status_code == 201
        assert prov_resp.get_json()["data"]["owner"]["ownerPrincipalId"] == OWNER_PRINCIPAL_ID

        # Once ACTIVE, setup_owner_identity rejects duplicate setup with 409 OWNER_ALREADY_PROVISIONED
        with app.app_context():
            with pytest.raises(email_service.ApiError) as dup_setup:
                setup_owner_identity(
                    get_admin_db_session(),
                    get_db_session(),
                    full_name=OWNER_FULL_NAME,
                    dob=OWNER_DOB,
                    email=OWNER_EMAIL,
                    bootstrap_secret=BOOTSTRAP_SECRET,
                    recovery_answers=RECOVERY_ANSWERS,
                )
            assert dup_setup.value.code == "OWNER_ALREADY_PROVISIONED"
            assert dup_setup.value.status_code == 409
    finally:
        _dispose_app(app)


def test_admin_portal_operations_exports_logout_and_physical_db_separation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify MB-14: complete Admin Portal operations, filters, CSV sanitization, non-owner denial, DB1/DB2 separation, and logout."""
    app = _create_isolated_app(tmp_path, "portal")
    try:
        _setup_pending_owner(app)
        sent_otps = _spy_brevo_owner_otp(monkeypatch)

        # 1. Register & activate Owner
        owner = register_customer_via_http(
            app,
            monkeypatch,
            email=OWNER_EMAIL,
            first_name="Aarav",
            last_name="Platform Owner",
        )
        oc, oh, oa = owner["client"], owner["csrfHeaders"], owner["auth"]
        owner_tok = _obtain_owner_session_token(oc, oh, OWNER_EMAIL, sent_otps)
        admin_h = {"X-Owner-Session-Token": owner_tok}
        assert (
            oc.post(
                "/api/admin/provision",
                headers={**oh, **admin_h},
                json={"approveProvisioning": True, "bootstrapSecret": BOOTSTRAP_SECRET},
            ).status_code
            == 201
        )

        # 2. Register active customer (with formula-injection name) & inactive customer
        active_cust = register_customer_via_http(
            app,
            monkeypatch,
            email="meera.active@example.com",
            first_name="=CMD('calc')",
            last_name="FormulaActive",
        )
        ac, ah, aa = active_cust["client"], active_cust["csrfHeaders"], active_cust["auth"]

        inactive_cust = register_customer_via_http(
            app,
            monkeypatch,
            email="rohan.inactive@example.com",
            first_name="+SUM(1,2)",
            last_name="DormantUser",
        )
        with app.app_context():
            cdb = get_db_session()
            cdb.execute(
                text("UPDATE customers SET is_active = 0 WHERE id = :cid"),
                {"cid": inactive_cust["auth"]["customerId"]},
            )
            cdb.commit()

        # 3. Seed realistic banking activity: deposit, withdrawal, card, ATM tx, transfer, support ticket
        assert (
            oc.post(
                "/api/deposit",
                headers=oh,
                json={
                    "valueDate": "2026-12-24",
                    "entryMode": "auto",
                    "targetAccountNumber": oa["accountNumber"],
                    "targetIfscCode": oa["mockIfscCode"],
                    "denominations": {"2000": 5, "500": 2},
                    "description": "Owner Capital Deposit",
                },
            ).status_code
            == 200
        )
        assert (
            oc.post(
                "/api/withdraw",
                headers=oh,
                json={
                    "valueDate": "2026-12-24",
                    "entryMode": "auto",
                    "accountNumber": oa["accountNumber"],
                    "mockIfscCode": oa["mockIfscCode"],
                    "denominations": {"500": 2},
                    "description": "Owner Petty Cash",
                },
            ).status_code
            == 200
        )
        assert (
            oc.post(
                "/api/transfer",
                headers=oh,
                json={
                    "valueDate": "2026-12-24",
                    "recipientAccountNumber": aa["accountNumber"],
                    "recipientIfscCode": aa["mockIfscCode"],
                    "denominations": {"2000": 2},
                    "description": "Seed Active Customer",
                },
            ).status_code
            == 200
        )

        card_resp = ac.post(
            "/api/cards/apply",
            headers=ah,
            json={"cardCategory": "debit", "pin": "4829", "confirmPin": "4829", "dailyLimitPaise": 5_000_000},
        )
        assert card_resp.status_code == 201
        card_id = card_resp.get_json()["data"]["card"]["id"]

        atm_pin_resp = ac.post(
            "/api/atm/verify-pin",
            headers=ah,
            json={"cardId": card_id, "pin": "4829"},
        )
        assert atm_pin_resp.status_code == 200
        atm_tok = atm_pin_resp.get_json()["data"]["atmSessionToken"]
        assert (
            ac.post(
                "/api/atm/transaction",
                headers=ah,
                json={
                    "cardId": card_id,
                    "atmSessionToken": atm_tok,
                    "transactionType": "withdrawal",
                    "amountPaise": 100_000,
                },
            ).status_code
            == 200
        )

        ticket_resp = ac.post(
            "/api/customer/support-requests",
            headers=ah,
            json={
                "category": "transaction",
                "subject": '=HYPERLINK("https://evil.example","click")',
                "description": "Checking CSV formula injection sanitization in support request export.",
            },
        )
        assert ticket_resp.status_code == 201
        ticket_uid = ticket_resp.get_json()["data"]["requestUid"]

        # 4. Dashboard summary KPIs & dual-DB diagnostics
        dash_resp = oc.get("/api/admin/dashboard", headers=admin_h)
        assert dash_resp.status_code == 200
        dash = dash_resp.get_json()["data"]
        assert dash["total_customers"] == 3
        assert dash["active_customers"] == 2
        assert dash["inactive_customers"] == 1
        assert dash["total_accounts"] == 3
        assert dash["total_cards"] == 1
        assert dash["active_cards"] == 1
        assert dash["deposits_count"] == 1
        assert dash["deposits_paise"] == 1_100_000
        assert dash["withdrawals_count"] == 1
        assert dash["withdrawals_paise"] == 100_000
        assert dash["atm_transactions_count"] == 1
        assert dash["atm_transactions_paise"] == 100_000
        assert dash["money_transfers_count"] == 1
        assert dash["money_transfers_paise"] == 400_000
        assert dash["total_transactions"] == 5  # deposit + withdrawal + transfer_sent + transfer_received + atm_withdrawal
        assert dash["support_requests_total"] == 1
        assert dash["support_requests_open"] == 1
        diag = dash["databaseDiagnostics"]
        assert diag["physicallySeparated"] is True
        assert (
            diag["customerBankingDb"]["databaseInstanceUuid"]
            != diag["ownerAdminSecurityDb"]["databaseInstanceUuid"]
        )

        # 5. Customer directory filtering & detail inspection
        all_custs = oc.get("/api/admin/customers", headers=admin_h).get_json()["data"]["items"]
        assert len(all_custs) == 3

        active_list = oc.get("/api/admin/customers?status=active", headers=admin_h).get_json()["data"]["items"]
        assert len(active_list) == 2

        inactive_list = oc.get("/api/admin/customers?status=inactive", headers=admin_h).get_json()["data"]["items"]
        assert len(inactive_list) == 1
        assert inactive_list[0]["customer_code"] == inactive_cust["auth"]["customerCode"]

        searched = oc.get("/api/admin/customers?search=FormulaActive", headers=admin_h).get_json()["data"]["items"]
        assert len(searched) == 1
        assert searched[0]["id"] == aa["customerId"]

        detail_resp = oc.get(f"/api/admin/customers/{aa['customerId']}", headers=admin_h)
        assert detail_resp.status_code == 200
        detail = detail_resp.get_json()["data"]
        assert detail["customer"]["customer_code"] == aa["customerCode"]
        assert detail["customer"]["age"] is not None
        assert len(detail["cards"]) == 1
        assert len(detail["transactions"]) == 2  # transfer_received + atm_withdrawal
        assert oc.get("/api/admin/customers/999999", headers=admin_h).status_code == 404

        # 6. Transactions filtering & pagination
        page1 = oc.get("/api/admin/transactions?limit=2&offset=0", headers=admin_h).get_json()["data"]
        page2 = oc.get("/api/admin/transactions?limit=2&offset=2", headers=admin_h).get_json()["data"]
        assert page1["total"] == 5
        assert len(page1["items"]) == 2
        assert len(page2["items"]) == 2
        uids1 = {x["transaction_uid"] for x in page1["items"]}
        uids2 = {x["transaction_uid"] for x in page2["items"]}
        assert uids1.isdisjoint(uids2)

        filtered_tx = oc.get(
            "/api/admin/transactions?txType=transfer_sent&status=completed&dateFrom=2026-12-24&dateTo=2026-12-24&search=FormulaActive",
            headers=admin_h,
        ).get_json()["data"]
        assert filtered_tx["total"] == 1
        assert filtered_tx["items"][0]["tx_type"] == "transfer_sent"

        assert oc.get("/api/admin/transactions?limit=0", headers=admin_h).status_code == 400
        assert oc.get("/api/admin/transactions?limit=501", headers=admin_h).status_code == 400
        assert oc.get("/api/admin/transactions?offset=-1", headers=admin_h).status_code == 400
        assert oc.get("/api/admin/transactions?limit=bad", headers=admin_h).status_code == 400

        # 7. Analytics daily / monthly / yearly
        for period in ("daily", "monthly", "yearly"):
            ana_resp = oc.get(f"/api/admin/analytics/{period}", headers=admin_h)
            assert ana_resp.status_code == 200
            ana = ana_resp.get_json()["data"]
            assert ana["period"] == period
            assert len(ana["transactions"]) >= 1
            assert len(ana["registrations"]) >= 1
        assert oc.get("/api/admin/analytics/weekly", headers=admin_h).status_code == 400

        # 8. Support requests, platform audit (DB1), and owner audit (DB2)
        sr_resp = oc.get("/api/admin/support-requests", headers=admin_h)
        assert sr_resp.status_code == 200
        sr_items = sr_resp.get_json()["data"]["items"]
        assert len(sr_items) == 1
        assert sr_items[0]["request_uid"] == ticket_uid

        plat_resp = oc.get("/api/admin/platform-audit", headers=admin_h)
        assert plat_resp.status_code == 200
        plat_actions = {item["action"] for item in plat_resp.get_json()["data"]["items"]}
        assert {
            "customer_registered",
            "cash_deposit_completed",
            "cash_withdrawal_completed",
            "money_transfer_completed",
            "card_applied_and_issued",
            "support_request_created",
        }.issubset(plat_actions)

        own_audit_resp = oc.get("/api/admin/audit", headers=admin_h)
        assert own_audit_resp.status_code == 200
        own_actions = {item["action"] for item in own_audit_resp.get_json()["data"]["items"]}
        assert {
            "owner_terminal_setup_saved",
            "owner_otp_sent_smtp",
            "owner_verification_succeeded",
            "owner_provisioned",
        }.issubset(own_actions)

        # 9. Sanitized CSV downloads across all export types
        for export_type in (
            "customers",
            "transactions",
            "analytics",
            "support_requests",
            "platform_audit",
            "audit",
        ):
            suffix = "&period=daily" if export_type == "analytics" else ""
            exp_resp = oc.get(f"/api/admin/export?type={export_type}{suffix}", headers=admin_h)
            assert exp_resp.status_code == 200, export_type
            assert exp_resp.mimetype == "text/csv"
            assert f'filename="mockstra_{export_type}.csv"' in exp_resp.headers["Content-Disposition"]
            body_text = exp_resp.get_data(as_text=True)
            rows = list(csv.DictReader(io.StringIO(body_text)))
            assert len(rows) >= 1, export_type

            if export_type == "customers":
                first_names = [r["first_name"] for r in rows]
                assert "'=CMD('calc')" in first_names
                assert "'+SUM(1,2)" in first_names
            elif export_type == "transactions":
                counterparties = [r["counterparty_name"] for r in rows if r["counterparty_name"]]
                assert any(val.startswith("'=CMD('calc')") for val in counterparties)
            elif export_type == "support_requests":
                assert rows[0]["subject"].startswith("'=HYPERLINK(")

        # Verify export logged in DB2 owner_audit_logs
        with app.app_context():
            adb = get_admin_db_session()
            export_logs = adb.execute(
                text(
                    "SELECT count(*) FROM owner_audit_logs "
                    "WHERE owner_principal_id = :pid AND action = 'owner_report_export'"
                ),
                {"pid": OWNER_PRINCIPAL_ID},
            ).scalar_one()
            assert export_logs == 6

        # 10. Non-owner authenticated customer denied on EVERY operational route (even with stolen token)
        for method, route in OPERATIONAL_ADMIN_ROUTES:
            r_no_tok = ac.open(route, method=method)
            assert r_no_tok.status_code == 403, route
            assert r_no_tok.get_json()["error"]["code"] == "ADMIN_FORBIDDEN"

            r_with_tok = ac.open(route, method=method, headers=admin_h)
            assert r_with_tok.status_code == 403, route
            assert r_with_tok.get_json()["error"]["code"] == "ADMIN_FORBIDDEN"

        # 11. Physical separation of DB1 and DB2 tables
        with app.app_context():
            db1_tables = set(
                get_db_session()
                .execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
                .scalars()
                .all()
            )
            db2_tables = set(
                get_admin_db_session()
                .execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
                .scalars()
                .all()
            )
            db2_only = {
                "owner_identity",
                "owner_recovery_questions",
                "admin_otp_records",
                "admin_rate_limits",
                "owner_verification_attempts",
                "owner_verification_sessions",
                "owner_audit_logs",
            }
            db1_only = {
                "customers",
                "customer_profiles",
                "customer_accounts",
                "transactions",
                "cards",
                "support_requests",
                "audit_logs",
            }
            assert db2_only.issubset(db2_tables)
            assert db1_tables.isdisjoint(db2_only)
            assert db1_only.issubset(db1_tables)
            assert db2_tables.isdisjoint(db1_only)

        # 12. Admin logout revokes session in DB2 and blocks subsequent operational calls with 401
        logout_resp = oc.post("/api/admin/logout", headers=oh)
        assert logout_resp.status_code == 200
        assert logout_resp.get_json()["data"]["revoked"] is True

        with app.app_context():
            adb = get_admin_db_session()
            active_sess = adb.execute(
                text(
                    "SELECT count(*) FROM owner_verification_sessions "
                    "WHERE owner_principal_id = :pid AND revoked_at IS NULL"
                ),
                {"pid": OWNER_PRINCIPAL_ID},
            ).scalar_one()
            assert active_sess == 0

            logout_logged = adb.execute(
                text(
                    "SELECT count(*) FROM owner_audit_logs "
                    "WHERE owner_principal_id = :pid AND action = 'owner_admin_logout'"
                ),
                {"pid": OWNER_PRINCIPAL_ID},
            ).scalar_one()
            assert logout_logged == 1

        for method, route in OPERATIONAL_ADMIN_ROUTES:
            revoked_call = oc.open(route, method=method, headers=admin_h)
            assert revoked_call.status_code == 401, route
            assert revoked_call.get_json()["error"]["code"] == "OWNER_SESSION_EXPIRED"

        no_header_call = oc.get("/api/admin/dashboard")
        assert no_header_call.status_code == 401
        assert no_header_call.get_json()["error"]["code"] == "OWNER_SESSION_REQUIRED"
    finally:
        _dispose_app(app)


def test_admin_card_account_monitoring_malformed_inputs_and_revoked_owner_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify deactivated account & PIN-blocked card monitoring, IFSC search, malformed JSON guards, and REVOKED gating."""
    app = _create_isolated_app(tmp_path, "mon")
    try:
        _setup_pending_owner(app)
        sent_otps = _spy_brevo_owner_otp(monkeypatch)

        owner = register_customer_via_http(
            app,
            monkeypatch,
            email=OWNER_EMAIL,
            first_name="Aarav",
            last_name="Platform Owner",
        )
        oc, oh = owner["client"], owner["csrfHeaders"]

        # Malformed purpose on /api/admin/verify-otp and non-dict JSON payloads fail with 400 (never 500)
        owner_tok = _obtain_owner_session_token(oc, oh, OWNER_EMAIL, sent_otps)
        bad_purpose = oc.post(
            "/api/admin/verify-otp",
            headers=oh,
            json={"email": OWNER_EMAIL, "otp": "123456", "purpose": "registration"},
        )
        assert bad_purpose.status_code == 400
        assert bad_purpose.get_json()["error"]["code"] == "INVALID_OTP_PURPOSE"

        for route in ("/api/admin/provision", "/api/admin/recovery-verify", "/api/admin/recovery-complete"):
            r_list = oc.post(route, headers={**oh, "X-Owner-Session-Token": owner_tok}, json=["not", "an", "object"])
            assert r_list.status_code == 400, route
            assert r_list.get_json()["error"]["code"] == "INVALID_JSON"

        # Malformed recoveryAnswers entries fail cleanly with 400 RECOVERY_INCOMPLETE (never 500)
        now = datetime.now(timezone.utc)
        with app.app_context():
            adb = get_admin_db_session()
            for idx in range(10):
                adb.execute(
                    text(
                        """
                        INSERT INTO admin_otp_records (
                            owner_principal_id, email_hmac, email_masked, purpose, otp_hash,
                            status, expires_at, resend_available_at, delivery_status, created_at
                        )
                        VALUES (
                            :pid, 'hmac', 'ow***@example.com', 'owner_verification', :ohash,
                            'invalidated', :exp, :res, 'smtp_accepted', :cr
                        )
                        """
                    ),
                    {
                        "pid": OWNER_PRINCIPAL_ID,
                        "ohash": f"salt$mon{idx}",
                        "exp": (now + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                        "res": (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                        "cr": now.strftime("%Y-%m-%dT00:00:01.000Z"),
                    },
                )
            adb.commit()

        for bad_answers in (["bad"], [{"questionNumber": "abc", "answer": "x"}]):
            r_bad_ans = oc.post("/api/admin/recovery-verify", headers=oh, json={"recoveryAnswers": bad_answers})
            assert r_bad_ans.status_code == 400
            assert r_bad_ans.get_json()["error"]["code"] == "RECOVERY_INCOMPLETE"

        assert (
            oc.post(
                "/api/admin/provision",
                headers={**oh, "X-Owner-Session-Token": owner_tok},
                json={"approveProvisioning": True, "bootstrapSecret": BOOTSTRAP_SECRET},
            ).status_code
            == 201
        )

        # Register customer with a PIN-blocked card and deactivated account
        cust = register_customer_via_http(
            app,
            monkeypatch,
            email="card.monitor@example.com",
            first_name="Kavya",
            last_name="Monitor",
        )
        cc, ch, ca = cust["client"], cust["csrfHeaders"], cust["auth"]
        card_resp = cc.post(
            "/api/cards/apply",
            headers=ch,
            json={"cardCategory": "debit", "pin": "2468", "confirmPin": "2468", "dailyLimitPaise": 2_000_000},
        )
        assert card_resp.status_code == 201
        card_id = card_resp.get_json()["data"]["card"]["id"]

        # Trigger 3 consecutive ATM PIN failures to lock card (blocked_pin)
        for _ in range(3):
            pin_fail = cc.post("/api/atm/verify-pin", headers=ch, json={"cardId": card_id, "pin": "9999"})
            assert pin_fail.status_code in {401, 403}

        # Deactivate customer's bank account
        assert (
            cc.post(
                "/api/customer/account-status",
                headers=ch,
                json={"action": "deactivate", "reason": "Testing admin account monitoring"},
            ).status_code
            == 200
        )

        admin_h = {"X-Owner-Session-Token": owner_tok}
        dash = oc.get("/api/admin/dashboard", headers=admin_h).get_json()["data"]
        assert dash["total_accounts"] == 2
        assert dash["active_accounts"] == 1
        assert dash["total_cards"] == 1
        assert dash["active_cards"] == 0
        assert dash["deactivated_cards"] == 1
        assert dash["blocked_pin_cards"] == 1

        # Search by IFSC finds the customer and reports deactivated account status
        by_ifsc = oc.get(
            f"/api/admin/customers?search={ca['mockIfscCode']}",
            headers=admin_h,
        ).get_json()["data"]["items"]
        assert len(by_ifsc) == 1
        assert by_ifsc[0]["mock_ifsc_code"] == ca["mockIfscCode"]
        assert by_ifsc[0]["status"] == "deactivated"

        detail = oc.get(f"/api/admin/customers/{ca['customerId']}", headers=admin_h).get_json()["data"]
        assert detail["customer"]["account_status"] == "deactivated"
        assert detail["customer"]["mock_ifsc_code"] == ca["mockIfscCode"]
        assert len(detail["cards"]) == 1
        assert detail["cards"][0]["status"] == "blocked_pin"
        assert detail["cards"][0]["consecutive_pin_failures"] == 3

        # Revoking Owner in DB2 fails closed everywhere with 403 OWNER_REVOKED
        with app.app_context():
            adb = get_admin_db_session()
            adb.execute(text("UPDATE owner_identity SET status = 'REVOKED' WHERE id = 1"))
            adb.commit()

        assert oc.get("/api/admin/access-status").get_json()["error"]["code"] == "OWNER_REVOKED"
        assert oc.get("/api/admin/dashboard", headers=admin_h).status_code == 403
        with app.app_context():
            with pytest.raises(email_service.ApiError) as rev_err:
                setup_owner_identity(
                    get_admin_db_session(),
                    get_db_session(),
                    full_name=OWNER_FULL_NAME,
                    dob=OWNER_DOB,
                    email=OWNER_EMAIL,
                    bootstrap_secret=BOOTSTRAP_SECRET,
                )
            assert rev_err.value.code == "OWNER_REVOKED"
    finally:
        _dispose_app(app)


def test_bootstrap_secret_hardening_expired_session_idempotency_and_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Verify PII/DOB/weak Bootstrap Secret rejection, expired OTP session block, rollback safety, and no secret logs."""
    app = _create_isolated_app(tmp_path, "hardening")
    try:
        with app.app_context():
            adb = get_admin_db_session()
            cdb = get_db_session()
            for bad_secret in (
                "short!1A",
                "  VaultShield#2026!  ",
                "alllowercase1234!",
                "Password@2026Strong",
                "MockstraBank#2026",
                "AaravVault#2026!",
                "Vault#19970815!",
                "Vault#15081997!",
                "Vault#1997-08-15!",
            ):
                with pytest.raises(email_service.ApiError) as err:
                    setup_owner_identity(
                        adb,
                        cdb,
                        full_name=OWNER_FULL_NAME,
                        dob=OWNER_DOB,
                        email=OWNER_EMAIL,
                        bootstrap_secret=bad_secret,
                        recovery_answers=RECOVERY_ANSWERS,
                    )
                assert err.value.code == "WEAK_BOOTSTRAP_SECRET"
                assert err.value.status_code == 400

            with pytest.raises(email_service.ApiError) as email_err:
                setup_owner_identity(
                    adb,
                    cdb,
                    full_name=OWNER_FULL_NAME,
                    dob=OWNER_DOB,
                    email="kiran.rao@mockstra.local",
                    bootstrap_secret="KiranVault#2026!",
                    recovery_answers=RECOVERY_ANSWERS,
                )
            assert email_err.value.code == "WEAK_BOOTSTRAP_SECRET"
            assert email_err.value.status_code == 400

        # Valid strong secret succeeds cleanly
        strong_secret = "CedarFortress#8901!"
        with app.app_context():
            setup_owner_identity(
                get_admin_db_session(),
                get_db_session(),
                full_name=OWNER_FULL_NAME,
                dob=OWNER_DOB,
                email=OWNER_EMAIL,
                bootstrap_secret=strong_secret,
                principal_id="MOWN-HARDEN-0001",
                recovery_answers=RECOVERY_ANSWERS,
            )

        sent_otps = _spy_brevo_owner_otp(monkeypatch)
        owner = register_customer_via_http(
            app,
            monkeypatch,
            email=OWNER_EMAIL,
            first_name="Aarav",
            last_name="Platform Owner",
        )
        oc, oh = owner["client"], owner["csrfHeaders"]
        tok1 = _obtain_owner_session_token(oc, oh, OWNER_EMAIL, sent_otps)

        # Backdate Owner verification session expiry -> provisioning MUST reject with 401 OWNER_SESSION_EXPIRED
        with app.app_context():
            adb = get_admin_db_session()
            adb.execute(text("UPDATE owner_verification_sessions SET expires_at = '2020-01-01T00:00:00.000Z'"))
            adb.commit()

        exp_resp = oc.post(
            "/api/admin/provision",
            headers={**oh, "X-Owner-Session-Token": tok1},
            json={"approveProvisioning": True, "bootstrapSecret": strong_secret},
        )
        assert exp_resp.status_code == 401
        assert exp_resp.get_json()["error"]["code"] == "OWNER_SESSION_EXPIRED"

        # Obtain fresh token, verify atomic rollback when _record_admin_audit fails before commit
        with app.app_context():
            adb = get_admin_db_session()
            adb.execute(text("UPDATE admin_otp_records SET resend_available_at = '2020-01-01T00:00:00.000Z'"))
            adb.commit()
        tok2 = _obtain_owner_session_token(oc, oh, OWNER_EMAIL, sent_otps)

        orig_audit = owner_service._record_admin_audit

        def _boom(*args, **kwargs):
            raise RuntimeError("simulated disk failure during provision commit")

        monkeypatch.setattr(owner_service, "_record_admin_audit", _boom)
        with monkeypatch.context() as mp:
            mp.setitem(app.config, "PROPAGATE_EXCEPTIONS", False)
            rb_resp = oc.post(
                "/api/admin/provision",
                headers={**oh, "X-Owner-Session-Token": tok2},
                json={"approveProvisioning": True, "bootstrapSecret": strong_secret},
            )
        assert rb_resp.status_code == 500
        monkeypatch.setattr(owner_service, "_record_admin_audit", orig_audit)

        with app.app_context():
            row = get_admin_db_session().execute(
                text("SELECT status, mapped_customer_id FROM owner_identity WHERE id = 1")
            ).mappings().one()
            assert row["status"] == "pending_provisioning"
            assert row["mapped_customer_id"] is None

        # Normal provision succeeds once, repeated call rejects cleanly
        ok_resp = oc.post(
            "/api/admin/provision",
            headers={**oh, "X-Owner-Session-Token": tok2},
            json={"approveProvisioning": True, "bootstrapSecret": strong_secret},
        )
        assert ok_resp.status_code == 201
        dup_resp = oc.post(
            "/api/admin/provision",
            headers={**oh, "X-Owner-Session-Token": tok2},
            json={"approveProvisioning": True, "bootstrapSecret": strong_secret},
        )
        assert dup_resp.status_code == 409
        assert dup_resp.get_json()["error"]["code"] == "OWNER_ALREADY_PROVISIONED"

        # Zero secret / OTP leakage in caplog or DB2 audit logs
        for sensitive in [strong_secret, *(c["otp_code"] for c in sent_otps)]:
            assert sensitive not in caplog.text
        with app.app_context():
            audits = get_admin_db_session().execute(text("SELECT metadata_json FROM owner_audit_logs")).scalars().all()
            for m in audits:
                assert strong_secret not in str(m or "")
    finally:
        _dispose_app(app)


def test_session_status_persists_across_reload_and_fails_closed_for_non_owner_or_revoked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify /api/admin/session-status validates DB2 session persistence across reload and fails closed on revoke/non-owner."""
    app = _create_isolated_app(tmp_path, "sess_status")
    try:
        _setup_pending_owner(app)
        sent_otps = _spy_brevo_owner_otp(monkeypatch)

        non_owner = register_customer_via_http(
            app,
            monkeypatch,
            email="nonowner.sess@example.com",
            first_name="Non",
            last_name="Owner",
        )
        owner = register_customer_via_http(
            app,
            monkeypatch,
            email=OWNER_EMAIL,
            first_name="Aarav",
            last_name="Platform Owner",
        )
        oc, oh = owner["client"], owner["csrfHeaders"]

        # Unauthenticated / missing header / non-owner all fail closed
        assert oc.get("/api/admin/session-status").status_code == 401
        assert oc.get("/api/admin/session-status").get_json()["error"]["code"] == "OWNER_SESSION_REQUIRED"
        assert non_owner["client"].get("/api/admin/session-status").status_code == 403

        # Verify OTP -> valid pending session
        owner_tok = _obtain_owner_session_token(oc, oh, OWNER_EMAIL, sent_otps)
        pending_status = oc.get("/api/admin/session-status", headers={"X-Owner-Session-Token": owner_tok})
        assert pending_status.status_code == 200
        assert pending_status.get_json()["data"]["active"] is True
        assert pending_status.get_json()["data"]["setupRequired"] is True

        # Complete provisioning -> same token stays valid and now reports provisioned=True
        prov = oc.post(
            "/api/admin/provision",
            headers={**oh, "X-Owner-Session-Token": owner_tok},
            json={"approveProvisioning": True, "bootstrapSecret": BOOTSTRAP_SECRET},
        )
        assert prov.status_code == 201
        active_status = oc.get("/api/admin/session-status", headers={"X-Owner-Session-Token": owner_tok})
        assert active_status.status_code == 200
        assert active_status.get_json()["data"] == {
            "active": True,
            "provisioned": True,
            "setupRequired": False,
            "ownerPrincipalId": OWNER_PRINCIPAL_ID,
        }

        # Non-owner cannot use stolen owner session token
        stolen = non_owner["client"].get("/api/admin/session-status", headers={"X-Owner-Session-Token": owner_tok})
        assert stolen.status_code == 403
        assert stolen.get_json()["error"]["code"] == "ADMIN_FORBIDDEN"

        # Logout revokes DB2 session -> /api/admin/session-status rejects with 401 OWNER_SESSION_EXPIRED
        assert oc.post("/api/admin/logout", headers=oh).status_code == 200
        after_logout = oc.get("/api/admin/session-status", headers={"X-Owner-Session-Token": owner_tok})
        assert after_logout.status_code == 401
        assert after_logout.get_json()["error"]["code"] == "OWNER_SESSION_EXPIRED"
    finally:
        _dispose_app(app)
