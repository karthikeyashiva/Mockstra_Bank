"""ATM Interface REST API blueprint (card eligibility, PIN verification, ATM tx, mini-statement)."""

from __future__ import annotations

from flask import Blueprint, g, request

from app.extensions import get_db_session
from app.routes.common import parse_json_body
from app.schemas.banking_schema import AtmTransactionPayload, AtmVerifyPinPayload
from app.security.decorators import require_auth
from app.services.atm_service import (
    execute_atm_transaction,
    get_atm_authenticated_balance,
    get_atm_mini_statement,
    get_eligible_atm_cards,
    verify_atm_card_pin,
)
from app.utils.errors import ApiError, ok_response

atm_bp = Blueprint("atm", __name__, url_prefix="/api/atm")


def _parse_atm_auth_params() -> tuple[int, str]:
    card_id = request.args.get("cardId", type=int)
    atm_token = (request.headers.get("X-ATM-Session-Token") or "").strip()
    if not card_id or card_id <= 0:
        raise ApiError("INVALID_CARD_ID", "Valid cardId query parameter is required.", 400)
    if not atm_token:
        raise ApiError(
            "ATM_SESSION_REQUIRED",
            "X-ATM-Session-Token header is required. Please verify card PIN first.",
            401,
        )
    return card_id, atm_token


@atm_bp.get("/cards")
@require_auth(require_csrf=False)
def route_atm_cards():
    db = get_db_session()
    data = get_eligible_atm_cards(db, g.current_customer.id)
    return ok_response(data)


@atm_bp.post("/verify-pin")
@require_auth()
def route_atm_verify_pin():
    payload = parse_json_body(AtmVerifyPinPayload)
    db = get_db_session()
    res = verify_atm_card_pin(db, g.current_customer.id, payload)
    return ok_response(res, message=res.get("message"))


@atm_bp.post("/transaction")
@require_auth()
def route_atm_transaction():
    payload = parse_json_body(AtmTransactionPayload)
    idem_key = (request.headers.get("Idempotency-Key") or "").strip() or None
    db = get_db_session()
    res = execute_atm_transaction(db, g.current_customer.id, payload, idempotency_key=idem_key)
    return ok_response(res, message=res.get("message"))


@atm_bp.get("/balance")
@require_auth(require_csrf=False)
def route_atm_balance():
    card_id, atm_token = _parse_atm_auth_params()
    db = get_db_session()
    data = get_atm_authenticated_balance(db, g.current_customer.id, card_id, atm_token)
    return ok_response(data)


@atm_bp.get("/mini-statement")
@require_auth(require_csrf=False)
def route_atm_mini_statement():
    card_id, atm_token = _parse_atm_auth_params()
    limit = min(50, max(1, request.args.get("limit", default=10, type=int)))
    db = get_db_session()
    items = get_atm_mini_statement(db, g.current_customer.id, card_id, atm_token, limit=limit)
    return ok_response({"items": items})
