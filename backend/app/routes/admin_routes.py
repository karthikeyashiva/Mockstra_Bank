"""Strict singleton-owner setup, Database 2 verification, recovery, and read-only Admin Dashboard routes."""

from __future__ import annotations

from flask import Blueprint, Response, g, request

from app.extensions import get_admin_db_session, get_db_session
from app.routes.common import parse_json_body
from app.schemas.auth_schema import VerifyOtpPayload
from app.security.decorators import require_auth
from app.services.owner_service import (
    complete_owner_recovery_with_bootstrap,
    export_admin_csv,
    get_admin_analytics,
    get_admin_customer_detail,
    get_admin_dashboard_summary,
    get_owner_recovery_options,
    list_admin_customers,
    list_admin_support_requests,
    list_admin_transactions,
    list_owner_audit_logs,
    list_platform_audit_logs,
    provision_owner,
    require_active_owner_session,
    require_eligible_owner,
    revoke_owner_sessions,
    send_admin_otp,
    verify_admin_otp_and_issue_session,
    verify_owner_recovery_step1,
)
from app.utils.errors import ApiError, ok_response

admin_bp = Blueprint("admin", __name__, url_prefix="/api/admin")


@admin_bp.get("/access-status")
@require_auth(require_csrf=False)
def route_owner_access_status():
    """Lightweight sidebar-visibility check reading Database 2 without revoking active Admin sessions."""
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer, allow_setup=True)
    return ok_response(
        {
            "eligible": True,
            "provisioned": owner["provisioned"],
            "setupRequired": owner["setupRequired"],
        }
    )


@admin_bp.get("/identity")
@require_auth(require_csrf=False)
def route_owner_identity():
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer, allow_setup=True)
    return ok_response(owner)


@admin_bp.get("/session-status")
@require_auth(require_csrf=False)
def route_owner_session_status():
    """Validate an active short-lived Database 2 Admin session token without returning operational records."""
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer, allow_setup=True)
    require_active_owner_session(admin_db, owner, required_level="full")
    return ok_response(
        {
            "active": True,
            "provisioned": owner["provisioned"],
            "setupRequired": owner["setupRequired"],
            "ownerPrincipalId": owner["ownerPrincipalId"],
        }
    )


@admin_bp.post("/send-otp")
@require_auth()
def route_owner_send_otp():
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer, allow_setup=True)
    revoke_owner_sessions(
        admin_db,
        principal_id=owner["ownerPrincipalId"],
        mapped_customer_id=owner["customerId"],
        action="owner_otp_challenge_reset",
    )
    result = send_admin_otp(admin_db, owner, purpose="owner_verification")
    return ok_response(result, message=result.get("message"))


@admin_bp.post("/verify-otp")
@require_auth()
def route_owner_verify_otp():
    payload = parse_json_body(VerifyOtpPayload)
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer, allow_setup=True)
    if payload.purpose != "owner_verification":
        raise ApiError("INVALID_OTP_PURPOSE", "Unsupported Admin OTP purpose.", 400)
    if payload.email.strip().lower() != owner["email"].strip().lower():
        raise ApiError("OWNER_EMAIL_MISMATCH", "OTP email must match the configured owner email.", 403)
    result = verify_admin_otp_and_issue_session(
        admin_db,
        owner,
        otp=payload.otp,
        purpose="owner_verification",
    )
    return ok_response(result)


@admin_bp.post("/provision")
@require_auth()
def route_owner_provision():
    """Controlled one-time Owner provisioning after identity match + OTP + optional bootstrap secret."""
    raw_body = request.get_json(silent=True)
    if raw_body is not None and not isinstance(raw_body, dict):
        raise ApiError("INVALID_JSON", "Valid JSON object is required.", 400)
    body = raw_body or {}
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer, allow_setup=True)
    require_active_owner_session(admin_db, owner, required_level="full")
    res = provision_owner(
        cust_db,
        admin_db,
        owner,
        approve_provisioning=(body.get("approveProvisioning") is True),
        bootstrap_secret=str(body.get("bootstrapSecret") or ""),
    )
    return ok_response(res, message="Owner Verification Successful.", status_code=201)


@admin_bp.get("/recovery-options")
@require_auth(require_csrf=False)
def route_owner_recovery_options():
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer, allow_setup=True)
    return ok_response(get_owner_recovery_options(admin_db, owner))


@admin_bp.post("/recovery-verify")
@require_auth()
def route_owner_recovery_verify():
    raw_body = request.get_json(silent=True)
    if raw_body is not None and not isinstance(raw_body, dict):
        raise ApiError("INVALID_JSON", "Valid JSON object is required.", 400)
    body = raw_body or {}
    answers = body.get("recoveryAnswers")
    if not isinstance(answers, list):
        raise ApiError("RECOVERY_INCOMPLETE", "recoveryAnswers list is required.", 400)
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer, allow_setup=True)
    res = verify_owner_recovery_step1(admin_db, owner, answers=answers)
    return ok_response(res, message=res.get("message"))


@admin_bp.post("/recovery-complete")
@require_auth()
def route_owner_recovery_complete():
    raw_body = request.get_json(silent=True)
    if raw_body is not None and not isinstance(raw_body, dict):
        raise ApiError("INVALID_JSON", "Valid JSON object is required.", 400)
    body = raw_body or {}
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer, allow_setup=True)
    res = complete_owner_recovery_with_bootstrap(
        admin_db,
        owner,
        recovery_step_token=str(body.get("recoveryStepToken") or ""),
        bootstrap_secret=str(body.get("bootstrapSecret") or ""),
    )
    return ok_response(res, message=res.get("message"))


@admin_bp.post("/logout")
@require_auth()
def route_owner_logout():
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer, allow_setup=True)
    revoke_owner_sessions(
        admin_db,
        principal_id=owner["ownerPrincipalId"],
        mapped_customer_id=owner["customerId"],
        action="owner_admin_logout",
    )
    return ok_response({"revoked": True}, message="Admin session ended cleanly.")


@admin_bp.get("/dashboard")
@require_auth(require_csrf=False)
def route_owner_dashboard():
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer)
    require_active_owner_session(admin_db, owner)
    return ok_response(get_admin_dashboard_summary(cust_db, admin_db))


@admin_bp.get("/customers")
@require_auth(require_csrf=False)
def route_owner_customers():
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer)
    require_active_owner_session(admin_db, owner)
    items = list_admin_customers(
        cust_db,
        search=(request.args.get("search") or ""),
        status_filter=(request.args.get("status") or ""),
    )
    return ok_response({"items": items})


@admin_bp.get("/customers/<int:customer_id>")
@require_auth(require_csrf=False)
def route_owner_customer_detail(customer_id: int):
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer)
    require_active_owner_session(admin_db, owner)
    return ok_response(get_admin_customer_detail(cust_db, customer_id))


@admin_bp.get("/transactions")
@require_auth(require_csrf=False)
def route_owner_transactions():
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer)
    require_active_owner_session(admin_db, owner)
    try:
        raw_limit = request.args.get("limit")
        raw_offset = request.args.get("offset")
        limit = int(raw_limit) if raw_limit not in (None, "") else 200
        offset = int(raw_offset) if raw_offset not in (None, "") else 0
    except ValueError as exc:
        raise ApiError("INVALID_PAGINATION", "Pagination limit and offset must be valid integers.", 400) from exc
    if limit < 1 or limit > 500 or offset < 0:
        raise ApiError("INVALID_PAGINATION", "limit must be between 1 and 500 and offset >= 0.", 400)
    return ok_response(list_admin_transactions(cust_db, request.args, limit=limit, offset=offset))


@admin_bp.get("/analytics/<string:period>")
@require_auth(require_csrf=False)
def route_owner_analytics(period: str):
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer)
    require_active_owner_session(admin_db, owner)
    return ok_response(get_admin_analytics(cust_db, period))


@admin_bp.get("/support-requests")
@require_auth(require_csrf=False)
def route_owner_support_requests():
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer)
    require_active_owner_session(admin_db, owner)
    return ok_response({"items": list_admin_support_requests(cust_db)})


@admin_bp.get("/platform-audit")
@require_auth(require_csrf=False)
def route_platform_audit_logs():
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer)
    require_active_owner_session(admin_db, owner)
    return ok_response({"items": list_platform_audit_logs(cust_db)})


@admin_bp.get("/audit")
@require_auth(require_csrf=False)
def route_owner_audit():
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer)
    require_active_owner_session(admin_db, owner)
    return ok_response({"items": list_owner_audit_logs(admin_db, owner["ownerPrincipalId"])})


@admin_bp.get("/export")
@require_auth(require_csrf=False)
def route_owner_export():
    cust_db = get_db_session()
    admin_db = get_admin_db_session()
    owner = require_eligible_owner(cust_db, admin_db, g.current_customer)
    require_active_owner_session(admin_db, owner)
    csv_body, filename = export_admin_csv(
        cust_db,
        admin_db,
        owner,
        report_type=(request.args.get("type") or "customers"),
        args=request.args,
    )
    response = Response(csv_body, mimetype="text/csv")
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
