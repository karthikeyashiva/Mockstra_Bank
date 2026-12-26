"""Cash Deposit REST API blueprint."""

from __future__ import annotations

from flask import Blueprint, g, request

from app.extensions import get_db_session
from app.routes.common import parse_json_body
from app.schemas.banking_schema import DepositPayload
from app.security.decorators import require_auth
from app.services.transaction_service import execute_cash_deposit, list_transactions_history
from app.utils.errors import ok_response

deposit_bp = Blueprint("deposit", __name__, url_prefix="/api/deposit")


@deposit_bp.post("")
@require_auth()
def route_cash_deposit():
    payload = parse_json_body(DepositPayload)
    idem_key = (request.headers.get("Idempotency-Key") or "").strip() or None
    db = get_db_session()
    tx = execute_cash_deposit(db, g.current_customer.id, payload, idempotency_key=idem_key)
    return ok_response(tx, message="Successfully Deposited")


@deposit_bp.get("/history")
@require_auth(require_csrf=False)
def route_deposit_history():
    page = request.args.get("page", default=1, type=int)
    page_size = request.args.get("pageSize", default=20, type=int)
    date_from = (request.args.get("dateFrom") or "").strip() or None
    date_to = (request.args.get("dateTo") or "").strip() or None
    db = get_db_session()
    data = list_transactions_history(
        db,
        g.current_customer.id,
        tx_types=["deposit"],
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=page_size,
    )
    return ok_response(data)
