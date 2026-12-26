"""Dedicated Money Transfer service with privacy-safe beneficiary lookup and manual-amount atomic transfers."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import uuid
from typing import Any

from flask import current_app
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.account import CustomerAccount
from app.models.base import utc_now_iso
from app.models.customer import Customer, CustomerProfile
from app.models.transaction import (
    Transaction,
    TransactionDenomination,
    TransactionIdempotency,
)
from app.schemas.banking_schema import (
    MoneyTransferPayload,
    VerifyRecipientPayload,
    _parse_rupees_to_paise,
)
from app.security.decorators import get_primary_account
from app.security.hashing import sha256_bytes
from app.services.audit_service import record_audit_log
from app.services.denomination_service import parse_and_calculate_denominations
from app.services.identifier_service import generate_transaction_uid
from app.services.notification_service import create_notification
from app.services.transaction_service import mask_email, serialize_transaction
from app.utils.errors import ApiError
from app.utils.indian_words import format_inr_paise, paise_to_indian_words
from app.utils.sqlite_tx import execute_immediate_tx


def mask_account_number(account_number: str) -> str:
    """Mask an account number leaving only the trailing 4 digits visible."""
    digits = "".join(ch for ch in (account_number or "") if ch.isdigit())
    if len(digits) < 4:
        return "•••• •••• •••• ••••"
    return f"•••• •••• •••• {digits[-4:]}"


def _build_full_name(profile: CustomerProfile) -> str:
    return " ".join(
        p
        for p in [profile.first_name, profile.middle_name or "", profile.last_name]
        if p.strip()
    )


def _check_transfer_idempotency(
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


def _save_transfer_idempotency(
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


def verify_transfer_recipient(
    session: Session, sender_customer_id: int, payload: VerifyRecipientPayload
) -> dict:
    """Verify beneficiary Account Number + Mock IFSC on the same DB record without exposing private PII."""
    sender_account = get_primary_account(session, sender_customer_id, require_active=True)
    if payload.accountNumber == sender_account.account_number:
        raise ApiError(
            "SELF_TRANSFER_NOT_ALLOWED",
            "Cannot transfer money to your own account number.",
            400,
        )

    rec_acct = session.execute(
        select(CustomerAccount).where(
            CustomerAccount.account_number == payload.accountNumber,
            CustomerAccount.mock_ifsc_code == payload.mockIfscCode,
        )
    ).scalar_one_or_none()
    if rec_acct is None:
        raise ApiError(
            "RECIPIENT_NOT_FOUND",
            "No Mockstra Bank account matches that 16-digit Account Number and Mock IFSC code.",
            404,
        )

    rec_customer = session.execute(
        select(Customer).where(Customer.id == rec_acct.customer_id, Customer.is_active == 1)
    ).scalar_one_or_none()
    rec_profile = session.execute(
        select(CustomerProfile).where(CustomerProfile.customer_id == rec_acct.customer_id)
    ).scalar_one_or_none()
    if rec_customer is None or rec_profile is None:
        raise ApiError("RECIPIENT_NOT_FOUND", "Recipient profile is unavailable.", 404)

    return {
        "maskedAccountNumber": mask_account_number(rec_acct.account_number),
        "accountLast4": rec_acct.account_number[-4:],
        "mockIfscCode": rec_acct.mock_ifsc_code,
        "recipientName": _build_full_name(rec_profile),
        "recipientEmailMasked": mask_email(rec_customer.email),
        "accountStatus": rec_acct.status,
        "verified": rec_acct.status == "active",
    }


def _resolve_transfer_amount(
    payload: MoneyTransferPayload,
) -> tuple[int, str, list[tuple[int, int, int]]]:
    """Resolve exact integer paise from manual amount first; fallback to optional denominations."""
    if payload.amountPaise is not None:
        amount_paise = int(payload.amountPaise)
        if amount_paise <= 0:
            raise ApiError("ZERO_AMOUNT", "Transfer amount must be greater than ₹0.00.", 400)
        return amount_paise, paise_to_indian_words(amount_paise), []

    if payload.denominations is not None:
        lines, total_paise, words = parse_and_calculate_denominations(
            payload.denominations, allow_one_rupee=True
        )
        return total_paise, words, lines

    raise ApiError("ZERO_AMOUNT", "Transfer amount must be greater than ₹0.00.", 400)


def execute_money_transfer(
    session: Session,
    sender_customer_id: int,
    payload: MoneyTransferPayload,
    idempotency_key: str | None = None,
) -> dict:
    """Atomically debit sender and credit beneficiary with linked ledger entries and notifications."""
    sender_account = get_primary_account(session, sender_customer_id, require_active=True)
    if payload.recipientAccountNumber == sender_account.account_number:
        raise ApiError(
            "SELF_TRANSFER_NOT_ALLOWED",
            "Cannot transfer money to your own account number.",
            400,
        )

    amount_paise, amount_words, denom_lines = _resolve_transfer_amount(payload)
    single_max = int(current_app.config.get("SINGLE_TRANSFER_MAX_PAISE", 25_000_000))
    if amount_paise > single_max:
        raise ApiError(
            "TRANSFER_LIMIT_EXCEEDED",
            f"Transfer amount exceeds single-transfer limit of {format_inr_paise(single_max)}.",
            400,
        )

    clean_desc = (payload.description or "").strip()
    endpoint_tag = "POST:/api/transfer"
    req_hash = sha256_bytes(
        json.dumps(
            {
                "recipientAccount": payload.recipientAccountNumber,
                "recipientIfsc": payload.recipientIfscCode,
                "valueDate": payload.valueDate,
                "amountPaise": amount_paise,
                "description": clean_desc,
                "denom": denom_lines,
            },
            sort_keys=True,
        ).encode("utf-8")
    )

    # Check idempotency before recipient status checks so network retries return the cached receipt cleanly.
    cached = _check_transfer_idempotency(
        session, sender_customer_id, endpoint_tag, idempotency_key, req_hash
    )
    if cached is not None:
        return cached

    rec_acct_lookup = session.execute(
        select(CustomerAccount).where(
            CustomerAccount.account_number == payload.recipientAccountNumber,
            CustomerAccount.mock_ifsc_code == payload.recipientIfscCode,
        )
    ).scalar_one_or_none()
    if rec_acct_lookup is None:
        raise ApiError(
            "RECIPIENT_NOT_FOUND",
            "No Mockstra Bank account matches that 16-digit Account Number and Mock IFSC code.",
            404,
        )

    rec_customer = session.execute(
        select(Customer).where(Customer.id == rec_acct_lookup.customer_id, Customer.is_active == 1)
    ).scalar_one_or_none()
    if rec_customer is None:
        raise ApiError("RECIPIENT_NOT_FOUND", "Recipient profile is unavailable.", 404)

    if rec_acct_lookup.status != "active":
        raise ApiError(
            "RECIPIENT_ACCOUNT_INACTIVE",
            "Recipient account is deactivated and cannot receive transfers.",
            400,
        )

    if (
        sender_account.currency != "INR"
        or rec_acct_lookup.currency != "INR"
        or sender_account.currency != rec_acct_lookup.currency
    ):
        raise ApiError(
            "CURRENCY_MISMATCH",
            "Both accounts must share compatible INR currency.",
            400,
        )

    sender_profile = session.execute(
        select(CustomerProfile).where(CustomerProfile.customer_id == sender_customer_id)
    ).scalar_one()
    rec_profile = session.execute(
        select(CustomerProfile).where(CustomerProfile.customer_id == rec_acct_lookup.customer_id)
    ).scalar_one()
    sender_full_name = _build_full_name(sender_profile)
    rec_full_name = _build_full_name(rec_profile)

    sender_account_id = sender_account.id
    recipient_account_id = rec_acct_lookup.id
    recipient_customer_id = rec_acct_lookup.customer_id

    def _tx(tx_session: Session) -> dict:
        dup = _check_transfer_idempotency(
            tx_session, sender_customer_id, endpoint_tag, idempotency_key, req_hash
        )
        if dup is not None:
            return dup

        s_acct = tx_session.execute(
            select(CustomerAccount).where(CustomerAccount.id == sender_account_id)
        ).scalar_one()
        r_acct = tx_session.execute(
            select(CustomerAccount).where(CustomerAccount.id == recipient_account_id)
        ).scalar_one()

        if s_acct.id == r_acct.id:
            raise ApiError(
                "SELF_TRANSFER_NOT_ALLOWED",
                "Cannot transfer money to your own account number.",
                400,
            )
        if s_acct.status != "active":
            raise ApiError("ACCOUNT_DEACTIVATED", "Sender account is deactivated.", 403)
        if r_acct.status != "active":
            raise ApiError("RECIPIENT_ACCOUNT_INACTIVE", "Recipient account is deactivated.", 400)
        if s_acct.currency != "INR" or r_acct.currency != "INR":
            raise ApiError("CURRENCY_MISMATCH", "Both accounts must use INR currency.", 400)

        s_before = int(s_acct.balance_paise)
        if s_before < amount_paise:
            raise ApiError(
                "INSUFFICIENT_FUNDS",
                f"Insufficient funds. Available balance is {format_inr_paise(s_before)}.",
                400,
            )

        today_utc_start = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00.000Z")
        sent_by_vdate = (
            tx_session.execute(
                select(func.coalesce(func.sum(Transaction.amount_paise), 0)).where(
                    Transaction.account_id == s_acct.id,
                    Transaction.tx_type == "transfer_sent",
                    Transaction.value_date == payload.valueDate,
                    Transaction.status == "completed",
                )
            ).scalar_one()
            or 0
        )
        sent_created_today = (
            tx_session.execute(
                select(func.coalesce(func.sum(Transaction.amount_paise), 0)).where(
                    Transaction.account_id == s_acct.id,
                    Transaction.tx_type == "transfer_sent",
                    Transaction.created_at >= today_utc_start,
                    Transaction.status == "completed",
                )
            ).scalar_one()
            or 0
        )
        sent_today = max(int(sent_by_vdate), int(sent_created_today))
        if sent_today + amount_paise > int(s_acct.daily_transfer_limit_paise):
            raise ApiError(
                "DAILY_TRANSFER_LIMIT_EXCEEDED",
                f"Transfer would exceed daily limit of {format_inr_paise(int(s_acct.daily_transfer_limit_paise))}.",
                400,
            )

        now = utc_now_iso()
        s_after = s_before - amount_paise
        r_before = int(r_acct.balance_paise)
        r_after = r_before + amount_paise

        s_acct.balance_paise = s_after
        s_acct.updated_at = now
        r_acct.balance_paise = r_after
        r_acct.updated_at = now

        pair_id = f"MTP{uuid.uuid4().hex[:14].upper()}"
        s_tx_uid = generate_transaction_uid()
        r_tx_uid = generate_transaction_uid()
        masked_sender = mask_account_number(s_acct.account_number)
        masked_rec = mask_account_number(r_acct.account_number)

        s_tx = Transaction(
            transaction_uid=s_tx_uid,
            account_id=s_acct.id,
            customer_id=sender_customer_id,
            counterparty_account_id=r_acct.id,
            counterparty_account_number=masked_rec,
            counterparty_ifsc=r_acct.mock_ifsc_code,
            counterparty_name=rec_full_name,
            transfer_pair_id=pair_id,
            tx_type="transfer_sent",
            direction="debit",
            amount_paise=amount_paise,
            balance_before_paise=s_before,
            balance_after_paise=s_after,
            amount_in_words=amount_words,
            channel="online_transfer",
            entry_mode="manual",
            value_date=payload.valueDate,
            description=clean_desc,
            status="completed",
            idempotency_key=idempotency_key,
        )
        r_tx = Transaction(
            transaction_uid=r_tx_uid,
            account_id=r_acct.id,
            customer_id=recipient_customer_id,
            counterparty_account_id=s_acct.id,
            counterparty_account_number=masked_sender,
            counterparty_ifsc=s_acct.mock_ifsc_code,
            counterparty_name=sender_full_name,
            transfer_pair_id=pair_id,
            tx_type="transfer_received",
            direction="credit",
            amount_paise=amount_paise,
            balance_before_paise=r_before,
            balance_after_paise=r_after,
            amount_in_words=amount_words,
            channel="online_transfer",
            entry_mode="manual",
            value_date=payload.valueDate,
            description=clean_desc,
            status="completed",
        )
        tx_session.add(s_tx)
        tx_session.add(r_tx)
        tx_session.flush()

        for denom_paise, count, line_total in denom_lines:
            tx_session.add(
                TransactionDenomination(
                    transaction_id=s_tx.id,
                    denomination_paise=denom_paise,
                    note_count=count,
                    line_total_paise=line_total,
                )
            )

        formatted_amount = format_inr_paise(amount_paise)
        create_notification(
            tx_session,
            customer_id=sender_customer_id,
            event_type="transfer_sent",
            title="Money Transfer Sent",
            message=f"Your account has been debited by {formatted_amount} for a transfer to {rec_full_name}.",
            related_entity_type="transaction",
            related_entity_id=s_tx_uid,
        )
        create_notification(
            tx_session,
            customer_id=recipient_customer_id,
            event_type="transfer_received",
            title="Money Received",
            message=f"Your account has been credited by {formatted_amount} from {sender_full_name}.",
            related_entity_type="transaction",
            related_entity_id=r_tx_uid,
        )
        record_audit_log(
            tx_session,
            customer_id=sender_customer_id,
            action="money_transfer_completed",
            entity_type="transaction",
            entity_id=s_tx_uid,
            metadata={
                "transferPairId": pair_id,
                "maskedBeneficiaryAccount": masked_rec,
                "beneficiaryIfsc": r_acct.mock_ifsc_code,
                "amountPaise": amount_paise,
            },
        )
        tx_session.flush()

        denom_models = [
            TransactionDenomination(
                transaction_id=s_tx.id,
                denomination_paise=d,
                note_count=c,
                line_total_paise=lt,
            )
            for d, c, lt in denom_lines
        ]
        result = {
            **serialize_transaction(s_tx, denom_models),
            "maskedSenderAccount": masked_sender,
            "maskedBeneficiaryAccount": masked_rec,
            "senderName": sender_full_name,
            "beneficiaryName": rec_full_name,
        }
        _save_transfer_idempotency(
            tx_session,
            customer_id=sender_customer_id,
            endpoint=endpoint_tag,
            idempotency_key=idempotency_key,
            req_hash=req_hash,
            result=result,
            transaction_id=s_tx.id,
        )
        return result

    return execute_immediate_tx(session, _tx)
