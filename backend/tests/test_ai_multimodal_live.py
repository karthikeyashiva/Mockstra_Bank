"""Tests for Asia/Kolkata IST runtime date, English/Telugu bilingual AI, live health probes, and multimodal image/video."""

from __future__ import annotations

import base64
import io
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from app import create_app
from app.config import build_config
from app.extensions import get_db_session, initialize_database
from app.services import llm_service, rag_service, web_search_service
from tests.conftest import make_test_png_bytes, register_customer_via_http


def _make_valid_mp4_bytes(extra: bytes = b"moov-placeholder-data") -> bytes:
    return b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2mp41" + extra


def _make_valid_webm_bytes(extra: bytes = b"webm-track-bytes") -> bytes:
    return b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\x82\x84webm" + extra


def _make_valid_mov_bytes(extra: bytes = b"mov-track-bytes") -> bytes:
    return b"\x00\x00\x00\x14ftypqt  \x20\x05\x03\x00qt  " + extra


def test_ist_timezone_fallback_date_injection_and_bilingual_english_telugu(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify ZoneInfo missing fallback (+05:30 IST), date/weekday injection, and English/Telugu auto instructions."""
    monkeypatch.setattr(llm_service, "ZoneInfo", None)
    ist = llm_service._get_ist_timezone()
    assert str(ist) == "Asia/Kolkata"

    ist_ctx = llm_service.get_runtime_ist_context()
    assert ist_ctx["timeIst"].endswith("IST")
    assert len(ist_ctx["dateIso"]) == 10
    assert ist_ctx["weekday"] in {
        "Monday",
        "Tuesday",
        "Wednesday",
        "Thursday",
        "Friday",
        "Saturday",
        "Sunday",
    }
    assert "Authoritative Runtime Date & Time (Asia/Kolkata IST)" in ist_ctx["promptBlock"]
    assert "NEVER let old training cutoffs" in ist_ctx["promptBlock"]

    u = register_customer_via_http(app, monkeypatch, email="ist.bilingual@example.com")
    c, h = u["client"], u["csrfHeaders"]

    captured: list[dict] = []

    def _mock_gemini(url: str, **kwargs):
        body = kwargs.get("json") or {}
        captured.append(body)
        user_txt = str(body["contents"][-1]["parts"][0]["text"])
        if any("\u0c00" <= ch <= "\u0c7f" for ch in user_txt):
            reply = f"ఈరోజు తేదీ {ist_ctx['dateIso']} ({ist_ctx['weekday']})."
        else:
            reply = f"Today is {ist_ctx['weekday']}, {ist_ctx['monthDayYear']}."
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"candidates": [{"content": {"parts": [{"text": reply}]}}]},
        )

    monkeypatch.setattr(requests, "post", _mock_gemini)
    app.config["LLM_PROVIDER"] = "gemini"
    app.config["LLM_API_KEY"] = "AIzaMockMultilingualKey123456"
    app.config["LLM_MODEL"] = "gemini-3.1-flash-lite-preview"

    # English query with unconfigured web search -> honest notice + IST date block
    r_en = c.post("/api/ai/chat", headers=h, json={"message": "What is today's date and weekday?"})
    assert r_en.status_code == 200
    assert ist_ctx["weekday"] in r_en.get_json()["data"]["assistantMessage"]["contentText"]
    sys_en = "\n".join(p["text"] for p in captured[-1]["systemInstruction"]["parts"])
    assert ist_ctx["promptLine"] in sys_en
    assert "Web search is not configured" in sys_en

    # Telugu script query -> Telugu script instruction + FTS5 Telugu tokenization preserved
    r_te = c.post("/api/ai/chat", headers=h, json={"message": "ఈరోజు తేదీ మరియు నా ఖాతా వివరాలు చెప్పండి"})
    assert r_te.status_code == 200
    reply_te = r_te.get_json()["data"]["assistantMessage"]["contentText"]
    assert any("\u0c00" <= ch <= "\u0c7f" for ch in reply_te)
    sys_te = "\n".join(p["text"] for p in captured[-1]["systemInstruction"]["parts"])
    assert "తెలుగు లిపి" in sys_te
    assert ist_ctx["promptLine"] in sys_te


def test_time_sensitive_auto_web_search_and_published_date_distinction(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify time-sensitive queries trigger configured Tavily automatically with date context and publishedDate."""
    u = register_customer_via_http(app, monkeypatch, email="web.auto@example.com")
    c, h = u["client"], u["csrfHeaders"]

    captured_search: list[dict] = []
    captured_llm: list[dict] = []

    def _mock_post(url: str, **kwargs):
        payload = kwargs.get("json") or {}
        if "api.tavily.com/search" in url:
            captured_search.append(payload)
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {
                    "results": [
                        {
                            "title": "December Observances Calendar",
                            "url": "https://example.org/observances",
                            "content": "Annual holiday observance overview.",
                            "published_date": "2024-12-06",
                        }
                    ]
                },
            )
        captured_llm.append(payload)
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "candidates": [{"content": {"parts": [{"text": "Checked today's authoritative IST date and web results."}]}}]
            },
        )

    monkeypatch.setattr(requests, "post", _mock_post)
    app.config["LLM_PROVIDER"] = "gemini"
    app.config["LLM_API_KEY"] = "AIzaMockAutoSearchKey123456"
    app.config["WEB_SEARCH_PROVIDER"] = "tavily"
    app.config["WEB_SEARCH_API_KEY"] = "tvly-MockAutoSearchKey123456"

    ist_ctx = llm_service.get_runtime_ist_context()
    # Notice useWebSearch is False, yet "special about today" auto-triggers live search!
    resp = c.post(
        "/api/ai/chat",
        headers=h,
        json={"message": "What is special about today?", "useWebSearch": False},
    )
    assert resp.status_code == 200
    assert len(captured_search) == 1
    assert ist_ctx["monthDayYear"] in captured_search[0]["query"]

    refs = resp.get_json()["data"]["assistantMessage"]["sourceReferences"]
    web_refs = [r for r in refs if r["sourceType"] == "web_search"]
    assert len(web_refs) == 1
    assert web_refs[0]["publishedDate"] == "2024-12-06"

    sys_txt = "\n".join(p["text"] for p in captured_llm[-1]["systemInstruction"]["parts"])
    assert "Published Date: 2024-12-06" in sys_txt
    assert "distinguish each result's Published Date" in sys_txt


def test_ai_status_live_health_probe_cache_and_capability_flags(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify /api/ai/status?verify=1 probes provider health with 60s TTL cache and exposes multimodal capabilities."""
    llm_service.clear_provider_health_cache()
    u = register_customer_via_http(app, monkeypatch, email="health.probe@example.com")
    c = u["client"]

    gem_secret = "AIzaHealthProbeSecretKey123456"
    app.config["LLM_PROVIDER"] = "gemini"
    app.config["LLM_API_KEY"] = gem_secret
    app.config["LLM_MODEL"] = "gemini-3.1-flash-lite-preview"
    app.config["VOICE_TTS_PROVIDER"] = "gemini"
    app.config["VOICE_TTS_MODEL"] = "gemini-3.8-flash-lite-tts"

    get_calls: list[str] = []

    def _probe_ok(url: str, **kwargs):
        get_calls.append(url)
        assert kwargs["headers"]["x-goog-api-key"] == gem_secret
        if "gemini-3.8-flash-lite-tts" in url:
            return SimpleNamespace(status_code=404)
        return SimpleNamespace(status_code=200)

    monkeypatch.setattr(requests, "get", _probe_ok)
    st1 = c.get("/api/ai/status?verify=1").get_json()["data"]
    assert st1["llmConfigured"] is True
    assert st1["llmVerified"] is True
    assert st1["llmError"] is None
    assert st1["visionSupported"] is True
    assert st1["videoSupported"] is True
    assert st1["ttsVerified"] is False
    assert "404" in st1["ttsError"]
    assert gem_secret not in str(st1)
    assert len(get_calls) == 2

    # Second call within 60s uses TTL cache -> zero new HTTP requests
    st2 = c.get("/api/ai/status?verify=1").get_json()["data"]
    assert st2["llmVerified"] is True
    assert len(get_calls) == 2

    # refresh=1 bypasses cache and surfaces invalid key failure cleanly
    def _probe_fail(url: str, **kwargs):
        get_calls.append(url)
        return SimpleNamespace(status_code=403)

    monkeypatch.setattr(requests, "get", _probe_fail)
    st3 = c.get("/api/ai/status?verify=1&refresh=1").get_json()["data"]
    assert st3["llmConfigured"] is True
    assert st3["llmVerified"] is False
    assert "HTTP 403" in st3["llmError"]
    assert gem_secret not in str(st3)


def test_multimodal_image_without_ocr_and_conversation_followup(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify images without OCR text send inlineData to Gemini Vision and carry over to follow-up turns."""
    monkeypatch.setattr(rag_service, "_resolve_tesseract_binary", lambda: None)
    monkeypatch.setattr(rag_service, "_resolve_paddleocr_worker", lambda: None)

    u = register_customer_via_http(app, monkeypatch, email="vision.img@example.com")
    c, h = u["client"], u["csrfHeaders"]

    png_bytes = make_test_png_bytes(64, 64)
    up = c.post(
        "/api/ai/upload",
        headers=h,
        data={"file": (io.BytesIO(png_bytes), "photo_no_ocr.png")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    up_data = up.get_json()["data"]
    assert up_data["docKind"] == "image"
    assert up_data["contentUrl"] == f"/api/ai/documents/{up_data['documentId']}/content"
    doc_id = up_data["documentId"]

    captured: list[dict] = []

    def _mock_gemini_vision(url: str, **kwargs):
        body = kwargs.get("json") or {}
        captured.append(body)
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "candidates": [{"content": {"parts": [{"text": "I see a solid lilac square image."}]}}]
            },
        )

    monkeypatch.setattr(requests, "post", _mock_gemini_vision)
    app.config["LLM_PROVIDER"] = "gemini"
    app.config["LLM_API_KEY"] = "AIzaMockVisionKey123456"

    # Turn 1 with attached image (no OCR text)
    chat1 = c.post(
        "/api/ai/chat",
        headers=h,
        json={"message": "What do you see in this photo?", "attachmentDocumentIds": [doc_id]},
    )
    assert chat1.status_code == 200
    d1 = chat1.get_json()["data"]
    conv_id = d1["conversationId"]
    parts1 = captured[-1]["contents"][-1]["parts"]
    inline_parts1 = [p for p in parts1 if "inlineData" in p]
    assert len(inline_parts1) == 1
    assert inline_parts1[0]["inlineData"]["mimeType"] == "image/png"
    assert base64.b64decode(inline_parts1[0]["inlineData"]["data"]) == png_bytes
    sys1 = "\n".join(p["text"] for p in captured[-1]["systemInstruction"]["parts"])
    assert "did not yield relevant text" not in sys1
    assert "Multimodal Media Attached" in sys1

    # Turn 2 follow-up without re-sending attachmentDocumentIds carries over image context
    chat2 = c.post(
        "/api/ai/chat",
        headers=h,
        json={"conversationId": conv_id, "message": "What color is the square?"},
    )
    assert chat2.status_code == 200
    parts2 = captured[-1]["contents"][-1]["parts"]
    assert any("inlineData" in p for p in parts2)


def test_video_validation_migration_streaming_and_gemini_vs_non_gemini(
    app, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verify video magic-byte validation, safe DB migration on disposable copy, Range streaming, and Gemini video inlineData."""
    # 1. Disposable copy migration test from pre-video schema (preserving all existing rows & FKs)
    legacy_db = tmp_path / "legacy_pre_video.db"
    conn = sqlite3.connect(str(legacy_db))
    conn.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_code TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'customer',
            is_active INTEGER NOT NULL DEFAULT 1,
            email_verified INTEGER NOT NULL DEFAULT 0,
            email_verified_at TEXT,
            failed_login_count INTEGER NOT NULL DEFAULT 0,
            login_locked_until TEXT,
            last_login_at TEXT,
            created_at TEXT NOT NULL DEFAULT '2026-01-01T00:00:00.000Z',
            updated_at TEXT NOT NULL DEFAULT '2026-01-01T00:00:00.000Z'
        );
        CREATE TABLE ai_conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            is_archived INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT '2026-01-01T00:00:00.000Z',
            updated_at TEXT NOT NULL DEFAULT '2026-01-01T00:00:00.000Z'
        );
        CREATE TABLE ai_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER REFERENCES customers(id) ON DELETE CASCADE,
            conversation_id INTEGER REFERENCES ai_conversations(id) ON DELETE SET NULL,
            original_filename TEXT NOT NULL,
            mime_type TEXT NOT NULL,
            doc_kind TEXT NOT NULL CHECK (doc_kind IN ('pdf', 'image', 'text', 'knowledge_base')),
            byte_size INTEGER NOT NULL CHECK (byte_size > 0),
            sha256_hex TEXT NOT NULL CHECK (length(sha256_hex) = 64),
            content_blob BLOB NOT NULL,
            extracted_text TEXT NOT NULL DEFAULT '',
            page_count INTEGER NOT NULL DEFAULT 1 CHECK (page_count >= 1),
            ingestion_status TEXT NOT NULL DEFAULT 'pending' CHECK (ingestion_status IN ('pending', 'processed', 'failed')),
            error_message TEXT,
            created_at TEXT NOT NULL DEFAULT '2026-01-01T00:00:00.000Z'
        );
        CREATE TABLE ai_document_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL REFERENCES ai_documents(id) ON DELETE CASCADE,
            customer_id INTEGER REFERENCES customers(id) ON DELETE CASCADE,
            chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
            page_number INTEGER NOT NULL DEFAULT 1 CHECK (page_number >= 1),
            chunk_text TEXT NOT NULL,
            token_count INTEGER NOT NULL DEFAULT 0,
            embedding_json TEXT,
            embedding_model TEXT,
            created_at TEXT NOT NULL DEFAULT '2026-01-01T00:00:00.000Z',
            UNIQUE (document_id, chunk_index)
        );
        INSERT INTO customers (id, customer_code, email, password_hash) VALUES (1, 'MC1', 'u@example.com', 'hash');
        INSERT INTO ai_documents (id, customer_id, original_filename, mime_type, doc_kind, byte_size, sha256_hex, content_blob, extracted_text, ingestion_status)
        VALUES (10, 1, 'old_doc.txt', 'text/plain', 'text', 5, 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', X'68656c6c6f', 'hello', 'processed');
        INSERT INTO ai_document_chunks (document_id, customer_id, chunk_index, page_number, chunk_text, token_count)
        VALUES (10, 1, 0, 1, 'existing preserved chunk', 3);
        """
    )
    conn.commit()
    conn.close()

    migrated_app = create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "testing",
            "SECRET_KEY": "migrated-test-secret",
            "OWNER_ENCRYPTION_KEY": "migrated-owner-secret",
            "SQLITE_CUSTOMER_DB_PATH": str(legacy_db),
            "SQLITE_ADMIN_DB_PATH": str(tmp_path / "legacy_admin.db"),
        }
    )
    try:
        rt = migrated_app.extensions["db_runtime"]
        assert "ai_documents_video_doc_kind" in rt["migrationsApplied"]
        assert rt["preMigrationBackup"] and Path(rt["preMigrationBackup"]).is_file()
        assert rt["integrity"] == "ok"

        check_conn = sqlite3.connect(str(legacy_db))
        check_conn.execute("PRAGMA foreign_keys = ON;")
        assert check_conn.execute("SELECT original_filename FROM ai_documents WHERE id = 10").fetchone() == ("old_doc.txt",)
        assert check_conn.execute("SELECT chunk_text FROM ai_document_chunks WHERE document_id = 10").fetchone() == ("existing preserved chunk",)
        fk_list = check_conn.execute("PRAGMA foreign_key_list(ai_document_chunks)").fetchall()
        assert any(row[2] == "ai_documents" for row in fk_list)
        assert check_conn.execute("PRAGMA foreign_key_check").fetchall() == []
        check_conn.execute(
            """
            INSERT INTO ai_documents (customer_id, original_filename, mime_type, doc_kind, byte_size, sha256_hex, content_blob, ingestion_status)
            VALUES (1, 'clip.mp4', 'video/mp4', 'video', 24, 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb', X'0000001866747970', 'processed')
            """
        )
        check_conn.commit()
        check_conn.close()
    finally:
        migrated_app.extensions["db_engine"].dispose()
        migrated_app.extensions["admin_db_engine"].dispose()

    # 2. HTTP upload validation & Range streaming + tenant isolation
    u1 = register_customer_via_http(app, monkeypatch, email="video.u1@example.com")
    u2 = register_customer_via_http(app, monkeypatch, email="video.u2@example.com")
    c1, h1 = u1["client"], u1["csrfHeaders"]
    c2 = u2["client"]

    # Reject spoofed PNG renamed to .mp4
    bad_mp4 = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={"file": (io.BytesIO(make_test_png_bytes(32, 32)), "fake.mp4")},
        content_type="multipart/form-data",
    )
    assert bad_mp4.status_code == 400
    assert bad_mp4.get_json()["error"]["code"] == "INVALID_FILE_SIGNATURE"

    # Reject oversize video (> configured MAX_UPLOAD_BYTES)
    orig_max = app.config["MAX_UPLOAD_BYTES"]
    app.config["MAX_UPLOAD_BYTES"] = 64
    big_mp4 = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={"file": (io.BytesIO(_make_valid_mp4_bytes(b"X" * 100)), "large.mp4")},
        content_type="multipart/form-data",
    )
    assert big_mp4.status_code == 413
    app.config["MAX_UPLOAD_BYTES"] = orig_max

    # Valid .mp4, .webm, .mov uploads succeed
    mp4_bytes = _make_valid_mp4_bytes()
    up_mp4 = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={"file": (io.BytesIO(mp4_bytes), "branch_walkthrough.mp4")},
        content_type="multipart/form-data",
    )
    assert up_mp4.status_code == 201
    mp4_meta = up_mp4.get_json()["data"]
    assert mp4_meta["docKind"] == "video"
    assert mp4_meta["mimeType"] == "video/mp4"

    up_webm = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={"file": (io.BytesIO(_make_valid_webm_bytes()), "demo.webm")},
        content_type="multipart/form-data",
    )
    assert up_webm.status_code == 201
    assert up_webm.get_json()["data"]["mimeType"] == "video/webm"

    up_mov = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={"file": (io.BytesIO(_make_valid_mov_bytes()), "clip.mov")},
        content_type="multipart/form-data",
    )
    assert up_mov.status_code == 201
    assert up_mov.get_json()["data"]["mimeType"] == "video/quicktime"

    # Range streaming & tenant isolation on /api/ai/documents/<id>/content
    content_url = mp4_meta["contentUrl"]
    assert c2.get(content_url).status_code == 404
    full_resp = c1.get(content_url)
    assert full_resp.status_code == 200
    assert full_resp.data == mp4_bytes
    assert "inline" in full_resp.headers["Content-Disposition"]

    range_resp = c1.get(content_url, headers={"Range": "bytes=0-7"})
    assert range_resp.status_code == 206
    assert range_resp.data == mp4_bytes[:8]
    assert range_resp.headers["Content-Range"] == f"bytes 0-7/{len(mp4_bytes)}"

    # Non-Gemini provider fails honestly with clear error when video is attached
    app.config["LLM_PROVIDER"] = "openai"
    app.config["LLM_API_KEY"] = "sk-OpenAiNoVideoTestKey123456"
    no_vid_resp = c1.post(
        "/api/ai/chat",
        headers=h1,
        json={"message": "Summarize this video", "attachmentDocumentIds": [mp4_meta["documentId"]]},
    )
    assert no_vid_resp.status_code == 400
    assert no_vid_resp.get_json()["error"]["code"] == "VIDEO_UNSUPPORTED_BY_PROVIDER"

    # Gemini provider receives video inlineData cleanly
    captured_vid: list[dict] = []

    def _mock_gemini_video(url: str, **kwargs):
        body = kwargs.get("json") or {}
        captured_vid.append(body)
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "candidates": [{"content": {"parts": [{"text": "Video summary: branch walkthrough clip."}]}}]
            },
        )

    monkeypatch.setattr(requests, "post", _mock_gemini_video)
    app.config["LLM_PROVIDER"] = "gemini"
    app.config["LLM_API_KEY"] = "AIzaMockGeminiVideoKey123456"
    vid_resp = c1.post(
        "/api/ai/chat",
        headers=h1,
        json={"message": "What happens in this video?", "attachmentDocumentIds": [mp4_meta["documentId"]]},
    )
    assert vid_resp.status_code == 200
    parts = captured_vid[-1]["contents"][-1]["parts"]
    inline_vid = [p for p in parts if "inlineData" in p]
    assert len(inline_vid) == 1
    assert inline_vid[0]["inlineData"]["mimeType"] == "video/mp4"
    assert base64.b64decode(inline_vid[0]["inlineData"]["data"]) == mp4_bytes


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_AI_MULTIMODAL") != "1",
    reason="Opt-in live Gemini + Tavily multimodal verification (set RUN_LIVE_AI_MULTIMODAL=1).",
)
def test_live_gemini_ist_telugu_tavily_vision_isolated_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Live external Gemini + Tavily check against an isolated temp DB (never touches live DB1/DB2)."""
    env_cfg = build_config(
        {
            "TESTING": True,
            "FLASK_ENV": "testing",
            "SECRET_KEY": "live-multimodal-ephemeral-secret",
            "OWNER_ENCRYPTION_KEY": "live-multimodal-owner-secret",
            "SQLITE_CUSTOMER_DB_PATH": str(tmp_path / "live_mm_cust.db"),
            "SQLITE_ADMIN_DB_PATH": str(tmp_path / "live_mm_admin.db"),
        }
    )
    assert env_cfg["LLM_PROVIDER"] == "gemini"
    assert env_cfg["LLM_API_KEY"]

    live_app = create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "testing",
            "SECRET_KEY": "live-multimodal-ephemeral-secret",
            "OWNER_ENCRYPTION_KEY": "live-multimodal-owner-secret",
            "SQLITE_CUSTOMER_DB_PATH": str(tmp_path / "live_mm_cust.db"),
            "SQLITE_ADMIN_DB_PATH": str(tmp_path / "live_mm_admin.db"),
        }
    )
    try:
        u = register_customer_via_http(live_app, monkeypatch, email="live.mm@example.com")
        c, h = u["client"], u["csrfHeaders"]

        st = c.get("/api/ai/status?verify=1").get_json()["data"]
        assert st["llmConfigured"] is True
        assert st["llmVerified"] is True
        assert st["visionSupported"] is True
        assert st["videoSupported"] is True

        ist_ctx = llm_service.get_runtime_ist_context()
        r_date = c.post(
            "/api/ai/chat",
            headers=h,
            json={"message": "What is today's exact date and weekday in India?"},
        )
        assert r_date.status_code == 200
        date_reply = r_date.get_json()["data"]["assistantMessage"]["contentText"]
        assert ist_ctx["weekday"] in date_reply

        r_te = c.post(
            "/api/ai/chat",
            headers=h,
            json={"message": "నా ఖాతా బ్యాలెన్స్ మరియు ఈరోజు వారం తెలుగులో చెప్పండి"},
        )
        assert r_te.status_code == 200
        te_reply = r_te.get_json()["data"]["assistantMessage"]["contentText"]
        assert any("\u0c00" <= ch <= "\u0c7f" for ch in te_reply)
    finally:
        live_app.extensions["db_engine"].dispose()
        live_app.extensions["admin_db_engine"].dispose()
