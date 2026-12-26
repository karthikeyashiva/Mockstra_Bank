"""Authentication, registration draft media, session lifecycle, and password reset routes."""

from __future__ import annotations

from flask import Blueprint, g, request

from app.extensions import get_db_session
from app.routes.common import parse_json_body
from app.schemas.auth_schema import (
    ForgotPasswordStatusPayload,
    LoginPayload,
    RegisterCustomerPayload,
    ResetPasswordPayload,
)
from app.security.decorators import require_auth
from app.security.hashing import digest_token, generate_opaque_token
from app.security.sessions import clear_session_cookie, revoke_session_by_token, set_session_cookie
from app.services.audit_service import record_audit_log
from app.services.auth_service import (
    complete_customer_registration,
    create_or_get_registration_session,
    get_forgot_password_options,
    login_customer,
    reset_customer_password,
    upload_registration_media,
)
from app.services.customer_service import serialize_customer_profile
from app.utils.errors import ApiError, ok_response

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


@auth_bp.post("/session")
def route_create_registration_session():
    raw_body = request.get_json(silent=True) or {}
    existing_token = (
        raw_body.get("registrationSessionToken") if isinstance(raw_body, dict) else None
    )
    db = get_db_session()
    reg_sess, token = create_or_get_registration_session(db, existing_token)
    return ok_response(
        {
            "registrationSessionToken": token,
            "email": reg_sess.email,
            "emailVerified": bool(reg_sess.email_verified),
            "expiresAt": reg_sess.expires_at,
        }
    )


@auth_bp.post("/registration-media")
def route_registration_media():
    """Handle separate temporary photo, PDF, or signature upload/removal for a registration draft."""
    db = get_db_session()
    if request.content_type and "multipart/form-data" in request.content_type.lower():
        raw_token = (request.form.get("registrationSessionToken") or "").strip()
        media_kind = (request.form.get("mediaKind") or "").strip().lower()
        signature_type = (request.form.get("signatureType") or "").strip().lower() or None
        typed_text = request.form.get("typedText")
        remove = (request.form.get("remove") or "").strip().lower() in {"1", "true", "yes"}
        file_obj = request.files.get("file")
        raw_bytes = file_obj.read() if file_obj is not None else None
        filename = file_obj.filename if file_obj is not None else None
    else:
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise ApiError("INVALID_REQUEST", "Multipart form or JSON payload is required.", 400)
        raw_token = str(body.get("registrationSessionToken") or "").strip()
        media_kind = str(body.get("mediaKind") or "").strip().lower()
        signature_type = (
            str(body.get("signatureType")).strip().lower() if body.get("signatureType") else None
        )
        typed_text = body.get("typedText")
        remove = bool(body.get("remove", False))
        raw_bytes = None
        filename = None

    if not raw_token:
        raise ApiError("REGISTRATION_SESSION_REQUIRED", "registrationSessionToken is required.", 400)

    result = upload_registration_media(
        db,
        raw_token=raw_token,
        media_kind=media_kind,
        raw_bytes=raw_bytes,
        filename=filename,
        signature_type=signature_type,
        typed_text=typed_text,
        remove=remove,
    )
    return ok_response(result)


@auth_bp.post("/register")
def route_register():
    payload = parse_json_body(RegisterCustomerPayload)
    db = get_db_session()
    auth_payload, raw_session_token = complete_customer_registration(db, payload)
    response, status_code = ok_response(
        auth_payload,
        message="Account created successfully.",
        status_code=201,
    )
    set_session_cookie(response, raw_session_token)
    return response, status_code


@auth_bp.post("/login")
def route_login():
    payload = parse_json_body(LoginPayload)
    db = get_db_session()
    auth_payload, raw_session_token = login_customer(db, payload)
    response, status_code = ok_response(auth_payload, message="Signed in successfully.")
    set_session_cookie(response, raw_session_token)
    return response, status_code


@auth_bp.post("/logout")
@require_auth()
def route_logout():
    db = get_db_session()
    revoke_session_by_token(db, g.current_raw_session_token)
    record_audit_log(
        db,
        customer_id=g.current_customer.id,
        action="logout_succeeded",
        entity_type="auth_session",
        entity_id=str(g.current_auth_session.id),
    )
    db.commit()
    response, status_code = ok_response({"signedOut": True}, message="Signed out cleanly.")
    clear_session_cookie(response)
    return response, status_code


@auth_bp.get("/me")
@require_auth(require_csrf=False)
def route_me():
    """Return active authenticated session metadata and sync fresh CSRF token on SPA reload."""
    db = get_db_session()
    profile_data = serialize_customer_profile(db, g.current_customer.id)
    new_csrf = generate_opaque_token(24)
    g.current_auth_session.csrf_token_hash = digest_token(new_csrf)
    db.commit()
    return ok_response(
        {
            "customerId": g.current_customer.id,
            "customerCode": g.current_customer.customer_code,
            "email": g.current_customer.email,
            "role": g.current_customer.role,
            "fullName": profile_data["fullName"],
            "csrfToken": new_csrf,
            "emailVerified": bool(g.current_customer.email_verified),
            "expiresAt": g.current_auth_session.expires_at,
        }
    )


@auth_bp.post("/forgot-password")
def route_forgot_password():
    payload = parse_json_body(ForgotPasswordStatusPayload)
    db = get_db_session()
    data = get_forgot_password_options(db, payload.email)
    return ok_response(data)


@auth_bp.post("/reset-password")
def route_reset_password():
    payload = parse_json_body(ResetPasswordPayload)
    db = get_db_session()
    res = reset_customer_password(db, payload)
    response, status_code = ok_response(res, message=res.get("message"))
    clear_session_cookie(response)
    return response, status_code
