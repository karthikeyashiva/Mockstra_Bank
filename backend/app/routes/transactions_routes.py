"""Searchable, sortable Transaction History and authoritative PDF receipt routes."""

from __future__ import annotations

from flask import Blueprint, Response, g, request

from app.extensions import get_db_session
from app.security.decorators import require_auth
from app.security.file_validation import sanitize_filename
from app.services.receipt_service import build_transaction_receipt_pdf
from app.services.statement_service import build_account_statement
from app.services.transaction_service import get_transaction_detail, list_transactions_history
from app.utils.errors import ok_response

transactions_bp = Blueprint("transactions", __name__, url_prefix="/api/transactions")


@transactions_bp.get("")
@require_auth(require_csrf=False)
def route_list_transactions():
    tx_type = (request.args.get("txType") or request.args.get("type") or "").strip() or None
    search = (request.args.get("search") or "").strip() or None
    date_from = (request.args.get("dateFrom") or "").strip() or None
    date_to = (request.args.get("dateTo") or "").strip() or None
    sort_by = (request.args.get("sortBy") or "created_at").strip()
    sort_dir = (request.args.get("sortDir") or "desc").strip().lower()
    if sort_dir not in {"asc", "desc"}:
        sort_dir = "desc"
    page = request.args.get("page", default=1, type=int)
    page_size = request.args.get("pageSize", default=20, type=int)

    db = get_db_session()
    data = list_transactions_history(
        db,
        g.current_customer.id,
        tx_type=tx_type,
        search=search,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )
    return ok_response(data)


@transactions_bp.get("/statement")
@require_auth(require_csrf=False)
def route_download_statement():
    export_format = (request.args.get("format") or "pdf").strip().lower()
    date_from = (request.args.get("dateFrom") or "").strip() or None
    date_to = (request.args.get("dateTo") or "").strip() or None
    tx_type = (request.args.get("txType") or request.args.get("type") or "").strip() or None

    db = get_db_session()
    payload_bytes, mimetype, filename = build_account_statement(
        db,
        g.current_customer.id,
        export_format=export_format,
        date_from=date_from,
        date_to=date_to,
        tx_type=tx_type,
    )
    safe_name = sanitize_filename(
        filename,
        f"Mockstra_Statement.{'csv' if export_format == 'csv' else 'pdf'}",
    ).replace('"', "")
    resp = Response(payload_bytes, status=200, mimetype=mimetype)
    resp.headers["Content-Disposition"] = f'attachment; filename="{safe_name}"'
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@transactions_bp.get("/<string:transaction_uid>")
@require_auth(require_csrf=False)
def route_transaction_detail(transaction_uid: str):
    db = get_db_session()
    item = get_transaction_detail(db, g.current_customer.id, transaction_uid.strip())
    return ok_response(item)


@transactions_bp.get("/<string:transaction_uid>/receipt")
@require_auth(require_csrf=False)
def route_transaction_receipt_pdf(transaction_uid: str):
    db = get_db_session()
    pdf_bytes, filename = build_transaction_receipt_pdf(
        db, g.current_customer.id, transaction_uid.strip()
    )
    safe_name = sanitize_filename(filename, "Mockstra_Receipt.pdf").replace('"', "")
    resp = Response(pdf_bytes, status=200, mimetype="application/pdf")
    resp.headers["Content-Disposition"] = f'attachment; filename="{safe_name}"'
    resp.headers["Cache-Control"] = "private, no-store"
    return resp
