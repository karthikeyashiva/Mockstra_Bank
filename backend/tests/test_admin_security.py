"""Tests for Database 2 physical isolation, encrypted Owner setup, recovery questions, and Admin security."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app import create_app
from app.extensions import get_admin_db_session, get_db_session
from app.services import otp_service
from app.services.owner_service import compute_owner_hmac, setup_owner_identity
from tests.conftest import register_customer_via_http


def _spy_owner_otp(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    from app.services import owner_service

    monkeypatch.setattr(owner_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    codes: list[str] = []
    orig = owner_service.generate_secure_otp

    def _cap(length: int = 6) -> str:
        c = orig(length)
        codes.append(c)
        return c

    monkeypatch.setattr(owner_service, "generate_secure_otp", _cap)
    return codes


def test_admin_remains_unprovisioned_and_denies_normal_customer(app, monkeypatch) -> None:
    customer = register_customer_via_http(
        app,
        monkeypatch,
        email="admin.security@example.com",
        first_name="Security",
        last_name="Customer",
    )
    client = customer["client"]
    headers = customer["csrfHeaders"]

    assert client.get("/api/admin/access-status").status_code == 403
    identity = client.get("/api/admin/identity")
    assert identity.status_code == 403
    assert identity.get_json()["error"]["code"] == "OWNER_NOT_PROVISIONED"

    send = client.post(
        "/api/admin/send-otp",
        headers=headers,
        json={"email": customer["email"], "purpose": "owner_verification"},
    )
    assert send.status_code == 403

    verify = client.post(
        "/api/admin/verify-otp",
        headers=headers,
        json={"email": customer["email"], "otp": "123456", "purpose": "owner_verification"},
    )
    assert verify.status_code == 403
    assert client.get("/api/admin/dashboard").status_code == 403
    assert client.get("/api/admin/customers").status_code == 403

    # Verify DB2 owner_identity has 0 rows and DB1 does NOT even have an owner_identity table
    with app.app_context():
        cust_db = get_db_session()
        admin_db = get_admin_db_session()
        assert admin_db.execute(text("SELECT count(*) FROM owner_identity")).scalar_one() == 0
        has_owner_in_db1 = cust_db.execute(
            text("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='owner_identity'")
        ).scalar_one()
        assert has_owner_in_db1 == 0


def test_wrong_owner_otp_never_creates_owner_session_in_db2(app, monkeypatch) -> None:
    customer = register_customer_via_http(
        app,
        monkeypatch,
        email="owner.security@example.com",
        first_name="Owner",
        last_name="Security",
    )
    client = customer["client"]
    headers = customer["csrfHeaders"]

    with app.app_context():
        setup_owner_identity(
            get_admin_db_session(),
            get_db_session(),
            full_name="Owner Security",
            dob="1997-08-15",
            email="owner.security@example.com",
            bootstrap_secret="BootstrapSecret!2026Strong",
            principal_id="MOWN-TEST-SEC-01",
        )

    assert client.get("/api/admin/identity").status_code == 200
    _spy_owner_otp(monkeypatch)
    assert client.post(
        "/api/admin/send-otp",
        headers=headers,
        json={"email": customer["email"], "purpose": "owner_verification"},
    ).status_code == 200

    wrong = client.post(
        "/api/admin/verify-otp",
        headers=headers,
        json={"email": customer["email"], "otp": "000000", "purpose": "owner_verification"},
    )
    assert wrong.status_code in {400, 429}

    with app.app_context():
        admin_db = get_admin_db_session()
        assert admin_db.execute(text("SELECT count(*) FROM owner_verification_sessions")).scalar_one() == 0


def test_dual_db_encrypted_terminal_setup_provisioning_recovery_and_csv_security(
    tmp_path, monkeypatch
) -> None:
    """Verify encrypted DB2 setup, bootstrap-secret provisioning, cross-env independence, CSV neutralization, and recovery."""
    otp_codes = _spy_owner_otp(monkeypatch)

    cust_db1 = tmp_path / "env1_customer.db"
    admin_db1 = tmp_path / "env1_admin.db"
    app1 = create_app(
        {
            "TESTING": True,
            "SQLITE_CUSTOMER_DB_PATH": str(cust_db1),
            "SQLITE_ADMIN_DB_PATH": str(admin_db1),
            "OWNER_ENCRYPTION_KEY": "env1-external-owner-aes-key-secret",
            "SMTP_USERNAME": "u",
            "SMTP_PASSWORD": "p",
            "SMTP_SENDER_EMAIL": "noreply@example.com",
        }
    )

    with app1.app_context():
        setup_res = setup_owner_identity(
            get_admin_db_session(),
            get_db_session(),
            full_name="Aarav Platform Owner",
            dob="1997-08-15",
            email="platform.owner@example.com",
            bootstrap_secret="OwnerBootstrap#2026Strong",
            principal_id="MOWN-PRIMARY-001",
            recovery_answers=[
                (1, "Mockstra High"),
                (2, "Iron Man"),
                (3, "Karthik"),
            ],
        )
        assert setup_res["ownerPrincipalId"] == "MOWN-PRIMARY-001"
        assert setup_res["recoveryQuestionsConfigured"] is True
        # Ensure PII is AES-GCM encrypted in DB2, NEVER stored in plaintext
        raw_row = get_admin_db_session().execute(
            text("SELECT full_name_enc, email_enc, dob_enc, bootstrap_secret_hash FROM owner_identity WHERE id = 1")
        ).mappings().one()
        assert raw_row["full_name_enc"].startswith("v1:") and "Aarav" not in raw_row["full_name_enc"]
        assert raw_row["email_enc"].startswith("v1:") and "platform.owner" not in raw_row["email_enc"]
        assert raw_row["dob_enc"].startswith("v1:") and "1997-08-15" not in raw_row["dob_enc"]
        assert raw_row["bootstrap_secret_hash"].startswith("$argon2")

    # Ordinary customer cannot see Owner Setup or access Admin
    other = register_customer_via_http(
        app1,
        monkeypatch,
        email="regular.user@example.com",
        first_name="=SUM(1,1)",
        last_name="FormulaCheck",
    )
    assert other["client"].get("/api/admin/access-status").status_code == 403
    assert other["client"].get("/api/admin/identity").status_code == 403

    owner = register_customer_via_http(
        app1,
        monkeypatch,
        email="platform.owner@example.com",
        first_name="Aarav",
        last_name="Platform Owner",
    )
    oc, oh = owner["client"], owner["csrfHeaders"]

    ident = oc.get("/api/admin/identity")
    assert ident.status_code == 200
    ident_data = ident.get_json()["data"]
    assert ident_data["setupRequired"] is True
    assert ident_data["bootstrapRequired"] is True
    assert ident_data["fullName"] == "Aarav Platform Owner"
    assert ident_data["accountNumber"] == owner["auth"]["accountNumber"]

    assert oc.post("/api/admin/send-otp", headers=oh, json={"email": owner["email"], "purpose": "owner_verification"}).status_code == 200
    ver = oc.post(
        "/api/admin/verify-otp",
        headers=oh,
        json={"email": owner["email"], "otp": otp_codes[-1], "purpose": "owner_verification"},
    )
    assert ver.status_code == 200
    owner_tok = ver.get_json()["data"]["ownerSessionToken"]

    # Wrong bootstrap secret rejected during provisioning
    assert (
        oc.post(
            "/api/admin/provision",
            headers={**oh, "X-Owner-Session-Token": owner_tok},
            json={"approveProvisioning": True, "bootstrapSecret": "WrongBootstrapSecret!"},
        ).status_code
        == 403
    )

    prov = oc.post(
        "/api/admin/provision",
        headers={**oh, "X-Owner-Session-Token": owner_tok},
        json={"approveProvisioning": True, "bootstrapSecret": "OwnerBootstrap#2026Strong"},
    )
    assert prov.status_code == 201
    assert prov.get_json()["data"]["provisioned"] is True

    # Duplicate provisioning rejected
    assert (
        oc.post(
            "/api/admin/provision",
            headers={**oh, "X-Owner-Session-Token": owner_tok},
            json={"approveProvisioning": True, "bootstrapSecret": "OwnerBootstrap#2026Strong"},
        ).status_code
        == 409
    )

    dash = oc.get("/api/admin/dashboard", headers={"X-Owner-Session-Token": owner_tok})
    assert dash.status_code == 200
    diag = dash.get_json()["data"]["databaseDiagnostics"]
    assert diag["physicallySeparated"] is True
    assert diag["customerBankingDb"]["databaseInstanceUuid"] != diag["ownerAdminSecurityDb"]["databaseInstanceUuid"]

    # Customer CSV export searches by name AND neutralizes formula injection (=SUM(1,1) -> '=SUM(1,1))
    cust_csv = oc.get(
        "/api/admin/export?type=customers&search=FormulaCheck",
        headers={"X-Owner-Session-Token": owner_tok},
    )
    assert cust_csv.status_code == 200
    csv_text = cust_csv.get_data(as_text=True)
    assert "'=SUM(1,1)" in csv_text

    # /api/admin/logout revokes session immediately
    assert oc.post("/api/admin/logout", headers=oh).status_code == 200
    assert oc.get("/api/admin/dashboard", headers={"X-Owner-Session-Token": owner_tok}).status_code == 401

    # Owner Recovery Questions fallback when DB2 daily Admin OTP limit (10) is exhausted:
    # Step 1 (answers) MUST NOT grant /dashboard access until Step 2 (bootstrapSecret) succeeds!
    now = datetime.now(timezone.utc)
    with app1.app_context():
        adb = get_admin_db_session()
        em_hmac = compute_owner_hmac("email", "platform.owner@example.com")
        for idx in range(10):
            adb.execute(
                text(
                    """
                    INSERT INTO admin_otp_records (
                        owner_principal_id, email_hmac, email_masked, purpose, otp_hash,
                        status, expires_at, resend_available_at, delivery_status, created_at
                    )
                    VALUES ('MOWN-PRIMARY-001', :eh, 'pl***@example.com', 'owner_verification', :oh,
                            'invalidated', :exp, :res, 'smtp_accepted', :cr)
                    """
                ),
                {
                    "eh": em_hmac,
                    "oh": f"salt$adm{idx}",
                    "exp": (now + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    "res": (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    "cr": now.strftime("%Y-%m-%dT00:00:01.000Z"),
                },
            )
        adb.commit()

    # Customer's personal Customer OTP quota is STILL unaffected because Admin OTP quota lives in DB2!
    assert (
        oc.post(
            "/api/email/send-otp",
            json={"email": owner["email"], "purpose": "forgot_password"},
        ).status_code
        == 200
    )

    rec_opts = oc.get("/api/admin/recovery-options").get_json()["data"]
    assert rec_opts["fallbackAvailable"] is True
    step1 = oc.post(
        "/api/admin/recovery-verify",
        headers=oh,
        json={
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "mockstra high"},
                {"questionNumber": 2, "answer": "iron man"},
                {"questionNumber": 3, "answer": "karthik"},
            ]
        },
    )
    assert step1.status_code == 200
    step1_tok = step1.get_json()["data"]["recoveryStepToken"]

    # Step 1 restricted token CANNOT open Admin dashboard directly
    assert oc.get("/api/admin/dashboard", headers={"X-Owner-Session-Token": step1_tok}).status_code == 401

    step2 = oc.post(
        "/api/admin/recovery-complete",
        headers=oh,
        json={"recoveryStepToken": step1_tok, "bootstrapSecret": "OwnerBootstrap#2026Strong"},
    )
    assert step2.status_code == 200
    recovered_admin_tok = step2.get_json()["data"]["ownerSessionToken"]
    assert oc.get("/api/admin/dashboard", headers={"X-Owner-Session-Token": recovered_admin_tok}).status_code == 200

    app1.extensions["db_engine"].dispose()
    app1.extensions["admin_db_engine"].dispose()

    # Environment #2 proves cross-environment recognition uses stable Owner identity in DB2, never Account/IFSC
    app2 = create_app(
        {
            "TESTING": True,
            "SQLITE_CUSTOMER_DB_PATH": str(tmp_path / "env2_customer.db"),
            "SQLITE_ADMIN_DB_PATH": str(tmp_path / "env2_admin.db"),
            "OWNER_ENCRYPTION_KEY": "env2-external-owner-aes-key-secret",
            "OWNER_FULL_NAME": "Aarav Platform Owner",
            "OWNER_DOB": "1997-08-15",
            "OWNER_EMAIL": "platform.owner@example.com",
            "OWNER_PRINCIPAL_ID": "MOWN-PRIMARY-001",
            "SMTP_USERNAME": "u",
            "SMTP_PASSWORD": "p",
            "SMTP_SENDER_EMAIL": "noreply@example.com",
        }
    )
    owner_db2 = register_customer_via_http(
        app2,
        monkeypatch,
        email="platform.owner@example.com",
        first_name="Aarav",
        last_name="Platform Owner",
    )
    assert owner_db2["auth"]["accountNumber"] != owner["auth"]["accountNumber"]
    assert owner_db2["client"].get("/api/admin/identity").status_code == 200

    app2.extensions["db_engine"].dispose()
    app2.extensions["admin_db_engine"].dispose()


def test_bootstrap_secret_brute_force_rate_limited(tmp_path, monkeypatch) -> None:
    """Verify repeated incorrect Owner Bootstrap Secret submissions trigger DB2 429 rate limit."""
    otp_codes = _spy_owner_otp(monkeypatch)
    app = create_app(
        {
            "TESTING": True,
            "SQLITE_CUSTOMER_DB_PATH": str(tmp_path / "boot_customer.db"),
            "SQLITE_ADMIN_DB_PATH": str(tmp_path / "boot_admin.db"),
            "OWNER_ENCRYPTION_KEY": "boot-rate-limit-aes-key-secret",
            "SMTP_USERNAME": "u",
            "SMTP_PASSWORD": "p",
            "SMTP_SENDER_EMAIL": "noreply@example.com",
        }
    )
    with app.app_context():
        setup_owner_identity(
            get_admin_db_session(),
            get_db_session(),
            full_name="Aarav Platform Owner",
            dob="1997-08-15",
            email="boot.owner@example.com",
            bootstrap_secret="VaultSentinel#2026!",
            principal_id="MOWN-BOOT-RATE-01",
        )

    owner = register_customer_via_http(
        app,
        monkeypatch,
        email="boot.owner@example.com",
        first_name="Aarav",
        last_name="Platform Owner",
    )
    c, h = owner["client"], owner["csrfHeaders"]
    assert c.post("/api/admin/send-otp", headers=h, json={"email": owner["email"], "purpose": "owner_verification"}).status_code == 200
    v = c.post(
        "/api/admin/verify-otp",
        headers=h,
        json={"email": owner["email"], "otp": otp_codes[-1], "purpose": "owner_verification"},
    )
    assert v.status_code == 200
    admin_tok = v.get_json()["data"]["ownerSessionToken"]
    admin_h = {**h, "X-Owner-Session-Token": admin_tok}

    for _ in range(5):
        bad = c.post(
            "/api/admin/provision",
            headers=admin_h,
            json={"approveProvisioning": True, "bootstrapSecret": "WrongBootstrapSecret!"},
        )
        assert bad.status_code == 403
        assert bad.get_json()["error"]["code"] == "OWNER_PROVISIONING_INVALID"

    locked = c.post(
        "/api/admin/provision",
        headers=admin_h,
        json={"approveProvisioning": True, "bootstrapSecret": "WrongBootstrapSecret!"},
    )
    assert locked.status_code == 429
    assert locked.get_json()["error"]["code"] == "RATE_LIMITED"

    app.extensions["db_engine"].dispose()
    app.extensions["admin_db_engine"].dispose()
