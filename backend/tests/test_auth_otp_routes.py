"""Comprehensive backend pytest suite for auth, Brevo SMTP OTP controls, BLOBs, and recovery."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
import smtplib

import pytest
from sqlalchemy import select

from app.extensions import get_db_session
from app.models import Customer, CustomerDocument, EmailVerificationOtp
from app.services import email_service, otp_service
from tests.conftest import make_test_png_bytes, register_customer_via_http


def test_brevo_smtp_driver_starttls_and_error_handling(app, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify send_otp_via_brevo_smtp enforces Port 587 STARTTLS, real EmailMessage, and no fake success."""
    smtp_calls: list[dict] = []

    class FakeSmtp:
        def __init__(self, host: str, port: int, timeout: int = 15):
            smtp_calls.append({"host": host, "port": port, "ehlo": 0, "starttls": False, "login": None, "msg": None})

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def ehlo(self):
            smtp_calls[-1]["ehlo"] += 1

        def starttls(self, context=None):
            smtp_calls[-1]["starttls"] = True

        def login(self, user: str, pwd: str):
            smtp_calls[-1]["login"] = (user, pwd)

        def send_message(self, msg):
            smtp_calls[-1]["msg"] = msg
            return {}

    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)

    app.config["SMTP_USERNAME"] = "brevo-login@smtp-brevo.com"
    app.config["SMTP_PASSWORD"] = "mock-smtp-key-for-unit-test"
    app.config["SMTP_SENDER_EMAIL"] = "noreply@mockstra-sim.local"

    with app.app_context():
        email_service.send_otp_via_brevo_smtp(
            recipient_email="user@example.com",
            otp_code="739204",
            purpose="registration",
        )
        assert len(smtp_calls) == 1
        call = smtp_calls[0]
        assert call["host"] == "smtp-relay.brevo.com"
        assert call["port"] == 587
        assert call["starttls"] is True
        assert call["ehlo"] >= 2
        assert call["login"][0] == "brevo-login@smtp-brevo.com"
        sent_msg = call["msg"]
        assert sent_msg["Subject"] == "Mockstra Bank — Your Email Verification OTP"
        body = sent_msg.get_content()
        assert "739204" in body
        assert "5 minutes" in body

    # Simulate SMTP refusal -> must raise EMAIL_DELIVERY_FAILED without fabricating success
    class FailingSmtp(FakeSmtp):
        def login(self, user: str, pwd: str):
            raise smtplib.SMTPAuthenticationError(535, b"Bad credentials")

    monkeypatch.setattr(smtplib, "SMTP", FailingSmtp)
    client = app.test_client()
    fail_resp = client.post(
        "/api/email/send-otp",
        json={"email": "fail.smtp@example.com", "purpose": "registration"},
    )
    assert fail_resp.status_code == 502
    assert fail_resp.get_json()["error"]["code"] == "EMAIL_DELIVERY_FAILED"


def test_otp_lifecycle_cooldown_attempts_expiry_reuse_and_email_change(
    app, client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enforce 60s cooldown, max 5 attempts, expiry rejection, single use, and email change invalidation."""
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    codes: list[str] = []
    orig_gen = otp_service.generate_secure_otp

    def _spy(length: int = 6) -> str:
        c = orig_gen(length)
        codes.append(c)
        return c

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy)

    draft_resp = client.post("/api/auth/session", json={})
    reg_token = draft_resp.get_json()["data"]["registrationSessionToken"]

    # First OTP accepted
    r1 = client.post(
        "/api/email/send-otp",
        json={"email": "otp.rules@example.com", "purpose": "registration", "registrationSessionToken": reg_token},
    )
    assert r1.status_code == 200
    assert r1.get_json()["data"]["resendCooldownSeconds"] == 60

    # Immediate resend blocked by 60s cooldown
    r_cool = client.post(
        "/api/email/send-otp",
        json={"email": "otp.rules@example.com", "purpose": "registration", "registrationSessionToken": reg_token},
    )
    assert r_cool.status_code == 429
    assert r_cool.get_json()["error"]["code"] == "OTP_COOLDOWN"

    # Expired OTP rejected cleanly
    with app.app_context():
        db = get_db_session()
        otp_row = db.execute(
            select(EmailVerificationOtp).where(EmailVerificationOtp.email == "otp.rules@example.com")
        ).scalar_one()
        otp_row.expires_at = (datetime.now(timezone.utc) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        otp_row.resend_available_at = (datetime.now(timezone.utc) - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        db.commit()

    r_exp = client.post(
        "/api/email/verify-otp",
        json={"email": "otp.rules@example.com", "otp": codes[0], "purpose": "registration", "registrationSessionToken": reg_token},
    )
    assert r_exp.status_code == 400
    assert r_exp.get_json()["error"]["code"] == "OTP_EXPIRED"

    # Issue a second OTP -> should invalidate first and allow verification
    r2 = client.post(
        "/api/email/send-otp",
        json={"email": "otp.rules@example.com", "purpose": "registration", "registrationSessionToken": reg_token},
    )
    assert r2.status_code == 200

    # 5 wrong attempts exhaust the second OTP
    for i in range(5):
        wrong = "000000" if codes[-1] != "000000" else "999999"
        v_bad = client.post(
            "/api/email/verify-otp",
            json={"email": "otp.rules@example.com", "otp": wrong, "purpose": "registration", "registrationSessionToken": reg_token},
        )
        assert v_bad.status_code == 400
        assert v_bad.get_json()["error"]["code"] == "INVALID_OTP"
        assert v_bad.get_json()["error"]["details"]["attemptsRemaining"] == 4 - i

    v_exhaust = client.post(
        "/api/email/verify-otp",
        json={"email": "otp.rules@example.com", "otp": codes[-1], "purpose": "registration", "registrationSessionToken": reg_token},
    )
    assert v_exhaust.status_code == 429
    assert v_exhaust.get_json()["error"]["code"] == "OTP_EXHAUSTED"

    # Bypass cooldown for third OTP and verify single-use + email-change invalidation
    with app.app_context():
        db = get_db_session()
        latest = db.execute(
            select(EmailVerificationOtp).where(EmailVerificationOtp.email == "otp.rules@example.com").order_by(EmailVerificationOtp.id.desc()).limit(1)
        ).scalar_one()
        latest.resend_available_at = (datetime.now(timezone.utc) - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        db.commit()

    r3 = client.post(
        "/api/email/send-otp",
        json={"email": "otp.rules@example.com", "purpose": "registration", "registrationSessionToken": reg_token},
    )
    assert r3.status_code == 200

    v_ok = client.post(
        "/api/email/verify-otp",
        json={"email": "otp.rules@example.com", "otp": codes[-1], "purpose": "registration", "registrationSessionToken": reg_token},
    )
    assert v_ok.status_code == 200

    # Reusing already verified OTP fails
    v_reuse = client.post(
        "/api/email/verify-otp",
        json={"email": "otp.rules@example.com", "otp": codes[-1], "purpose": "registration", "registrationSessionToken": reg_token},
    )
    assert v_reuse.status_code == 400
    assert v_reuse.get_json()["error"]["code"] == "OTP_REUSED"

    # Attempting to register with a different unverified email fails cleanly
    bad_reg = client.post(
        "/api/auth/register",
        json={
            "registrationSessionToken": reg_token,
            "firstName": "Kiran",
            "lastName": "Rao",
            "gender": "Female",
            "dateOfBirth": "1998-01-10",
            "email": "changed.email@example.com",
            "currentAddress": {
                "houseNumber": "1",
                "streetArea": "1st Main",
                "city": "Pune",
                "district": "Pune",
                "state": "Maharashtra",
            },
            "sameAsCurrentAddress": True,
            "signatureType": "type",
            "signatureTypedText": "Kiran Rao",
            "password": "StrongPass!2026",
            "confirmPassword": "StrongPass!2026",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "School"},
                {"questionNumber": 2, "answer": "Hero"},
                {"questionNumber": 3, "answer": "Friend"},
            ],
        },
    )
    assert bad_reg.status_code == 400
    assert bad_reg.get_json()["error"]["code"] == "EMAIL_NOT_VERIFIED"


def test_registration_blobs_profile_isolation_csrf_and_session_lifecycle(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify separate photo/PDF BLOBs, CSRF guards, cross-customer isolation, login/logout, and password reset."""
    u1 = register_customer_via_http(
        app,
        monkeypatch,
        email="blobs.one@example.com",
        first_name="Priya",
        last_name="Menon",
        gender="Prefer not to say / Not specified",
        with_photo=True,
        with_pdf=True,
    )
    u2 = register_customer_via_http(
        app,
        monkeypatch,
        email="blobs.two@example.com",
        first_name="Dev",
        last_name="Kapoor",
        gender="Male",
    )

    c1 = u1["client"]
    h1 = u1["csrfHeaders"]
    c2 = u2["client"]

    prof_resp = c1.get("/api/customer/profile")
    assert prof_resp.status_code == 200
    prof = prof_resp.get_json()["data"]
    assert prof["profilePhotoUrl"].startswith("/api/customer/documents/")
    assert prof["pdfAttachment"] is not None
    photo_id = int(prof["profilePhotoUrl"].rsplit("/", 1)[-1])
    pdf_id = prof["pdfAttachment"]["id"]
    assert photo_id != pdf_id

    # Owner can fetch raw PNG & PDF BLOBs; other customer gets 404
    assert c1.get(f"/api/customer/documents/{photo_id}").status_code == 200
    assert c1.get(f"/api/customer/documents/{pdf_id}").mimetype == "application/pdf"
    assert c2.get(f"/api/customer/documents/{photo_id}").status_code == 404
    assert c2.get(f"/api/customer/documents/{pdf_id}").status_code == 404

    # Mutating route without X-CSRF-Token returns 403 CSRF_INVALID
    no_csrf = c1.put("/api/customer/profile", json={"mobileNumber": "+919111222333"})
    assert no_csrf.status_code == 403
    assert no_csrf.get_json()["error"]["code"] == "CSRF_INVALID"

    # With CSRF token updates cleanly & /api/auth/me rotates CSRF on SPA reload
    upd = c1.put(
        "/api/customer/profile",
        headers=h1,
        json={"mobileNumber": "+919111222333", "sameAsCurrentAddress": True},
    )
    assert upd.status_code == 200
    assert upd.get_json()["data"]["mobileNumber"] == "+919111222333"

    me_resp = c1.get("/api/auth/me")
    assert me_resp.status_code == 200
    rotated_csrf = {"X-CSRF-Token": me_resp.get_json()["data"]["csrfToken"]}

    # Logout revokes session server-side
    out_resp = c1.post("/api/auth/logout", headers=rotated_csrf)
    assert out_resp.status_code == 200
    assert c1.get("/api/customer/profile").status_code == 401

    # Sign in with wrong password -> 401; valid password -> new cookie + CSRF
    bad_login = c1.post("/api/auth/login", json={"email": u1["email"], "password": "WrongPassword1!"})
    assert bad_login.status_code == 401

    good_login = c1.post("/api/auth/login", json={"email": u1["email"], "password": u1["password"]})
    assert good_login.status_code == 200
    new_csrf = {"X-CSRF-Token": good_login.get_json()["data"]["csrfToken"]}
    assert c1.get("/api/customer/profile").status_code == 200

    # Simulate daily forgot-password OTP exhaustion -> recovery questions fallback unlocks
    with app.app_context():
        db = get_db_session()
        cust = db.execute(select(Customer).where(Customer.email == u1["email"])).scalar_one()
        limit = int(app.config.get("OTP_DAILY_LIMIT_PER_EMAIL", 10))
        for idx in range(limit):
            db.add(
                EmailVerificationOtp(
                    email=u1["email"],
                    purpose="forgot_password",
                    customer_id=cust.id,
                    otp_hash=f"salt$hash{idx}",
                    status="invalidated",
                    expires_at="2099-01-01T00:00:00.000Z",
                    resend_available_at="2020-01-01T00:00:00.000Z",
                    delivery_status="smtp_accepted",
                )
            )
        db.commit()

    fp_opts = c1.post("/api/auth/forgot-password", json={"email": u1["email"]})
    assert fp_opts.status_code == 200
    assert fp_opts.get_json()["data"]["fallbackAvailable"] is True

    # Non-existent email returns same structure without enumerating registration status
    fp_unknown = c1.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert fp_unknown.status_code == 200
    assert fp_unknown.get_json()["data"]["fallbackAvailable"] is False

    # Wrong recovery answer fails
    reset_bad = c1.post(
        "/api/auth/reset-password",
        json={
            "email": u1["email"],
            "verificationMode": "recovery_questions",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "Wrong School"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
            "newPassword": "UpdatedStrong!2026",
            "confirmPassword": "UpdatedStrong!2026",
        },
    )
    assert reset_bad.status_code == 400
    assert reset_bad.get_json()["error"]["code"] == "RECOVERY_ANSWERS_INVALID"

    # Normalized whitespace/casing passes and revokes ALL prior active sessions
    reset_ok = c1.post(
        "/api/auth/reset-password",
        json={
            "email": u1["email"],
            "verificationMode": "recovery_questions",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "  st   xavier HIGH "},
                {"questionNumber": 2, "answer": "spider-man"},
                {"questionNumber": 3, "answer": "vikram"},
            ],
            "newPassword": "UpdatedStrong!2026",
            "confirmPassword": "UpdatedStrong!2026",
        },
    )
    assert reset_ok.status_code == 200
    assert c1.get("/api/customer/profile").status_code == 401

    # Upload invalid MIME disguised as .png should reject
    login_after = c1.post("/api/auth/login", json={"email": u1["email"], "password": "UpdatedStrong!2026"})
    assert login_after.status_code == 200
    csrf_after = {"X-CSRF-Token": login_after.get_json()["data"]["csrfToken"]}
    bad_png = c1.post(
        "/api/customer/documents",
        headers=csrf_after,
        data={"docCategory": "profile_photo", "file": (io.BytesIO(b"not-a-png"), "fake.png")},
        content_type="multipart/form-data",
    )
    assert bad_png.status_code == 400
    assert bad_png.get_json()["error"]["code"] == "INVALID_FILE_SIGNATURE"
    # suppress unused unused var warning cleanly
    assert new_csrf and make_test_png_bytes() and CustomerDocument


def test_forgot_password_confirm_then_reset_single_use(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Issue 3 flow: customer-bound OTP -> Confirm issues short-lived resetToken -> DONE consumes resetToken once."""
    from sqlalchemy import text

    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    codes: list[str] = []
    orig_gen = otp_service.generate_secure_otp

    def _spy(length: int = 6) -> str:
        c = orig_gen(length)
        codes.append(c)
        return c

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy)

    u = register_customer_via_http(app, monkeypatch, email="forgot.otp@example.com", first_name="Asha")
    u_other = register_customer_via_http(app, monkeypatch, email="other.otp@example.com", first_name="Vikram")
    client = u["client"]

    # Non-enumerating: unregistered email returns neutral 200 without invoking Brevo SMTP
    smtp_calls_unreg: list[str] = []
    monkeypatch.setattr(
        otp_service,
        "send_otp_via_brevo_smtp",
        lambda **kwargs: smtp_calls_unreg.append(kwargs["recipient_email"]),
    )
    unreg = client.post("/api/email/send-otp", json={"email": "missing.user@example.com", "purpose": "forgot_password"})
    assert unreg.status_code == 200
    assert smtp_calls_unreg == []
    unreg_opts = client.post("/api/auth/forgot-password", json={"email": "missing.user@example.com"})
    assert unreg_opts.status_code == 200
    assert unreg_opts.get_json()["data"]["fallbackAvailable"] is False
    assert unreg_opts.get_json()["data"]["questions"] == []

    sent = client.post("/api/email/send-otp", json={"email": u["email"], "purpose": "forgot_password"})
    assert sent.status_code == 200

    # UI Confirm button consumes /api/email/verify-otp once and returns customer-bound resetToken
    confirm = client.post(
        "/api/email/verify-otp",
        json={"email": u["email"], "otp": codes[-1], "purpose": "forgot_password"},
    )
    assert confirm.status_code == 200
    confirm_data = confirm.get_json()["data"]
    assert confirm_data["verified"] is True
    reset_token = confirm_data["resetToken"]
    assert reset_token
    assert confirm_data["resetTokenExpiresInSeconds"] == 900

    # OTP is bound to customer_id in SQLite
    with app.app_context():
        db = get_db_session()
        otp_row = db.execute(
            select(EmailVerificationOtp)
            .where(EmailVerificationOtp.email == u["email"], EmailVerificationOtp.purpose == "forgot_password")
            .order_by(EmailVerificationOtp.id.desc())
            .limit(1)
        ).scalar_one()
        assert otp_row.customer_id == u["auth"]["customerId"]
        assert otp_row.status == "verified"

    # Calling /api/email/verify-otp again with the consumed OTP is rejected
    second_confirm = client.post(
        "/api/email/verify-otp",
        json={"email": u["email"], "otp": codes[-1], "purpose": "forgot_password"},
    )
    assert second_confirm.status_code == 400
    assert second_confirm.get_json()["error"]["code"] == "OTP_REUSED"

    # Missing, invalid, and cross-customer resetToken errors
    missing_auth = client.post(
        "/api/auth/reset-password",
        json={
            "email": u["email"],
            "verificationMode": "otp",
            "newPassword": "FreshResetPass!2026",
            "confirmPassword": "FreshResetPass!2026",
        },
    )
    assert missing_auth.status_code == 401
    assert missing_auth.get_json()["error"]["code"] == "RESET_AUTH_MISSING"

    invalid_auth = client.post(
        "/api/auth/reset-password",
        json={
            "email": u["email"],
            "verificationMode": "otp",
            "resetToken": "tampered-invalid-reset-token",
            "newPassword": "FreshResetPass!2026",
            "confirmPassword": "FreshResetPass!2026",
        },
    )
    assert invalid_auth.status_code == 400
    assert invalid_auth.get_json()["error"]["code"] == "RESET_AUTH_INVALID"

    cross_cust = client.post(
        "/api/auth/reset-password",
        json={
            "email": u_other["email"],
            "verificationMode": "otp",
            "resetToken": reset_token,
            "newPassword": "FreshResetPass!2026",
            "confirmPassword": "FreshResetPass!2026",
        },
    )
    assert cross_cust.status_code == 403
    assert cross_cust.get_json()["error"]["code"] == "RESET_AUTH_CUSTOMER_MISMATCH"

    # Policy rejection & password mismatch do not consume valid resetToken
    weak_pw = client.post(
        "/api/auth/reset-password",
        json={
            "email": u["email"],
            "verificationMode": "otp",
            "resetToken": reset_token,
            "newPassword": "short",
            "confirmPassword": "short",
        },
    )
    assert weak_pw.status_code == 422

    mismatch_pw = client.post(
        "/api/auth/reset-password",
        json={
            "email": u["email"],
            "verificationMode": "otp",
            "resetToken": reset_token,
            "newPassword": "FreshResetPass!2026",
            "confirmPassword": "DifferentPass!2026",
        },
    )
    assert mismatch_pw.status_code == 422

    # Submitting new password with resetToken succeeds WITHOUT requiring consumed 6-digit otp
    reset_ok = client.post(
        "/api/auth/reset-password",
        json={
            "email": u["email"],
            "verificationMode": "otp",
            "resetToken": reset_token,
            "newPassword": "FreshResetPass!2026",
            "confirmPassword": "FreshResetPass!2026",
        },
    )
    assert reset_ok.status_code == 200

    # Replaying /api/auth/reset-password with the same resetToken is blocked
    replay = client.post(
        "/api/auth/reset-password",
        json={
            "email": u["email"],
            "verificationMode": "otp",
            "resetToken": reset_token,
            "newPassword": "AnotherPass!2026",
            "confirmPassword": "AnotherPass!2026",
        },
    )
    assert replay.status_code == 400
    assert replay.get_json()["error"]["code"] == "RESET_AUTH_REUSED"

    # Old password fails, new password works
    assert client.post("/api/auth/login", json={"email": u["email"], "password": u["password"]}).status_code == 401
    assert client.post("/api/auth/login", json={"email": u["email"], "password": "FreshResetPass!2026"}).status_code == 200

    # Expired resetToken returns RESET_AUTH_EXPIRED cleanly
    with app.app_context():
        db = get_db_session()
        otp_row = db.execute(
            select(EmailVerificationOtp)
            .where(EmailVerificationOtp.email == u["email"], EmailVerificationOtp.purpose == "forgot_password")
            .order_by(EmailVerificationOtp.id.desc())
            .limit(1)
        ).scalar_one()
        otp_row.resend_available_at = "2020-01-01T00:00:00.000Z"
        db.commit()

    assert client.post("/api/email/send-otp", json={"email": u["email"], "purpose": "forgot_password"}).status_code == 200
    confirm2 = client.post("/api/email/verify-otp", json={"email": u["email"], "otp": codes[-1], "purpose": "forgot_password"})
    exp_token = confirm2.get_json()["data"]["resetToken"]
    with app.app_context():
        db = get_db_session()
        db.execute(text("UPDATE password_reset_authorizations SET expires_at = '2020-01-01T00:00:00.000Z'"))
        db.commit()
    exp_resp = client.post(
        "/api/auth/reset-password",
        json={
            "email": u["email"],
            "verificationMode": "otp",
            "resetToken": exp_token,
            "newPassword": "ThirdResetPass!2026",
            "confirmPassword": "ThirdResetPass!2026",
        },
    )
    assert exp_resp.status_code == 400
    assert exp_resp.get_json()["error"]["code"] == "RESET_AUTH_EXPIRED"


def test_login_lockout_expiry_isolation_and_password_reset_unlock(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Issue 2: 5-attempt lockout, active lock rejection w/ remaining time, expiry reset, and customer-scoped unlock via password reset."""
    from app.models.customer import SecurityRateLimit

    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    codes: list[str] = []
    orig_gen = otp_service.generate_secure_otp

    def _spy(length: int = 6) -> str:
        c = orig_gen(length)
        codes.append(c)
        return c

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy)

    ua = register_customer_via_http(app, monkeypatch, email="lock.a@example.com", first_name="Alpha")
    ub = register_customer_via_http(app, monkeypatch, email="lock.b@example.com", first_name="Beta")
    ca, cb = ua["client"], ub["client"]

    # 2 wrong attempts followed by 1 valid login resets failed_login_count to 0
    for _ in range(2):
        r = ca.post("/api/auth/login", json={"email": ua["email"], "password": "WrongPassword!99"})
        assert r.status_code == 401
    ok_a = ca.post("/api/auth/login", json={"email": ua["email"], "password": ua["password"]})
    assert ok_a.status_code == 200
    with app.app_context():
        db = get_db_session()
        cust_a = db.execute(select(Customer).where(Customer.email == ua["email"])).scalar_one()
        assert cust_a.failed_login_count == 0
        assert cust_a.login_locked_until is None

    # 4 failed attempts return 401; 5th failed attempt activates 15-minute lockout (429)
    for idx in range(4):
        bad = ca.post("/api/auth/login", json={"email": ua["email"], "password": "WrongPassword!99"})
        assert bad.status_code == 401
        assert bad.get_json()["error"]["details"]["attemptsRemaining"] == 4 - idx

    fifth = ca.post("/api/auth/login", json={"email": ua["email"], "password": "WrongPassword!99"})
    assert fifth.status_code == 429
    assert fifth.get_json()["error"]["code"] == "RATE_LIMITED"

    # Active lockout rejects even the RIGHT password with retryAfterSeconds and remaining time in message
    while_locked = ca.post("/api/auth/login", json={"email": ua["email"], "password": ua["password"]})
    assert while_locked.status_code == 429
    wl_err = while_locked.get_json()["error"]
    assert wl_err["details"]["retryAfterSeconds"] > 0
    assert "Try again in" in wl_err["message"]

    # Lock Customer B too, so we verify resetting A never unlocks B
    for _ in range(4):
        assert cb.post("/api/auth/login", json={"email": ub["email"], "password": "WrongPassword!99"}).status_code == 401
    assert cb.post("/api/auth/login", json={"email": ub["email"], "password": "WrongPassword!99"}).status_code == 429

    # Reset Customer A password using genuine OTP + resetToken -> clears A's failed_login_count & lockout state cleanly
    assert ca.post("/api/email/send-otp", json={"email": ua["email"], "purpose": "forgot_password"}).status_code == 200
    conf_a = ca.post("/api/email/verify-otp", json={"email": ua["email"], "otp": codes[-1], "purpose": "forgot_password"})
    token_a = conf_a.get_json()["data"]["resetToken"]
    reset_a = ca.post(
        "/api/auth/reset-password",
        json={
            "email": ua["email"],
            "verificationMode": "otp",
            "resetToken": token_a,
            "newPassword": "UnlockedNewPass!2026",
            "confirmPassword": "UnlockedNewPass!2026",
        },
    )
    assert reset_a.status_code == 200

    with app.app_context():
        db = get_db_session()
        cust_a = db.execute(select(Customer).where(Customer.email == ua["email"])).scalar_one()
        assert cust_a.failed_login_count == 0
        assert cust_a.login_locked_until is None
        assert db.execute(select(SecurityRateLimit).where(SecurityRateLimit.bucket_key == f"login_email:{ua['email']}")).scalar_one_or_none() is None

    # Customer A signs in immediately with new password; Customer B stays locked!
    assert ca.post("/api/auth/login", json={"email": ua["email"], "password": "UnlockedNewPass!2026"}).status_code == 200
    assert cb.post("/api/auth/login", json={"email": ub["email"], "password": ub["password"]}).status_code == 429

    # Simulate lockout expiry for Customer B -> next attempt clears stale counters and succeeds cleanly
    with app.app_context():
        db = get_db_session()
        cust_b = db.execute(select(Customer).where(Customer.email == ub["email"])).scalar_one()
        cust_b.login_locked_until = "2020-01-01T00:00:00.000Z"
        rl_b = db.execute(select(SecurityRateLimit).where(SecurityRateLimit.bucket_key == f"login_email:{ub['email']}")).scalar_one()
        rl_b.locked_until = "2020-01-01T00:00:00.000Z"
        db.commit()

    ok_b = cb.post("/api/auth/login", json={"email": ub["email"], "password": ub["password"]})
    assert ok_b.status_code == 200
    with app.app_context():
        db = get_db_session()
        cust_b = db.execute(select(Customer).where(Customer.email == ub["email"])).scalar_one()
        assert cust_b.failed_login_count == 0
        assert cust_b.login_locked_until is None


def test_drawn_signature_440x120_upload_and_admin_pagination_validation(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ensure 440x120 drawn registration signatures succeed and malformed admin pagination returns 400."""
    from tests.conftest import make_test_png_bytes

    sess = client_resp = app.test_client()
    tok = sess.post("/api/auth/session", json={}).get_json()["data"]["registrationSessionToken"]
    drawn_sig_png = make_test_png_bytes(440, 120)
    up_sig = sess.post(
        "/api/auth/registration-media",
        data={
            "registrationSessionToken": tok,
            "mediaKind": "signature",
            "signatureType": "draw",
            "file": (io.BytesIO(drawn_sig_png), "drawn_signature.png"),
        },
        content_type="multipart/form-data",
    )
    assert up_sig.status_code == 200
    assert up_sig.get_json()["data"]["signatureType"] == "draw"

    # Admin invalid pagination returns 400 cleanly instead of 500 ValueError
    from app.services import otp_service, owner_service
    from tests.conftest import register_customer_via_http

    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    monkeypatch.setattr(owner_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    app.config["SMTP_USERNAME"] = "u"
    app.config["SMTP_PASSWORD"] = "p"
    app.config["SMTP_SENDER_EMAIL"] = "noreply@example.com"
    otp_codes: list[str] = []
    orig_gen = otp_service.generate_secure_otp

    def _cap_both(n: int = 6) -> str:
        val = orig_gen(n)
        otp_codes.append(val)
        return val

    monkeypatch.setattr(otp_service, "generate_secure_otp", _cap_both)
    monkeypatch.setattr(owner_service, "generate_secure_otp", _cap_both)
    owner = register_customer_via_http(app, monkeypatch, email="pag.owner@example.com", first_name="Pag", last_name="Owner")
    from app.extensions import get_admin_db_session
    from app.services.owner_service import setup_owner_identity

    with app.app_context():
        adb = get_admin_db_session()
        setup_owner_identity(adb, full_name="Pag Owner", dob="1997-08-15", email="pag.owner@example.com", bootstrap_secret="BootstrapPag!2026")
        adb.commit()
    oc, oh = owner["client"], owner["csrfHeaders"]
    assert oc.post("/api/admin/send-otp", headers=oh, json={"email": owner["email"], "purpose": "owner_verification"}).status_code == 200
    tok_adm = oc.post(
        "/api/admin/verify-otp",
        headers=oh,
        json={"email": owner["email"], "otp": otp_codes[-1], "purpose": "owner_verification"},
    ).get_json()["data"]["ownerSessionToken"]
    assert oc.post(
        "/api/admin/provision",
        headers={**oh, "X-Owner-Session-Token": tok_adm},
        json={"approveProvisioning": True, "bootstrapSecret": "BootstrapPag!2026"},
    ).status_code == 201
    bad_page = oc.get("/api/admin/transactions?limit=abc", headers={"X-Owner-Session-Token": tok_adm})
    assert bad_page.status_code == 400
    assert bad_page.get_json()["error"]["code"] == "INVALID_PAGINATION"


def test_smtp_error_sanitization_and_caplog_non_leakage(
    app, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Verify SMTPAuthenticationError/525/SMTPException/OSError sanitize secrets & OTPs across errors, HTTP JSON, DB audits, and logs."""
    import json
    import logging

    from sqlalchemy import text

    from app.extensions import get_admin_db_session
    from app.services import owner_service
    from app.services.owner_service import setup_owner_identity
    from app.utils.errors import ApiError

    sentinel_user = "sentinel-smtp-user@smtp-brevo.com"
    sentinel_pass = "xsmtpsib-sentinel-secret-password-999"
    sentinel_sender = "sender-sentinel@mockstra.local"
    sentinel_otp = "842917"

    app.config["SMTP_USERNAME"] = sentinel_user
    app.config["SMTP_PASSWORD"] = sentinel_pass
    app.config["SMTP_SENDER_EMAIL"] = sentinel_sender

    # 1. Direct _build_smtp_api_error sanitization checks (535 auth, 525 IP restriction, SMTPException, OSError)
    auth_exc = smtplib.SMTPAuthenticationError(
        535,
        f"5.7.8 Auth failed user={sentinel_user} pass={sentinel_pass} otp={sentinel_otp}".encode("utf-8"),
    )
    auth_err = email_service._build_smtp_api_error(auth_exc)
    assert isinstance(auth_err, ApiError)
    assert auth_err.status_code == 502
    assert auth_err.code == "EMAIL_DELIVERY_FAILED"
    assert auth_err.details == {
        "smtpErrorCode": "SMTP_AUTHENTICATION_FAILED",
        "reason": "authentication_failed",
        "smtpCode": 535,
    }
    for secret in (sentinel_user, sentinel_pass, sentinel_sender, sentinel_otp):
        assert secret not in auth_err.message
        assert secret not in json.dumps(auth_err.details)

    ip_exc = smtplib.SMTPResponseException(
        525,
        f"Unauthorized IP for {sentinel_user} key={sentinel_pass}".encode("utf-8"),
    )
    ip_err = email_service._build_smtp_api_error(ip_exc)
    assert ip_err.status_code == 502
    assert ip_err.code == "EMAIL_DELIVERY_FAILED"
    assert ip_err.details == {
        "smtpCode": 525,
        "smtpErrorCode": "SMTP_AUTHORIZED_IP_RESTRICTION",
        "reason": "authorized_ip_restriction",
    }
    for secret in (sentinel_user, sentinel_pass, sentinel_sender, sentinel_otp):
        assert secret not in ip_err.message
        assert secret not in json.dumps(ip_err.details)

    for raw_exc in (
        smtplib.SMTPServerDisconnected(f"Dropped user={sentinel_user} pass={sentinel_pass}"),
        OSError(f"Socket failure pass={sentinel_pass} otp={sentinel_otp}"),
    ):
        mapped = email_service._build_smtp_api_error(raw_exc)
        assert mapped.status_code == 502
        assert mapped.code == "EMAIL_DELIVERY_FAILED"
        assert mapped.details == {
            "smtpErrorCode": "SMTP_TRANSMISSION_ERROR",
            "reason": "transmission_failed",
        }
        for secret in (sentinel_user, sentinel_pass, sentinel_sender, sentinel_otp):
            assert secret not in mapped.message
            assert secret not in json.dumps(mapped.details)

    # 2. HTTP /api/email/send-otp & /api/admin/send-otp SMTP failure paths leak zero credentials/OTPs in JSON, DB audits, or logs
    owner = register_customer_via_http(
        app,
        monkeypatch,
        email="smtp.sanitize.owner@example.com",
        first_name="Sanitize",
        last_name="Owner",
    )
    with app.app_context():
        adb = get_admin_db_session()
        setup_owner_identity(
            adb,
            full_name="Sanitize Owner",
            dob="1997-08-15",
            email="smtp.sanitize.owner@example.com",
            bootstrap_secret="VaultGuard#2026!",
        )
        adb.commit()

    class SecretEchoFailingSmtp:
        def __init__(self, host: str, port: int, timeout: int = 15):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def ehlo(self):
            return (250, b"ok")

        def starttls(self, context=None):
            return (220, b"ready")

        def login(self, user: str, pwd: str):
            raise smtplib.SMTPAuthenticationError(
                535,
                f"Bad login user={user} pwd={pwd}".encode("utf-8"),
            )

    monkeypatch.setattr(smtplib, "SMTP", SecretEchoFailingSmtp)
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", email_service.send_otp_via_brevo_smtp)
    monkeypatch.setattr(owner_service, "send_otp_via_brevo_smtp", email_service.send_otp_via_brevo_smtp)
    monkeypatch.setattr(otp_service, "generate_secure_otp", lambda n=6: sentinel_otp)
    monkeypatch.setattr(owner_service, "generate_secure_otp", lambda n=6: sentinel_otp)

    caplog.clear()
    with caplog.at_level(logging.DEBUG):
        cust_fail = app.test_client().post(
            "/api/email/send-otp",
            json={"email": "smtp.sanitize.cust@example.com", "purpose": "registration"},
        )
        admin_fail = owner["client"].post(
            "/api/admin/send-otp",
            headers=owner["csrfHeaders"],
            json={"email": "", "purpose": "owner_verification"},
        )

    for resp in (cust_fail, admin_fail):
        assert resp.status_code == 502
        body_text = resp.get_data(as_text=True)
        body_json = resp.get_json()
        assert body_json["error"]["code"] == "EMAIL_DELIVERY_FAILED"
        for secret in (sentinel_user, sentinel_pass, sentinel_sender, sentinel_otp):
            assert secret not in body_text

    log_text = caplog.text
    for secret in (sentinel_user, sentinel_pass, sentinel_sender, sentinel_otp):
        assert secret not in log_text

    with app.app_context():
        db1 = get_db_session()
        db2 = get_admin_db_session()
        db1_audits = db1.execute(text("SELECT metadata_json FROM audit_logs")).scalars().all()
        db2_audits = db2.execute(text("SELECT metadata_json FROM owner_audit_logs")).scalars().all()
        failed_admin_row = db2.execute(
            text("SELECT delivery_status, status, smtp_error_code FROM admin_otp_records ORDER BY id DESC LIMIT 1")
        ).mappings().one()
        assert failed_admin_row["delivery_status"] == "failed"
        assert failed_admin_row["status"] == "invalidated"
        assert failed_admin_row["smtp_error_code"] == "EMAIL_DELIVERY_FAILED"
        for meta in [*db1_audits, *db2_audits]:
            for secret in (sentinel_user, sentinel_pass, sentinel_sender, sentinel_otp):
                assert secret not in str(meta or "")


def test_admin_db2_otp_controls_and_zero_secret_leakage(
    app, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Audit DB2 Admin OTP lifecycle: HMAC-SHA256 storage, 5m expiry, 60s cooldown, 5 attempts, 5/hr & 10/day quotas, replay, & caplog."""
    import logging

    from sqlalchemy import text

    from app.extensions import get_admin_db_session
    from app.services import owner_service
    from app.services.owner_service import setup_owner_identity

    sentinel_user = "admin-audit-smtp@smtp-brevo.com"
    sentinel_pass = "xsmtpsib-admin-audit-secret-key"
    app.config["SMTP_USERNAME"] = sentinel_user
    app.config["SMTP_PASSWORD"] = sentinel_pass
    app.config["SMTP_SENDER_EMAIL"] = "noreply-audit@mockstra.local"

    owner = register_customer_via_http(
        app,
        monkeypatch,
        email="db2.otp.owner@example.com",
        first_name="Neha",
        last_name="Verma",
    )
    with app.app_context():
        adb = get_admin_db_session()
        setup_owner_identity(
            adb,
            full_name="Neha Verma",
            dob="1997-08-15",
            email="db2.otp.owner@example.com",
            bootstrap_secret="AdminDb2Bootstrap!2026",
            recovery_answers=[
                (1, "St Xavier High"),
                (2, "Spider-Man"),
                (3, "Vikram"),
            ],
        )
        adb.commit()

    oc, oh = owner["client"], owner["csrfHeaders"]

    # Customer /api/email/* routes must reject owner_verification strictly
    assert (
        oc.post("/api/email/send-otp", headers=oh, json={"email": owner["email"], "purpose": "owner_verification"})
        .status_code
        == 403
    )
    assert (
        oc.post(
            "/api/email/verify-otp",
            headers=oh,
            json={"email": owner["email"], "otp": "123456", "purpose": "owner_verification"},
        ).status_code
        == 403
    )

    sent_payloads: list[dict[str, str]] = []
    monkeypatch.setattr(
        owner_service,
        "send_otp_via_brevo_smtp",
        lambda **kwargs: sent_payloads.append(kwargs),
    )
    issued_codes: list[str] = []
    orig_gen = owner_service.generate_secure_otp

    def _spy_admin_otp(length: int = 6) -> str:
        code = orig_gen(length)
        issued_codes.append(code)
        return code

    monkeypatch.setattr(owner_service, "generate_secure_otp", _spy_admin_otp)

    caplog.clear()
    with caplog.at_level(logging.DEBUG):
        # 1. Issue OTP #1 -> verify DB2 salted HMAC-SHA256 storage & 60s cooldown
        r1 = oc.post("/api/admin/send-otp", headers=oh, json={"email": "", "purpose": "owner_verification"})
        assert r1.status_code == 200
        r1_data = r1.get_json()["data"]
        assert r1_data["expiresInSeconds"] == 300
        assert r1_data["resendCooldownSeconds"] == 60
        assert len(issued_codes[-1]) == 6 and issued_codes[-1].isdigit()

        with app.app_context():
            db1 = get_db_session()
            db2 = get_admin_db_session()
            assert (
                db1.execute(
                    text("SELECT count(*) FROM email_verification_otps WHERE purpose = 'owner_verification'")
                ).scalar_one()
                == 0
            )
            otp1_row = db2.execute(
                text("SELECT * FROM admin_otp_records ORDER BY id DESC LIMIT 1")
            ).mappings().one()
            salt, digest = str(otp1_row["otp_hash"]).split("$", 1)
            assert len(salt) == 32
            assert len(digest) == 64
            assert issued_codes[-1] not in str(otp1_row["otp_hash"])
            assert owner["email"] not in str(otp1_row["email_hmac"])
            assert owner["email"] not in str(otp1_row["email_masked"])

        # Immediate resend blocked by 60s cooldown
        r_cd = oc.post("/api/admin/send-otp", headers=oh, json={"email": "", "purpose": "owner_verification"})
        assert r_cd.status_code == 429
        assert r_cd.get_json()["error"]["code"] == "OTP_COOLDOWN"

        # Mismatched email rejected
        r_mismatch = oc.post(
            "/api/admin/verify-otp",
            headers=oh,
            json={"email": "other@example.com", "otp": issued_codes[-1], "purpose": "owner_verification"},
        )
        assert r_mismatch.status_code == 403
        assert r_mismatch.get_json()["error"]["code"] == "OWNER_EMAIL_MISMATCH"

        # 2. Simulate 5-minute expiry -> rejected cleanly
        with app.app_context():
            db2 = get_admin_db_session()
            db2.execute(
                text(
                    "UPDATE admin_otp_records SET expires_at = '2020-01-01T00:00:00.000Z', "
                    "resend_available_at = '2020-01-01T00:00:00.000Z'"
                )
            )
            db2.commit()
        r_exp = oc.post(
            "/api/admin/verify-otp",
            headers=oh,
            json={"email": owner["email"], "otp": issued_codes[-1], "purpose": "owner_verification"},
        )
        assert r_exp.status_code == 400
        assert r_exp.get_json()["error"]["code"] == "OTP_EXPIRED"

        # 3. Issue OTP #2 -> 5 wrong attempts trigger lockout (OTP_EXHAUSTED)
        r2 = oc.post("/api/admin/send-otp", headers=oh, json={"email": "", "purpose": "owner_verification"})
        assert r2.status_code == 200
        wrong_code = "000000" if issued_codes[-1] != "000000" else "999999"
        for idx in range(5):
            v_bad = oc.post(
                "/api/admin/verify-otp",
                headers=oh,
                json={"email": owner["email"], "otp": wrong_code, "purpose": "owner_verification"},
            )
            assert v_bad.status_code == 400
            assert v_bad.get_json()["error"]["code"] == "INVALID_OTP"
            assert v_bad.get_json()["error"]["details"]["attemptsRemaining"] == 4 - idx

        v_locked = oc.post(
            "/api/admin/verify-otp",
            headers=oh,
            json={"email": owner["email"], "otp": issued_codes[-1], "purpose": "owner_verification"},
        )
        assert v_locked.status_code == 429
        assert v_locked.get_json()["error"]["code"] == "OTP_EXHAUSTED"

        # 4. Issue OTP #3 -> verify once -> replay rejected -> next send revokes Admin session
        with app.app_context():
            db2 = get_admin_db_session()
            db2.execute(text("UPDATE admin_otp_records SET resend_available_at = '2020-01-01T00:00:00.000Z'"))
            db2.commit()
        r3 = oc.post("/api/admin/send-otp", headers=oh, json={"email": "", "purpose": "owner_verification"})
        assert r3.status_code == 200
        v3 = oc.post(
            "/api/admin/verify-otp",
            headers=oh,
            json={"email": owner["email"], "otp": issued_codes[-1], "purpose": "owner_verification"},
        )
        assert v3.status_code == 200
        session_tok = v3.get_json()["data"]["ownerSessionToken"]
        assert session_tok

        v3_replay = oc.post(
            "/api/admin/verify-otp",
            headers=oh,
            json={"email": owner["email"], "otp": issued_codes[-1], "purpose": "owner_verification"},
        )
        assert v3_replay.status_code == 400
        assert v3_replay.get_json()["error"]["code"] == "OTP_REUSED"

        # 5. Enforce DB2 5/hr & 10/day quotas (currently 3 OTPs accepted in this hour)
        for _ in range(2):
            with app.app_context():
                db2 = get_admin_db_session()
                db2.execute(text("UPDATE admin_otp_records SET resend_available_at = '2020-01-01T00:00:00.000Z'"))
                db2.commit()
            assert oc.post("/api/admin/send-otp", headers=oh, json={"email": "", "purpose": "owner_verification"}).status_code == 200

        # Next request revokes prior ownerSessionToken, then hits 5/hr limit
        with app.app_context():
            db2 = get_admin_db_session()
            db2.execute(text("UPDATE admin_otp_records SET resend_available_at = '2020-01-01T00:00:00.000Z'"))
            db2.commit()
        r_hourly = oc.post("/api/admin/send-otp", headers=oh, json={"email": "", "purpose": "owner_verification"})
        assert r_hourly.status_code == 429
        assert r_hourly.get_json()["error"]["code"] == "OTP_HOURLY_LIMIT_REACHED"
        assert (
            oc.post(
                "/api/admin/provision",
                headers={**oh, "X-Owner-Session-Token": session_tok},
                json={"approveProvisioning": True, "bootstrapSecret": "AdminDb2Bootstrap!2026"},
            ).status_code
            == 401
        )

        # Shift all 5 existing rows to earlier in the same UTC day (>1h ago) -> issue 5 more -> 11th hits 10/day & unlocks recovery
        now_utc = datetime.now(timezone.utc)
        if now_utc.hour < 2:
            # Anchor quota check at 14:00 UTC on the current day when running within 2 hours of UTC midnight
            fixed_now = now_utc.replace(hour=14, minute=0, second=0, microsecond=0)

            class _FixedDayDatetime(datetime):
                @classmethod
                def now(cls, tz=None):
                    return fixed_now if tz is None else fixed_now.astimezone(tz)

            monkeypatch.setattr(owner_service, "datetime", _FixedDayDatetime)
            earlier_today = (fixed_now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        else:
            earlier_today = (now_utc - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S.000Z")

        with app.app_context():
            db2 = get_admin_db_session()
            db2.execute(
                text(
                    "UPDATE admin_otp_records SET created_at = :earlier, "
                    "resend_available_at = '2020-01-01T00:00:00.000Z'"
                ),
                {"earlier": earlier_today},
            )
            db2.commit()

        for _ in range(5):
            with app.app_context():
                db2 = get_admin_db_session()
                db2.execute(text("UPDATE admin_otp_records SET resend_available_at = '2020-01-01T00:00:00.000Z'"))
                db2.commit()
            assert oc.post("/api/admin/send-otp", headers=oh, json={"email": "", "purpose": "owner_verification"}).status_code == 200

        with app.app_context():
            db2 = get_admin_db_session()
            db2.execute(text("UPDATE admin_otp_records SET resend_available_at = '2020-01-01T00:00:00.000Z'"))
            db2.commit()
        r_daily = oc.post("/api/admin/send-otp", headers=oh, json={"email": "", "purpose": "owner_verification"})
        assert r_daily.status_code == 429
        assert r_daily.get_json()["error"]["code"] == "OTP_DAILY_LIMIT_REACHED"
        assert r_daily.get_json()["error"]["details"]["dailyLimitReached"] is True

        rec_opts = oc.get("/api/admin/recovery-options")
        assert rec_opts.status_code == 200
        assert rec_opts.get_json()["data"]["fallbackAvailable"] is True
        assert len(rec_opts.get_json()["data"]["questions"]) == 3

    # 6. Assert ZERO OTP codes or SMTP credentials leaked in Flask logs or DB1/DB2 audit logs
    secrets_to_protect = [sentinel_user, sentinel_pass, *issued_codes]
    for secret in secrets_to_protect:
        assert secret not in caplog.text

    with app.app_context():
        db1 = get_db_session()
        db2 = get_admin_db_session()
        db1_audits = db1.execute(text("SELECT metadata_json FROM audit_logs")).scalars().all()
        db2_audits = db2.execute(text("SELECT metadata_json FROM owner_audit_logs")).scalars().all()
        for meta in [*db1_audits, *db2_audits]:
            for secret in secrets_to_protect:
                assert secret not in str(meta or "")
