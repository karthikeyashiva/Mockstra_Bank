"""Step 1 verification tests: Flask app factory, 13 blueprints, CORS, security headers, and route guards."""

from __future__ import annotations

import pathlib

import pytest

from app import create_app


@pytest.fixture()
def step1_app(tmp_path: pathlib.Path):
    db_file = tmp_path / "step1_routes.db"
    app = create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "testing",
            "SECRET_KEY": "step1-unit-test-secret-not-production",
            "SQLITE_DB_PATH": str(db_file),
            "CORS_ALLOWED_ORIGINS": ["http://localhost:5173"],
            "SMTP_USERNAME": "",
            "SMTP_PASSWORD": "",
            "SMTP_SENDER_EMAIL": "",
            "LLM_PROVIDER": "unconfigured",
            "LLM_API_KEY": "",
            "LLM_MODEL": "",
            "EMBEDDING_PROVIDER": "",
            "EMBEDDING_MODEL": "",
            "EMBEDDING_API_KEY": "",
            "VOICE_STT_PROVIDER": "",
            "VOICE_TTS_PROVIDER": "",
            "WEB_SEARCH_PROVIDER": "",
        }
    )
    yield app
    app.extensions["db_engine"].dispose()
    app.extensions["admin_db_engine"].dispose()


def test_app_factory_registers_all_blueprints_and_health(step1_app) -> None:
    expected_blueprints = {
        "auth",
        "email",
        "customer",
        "dashboard",
        "deposit",
        "withdrawal",
        "atm",
        "cards",
        "transfer",
        "analytics",
        "transactions",
        "notifications",
        "ai",
        "admin",
    }
    assert set(step1_app.blueprints.keys()) == expected_blueprints

    rules = {rule.rule: rule.methods for rule in step1_app.url_map.iter_rules()}
    expected_paths = [
        "/api/health",
        "/api/auth/session",
        "/api/auth/registration-media",
        "/api/auth/register",
        "/api/auth/login",
        "/api/auth/logout",
        "/api/auth/me",
        "/api/auth/forgot-password",
        "/api/auth/reset-password",
        "/api/email/send-otp",
        "/api/email/verify-otp",
        "/api/customer/profile",
        "/api/customer/documents",
        "/api/customer/documents/<string:doc_category>",
        "/api/customer/documents/<int:document_id>",
        "/api/customer/signature/blob",
        "/api/customer/reactivation-options",
        "/api/customer/account-status",
        "/api/dashboard/summary",
        "/api/deposit",
        "/api/deposit/history",
        "/api/withdraw",
        "/api/withdraw/history",
        "/api/atm/cards",
        "/api/atm/verify-pin",
        "/api/atm/transaction",
        "/api/atm/balance",
        "/api/atm/mini-statement",
        "/api/cards",
        "/api/cards/active",
        "/api/cards/deactivated",
        "/api/cards/apply",
        "/api/cards/limit",
        "/api/cards/deactivate",
        "/api/cards/reactivate",
        "/api/cards/reset-pin",
        "/api/transfer/verify-recipient",
        "/api/transfer",
        "/api/transfer/history",
        "/api/analytics/daily",
        "/api/analytics/monthly",
        "/api/analytics/yearly",
        "/api/analytics/custom",
        "/api/transactions",
        "/api/transactions/<string:transaction_uid>",
        "/api/transactions/<string:transaction_uid>/receipt",
        "/api/notifications",
        "/api/notifications/<int:notification_id>/read",
        "/api/notifications/read-all",
        "/api/ai/status",
        "/api/ai/conversations",
        "/api/ai/conversations/<int:conversation_id>",
        "/api/ai/upload",
        "/api/ai/chat",
        "/api/ai/messages/<int:message_id>/audio",
        "/api/ai/transcribe",
        "/api/admin/access-status",
        "/api/admin/identity",
        "/api/admin/recovery-options",
        "/api/admin/recovery-verify",
        "/api/admin/recovery-complete",
        "/api/admin/logout",
        "/api/admin/support-requests",
        "/api/admin/platform-audit",
    ]
    for path in expected_paths:
        assert path in rules, f"Missing route rule: {path}"

    client = step1_app.test_client()
    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200
    body = health_resp.get_json()
    assert body["success"] is True
    assert body["data"]["database"] == "sqlite"
    assert health_resp.headers["X-Content-Type-Options"] == "nosniff"
    assert health_resp.headers["X-Frame-Options"] == "DENY"
    assert health_resp.headers["Cache-Control"] == "no-store"


def test_cors_allowlist_and_unauthenticated_guards(step1_app) -> None:
    client = step1_app.test_client()

    # Allowed CORS origin gets headers; unknown origin is not reflected
    allowed_opt = client.options("/api/auth/login", headers={"Origin": "http://localhost:5173"})
    assert allowed_opt.status_code == 204
    assert allowed_opt.headers.get("Access-Control-Allow-Origin") == "http://localhost:5173"
    assert allowed_opt.headers.get("Access-Control-Allow-Credentials") == "true"

    blocked_opt = client.options("/api/auth/login", headers={"Origin": "https://untrusted.example"})
    assert blocked_opt.status_code == 204
    assert "Access-Control-Allow-Origin" not in blocked_opt.headers

    # All protected module endpoints reject unauthenticated callers with 401
    protected_calls = [
        ("GET", "/api/auth/me"),
        ("POST", "/api/auth/logout"),
        ("GET", "/api/customer/profile"),
        ("GET", "/api/dashboard/summary"),
        ("POST", "/api/deposit"),
        ("POST", "/api/withdraw"),
        ("GET", "/api/atm/cards"),
        ("GET", "/api/cards"),
        ("POST", "/api/transfer"),
        ("GET", "/api/analytics/daily"),
        ("GET", "/api/transactions"),
        ("GET", "/api/notifications"),
        ("GET", "/api/ai/status"),
        ("POST", "/api/ai/chat"),
    ]
    for method, url in protected_calls:
        resp = client.open(url, method=method, json={})
        assert resp.status_code == 401, f"{method} {url} returned {resp.status_code}"
        assert resp.get_json()["error"]["code"] == "UNAUTHORIZED"


def test_auth_session_draft_and_route_cookie_wiring(step1_app) -> None:
    client = step1_app.test_client()

    draft_resp = client.post("/api/auth/session", json={})
    assert draft_resp.status_code == 200
    token = draft_resp.get_json()["data"]["registrationSessionToken"]
    assert token

    # Validation check: empty registration payload rejected cleanly via Pydantic route parser (422)
    invalid_reg = client.post("/api/auth/register", json={"registrationSessionToken": token})
    assert invalid_reg.status_code == 422
    assert invalid_reg.get_json()["error"]["code"] == "VALIDATION_ERROR"

    # Typed signature draft upload via /api/auth/registration-media works cleanly
    sig_resp = client.post(
        "/api/auth/registration-media",
        json={
            "registrationSessionToken": token,
            "mediaKind": "signature",
            "signatureType": "type",
            "typedText": "Karthik",
        },
    )
    assert sig_resp.status_code == 200
    assert sig_resp.get_json()["data"]["typedText"] == "Karthik"
