"""AI Assistant chat, document RAG upload, conversation history, audio, and STT routes."""

from __future__ import annotations

import re

from flask import Blueprint, Response, current_app, g, request

from app.extensions import get_db_session
from app.routes.common import parse_json_body
from app.schemas.ai_schema import AiChatPayload
from app.security.decorators import require_auth
from app.services.llm_service import (
    delete_ai_conversation,
    get_ai_conversation_detail,
    get_ai_message_audio_blob,
    get_cached_provider_health,
    get_multimodal_capabilities,
    list_ai_conversations,
    probe_ai_provider_health,
    process_ai_chat,
)
from app.services.rag_service import (
    enqueue_rag_sync_jobs,
    get_ai_document_content_blob,
    get_ocr_runtime_status,
    get_rag_sync_status,
    ingest_customer_document,
    process_pending_rag_sync_jobs,
)
from app.services.voice_service import (
    is_stt_configured,
    is_tts_configured,
    synthesize_tts_optional,
    transcribe_audio_upload,
)
from app.services.web_search_service import is_web_search_configured
from app.utils.errors import ApiError, ok_response

ai_bp = Blueprint("ai", __name__, url_prefix="/api/ai")


@ai_bp.get("/status")
@require_auth(require_csrf=False)
def route_ai_status():
    """Expose non-sensitive AI capability status flags accurately with optional cached live verification."""
    cfg = current_app.config
    caps = get_multimodal_capabilities(cfg)
    provider = caps["llmProvider"]
    llm_ready = bool(caps["llmConfigured"])
    has_llm_key = bool(str(cfg.get("LLM_API_KEY") or "").strip())
    has_emb_key = bool(str(cfg.get("EMBEDDING_API_KEY") or "").strip())

    supported_emb = {"openai", "openai_compatible", "groq", "gemini", "ollama"}
    emb_prov = str(cfg.get("EMBEDDING_PROVIDER") or "").strip().lower()
    emb_key_ok = (
        emb_prov == "ollama"
        or has_emb_key
        or (
            has_llm_key
            and (
                emb_prov == provider
                or provider in {"", "unconfigured"}
                or (emb_prov in {"openai", "openai_compatible"} and provider in {"openai", "openai_compatible"})
            )
        )
    )
    emb_ready = emb_prov in supported_emb and emb_key_ok
    embedding_mode = (
        "semantic_ollama"
        if (emb_ready and emb_prov == "ollama")
        else ("semantic_remote" if emb_ready else "keyword_fts5_only")
    )

    ocr_available, ocr_engine = get_ocr_runtime_status()

    status_payload = {
        "llmConfigured": llm_ready,
        "llmProvider": provider,
        "sttConfigured": is_stt_configured(cfg),
        "ttsConfigured": is_tts_configured(cfg),
        "webSearchConfigured": is_web_search_configured(cfg),
        "embeddingConfigured": emb_ready,
        "embeddingMode": embedding_mode,
        "fts5KeywordSearchAvailable": True,
        "ocrAvailable": ocr_available,
        "ocrEngine": ocr_engine,
    }

    verify_flag = (request.args.get("verify") or "").strip().lower() in {"1", "true", "yes"}
    refresh_flag = (request.args.get("refresh") or "").strip().lower() in {"1", "true", "yes"}
    if verify_flag or llm_ready:
        status_payload["llmModel"] = caps["llmModel"]
        status_payload["visionSupported"] = caps["visionSupported"]
        status_payload["videoSupported"] = caps["videoSupported"]
        if verify_flag:
            status_payload.update(probe_ai_provider_health(cfg, force_refresh=refresh_flag))
        else:
            cached_health = get_cached_provider_health(cfg)
            if cached_health is not None:
                status_payload.update(cached_health)
            else:
                status_payload["llmVerified"] = None
                status_payload["llmError"] = None

    return ok_response(status_payload)


@ai_bp.get("/conversations")
@require_auth(require_csrf=False)
def route_list_ai_conversations():
    db = get_db_session()
    items = list_ai_conversations(db, g.current_customer.id)
    return ok_response(items)


@ai_bp.get("/conversations/<int:conversation_id>")
@require_auth(require_csrf=False)
def route_get_ai_conversation(conversation_id: int):
    db = get_db_session()
    detail = get_ai_conversation_detail(db, g.current_customer.id, conversation_id)
    return ok_response(detail)


@ai_bp.delete("/conversations/<int:conversation_id>")
@require_auth()
def route_delete_ai_conversation(conversation_id: int):
    db = get_db_session()
    res = delete_ai_conversation(db, g.current_customer.id, conversation_id)
    return ok_response(res)


@ai_bp.post("/upload")
@require_auth()
def route_ai_upload_document():
    file_obj = request.files.get("file")
    if file_obj is None:
        raise ApiError("MISSING_FILE", "Document, image, or video file is required.", 400)
    raw_conv_id = (request.form.get("conversationId") or "").strip()
    conv_id: int | None = None
    if raw_conv_id:
        if not raw_conv_id.isdigit() or int(raw_conv_id) <= 0:
            raise ApiError("INVALID_CONVERSATION_ID", "conversationId must be a positive integer.", 400)
        conv_id = int(raw_conv_id)

    db = get_db_session()
    res = ingest_customer_document(
        db,
        customer_id=g.current_customer.id,
        conversation_id=conv_id,
        raw_bytes=file_obj.read(),
        filename=file_obj.filename,
    )
    return ok_response(res, message="Document processed for RAG context.", status_code=201)


@ai_bp.get("/rag/sync-status")
@require_auth(require_csrf=False)
def route_rag_sync_status():
    db = get_db_session()
    return ok_response(get_rag_sync_status(db, customer_id=g.current_customer.id))


@ai_bp.post("/rag/sync")
@require_auth()
def route_rag_sync():
    db = get_db_session()
    enqueued = enqueue_rag_sync_jobs(
        db, customer_id=g.current_customer.id, reset_failed_backoff=True
    )
    processed = process_pending_rag_sync_jobs(db, customer_id=g.current_customer.id)
    return ok_response({**enqueued, **processed}, message="RAG synchronization completed.")


@ai_bp.post("/chat")
@require_auth()
def route_ai_chat():
    payload = parse_json_body(AiChatPayload)
    db = get_db_session()
    res = process_ai_chat(
        db,
        g.current_customer.id,
        payload,
        tts_synthesizer=synthesize_tts_optional,
    )
    return ok_response(res)


@ai_bp.get("/documents/<int:document_id>/content")
@require_auth(require_csrf=False)
def route_get_ai_document_content(document_id: int):
    """Stream an authenticated customer's own uploaded image/video/document safely with HTTP Range support."""
    db = get_db_session()
    blob_bytes, mime_type, filename = get_ai_document_content_blob(
        db, g.current_customer.id, document_id
    )
    safe_name = re.sub(r'["\r\n\\]', "_", filename or "attachment")
    inline_safe_mimes = {
        "image/jpeg",
        "image/png",
        "image/webp",
        "video/mp4",
        "video/webm",
        "video/quicktime",
    }
    disposition = "inline" if mime_type in inline_safe_mimes else "attachment"
    total_len = len(blob_bytes)
    range_header = (request.headers.get("Range") or "").strip()

    if range_header.startswith("bytes=") and total_len > 0:
        spec = range_header[6:].split(",", 1)[0].strip()
        if "-" in spec:
            start_str, end_str = spec.split("-", 1)
            try:
                if start_str == "" and end_str.isdigit():
                    suffix_len = int(end_str)
                    start = max(0, total_len - suffix_len)
                    end = total_len - 1
                else:
                    start = int(start_str) if start_str else 0
                    end = int(end_str) if end_str else (total_len - 1)
                if 0 <= start <= end < total_len:
                    chunk = blob_bytes[start : end + 1]
                    resp = Response(chunk, status=206, mimetype=mime_type)
                    resp.headers["Content-Range"] = f"bytes {start}-{end}/{total_len}"
                    resp.headers["Accept-Ranges"] = "bytes"
                    resp.headers["Content-Length"] = str(len(chunk))
                    resp.headers["Content-Disposition"] = f'{disposition}; filename="{safe_name}"'
                    resp.headers["Cache-Control"] = "private, no-store"
                    return resp
            except ValueError:
                pass

    resp = Response(blob_bytes, status=200, mimetype=mime_type)
    resp.headers["Accept-Ranges"] = "bytes"
    resp.headers["Content-Length"] = str(total_len)
    resp.headers["Content-Disposition"] = f'{disposition}; filename="{safe_name}"'
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@ai_bp.get("/messages/<int:message_id>/audio")
@require_auth(require_csrf=False)
def route_get_ai_audio(message_id: int):
    db = get_db_session()
    audio_bytes, mime_type = get_ai_message_audio_blob(db, g.current_customer.id, message_id)
    resp = Response(audio_bytes, status=200, mimetype=mime_type)
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@ai_bp.post("/transcribe")
@require_auth()
def route_transcribe_audio():
    audio_file = request.files.get("audio") or request.files.get("file")
    if audio_file is None:
        raise ApiError("MISSING_AUDIO", "Recorded audio file is required.", 400)
    transcript = transcribe_audio_upload(
        audio_file.read(),
        audio_file.filename,
        audio_file.mimetype,
    )
    return ok_response({"transcript": transcript})
