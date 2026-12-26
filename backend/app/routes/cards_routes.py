"""Cards Management, application, daily limit, deactivation, recovery, and PIN reset routes."""

from __future__ import annotations

from flask import Blueprint, g, request

from app.extensions import get_db_session
from app.routes.common import parse_json_body
from app.schemas.banking_schema import (
    ApplyCardPayload,
    CardDeactivatePayload,
    CardLimitPayload,
    CardReactivatePayload,
    CardRecoveryInvalidatePayload,
    CardRecoveryVerifyPayload,
    CardResetPinPayload,
)
from app.security.decorators import require_auth
from app.services.card_service import (
    apply_for_card,
    deactivate_customer_card,
    invalidate_card_recovery_tokens,
    list_customer_cards,
    reactivate_customer_card,
    reset_card_pin,
    update_card_daily_limit,
    verify_card_recovery_identity,
)
from app.utils.errors import ApiError, ok_response

cards_bp = Blueprint("cards", __name__, url_prefix="/api/cards")


@cards_bp.get("")
@require_auth(require_csrf=False)
def route_list_cards():
    status_filter = (request.args.get("status") or "").strip().lower() or None
    if status_filter is not None and status_filter not in {"active", "deactivated"}:
        raise ApiError("INVALID_CARD_FILTER", "status must be 'active' or 'deactivated'.", 400)
    db = get_db_session()
    data = list_customer_cards(db, g.current_customer.id, status_filter=status_filter)
    return ok_response(data)


@cards_bp.get("/active")
@require_auth(require_csrf=False)
def route_list_active_cards():
    db = get_db_session()
    data = list_customer_cards(db, g.current_customer.id, status_filter="active")
    return ok_response(data)


@cards_bp.get("/deactivated")
@require_auth(require_csrf=False)
def route_list_deactivated_cards():
    db = get_db_session()
    data = list_customer_cards(db, g.current_customer.id, status_filter="deactivated")
    return ok_response(data)


@cards_bp.post("/apply")
@require_auth()
def route_apply_card():
    payload = parse_json_body(ApplyCardPayload)
    db = get_db_session()
    res = apply_for_card(db, g.current_customer.id, payload)
    return ok_response(res, message="Card issued and activated successfully.", status_code=201)


@cards_bp.patch("/limit")
@require_auth()
def route_update_card_limit():
    payload = parse_json_body(CardLimitPayload)
    db = get_db_session()
    card_data = update_card_daily_limit(db, g.current_customer.id, payload)
    return ok_response(card_data, message="Card daily limit updated.")


@cards_bp.post("/deactivate")
@require_auth()
def route_deactivate_card():
    payload = parse_json_body(CardDeactivatePayload)
    db = get_db_session()
    card_data = deactivate_customer_card(db, g.current_customer.id, payload)
    return ok_response(card_data, message="Card deactivated.")


@cards_bp.post("/recovery/verify")
@require_auth()
def route_verify_card_recovery():
    payload = parse_json_body(CardRecoveryVerifyPayload)
    db = get_db_session()
    res = verify_card_recovery_identity(db, g.current_customer.id, payload)
    return ok_response(res, message=res["message"])


@cards_bp.post("/recovery/invalidate")
@require_auth()
def route_invalidate_card_recovery():
    payload = parse_json_body(CardRecoveryInvalidatePayload)
    db = get_db_session()
    res = invalidate_card_recovery_tokens(db, g.current_customer.id, payload)
    return ok_response(res)


@cards_bp.post("/reactivate")
@require_auth()
def route_reactivate_card():
    payload = parse_json_body(CardReactivatePayload)
    db = get_db_session()
    card_data = reactivate_customer_card(db, g.current_customer.id, payload)
    return ok_response(
        card_data,
        message="Your card has been successfully reactivated and your new PIN has been set.",
    )


@cards_bp.post("/reset-pin")
@require_auth()
def route_reset_card_pin():
    payload = parse_json_body(CardResetPinPayload)
    db = get_db_session()
    card_data = reset_card_pin(db, g.current_customer.id, payload)
    return ok_response(card_data, message="Card PIN updated successfully.")
