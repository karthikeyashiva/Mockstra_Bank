"""Customer profile, SQLite BLOB document management, signature BLOB, and account status routes."""

from __future__ import annotations

from flask import Blueprint, Response, g, request

from app.extensions import get_db_session
from app.routes.common import parse_json_body
from app.schemas.auth_schema import UpdateRecoveryQuestionsPayload
from app.schemas.banking_schema import (
    AccountStatusPayload,
    SupportRequestClosePayload,
    SupportRequestCreatePayload,
    UpdateProfilePayload,
)
from app.security.decorators import require_auth
from app.security.file_validation import sanitize_filename
from app.services.customer_service import (
    change_account_status,
    get_account_reactivation_options,
    get_customer_document_blob,
    get_customer_recovery_questions,
    get_customer_signature_blob,
    list_customer_documents,
    remove_customer_document,
    save_customer_document,
    serialize_customer_profile,
    update_customer_profile,
    update_customer_recovery_questions,
)
from app.services.support_service import (
    close_customer_support_request,
    create_support_request,
    list_customer_support_requests,
)
from app.utils.errors import ApiError, ok_response

customer_bp = Blueprint("customer", __name__, url_prefix="/api/customer")


@customer_bp.get("/profile")
@require_auth(require_csrf=False)
def route_get_profile():
    db = get_db_session()
    profile = serialize_customer_profile(db, g.current_customer.id)
    return ok_response(profile)


@customer_bp.put("/profile")
@require_auth()
def route_update_profile():
    payload = parse_json_body(UpdateProfilePayload)
    db = get_db_session()
    updated = update_customer_profile(db, g.current_customer.id, payload)
    return ok_response(updated, message="Profile updated successfully.")


@customer_bp.get("/documents")
@require_auth(require_csrf=False)
def route_list_documents():
    db = get_db_session()
    docs = list_customer_documents(db, g.current_customer.id)
    return ok_response(docs)


@customer_bp.post("/documents")
@require_auth()
def route_upload_document():
    file_obj = request.files.get("file")
    if file_obj is None:
        raise ApiError("MISSING_FILE", "Document file is required.", 400)
    doc_category = (request.form.get("docCategory") or "").strip().lower()
    if not doc_category:
        raise ApiError("INVALID_DOC_CATEGORY", "docCategory is required.", 400)
    db = get_db_session()
    meta = save_customer_document(
        db,
        g.current_customer.id,
        doc_category=doc_category,
        raw_bytes=file_obj.read(),
        filename=file_obj.filename,
    )
    return ok_response(meta, message="Document saved.", status_code=201)


@customer_bp.delete("/documents/<string:doc_category>")
@require_auth()
def route_remove_document(doc_category: str):
    db = get_db_session()
    res = remove_customer_document(db, g.current_customer.id, doc_category.strip().lower())
    return ok_response(res)


@customer_bp.get("/documents/<int:document_id>")
@require_auth(require_csrf=False)
def route_get_document_blob(document_id: int):
    db = get_db_session()
    raw_bytes, mime_type, orig_name = get_customer_document_blob(
        db, g.current_customer.id, document_id
    )
    safe_name = sanitize_filename(orig_name, "document").replace('"', "")
    disposition = "attachment" if request.args.get("download") == "1" else "inline"
    resp = Response(raw_bytes, status=200, mimetype=mime_type)
    resp.headers["Content-Disposition"] = f'{disposition}; filename="{safe_name}"'
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@customer_bp.get("/signature/blob")
@require_auth(require_csrf=False)
def route_get_signature_blob():
    db = get_db_session()
    raw_bytes, mime_type = get_customer_signature_blob(db, g.current_customer.id)
    resp = Response(raw_bytes, status=200, mimetype=mime_type)
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@customer_bp.get("/reactivation-options")
@require_auth(require_csrf=False)
def route_get_reactivation_options():
    db = get_db_session()
    return ok_response(get_account_reactivation_options(db, g.current_customer.id))


@customer_bp.get("/recovery-questions")
@require_auth(require_csrf=False)
def route_get_recovery_questions():
    db = get_db_session()
    return ok_response(get_customer_recovery_questions(db, g.current_customer.id))


@customer_bp.post("/recovery-questions")
@require_auth()
def route_update_recovery_questions():
    payload = parse_json_body(UpdateRecoveryQuestionsPayload)
    db = get_db_session()
    updated = update_customer_recovery_questions(db, g.current_customer.id, payload)
    return ok_response(updated, message="Recovery questions updated successfully.")


@customer_bp.post("/account-status")
@require_auth()
def route_change_account_status():
    payload = parse_json_body(AccountStatusPayload)
    db = get_db_session()
    res = change_account_status(db, g.current_customer.id, payload)
    msg = (
        "Account deactivated."
        if res.get("status") == "deactivated"
        else "Account reactivated successfully."
    )
    return ok_response(res, message=msg)


@customer_bp.get("/support-requests")
@require_auth(require_csrf=False)
def route_list_support_requests():
    db = get_db_session()
    return ok_response({"items": list_customer_support_requests(db, g.current_customer.id)})


@customer_bp.post("/support-requests")
@require_auth()
def route_create_support_request():
    payload = parse_json_body(SupportRequestCreatePayload)
    db = get_db_session()
    created = create_support_request(
        db,
        g.current_customer.id,
        category=payload.category,
        subject=payload.subject,
        description=payload.description,
    )
    return ok_response(created, message="Support request recorded successfully.", status_code=201)


@customer_bp.patch("/support-requests/<string:request_uid>/close")
@require_auth()
def route_close_support_request(request_uid: str):
    payload = parse_json_body(SupportRequestClosePayload) if request.data else SupportRequestClosePayload()
    db = get_db_session()
    closed = close_customer_support_request(
        db,
        g.current_customer.id,
        request_uid,
        note=payload.note,
    )
    return ok_response(closed, message="Support request closed.")
