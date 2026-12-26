"""Production configuration validation, CLI initialization guards, and Waitress WSGI smoke tests."""

from __future__ import annotations

import os
import pathlib
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from typing import Any

import pytest
import requests
from waitress import create_server

from app import create_app
from app.extensions import get_db_session
from app.services import otp_service
from app.utils.dev_seed import run_dev_seed
from run import main as run_main
from tests.conftest import register_customer_via_http


def _clear_dev_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear backend/.env local-dev overrides so production defaults are evaluated cleanly."""
    for var in (
        "FLASK_ENV",
        "SECRET_KEY",
        "OWNER_ENCRYPTION_KEY",
        "SESSION_COOKIE_SECURE",
        "CORS_ALLOWED_ORIGINS",
        "SQLITE_DB_PATH",
        "SQLITE_CUSTOMER_DB_PATH",
        "SQLITE_ADMIN_DB_PATH",
        "ALLOW_AUTO_DB_INIT",
        "ALLOW_DEV_SEED",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "SMTP_SENDER_EMAIL",
        "EMBEDDING_PROVIDER",
        "EMBEDDING_MODEL",
        "OCR_PROVIDER",
        "TESSERACT_CMD",
        "TRUST_PROXY_HEADERS",
        "PROXY_FIX_X_FOR",
        "PROXY_FIX_X_PROTO",
        "PROXY_FIX_X_HOST",
        "PROXY_FIX_X_PREFIX",
    ):
        monkeypatch.delenv(var, raising=False)


def _valid_prod_overrides(tmp_path: pathlib.Path, **extra: Any) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "FLASK_ENV": "production",
        "TESTING": False,
        "SECRET_KEY": "prod-strong-secret-key-at-least-sixty-four-chars-0123456789abcdef",
        "OWNER_ENCRYPTION_KEY": "prod-strong-owner-key-at-least-sixty-four-chars-0123456789abcdef",
        "SQLITE_CUSTOMER_DB_PATH": str((tmp_path / "prod_customer.db").resolve()),
        "SQLITE_ADMIN_DB_PATH": str((tmp_path / "prod_admin.db").resolve()),
    }
    cfg.update(extra)
    return cfg


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_production_rejects_missing_and_placeholder_secrets_and_invalid_sqlite_paths(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify FLASK_ENV=production rejects weak secrets, bad SQLite paths, identical DBs, and empty DBs."""
    _clear_dev_env(monkeypatch)

    # 1. Missing and placeholder SECRET_KEY (.env.example & .env.production.example)
    for bad_secret in (
        "",
        "   ",
        "REPLACE_WITH_STRONG_RANDOM_SECRET",
        "CHANGE_TO_64_CHAR_CRYPTOGRAPHICALLY_RANDOM_SECRET",
    ):
        with pytest.raises(RuntimeError, match="SECRET_KEY must be set explicitly in production"):
            create_app(_valid_prod_overrides(tmp_path, SECRET_KEY=bad_secret))

    # 2. Missing and placeholder OWNER_ENCRYPTION_KEY (.env.example & .env.production.example)
    for bad_owner_key in (
        "",
        "   ",
        "REPLACE_WITH_STRONG_OWNER_ENCRYPTION_KEY",
        "CHANGE_TO_64_CHAR_SEPARATE_OWNER_ENCRYPTION_KEY",
    ):
        with pytest.raises(RuntimeError, match="OWNER_ENCRYPTION_KEY must be set explicitly in production"):
            create_app(_valid_prod_overrides(tmp_path, OWNER_ENCRYPTION_KEY=bad_owner_key))

    # 3. Missing, relative, and :memory: SQLITE_CUSTOMER_DB_PATH (and SQLITE_DB_PATH alias)
    for bad_cust in ("", ":memory:", "relative/customer.db", "./customer.db"):
        with pytest.raises(RuntimeError, match="SQLITE_CUSTOMER_DB_PATH"):
            create_app(_valid_prod_overrides(tmp_path, SQLITE_CUSTOMER_DB_PATH=bad_cust))
    with pytest.raises(RuntimeError, match="SQLITE_CUSTOMER_DB_PATH"):
        cfg = _valid_prod_overrides(tmp_path)
        cfg.pop("SQLITE_CUSTOMER_DB_PATH")
        cfg["SQLITE_DB_PATH"] = "relative/alias.db"
        create_app(cfg)

    # 4. Missing, relative, and :memory: SQLITE_ADMIN_DB_PATH
    for bad_admin in ("", ":memory:", "relative/admin.db", "./admin.db"):
        with pytest.raises(RuntimeError, match="SQLITE_ADMIN_DB_PATH"):
            create_app(_valid_prod_overrides(tmp_path, SQLITE_ADMIN_DB_PATH=bad_admin))

    # 5. Identical DB1 and DB2 paths rejected
    same_file = str((tmp_path / "colliding.db").resolve())
    with pytest.raises(RuntimeError, match="physically separate"):
        create_app(
            _valid_prod_overrides(
                tmp_path,
                SQLITE_CUSTOMER_DB_PATH=same_file,
                SQLITE_ADMIN_DB_PATH=same_file,
            )
        )

    # 6. Uninitialized / missing / 0-byte / schema-less production DB files rejected when ALLOW_AUTO_DB_INIT=false
    cust_db = tmp_path / "uninit_customer.db"
    admin_db = tmp_path / "uninit_admin.db"
    with pytest.raises(RuntimeError, match="automatic creation is disabled"):
        create_app(
            _valid_prod_overrides(
                tmp_path,
                SQLITE_CUSTOMER_DB_PATH=str(cust_db.resolve()),
                SQLITE_ADMIN_DB_PATH=str(admin_db.resolve()),
                ALLOW_AUTO_DB_INIT=False,
            )
        )
    assert not cust_db.exists()
    assert not admin_db.exists()

    # Empty 0-byte placeholder files are also rejected cleanly
    cust_db.write_bytes(b"")
    admin_db.write_bytes(b"")
    with pytest.raises(RuntimeError, match="missing or empty"):
        create_app(
            _valid_prod_overrides(
                tmp_path,
                SQLITE_CUSTOMER_DB_PATH=str(cust_db.resolve()),
                SQLITE_ADMIN_DB_PATH=str(admin_db.resolve()),
                ALLOW_AUTO_DB_INIT=False,
            )
        )

    # Non-empty SQLite files lacking required initialized tables are also rejected cleanly
    c1 = sqlite3.connect(str(cust_db))
    c1.execute("CREATE TABLE dummy (id INTEGER PRIMARY KEY);")
    c1.commit()
    c1.close()
    c2 = sqlite3.connect(str(admin_db))
    c2.execute("CREATE TABLE dummy (id INTEGER PRIMARY KEY);")
    c2.commit()
    c2.close()
    with pytest.raises(RuntimeError, match="lacks initialized tables"):
        create_app(
            _valid_prod_overrides(
                tmp_path,
                SQLITE_CUSTOMER_DB_PATH=str(cust_db.resolve()),
                SQLITE_ADMIN_DB_PATH=str(admin_db.resolve()),
                ALLOW_AUTO_DB_INIT=False,
            )
        )


def test_production_init_db_security_defaults_cors_cookies_and_seed_dev_rejection(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify run.py --init-db, subsequent create_app() boot, cookie/CORS hardening, and --seed-dev rejection."""
    _clear_dev_env(monkeypatch)
    cust_db = (tmp_path / "customer_prod.db").resolve()
    admin_db = (tmp_path / "admin_prod.db").resolve()

    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "prod-env-secret-key-0123456789abcdef0123456789abcdef0123456789")
    monkeypatch.setenv("OWNER_ENCRYPTION_KEY", "prod-env-owner-key-0123456789abcdef0123456789abcdef0123456")
    monkeypatch.setenv("SQLITE_CUSTOMER_DB_PATH", str(cust_db))
    monkeypatch.setenv("SQLITE_ADMIN_DB_PATH", str(admin_db))
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://bank.mockstra.example")

    # Explicit one-time production initialization succeeds and exits cleanly (returns 0 without starting dev server)
    assert run_main(["--init-db"]) == 0
    init_out = capsys.readouterr().out
    assert "[Mockstra DB Init]" in init_out
    assert "env=production" in init_out
    assert cust_db.exists() and cust_db.stat().st_size > 0
    assert admin_db.exists() and admin_db.stat().st_size > 0

    # Refuses --seed-dev when FLASK_ENV=production
    with pytest.raises(RuntimeError, match="Refusing to run --seed-dev when FLASK_ENV=production"):
        run_main(["--seed-dev"])

    # Subsequent production WSGI boot with default ALLOW_AUTO_DB_INIT=False succeeds cleanly
    app = create_app()
    try:
        assert app.config["FLASK_ENV"] == "production"
        assert app.config["ALLOW_AUTO_DB_INIT"] is False
        assert app.config["ALLOW_DEV_SEED"] is False
        assert app.config["SESSION_COOKIE_SECURE"] is True
        assert app.config["SESSION_COOKIE_HTTPONLY"] is True
        assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
        assert app.config["CORS_ALLOWED_ORIGINS"] == ["https://bank.mockstra.example"]

        with pytest.raises(RuntimeError, match="Refusing to run dev seed when FLASK_ENV=production"):
            run_dev_seed(app, include_customers=False)

        # Knowledge base documents seeded by --init-db are present in DB1
        with app.app_context():
            from sqlalchemy import text

            kb_docs = {
                row[0]
                for row in get_db_session()
                .execute(text("SELECT original_filename FROM ai_documents"))
                .fetchall()
            }
            assert {"Mockstra_Bank_Policy.md", "Mockstra_ATM_and_Cards_Guide.md"}.issubset(kb_docs)

        # Register cookie probe BEFORE sending first request (Flask 3 setup guard)
        @app.get("/api/_test_prod_cookie")
        def _test_prod_cookie():
            from flask import make_response
            from app.security.sessions import set_session_cookie

            resp = make_response("ok", 200)
            set_session_cookie(resp, "sample-opaque-session-token")
            return resp

        # Strict CORS enforcement & security headers
        client = app.test_client()
        allowed = client.options("/api/auth/login", headers={"Origin": "https://bank.mockstra.example"})
        assert allowed.status_code == 204
        assert allowed.headers.get("Access-Control-Allow-Origin") == "https://bank.mockstra.example"
        assert allowed.headers.get("Access-Control-Allow-Credentials") == "true"

        for disallowed_origin in ("http://localhost:5173", "https://evil.example"):
            blocked = client.options("/api/auth/login", headers={"Origin": disallowed_origin})
            assert blocked.status_code == 204
            assert "Access-Control-Allow-Origin" not in blocked.headers

        # Session cookie attributes on HTTPS login/register response
        cookie_resp = client.get("/api/_test_prod_cookie")
        set_cookie = cookie_resp.headers.get("Set-Cookie", "")
        assert "mockstra_session=" in set_cookie
        assert "Secure" in set_cookie
        assert "HttpOnly" in set_cookie
        assert "SameSite=Lax" in set_cookie
    finally:
        app.extensions["db_engine"].dispose()
        app.extensions["admin_db_engine"].dispose()


def test_waitress_create_server_serves_health_in_production_mode(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify waitress.create_server binds ephemerally and serves /api/health HTTP 200 against temp DBs."""
    _clear_dev_env(monkeypatch)
    cust_db = (tmp_path / "wsgi_customer.db").resolve()
    admin_db = (tmp_path / "wsgi_admin.db").resolve()

    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "wsgi-prod-secret-key-0123456789abcdef0123456789abcdef0123456789")
    monkeypatch.setenv("OWNER_ENCRYPTION_KEY", "wsgi-prod-owner-key-0123456789abcdef0123456789abcdef012345")
    monkeypatch.setenv("SQLITE_CUSTOMER_DB_PATH", str(cust_db))
    monkeypatch.setenv("SQLITE_ADMIN_DB_PATH", str(admin_db))
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://bank.mockstra.example")

    assert run_main(["--init-db"]) == 0
    app = create_app()
    server = create_server(app, host="127.0.0.1", port=0, threads=2)
    port = int(server.effective_port)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    try:
        resp = requests.get(f"http://127.0.0.1:{port}/api/health", timeout=5)
        assert resp.status_code == 200
        payload = resp.json()
        assert payload["success"] is True
        assert payload["data"]["status"] == "ok"
        assert payload["data"]["database"] == "sqlite"
        assert resp.headers["X-Content-Type-Options"] == "nosniff"
        assert resp.headers["X-Frame-Options"] == "DENY"
        assert resp.headers["Cache-Control"] == "no-store"
    finally:
        server.close()
        thread.join(timeout=5)
        app.extensions["db_engine"].dispose()
        app.extensions["admin_db_engine"].dispose()


def test_waitress_serve_cli_boots_and_serves_health_on_isolated_temp_dbs(
    tmp_path: pathlib.Path,
) -> None:
    """Verify the documented `waitress-serve --call app:create_app` CLI boots and serves /api/health."""
    backend_dir = pathlib.Path(__file__).resolve().parent.parent
    cust_db = (tmp_path / "cli_wsgi_customer.db").resolve()
    admin_db = (tmp_path / "cli_wsgi_admin.db").resolve()

    env = os.environ.copy()
    env.update(
        {
            "FLASK_ENV": "production",
            "SECRET_KEY": "cli-wsgi-secret-key-0123456789abcdef0123456789abcdef0123456789",
            "OWNER_ENCRYPTION_KEY": "cli-wsgi-owner-key-0123456789abcdef0123456789abcdef01234567",
            "SQLITE_CUSTOMER_DB_PATH": str(cust_db),
            "SQLITE_ADMIN_DB_PATH": str(admin_db),
            "CORS_ALLOWED_ORIGINS": "https://bank.mockstra.example",
            "SESSION_COOKIE_SECURE": "true",
            "ALLOW_AUTO_DB_INIT": "false",
            "ALLOW_DEV_SEED": "false",
        }
    )

    init_proc = subprocess.run(
        [sys.executable, "run.py", "--init-db"],
        cwd=str(backend_dir),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert init_proc.returncode == 0, init_proc.stderr + init_proc.stdout

    port = _free_tcp_port()
    waitress_exe = pathlib.Path(sys.executable).with_name("waitress-serve.exe")
    if not waitress_exe.exists():
        waitress_exe = pathlib.Path(sys.executable).parent / "Scripts" / "waitress-serve.exe"
    cmd = (
        [str(waitress_exe)]
        if waitress_exe.exists()
        else [sys.executable, "-m", "waitress"]
    ) + [
        "--host=127.0.0.1",
        f"--port={port}",
        "--threads=2",
        "--call",
        "app:create_app",
    ]
    proc = subprocess.Popen(
        cmd,
        cwd=str(backend_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 30.0
        last_err: Exception | None = None
        response: requests.Response | None = None
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                out, err = proc.communicate(timeout=2)
                raise AssertionError(f"waitress-serve exited prematurely ({proc.returncode}): {out}\n{err}")
            try:
                response = requests.get(f"http://127.0.0.1:{port}/api/health", timeout=1.5)
                if response.status_code == 200:
                    break
            except requests.RequestException as exc:
                last_err = exc
                time.sleep(0.3)
        assert response is not None and response.status_code == 200, f"Waitress health probe failed: {last_err}"
        assert response.json()["data"]["database"] == "sqlite"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def test_production_cookie_flags_default_secure_and_login_set_cookie(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify SESSION_COOKIE_SECURE defaults True in production and /api/auth/login emits Secure/HttpOnly/SameSite=Lax."""
    _clear_dev_env(monkeypatch)
    cust_db = (tmp_path / "cookie_prod_cust.db").resolve()
    admin_db = (tmp_path / "cookie_prod_admin.db").resolve()

    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "cookie-prod-secret-key-0123456789abcdef0123456789abcdef0123456789")
    monkeypatch.setenv("OWNER_ENCRYPTION_KEY", "cookie-prod-owner-key-0123456789abcdef0123456789abcdef0123456")
    monkeypatch.setenv("SQLITE_CUSTOMER_DB_PATH", str(cust_db))
    monkeypatch.setenv("SQLITE_ADMIN_DB_PATH", str(admin_db))
    monkeypatch.setenv("ALLOW_AUTO_DB_INIT", "false")

    assert run_main(["--init-db"]) == 0
    app = create_app()
    try:
        assert app.config["SESSION_COOKIE_HTTPONLY"] is True
        assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
        assert app.config["SESSION_COOKIE_SECURE"] is True

        user = register_customer_via_http(
            app,
            monkeypatch,
            email="prod.cookie.check@example.invalid",
            password="ProdCookiePass!2026",
        )
        assert user["client"].post("/api/auth/logout", headers=user["csrfHeaders"]).status_code == 200

        login_resp = user["client"].post(
            "/api/auth/login",
            json={"email": user["email"], "password": "ProdCookiePass!2026"},
        )
        assert login_resp.status_code == 200
        set_cookie_headers = login_resp.headers.getlist("Set-Cookie")
        session_cookie = next((h for h in set_cookie_headers if "mockstra_session=" in h), "")
        assert session_cookie
        assert "HttpOnly" in session_cookie
        assert "SameSite=Lax" in session_cookie
        assert "Secure" in session_cookie
    finally:
        app.extensions["db_engine"].dispose()
        app.extensions["admin_db_engine"].dispose()


def test_production_error_envelopes_omit_stack_traces_and_secrets_on_404_and_500(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify 404/405/500 responses in production return clean JSON envelopes with zero stack traces or secrets."""
    _clear_dev_env(monkeypatch)
    cust_db = (tmp_path / "err_prod_cust.db").resolve()
    admin_db = (tmp_path / "err_prod_admin.db").resolve()

    secret_sentinel = "SENTINEL_PROD_SECRET_KEY_VALUE_DO_NOT_LEAK_9f8e7d6c5b4a3210"
    owner_sentinel = "SENTINEL_PROD_OWNER_KEY_VALUE_DO_NOT_LEAK_1a2b3c4d5e6f7890"
    smtp_sentinel = "SENTINEL_BREVO_SMTP_PASSWORD_VALUE_DO_NOT_LEAK_xsmtpsib_998877"

    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", secret_sentinel)
    monkeypatch.setenv("OWNER_ENCRYPTION_KEY", owner_sentinel)
    monkeypatch.setenv("SMTP_PASSWORD", smtp_sentinel)
    monkeypatch.setenv("SQLITE_CUSTOMER_DB_PATH", str(cust_db))
    monkeypatch.setenv("SQLITE_ADMIN_DB_PATH", str(admin_db))
    monkeypatch.setenv("ALLOW_AUTO_DB_INIT", "false")
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)

    assert run_main(["--init-db"]) == 0
    app = create_app({"TESTING": False})

    @app.get("/api/_test_prod_unhandled_500")
    def _test_prod_unhandled_500():
        raise RuntimeError(
            f"Simulated internal crash secret={secret_sentinel} owner={owner_sentinel} "
            f"smtp={smtp_sentinel} db1={cust_db} db2={admin_db}"
        )

    assert app.config["TESTING"] is False
    assert app.config["DEBUG"] is False

    server = create_server(app, host="127.0.0.1", port=0, threads=2)
    port = int(server.effective_port)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    try:
        base = f"http://127.0.0.1:{port}"
        r404 = requests.get(f"{base}/api/nonexistent-endpoint-check", timeout=5)
        r405 = requests.delete(f"{base}/api/health", timeout=5)
        r500 = requests.get(f"{base}/api/_test_prod_unhandled_500", timeout=5)
        r200 = requests.get(f"{base}/api/health", timeout=5)

        assert r404.status_code == 404
        assert r404.headers.get("Content-Type", "").startswith("application/json")
        assert r404.json() == {
            "success": False,
            "error": {"code": "NOT_FOUND", "message": "Requested resource was not found."},
        }

        assert r405.status_code == 405
        assert r405.headers.get("Content-Type", "").startswith("application/json")
        assert r405.json() == {
            "success": False,
            "error": {"code": "METHOD_NOT_ALLOWED", "message": "HTTP method is not allowed for this route."},
        }

        assert r500.status_code == 500
        assert r500.headers.get("Content-Type", "").startswith("application/json")
        assert r500.json() == {
            "success": False,
            "error": {
                "code": "INTERNAL_SERVER_ERROR",
                "message": "An unexpected internal server error occurred.",
            },
        }

        assert r200.status_code == 200
        for resp in (r404, r405, r500, r200):
            body = resp.text
            for forbidden in (
                "Traceback",
                'File "',
                "RuntimeError",
                "Simulated internal crash",
                "<html",
                secret_sentinel,
                owner_sentinel,
                smtp_sentinel,
                str(cust_db),
                str(admin_db),
            ):
                assert forbidden not in body
    finally:
        server.close()
        thread.join(timeout=5)
        app.extensions["db_engine"].dispose()
        app.extensions["admin_db_engine"].dispose()


def test_production_cors_defaults_empty_and_sqlite_alias_precedence(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify production CORS fails closed when unset and SQLITE_CUSTOMER_DB_PATH vs SQLITE_DB_PATH resolution."""
    _clear_dev_env(monkeypatch)
    cust_primary = (tmp_path / "primary_cust.db").resolve()
    cust_alias = (tmp_path / "alias_cust.db").resolve()
    admin_db = (tmp_path / "prod_admin_alias.db").resolve()

    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "cors-prod-secret-key-0123456789abcdef0123456789abcdef0123456789")
    monkeypatch.setenv("OWNER_ENCRYPTION_KEY", "cors-prod-owner-key-0123456789abcdef0123456789abcdef0123456")
    monkeypatch.setenv("SQLITE_CUSTOMER_DB_PATH", "   ")
    monkeypatch.setenv("SQLITE_DB_PATH", str(cust_alias))
    monkeypatch.setenv("SQLITE_ADMIN_DB_PATH", str(admin_db))
    assert run_main(["--init-db"]) == 0

    app_alias = create_app()
    try:
        assert app_alias.config["CORS_ALLOWED_ORIGINS"] == []
        assert pathlib.Path(app_alias.config["SQLITE_CUSTOMER_DB_PATH"]).resolve() == cust_alias
        assert pathlib.Path(app_alias.config["SQLITE_DB_PATH"]).resolve() == cust_alias
        blocked = app_alias.test_client().options(
            "/api/auth/login", headers={"Origin": "http://localhost:5173"}
        )
        assert blocked.status_code == 204
        assert "Access-Control-Allow-Origin" not in blocked.headers
    finally:
        app_alias.extensions["db_engine"].dispose()
        app_alias.extensions["admin_db_engine"].dispose()

    # When both SQLITE_CUSTOMER_DB_PATH and SQLITE_DB_PATH are set, SQLITE_CUSTOMER_DB_PATH is authoritative
    monkeypatch.setenv("SQLITE_CUSTOMER_DB_PATH", str(cust_primary))
    monkeypatch.setenv("SQLITE_DB_PATH", str(cust_alias))
    assert run_main(["--init-db"]) == 0
    app_primary = create_app()
    try:
        assert pathlib.Path(app_primary.config["SQLITE_CUSTOMER_DB_PATH"]).resolve() == cust_primary
        assert pathlib.Path(app_primary.config["SQLITE_DB_PATH"]).resolve() == cust_primary
    finally:
        app_primary.extensions["db_engine"].dispose()
        app_primary.extensions["admin_db_engine"].dispose()


def test_proxy_fix_opt_in_disabled_by_default_and_works_behind_waitress(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify ProxyFix stays disabled by default (no IP spoofing) and honors proxy headers only when enabled."""
    _clear_dev_env(monkeypatch)
    direct_cust_db = (tmp_path / "proxy_direct_cust.db").resolve()
    direct_admin_db = (tmp_path / "proxy_direct_admin.db").resolve()
    prod_cust_db = (tmp_path / "proxy_prod_cust.db").resolve()
    prod_admin_db = (tmp_path / "proxy_prod_admin.db").resolve()

    # 1. Default disabled (and explicit string "false" must stay False)
    for override_val in (False, "false"):
        app_direct = create_app(
            {
                "TESTING": True,
                "FLASK_ENV": "development",
                "SQLITE_CUSTOMER_DB_PATH": str(direct_cust_db),
                "SQLITE_ADMIN_DB_PATH": str(direct_admin_db),
                "TRUST_PROXY_HEADERS": override_val,
            }
        )

        @app_direct.get("/api/_test_proxy_probe")
        def _probe_direct():
            from flask import request as req
            from app.utils.errors import ok_response

            return ok_response({"remoteAddr": req.remote_addr, "scheme": req.scheme, "host": req.host})

        try:
            assert app_direct.config["TRUST_PROXY_HEADERS"] is False
            resp = app_direct.test_client().get(
                "/api/_test_proxy_probe",
                headers={
                    "X-Forwarded-For": "203.0.113.55",
                    "X-Forwarded-Proto": "https",
                    "X-Forwarded-Host": "spoofed.example",
                },
            )
            assert resp.status_code == 200
            probe = resp.get_json()["data"]
            assert probe["remoteAddr"] == "127.0.0.1"
            assert probe["scheme"] == "http"
            assert probe["host"] != "spoofed.example"
        finally:
            app_direct.extensions["db_engine"].dispose()
            app_direct.extensions["admin_db_engine"].dispose()

    # 2. Opt-in TRUST_PROXY_HEADERS=true behind Waitress reverse proxy
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "proxy-prod-secret-key-0123456789abcdef0123456789abcdef0123456789")
    monkeypatch.setenv("OWNER_ENCRYPTION_KEY", "proxy-prod-owner-key-0123456789abcdef0123456789abcdef0123456")
    monkeypatch.setenv("SQLITE_CUSTOMER_DB_PATH", str(prod_cust_db))
    monkeypatch.setenv("SQLITE_ADMIN_DB_PATH", str(prod_admin_db))
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://bank.mockstra.example")
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("PROXY_FIX_X_FOR", "1")
    monkeypatch.setenv("PROXY_FIX_X_PROTO", "1")
    monkeypatch.setenv("PROXY_FIX_X_HOST", "1")

    assert run_main(["--init-db"]) == 0
    app_proxied = create_app()

    @app_proxied.get("/api/_test_proxy_probe")
    def _probe_proxied():
        from flask import request as req
        from app.utils.errors import ok_response

        return ok_response({"remoteAddr": req.remote_addr, "scheme": req.scheme, "host": req.host})

    server = create_server(
        app_proxied,
        host="127.0.0.1",
        port=0,
        threads=2,
        trusted_proxy="127.0.0.1",
        trusted_proxy_headers="x-forwarded-for x-forwarded-proto x-forwarded-host",
    )
    port = int(server.effective_port)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        assert app_proxied.config["TRUST_PROXY_HEADERS"] is True
        resp = requests.get(
            f"http://127.0.0.1:{port}/api/_test_proxy_probe",
            headers={
                "X-Forwarded-For": "198.51.100.42",
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "bank.mockstra.example",
            },
            timeout=5,
        )
        assert resp.status_code == 200
        probe = resp.json()["data"]
        assert probe["remoteAddr"] == "198.51.100.42"
        assert probe["scheme"] == "https"
        assert probe["host"] == "bank.mockstra.example"
    finally:
        server.close()
        thread.join(timeout=5)
        app_proxied.extensions["db_engine"].dispose()
        app_proxied.extensions["admin_db_engine"].dispose()


def test_production_security_headers_csp_permissions_and_hsts(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Permissions-Policy, JSON CSP, X-Permitted-Cross-Domain-Policies, and conditional HSTS."""
    _clear_dev_env(monkeypatch)
    cust_db = (tmp_path / "hdr_cust.db").resolve()
    admin_db = (tmp_path / "hdr_admin.db").resolve()

    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "hdr-prod-secret-key-0123456789abcdef0123456789abcdef0123456789")
    monkeypatch.setenv("OWNER_ENCRYPTION_KEY", "hdr-prod-owner-key-0123456789abcdef0123456789abcdef0123456")
    monkeypatch.setenv("SQLITE_CUSTOMER_DB_PATH", str(cust_db))
    monkeypatch.setenv("SQLITE_ADMIN_DB_PATH", str(admin_db))
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("PROXY_FIX_X_FOR", "1")
    monkeypatch.setenv("PROXY_FIX_X_PROTO", "1")
    monkeypatch.setenv("PROXY_FIX_X_HOST", "1")

    assert run_main(["--init-db"]) == 0
    app = create_app()
    try:
        client = app.test_client()
        http_res = client.get("/api/health")
        assert http_res.status_code == 200
        assert http_res.headers["Permissions-Policy"] == "camera=(), geolocation=()"
        assert http_res.headers["X-Permitted-Cross-Domain-Policies"] == "none"
        assert http_res.headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"
        assert "Strict-Transport-Security" not in http_res.headers

        https_res = client.get(
            "/api/health",
            headers={
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "bank.mockstra.example",
                "X-Forwarded-For": "198.51.100.10",
            },
        )
        assert https_res.status_code == 200
        assert https_res.headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"
    finally:
        app.extensions["db_engine"].dispose()
        app.extensions["admin_db_engine"].dispose()


def test_secret_hygiene_scan_and_gemini_key_rotation_readiness(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Confirm zero exposed provider API keys in source/templates/deploy/docs/frontend and clean key rotation."""
    import re
    from types import SimpleNamespace
    from app.services import llm_service
    from tests.conftest import register_customer_via_http

    repo_root = pathlib.Path(__file__).resolve().parent.parent.parent
    key_re = re.compile(
        r"(?:\bAIza[0-9A-Za-z_-]{20,}\b|\bAQ\.Ab8[0-9A-Za-z._-]{15,}\b|"
        r"\btvly-[0-9A-Za-z_-]{16,}\b|\bx(?:key|smtp)sib-[0-9A-Za-z._-]{12,}\b)"
    )

    scan_targets: list[pathlib.Path] = [
        repo_root / "backend" / ".env.example",
        repo_root / "backend" / ".env.production",
        repo_root / "backend" / ".env.production.example",
        repo_root / ".gitignore",
    ]
    for folder in (
        repo_root / "deploy",
        repo_root / "docs",
        repo_root / "frontend" / "src",
        repo_root / "frontend" / "dist",
    ):
        if folder.is_dir():
            for fp in folder.rglob("*"):
                if fp.is_file() and fp.suffix.lower() in {".ts", ".tsx", ".js", ".css", ".html", ".md", ".py", ".ps1", ".example"}:
                    scan_targets.append(fp)

    for fp in scan_targets:
        text_body = fp.read_text(encoding="utf-8", errors="ignore")
        assert not key_re.search(text_body), f"Potential secret literal found in {fp}"

    # Verify missing Gemini key fails closed and does NOT report llmVerified=True merely from key presence
    _clear_dev_env(monkeypatch)
    cust_db = (tmp_path / "gem_rot_cust.db").resolve()
    admin_db = (tmp_path / "gem_rot_admin.db").resolve()
    rot_app = create_app(
        {
            "TESTING": True,
            "ALLOW_AUTO_DB_INIT": True,
            "SECRET_KEY": "gem-rot-secret-key-0123456789abcdef0123456789abcdef0123456789",
            "OWNER_ENCRYPTION_KEY": "gem-rot-owner-key-0123456789abcdef0123456789abcdef0123456789",
            "SQLITE_CUSTOMER_DB_PATH": str(cust_db),
            "SQLITE_ADMIN_DB_PATH": str(admin_db),
            "LLM_PROVIDER": "gemini",
            "LLM_API_KEY": "",
            "LLM_MODEL": "gemini-3.1-flash-lite-preview",
        }
    )
    try:
        u = register_customer_via_http(rot_app, monkeypatch, email="gem.rot@example.com")
        c, h = u["client"], u["csrfHeaders"]

        # Blank key -> missing credentials fail closed
        st_missing = c.get("/api/ai/status?verify=true").get_json()["data"]
        assert st_missing["llmConfigured"] is False
        assert st_missing["llmVerified"] is False

        fail_chat = c.post("/api/ai/chat", headers=h, json={"message": "Hello"})
        assert fail_chat.status_code == 503
        assert fail_chat.get_json()["error"]["code"] == "AI_CREDENTIALS_MISSING"

        # Invalid replacement key -> configured in env, but live probe HTTP 401 -> llmVerified False!
        llm_service.clear_provider_health_cache()
        rot_app.config["LLM_API_KEY"] = "INVALID_KEY_PLACEHOLDER_TEST"
        monkeypatch.setattr(
            requests,
            "get",
            lambda url, **kw: SimpleNamespace(status_code=401),
        )
        st_bad = c.get("/api/ai/status?verify=true&refresh=true").get_json()["data"]
        assert st_bad["llmConfigured"] is True
        assert st_bad["llmVerified"] is False

        # Verified replacement key -> HTTP 200 -> llmVerified True cleanly!
        llm_service.clear_provider_health_cache()
        rot_app.config["LLM_API_KEY"] = "NEW_ROTATED_TEST_KEY_PLACEHOLDER"
        monkeypatch.setattr(
            requests,
            "get",
            lambda url, **kw: SimpleNamespace(status_code=200),
        )
        st_ok = c.get("/api/ai/status?verify=true&refresh=true").get_json()["data"]
        assert st_ok["llmVerified"] is True
        assert "NEW_ROTATED_TEST_KEY_PLACEHOLDER" not in str(st_ok)
    finally:
        rot_app.extensions["db_engine"].dispose()
        rot_app.extensions["admin_db_engine"].dispose()


def test_verify_production_https_verifier_script(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify deploy/verify_production_https.py validates DNS, redirects, TLS, headers, health & mixed content."""
    import importlib.util
    from types import SimpleNamespace

    repo_root = pathlib.Path(__file__).resolve().parent.parent.parent
    verifier_path = repo_root / "deploy" / "verify_production_https.py"
    spec = importlib.util.spec_from_file_location("verify_production_https", str(verifier_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    monkeypatch.setattr(
        mod,
        "resolve_domain_ips",
        lambda host: {"ipv4": ["203.0.113.10"], "ipv6": ["2001:db8::10"]},
    )
    monkeypatch.setattr(
        mod,
        "inspect_tls_certificate",
        lambda host, **kw: {
            "valid": True,
            "hostnameMatched": True,
            "protocol": "TLSv1.3",
            "issuer": "Let's Encrypt",
            "notAfter": "Dec 31 23:59:59 2027 GMT",
            "daysRemaining": 365,
        },
    )

    sec_headers = {
        "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
    }

    def _mock_get(url: str, **kw):
        if url.startswith("http://"):
            return SimpleNamespace(
                status_code=301,
                headers={"Location": "https://bank.mockstra.example/"},
                text="",
            )
        if url.endswith("/api/health"):
            return SimpleNamespace(
                status_code=200,
                headers=sec_headers,
                json=lambda: {"success": True, "data": {"status": "ok", "database": "sqlite"}},
            )
        return SimpleNamespace(
            status_code=200,
            headers=sec_headers,
            text='<html><script src="/assets/app.js"></script></html>',
        )

    monkeypatch.setattr(mod.requests, "get", _mock_get)
    report = mod.verify_production_deployment("https://bank.mockstra.example")
    assert report["ok"] is True
    assert report["httpRedirect"]["redirectedToHttps"] is True
    assert report["tls"]["protocol"] == "TLSv1.3"
    assert report["mixedContentCount"] == 0
    assert all(report["securityHeaders"].values())

