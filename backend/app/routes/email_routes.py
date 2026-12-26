"""Brevo SMTP OTP issuance and verification routes with purpose-scoped auth & CSRF."""

from __future__ import annotations

from flask import Blueprint, current_app, request
from sqlalchemy import select

from app.extensions import get_db_session
from app.models.customer import Customer
from app.routes.common import parse_json_body
from app.schemas.auth_schema import SendOtpPayload, VerifyOtpPayload
from app.security.sessions import get_valid_auth_session, verify_csrf_for_session
from app.services.otp_service import send_email_otp, verify_email_otp
from app.utils.errors import ApiError, ok_response

email_bp = Blueprint("email", __name__, url_prefix="/api/email")


def _extract_raw_token() -> str | None:
    cookie_name = current_app.config["SESSION_COOKIE_NAME"]
    tok = request.cookies.get(cookie_name)
    if tok:
        return tok
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip()
    return None


def _require_authenticated_customer_for_purpose(db, purpose: str) -> int | None:
    """Enforce session + CSRF auth for customer-authenticated OTP workflows."""
    if purpose == "owner_verification":
        raise ApiError(
            "ADMIN_ENDPOINT_REQUIRED",
            "Owner verification OTPs must be requested and verified via /api/admin/ endpoints.",
            403,
        )
    if purpose not in {"account_reactivation", "card_reactivation"}:
        return None

    raw_token = _extract_raw_token()
    auth_sess = get_valid_auth_session(db, raw_token)
    if auth_sess is None:
        raise ApiError("UNAUTHORIZED", "Sign in required before requesting this security OTP.", 401)

    csrf_header = request.headers.get("X-CSRF-Token")
    if not verify_csrf_for_session(auth_sess, csrf_header):
        raise ApiError(
            "CSRF_INVALID",
            "Missing or invalid CSRF token. Please refresh your session.",
            403,
        )

    cust = db.execute(select(Customer).where(Customer.id == auth_sess.customer_id)).scalar_one_or_none()
    if cust is None or cust.is_active != 1:
        raise ApiError("UNAUTHORIZED", "Customer account is unavailable.", 401)
    return int(cust.id)


@email_bp.post("/send-otp")
def route_send_otp():
    payload = parse_json_body(SendOtpPayload)
    db = get_db_session()
    authed_cid = _require_authenticated_customer_for_purpose(db, payload.purpose)
    res = send_email_otp(
        db,
        email=payload.email,
        purpose=payload.purpose,
        registration_session_token=payload.registrationSessionToken,
        customer_id=authed_cid,
    )
    return ok_response(res, message=res.get("message"))


@email_bp.post("/verify-otp")
def route_verify_otp():
    payload = parse_json_body(VerifyOtpPayload)
    db = get_db_session()
    authed_cid = _require_authenticated_customer_for_purpose(db, payload.purpose)
    otp_row = verify_email_otp(
        db,
        email=payload.email,
        otp=payload.otp,
        purpose=payload.purpose,
        registration_session_token=payload.registrationSessionToken,
        expected_customer_id=authed_cid,
    )
    data: dict[str, object] = {
        "verified": True,
        "verifiedAt": otp_row.verified_at,
        "message": "Email Verified",
    }
    reset_token = getattr(otp_row, "_issued_reset_token", None)
    if reset_token:
        data["resetToken"] = reset_token
        data["resetTokenExpiresInSeconds"] = getattr(otp_row, "_issued_reset_ttl", 900)
    return ok_response(data, message="Email Verified")
