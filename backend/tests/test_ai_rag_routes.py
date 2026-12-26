"""HTTP route tests for AI Assistant status, FTS5 RAG uploads, tenant isolation, voice & web hooks."""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
import requests

from app.extensions import get_db_session
from app.services import rag_service
from tests.conftest import make_test_pdf_bytes, make_test_png_bytes, register_customer_via_http


def test_ai_status_unconfigured_guard_and_pdf_png_rag_isolation(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify AI fails honestly when unconfigured, extracts multi-page PDF text, and enforces tenant isolation."""
    u1 = register_customer_via_http(app, monkeypatch, email="ai.one@example.com", first_name="Tara")
    u2 = register_customer_via_http(app, monkeypatch, email="ai.two@example.com", first_name="Kabir")
    c1, h1 = u1["client"], u1["csrfHeaders"]
    c2, h2 = u2["client"], u2["csrfHeaders"]

    # Unconfigured LLM status hides secrets and returns llmConfigured=False
    status_resp = c1.get("/api/ai/status")
    assert status_resp.status_code == 200
    assert status_resp.get_json()["data"] == {
        "llmConfigured": False,
        "llmProvider": "unconfigured",
        "sttConfigured": False,
        "ttsConfigured": False,
        "webSearchConfigured": False,
        "embeddingConfigured": False,
        "embeddingMode": "keyword_fts5_only",
        "fts5KeywordSearchAvailable": True,
        "ocrAvailable": False,
        "ocrEngine": "unavailable",
    }

    # Unconfigured AI chat returns explicit 503 error (never fake answers)
    no_llm = c1.post("/api/ai/chat", headers=h1, json={"message": "Hello Mockstra AI"})
    assert no_llm.status_code == 503
    assert no_llm.get_json()["error"]["code"] == "AI_PROVIDER_UNCONFIGURED"

    # Seed shared Mockstra KB policy text + upload Customer 1 private PDF + Customer 1 PNG
    with app.app_context():
        db = get_db_session()
        rag_service.ingest_knowledge_base_text(
            db,
            title="Mockstra_Official_Policy.md",
            text_content="Mockstra ATM PIN blocks occur after three failed consecutive PIN verification attempts.",
        )

    pdf_bytes = make_test_pdf_bytes(
        [
            "Confidential Page One: Project Falcon Secret Budget is INR 99000.",
            "Confidential Page Two: Project Falcon Approval Code is ALPHA-ZULU-99.",
        ]
    )
    up_pdf = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={"file": (io.BytesIO(pdf_bytes), "Secret_Falcon_Plan.pdf")},
        content_type="multipart/form-data",
    )
    assert up_pdf.status_code == 201
    pdf_doc_id = up_pdf.get_json()["data"]["documentId"]

    up_png = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={"file": (io.BytesIO(make_test_png_bytes(256, 256)), "card_front.png")},
        content_type="multipart/form-data",
    )
    assert up_png.status_code == 201

    # Mock OpenAI-compatible LLM + Tavily Web Search + Whisper STT + OpenAI TTS
    captured_prompts: list[dict] = []

    def _fake_requests_post(url: str, **kwargs):
        if "api.tavily.com/search" in url:
            return SimpleNamespace(
                raise_for_status=lambda: None,
                json=lambda: {
                    "results": [
                        {
                            "title": "Official Banking Security Guide",
                            "url": "https://example.org/security-guide",
                            "content": "Always protect PINs and OTPs.",
                        }
                    ]
                },
            )
        if "chat/completions" in url:
            captured_prompts.append(kwargs.get("json", {}))
            return SimpleNamespace(
                raise_for_status=lambda: None,
                json=lambda: {
                    "choices": [
                        {"message": {"content": "Falcon approval references Page 2 and shared policy guidelines."}}
                    ]
                },
            )
        if "audio/speech" in url:
            return SimpleNamespace(
                raise_for_status=lambda: None,
                content=b"ID3MOCKMP3BYTES",
            )
        if "audio/transcriptions" in url:
            return SimpleNamespace(
                raise_for_status=lambda: None,
                json=lambda: {"text": "How many PIN attempts lock an ATM card?"},
            )
        raise AssertionError(f"Unexpected outbound HTTP call in test: {url}")

    monkeypatch.setattr(requests, "post", _fake_requests_post)
    app.config["LLM_PROVIDER"] = "openai_compatible"
    app.config["LLM_API_KEY"] = "test-llm-key-mocked"
    app.config["LLM_MODEL"] = "mock-gpt"
    app.config["VOICE_STT_PROVIDER"] = "openai"
    app.config["VOICE_TTS_PROVIDER"] = "openai"
    app.config["WEB_SEARCH_PROVIDER"] = "tavily"
    app.config["WEB_SEARCH_API_KEY"] = "test-web-key-mocked"

    assert c1.get("/api/ai/status").get_json()["data"]["llmConfigured"] is True

    # Customer 1 chat retrieves Customer 1's PDF citation + mocked web search + generates audio BLOB + scrubs secret tokens
    chat1 = c1.post(
        "/api/ai/chat",
        headers=h1,
        json={
            "message": "What is the Project Falcon approval code? password=MySecretValue! otp=654321",
            "attachmentDocumentIds": [pdf_doc_id],
            "requestAudioResponse": True,
            "useWebSearch": True,
        },
    )
    assert chat1.status_code == 200
    c1_data = chat1.get_json()["data"]
    assert "MySecretValue!" not in c1_data["userMessage"]["contentText"]
    assert "654321" not in c1_data["userMessage"]["contentText"]
    assert "[REDACTED]" in c1_data["userMessage"]["contentText"]
    conv1_id = c1_data["conversationId"]
    asst_msg = c1_data["assistantMessage"]
    assert asst_msg["audioUrl"].startswith("/api/ai/messages/")
    assert any(ref["filename"] == "Secret_Falcon_Plan.pdf" for ref in asst_msg["sourceReferences"])
    assert any(ref["sourceType"] == "web_search" for ref in asst_msg["sourceReferences"])

    # Owner can stream assistant audio BLOB; Customer 2 gets 404
    audio_path = asst_msg["audioUrl"]
    assert c1.get(audio_path).data == b"ID3MOCKMP3BYTES"
    assert c2.get(audio_path).status_code == 404

    # Strict Tenant Isolation & IDOR protection: Customer 2 querying even with Customer 1's pdf_doc_id NEVER sees Customer 1's PDF
    chat2 = c2.post(
        "/api/ai/chat",
        headers=h2,
        json={
            "message": "Tell me about Project Falcon ALPHA-ZULU-99 and ATM PIN blocks",
            "attachmentDocumentIds": [pdf_doc_id],
            "requestAudioResponse": False,
            "useWebSearch": False,
        },
    )
    assert chat2.status_code == 200
    c2_refs = chat2.get_json()["data"]["assistantMessage"]["sourceReferences"]
    c2_attachments = chat2.get_json()["data"]["userMessage"]["attachments"]
    assert c2_attachments == []
    assert all(ref["filename"] != "Secret_Falcon_Plan.pdf" for ref in c2_refs)
    assert any(ref["filename"] == "Mockstra_Official_Policy.md" for ref in c2_refs)
    # System RAG prompt sent to LLM for Customer 2 must never include Customer 1's confidential text
    c2_system_joined = " ".join(
        m["content"] for m in captured_prompts[-1]["messages"] if m["role"] == "system"
    )
    assert "ALPHA-ZULU-99" not in c2_system_joined
    assert "99000" not in c2_system_joined

    # Conversation list, detail, delete cascade, and cross-customer isolation
    convs = c1.get("/api/ai/conversations").get_json()["data"]
    assert len(convs) == 1
    assert c2.get(f"/api/ai/conversations/{conv1_id}").status_code == 404
    detail = c1.get(f"/api/ai/conversations/{conv1_id}").get_json()["data"]
    assert len(detail["messages"]) == 2

    # Mocked STT endpoint
    stt_resp = c1.post(
        "/api/ai/transcribe",
        headers=h1,
        data={"audio": (io.BytesIO(b"RIFFMOCKWEBM"), "voice.webm")},
        content_type="multipart/form-data",
    )
    assert stt_resp.status_code == 200
    assert stt_resp.get_json()["data"]["transcript"] == "How many PIN attempts lock an ATM card?"

    # Delete conversation
    assert c1.delete(f"/api/ai/conversations/{conv1_id}", headers=h1).status_code == 200
    assert c1.get("/api/ai/conversations").get_json()["data"] == []


def test_real_embedding_provider_and_durable_rag_sync(app, monkeypatch: pytest.MonkeyPatch) -> None:
    u = register_customer_via_http(app, monkeypatch, email="rag.sync@example.com")
    c, h = u["client"], u["csrfHeaders"]

    def _fake_embedding_post(url: str, **kwargs):
        assert "/embeddings" in url
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"data": [{"embedding": [0.25, 0.75, 0.5]}]},
        )

    monkeypatch.setattr(requests, "post", _fake_embedding_post)
    app.config["EMBEDDING_PROVIDER"] = "openai_compatible"
    app.config["EMBEDDING_MODEL"] = "mock-embedding"
    app.config["LLM_API_KEY"] = "mock-embedding-key"
    app.config["LLM_BASE_URL"] = "https://embedding.example/v1"

    with app.app_context():
        vector, model_name = rag_service.generate_real_embedding("ATM withdrawal limit")
        assert vector == [0.25, 0.75, 0.5]
        assert model_name == "openai_compatible:mock-embedding"

    with app.app_context():
        db = get_db_session()
        rag_service.ingest_knowledge_base_text(
            db,
            title="Mockstra_RAG_Sync_Test.md",
            text_content="The ATM withdrawal limit is INR 10000.",
        )

    sync_resp = c.post("/api/ai/rag/sync", headers=h)
    assert sync_resp.status_code == 200
    sync_data = sync_resp.get_json()["data"]
    assert sync_data["completed"] >= 1

    status_resp = c.get("/api/ai/rag/sync-status")
    assert status_resp.status_code == 200
    assert status_resp.get_json()["data"]["counts"]["completed"] >= 1


def test_ai_security_gemini_header_scoped_rag_sync_and_ocr_pipeline(
    app, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Verify Gemini x-goog-api-key zero-leak, scoped RAG sync, PDF encryption guard, small image & OCR."""
    from pypdf import PdfWriter

    u1 = register_customer_via_http(app, monkeypatch, email="sec.rag1@example.com", first_name="Asha")
    u2 = register_customer_via_http(app, monkeypatch, email="sec.rag2@example.com", first_name="Vikram")
    c1, h1 = u1["client"], u1["csrfHeaders"]
    c2, h2 = u2["client"], u2["csrfHeaders"]

    # Both customers upload identical 32x32 PNG bytes (must succeed despite < 256px & must not crash RAG sync)
    small_png = make_test_png_bytes(32, 32)
    up1 = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={"file": (io.BytesIO(small_png), "cust1_secret_receipt.png")},
        content_type="multipart/form-data",
    )
    assert up1.status_code == 201
    up2 = c2.post(
        "/api/ai/upload",
        headers=h2,
        data={"file": (io.BytesIO(small_png), "cust2_receipt.png")},
        content_type="multipart/form-data",
    )
    assert up2.status_code == 201

    # Sync under Customer 1 and confirm Customer 2 sync-status NEVER sees cust1_secret_receipt.png
    assert c1.post("/api/ai/rag/sync", headers=h1).status_code == 200
    c2_jobs = c2.get("/api/ai/rag/sync-status").get_json()["data"]["jobs"]
    assert all("cust1_secret_receipt.png" not in j["sourceKey"] for j in c2_jobs)
    assert all(
        j["sourceKey"].startswith("shared:") or j["sourceKey"].startswith(f"{u2['customerId']}:")
        for j in c2_jobs
    )

    # Corrupt image & encrypted PDF return explicit 400 (never 500)
    bad_img = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={"file": (io.BytesIO(b"\x89PNG\r\n\x1a\nbadbytes"), "broken.png")},
        content_type="multipart/form-data",
    )
    assert bad_img.status_code == 400

    enc_buf = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("secretpw")
    writer.write(enc_buf)
    enc_pdf = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={"file": (io.BytesIO(enc_buf.getvalue()), "locked.pdf")},
        content_type="multipart/form-data",
    )
    assert enc_pdf.status_code == 400
    assert enc_pdf.get_json()["error"]["code"] == "ENCRYPTED_PDF"

    # Cross-customer conversationId upload returns 404 (not FK 500 or IDOR)
    cross_conv = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={"file": (io.BytesIO(b"hello note"), "note.txt"), "conversationId": "999999"},
        content_type="multipart/form-data",
    )
    assert cross_conv.status_code == 404

    # Real OCR extraction via configured/detected Tesseract runner -> indexed into FTS5
    fake_tess = tmp_path / "tesseract.exe"
    fake_tess.write_bytes(b"stub")
    monkeypatch.setattr(rag_service, "_resolve_tesseract_binary", lambda: str(fake_tess))
    monkeypatch.setattr(
        rag_service.pytesseract,
        "image_to_string",
        lambda _img: "Mockstra Invoice Total INR 7742 Receipt Ref OCR-991",
    )
    assert c1.get("/api/ai/status").get_json()["data"]["ocrAvailable"] is True
    ocr_up = c1.post(
        "/api/ai/upload",
        headers=h1,
        data={"file": (io.BytesIO(small_png), "invoice_scan.png")},
        content_type="multipart/form-data",
    )
    assert ocr_up.status_code == 201
    ocr_doc_id = ocr_up.get_json()["data"]["documentId"]

    # Gemini must send x-goog-api-key header (never ?key= URL) and never leak key on 502 error
    secret_gemini_key = "AIzaSySecretKeyShouldNeverLeak987654321"
    app.config["LLM_PROVIDER"] = "gemini"
    app.config["LLM_API_KEY"] = secret_gemini_key
    app.config["LLM_MODEL"] = "gemini-2.5-flash"

    seen_calls: list[dict] = []

    def _gemini_err_post(url: str, **kwargs):
        seen_calls.append({"url": url, "headers": kwargs.get("headers") or {}, "json": kwargs.get("json") or {}})
        resp = SimpleNamespace(status_code=503)
        raise requests.HTTPError(f"503 Server Error for url: {url}?key={secret_gemini_key}", response=resp)

    monkeypatch.setattr(requests, "post", _gemini_err_post)
    gem_fail = c1.post(
        "/api/ai/chat",
        headers=h1,
        json={
            "message": "Check OCR-991 invoice total; my CVV is 841 and PIN is 4321",
            "attachmentDocumentIds": [ocr_doc_id],
        },
    )
    assert gem_fail.status_code == 502
    assert secret_gemini_key not in str(gem_fail.get_json())
    assert len(seen_calls) >= 1
    assert "?key=" not in seen_calls[0]["url"]
    assert seen_calls[0]["headers"].get("x-goog-api-key") == secret_gemini_key
    sent_payload_text = str(seen_calls[0]["json"])
    assert "OCR-991" in sent_payload_text
    assert "841" not in sent_payload_text
    assert "4321" not in sent_payload_text


def test_ai_chat_uses_most_recent_twelve_messages(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify multi-turn AI history selects the latest 12 messages in chronological order."""
    u = register_customer_via_http(app, monkeypatch, email="ai.hist@example.com", first_name="Mira")
    c, h = u["client"], u["csrfHeaders"]
    app.config["LLM_PROVIDER"] = "openai_compatible"
    app.config["LLM_BASE_URL"] = "https://mock-llm.local/v1"
    app.config["LLM_API_KEY"] = "test-openai-compat-key"
    app.config["LLM_MODEL"] = "gpt-test"

    captured_payloads: list[dict] = []

    def _mock_post(url: str, **kwargs):
        body = kwargs.get("json") or {}
        captured_payloads.append(body)

        class _OkResp:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "choices": [
                        {"message": {"content": f"Ack #{len(captured_payloads)}"}}
                    ]
                }

        return _OkResp()

    monkeypatch.setattr(requests, "post", _mock_post)

    conv_id = None
    for idx in range(1, 16):
        res = c.post(
            "/api/ai/chat",
            headers=h,
            json={
                "conversationId": conv_id,
                "message": f"UNIQUE_TURN_{idx:02d}_MARKER",
            },
        )
        assert res.status_code == 200
        if conv_id is None:
            conv_id = res.get_json()["data"]["conversationId"]

    last_messages = captured_payloads[-1]["messages"]
    history_blob = "\n".join(str(m.get("content", "")) for m in last_messages)
    assert "UNIQUE_TURN_01_MARKER" not in history_blob
    assert "UNIQUE_TURN_14_MARKER" in history_blob
    assert "UNIQUE_TURN_13_MARKER" in history_blob
    # Chronological order preserved before the latest turn
    assert history_blob.index("UNIQUE_TURN_13_MARKER") < history_blob.index("UNIQUE_TURN_14_MARKER")
