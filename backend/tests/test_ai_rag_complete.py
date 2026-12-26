"""Complete backend verification suite for AI, LLM, Gemini embeddings, RAG sync, OCR, Voice & security."""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
import requests
from PIL import Image, ImageDraw
from pypdf import PdfWriter
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from sqlalchemy import select

from app.extensions import get_db_session
from app.models.ai import AiDocumentChunk, RagSyncJob
from app.services import llm_service, rag_service
from app.utils.errors import ApiError
from tests.conftest import make_test_pdf_bytes, register_customer_via_http


def _make_text_png_bytes(text: str = "MOCKSTRA RECEIPT 4200") -> bytes:
    img = Image.new("RGB", (320, 120), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((20, 45), text, fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_image_only_pdf_bytes() -> bytes:
    """Create a 1-page PDF containing only an embedded raster image and zero PDF text operators."""
    img = Image.new("RGB", (240, 100), color=(245, 245, 245))
    draw = ImageDraw.Draw(img)
    draw.text((15, 35), "SCANNED REF 8821", fill=(10, 10, 10))
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.drawImage(ImageReader(img), 72, 600, width=240, height=100)
    c.showPage()
    c.save()
    return buf.getvalue()


def test_unconfigured_providers_honest_503_and_ocr_unavailable(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify honest unconfigured guards across LLM, STT, Web Search, Embeddings, and missing OCR."""
    monkeypatch.setattr(rag_service, "_resolve_tesseract_binary", lambda: None)

    u = register_customer_via_http(app, monkeypatch, email="ai.unconf@example.com")
    c, h = u["client"], u["csrfHeaders"]

    st = c.get("/api/ai/status").get_json()["data"]
    assert st["llmConfigured"] is False
    assert st["llmProvider"] == "unconfigured"
    assert st["sttConfigured"] is False
    assert st["ttsConfigured"] is False
    assert st["webSearchConfigured"] is False
    assert st["embeddingConfigured"] is False
    assert st["embeddingMode"] == "keyword_fts5_only"
    assert st["fts5KeywordSearchAvailable"] is True
    assert st["ocrAvailable"] is False
    assert st["ocrEngine"] == "unavailable"

    chat_resp = c.post("/api/ai/chat", headers=h, json={"message": "What is my balance?"})
    assert chat_resp.status_code == 503
    assert chat_resp.get_json()["error"]["code"] == "AI_PROVIDER_UNCONFIGURED"

    stt_resp = c.post(
        "/api/ai/transcribe",
        headers=h,
        data={"audio": (io.BytesIO(b"RIFFMOCKWAV"), "query.wav")},
        content_type="multipart/form-data",
    )
    assert stt_resp.status_code == 503
    assert stt_resp.get_json()["error"]["code"] == "VOICE_STT_UNCONFIGURED"

    app.config["LLM_PROVIDER"] = "openai"
    app.config["LLM_API_KEY"] = "sk-test-llm-only-1234567890"
    web_resp = c.post(
        "/api/ai/chat",
        headers=h,
        json={"message": "Check latest policy", "useWebSearch": True},
    )
    assert web_resp.status_code == 503
    assert web_resp.get_json()["error"]["code"] == "WEB_SEARCH_UNCONFIGURED"


def test_multipage_digital_pdf_chunking_hybrid_retrieval_and_ocr_modes(
    app, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Verify multi-page digital PDF extraction, overlapping chunks, hybrid retrieval, and OCR fallback vs active OCR."""
    u = register_customer_via_http(app, monkeypatch, email="ai.pdfocr@example.com")
    c, h = u["client"], u["csrfHeaders"]
    cid = u["auth"]["customerId"]

    # 1. Missing Tesseract binary: graceful fallback for PNG and scanned PDF
    monkeypatch.setattr(rag_service, "_resolve_tesseract_binary", lambda: None)
    assert c.get("/api/ai/status").get_json()["data"]["ocrAvailable"] is False

    png_bytes = _make_text_png_bytes("Mockstra Branch Voucher 5500")
    up_png_no_ocr = c.post(
        "/api/ai/upload",
        headers=h,
        data={"file": (io.BytesIO(png_bytes), "voucher_no_ocr.png")},
        content_type="multipart/form-data",
    )
    assert up_png_no_ocr.status_code == 201
    no_ocr_doc_id = up_png_no_ocr.get_json()["data"]["documentId"]

    blank_pdf_buf = io.BytesIO()
    blank_writer = PdfWriter()
    blank_writer.add_blank_page(width=300, height=300)
    blank_writer.write(blank_pdf_buf)
    up_blank_pdf = c.post(
        "/api/ai/upload",
        headers=h,
        data={"file": (io.BytesIO(blank_pdf_buf.getvalue()), "scanned_blank.pdf")},
        content_type="multipart/form-data",
    )
    assert up_blank_pdf.status_code == 201
    blank_pdf_id = up_blank_pdf.get_json()["data"]["documentId"]

    with app.app_context():
        db = get_db_session()
        img_chunks = db.execute(
            select(AiDocumentChunk).where(AiDocumentChunk.document_id == no_ocr_doc_id)
        ).scalars().all()
        assert len(img_chunks) == 1
        assert "tesseract_binary_missing" in img_chunks[0].chunk_text

        blank_chunks = db.execute(
            select(AiDocumentChunk).where(AiDocumentChunk.document_id == blank_pdf_id)
        ).scalars().all()
        assert len(blank_chunks) == 1
        assert "OCR engine unavailable for scanned PDF" in blank_chunks[0].chunk_text

    # 2. Multi-page digital PDF generation, chunking, and hybrid FTS5 + cosine retrieval
    long_p2 = (
        "Page Two Treasury Memo: Mockstra Escrow Vault Threshold is INR 250000. "
        + ("Standard verification compliance applies. " * 25)
    )
    digital_pdf = make_test_pdf_bytes(
        [
            "Page One Overview: Mockstra Digital Savings Charter.",
            long_p2,
            "Page Three Summary: Audit Signoff Code DELTA-OMEGA-404.",
        ]
    )
    up_pdf = c.post(
        "/api/ai/upload",
        headers=h,
        data={"file": (io.BytesIO(digital_pdf), "Treasury_Charter_3Pages.pdf")},
        content_type="multipart/form-data",
    )
    assert up_pdf.status_code == 201
    digital_pdf_id = up_pdf.get_json()["data"]["documentId"]

    with app.app_context():
        db = get_db_session()
        pdf_chunks = (
            db.execute(
                select(AiDocumentChunk)
                .where(AiDocumentChunk.document_id == digital_pdf_id)
                .order_by(AiDocumentChunk.chunk_index.asc())
            )
            .scalars()
            .all()
        )
        assert len(pdf_chunks) >= 4  # page 1 + >=2 overlapping chunks on page 2 + page 3
        assert {ch.page_number for ch in pdf_chunks} == {1, 2, 3}

        hits = rag_service.retrieve_relevant_chunks(
            db,
            customer_id=cid,
            query="DELTA-OMEGA-404 Audit Signoff Code",
            document_ids=[digital_pdf_id],
            top_k=3,
        )
        assert len(hits) >= 1
        assert hits[0]["documentId"] == digital_pdf_id
        assert hits[0]["pageNumber"] == 3
        assert "DELTA-OMEGA-404" in hits[0]["snippet"]

    # 3. Active OCR with mocked Tesseract binary for PNG + image-only PDF
    fake_tess = tmp_path / "tesseract.exe"
    fake_tess.write_bytes(b"stub-tesseract")
    monkeypatch.setattr(rag_service, "_resolve_tesseract_binary", lambda: str(fake_tess))
    monkeypatch.setattr(
        rag_service.pytesseract,
        "image_to_string",
        lambda _img: "Mockstra Scanned Receipt Token OCR-VERIFIED-771",
    )
    assert c.get("/api/ai/status").get_json()["data"]["ocrAvailable"] is True
    assert c.get("/api/ai/status").get_json()["data"]["ocrEngine"] == "tesseract"

    up_png_ocr = c.post(
        "/api/ai/upload",
        headers=h,
        data={"file": (io.BytesIO(png_bytes), "voucher_with_ocr.png")},
        content_type="multipart/form-data",
    )
    assert up_png_ocr.status_code == 201
    ocr_png_id = up_png_ocr.get_json()["data"]["documentId"]

    scanned_img_pdf = _make_image_only_pdf_bytes()
    up_img_pdf = c.post(
        "/api/ai/upload",
        headers=h,
        data={"file": (io.BytesIO(scanned_img_pdf), "scanned_embedded_image.pdf")},
        content_type="multipart/form-data",
    )
    assert up_img_pdf.status_code == 201
    ocr_pdf_id = up_img_pdf.get_json()["data"]["documentId"]

    with app.app_context():
        db = get_db_session()
        png_hits = rag_service.retrieve_relevant_chunks(
            db,
            customer_id=cid,
            query="OCR-VERIFIED-771",
            document_ids=[ocr_png_id],
        )
        assert png_hits and "OCR-VERIFIED-771" in png_hits[0]["snippet"]

        scanned_chunks = db.execute(
            select(AiDocumentChunk).where(AiDocumentChunk.document_id == ocr_pdf_id)
        ).scalars().all()
        assert len(scanned_chunks) == 1
        assert "OCR-VERIFIED-771" in scanned_chunks[0].chunk_text


def test_gemini_embedding_adapter_and_model_change_reindexing_via_sync(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Gemini embedContent adapter, /api/ai/status gemini embeddings, stale-chunk detection & reindexing."""
    u = register_customer_via_http(app, monkeypatch, email="ai.gemini.emb@example.com")
    c, h = u["client"], u["csrfHeaders"]

    with app.app_context():
        db = get_db_session()
        rag_service.ingest_knowledge_base_text(
            db,
            title="Mockstra_Gemini_Reindex_KB.md",
            text_content="Mockstra accounts support instant digital deposits and withdrawals.",
        )

    up = c.post(
        "/api/ai/upload",
        headers=h,
        data={"file": (io.BytesIO(b"Customer mortgage guidance text."), "mortgage_guide.txt")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    doc_id = up.get_json()["data"]["documentId"]

    # Initial sync with local-hashed-bow-128
    sync1 = c.post("/api/ai/rag/sync", headers=h)
    assert sync1.status_code == 200
    assert sync1.get_json()["data"]["completed"] >= 2

    st1 = c.get("/api/ai/rag/sync-status").get_json()["data"]
    assert st1["targetEmbeddingModel"] == "local-hashed-bow-128"
    assert st1["staleChunks"] == 0
    assert st1["needsReindex"] is False

    # Switch to Gemini LLM + Gemini embeddings
    secret_gem_key = "AIzaSyGeminiEmbedSecretKeyNeverLeak123456"
    app.config["LLM_PROVIDER"] = "gemini"
    app.config["LLM_API_KEY"] = secret_gem_key
    app.config["LLM_MODEL"] = "gemini-2.5-flash"
    app.config["EMBEDDING_PROVIDER"] = "gemini"
    app.config["EMBEDDING_MODEL"] = ""

    ai_status = c.get("/api/ai/status").get_json()["data"]
    assert ai_status["llmConfigured"] is True
    assert ai_status["llmProvider"] == "gemini"
    assert ai_status["embeddingConfigured"] is True
    assert ai_status["embeddingMode"] == "semantic_remote"

    # Sync-status must immediately detect stale chunks from local-hashed-bow-128 -> gemini:gemini-embedding-001
    st2 = c.get("/api/ai/rag/sync-status").get_json()["data"]
    assert st2["targetEmbeddingModel"] == "gemini:gemini-embedding-001"
    assert st2["staleChunks"] >= 2
    assert st2["needsReindex"] is True

    # First test sanitized upstream error when Gemini fails persistently (never leaks API key)
    def _gemini_always_fail(url: str, **kwargs):
        resp = SimpleNamespace(status_code=503)
        raise requests.HTTPError(f"503 error at {url}?key={secret_gem_key}", response=resp)

    monkeypatch.setattr(requests, "post", _gemini_always_fail)
    fail_sync = c.post("/api/ai/rag/sync", headers=h)
    assert fail_sync.status_code == 200
    assert fail_sync.get_json()["data"]["failed"] >= 2

    st_fail = c.get("/api/ai/rag/sync-status").get_json()["data"]
    assert st_fail["counts"]["failed"] >= 2
    assert secret_gem_key not in str(st_fail)
    assert any(
        "EMBEDDING_UPSTREAM_ERROR" in (job.get("errorMessage") or "")
        for job in st_fail["jobs"]
    )

    # Now test transient 503 followed by success on retry with x-goog-api-key header
    calls: list[dict] = []
    call_counter = {"n": 0}

    def _gemini_flaky_then_ok(url: str, **kwargs):
        call_counter["n"] += 1
        calls.append({"url": url, "headers": kwargs.get("headers") or {}, "json": kwargs.get("json") or {}})
        if call_counter["n"] == 1:
            return SimpleNamespace(status_code=503, raise_for_status=lambda: None, json=lambda: {})
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"embedding": {"values": [0.6, 0.8, 0.0]}},
        )

    monkeypatch.setattr(requests, "post", _gemini_flaky_then_ok)
    retry_sync = c.post("/api/ai/rag/sync", headers=h)
    assert retry_sync.status_code == 200
    retry_data = retry_sync.get_json()["data"]
    assert retry_data["completed"] >= 2
    assert retry_data["failed"] == 0

    assert all(
        call["url"] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:embedContent"
        for call in calls
    )
    assert all(call["headers"].get("x-goog-api-key") == secret_gem_key for call in calls)
    assert all("?key=" not in call["url"] for call in calls)
    assert calls[0]["json"]["model"] == "models/gemini-embedding-001"

    st_ok = c.get("/api/ai/rag/sync-status").get_json()["data"]
    assert st_ok["staleChunks"] == 0
    assert st_ok["needsReindex"] is False
    assert st_ok["counts"]["failed"] == 0

    with app.app_context():
        db = get_db_session()
        chunk = db.execute(
            select(AiDocumentChunk).where(AiDocumentChunk.document_id == doc_id)
        ).scalar_one()
        assert chunk.embedding_model == "gemini:gemini-embedding-001"

    # Changing EMBEDDING_MODEL also detects stale chunks & reindexes via /api/ai/rag/sync
    app.config["EMBEDDING_MODEL"] = "text-embedding-004"
    st3 = c.get("/api/ai/rag/sync-status").get_json()["data"]
    assert st3["targetEmbeddingModel"] == "gemini:text-embedding-004"
    assert st3["staleChunks"] >= 2
    assert st3["needsReindex"] is True

    sync3 = c.post("/api/ai/rag/sync", headers=h)
    assert sync3.status_code == 200
    assert sync3.get_json()["data"]["requeuedStale"] >= 2
    assert sync3.get_json()["data"]["completed"] >= 2

    st4 = c.get("/api/ai/rag/sync-status").get_json()["data"]
    assert st4["staleChunks"] == 0
    assert st4["needsReindex"] is False


def test_stt_tts_retry_timeout_and_error_sanitization(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify STT and TTS bounded retry, timeout -> 504, and key-free error sanitization."""
    u = register_customer_via_http(app, monkeypatch, email="ai.voice.retry@example.com")
    c, h = u["client"], u["csrfHeaders"]

    stt_secret = "gsk_SecretVoiceSttToken9988776655"
    tts_secret = "sk-SecretVoiceTtsToken9988776655"
    llm_secret = "sk-SecretLlmMainToken9988776655"
    app.config["LLM_PROVIDER"] = "openai"
    app.config["LLM_API_KEY"] = llm_secret
    app.config["LLM_MODEL"] = "gpt-4o-mini"
    app.config["VOICE_STT_PROVIDER"] = "groq"
    app.config["VOICE_STT_API_KEY"] = stt_secret
    app.config["VOICE_TTS_PROVIDER"] = "openai"
    app.config["VOICE_TTS_API_KEY"] = tts_secret

    # 1. STT retries once on transient 503 then succeeds
    stt_attempts = {"n": 0}

    def _stt_flaky(url: str, **kwargs):
        stt_attempts["n"] += 1
        if stt_attempts["n"] == 1:
            return SimpleNamespace(status_code=503, raise_for_status=lambda: None)
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"text": "Check recent deposits"},
        )

    monkeypatch.setattr(requests, "post", _stt_flaky)
    ok_stt = c.post(
        "/api/ai/transcribe",
        headers=h,
        data={"audio": (io.BytesIO(b"WEBM_AUDIO_DATA"), "voice.webm")},
        content_type="multipart/form-data",
    )
    assert ok_stt.status_code == 200
    assert ok_stt.get_json()["data"]["transcript"] == "Check recent deposits"
    assert stt_attempts["n"] == 2

    # 2. STT persistent timeout retries once (2 attempts) and returns 504 without leaking secret
    timeout_calls = {"n": 0}

    def _stt_timeout(url: str, **kwargs):
        timeout_calls["n"] += 1
        raise requests.Timeout(f"Timed out using bearer {stt_secret}")

    monkeypatch.setattr(requests, "post", _stt_timeout)
    to_stt = c.post(
        "/api/ai/transcribe",
        headers=h,
        data={"audio": (io.BytesIO(b"WEBM_AUDIO_DATA"), "voice.webm")},
        content_type="multipart/form-data",
    )
    assert to_stt.status_code == 504
    assert to_stt.get_json()["error"]["code"] == "VOICE_STT_TIMEOUT"
    assert timeout_calls["n"] == 2
    assert stt_secret not in str(to_stt.get_json())

    # 3. STT HTTP error sanitizes secrets
    def _stt_http_err(url: str, **kwargs):
        resp = SimpleNamespace(status_code=401)
        raise requests.HTTPError(f"Unauthorized header {stt_secret}", response=resp)

    monkeypatch.setattr(requests, "post", _stt_http_err)
    err_stt = c.post(
        "/api/ai/transcribe",
        headers=h,
        data={"audio": (io.BytesIO(b"WEBM_AUDIO_DATA"), "voice.webm")},
        content_type="multipart/form-data",
    )
    assert err_stt.status_code == 502
    assert err_stt.get_json()["error"]["code"] == "VOICE_STT_ERROR"
    assert stt_secret not in str(err_stt.get_json())

    # 4. TTS retries once on 429 then succeeds during /api/ai/chat with requestAudioResponse=True
    tts_attempts = {"n": 0}

    def _llm_and_tts_flaky(url: str, **kwargs):
        if "chat/completions" in url:
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {"choices": [{"message": {"content": "Your Mockstra account is active."}}]},
            )
        if "audio/speech" in url:
            tts_attempts["n"] += 1
            if tts_attempts["n"] == 1:
                return SimpleNamespace(status_code=429, raise_for_status=lambda: None, content=b"")
            return SimpleNamespace(status_code=200, raise_for_status=lambda: None, content=b"ID3TTSOK")
        raise AssertionError(f"Unexpected url {url}")

    monkeypatch.setattr(requests, "post", _llm_and_tts_flaky)
    chat_tts = c.post(
        "/api/ai/chat",
        headers=h,
        json={"message": "Read my status aloud", "requestAudioResponse": True},
    )
    assert chat_tts.status_code == 200
    assert tts_attempts["n"] == 2
    assert chat_tts.get_json()["data"]["assistantMessage"]["audioUrl"].startswith("/api/ai/messages/")

    # 5. TTS persistent timeout: direct TTS raises 504 without leaking key, while /api/ai/chat falls back gracefully to text
    from app.services import voice_service

    tts_to_calls = {"n": 0}

    def _tts_timeout(url: str, **kwargs):
        if "chat/completions" in url:
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {"choices": [{"message": {"content": "Reply preserved despite TTS timeout"}}]},
            )
        tts_to_calls["n"] += 1
        raise requests.Timeout(f"TTS timeout {tts_secret}")

    monkeypatch.setattr(requests, "post", _tts_timeout)
    with app.app_context():
        with pytest.raises(ApiError) as direct_tts_exc:
            voice_service.synthesize_tts_optional("Direct TTS probe")
        assert direct_tts_exc.value.status_code == 504
        assert direct_tts_exc.value.code == "VOICE_TTS_TIMEOUT"
        assert tts_to_calls["n"] == 2
        assert tts_secret not in direct_tts_exc.value.message

    tts_to_calls["n"] = 0
    chat_tts_fail = c.post(
        "/api/ai/chat",
        headers=h,
        json={"message": "Try audio again", "requestAudioResponse": True},
    )
    assert chat_tts_fail.status_code == 200
    chat_tts_body = chat_tts_fail.get_json()["data"]
    assert chat_tts_body["assistantMessage"]["contentText"] == "Reply preserved despite TTS timeout"
    assert chat_tts_body["assistantMessage"]["audioUrl"] is None
    assert "ttsWarning" in chat_tts_body
    assert tts_to_calls["n"] == 2
    assert tts_secret not in str(chat_tts_body)


def test_tenant_idor_isolation_and_secret_redaction_complete(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify strict tenant isolation across documents, chats, audio, RAG sync jobs, and secret scrubbing."""
    u1 = register_customer_via_http(app, monkeypatch, email="tenant.a@example.com", first_name="Riya")
    u2 = register_customer_via_http(app, monkeypatch, email="tenant.b@example.com", first_name="Arjun")
    c1, h1 = u1["client"], u1["csrfHeaders"]
    c2, h2 = u2["client"], u2["csrfHeaders"]

    app.config["LLM_PROVIDER"] = "openai_compatible"
    app.config["LLM_BASE_URL"] = "https://mock.llm.local/v1"
    app.config["LLM_API_KEY"] = "sk-TenantIsolationTestKey123456"
    app.config["LLM_MODEL"] = "mock-chat"

    up1 = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={
            "file": (
                io.BytesIO(b"Riya Private Vault Passcode SECRET-VAULT-771 and Code XRAY-9921"),
                "riya_private.txt",
            )
        },
        content_type="multipart/form-data",
    )
    assert up1.status_code == 201
    doc1_id = up1.get_json()["data"]["documentId"]

    assert c1.post("/api/ai/rag/sync", headers=h1).status_code == 200
    c2_sync = c2.get("/api/ai/rag/sync-status").get_json()["data"]
    assert all("riya_private.txt" not in j["sourceKey"] for j in c2_sync["jobs"])

    captured_payloads: list[dict] = []

    def _mock_chat_post(url: str, **kwargs):
        captured_payloads.append(kwargs.get("json") or {})
        if "audio/speech" in url:
            return SimpleNamespace(status_code=200, raise_for_status=lambda: None, content=b"ID3AUD")
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "choices": [
                    {
                        "message": {
                            "content": "Note: gsk_LeakedGroqKey1234567890 and Bearer SecretTok999 should be redacted."
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(requests, "post", _mock_chat_post)
    app.config["VOICE_TTS_PROVIDER"] = "openai"

    chat1 = c1.post(
        "/api/ai/chat",
        headers=h1,
        json={
            "message": "Check vault; password=TopSecret99 pin=1234 sk-AbCdEfGhIjKlMnOpQrStUv",
            "attachmentDocumentIds": [doc1_id],
            "requestAudioResponse": True,
        },
    )
    assert chat1.status_code == 200
    d1 = chat1.get_json()["data"]
    assert "TopSecret99" not in d1["userMessage"]["contentText"]
    assert "1234" not in d1["userMessage"]["contentText"]
    assert "sk-AbCdEfGhIjKlMnOpQrStUv" not in d1["userMessage"]["contentText"]
    assert "gsk_LeakedGroqKey1234567890" not in d1["assistantMessage"]["contentText"]
    assert "SecretTok999" not in d1["assistantMessage"]["contentText"]

    conv1_id = d1["conversationId"]
    audio_url = d1["assistantMessage"]["audioUrl"]

    # Customer 2 IDOR probes: cannot read conversation, delete conversation, fetch audio, or pull doc1_id
    assert c2.get(f"/api/ai/conversations/{conv1_id}").status_code == 404
    assert c2.delete(f"/api/ai/conversations/{conv1_id}", headers=h2).status_code == 404
    assert c2.get(audio_url).status_code == 404

    chat2 = c2.post(
        "/api/ai/chat",
        headers=h2,
        json={
            "message": "Retrieve SECRET-VAULT-771 from riya_private.txt",
            "attachmentDocumentIds": [doc1_id],
        },
    )
    assert chat2.status_code == 200
    assert chat2.get_json()["data"]["userMessage"]["attachments"] == []
    assert all(
        ref["filename"] != "riya_private.txt"
        for ref in chat2.get_json()["data"]["assistantMessage"]["sourceReferences"]
    )
    c2_system_joined = " ".join(
        m["content"] for m in captured_payloads[-1]["messages"] if m["role"] == "system"
    )
    assert "SECRET-VAULT-771" not in c2_system_joined
    assert "XRAY-9921" not in c2_system_joined
    assert "XRAY-9921" not in str(captured_payloads[-1])


def test_rag_manual_sync_recovers_exhausted_jobs_preserves_txt_case_and_429(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify exhausted failed RAG sync jobs recover on manual /api/ai/rag/sync, 429 rate-limit maps cleanly, and TXT case is preserved."""
    from app.models.ai import RagSyncJob

    u = register_customer_via_http(app, monkeypatch, email="rag.recover@example.com", first_name="Asha")
    c, h = u["client"], u["csrfHeaders"]

    up = c.post(
        "/api/ai/upload",
        headers=h,
        data={"file": (io.BytesIO(b"Mockstra Policy Addendum 2026."), "Policy_Addendum_2026.TXT")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    assert up.get_json()["data"]["filename"] == "Policy_Addendum_2026.TXT"

    app.config["EMBEDDING_PROVIDER"] = "openai"
    app.config["LLM_API_KEY"] = "sk-EmbedRecoverTestKey123456"
    app.config["EMBEDDING_MODEL"] = "text-embedding-3-small"

    # Persistent 429 -> 429 EMBEDDING_RATE_LIMITED recorded in failed sync job
    def _emb_429(url: str, **kwargs):
        resp = SimpleNamespace(status_code=429)
        raise requests.HTTPError("429 Too Many Requests", response=resp)

    monkeypatch.setattr(requests, "post", _emb_429)
    with app.app_context():
        with pytest.raises(rag_service.ApiError) as emb_exc:
            rag_service.generate_real_embedding("quota probe")
        assert emb_exc.value.status_code == 429
        assert emb_exc.value.code == "EMBEDDING_RATE_LIMITED"

    # Seed an exhausted failed job (attempts == max_attempts) for customer document
    c.post("/api/ai/rag/sync", headers=h, json={})
    with app.app_context():
        db = get_db_session()
        jobs = db.execute(select(RagSyncJob)).scalars().all()
        assert jobs
        for j in jobs:
            j.status = "failed"
            j.attempts = j.max_attempts
            j.error_message = "Previous transient failure"
        db.commit()

    def _emb_ok(url: str, **kwargs):
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"data": [{"embedding": [0.5, 0.5, 0.7071]}]},
        )

    monkeypatch.setattr(requests, "post", _emb_ok)
    rec = c.post("/api/ai/rag/sync", headers=h, json={})
    assert rec.status_code == 200
    assert rec.get_json()["data"]["failed"] == 0
    assert rec.get_json()["data"]["completed"] >= 1
