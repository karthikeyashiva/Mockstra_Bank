"""Atomic Cash Deposit, Cash Withdrawal, Money Transfer, and Transaction History services."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import uuid

from flask import current_app
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.orm import Session

from app.models.account import CustomerAccount
from app.models.base import utc_now_iso
from app.models.customer import Customer, CustomerDocument, CustomerProfile
from app.models.transaction import (
    Transaction,
    TransactionDenomination,
    TransactionIdempotency,
)
from app.schemas.banking_schema import (
    DepositPayload,
    MoneyTransferPayload,
    VerifyRecipientPayload,
    WithdrawalPayload,
)
from app.security.decorators import get_primary_account
from app.security.hashing import sha256_bytes
from app.services.audit_service import record_audit_log
from app.services.denomination_service import parse_and_calculate_denominations
from app.services.identifier_service import generate_transaction_uid
from app.services.notification_service import create_notification
from app.utils.errors import ApiError
from app.utils.indian_words import format_inr_paise
from app.utils.sqlite_tx import execute_immediate_tx


def mask_email(email: str) -> str:
    """Mask customer email local part while keeping domain readable for transfer confirmation."""
    local, sep, domain = email.strip().partition("@")
    if not sep:
        return "***"
    if len(local) <= 1:
        masked_local = "*"
    elif len(local) == 2:
        masked_local = f"{local[0]}*"
    elif len(local) <= 4:
        masked_local = f"{local[0]}{'*' * (len(local) - 2)}{local[-1]}"
    else:
        masked_local = f"{local[:2]}{'*' * (len(local) - 3)}{local[-1]}"
    return f"{masked_local}@{domain}"


def mask_phone(phone: str | None) -> str | None:
    if not phone:
        return None
    digits = "".join(char for char in phone if char.isdigit())
    if len(digits) < 4:
        return "••••"
    return f"{digits[:2]} •••• ••{digits[-2:]}"


def serialize_transaction(row: Transaction, denom_rows: list[TransactionDenomination] | None = None) -> dict:
    """Serialize Transaction ORM row cleanly matching frontend LedgerTransaction DTO."""
    return {
        "id": row.id,
        "transactionUid": row.transaction_uid,
        "accountId": row.account_id,
        "customerId": row.customer_id,
        "cardId": row.card_id,
        "counterpartyAccountNumber": row.counterparty_account_number,
        "counterpartyIfsc": row.counterparty_ifsc,
        "counterpartyName": row.counterparty_name,
        "transferPairId": row.transfer_pair_id,
        "reversalOfTransactionId": row.reversal_of_transaction_id,
        "txType": row.tx_type,
        "direction": row.direction,
        "amountPaise": int(row.amount_paise),
        "balanceBeforePaise": int(row.balance_before_paise),
        "balanceAfterPaise": int(row.balance_after_paise),
        "amountInWords": row.amount_in_words,
        "channel": row.channel,
        "entryMode": row.entry_mode,
        "valueDate": row.value_date,
        "description": row.description,
        "status": row.status,
        "denominations": (
            [
                {
                    "denominationPaise": int(d.denomination_paise),
                    "noteCount": int(d.note_count),
                    "lineTotalPaise": int(d.line_total_paise),
                }
                for d in denom_rows
            ]
            if denom_rows is not None
            else []
        ),
        "createdAt": row.created_at,
    }


def _check_idempotency(
    session: Session,
    customer_id: int,
    endpoint: str,
    idempotency_key: str | None,
    req_hash: str,
) -> dict | None:
    if not idempotency_key:
        return None
    row = session.execute(
        select(TransactionIdempotency).where(
            TransactionIdempotency.customer_id == customer_id,
            TransactionIdempotency.endpoint == endpoint,
            TransactionIdempotency.idempotency_key == idempotency_key,
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    if row.expires_at and row.expires_at <= utc_now_iso():
        session.delete(row)
        session.flush()
        return None
    if row.request_hash != req_hash:
        raise ApiError(
            "IDEMPOTENCY_CONFLICT",
            "Duplicate submission detected with altered parameters.",
            409,
        )
    return json.loads(row.response_json)


def _save_idempotency(
    session: Session,
    *,
    customer_id: int,
    endpoint: str,
    idempotency_key: str | None,
    req_hash: str,
    result: dict,
    transaction_id: int,
) -> None:
    if not idempotency_key:
        return
    exp_iso = datetime.fromtimestamp(
        datetime.now(timezone.utc).timestamp() + 86400, tz=timezone.utc
    ).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    session.add(
        TransactionIdempotency(
            customer_id=customer_id,
            endpoint=endpoint,
            idempotency_key=idempotency_key,
            request_hash=req_hash,
            response_status=200,
            response_json=json.dumps(result),
            transaction_id=transaction_id,
            expires_at=exp_iso,
        )
    )


def execute_cash_deposit(
    session: Session,
    customer_id: int,
    payload: DepositPayload,
    idempotency_key: str | None = None,
) -> dict:
    """Validate ownership, calculate denomination total on backend, and credit account atomically."""
    account = get_primary_account(session, customer_id, require_active=True)

    # Strict ownership enforcement: a customer may only deposit into their own authorized account
    if (
        payload.targetAccountNumber != account.account_number
        or payload.targetIfscCode != account.mock_ifsc_code
    ):
        raise ApiError(
            "UNAUTHORIZED_ACCOUNT_ACCESS",
            "Target account number or Mock IFSC code does not match your authenticated Mockstra Bank account.",
            403,
        )

    denom_lines, amount_paise, amount_words = parse_and_calculate_denominations(
        payload.denominations, allow_one_rupee=True
    )
    single_max = int(current_app.config.get("SINGLE_DEPOSIT_MAX_PAISE", 50_000_000))
    if amount_paise > single_max:
        raise ApiError(
            "DEPOSIT_LIMIT_EXCEEDED",
            f"Deposit amount exceeds single-transaction limit of {format_inr_paise(single_max)}.",
            400,
        )

    clean_description = payload.description.strip()
    endpoint_tag = "POST:/api/deposit"
    req_hash = sha256_bytes(
        json.dumps(
            {
                "accountNumber": payload.targetAccountNumber,
                "valueDate": payload.valueDate,
                "denom": denom_lines,
                "mode": payload.entryMode,
                "description": clean_description,
            },
            sort_keys=True,
        ).encode("utf-8")
    )
    cached = _check_idempotency(session, customer_id, endpoint_tag, idempotency_key, req_hash)
    if cached is not None:
        return cached

    account_id = account.id

    def _tx(tx_session: Session) -> dict:
        dup = _check_idempotency(tx_session, customer_id, endpoint_tag, idempotency_key, req_hash)
        if dup is not None:
            return dup

        acct = tx_session.execute(
            select(CustomerAccount).where(CustomerAccount.id == account_id)
        ).scalar_one()
        if acct.status != "active":
            raise ApiError("ACCOUNT_DEACTIVATED", "Bank account is deactivated.", 403)

        bal_before = int(acct.balance_paise)
        bal_after = bal_before + amount_paise
        acct.balance_paise = bal_after
        acct.updated_at = utc_now_iso()

        tx_uid = generate_transaction_uid()
        tx_row = Transaction(
            transaction_uid=tx_uid,
            account_id=acct.id,
            customer_id=customer_id,
            tx_type="deposit",
            direction="credit",
            amount_paise=amount_paise,
            balance_before_paise=bal_before,
            balance_after_paise=bal_after,
            amount_in_words=amount_words,
            channel="branch_sim",
            entry_mode=payload.entryMode,
            value_date=payload.valueDate,
            description=clean_description,
            status="completed",
            idempotency_key=idempotency_key,
        )
        tx_session.add(tx_row)
        tx_session.flush()

        for denom_paise, count, line_total in denom_lines:
            tx_session.add(
                TransactionDenomination(
                    transaction_id=tx_row.id,
                    denomination_paise=denom_paise,
                    note_count=count,
                    line_total_paise=line_total,
                )
            )

        create_notification(
            tx_session,
            customer_id=customer_id,
            event_type="deposit_completed",
            title="Cash Deposit Completed",
            message=f"{format_inr_paise(amount_paise)} deposited into account {acct.account_number}. Balance: {format_inr_paise(bal_after)}.",
            related_entity_type="transaction",
            related_entity_id=tx_uid,
        )
        record_audit_log(
            tx_session,
            customer_id=customer_id,
            action="cash_deposit_completed",
            entity_type="transaction",
            entity_id=tx_uid,
            metadata={"amountPaise": amount_paise, "entryMode": payload.entryMode},
        )
        tx_session.flush()

        denom_models = [
            TransactionDenomination(
                transaction_id=tx_row.id,
                denomination_paise=d,
                note_count=c,
                line_total_paise=lt,
            )
            for d, c, lt in denom_lines
        ]
        result = serialize_transaction(tx_row, denom_models)
        _save_idempotency(
            tx_session,
            customer_id=customer_id,
            endpoint=endpoint_tag,
            idempotency_key=idempotency_key,
            req_hash=req_hash,
            result=result,
            transaction_id=tx_row.id,
        )
        return result

    return execute_immediate_tx(session, _tx)


def execute_cash_withdrawal(
    session: Session,
    customer_id: int,
    payload: WithdrawalPayload,
    idempotency_key: str | None = None,
) -> dict:
    """Validate balance, ownership, limits, and debit customer account atomically."""
    account = get_primary_account(session, customer_id, require_active=True)

    if (
        payload.accountNumber != account.account_number
        or payload.mockIfscCode != account.mock_ifsc_code
    ):
        raise ApiError(
            "UNAUTHORIZED_ACCOUNT_ACCESS",
            "Account number or Mock IFSC code does not match your authenticated account.",
            403,
        )

    denom_lines, amount_paise, amount_words = parse_and_calculate_denominations(
        payload.denominations, allow_one_rupee=True
    )
    single_max = int(current_app.config.get("SINGLE_WITHDRAWAL_MAX_PAISE", 10_000_000))
    if amount_paise > single_max:
        raise ApiError(
            "WITHDRAWAL_LIMIT_EXCEEDED",
            f"Withdrawal exceeds single-transaction limit of {format_inr_paise(single_max)}.",
            400,
        )

    clean_description = payload.description.strip()
    endpoint_tag = "POST:/api/withdraw"
    req_hash = sha256_bytes(
        json.dumps(
            {
                "accountNumber": payload.accountNumber,
                "valueDate": payload.valueDate,
                "denom": denom_lines,
                "mode": payload.entryMode,
                "description": clean_description,
            },
            sort_keys=True,
        ).encode("utf-8")
    )
    cached = _check_idempotency(session, customer_id, endpoint_tag, idempotency_key, req_hash)
    if cached is not None:
        return cached

    account_id = account.id

    def _tx(tx_session: Session) -> dict:
        dup = _check_idempotency(tx_session, customer_id, endpoint_tag, idempotency_key, req_hash)
        if dup is not None:
            return dup

        acct = tx_session.execute(
            select(CustomerAccount).where(CustomerAccount.id == account_id)
        ).scalar_one()
        if acct.status != "active":
            raise ApiError("ACCOUNT_DEACTIVATED", "Bank account is deactivated.", 403)

        bal_before = int(acct.balance_paise)
        if bal_before < amount_paise:
            raise ApiError(
                "INSUFFICIENT_FUNDS",
                f"Insufficient funds. Available balance is {format_inr_paise(bal_before)}.",
                400,
            )

        today_utc_start = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00.000Z")
        withdrawn_by_vdate = (
            tx_session.execute(
                select(func.coalesce(func.sum(Transaction.amount_paise), 0)).where(
                    Transaction.account_id == acct.id,
                    Transaction.tx_type.in_(["withdrawal", "atm_withdrawal"]),
                    Transaction.value_date == payload.valueDate,
                    Transaction.status == "completed",
                )
            ).scalar_one()
            or 0
        )
        withdrawn_created_today = (
            tx_session.execute(
                select(func.coalesce(func.sum(Transaction.amount_paise), 0)).where(
                    Transaction.account_id == acct.id,
                    Transaction.tx_type.in_(["withdrawal", "atm_withdrawal"]),
                    Transaction.created_at >= today_utc_start,
                    Transaction.status == "completed",
                )
            ).scalar_one()
            or 0
        )
        withdrawn_today = max(int(withdrawn_by_vdate), int(withdrawn_created_today))
        if withdrawn_today + amount_paise > int(acct.daily_withdrawal_limit_paise):
            raise ApiError(
                "DAILY_WITHDRAWAL_LIMIT_EXCEEDED",
                f"Withdrawal would exceed daily limit of {format_inr_paise(int(acct.daily_withdrawal_limit_paise))}.",
                400,
            )

        bal_after = bal_before - amount_paise
        acct.balance_paise = bal_after
        acct.updated_at = utc_now_iso()

        tx_uid = generate_transaction_uid()
        tx_row = Transaction(
            transaction_uid=tx_uid,
            account_id=acct.id,
            customer_id=customer_id,
            tx_type="withdrawal",
            direction="debit",
            amount_paise=amount_paise,
            balance_before_paise=bal_before,
            balance_after_paise=bal_after,
            amount_in_words=amount_words,
            channel="branch_sim",
            entry_mode=payload.entryMode,
            value_date=payload.valueDate,
            description=clean_description,
            status="completed",
            idempotency_key=idempotency_key,
        )
        tx_session.add(tx_row)
        tx_session.flush()

        for denom_paise, count, line_total in denom_lines:
            tx_session.add(
                TransactionDenomination(
                    transaction_id=tx_row.id,
                    denomination_paise=denom_paise,
                    note_count=count,
                    line_total_paise=line_total,
                )
            )

        create_notification(
            tx_session,
            customer_id=customer_id,
            event_type="withdrawal_completed",
            title="Cash Withdrawal Completed",
            message=f"{format_inr_paise(amount_paise)} withdrawn from account {acct.account_number}. Balance: {format_inr_paise(bal_after)}.",
            related_entity_type="transaction",
            related_entity_id=tx_uid,
        )
        record_audit_log(
            tx_session,
            customer_id=customer_id,
            action="cash_withdrawal_completed",
            entity_type="transaction",
            entity_id=tx_uid,
            metadata={"amountPaise": amount_paise, "entryMode": payload.entryMode},
        )
        tx_session.flush()

        denom_models = [
            TransactionDenomination(
                transaction_id=tx_row.id,
                denomination_paise=d,
                note_count=c,
                line_total_paise=lt,
            )
            for d, c, lt in denom_lines
        ]
        result = serialize_transaction(tx_row, denom_models)
        _save_idempotency(
            tx_session,
            customer_id=customer_id,
            endpoint=endpoint_tag,
            idempotency_key=idempotency_key,
            req_hash=req_hash,
            result=result,
            transaction_id=tx_row.id,
        )
        return result

    return execute_immediate_tx(session, _tx)


def verify_transfer_recipient(
    session: Session, sender_customer_id: int, payload: VerifyRecipientPayload
) -> dict:
    """Delegate recipient verification to the dedicated privacy-safe transfer service."""
    from app.services.transfer_service import (
        verify_transfer_recipient as _verify_transfer_recipient,
    )

    return _verify_transfer_recipient(session, sender_customer_id, payload)


def execute_money_transfer(
    session: Session,
    sender_customer_id: int,
    payload: MoneyTransferPayload,
    idempotency_key: str | None = None,
) -> dict:
    """Delegate internal money transfers to the dedicated transfer service."""
    from app.services.transfer_service import (
        execute_money_transfer as _execute_money_transfer,
    )

    return _execute_money_transfer(
        session,
        sender_customer_id,
        payload,
        idempotency_key=idempotency_key,
    )


def list_transactions_history(
    session: Session,
    customer_id: int,
    *,
    tx_type: str | None = None,
    tx_types: list[str] | None = None,
    search: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    sort_by: str = "created_at",
    sort_dir: str = "desc",
    page: int = 1,
    page_size: int = 20,
) -> dict:
    """List searchable, sortable, filterable committed transactions for a customer."""
    base_where = [Transaction.customer_id == customer_id]
    if tx_types:
        base_where.append(Transaction.tx_type.in_(tx_types))
    elif tx_type and tx_type != "all":
        base_where.append(Transaction.tx_type == tx_type)

    if date_from:
        base_where.append(Transaction.value_date >= date_from)
    if date_to:
        base_where.append(Transaction.value_date <= date_to)

    if search and search.strip():
        q = f"%{search.strip()}%"
        base_where.append(
            or_(
                Transaction.transaction_uid.ilike(q),
                Transaction.description.ilike(q),
                Transaction.counterparty_name.ilike(q),
                Transaction.counterparty_account_number.ilike(q),
            )
        )

    total_count = (
        session.execute(select(func.count(Transaction.id)).where(*base_where)).scalar_one() or 0
    )

    sort_col = {
        "created_at": Transaction.created_at,
        "value_date": Transaction.value_date,
        "amount": Transaction.amount_paise,
        "tx_type": Transaction.tx_type,
    }.get(sort_by, Transaction.created_at)
    order_expr = asc(sort_col) if sort_dir == "asc" else desc(sort_col)

    page = max(1, page)
    page_size = min(100, max(1, page_size))
    offset = (page - 1) * page_size

    rows = (
        session.execute(
            select(Transaction)
            .where(*base_where)
            .order_by(order_expr, desc(Transaction.id))
            .offset(offset)
            .limit(page_size)
        )
        .scalars()
        .all()
    )

    return {
        "items": [serialize_transaction(r) for r in rows],
        "total": int(total_count),
        "page": page,
        "pageSize": page_size,
        "totalPages": max(1, (int(total_count) + page_size - 1) // page_size),
    }


def get_transaction_detail(session: Session, customer_id: int, transaction_uid: str) -> dict:
    """Retrieve a single authorized transaction with its denomination breakdown."""
    row = session.execute(
        select(Transaction).where(
            Transaction.transaction_uid == transaction_uid,
            Transaction.customer_id == customer_id,
        )
    ).scalar_one_or_none()
    if row is None:
        raise ApiError("TRANSACTION_NOT_FOUND", "Transaction record was not found.", 404)
    denoms = (
        session.execute(
            select(TransactionDenomination)
            .where(TransactionDenomination.transaction_id == row.id)
            .order_by(TransactionDenomination.denomination_paise.desc())
        )
        .scalars()
        .all()
    )
    return serialize_transaction(row, list(denoms))
