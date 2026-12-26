"""Mocked Integration & Isolated DB tests for MB-15 (Real LLM Integration) & MB-16 (Grounded RAG Answers).

IMPORTANT SCOPE NOTE:
All tests in this module are explicitly **Mocked Integration / Isolated DB** tests using
temporary per-test SQLite databases (``tmp_path`` via ``conftest.py`` fixtures) and ``monkeypatch``
HTTP mocks on ``requests.post``. They NEVER call live external LLM APIs or touch live DB1/DB2.
"""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
import requests

from app.extensions import get_db_session
from app.schemas.ai_schema import AiChatPayload
from app.services import llm_service, rag_service
from app.utils.errors import ApiError
from tests.conftest import make_test_pdf_bytes, register_customer_via_http


def test_llm_unconfigured_and_provider_guardrails_isolated(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mocked Integration: Verify unconfigured (503), missing credentials (503), and unsupported provider (501)."""
    u = register_customer_via_http(app, monkeypatch, email="mb15.guard@example.com", first_name="Neha")
    c, h = u["client"], u["csrfHeaders"]

    # Default unconfigured provider -> honest 503 AI_PROVIDER_UNCONFIGURED
    res_unconf = c.post("/api/ai/chat", headers=h, json={"message": "Summarize my account"})
    assert res_unconf.status_code == 503
    assert res_unconf.get_json()["error"]["code"] == "AI_PROVIDER_UNCONFIGURED"

    # Configured provider without API key -> 503 AI_CREDENTIALS_MISSING
    app.config["LLM_PROVIDER"] = "openai"
    app.config["LLM_API_KEY"] = ""
    res_missing_key = c.post("/api/ai/chat", headers=h, json={"message": "Summarize my account"})
    assert res_missing_key.status_code == 503
    assert res_missing_key.get_json()["error"]["code"] == "AI_CREDENTIALS_MISSING"

    # Unsupported provider -> 501 AI_PROVIDER_UNSUPPORTED
    app.config["LLM_PROVIDER"] = "nonexistent_vendor"
    app.config["LLM_API_KEY"] = "dummy"
    res_unsupported = c.post("/api/ai/chat", headers=h, json={"message": "Summarize my account"})
    assert res_unsupported.status_code == 501
    assert res_unsupported.get_json()["error"]["code"] == "AI_PROVIDER_UNSUPPORTED"


@pytest.mark.parametrize(
    ("provider", "model", "base_url", "expected_url_fragment", "expected_model"),
    [
        ("openai", "", "", "https://api.openai.com/v1/chat/completions", "gpt-4o-mini"),
        (
            "openai_compatible",
            "custom-gpt",
            "https://compat.mock.local/v1",
            "https://compat.mock.local/v1/chat/completions",
            "custom-gpt",
        ),
        ("groq", "", "", "https://api.groq.com/openai/v1/chat/completions", "llama-3.3-70b-versatile"),
        ("perplexity", "", "", "https://api.perplexity.ai/chat/completions", "sonar"),
        (
            "microsoft",
            "gpt-4o-azure",
            "https://bank.openai.azure.com/openai/deployments/dep1/chat/completions?api-version=2024-02-01",
            "https://bank.openai.azure.com/openai/deployments/dep1/chat/completions?api-version=2024-02-01",
            "gpt-4o-azure",
        ),
        ("anthropic", "", "", "https://api.anthropic.com/v1/messages", "claude-3-5-sonnet-latest"),
        (
            "gemini",
            "",
            "",
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite-preview:generateContent",
            "gemini-3.1-flash-lite-preview",
        ),
        ("ollama", "", "", "http://127.0.0.1:11434/api/chat", "llama3.2"),
        ("ollama", "qwen2.5", "http://127.0.0.1:11434/api/chat", "http://127.0.0.1:11434/api/chat", "qwen2.5"),
    ],
)
def test_all_llm_provider_adapters_mocked_integration(
    app,
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    model: str,
    base_url: str,
    expected_url_fragment: str,
    expected_model: str,
) -> None:
    """Mocked Integration: Verify request format, headers, endpoint normalization, and parsing across all adapters."""
    u = register_customer_via_http(app, monkeypatch, email=f"adapter.{provider}@example.com")
    c, h = u["client"], u["csrfHeaders"]

    captured: list[dict] = []
    secret_key = "AIzaMockSecretKeyValue1234567890" if provider == "gemini" else f"sk-mock-{provider}-1234567890abcdef"

    def _fake_post(url: str, **kwargs):
        captured.append({"url": url, "headers": kwargs.get("headers") or {}, "json": kwargs.get("json") or {}})
        if provider == "anthropic":
            body = {"content": [{"type": "text", "text": "Anthropic grounded response."}]}
        elif provider == "gemini":
            body = {"candidates": [{"content": {"parts": [{"text": "Gemini grounded response."}]}}]}
        elif provider == "ollama":
            body = {"message": {"role": "assistant", "content": "Ollama local grounded response."}}
        else:
            body = {"choices": [{"message": {"content": f"{provider} grounded response."}}]}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(requests, "post", _fake_post)
    app.config["LLM_PROVIDER"] = provider
    app.config["LLM_API_KEY"] = "" if provider == "ollama" else secret_key
    app.config["LLM_MODEL"] = model
    app.config["LLM_BASE_URL"] = base_url

    resp = c.post("/api/ai/chat", headers=h, json={"message": "What is my account status?"})
    assert resp.status_code == 200, resp.get_json()
    data = resp.get_json()["data"]
    asst = data["assistantMessage"]
    assert asst["modelProvider"] == provider
    assert asst["modelName"] == expected_model
    assert "grounded response." in asst["contentText"]

    assert len(captured) == 1
    call = captured[0]
    assert call["url"] == expected_url_fragment
    if provider == "anthropic":
        assert call["headers"]["x-api-key"] == secret_key
        assert call["headers"]["anthropic-version"] == "2023-06-01"
        assert "Mockstra AI Assistant" in call["json"]["system"]
        assert call["json"]["messages"][-1]["role"] == "user"
    elif provider == "gemini":
        assert "?key=" not in call["url"]
        assert call["headers"]["x-goog-api-key"] == secret_key
        assert "systemInstruction" in call["json"]
        assert call["json"]["contents"][-1]["role"] == "user"
    elif provider == "ollama":
        assert call["json"]["stream"] is False
        assert call["json"]["model"] == expected_model
    elif provider == "microsoft":
        assert call["headers"]["api-key"] == secret_key
        assert call["headers"]["Authorization"] == f"Bearer {secret_key}"
    else:
        assert call["headers"]["Authorization"] == f"Bearer {secret_key}"
        assert call["json"]["model"] == expected_model


def test_llm_retry_timeout_and_sanitized_failures_mocked(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mocked Integration: Verify 429/503/ConnectionError transient retry recovery, 504 timeout, and key-safe 502 errors."""
    u = register_customer_via_http(app, monkeypatch, email="mb15.retry@example.com")
    c, h = u["client"], u["csrfHeaders"]

    secret_api_key = "sk-SuperSecretKeyNeverExpose9988776655"
    app.config["LLM_PROVIDER"] = "openai"
    app.config["LLM_API_KEY"] = secret_api_key
    app.config["LLM_MODEL"] = "gpt-4o-mini"

    # 1. Transient HTTP 429 status on attempt 1 -> succeeds on attempt 2
    attempts_429 = {"n": 0}

    def _post_429_then_ok(url: str, **kwargs):
        attempts_429["n"] += 1
        if attempts_429["n"] == 1:
            return SimpleNamespace(status_code=429, raise_for_status=lambda: None, json=lambda: {})
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"choices": [{"message": {"content": "Recovered after 429."}}]},
        )

    monkeypatch.setattr(requests, "post", _post_429_then_ok)
    r_429 = c.post("/api/ai/chat", headers=h, json={"message": "Retry 429 test"})
    assert r_429.status_code == 200
    assert attempts_429["n"] == 2
    assert r_429.get_json()["data"]["assistantMessage"]["contentText"] == "Recovered after 429."

    # 2. Transient HTTPError 429 raised by raise_for_status -> recovers on attempt 2
    attempts_http_429 = {"n": 0}

    def _post_http_err_429(url: str, **kwargs):
        attempts_http_429["n"] += 1
        if attempts_http_429["n"] == 1:
            resp = SimpleNamespace(status_code=429)
            raise requests.HTTPError(f"429 Too Many Requests key={secret_api_key}", response=resp)
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"choices": [{"message": {"content": "Recovered after HTTPError 429."}}]},
        )

    monkeypatch.setattr(requests, "post", _post_http_err_429)
    r_http_429 = c.post("/api/ai/chat", headers=h, json={"message": "Retry HTTPError 429"})
    assert r_http_429.status_code == 200
    assert attempts_http_429["n"] == 2

    # 3. Transient 503 followed by 200 on Groq adapter
    app.config["LLM_PROVIDER"] = "groq"
    attempts_503 = {"n": 0}

    def _post_503_then_ok(url: str, **kwargs):
        attempts_503["n"] += 1
        if attempts_503["n"] == 1:
            return SimpleNamespace(status_code=503, raise_for_status=lambda: None, json=lambda: {})
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"choices": [{"message": {"content": "Groq recovered after 503."}}]},
        )

    monkeypatch.setattr(requests, "post", _post_503_then_ok)
    r_503 = c.post("/api/ai/chat", headers=h, json={"message": "Retry 503 test"})
    assert r_503.status_code == 200
    assert attempts_503["n"] == 2

    # 4. Transient ConnectionError -> recovers on attempt 2
    attempts_conn = {"n": 0}

    def _post_conn_then_ok(url: str, **kwargs):
        attempts_conn["n"] += 1
        if attempts_conn["n"] == 1:
            raise requests.ConnectionError(f"Transient reset to {url}")
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"choices": [{"message": {"content": "Recovered after ConnectionError."}}]},
        )

    monkeypatch.setattr(requests, "post", _post_conn_then_ok)
    r_conn = c.post("/api/ai/chat", headers=h, json={"message": "Retry connection error"})
    assert r_conn.status_code == 200
    assert attempts_conn["n"] == 2

    # 5. Persistent Timeout across both attempts -> 504 AI_UPSTREAM_TIMEOUT without leaking key
    timeout_calls = {"n": 0}

    def _post_timeout(url: str, **kwargs):
        timeout_calls["n"] += 1
        raise requests.Timeout(f"Timed out calling {url}?key={secret_api_key}")

    monkeypatch.setattr(requests, "post", _post_timeout)
    r_to = c.post("/api/ai/chat", headers=h, json={"message": "Trigger timeout"})
    assert r_to.status_code == 504
    err_to = r_to.get_json()["error"]
    assert err_to["code"] == "AI_UPSTREAM_TIMEOUT"
    assert timeout_calls["n"] == 2
    assert secret_api_key not in str(r_to.get_json())

    # 6. Permanent provider failure (502/503) -> 502 AI_UPSTREAM_ERROR without leaking API key or URL params
    fail_calls = {"n": 0}

    def _post_perm_fail(url: str, **kwargs):
        fail_calls["n"] += 1
        resp = SimpleNamespace(status_code=502)
        raise requests.HTTPError(f"502 Bad Gateway at {url}?key={secret_api_key}", response=resp)

    monkeypatch.setattr(requests, "post", _post_perm_fail)
    r_fail = c.post("/api/ai/chat", headers=h, json={"message": "Trigger permanent failure"})
    assert r_fail.status_code == 502
    err_fail = r_fail.get_json()["error"]
    assert err_fail["code"] == "AI_UPSTREAM_ERROR"
    assert "HTTP 502" in err_fail["message"]
    assert fail_calls["n"] == 2
    assert secret_api_key not in str(r_fail.get_json())
    assert "?key=" not in str(r_fail.get_json())

    # 7. Persistent HTTP 429 rate limit -> 429 AI_UPSTREAM_RATE_LIMITED + secret & URL param scrubbing
    rate_calls = {"n": 0}

    def _post_persist_429(url: str, **kwargs):
        rate_calls["n"] += 1
        resp = SimpleNamespace(status_code=429)
        raise requests.HTTPError(f"429 Too Many Requests at {url}?key={secret_api_key}", response=resp)

    monkeypatch.setattr(requests, "post", _post_persist_429)
    r_rate = c.post("/api/ai/chat", headers=h, json={"message": "Trigger persistent 429"})
    assert r_rate.status_code == 429
    assert r_rate.get_json()["error"]["code"] == "AI_UPSTREAM_RATE_LIMITED"
    assert rate_calls["n"] == 2
    assert secret_api_key not in str(r_rate.get_json())

    # 8. Gemini thought-part exclusion & /models base URL normalization + ?key= scrubbing
    app.config["LLM_PROVIDER"] = "gemini"
    app.config["LLM_BASE_URL"] = "https://proxy.example.test/v1beta/models"
    app.config["LLM_MODEL"] = "gemini-3.1-flash-lite-preview"
    captured_url: dict[str, str] = {}

    def _post_gemini_thought(url: str, **kwargs):
        captured_url["url"] = url
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "INTERNAL_THINKING_LEAK", "thought": True},
                                {"text": "Verified answer https://api.example.test?api_key=SecretParamVal123"},
                            ]
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(requests, "post", _post_gemini_thought)
    r_thought = c.post("/api/ai/chat", headers=h, json={"message": "Explain check?key=QuerySecret99"})
    assert r_thought.status_code == 200
    assert (
        captured_url["url"]
        == "https://proxy.example.test/v1beta/models/gemini-3.1-flash-lite-preview:generateContent"
    )
    msg_data = r_thought.get_json()["data"]
    assert "INTERNAL_THINKING_LEAK" not in msg_data["assistantMessage"]["contentText"]
    assert "SecretParamVal123" not in msg_data["assistantMessage"]["contentText"]
    assert "QuerySecret99" not in msg_data["userMessage"]["contentText"]


def test_multiturn_history_preservation_and_secret_redaction_isolated_db(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mocked Integration / Isolated DB: Verify multi-turn conversation memory and secret scrubbing across turns."""
    u = register_customer_via_http(app, monkeypatch, email="mb15.history@example.com", first_name="Rohan")
    c, h = u["client"], u["csrfHeaders"]

    captured_payloads: list[dict] = []

    def _mock_post(url: str, **kwargs):
        payload = kwargs.get("json") or {}
        captured_payloads.append(payload)
        turn = len(captured_payloads)
        if turn == 1:
            reply = "Your Mockstra account is active. Keep sk-LeakedOpenAiKey99887766554433 private."
        else:
            reply = "Continuing our conversation: remember not to share Bearer TokSecret123456 or pplx-LeakedPerplexityKey12345."
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"choices": [{"message": {"content": reply}}]},
        )

    monkeypatch.setattr(requests, "post", _mock_post)
    app.config["LLM_PROVIDER"] = "openai"
    app.config["LLM_API_KEY"] = "sk-test-history-mock-1234567890"
    app.config["LLM_MODEL"] = "gpt-4o-mini"

    t1 = c.post(
        "/api/ai/chat",
        headers=h,
        json={"message": "Turn 1: What is my card status? password=MyBankPass99 pin=4821 otp=112233"},
    )
    assert t1.status_code == 200
    d1 = t1.get_json()["data"]
    conv_id = d1["conversationId"]
    assert "MyBankPass99" not in d1["userMessage"]["contentText"]
    assert "4821" not in d1["userMessage"]["contentText"]
    assert "112233" not in d1["userMessage"]["contentText"]
    assert "sk-LeakedOpenAiKey99887766554433" not in d1["assistantMessage"]["contentText"]

    t2 = c.post(
        "/api/ai/chat",
        headers=h,
        json={
            "conversationId": conv_id,
            "message": "Turn 2: Remind me what we discussed about my card status.",
        },
    )
    assert t2.status_code == 200
    d2 = t2.get_json()["data"]
    assert d2["conversationId"] == conv_id
    assert "TokSecret123456" not in d2["assistantMessage"]["contentText"]
    assert "pplx-LeakedPerplexityKey12345" not in d2["assistantMessage"]["contentText"]

    turn2_messages = captured_payloads[1]["messages"]
    non_system = [m for m in turn2_messages if m["role"] in {"user", "assistant"}]
    assert len(non_system) == 3
    assert non_system[0]["role"] == "user"
    assert "Turn 1: What is my card status?" in non_system[0]["content"]
    assert "MyBankPass99" not in non_system[0]["content"]
    assert non_system[1]["role"] == "assistant"
    assert "Your Mockstra account is active." in non_system[1]["content"]
    assert "sk-LeakedOpenAiKey99887766554433" not in non_system[1]["content"]
    assert non_system[2]["role"] == "user"
    assert "Turn 2:" in non_system[2]["content"]

    detail = c.get(f"/api/ai/conversations/{conv_id}").get_json()["data"]
    assert len(detail["messages"]) == 4


def test_rag_grounding_citations_isolation_and_unsupported_answer_handling(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mocked Integration / Isolated DB: Verify RAG chunk grounding, exact sourceReferences, isolation, and no-evidence fallback."""
    ua = register_customer_via_http(app, monkeypatch, email="mb16.custA@example.com", first_name="Ananya")
    ub = register_customer_via_http(app, monkeypatch, email="mb16.custB@example.com", first_name="Dev")
    ca, ha = ua["client"], ua["csrfHeaders"]
    cb, hb = ub["client"], ub["csrfHeaders"]

    # Upload realistic 2-page policy PDF + TXT fee schedule for Customer A
    policy_pdf = make_test_pdf_bytes(
        [
            "Mockstra Savings Charter Page 1: Silver tier daily transfer limit is INR 50000.",
            "Mockstra Locker Policy Page 2: Platinum Locker annual fee is INR 2400, vault code VAULT-PLATINUM-881, and dispute resolution window is 15 business days.",
        ]
    )
    up_pdf = ca.post(
        "/api/ai/upload",
        headers=ha,
        data={"file": (io.BytesIO(policy_pdf), "Mockstra_Account_Policy_2026.pdf")},
        content_type="multipart/form-data",
    )
    assert up_pdf.status_code == 201
    pdf_doc_id = up_pdf.get_json()["data"]["documentId"]

    up_txt = ca.post(
        "/api/ai/upload",
        headers=ha,
        data={
            "file": (
                io.BytesIO(b"Mockstra Wire Fee Schedule: Domestic digital wire fee is INR 0 for verified tiers."),
                "Mockstra_Fee_Schedule.txt",
            )
        },
        content_type="multipart/form-data",
    )
    assert up_txt.status_code == 201
    txt_doc_id = up_txt.get_json()["data"]["documentId"]
    txt_filename = up_txt.get_json()["data"]["filename"]

    captured_prompts: list[dict] = []

    def _mock_llm_post(url: str, **kwargs):
        payload = kwargs.get("json") or {}
        captured_prompts.append(payload)
        sys_text = "\n".join(m["content"] for m in payload.get("messages", []) if m["role"] == "system")
        if "none of the selected document excerpts matched" in sys_text.lower():
            reply = "The attached document(s) did not yield relevant text for that question."
        elif "Platinum Locker" in sys_text:
            reply = "According to Mockstra_Account_Policy_2026.pdf (Page 2), the Platinum Locker annual fee is INR 2400 with a 15 business days dispute window."
        else:
            reply = "Mockstra_Account_Policy_2026.pdf does not contain enough information to answer that question."
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"choices": [{"message": {"content": reply}}]},
        )

    monkeypatch.setattr(requests, "post", _mock_llm_post)
    app.config["LLM_PROVIDER"] = "openai"
    app.config["LLM_API_KEY"] = "sk-rag-grounding-mock-key-123456"
    app.config["LLM_MODEL"] = "gpt-4o-mini"

    # 1. Checkable factual question grounded in Customer A's uploaded PDF
    chat_grounded = ca.post(
        "/api/ai/chat",
        headers=ha,
        json={
            "message": "What is the Platinum Locker annual fee and dispute resolution window?",
            "attachmentDocumentIds": [pdf_doc_id],
        },
    )
    assert chat_grounded.status_code == 200
    g_data = chat_grounded.get_json()["data"]
    conv_a_id = g_data["conversationId"]
    g_refs = g_data["assistantMessage"]["sourceReferences"]
    assert len(g_refs) >= 1
    page2_refs = [r for r in g_refs if r["filename"] == "Mockstra_Account_Policy_2026.pdf" and r["pageNumber"] == 2]
    assert page2_refs, f"Expected Page 2 PDF citation in {g_refs}"
    assert page2_refs[0]["documentId"] == pdf_doc_id
    assert page2_refs[0]["sourceType"] == "rag_document"
    assert "INR 2400" in page2_refs[0]["excerpt"]
    assert set(page2_refs[0].keys()) == {"documentId", "filename", "pageNumber", "excerpt", "sourceType"}

    # Verify chunk context + strengthened grounding guardrail reached LLM prompt
    prompt_sys = "\n".join(m["content"] for m in captured_prompts[-1]["messages"] if m["role"] == "system")
    assert "[Source: Mockstra_Account_Policy_2026.pdf | Page 2]" in prompt_sys
    assert "INR 2400" in prompt_sys
    assert "do NOT contain enough information" in prompt_sys

    # Verify citations are persisted in DB conversation history
    persisted = ca.get(f"/api/ai/conversations/{conv_a_id}").get_json()["data"]
    persisted_refs = persisted["messages"][-1]["sourceReferences"]
    assert any(r["documentId"] == pdf_doc_id and r["pageNumber"] == 2 for r in persisted_refs)

    # 2. Strict tenant isolation: Customer B cannot access or retrieve Customer A's docs even by explicit ID
    chat_b = cb.post(
        "/api/ai/chat",
        headers=hb,
        json={
            "message": "What is the Platinum Locker annual fee INR 2400?",
            "attachmentDocumentIds": [pdf_doc_id, txt_doc_id],
        },
    )
    assert chat_b.status_code == 200
    b_data = chat_b.get_json()["data"]
    assert b_data["userMessage"]["attachments"] == []
    assert b_data["assistantMessage"]["sourceReferences"] == []
    b_system_blob = "\n".join(
        m["content"] for m in captured_prompts[-1]["messages"] if m["role"] == "system"
    )
    b_prompt_blob = str(captured_prompts[-1])
    assert "Mockstra_Account_Policy_2026.pdf" not in b_prompt_blob
    assert txt_filename not in b_prompt_blob.lower()
    assert "VAULT-PLATINUM-881" not in b_prompt_blob
    assert "15 business days" not in b_prompt_blob
    assert "INR 2400" not in b_system_blob
    assert "Grounding Notice:" in b_system_blob

    # 3. Unsupported-answer handling when attached documents exist but retrieve_relevant_chunks returns empty
    monkeypatch.setattr(llm_service, "retrieve_relevant_chunks", lambda *args, **kwargs: [])
    with app.app_context():
        db = get_db_session()
        unsupported_res = llm_service.process_ai_chat(
            db,
            ua["auth"]["customerId"],
            AiChatPayload(
                message="What is the cafeteria pizza menu?",
                attachmentDocumentIds=[txt_doc_id],
                requestAudioResponse=False,
                useWebSearch=False,
            ),
        )
    assert unsupported_res["assistantMessage"]["sourceReferences"] == []
    no_evidence_sys = "\n".join(
        m["content"] for m in captured_prompts[-1]["messages"] if m["role"] == "system"
    )
    assert "Grounding Notice:" in no_evidence_sys
    assert txt_filename in no_evidence_sys
    assert "did not yield relevant text" in no_evidence_sys
    assert "do NOT guess" in no_evidence_sys
    assert "did not yield relevant text" in unsupported_res["assistantMessage"]["contentText"]

    # 4. Partial-match grounding notice when another chunk matches but customer's attached document yielded no chunks
    monkeypatch.setattr(
        llm_service,
        "retrieve_relevant_chunks",
        lambda *args, **kwargs: [
            {
                "documentId": pdf_doc_id,
                "fileName": "Mockstra_Account_Policy_2026.pdf",
                "docKind": "pdf",
                "pageNumber": 1,
                "snippet": "Silver tier daily transfer limit is INR 50000.",
                "score": 0.9,
            }
        ],
    )
    with app.app_context():
        db = get_db_session()
        partial_res = llm_service.process_ai_chat(
            db,
            ua["auth"]["customerId"],
            AiChatPayload(
                message="Check transfer limit",
                attachmentDocumentIds=[txt_doc_id],
                requestAudioResponse=False,
                useWebSearch=False,
            ),
        )
    partial_sys = "\n".join(
        m["content"] for m in captured_prompts[-1]["messages"] if m["role"] == "system"
    )
    assert f"No matching excerpts were retrieved from the customer's attached document(s): {txt_filename}" in partial_sys
    assert len(partial_res["assistantMessage"]["sourceReferences"]) == 1
