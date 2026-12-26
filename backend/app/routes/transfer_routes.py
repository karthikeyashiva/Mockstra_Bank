"""Internal Money Transfer and privacy-safe recipient verification REST API blueprint."""

from __future__ import annotations

from flask import Blueprint, g, request

from app.extensions import get_db_session
from app.routes.common import parse_json_body
from app.security.decorators import require_auth
from app.security.rate_limit import check_rate_limit
from app.services.transaction_service import list_transactions_history
from app.services.transfer_service import (
    MoneyTransferPayload,
    VerifyRecipientPayload,
    execute_money_transfer,
    verify_transfer_recipient,
)
from app.utils.errors import ApiError, ok_response

transfer_bp = Blueprint("transfer", __name__, url_prefix="/api/transfer")


@transfer_bp.post("/verify-recipient")
@require_auth()
def route_verify_recipient():
    payload = parse_json_body(VerifyRecipientPayload)
    db = get_db_session()
    check_rate_limit(
        db,
        f"transfer_lookup:cust:{g.current_customer.id}",
        max_attempts=30,
        window_seconds=300,
    )
    db.commit()
    res = verify_transfer_recipient(db, g.current_customer.id, payload)
    return ok_response(res)


@transfer_bp.get("/recipient-photo")
@require_auth(require_csrf=False)
def route_recipient_photo():
    raise ApiError(
        "RECIPIENT_PHOTO_RESTRICTED",
        "Recipient profile photographs are private and not exposed during transfer lookup.",
        403,
    )


@transfer_bp.post("")
@require_auth()
def route_execute_transfer():
    payload = parse_json_body(MoneyTransferPayload)
    idem_key = (request.headers.get("Idempotency-Key") or "").strip() or None
    db = get_db_session()
    tx = execute_money_transfer(db, g.current_customer.id, payload, idempotency_key=idem_key)
    return ok_response(tx, message="Successfully Transferred")


@transfer_bp.get("/history")
@require_auth(require_csrf=False)
def route_transfer_history():
    page = request.args.get("page", default=1, type=int)
    page_size = request.args.get("pageSize", default=20, type=int)
    date_from = (request.args.get("dateFrom") or "").strip() or None
    date_to = (request.args.get("dateTo") or "").strip() or None
    db = get_db_session()
    data = list_transactions_history(
        db,
        g.current_customer.id,
        tx_types=["transfer_sent", "transfer_received"],
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=page_size,
    )
    return ok_response(data)
