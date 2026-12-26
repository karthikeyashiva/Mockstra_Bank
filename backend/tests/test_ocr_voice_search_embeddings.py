"""Focused tests for MB-17 (OCR), MB-18 (STT), MB-19 (TTS), MB-20 (Web Search), and MB-21 (Embeddings/Hybrid RAG)."""

from __future__ import annotations

import io
import os
from types import SimpleNamespace

import pytest
import requests
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from sqlalchemy import select

from app import create_app
from app.config import build_config
from app.extensions import get_db_session
from app.models.ai import AiDocumentChunk
from app.services import rag_service, voice_service, web_search_service
from app.utils.errors import ApiError
from tests.conftest import register_customer_via_http


def _make_ocr_image_bytes(fmt: str = "PNG", label: str = "MOCKSTRA OCR 2026") -> bytes:
    img = Image.new("RGB", (280, 96), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((16, 36), label, fill=(10, 10, 10))
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _make_scanned_image_pdf_bytes(page_labels: list[str]) -> bytes:
    """Create a multi-page image-only PDF with zero PDF text layer."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    for label in page_labels:
        img = Image.new("RGB", (260, 90), color=(248, 248, 248))
        draw = ImageDraw.Draw(img)
        draw.text((12, 32), label, fill=(0, 0, 0))
        c.drawImage(ImageReader(img), 72, 620, width=260, height=90)
        c.showPage()
    c.save()
    return buf.getvalue()


# ---------------------------------------------------------------------------
# MB-17: OCR Pipeline (Host Check, PNG/JPG OCR, Scanned PDF OCR -> FTS5 -> Citations)
# ---------------------------------------------------------------------------


def test_host_missing_tesseract_and_ocr_disabled_honest_fallback(app) -> None:
    """Verify real host check when Tesseract binary is absent and OCR_PROVIDER=disabled handling."""
    png_bytes = _make_ocr_image_bytes("PNG", "HOST CHECK")
    with app.app_context():
        assert rag_service._resolve_tesseract_binary() is None
        assert rag_service._is_ocr_runtime_ready() is False
        assert rag_service.extract_image_ocr_text(png_bytes) == ("", "tesseract_binary_missing")

        app.config["OCR_PROVIDER"] = "disabled"
        assert rag_service._is_ocr_runtime_ready() is False
        assert rag_service.extract_image_ocr_text(png_bytes) == ("", "ocr_disabled")


def test_ocr_png_jpg_and_scanned_pdf_connected_to_rag_citations(
    app, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Verify PNG, JPG, and multi-page image-only scanned PDF OCR index into FTS5 and retrieve citations."""
    u = register_customer_via_http(app, monkeypatch, email="mb17.ocr@example.com")
    c, h = u["client"], u["csrfHeaders"]
    cid = u["auth"]["customerId"]

    png_bytes = _make_ocr_image_bytes("PNG", "PNG INVOICE TOKEN")
    jpg_bytes = _make_ocr_image_bytes("JPEG", "JPG RECEIPT TOKEN")
    scanned_pdf = _make_scanned_image_pdf_bytes(["SCAN PAGE ONE ALPHA", "SCAN PAGE TWO ZEBRA"])

    # 1. Missing binary fallback for scanned PDF & JPG
    monkeypatch.setattr(rag_service, "_resolve_tesseract_binary", lambda: None)
    up_no_ocr = c.post(
        "/api/ai/upload",
        headers=h,
        data={"file": (io.BytesIO(scanned_pdf), "scanned_fallback.pdf")},
        content_type="multipart/form-data",
    )
    assert up_no_ocr.status_code == 201
    fallback_doc_id = up_no_ocr.get_json()["data"]["documentId"]
    with app.app_context():
        db = get_db_session()
        fallback_chunk = db.execute(
            select(AiDocumentChunk).where(AiDocumentChunk.document_id == fallback_doc_id)
        ).scalar_one()
        assert "OCR engine unavailable for scanned PDF" in fallback_chunk.chunk_text

    # 2. Active Tesseract binary via mocked executable + pytesseract.image_to_string
    fake_tess = tmp_path / "tesseract.exe"
    fake_tess.write_bytes(b"stub-tesseract")
    app.config["TESSERACT_CMD"] = str(fake_tess)
    monkeypatch.setattr(rag_service, "_resolve_tesseract_binary", lambda: str(fake_tess))

    ocr_counter = {"n": 0}

    def _fake_image_to_string(img) -> str:
        ocr_counter["n"] += 1
        fmt = (getattr(img, "format", None) or "").upper()
        if fmt == "JPEG":
            return "Mockstra JPG Deposit Slip REF-JPG-902"
        if ocr_counter["n"] == 1:
            return "Mockstra PNG Wire Receipt REF-PNG-101"
        if ocr_counter["n"] == 3:
            return "Scanned Statement Page 1 Summary REF-PDF-P1"
        return "Scanned Statement Page 2 Escrow Audit REF-PDF-P2"

    monkeypatch.setattr(rag_service.pytesseract, "image_to_string", _fake_image_to_string)

    up_png = c.post(
        "/api/ai/upload",
        headers=h,
        data={"file": (io.BytesIO(png_bytes), "wire_receipt.png")},
        content_type="multipart/form-data",
    )
    assert up_png.status_code == 201
    png_doc_id = up_png.get_json()["data"]["documentId"]

    up_jpg = c.post(
        "/api/ai/upload",
        headers=h,
        data={"file": (io.BytesIO(jpg_bytes), "deposit_slip.JPG")},
        content_type="multipart/form-data",
    )
    assert up_jpg.status_code == 201
    jpg_doc_id = up_jpg.get_json()["data"]["documentId"]

    up_pdf = c.post(
        "/api/ai/upload",
        headers=h,
        data={"file": (io.BytesIO(scanned_pdf), "scanned_statement.pdf")},
        content_type="multipart/form-data",
    )
    assert up_pdf.status_code == 201
    pdf_doc_id = up_pdf.get_json()["data"]["documentId"]

    with app.app_context():
        db = get_db_session()
        png_hits = rag_service.retrieve_relevant_chunks(
            db, customer_id=cid, query="REF-PNG-101", document_ids=[png_doc_id]
        )
        assert png_hits and png_hits[0]["documentId"] == png_doc_id
        assert png_hits[0]["docKind"] == "image"
        assert png_hits[0]["pageNumber"] == 1
        assert "REF-PNG-101" in png_hits[0]["snippet"]

        jpg_hits = rag_service.retrieve_relevant_chunks(
            db, customer_id=cid, query="REF-JPG-902", document_ids=[jpg_doc_id]
        )
        assert jpg_hits and jpg_hits[0]["documentId"] == jpg_doc_id
        assert "REF-JPG-902" in jpg_hits[0]["snippet"]

        pdf_hits = rag_service.retrieve_relevant_chunks(
            db, customer_id=cid, query="REF-PDF-P2 Escrow Audit", document_ids=[pdf_doc_id]
        )
        assert pdf_hits and pdf_hits[0]["documentId"] == pdf_doc_id
        assert pdf_hits[0]["docKind"] == "pdf"
        assert pdf_hits[0]["pageNumber"] == 2
        assert "REF-PDF-P2" in pdf_hits[0]["snippet"]


# ---------------------------------------------------------------------------
# MB-18 & MB-19: Voice STT & TTS
# ---------------------------------------------------------------------------


def test_stt_validation_unconfigured_retry_timeout_and_formats(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify STT accepts browser audio formats, rejects invalid inputs, retries transiently, and maps 503/504."""
    with app.app_context():
        # Unconfigured STT -> 503
        with pytest.raises(ApiError) as unconf_exc:
            voice_service.transcribe_audio_upload(b"WEBM_MOCK", "clip.webm", "audio/webm")
        assert unconf_exc.value.status_code == 503
        assert unconf_exc.value.code == "VOICE_STT_UNCONFIGURED"

        stt_secret = "sk-SecretSttKeyNeverLeak991122"
        app.config["VOICE_STT_PROVIDER"] = "openai"
        app.config["VOICE_STT_API_KEY"] = stt_secret

        # Reject empty, oversize, bad extension, bad MIME, and spoofed binary prefix
        for bad_bytes, bad_name, bad_mime in [
            (b"", "empty.webm", "audio/webm"),
            (b"A" * (10 * 1024 * 1024 + 1), "huge.webm", "audio/webm"),
            (b"hello world", "notes.txt", "text/plain"),
            (b"RIFFMOCK", "payload.exe", "audio/wav"),
            (b"RIFFMOCK", "spoof.wav", "application/pdf"),
            (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "spoof.wav", "audio/wav"),
            (b'{"error":"not audio"}', "spoof.mp3", "audio/mpeg"),
            (b"%PDF-1.7\n...", "fake.wav", "audio/wav"),
            (b"\x89PNG\r\n\x1a\n...", "fake.mp3", "audio/mpeg"),
            (b"AUDIO_NO_META", "blob", ""),
        ]:
            with pytest.raises(ApiError) as bad_exc:
                voice_service.transcribe_audio_upload(bad_bytes, bad_name, bad_mime)
            assert bad_exc.value.status_code == 400
            assert bad_exc.value.code == "INVALID_AUDIO"

        # Accept common browser audio formats + retry on 429 then succeed
        accepted_cases = [
            ("rec.webm", "audio/webm;codecs=opus"),
            ("rec.webm", "video/webm"),
            ("rec.wav", "audio/wav"),
            ("rec.mp3", "audio/mp3"),
            ("rec.mp3", "audio/mpeg"),
            ("rec.ogg", "audio/ogg"),
            ("rec.m4a", "audio/x-m4a"),
            ("rec.mp4", "audio/mp4"),
        ]
        seen_files: list[tuple[str, str]] = []

        def _stt_ok(url: str, **kwargs):
            file_tuple = kwargs["files"]["file"]
            seen_files.append((file_tuple[0], file_tuple[2]))
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {"text": "Check savings balance"},
            )

        monkeypatch.setattr(requests, "post", _stt_ok)
        for fname, mime in accepted_cases:
            assert voice_service.transcribe_audio_upload(b"RIFFMOCKAUDIO", fname, mime) == "Check savings balance"
        assert len(seen_files) == len(accepted_cases)

        # Transient 429 then 200
        calls = {"n": 0}

        def _stt_429_then_ok(url: str, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                return SimpleNamespace(status_code=429, raise_for_status=lambda: None)
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {"text": "Retried OK"},
            )

        monkeypatch.setattr(requests, "post", _stt_429_then_ok)
        assert voice_service.transcribe_audio_upload(b"MOCKWEBM", "../../evil.webm", "audio/webm") == "Retried OK"
        assert calls["n"] == 2

        # Non-dict JSON STT response -> 502 VOICE_STT_ERROR
        monkeypatch.setattr(
            requests,
            "post",
            lambda url, **kwargs: SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: ["unexpected", "list"],
            ),
        )
        with pytest.raises(ApiError) as bad_fmt_exc:
            voice_service.transcribe_audio_upload(b"MOCKWEBM", "voice.webm", "audio/webm")
        assert bad_fmt_exc.value.status_code == 502
        assert bad_fmt_exc.value.code == "VOICE_STT_ERROR"

        # Persistent Timeout -> 504 without leaking secret
        timeout_calls = {"n": 0}

        def _stt_timeout(url: str, **kwargs):
            timeout_calls["n"] += 1
            raise requests.Timeout(f"Timed out with {stt_secret}")

        monkeypatch.setattr(requests, "post", _stt_timeout)
        with pytest.raises(ApiError) as to_exc:
            voice_service.transcribe_audio_upload(b"MOCKWEBM", "voice.webm", "audio/webm")
        assert to_exc.value.status_code == 504
        assert to_exc.value.code == "VOICE_STT_TIMEOUT"
        assert timeout_calls["n"] == 2
        assert stt_secret not in to_exc.value.message

        # Persistent 503 -> 502 without leaking secret
        def _stt_503(url: str, **kwargs):
            resp = SimpleNamespace(status_code=503)
            raise requests.HTTPError(f"503 error key={stt_secret}", response=resp)

        monkeypatch.setattr(requests, "post", _stt_503)
        with pytest.raises(ApiError) as err_exc:
            voice_service.transcribe_audio_upload(b"MOCKWEBM", "voice.webm", "audio/webm")
        assert err_exc.value.status_code == 502
        assert err_exc.value.code == "VOICE_STT_ERROR"
        assert stt_secret not in err_exc.value.message


def test_tts_mp3_generation_retry_and_error_guards(app, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify TTS returns None when unconfigured, generates MP3 BLOB, and handles failures safely."""
    with app.app_context():
        assert voice_service.synthesize_tts_optional("Hello Mockstra") is None

        tts_secret = "sk-SecretTtsKeyNeverLeak554433"
        app.config["VOICE_TTS_PROVIDER"] = "openai"
        app.config["VOICE_TTS_API_KEY"] = tts_secret

        assert voice_service.synthesize_tts_optional("   ") is None

        # Valid MP3 generation
        monkeypatch.setattr(
            requests,
            "post",
            lambda url, **kwargs: SimpleNamespace(
                status_code=200, raise_for_status=lambda: None, content=b"ID3VALIDMP3DATA"
            ),
        )
        res = voice_service.synthesize_tts_optional("Your balance is five thousand rupees.")
        assert res is not None
        blob, mime, dur = res
        assert blob == b"ID3VALIDMP3DATA"
        assert mime == "audio/mpeg"
        assert dur >= 1

        # Reject JSON error payload disguised with HTTP 200 (body or Content-Type)
        monkeypatch.setattr(
            requests,
            "post",
            lambda url, **kwargs: SimpleNamespace(
                status_code=200, raise_for_status=lambda: None, content=b'{"error":"bad"}'
            ),
        )
        with pytest.raises(ApiError) as bad_blob_exc:
            voice_service.synthesize_tts_optional("Test audio")
        assert bad_blob_exc.value.status_code == 502
        assert bad_blob_exc.value.code == "VOICE_TTS_ERROR"

        monkeypatch.setattr(
            requests,
            "post",
            lambda url, **kwargs: SimpleNamespace(
                status_code=200,
                headers={"Content-Type": "application/json; charset=utf-8"},
                raise_for_status=lambda: None,
                content=b"RAW_NOT_AUDIO",
            ),
        )
        with pytest.raises(ApiError) as bad_ct_exc:
            voice_service.synthesize_tts_optional("Test audio")
        assert bad_ct_exc.value.status_code == 502
        assert bad_ct_exc.value.code == "VOICE_TTS_ERROR"

        # Persistent failure -> 502, persistent timeout -> 504
        def _tts_502(url: str, **kwargs):
            resp = SimpleNamespace(status_code=502)
            raise requests.HTTPError(f"Bad gateway {tts_secret}", response=resp)

        monkeypatch.setattr(requests, "post", _tts_502)
        with pytest.raises(ApiError) as fail_exc:
            voice_service.synthesize_tts_optional("Test audio")
        assert fail_exc.value.status_code == 502
        assert fail_exc.value.code == "VOICE_TTS_ERROR"
        assert tts_secret not in fail_exc.value.message

        def _tts_timeout(url: str, **kwargs):
            raise requests.Timeout(f"Timeout {tts_secret}")

        monkeypatch.setattr(requests, "post", _tts_timeout)
        with pytest.raises(ApiError) as to_exc:
            voice_service.synthesize_tts_optional("Test audio")
        assert to_exc.value.status_code == 504
        assert to_exc.value.code == "VOICE_TTS_TIMEOUT"
        assert tts_secret not in to_exc.value.message


# ---------------------------------------------------------------------------
# MB-20: Web Search Adapter (Tavily & Serper)
# ---------------------------------------------------------------------------


def test_web_search_service_tavily_serper_url_filtering_retry_and_rate_limits(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify web_search_service enforces 503 unconfigured, http/https URL filtering, retries, and 429/502 safety."""
    with app.app_context():
        # Unconfigured -> 503
        with pytest.raises(ApiError) as unconf:
            web_search_service.perform_web_search("Reserve Bank guidelines")
        assert unconf.value.status_code == 503
        assert unconf.value.code == "WEB_SEARCH_UNCONFIGURED"

        # Tavily: URL filtering + title/snippet caps + ConnectionError retry
        tavily_secret = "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"
        app.config["WEB_SEARCH_PROVIDER"] = "tavily"
        app.config["WEB_SEARCH_API_KEY"] = tavily_secret

        tavily_calls = {"n": 0}

        def _tavily_flaky(url: str, **kwargs):
            tavily_calls["n"] += 1
            assert url == "https://api.tavily.com/search"
            assert kwargs["timeout"] == 12
            if tavily_calls["n"] == 1:
                raise requests.ConnectionError(f"Socket reset {tavily_secret}")
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {
                    "results": [
                        {"title": "Bad JS", "url": "javascript:alert(1)", "content": "xss"},
                        {"title": "Bad File", "url": "file:///etc/passwd", "content": "local"},
                        {"title": "Bad Data", "url": "data:text/html,<script>", "content": "data"},
                        {"title": "Bad Userinfo", "url": "https://user:secret@example.com/private", "content": "cred"},
                        {
                            "title": "Valid   Title   " + ("X" * 200),
                            "url": "https://example.com/guide",
                            "content": "Helpful   snippet   " + ("Y" * 400),
                        },
                        {
                            "title": "Duplicate URL",
                            "url": "https://example.com/guide",
                            "content": "Duplicate should be skipped",
                        },
                        {
                            "title": "HTTP Fallback",
                            "url": "http://docs.example.org/info",
                            "content": "Plain http link",
                        },
                    ]
                },
            )

        monkeypatch.setattr(requests, "post", _tavily_flaky)
        tavily_res = web_search_service.perform_web_search("Mockstra   savings   " + ("Q" * 500))
        assert tavily_calls["n"] == 2
        assert len(tavily_res) == 2
        assert [r["url"] for r in tavily_res] == [
            "https://example.com/guide",
            "http://docs.example.org/info",
        ]
        assert len(tavily_res[0]["title"]) <= 160
        assert len(tavily_res[0]["snippet"]) <= 300

        # Serper: URL filtering + 503 retry -> success
        serper_secret = "serper-SecretKeyNeverLeak445566"
        app.config["WEB_SEARCH_PROVIDER"] = "serper"
        app.config["WEB_SEARCH_API_KEY"] = serper_secret
        serper_calls = {"n": 0}

        def _serper_flaky(url: str, **kwargs):
            serper_calls["n"] += 1
            assert url == "https://google.serper.dev/search"
            assert kwargs["headers"]["X-API-KEY"] == serper_secret
            if serper_calls["n"] == 1:
                return SimpleNamespace(status_code=503, raise_for_status=lambda: None)
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {
                    "organic": [
                        {"title": "FTP Skip", "link": "ftp://files.example.com/a", "snippet": "skip"},
                        {"title": "Serper Guide", "link": "https://bank.example.org/faq", "snippet": "FAQ details"},
                    ]
                },
            )

        monkeypatch.setattr(requests, "post", _serper_flaky)
        serper_res = web_search_service.perform_web_search("Mockstra FAQ")
        assert serper_calls["n"] == 2
        assert serper_res == [
            {"title": "Serper Guide", "url": "https://bank.example.org/faq", "snippet": "FAQ details"}
        ]

        # Persistent 429 -> 429 WEB_SEARCH_RATE_LIMITED (key-safe)
        rate_calls = {"n": 0}

        def _serper_429(url: str, **kwargs):
            rate_calls["n"] += 1
            resp = SimpleNamespace(status_code=429, text=f"raw payload {serper_secret}")
            raise requests.HTTPError(f"429 Too Many Requests key={serper_secret}", response=resp)

        monkeypatch.setattr(requests, "post", _serper_429)
        with pytest.raises(ApiError) as rate_exc:
            web_search_service.perform_web_search("rate limited query")
        assert rate_calls["n"] == 2
        assert rate_exc.value.status_code == 429
        assert rate_exc.value.code == "WEB_SEARCH_RATE_LIMITED"
        assert serper_secret not in rate_exc.value.message
        assert "raw payload" not in rate_exc.value.message

        # Persistent 502 / Timeout -> 502 WEB_SEARCH_ERROR (key-safe)
        def _serper_timeout(url: str, **kwargs):
            raise requests.Timeout(f"Read timeout {serper_secret}")

        monkeypatch.setattr(requests, "post", _serper_timeout)
        with pytest.raises(ApiError) as to_exc:
            web_search_service.perform_web_search("timeout query")
        assert to_exc.value.status_code == 502
        assert to_exc.value.code == "WEB_SEARCH_ERROR"
        assert serper_secret not in to_exc.value.message


# ---------------------------------------------------------------------------
# MB-21: Real Neural Embeddings, Vector-Space Safety, Reindexing & Isolation
# ---------------------------------------------------------------------------


def test_dense_embeddings_providers_and_transient_retry(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify openai, gemini, and ollama embedding adapters + transient retry and key safety."""
    with app.app_context():
        # 1. OpenAI with transient 429 retry
        openai_secret = "sk-OpenAiEmbedSecret9988"
        app.config["EMBEDDING_PROVIDER"] = "openai"
        app.config["EMBEDDING_MODEL"] = "text-embedding-3-small"
        app.config["LLM_API_KEY"] = openai_secret
        app.config["LLM_BASE_URL"] = ""
        calls = {"n": 0}

        def _openai_post(url: str, **kwargs):
            calls["n"] += 1
            assert url == "https://api.openai.com/v1/embeddings"
            assert kwargs["headers"]["Authorization"] == f"Bearer {openai_secret}"
            if calls["n"] == 1:
                return SimpleNamespace(status_code=429, raise_for_status=lambda: None)
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {"data": [{"embedding": [0.1, 0.2, 0.9]}]},
            )

        monkeypatch.setattr(requests, "post", _openai_post)
        vec, model_name = rag_service.generate_real_embedding("savings interest rate")
        assert calls["n"] == 2
        assert vec == [0.1, 0.2, 0.9]
        assert model_name == "openai:text-embedding-3-small"

        # 2. Gemini
        gem_secret = "AIzaGeminiEmbedSecret7766"
        app.config["EMBEDDING_PROVIDER"] = "gemini"
        app.config["EMBEDDING_MODEL"] = "text-embedding-004"
        app.config["LLM_API_KEY"] = gem_secret
        monkeypatch.setattr(
            requests,
            "post",
            lambda url, **kwargs: SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {"embedding": {"values": [0.8, 0.6, 0.0]}},
            ),
        )
        g_vec, g_model = rag_service.generate_real_embedding("fixed deposit")
        assert g_vec == [0.8, 0.6, 0.0]
        assert g_model == "gemini:text-embedding-004"

        # 3. Ollama (local /api/embed without API key)
        app.config["EMBEDDING_PROVIDER"] = "ollama"
        app.config["EMBEDDING_MODEL"] = "nomic-embed-text"
        app.config["LLM_API_KEY"] = ""
        monkeypatch.setattr(
            requests,
            "post",
            lambda url, **kwargs: SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {"embeddings": [[0.3, 0.4, 0.5]]},
            ),
        )
        o_vec, o_model = rag_service.generate_real_embedding("wire transfer")
        assert o_vec == [0.3, 0.4, 0.5]
        assert o_model == "ollama:nomic-embed-text"


def test_hybrid_retrieval_vector_space_safety_reindexing_and_tenant_isolation(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify mismatched embedding_model skips _cosine, preserves FTS5, reindexes on switch, and isolates tenants."""
    u1 = register_customer_via_http(app, monkeypatch, email="mb21.u1@example.com", first_name="Neha")
    u2 = register_customer_via_http(app, monkeypatch, email="mb21.u2@example.com", first_name="Rohan")
    c1, h1 = u1["client"], u1["csrfHeaders"]
    c2, h2 = u2["client"], u2["csrfHeaders"]
    cid1 = u1["auth"]["customerId"]
    cid2 = u2["auth"]["customerId"]

    # Step 1: Ingest two documents for customer 1 under OpenAI 3-D mock vectors, plus one for customer 2
    app.config["EMBEDDING_PROVIDER"] = "openai"
    app.config["EMBEDDING_MODEL"] = "text-embedding-3-small"
    app.config["LLM_API_KEY"] = "sk-OpenAiVectorSpace1234"

    def _openai_vec_for_text(url: str, **kwargs):
        txt = str((kwargs.get("json") or {}).get("input") or "").lower()
        if "housing" in txt or "mortgage" in txt:
            vec = [1.0, 0.0, 0.0]
        elif "card" in txt or "pin" in txt:
            vec = [0.0, 1.0, 0.0]
        else:
            vec = [0.0, 0.0, 1.0]
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"data": [{"embedding": vec}]},
        )

    monkeypatch.setattr(requests, "post", _openai_vec_for_text)

    up1 = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={"file": (io.BytesIO(b"Residential housing loan terms and closing schedule."), "housing_guide.txt")},
        content_type="multipart/form-data",
    )
    assert up1.status_code == 201
    doc_housing_id = up1.get_json()["data"]["documentId"]

    up2 = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={"file": (io.BytesIO(b"Debit card PIN lockout and replacement rules."), "card_pin.txt")},
        content_type="multipart/form-data",
    )
    assert up2.status_code == 201
    doc_card_id = up2.get_json()["data"]["documentId"]

    up_u2 = c2.post(
        "/api/ai/upload",
        headers=h2,
        data={"file": (io.BytesIO(b"Rohan confidential mortgage housing appraisal."), "rohan_secret.txt")},
        content_type="multipart/form-data",
    )
    assert up_u2.status_code == 201

    # Pure semantic query (no exact "housing" word in query!) ranks housing_guide.txt #1 via dense cosine
    with app.app_context():
        db = get_db_session()
        sem_hits = rag_service.retrieve_relevant_chunks(db, customer_id=cid1, query="mortgage", top_k=2)
        assert sem_hits and sem_hits[0]["documentId"] == doc_housing_id
        assert all(hit["fileName"] != "rohan_secret.txt" for hit in sem_hits)

    # Step 2: Switch EMBEDDING_PROVIDER to gemini (same 3-D vector length to test model-name guard!)
    app.config["EMBEDDING_PROVIDER"] = "gemini"
    app.config["EMBEDDING_MODEL"] = "text-embedding-004"

    def _gemini_vec_for_text(url: str, **kwargs):
        # Deliberately return a 3-D vector matching old dim so only embedding_model guard prevents bogus cosine!
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"embedding": {"values": [0.0, 1.0, 0.0]}},
        )

    monkeypatch.setattr(requests, "post", _gemini_vec_for_text)

    # Before reindexing: _cosine MUST NOT be called on stale openai chunks, yet FTS5 keyword search still finds "closing"
    cosine_calls: list[tuple[list[float], list[float]]] = []
    orig_cosine = rag_service._cosine

    def _spy_cosine(a: list[float], b: list[float]) -> float:
        cosine_calls.append((a, b))
        return orig_cosine(a, b)

    monkeypatch.setattr(rag_service, "_cosine", _spy_cosine)

    with app.app_context():
        db = get_db_session()
        stale_hits = rag_service.retrieve_relevant_chunks(db, customer_id=cid1, query="closing", top_k=5)
        assert cosine_calls == []
        assert any(h_item["documentId"] == doc_housing_id for h_item in stale_hits)
        assert all(h_item["fileName"] != "rohan_secret.txt" for h_item in stale_hits)

    # Step 3: Verify sync status detects stale chunks, enqueue + process reindexes automatically, and _cosine resumes
    sync_status_before = c1.get("/api/ai/rag/sync-status").get_json()["data"]
    assert sync_status_before["targetEmbeddingModel"] == "gemini:text-embedding-004"
    assert sync_status_before["staleChunks"] == 2
    assert sync_status_before["needsReindex"] is True
    assert all("rohan_secret.txt" not in j["sourceKey"] for j in sync_status_before["jobs"])

    sync_run = c1.post("/api/ai/rag/sync", headers=h1)
    assert sync_run.status_code == 200
    sync_payload = sync_run.get_json()["data"]
    assert sync_payload["requeuedStale"] >= 2
    assert sync_payload["completed"] >= 2

    sync_status_after = c1.get("/api/ai/rag/sync-status").get_json()["data"]
    assert sync_status_after["staleChunks"] == 0
    assert sync_status_after["needsReindex"] is False

    # Customer 2 still has stale chunks until Customer 2 syncs (tenant-scoped reindexing)
    u2_status = c2.get("/api/ai/rag/sync-status").get_json()["data"]
    assert u2_status["staleChunks"] == 1
    assert u2_status["needsReindex"] is True

    # Now Customer 1 chunks match gemini:text-embedding-004 -> _cosine runs again!
    with app.app_context():
        db = get_db_session()
        cosine_calls.clear()
        fresh_hits = rag_service.retrieve_relevant_chunks(db, customer_id=cid1, query="lockout", top_k=2)
        assert len(cosine_calls) >= 2
        assert any(h_item["documentId"] == doc_card_id for h_item in fresh_hits)
        assert all(h_item["fileName"] != "rohan_secret.txt" for h_item in fresh_hits)
        # Ensure customer 2 retrieval stays strictly isolated
        u2_hits = rag_service.retrieve_relevant_chunks(db, customer_id=cid2, query="housing", top_k=5)
        assert all(h_item["documentId"] not in {doc_housing_id, doc_card_id} for h_item in u2_hits)


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_TAVILY_TEST") != "1",
    reason="Opt-in live external Tavily + Gemini integration test (set RUN_LIVE_TAVILY_TEST=1).",
)
def test_live_tavily_web_search_and_ai_chat_isolated_db(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Live Tavily web search + end-to-end /api/ai/chat against isolated tmp_path SQLite DBs."""
    env_cfg = build_config(
        {
            "TESTING": True,
            "FLASK_ENV": "testing",
            "SECRET_KEY": "live-test-ephemeral-secret-key-only",
            "OWNER_ENCRYPTION_KEY": "live-test-ephemeral-owner-key-only",
            "SQLITE_CUSTOMER_DB_PATH": str(tmp_path / "live_cust.db"),
            "SQLITE_ADMIN_DB_PATH": str(tmp_path / "live_admin.db"),
        }
    )
    web_prov = str(env_cfg.get("WEB_SEARCH_PROVIDER") or "")
    web_key = str(env_cfg.get("WEB_SEARCH_API_KEY") or "")
    llm_prov = str(env_cfg.get("LLM_PROVIDER") or "")
    llm_key = str(env_cfg.get("LLM_API_KEY") or "")
    assert web_prov == "tavily"
    assert len(web_key) > 10
    assert llm_prov and len(llm_key) > 10

    live_app = create_app(
        {
            "TESTING": True,
            "FLASK_ENV": "testing",
            "SECRET_KEY": "live-test-ephemeral-secret-key-only",
            "OWNER_ENCRYPTION_KEY": "live-test-ephemeral-owner-key-only",
            "SQLITE_CUSTOMER_DB_PATH": str(tmp_path / "live_cust.db"),
            "SQLITE_ADMIN_DB_PATH": str(tmp_path / "live_admin.db"),
            **(
                {"LLM_MODEL": "gemini-3.1-flash-lite-preview"}
                if llm_prov == "gemini"
                else {}
            ),
        }
    )
    try:
        with live_app.app_context():
            q1 = web_search_service.perform_web_search("Reserve Bank of India repo rate", max_results=3)
            q2 = web_search_service.perform_web_search("Python 3.13 release notes", max_results=2)
            for results in (q1, q2):
                assert len(results) >= 1
                for item in results:
                    assert item["url"].startswith(("https://", "http://"))
                    assert item["title"]
                    assert isinstance(item["snippet"], str)
                    assert web_key not in str(item)

        u = register_customer_via_http(live_app, monkeypatch, email="live.web@example.com")
        c, h = u["client"], u["csrfHeaders"]
        st = c.get("/api/ai/status").get_json()["data"]
        assert st["webSearchConfigured"] is True
        assert st["llmConfigured"] is True

        chat_resp = c.post(
            "/api/ai/chat",
            headers=h,
            json={
                "message": "What is the official Python programming language website?",
                "useWebSearch": True,
                "requestAudioResponse": False,
            },
        )
        assert chat_resp.status_code == 200
        body = chat_resp.get_json()["data"]
        refs = body["assistantMessage"]["sourceReferences"]
        web_refs = [r for r in refs if r["sourceType"] == "web_search"]
        assert len(web_refs) >= 1
        assert all(r["url"].startswith(("https://", "http://")) for r in web_refs)
        serialized = str(body)
        assert web_key not in serialized
        assert llm_key not in serialized
    finally:
        live_app.extensions["db_engine"].dispose()
        live_app.extensions["admin_db_engine"].dispose()


def test_ai_status_multi_provider_ocr_and_voice_ssrf_guards(
    app, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Verify /api/ai/status reports auto/paddleocr OCR and multi-provider STT/TTS with SSRF protection."""
    u = register_customer_via_http(app, monkeypatch, email="multi.status@example.com")
    c = u["client"]

    fake_py = tmp_path / "ocr_python.exe"
    fake_worker = tmp_path / "ocr_worker.py"
    fake_py.write_bytes(b"py")
    fake_worker.write_text("# stub", encoding="utf-8")

    monkeypatch.setattr(rag_service, "_resolve_tesseract_binary", lambda: None)
    monkeypatch.setattr(rag_service, "_resolve_paddleocr_worker", lambda: (str(fake_py), str(fake_worker)))

    app.config["OCR_PROVIDER"] = "auto"
    st_auto = c.get("/api/ai/status").get_json()["data"]
    assert st_auto["ocrAvailable"] is True
    assert st_auto["ocrEngine"] == "paddleocr"

    app.config["OCR_PROVIDER"] = "disabled"
    st_dis = c.get("/api/ai/status").get_json()["data"]
    assert st_dis["ocrAvailable"] is False
    assert st_dis["ocrEngine"] == "unavailable"

    app.config["LLM_PROVIDER"] = "gemini"
    app.config["LLM_API_KEY"] = "AIzaMockGeminiMultiKey123456"
    app.config["VOICE_STT_PROVIDER"] = "gemini"
    app.config["VOICE_TTS_PROVIDER"] = "gemini"
    st_gem = c.get("/api/ai/status").get_json()["data"]
    assert st_gem["sttConfigured"] is True
    assert st_gem["ttsConfigured"] is True

    # Non-loopback IndicConformer URL must be blocked fail-closed (SSRF guard)
    app.config["VOICE_STT_PROVIDER"] = "indicconformer"
    app.config["VOICE_INDICCONFORMER_URL"] = "https://remote.untrusted.example:8765"
    assert c.get("/api/ai/status").get_json()["data"]["sttConfigured"] is False

    app.config["VOICE_INDICCONFORMER_URL"] = "http://127.0.0.1:8765"
    assert c.get("/api/ai/status").get_json()["data"]["sttConfigured"] is True

    wav_wrapped = voice_service._pcm_l16_to_wav(b"\x00\x01\x02\x03", "audio/L16;rate=24000;channels=1")
    assert wav_wrapped[:4] == b"RIFF" and wav_wrapped[8:12] == b"WAVE"


def test_config_keys_for_voice_dirs_and_separate_embedding_api_key(
    app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify VOICE_WHISPER_CACHE_DIR, VOICE_PIPER_DIR, and standalone EMBEDDING_API_KEY are honored."""
    import requests as _req

    u = register_customer_via_http(app, monkeypatch, email="cfg.keys@example.com")
    c = u["client"]

    custom_whisper = tmp_path / "whisper_custom"
    custom_piper = tmp_path / "piper_custom"
    assert voice_service._resolve_whisper_root({"VOICE_WHISPER_CACHE_DIR": str(custom_whisper)}) == custom_whisper
    assert voice_service._resolve_piper_voices_dir({"VOICE_PIPER_DIR": str(custom_piper)}) == custom_piper

    app.config["LLM_PROVIDER"] = "unconfigured"
    app.config["LLM_API_KEY"] = ""
    app.config["EMBEDDING_PROVIDER"] = "gemini"
    app.config["EMBEDDING_MODEL"] = "gemini-embedding-001"
    app.config["EMBEDDING_API_KEY"] = "AIzaMockSeparateEmbedKey12345"

    st = c.get("/api/ai/status").get_json()["data"]
    assert st["embeddingConfigured"] is True
    assert st["embeddingMode"] == "semantic_remote"

    captured_headers: list[dict[str, str]] = []

    class _FakeResp:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"embedding": {"values": [0.1, 0.2, 0.3]}}

    def _mock_post(url, headers=None, json=None, timeout=10):
        captured_headers.append(dict(headers or {}))
        return _FakeResp()

    monkeypatch.setattr(_req, "post", _mock_post)
    with app.app_context():
        vec, model_id = rag_service.generate_real_embedding("Mockstra test chunk")
    assert vec == [0.1, 0.2, 0.3]
    assert model_id == "gemini:gemini-embedding-001"
    assert captured_headers[-1]["x-goog-api-key"] == "AIzaMockSeparateEmbedKey12345"

