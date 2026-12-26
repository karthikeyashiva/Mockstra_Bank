"""Shared pytest fixtures using isolated temporary SQLite databases (no external calls)."""

from __future__ import annotations

import io
import pathlib
import sys
from typing import Any

import pytest
from flask import Flask
from flask.testing import FlaskClient
from PIL import Image
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy.orm import Session

BACKEND_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app import create_app
from app.config import build_config
from app.extensions import init_extensions
from app.services import otp_service
from app.utils.errors import register_error_handlers


@pytest.fixture()
def flask_test_app(tmp_path: pathlib.Path) -> Flask:
    """Create a minimal Flask app backed strictly by two isolated physical SQLite DBs."""
    cust_db_file = tmp_path / "mockstra_customer_banking.db"
    admin_db_file = tmp_path / "mockstra_owner_admin_security.db"
    cfg = build_config(
        {
            "TESTING": True,
            "FLASK_ENV": "testing",
            "SECRET_KEY": "test-secret-key-not-for-production-use-only",
            "OWNER_ENCRYPTION_KEY": "test-owner-encryption-key-not-for-production-only",
            "SQLITE_CUSTOMER_DB_PATH": str(cust_db_file),
            "SQLITE_ADMIN_DB_PATH": str(admin_db_file),
            "SMTP_HOST": "smtp-relay.brevo.com",
            "SMTP_PORT": 587,
            "SMTP_USERNAME": "",
            "SMTP_PASSWORD": "",
            "SMTP_SENDER_EMAIL": "",
            "LLM_PROVIDER": "unconfigured",
            "LLM_API_KEY": "",
            "LLM_MODEL": "",
            "LLM_BASE_URL": "",
            "EMBEDDING_PROVIDER": "",
            "EMBEDDING_MODEL": "",
            "EMBEDDING_API_KEY": "",
            "OCR_PROVIDER": "local",
            "TESSERACT_CMD": "",
            "VOICE_STT_PROVIDER": "",
            "VOICE_STT_API_KEY": "",
            "VOICE_TTS_PROVIDER": "",
            "VOICE_TTS_API_KEY": "",
            "WEB_SEARCH_PROVIDER": "",
            "WEB_SEARCH_API_KEY": "",
        }
    )
    app = Flask("mockstra_test")
    app.config.update(cfg)
    init_extensions(app)
    register_error_handlers(app)
    yield app
    app.extensions["db_engine"].dispose()
    app.extensions["admin_db_engine"].dispose()


@pytest.fixture()
def db_session(flask_test_app: Flask) -> Session:
    """Provide an isolated SQLAlchemy Session bound to the temporary SQLite file."""
    factory = flask_test_app.extensions["db_session_factory"]
    with flask_test_app.app_context():
        session = factory()
        try:
            yield session
        finally:
            session.close()


@pytest.fixture()
def app(tmp_path: pathlib.Path) -> Flask:
    """Full create_app() Flask application backed by isolated DB1 + DB2 SQLite files."""
    cust_db_file = tmp_path / "mockstra_customer_banking.db"
    admin_db_file = tmp_path / "mockstra_owner_admin_security.db"
    application = create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "testing",
            "SECRET_KEY": "pytest-full-app-secret-key-only",
            "OWNER_ENCRYPTION_KEY": "pytest-full-app-owner-encryption-key-only",
            "SQLITE_CUSTOMER_DB_PATH": str(cust_db_file),
            "SQLITE_ADMIN_DB_PATH": str(admin_db_file),
            "CORS_ALLOWED_ORIGINS": ["http://localhost:5173"],
            "SMTP_HOST": "smtp-relay.brevo.com",
            "SMTP_PORT": 587,
            "SMTP_USERNAME": "",
            "SMTP_PASSWORD": "",
            "SMTP_SENDER_EMAIL": "",
            "LLM_PROVIDER": "unconfigured",
            "LLM_API_KEY": "",
            "LLM_MODEL": "",
            "LLM_BASE_URL": "",
            "EMBEDDING_PROVIDER": "",
            "EMBEDDING_MODEL": "",
            "EMBEDDING_API_KEY": "",
            "OCR_PROVIDER": "local",
            "TESSERACT_CMD": "",
            "VOICE_STT_PROVIDER": "",
            "VOICE_STT_API_KEY": "",
            "VOICE_TTS_PROVIDER": "",
            "VOICE_TTS_API_KEY": "",
            "WEB_SEARCH_PROVIDER": "",
            "WEB_SEARCH_API_KEY": "",
        }
    )
    yield application
    application.extensions["db_engine"].dispose()
    application.extensions["admin_db_engine"].dispose()


@pytest.fixture()
def client(app: Flask) -> FlaskClient:
    """Flask test client with persistent cookie jar for cookie-authenticated endpoints."""
    return app.test_client()


def make_test_png_bytes(width: int = 256, height: int = 256) -> bytes:
    """Generate minimal valid lossless PNG bytes in memory for document BLOB tests."""
    img = Image.new("RGB", (width, height), color=(196, 138, 242))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_test_pdf_bytes(pages: list[str]) -> bytes:
    """Generate a valid multi-page searchable PDF in memory via reportlab."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    for page_text in pages:
        text_obj = c.beginText(54, 720)
        for line in page_text.splitlines():
            text_obj.textLine(line)
        c.drawText(text_obj)
        c.showPage()
    c.save()
    return buf.getvalue()


def register_customer_via_http(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    *,
    email: str,
    first_name: str = "Aarav",
    last_name: str = "Sharma",
    gender: str = "Male",
    password: str = "StrongPass!2026",
    with_photo: bool = False,
    with_pdf: bool = False,
) -> dict[str, Any]:
    """Create a full verified customer end-to-end via HTTP routes on an isolated client cookie jar."""
    test_client = app.test_client()
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)

    captured: dict[str, str] = {}
    orig_gen = otp_service.generate_secure_otp

    def _spy(length: int = 6) -> str:
        code = orig_gen(length)
        captured["otp"] = code
        return code

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy)

    draft_resp = test_client.post("/api/auth/session", json={})
    assert draft_resp.status_code == 200
    reg_token = draft_resp.get_json()["data"]["registrationSessionToken"]

    if with_photo:
        p_resp = test_client.post(
            "/api/auth/registration-media",
            data={
                "registrationSessionToken": reg_token,
                "mediaKind": "photo",
                "file": (io.BytesIO(make_test_png_bytes(256, 256)), "profile.png"),
            },
            content_type="multipart/form-data",
        )
        assert p_resp.status_code == 200

    if with_pdf:
        pdf_resp = test_client.post(
            "/api/auth/registration-media",
            data={
                "registrationSessionToken": reg_token,
                "mediaKind": "pdf",
                "file": (io.BytesIO(make_test_pdf_bytes(["Customer KYC Address Proof Page 1"])), "kyc.pdf"),
            },
            content_type="multipart/form-data",
        )
        assert pdf_resp.status_code == 200

    send_resp = test_client.post(
        "/api/email/send-otp",
        json={
            "email": email,
            "purpose": "registration",
            "registrationSessionToken": reg_token,
        },
    )
    assert send_resp.status_code == 200

    ver_resp = test_client.post(
        "/api/email/verify-otp",
        json={
            "email": email,
            "otp": captured["otp"],
            "purpose": "registration",
            "registrationSessionToken": reg_token,
        },
    )
    assert ver_resp.status_code == 200

    reg_resp = test_client.post(
        "/api/auth/register",
        json={
            "registrationSessionToken": reg_token,
            "firstName": first_name,
            "middleName": "",
            "lastName": last_name,
            "gender": gender,
            "dateOfBirth": "1997-08-15",
            "mobileNumber": "+919900112233",
            "email": email,
            "currentAddress": {
                "houseNumber": "12A",
                "streetArea": "MG Road",
                "city": "Bengaluru",
                "district": "Bengaluru Urban",
                "state": "Karnataka",
            },
            "sameAsCurrentAddress": True,
            "permanentAddress": None,
            "signatureType": "type",
            "signatureTypedText": f"{first_name} {last_name}",
            "password": password,
            "confirmPassword": password,
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "St Xavier High"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
        },
    )
    assert reg_resp.status_code == 201, reg_resp.get_json()
    auth_data = reg_resp.get_json()["data"]
    return {
        "client": test_client,
        "auth": auth_data,
        "csrfHeaders": {"X-CSRF-Token": auth_data["csrfToken"]},
        "password": password,
        "email": email,
    }
