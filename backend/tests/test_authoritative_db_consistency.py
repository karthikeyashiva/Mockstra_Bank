"""End-to-end dual-SQLite DB1+DB2 consistency, auth persistence, per-person OTP quota, and isolation suite."""

from __future__ import annotations

import pathlib
from datetime import datetime, timedelta, timezone

import pytest
import requests
from sqlalchemy import select, text

from app import create_app
from app.extensions import get_admin_db_session, get_db_session
from app.models.customer import Customer, EmailVerificationOtp
from app.services import otp_service
from scripts.sqlite_backup import (
    backup_sqlite_database,
    restore_sqlite_database,
    verify_sqlite_database,
)
from tests.conftest import register_customer_via_http


def _spy_otp(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    codes: list[str] = []
    orig = otp_service.generate_secure_otp

    def _capture(length: int = 6) -> str:
        c = orig(length)
        codes.append(c)
        return c

    monkeypatch.setattr(otp_service, "generate_secure_otp", _capture)
    return codes


def test_production_blocks_silent_empty_db_creation_and_preserves_uuid_separation(
    tmp_path: pathlib.Path,
) -> None:
    """Verify Part 2 & Part 4: missing DB & relative path fail in production; DB1 & DB2 are physically separated."""
    missing_cust = tmp_path / "prod_missing_cust.db"
    missing_admin = tmp_path / "prod_missing_admin.db"
    with pytest.raises(RuntimeError, match="automatic creation is disabled"):
        create_app(
            {
                "FLASK_ENV": "production",
                "TESTING": False,
                "SECRET_KEY": "prod-test-strong-secret-key-at-least-64-chars-long-000000000000",
                "OWNER_ENCRYPTION_KEY": "prod-test-owner-encryption-key-at-least-64-chars-00000000",
                "SQLITE_CUSTOMER_DB_PATH": str(missing_cust),
                "SQLITE_ADMIN_DB_PATH": str(missing_admin),
            }
        )
    assert not missing_cust.exists()
    assert not missing_admin.exists()

    # Relative path is rejected cleanly in production mode
    with pytest.raises(RuntimeError, match="absolute filesystem path"):
        create_app(
            {
                "FLASK_ENV": "production",
                "TESTING": False,
                "SECRET_KEY": "prod-test-strong-secret-key-at-least-64-chars-long-000000000000",
                "SQLITE_CUSTOMER_DB_PATH": "instance/relative_prod.db",
                "SQLITE_ADMIN_DB_PATH": str(tmp_path / "admin.db"),
            }
        )

    # Identical DB1 and DB2 paths MUST be rejected
    same_path = tmp_path / "same.db"
    with pytest.raises(RuntimeError, match="physically separate"):
        create_app(
            {
                "FLASK_ENV": "testing",
                "TESTING": True,
                "SQLITE_CUSTOMER_DB_PATH": str(same_path),
                "SQLITE_ADMIN_DB_PATH": str(same_path),
            }
        )

    # Explicit init creates distinct DB1 + DB2 across two environments with unique UUIDs matching PRAGMA database_list
    env_a_cust = tmp_path / "env_a_customer.db"
    env_a_admin = tmp_path / "env_a_admin.db"
    env_b_cust = tmp_path / "env_b_customer.db"
    env_b_admin = tmp_path / "env_b_admin.db"
    app_a = create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "testing",
            "SQLITE_CUSTOMER_DB_PATH": str(env_a_cust),
            "SQLITE_ADMIN_DB_PATH": str(env_a_admin),
        }
    )
    app_b = create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "testing",
            "SQLITE_CUSTOMER_DB_PATH": str(env_b_cust),
            "SQLITE_ADMIN_DB_PATH": str(env_b_admin),
        }
    )

    rt_a1 = app_a.extensions["db_runtime"]
    rt_a2 = app_a.extensions["admin_db_runtime"]
    rt_b1 = app_b.extensions["db_runtime"]
    assert rt_a1["databaseInstanceUuid"] and rt_a2["databaseInstanceUuid"]
    assert rt_a1["databaseInstanceUuid"] != rt_a2["databaseInstanceUuid"]
    assert rt_a1["databaseInstanceUuid"] != rt_b1["databaseInstanceUuid"]
    assert pathlib.Path(rt_a1["pragmaDatabaseListFile"]).resolve() == env_a_cust.resolve()
    assert pathlib.Path(rt_a2["pragmaDatabaseListFile"]).resolve() == env_a_admin.resolve()

    # Customer DB1 has ZERO Owner/Admin tables; Admin DB2 has ZERO Customer financial tables
    with app_a.app_context():
        cust_tbls = {
            r[0]
            for r in get_db_session()
            .execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
            .fetchall()
        }
        admin_tbls = {
            r[0]
            for r in get_admin_db_session()
            .execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
            .fetchall()
        }
        assert "owner_identity" not in cust_tbls
        assert "customers" not in admin_tbls
        assert {"owner_identity", "admin_otp_records", "owner_audit_logs"}.issubset(admin_tbls)

    # Public /api/health NEVER exposes filesystem paths or internal databaseInstanceUuid
    health_data = app_a.test_client().get("/api/health").get_json()["data"]
    assert "dbPath" not in health_data
    assert "databaseInstanceUuid" not in health_data

    app_a.extensions["db_engine"].dispose()
    app_a.extensions["admin_db_engine"].dispose()
    app_b.extensions["db_engine"].dispose()
    app_b.extensions["admin_db_engine"].dispose()


def test_registration_signin_restart_forgot_password_same_database_and_full_persistence(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify identical database_instance_uuid across register -> sign-in -> restart -> reset -> all modules."""
    codes = _spy_otp(monkeypatch)
    qa_cust_db = tmp_path / "qa_customer_banking.db"
    qa_admin_db = tmp_path / "qa_owner_admin_security.db"
    backup_db = tmp_path / "backups" / "qa_customer_banking.bak.db"

    app1 = create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "qa",
            "SQLITE_CUSTOMER_DB_PATH": str(qa_cust_db),
            "SQLITE_ADMIN_DB_PATH": str(qa_admin_db),
            "OWNER_ENCRYPTION_KEY": "qa-owner-encryption-key-separate-from-db",
            "SMTP_USERNAME": "qa-smtp-user",
            "SMTP_PASSWORD": "qa-smtp-password",
            "SMTP_SENDER_EMAIL": "qa@example.invalid",
        }
    )
    initial_uuid = app1.extensions["db_runtime"]["databaseInstanceUuid"]
    initial_admin_uuid = app1.extensions["admin_db_runtime"]["databaseInstanceUuid"]
    assert initial_uuid and initial_admin_uuid and initial_uuid != initial_admin_uuid

    ua = register_customer_via_http(
        app1,
        monkeypatch,
        email="qa.persist.a@example.invalid",
        first_name="Aarav",
        last_name="Persisted",
        password="InitialStrongPass!2026",
    )
    cid_a = ua["auth"]["customerId"]
    acc_a = ua["auth"]["accountNumber"]

    ub = register_customer_via_http(
        app1,
        monkeypatch,
        email="qa.persist.b@example.invalid",
        first_name="Meera",
        last_name="Isolated",
        password="OtherStrongPass!2026",
    )

    with app1.app_context():
        db = get_db_session()
        uuid_row = db.execute(
            text("SELECT database_instance_uuid FROM database_identity WHERE id = 1")
        ).scalar_one()
        assert uuid_row == initial_uuid
        cust_count = db.execute(
            text("SELECT count(*) FROM customers WHERE email = :e"), {"e": ua["email"]}
        ).scalar_one()
        assert cust_count == 1

    # Sign out A -> Sign in A using exact registered email and password
    assert ua["client"].post("/api/auth/logout", headers=ua["csrfHeaders"]).status_code == 200
    assert ua["client"].get("/api/customer/profile").status_code == 401
    relogin = ua["client"].post(
        "/api/auth/login",
        json={"email": ua["email"], "password": "InitialStrongPass!2026"},
    )
    assert relogin.status_code == 200
    csrf_a = {"X-CSRF-Token": relogin.get_json()["data"]["csrfToken"]}

    dep_res = ua["client"].post(
        "/api/deposit",
        headers=csrf_a,
        json={
            "valueDate": "2026-12-24",
            "entryMode": "auto",
            "targetAccountNumber": acc_a,
            "targetIfscCode": ua["auth"]["mockIfscCode"],
            "denominations": {"500": 10},
        },
    )
    assert dep_res.status_code == 200
    dep_uid_a = dep_res.get_json()["data"]["transactionUid"]

    assert ua["client"].post(
        "/api/withdraw",
        headers=csrf_a,
        json={
            "valueDate": "2026-12-24",
            "entryMode": "auto",
            "accountNumber": acc_a,
            "mockIfscCode": ua["auth"]["mockIfscCode"],
            "denominations": {"500": 2},
        },
    ).status_code == 200

    assert ua["client"].post(
        "/api/transfer",
        headers=csrf_a,
        json={
            "valueDate": "2026-12-24",
            "recipientAccountNumber": ub["auth"]["accountNumber"],
            "recipientIfscCode": ub["auth"]["mockIfscCode"],
            "denominations": {"500": 2},
        },
    ).status_code == 200

    card_id = ua["client"].post(
        "/api/cards/apply",
        headers=csrf_a,
        json={"cardCategory": "debit", "pin": "1122", "confirmPin": "1122"},
    ).get_json()["data"]["card"]["id"]

    for _ in range(2):
        assert ua["client"].post("/api/atm/verify-pin", headers=csrf_a, json={"cardId": card_id, "pin": "9999"}).status_code == 401
    assert ua["client"].post("/api/atm/verify-pin", headers=csrf_a, json={"cardId": card_id, "pin": "9999"}).status_code == 403

    assert ua["client"].post(
        "/api/email/send-otp",
        headers=csrf_a,
        json={"email": ua["email"], "purpose": "card_reactivation"},
    ).status_code == 200
    rec_tok = ua["client"].post(
        "/api/cards/recovery/verify",
        headers=csrf_a,
        json={"cardId": card_id, "verificationMode": "otp", "purpose": "reactivate", "otp": codes[-1]},
    ).get_json()["data"]["recoveryToken"]
    assert ua["client"].post(
        "/api/cards/reactivate",
        headers=csrf_a,
        json={
            "cardId": card_id,
            "verificationMode": "otp",
            "recoveryToken": rec_tok,
            "newPin": "4829",
            "confirmNewPin": "4829",
        },
    ).status_code == 200

    sup_resp = ua["client"].post(
        "/api/customer/support-requests",
        headers=csrf_a,
        json={
            "category": "card",
            "subject": "Verify card reactivation audit trail",
            "description": "Confirming support ticket creation and persistence across restarts.",
        },
    )
    assert sup_resp.status_code == 201
    sup_uid = sup_resp.get_json()["data"]["requestUid"]

    assert ub["client"].patch(
        f"/api/customer/support-requests/{sup_uid}/close",
        headers=ub["csrfHeaders"],
        json={},
    ).status_code == 404

    monkeypatch.setattr(
        requests,
        "post",
        lambda url, **kwargs: type(
            "Resp",
            (),
            {
                "raise_for_status": lambda self: None,
                "json": lambda self: {"choices": [{"message": {"content": "Your card request is documented."}}]},
            },
        )(),
    )
    app1.config["LLM_PROVIDER"] = "openai_compatible"
    app1.config["LLM_API_KEY"] = "mock-key"
    app1.config["LLM_MODEL"] = "mock-model"
    ai_chat = ua["client"].post(
        "/api/ai/chat",
        headers=csrf_a,
        json={"message": "Help with statement; otp=999888 pin=7788"},
    )
    assert ai_chat.status_code == 200
    conv_id = ai_chat.get_json()["data"]["conversationId"]
    assert "999888" not in ai_chat.get_json()["data"]["userMessage"]["contentText"]
    assert "7788" not in ai_chat.get_json()["data"]["userMessage"]["contentText"]

    assert ub["client"].get(f"/api/ai/conversations/{conv_id}").status_code == 404
    assert ub["client"].get(f"/api/transactions/{dep_uid_a}").status_code == 404
    b_tx_uids = [item["transactionUid"] for item in ub["client"].get("/api/transactions").get_json()["data"]["items"]]
    assert dep_uid_a not in b_tx_uids
    b_cards = ub["client"].get("/api/cards").get_json()["data"]
    assert all(c["id"] != card_id for c in b_cards["activeCards"] + b_cards["deactivatedCards"])
    b_sups = ub["client"].get("/api/customer/support-requests").get_json()["data"]["items"]
    assert all(s["requestUid"] != sup_uid for s in b_sups)

    # Shut down Flask #1 completely and boot fresh Flask #2 on SAME DB1 + DB2
    app1.extensions["db_engine"].dispose()
    app1.extensions["admin_db_engine"].dispose()

    app2 = create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "qa",
            "SQLITE_CUSTOMER_DB_PATH": str(qa_cust_db),
            "SQLITE_ADMIN_DB_PATH": str(qa_admin_db),
            "OWNER_ENCRYPTION_KEY": "qa-owner-encryption-key-separate-from-db",
            "SMTP_USERNAME": "qa-smtp-user",
            "SMTP_PASSWORD": "qa-smtp-password",
            "SMTP_SENDER_EMAIL": "qa@example.invalid",
        }
    )
    assert app2.extensions["db_runtime"]["databaseInstanceUuid"] == initial_uuid
    assert app2.extensions["admin_db_runtime"]["databaseInstanceUuid"] == initial_admin_uuid

    codes2 = _spy_otp(monkeypatch)
    c_restart = app2.test_client()
    login2 = c_restart.post(
        "/api/auth/login",
        json={"email": ua["email"], "password": "InitialStrongPass!2026"},
    )
    assert login2.status_code == 200
    assert login2.get_json()["data"]["customerId"] == cid_a
    dash2 = c_restart.get("/api/dashboard/summary").get_json()["data"]
    assert dash2["account"]["accountNumber"] == acc_a
    assert dash2["kpis"]["balancePaise"] == 300_000

    sup_list = c_restart.get("/api/customer/support-requests").get_json()["data"]["items"]
    assert any(item["requestUid"] == sup_uid for item in sup_list)
    convs2 = c_restart.get("/api/ai/conversations").get_json()["data"]
    assert any(item["id"] == conv_id for item in convs2)
    notifs2 = c_restart.get("/api/notifications").get_json()["data"]["items"]
    assert len(notifs2) >= 4

    assert c_restart.post("/api/email/send-otp", json={"email": ua["email"], "purpose": "forgot_password"}).status_code == 200
    ver2 = c_restart.post(
        "/api/email/verify-otp",
        json={"email": ua["email"], "otp": codes2[-1], "purpose": "forgot_password"},
    )
    assert ver2.status_code == 200
    reset_tok = ver2.get_json()["data"]["resetToken"]
    assert reset_tok

    assert c_restart.post(
        "/api/auth/reset-password",
        json={
            "email": ua["email"],
            "verificationMode": "otp",
            "resetToken": reset_tok,
            "newPassword": "UpdatedStrongPass!2027",
            "confirmPassword": "UpdatedStrongPass!2027",
        },
    ).status_code == 200

    assert c_restart.post(
        "/api/auth/login",
        json={"email": ua["email"], "password": "InitialStrongPass!2026"},
    ).status_code == 401
    login_new = c_restart.post(
        "/api/auth/login",
        json={"email": ua["email"], "password": "UpdatedStrongPass!2027"},
    )
    assert login_new.status_code == 200
    assert login_new.get_json()["data"]["customerId"] == cid_a
    assert app2.extensions["db_runtime"]["databaseInstanceUuid"] == initial_uuid

    with app2.app_context():
        db2 = get_db_session()
        assert db2.execute(text("SELECT count(*) FROM customers WHERE email = :e"), {"e": ua["email"]}).scalar_one() == 1

    bak_info = backup_sqlite_database(qa_cust_db, backup_db)
    assert bak_info["ok"] is True
    assert bak_info["foreignKeyViolations"] == 0
    restored_info = restore_sqlite_database(backup_db, tmp_path / "qa_restored.db")
    assert restored_info["ok"] is True
    assert verify_sqlite_database(qa_cust_db)["ok"] is True

    app2.extensions["db_engine"].dispose()
    app2.extensions["admin_db_engine"].dispose()


def test_otp_hourly_5_and_daily_10_quotas_per_person_across_purposes(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Part 6: 5/hr and 10/day aggregate per-person quotas across purposes & email casing."""
    _spy_otp(monkeypatch)
    u = register_customer_via_http(app, monkeypatch, email="otp.quota@example.invalid", first_name="Rhea")
    c, h = u["client"], u["csrfHeaders"]
    now = datetime.now(timezone.utc)

    # Note: register_customer_via_http already sent 1 'registration' OTP for otp.quota@example.invalid!
    # Add 4 forgot_password OTPs within last 30 minutes -> total aggregate = 5/hr for this person
    with app.app_context():
        db = get_db_session()
        cust = db.execute(select(Customer).where(Customer.email == u["email"])).scalar_one()
        for idx in range(4):
            db.add(
                EmailVerificationOtp(
                    email=u["email"],
                    purpose="forgot_password",
                    customer_id=cust.id,
                    otp_hash=f"salt$hr{idx}",
                    status="invalidated",
                    expires_at=(now + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    resend_available_at=(now - timedelta(seconds=120)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    delivery_status="smtp_accepted",
                    created_at=(now - timedelta(minutes=10 + idx)).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                )
            )
        db.commit()

    # 6th request in hour blocked (even with different casing)
    hr_resp = c.post("/api/email/send-otp", json={"email": "OTP.QUOTA@EXAMPLE.INVALID", "purpose": "forgot_password"})
    assert hr_resp.status_code == 429
    hr_body = hr_resp.get_json()
    assert hr_body["error"]["code"] == "OTP_HOURLY_LIMIT_REACHED"
    assert hr_body["error"]["details"]["hourlyLimitReached"] is True
    assert hr_body["error"]["details"]["scope"] == "per_person"
    assert hr_body["error"]["details"]["retryAfterSeconds"] > 0

    # Switching to card_reactivation CANNOT bypass the per-person 5/hr cap!
    cross_purpose_blocked = c.post(
        "/api/email/send-otp",
        headers=h,
        json={"email": u["email"], "purpose": "card_reactivation"},
    )
    assert cross_purpose_blocked.status_code == 429
    assert cross_purpose_blocked.get_json()["error"]["code"] == "OTP_HOURLY_LIMIT_REACHED"

    # Unauthenticated calls to protected purposes or owner_verification on /api/email/* MUST be blocked
    anon = app.test_client()
    assert anon.post("/api/email/send-otp", json={"email": u["email"], "purpose": "card_reactivation"}).status_code == 401
    assert anon.post("/api/email/send-otp", json={"email": u["email"], "purpose": "owner_verification"}).status_code == 403

    # Add 5 older OTPs (> 1 hour ago, same UTC day) -> aggregate daily total hits 10/day
    with app.app_context():
        db = get_db_session()
        cust = db.execute(select(Customer).where(Customer.email == u["email"])).scalar_one()
        for idx in range(5):
            db.add(
                EmailVerificationOtp(
                    email=u["email"],
                    purpose="account_reactivation",
                    customer_id=cust.id,
                    otp_hash=f"salt$day{idx}",
                    status="invalidated",
                    expires_at=(now + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    resend_available_at=(now - timedelta(minutes=90)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    delivery_status="smtp_accepted",
                    created_at=now.strftime("%Y-%m-%dT00:00:01.000Z"),
                )
            )
        db.commit()

    day_resp = c.post("/api/email/send-otp", json={"email": u["email"], "purpose": "forgot_password"})
    assert day_resp.status_code == 429
    assert day_resp.get_json()["error"]["code"] == "OTP_DAILY_LIMIT_REACHED"
    assert day_resp.get_json()["error"]["details"]["dailyLimitReached"] is True
    assert day_resp.get_json()["error"]["details"]["scope"] == "per_person"


def test_legacy_db1_with_legacy_owner_tables_splits_cleanly_to_db2(tmp_path: pathlib.Path) -> None:
    """Verify legacy DB1 (old owner_* tables + 3-option gender CHECK) upgrades & splits cleanly to DB1+DB2."""
    import sqlite3
    from app import create_app

    legacy_db1 = tmp_path / "legacy_customer.db"
    fresh_db2 = tmp_path / "split_admin.db"

    # Build legacy DB1 matching mockstra_bank.db's exact pre-cutover schema differences
    conn = sqlite3.connect(str(legacy_db1))
    conn.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_code TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE,
            email_verified INTEGER NOT NULL DEFAULT 0,
            email_verified_at TEXT,
            password_hash TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            failed_login_attempts INTEGER NOT NULL DEFAULT 0,
            locked_until TEXT,
            created_at TEXT NOT NULL DEFAULT '2026-12-23T06:00:00Z',
            updated_at TEXT NOT NULL DEFAULT '2026-12-23T06:00:00Z'
        );
        CREATE TABLE customer_profiles (
            customer_id INTEGER PRIMARY KEY REFERENCES customers(id) ON DELETE CASCADE,
            first_name TEXT NOT NULL,
            middle_name TEXT NOT NULL DEFAULT '',
            last_name TEXT NOT NULL,
            gender TEXT NOT NULL CHECK (gender IN ('Male', 'Female', 'Prefer not to say / Not specified')),
            date_of_birth TEXT NOT NULL,
            mobile_number TEXT,
            updated_at TEXT NOT NULL DEFAULT '2026-12-23T06:00:00Z'
        );
        CREATE TABLE owner_identity (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            customer_id INTEGER NOT NULL UNIQUE REFERENCES customers(id) ON DELETE RESTRICT,
            display_name TEXT NOT NULL,
            email TEXT NOT NULL,
            provisioned_at TEXT NOT NULL DEFAULT '2026-12-23T06:00:00Z'
        );
        CREATE TABLE owner_verification_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            method TEXT NOT NULL,
            succeeded INTEGER NOT NULL DEFAULT 0,
            ip_address TEXT,
            created_at TEXT NOT NULL DEFAULT '2026-12-23T06:00:00Z'
        );
        CREATE TABLE owner_verification_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            token_hash TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            revoked_at TEXT,
            created_at TEXT NOT NULL DEFAULT '2026-12-23T06:00:00Z'
        );
        CREATE TABLE owner_audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER,
            action TEXT NOT NULL,
            entity_type TEXT,
            entity_id TEXT,
            metadata_json TEXT,
            ip_address TEXT,
            created_at TEXT NOT NULL DEFAULT '2026-12-23T06:00:00Z'
        );
        INSERT INTO customers (id, customer_code, email, email_verified, password_hash, status)
        VALUES (1, 'MCUST000001', 'legacy.user@example.invalid', 1, 'hash1', 'active');
        INSERT INTO customer_profiles (customer_id, first_name, middle_name, last_name, gender, date_of_birth)
        VALUES (1, 'Legacy', '', 'Customer', 'Male', '1997-01-01');
        """
    )
    conn.commit()
    conn.close()

    app = create_app(
        {
            "TESTING": False,
            "FLASK_ENV": "development",
            "ALLOW_AUTO_DB_INIT": True,
            "SQLITE_CUSTOMER_DB_PATH": str(legacy_db1),
            "SQLITE_DB_PATH": str(legacy_db1),
            "SQLITE_ADMIN_DB_PATH": str(fresh_db2),
            "OWNER_ENCRYPTION_KEY": "legacy-split-test-enc-key",
        }
    )
    try:
        migs = app.extensions["db_runtime"]["migrationsApplied"]
        assert "legacy_owner_tables_split_to_db2" in migs
        assert "customer_profiles_gender_4_options" in migs
        assert "database_identity" in migs
        assert app.extensions["db_runtime"]["backupCreated"] is not None if "backupCreated" in app.extensions["db_runtime"] else True

        c1 = sqlite3.connect(str(legacy_db1))
        t1 = {r[0] for r in c1.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert not (t1 & {"owner_identity", "owner_verification_attempts", "owner_verification_sessions", "owner_audit_logs"})
        assert c1.execute("SELECT count(*) FROM customers").fetchone()[0] == 1
        assert c1.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert c1.execute("PRAGMA foreign_key_check").fetchall() == []
        c1.close()

        c2 = sqlite3.connect(str(fresh_db2))
        t2 = {r[0] for r in c2.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"owner_identity", "owner_recovery_questions", "admin_otp_records", "owner_audit_logs", "database_identity"}.issubset(t2)
        assert "customers" not in t2
        assert c2.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        c2.close()
    finally:
        for k in ("db_engine", "admin_db_engine"):
            eng = app.extensions.get(k)
            if eng is not None:
                eng.dispose()


def test_testing_override_never_touches_env_live_admin_db(tmp_path: pathlib.Path, monkeypatch) -> None:
    """Ensure passing SQLITE_DB_PATH or TESTING=True isolates DB2 and never touches .env's live admin DB."""
    from app import create_app

    sentinel_admin = tmp_path / "live_admin_sentinel.db"
    sentinel_bytes = b"DO_NOT_TOUCH_SENTINEL"
    sentinel_admin.write_bytes(sentinel_bytes)
    monkeypatch.setenv("SQLITE_ADMIN_DB_PATH", str(sentinel_admin))

    isolated_cust = tmp_path / "test_only_cust.db"
    app = create_app({"TESTING": True, "FLASK_ENV": "testing", "SQLITE_DB_PATH": str(isolated_cust)})
    try:
        adm_path = pathlib.Path(app.extensions["admin_db_runtime"]["pragmaDatabaseListFile"]).resolve()
        assert adm_path != sentinel_admin.resolve()
        assert sentinel_admin.read_bytes() == sentinel_bytes
    finally:
        for k in ("db_engine", "admin_db_engine"):
            eng = app.extensions.get(k)
            if eng is not None:
                eng.dispose()


def test_sqlite_foreign_keys_locked_prefixes_and_dev_seed_gate(tmp_path: pathlib.Path) -> None:
    """Verify PRAGMA foreign_keys=ON on DB1+DB2 engines, locked prefixes, and ALLOW_DEV_SEED=false default."""
    cust_db = tmp_path / "fk_cust.db"
    admin_db = tmp_path / "fk_admin.db"
    app = create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "testing",
            "SQLITE_CUSTOMER_DB_PATH": str(cust_db),
            "SQLITE_ADMIN_DB_PATH": str(admin_db),
        }
    )
    try:
        assert app.config["ACCOUNT_NUMBER_PREFIX"] == "482916375028"
        assert app.config["MOCK_IFSC_PREFIX"] == "MOCK"
        assert app.config["ALLOW_DEV_SEED"] is False

        with app.app_context():
            db1 = get_db_session()
            db2 = get_admin_db_session()
            assert int(db1.execute(text("PRAGMA foreign_keys;")).scalar_one()) == 1
            assert int(db2.execute(text("PRAGMA foreign_keys;")).scalar_one()) == 1

            seq_acct = db1.execute(text("SELECT prefix FROM account_number_sequences WHERE is_active = 1")).scalar_one()
            seq_ifsc = db1.execute(text("SELECT prefix FROM mock_ifsc_sequences WHERE is_active = 1")).scalar_one()
            assert seq_acct == "482916375028"
            assert seq_ifsc == "MOCK"
    finally:
        for k in ("db_engine", "admin_db_engine"):
            eng = app.extensions.get(k)
            if eng is not None:
                eng.dispose()


def test_owner_encryption_key_rotation_and_rollback_isolated(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify isolated DB2 key rotation (AES-GCM + all HMACs + admin_otp_records) and full rollback."""
    import sqlite3
    from cryptography.exceptions import InvalidTag
    from app.services import owner_service
    from app.utils.errors import ApiError
    from scripts.rotate_owner_encryption_key import (
        _decrypt_with_enc_key,
        _derive_keys,
        _hmac_with_mac_key,
        rollback_owner_encryption_key,
        rotate_owner_encryption_key,
        verify_db2_encryption,
    )

    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    monkeypatch.setattr(owner_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)

    key_a = "synthetic-owner-key-alpha-0123456789abcdef0123456789abcdef012345"
    key_b = "synthetic-owner-key-bravo-fedcba9876543210fedcba9876543210fedcba"

    db1_path = (tmp_path / "rot_customer.db").resolve()
    db2_orig = (tmp_path / "rot_admin_orig.db").resolve()
    db2_copy = (tmp_path / "rot_admin_copy.db").resolve()
    backup_path = (tmp_path / "backups" / "rot_admin.pre-rotation.db").resolve()

    app_a = create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "development",
            "SECRET_KEY": "rot-test-flask-secret-key-0123456789abcdef0123456789abcdef",
            "OWNER_ENCRYPTION_KEY": key_a,
            "SQLITE_CUSTOMER_DB_PATH": str(db1_path),
            "SQLITE_ADMIN_DB_PATH": str(db2_orig),
            "SMTP_USERNAME": "rot-smtp-user",
            "SMTP_PASSWORD": "rot-smtp-password",
            "SMTP_SENDER_EMAIL": "rot-sender@example.invalid",
        }
    )
    try:
        owner_user = register_customer_via_http(
            app_a,
            monkeypatch,
            email="synthetic.owner@example.invalid",
            first_name="Aarav",
            last_name="Sharma",
            password="OwnerSynthPass!2026",
        )
        cust_id = int(owner_user["auth"]["customerId"])

        with app_a.app_context():
            cust_db = get_db_session()
            admin_db = get_admin_db_session()
            owner_service.setup_owner_identity(
                admin_db,
                cust_db,
                full_name="Aarav Sharma",
                dob="1997-08-15",
                email="synthetic.owner@example.invalid",
                bootstrap_secret="SynthBootstrapSecret#2026",
                principal_id="MOWN-SYNTH-ROT-01",
                recovery_answers=[(1, "School"), (2, "Hero"), (3, "Friend")],
            )
            cust_stub = type("_CustStub", (), {"id": cust_id})()
            owner_info = owner_service.require_eligible_owner(cust_db, admin_db, cust_stub, allow_setup=True)

            # Issue 2 OTP rows in DB2 encrypted/HMAC'd under Key A and issue an active admin session
            owner_service.send_admin_otp(admin_db, owner_info, purpose="owner_verification")
            admin_db.execute(
                text("UPDATE admin_otp_records SET resend_available_at = '2020-01-01T00:00:00.000Z'")
            )
            admin_db.commit()
            owner_service.send_admin_otp(admin_db, owner_info, purpose="owner_verification")
            owner_service._issue_admin_session(admin_db, owner_info, auth_level="full", ttl_minutes=10)
            admin_db.commit()

            prov_res = owner_service.provision_owner(
                cust_db,
                admin_db,
                owner_info,
                approve_provisioning=True,
                bootstrap_secret="SynthBootstrapSecret#2026",
            )
            assert prov_res["provisioned"] is True
    finally:
        app_a.extensions["db_engine"].dispose()
        app_a.extensions["admin_db_engine"].dispose()

    # Copy isolated DB2 and verify initial Key A integrity + DB1 customer match
    backup_sqlite_database(db2_orig, db2_copy)
    pre_verify = verify_db2_encryption(
        db2_copy, key=key_a, rejected_key=key_b, customer_db_path=db1_path
    )
    assert pre_verify["ok"] is True
    assert pre_verify["adminOtpCount"] == 2
    assert pre_verify["customerRecordMatched"] is True

    # Rotate Key A -> Key B on isolated copy (creates verified backup first)
    rot_res = rotate_owner_encryption_key(
        db_path=db2_copy,
        old_key=key_a,
        new_key=key_b,
        backup_path=backup_path,
        customer_db_path=db1_path,
    )
    assert rot_res["ok"] is True
    assert rot_res["otpRowsUpdated"] == 2
    assert rot_res["sessionsRevoked"] >= 1
    assert backup_path.exists()
    assert verify_db2_encryption(backup_path, key=key_a, rejected_key=key_b)["ok"] is True

    # Direct cryptographic verification on rotated DB2: Key A fails decryption/HMACs; Key B succeeds
    enc_a, mac_a = _derive_keys(key_a)
    enc_b, mac_b = _derive_keys(key_b)
    conn = sqlite3.connect(str(db2_copy))
    try:
        fn_enc, em_enc, dob_enc, fn_mac, em_mac, dob_mac = conn.execute(
            "SELECT full_name_enc, email_enc, dob_enc, full_name_hmac, email_hmac, dob_hmac FROM owner_identity WHERE id = 1"
        ).fetchone()
        for ct in (fn_enc, em_enc, dob_enc):
            with pytest.raises(InvalidTag):
                _decrypt_with_enc_key(enc_a, ct)

        assert _decrypt_with_enc_key(enc_b, fn_enc) == "Aarav Sharma"
        assert _decrypt_with_enc_key(enc_b, em_enc) == "synthetic.owner@example.invalid"
        assert _decrypt_with_enc_key(enc_b, dob_enc) == "1997-08-15"

        assert fn_mac != _hmac_with_mac_key(mac_a, "full_name", "aarav sharma")
        assert em_mac != _hmac_with_mac_key(mac_a, "email", "synthetic.owner@example.invalid")
        assert dob_mac != _hmac_with_mac_key(mac_a, "dob", "1997-08-15")
        assert fn_mac == _hmac_with_mac_key(mac_b, "full_name", "aarav sharma")
        assert em_mac == _hmac_with_mac_key(mac_b, "email", "synthetic.owner@example.invalid")
        assert dob_mac == _hmac_with_mac_key(mac_b, "dob", "1997-08-15")

        otp_hmacs = [r[0] for r in conn.execute("SELECT email_hmac FROM admin_otp_records").fetchall()]
        assert len(otp_hmacs) == 2
        assert all(h == em_mac for h in otp_hmacs)

        active_sess_cnt = conn.execute(
            "SELECT count(*) FROM owner_verification_sessions WHERE revoked_at IS NULL"
        ).fetchone()[0]
        assert int(active_sess_cnt) == 0
        rot_audit_cnt = conn.execute(
            "SELECT count(*) FROM owner_audit_logs WHERE action = 'owner_encryption_key_rotated'"
        ).fetchone()[0]
        assert int(rot_audit_cnt) == 1
    finally:
        conn.close()

    # Boot Flask under Key B (succeeds) vs old Key A (rejected)
    app_b = create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "development",
            "SECRET_KEY": "rot-test-flask-secret-key-0123456789abcdef0123456789abcdef",
            "OWNER_ENCRYPTION_KEY": key_b,
            "SQLITE_CUSTOMER_DB_PATH": str(db1_path),
            "SQLITE_ADMIN_DB_PATH": str(db2_copy),
        }
    )
    try:
        with app_b.app_context():
            cust_stub = type("_CustStub", (), {"id": cust_id})()
            resolved_owner = owner_service.require_eligible_owner(get_db_session(), get_admin_db_session(), cust_stub)
            assert resolved_owner["ownerPrincipalId"] == "MOWN-SYNTH-ROT-01"
            assert resolved_owner["email"] == "synthetic.owner@example.invalid"
            summary = owner_service.get_admin_dashboard_summary(get_db_session(), get_admin_db_session())
            assert summary["total_customers"] == 1
    finally:
        app_b.extensions["db_engine"].dispose()
        app_b.extensions["admin_db_engine"].dispose()

    app_wrong = create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "development",
            "SECRET_KEY": "rot-test-flask-secret-key-0123456789abcdef0123456789abcdef",
            "OWNER_ENCRYPTION_KEY": key_a,
            "SQLITE_CUSTOMER_DB_PATH": str(db1_path),
            "SQLITE_ADMIN_DB_PATH": str(db2_copy),
        }
    )
    try:
        with app_wrong.app_context():
            cust_stub = type("_CustStub", (), {"id": cust_id})()
            with pytest.raises(ApiError, match="not the authorized owner"):
                owner_service.require_eligible_owner(get_db_session(), get_admin_db_session(), cust_stub)
    finally:
        app_wrong.extensions["db_engine"].dispose()
        app_wrong.extensions["admin_db_engine"].dispose()

    # Rollback from verified backup restores Key A validity and rejects Key B
    rb_res = rollback_owner_encryption_key(
        db_path=db2_copy,
        backup_path=backup_path,
        expected_key=key_a,
        rejected_key=key_b,
        customer_db_path=db1_path,
    )
    assert rb_res["ok"] is True
    assert rb_res["integrity"] == "ok"
    assert rb_res["foreignKeyViolations"] == 0
    assert rb_res["verification"]["decryptionValidUtf8"] is True
    assert rb_res["verification"]["adminOtpHmacsMatchOwner"] is True
    assert rb_res["verification"]["rejectedKeyFailedDecryption"] is True

    app_restored = create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "development",
            "SECRET_KEY": "rot-test-flask-secret-key-0123456789abcdef0123456789abcdef",
            "OWNER_ENCRYPTION_KEY": key_a,
            "SQLITE_CUSTOMER_DB_PATH": str(db1_path),
            "SQLITE_ADMIN_DB_PATH": str(db2_copy),
        }
    )
    try:
        with app_restored.app_context():
            cust_stub = type("_CustStub", (), {"id": cust_id})()
            restored_owner = owner_service.require_eligible_owner(get_db_session(), get_admin_db_session(), cust_stub)
            assert restored_owner["ownerPrincipalId"] == "MOWN-SYNTH-ROT-01"
            assert restored_owner["email"] == "synthetic.owner@example.invalid"
    finally:
        app_restored.extensions["db_engine"].dispose()
        app_restored.extensions["admin_db_engine"].dispose()
