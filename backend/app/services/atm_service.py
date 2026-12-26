"""ATM card eligibility, 3-strike PIN verification, and transactional ATM operations."""

from __future__ import annotations

import base64
from datetime import date, datetime, timezone
import hashlib
import hmac
import json
import secrets

from flask import current_app, request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.account import CustomerAccount
from app.models.base import utc_now_iso
from app.models.card import Card, CardSecurityAttempt
from app.models.customer import Customer, CustomerProfile
from app.models.transaction import (
    CustomerBalanceEnquiry,
    Transaction,
    TransactionDenomination,
    TransactionIdempotency,
)
from app.schemas.banking_schema import AtmTransactionPayload, AtmVerifyPinPayload
from app.security.decorators import get_primary_account
from app.security.hashing import sha256_bytes, verify_pin
from app.services.audit_service import record_audit_log
from app.services.card_service import compute_card_status_counts, serialize_card
from app.services.denomination_service import parse_and_calculate_denominations
from app.services.identifier_service import generate_enquiry_uid, generate_transaction_uid
from app.services.notification_service import create_notification
from app.services.transaction_service import serialize_transaction
from app.utils.errors import ApiError
from app.utils.indian_words import format_inr_paise, paise_to_indian_words
from app.utils.sqlite_tx import execute_immediate_tx

ELIGIBLE_ATM_CARD_CATEGORIES = ("debit", "credit")
ATM_SESSION_TTL_SECONDS = 600


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64u_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _issue_atm_token(customer_id: int, card_id: int, pin_hash: str) -> tuple[str, int]:
    exp = int(datetime.now(timezone.utc).timestamp()) + ATM_SESSION_TTL_SECONDS
    payload = {
        "cid": customer_id,
        "cardId": card_id,
        "pfp": hashlib.sha256(pin_hash.encode("utf-8")).hexdigest()[:12],
        "exp": exp,
        "nonce": secrets.token_hex(8),
    }
    raw_body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    sig = hmac.new(
        current_app.config["SECRET_KEY"].encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).digest()
    return f"{_b64u_encode(raw_body)}.{_b64u_encode(sig)}", ATM_SESSION_TTL_SECONDS


def verify_atm_token(token: str, customer_id: int, card: Card) -> None:
    parts = (token or "").split(".")
    if len(parts) != 2:
        raise ApiError("ATM_SESSION_INVALID", "Invalid ATM session. Please re-enter your card PIN.", 401)
    try:
        raw_body = _b64u_decode(parts[0])
        provided_sig = _b64u_decode(parts[1])
        expected_sig = hmac.new(
            current_app.config["SECRET_KEY"].encode("utf-8"),
            raw_body,
            hashlib.sha256,
        ).digest()
        if not hmac.compare_digest(provided_sig, expected_sig):
            raise ValueError("bad sig")
        data = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise ApiError("ATM_SESSION_INVALID", "Invalid or expired ATM session. Verify PIN again.", 401)

    now_ts = int(datetime.now(timezone.utc).timestamp())
    expected_pfp = hashlib.sha256(card.pin_hash.encode("utf-8")).hexdigest()[:12]
    if (
        int(data.get("exp", 0)) < now_ts
        or int(data.get("cid", 0)) != customer_id
        or int(data.get("cardId", 0)) != card.id
        or data.get("pfp") != expected_pfp
    ):
        raise ApiError("ATM_SESSION_EXPIRED", "ATM PIN session expired or invalidated. Re-enter PIN.", 401)


def get_eligible_atm_cards(session: Session, customer_id: int) -> dict:
    """Return active eligible ATM cards (never presenting an ordinary savings account as a card)."""
    account = get_primary_account(session, customer_id, require_active=False)
    cards = (
        session.execute(
            select(Card)
            .where(Card.customer_id == customer_id)
            .order_by(Card.created_at.desc(), Card.id.desc())
        )
        .scalars()
        .all()
    )
    counts = compute_card_status_counts(cards)

    eligible = [
        {
            **serialize_card(c),
            "cashAdvanceEnabled": c.card_category == "credit",
        }
        for c in cards
        if c.status == "active" and c.card_category in ELIGIBLE_ATM_CARD_CATEGORIES
    ]

    return {
        "eligibleCards": eligible,
        "activeCardsCount": counts["active"],
        "deactivatedCardsCount": counts["deactivatedTotal"],
        "blockedPinCardsCount": counts["blockedPin"],
        "deactivatedOnlyCardsCount": counts["deactivatedOnly"],
        "accountStatus": account.status,
    }


def verify_atm_card_pin(session: Session, customer_id: int, payload: AtmVerifyPinPayload) -> dict:
    """Verify 4-digit ATM card PIN atomically under BEGIN IMMEDIATE with 3-strike lock on THAT selected card."""

    def _verify_tx(tx_session: Session) -> tuple[dict | None, ApiError | None]:
        get_primary_account(tx_session, customer_id, require_active=True)
        customer = tx_session.execute(select(Customer).where(Customer.id == customer_id)).scalar_one()
        profile = tx_session.execute(
            select(CustomerProfile).where(CustomerProfile.customer_id == customer_id)
        ).scalar_one()

        card = tx_session.execute(
            select(Card).where(Card.id == payload.cardId, Card.customer_id == customer_id)
        ).scalar_one_or_none()
        if card is None:
            return None, ApiError("CARD_NOT_FOUND", "Selected ATM card was not found.", 404)

        if card.card_category not in ELIGIBLE_ATM_CARD_CATEGORIES:
            return None, ApiError(
                "CARD_NOT_ATM_ELIGIBLE",
                "Only active Debit or Cash-Advance-enabled Credit cards can be used at the ATM.",
                400,
            )

        if card.status == "blocked_pin":
            tx_session.add(
                CardSecurityAttempt(
                    card_id=card.id,
                    customer_id=customer_id,
                    attempt_type="atm_pin_verify",
                    success=0,
                    failure_count_after=int(card.consecutive_pin_failures),
                    ip_address=request.remote_addr if request else None,
                    user_agent=(request.headers.get("User-Agent", "")[:250] if request else None),
                )
            )
            record_audit_log(
                tx_session,
                customer_id=customer_id,
                action="atm_pin_blocked_rejected",
                entity_type="card",
                entity_id=card.card_uid,
                metadata={"failureCount": int(card.consecutive_pin_failures)},
            )
            return None, ApiError(
                "CARD_BLOCKED_PIN",
                "This card was blocked after 3 incorrect PIN attempts. Reactivate it in Cards Management.",
                403,
                details={"cardBlocked": True, "attemptsRemaining": 0},
            )
        if card.status != "active":
            return None, ApiError(
                "CARD_DEACTIVATED",
                "Selected card is currently deactivated. Reactivate it before using the ATM.",
                403,
            )

        if not verify_pin(card.pin_hash, payload.pin):
            card.consecutive_pin_failures += 1
            failures = int(card.consecutive_pin_failures)
            blocked_now = failures >= 3
            if blocked_now:
                card.status = "blocked_pin"
                card.blocked_at = utc_now_iso()
                card.updated_at = card.blocked_at

            tx_session.add(
                CardSecurityAttempt(
                    card_id=card.id,
                    customer_id=customer_id,
                    attempt_type="atm_pin_verify",
                    success=0,
                    failure_count_after=failures,
                    ip_address=request.remote_addr if request else None,
                    user_agent=(request.headers.get("User-Agent", "")[:250] if request else None),
                )
            )

            if blocked_now:
                create_notification(
                    tx_session,
                    customer_id=customer_id,
                    event_type="security_warning",
                    title="ATM Card Blocked — Wrong PIN",
                    message=f"Your {card.card_category.title()} Card ({card.masked_number}) was blocked after 3 consecutive wrong ATM PIN attempts. Other cards and your bank account remain active.",
                    related_entity_type="card",
                    related_entity_id=card.card_uid,
                )
                record_audit_log(
                    tx_session,
                    customer_id=customer_id,
                    action="atm_card_blocked_pin",
                    entity_type="card",
                    entity_id=card.card_uid,
                    metadata={"failureCount": failures},
                )
                return None, ApiError(
                    "CARD_PIN_BLOCKED",
                    "Incorrect PIN. This card is now blocked after 3 consecutive failed attempts. Reactivate it via Cards Management.",
                    403,
                    details={"cardBlocked": True, "attemptsRemaining": 0},
                )

            remaining = max(0, 3 - failures)
            record_audit_log(
                tx_session,
                customer_id=customer_id,
                action="atm_pin_failed",
                entity_type="card",
                entity_id=card.card_uid,
                metadata={"attemptsRemaining": remaining},
            )
            return None, ApiError(
                "INVALID_ATM_PIN",
                f"Incorrect ATM PIN. {remaining} attempt(s) remaining before this card is blocked.",
                401,
                details={"cardBlocked": False, "attemptsRemaining": remaining},
            )

        card.consecutive_pin_failures = 0
        card.updated_at = utc_now_iso()
        tx_session.add(
            CardSecurityAttempt(
                card_id=card.id,
                customer_id=customer_id,
                attempt_type="atm_pin_verify",
                success=1,
                failure_count_after=0,
                ip_address=request.remote_addr if request else None,
                user_agent=(request.headers.get("User-Agent", "")[:250] if request else None),
            )
        )
        record_audit_log(
            tx_session,
            customer_id=customer_id,
            action="atm_pin_verified",
            entity_type="card",
            entity_id=card.card_uid,
        )

        atm_token, _expires_in = _issue_atm_token(customer_id, card.id, card.pin_hash)
        full_name = " ".join(
            p for p in [profile.first_name, profile.middle_name or "", profile.last_name] if p.strip()
        )
        return (
            {
                "verified": True,
                "cardId": card.id,
                "cardBlocked": False,
                "attemptsRemaining": 3,
                "atmSessionToken": atm_token,
                "cardholderName": full_name,
                "cardholderEmail": customer.email,
                "message": "ATM PIN verified.",
            },
            None,
        )

    ok_res, err = execute_immediate_tx(session, _verify_tx)
    if err is not None:
        raise err
    assert ok_res is not None
    return ok_res


def _check_card_daily_atm_spend(session: Session, card_id: int, value_date: str) -> int:
    spent = (
        session.execute(
            select(func.coalesce(func.sum(Transaction.amount_paise), 0)).where(
                Transaction.card_id == card_id,
                Transaction.tx_type == "atm_withdrawal",
                Transaction.value_date == value_date,
                Transaction.status == "completed",
            )
        ).scalar_one()
        or 0
    )
    return int(spent)


def execute_atm_transaction(
    session: Session,
    customer_id: int,
    payload: AtmTransactionPayload,
    idempotency_key: str | None = None,
) -> dict:
    """Execute verified ATM Deposit, ATM Withdrawal, or Balance Enquiry."""
    account = get_primary_account(session, customer_id, require_active=True)
    card = session.execute(
        select(Card).where(Card.id == payload.cardId, Card.customer_id == customer_id)
    ).scalar_one_or_none()
    if card is None:
        raise ApiError("CARD_NOT_FOUND", "Selected ATM card was not found.", 404)
    if card.status != "active":
        raise ApiError("CARD_NOT_ACTIVE", "Selected ATM card is deactivated or blocked.", 403)

    verify_atm_token(payload.atmSessionToken, customer_id, card)
    today_iso = date.today().isoformat()

    if payload.transactionType == "balance_enquiry":
        def _enq_tx(tx_session: Session) -> dict:
            acct = tx_session.execute(
                select(CustomerAccount).where(CustomerAccount.id == account.id)
            ).scalar_one()
            fresh_card = tx_session.execute(select(Card).where(Card.id == card.id)).scalar_one()
            if acct.status != "active":
                raise ApiError("ACCOUNT_DEACTIVATED", "Account is deactivated.", 403)
            if fresh_card.status != "active":
                raise ApiError("CARD_NOT_ACTIVE", "Selected ATM card is deactivated or blocked.", 403)
            enq_uid = generate_enquiry_uid()
            enquiry = CustomerBalanceEnquiry(
                enquiry_uid=enq_uid,
                customer_id=customer_id,
                account_id=acct.id,
                card_id=card.id,
                balance_snapshot_paise=int(acct.balance_paise),
            )
            tx_session.add(enquiry)
            record_audit_log(
                tx_session,
                customer_id=customer_id,
                action="atm_balance_enquiry",
                entity_type="customer_balance_enquiry",
                entity_id=enq_uid,
                metadata={"cardUid": card.card_uid},
            )
            return {
                "transactionType": "balance_enquiry",
                "balancePaise": int(acct.balance_paise),
                "transaction": None,
                "enquiryUid": enq_uid,
                "receiptAvailable": False,
                "receiptUrl": None,
                "message": "Balance enquiry completed.",
            }

        return execute_immediate_tx(session, _enq_tx)

    # ATM Deposit or Withdrawal
    denom_lines: list[tuple[int, int, int]] = []
    if payload.denominations is not None:
        denom_lines, amount_paise, amount_words = parse_and_calculate_denominations(
            payload.denominations, allow_one_rupee=True
        )
    elif payload.amountPaise is not None and payload.amountPaise > 0:
        amount_paise = int(payload.amountPaise)
        amount_words = paise_to_indian_words(amount_paise)
    else:
        raise ApiError(
            "AMOUNT_REQUIRED",
            "Enter a valid positive amount or cash denominations for the ATM transaction.",
            400,
        )

    single_limit = int(current_app.config.get("SINGLE_ATM_MAX_PAISE", 5_000_000))
    if amount_paise > single_limit:
        raise ApiError(
            "ATM_LIMIT_EXCEEDED",
            f"Amount exceeds single ATM transaction limit of {format_inr_paise(single_limit)}.",
            400,
        )

    endpoint_tag = f"POST:/api/atm/transaction:{payload.transactionType}"
    req_hash = sha256_bytes(
        json.dumps(
            {
                "cardId": card.id,
                "txType": payload.transactionType,
                "amountPaise": amount_paise,
                "denom": denom_lines,
            },
            sort_keys=True,
        ).encode("utf-8")
    )

    if idempotency_key:
        existing_idem = session.execute(
            select(TransactionIdempotency).where(
                TransactionIdempotency.customer_id == customer_id,
                TransactionIdempotency.endpoint == endpoint_tag,
                TransactionIdempotency.idempotency_key == idempotency_key,
            )
        ).scalar_one_or_none()
        if existing_idem is not None:
            if existing_idem.expires_at and existing_idem.expires_at <= utc_now_iso():
                pass
            elif existing_idem.request_hash != req_hash:
                raise ApiError(
                    "IDEMPOTENCY_CONFLICT",
                    "Idempotency key was reused with different transaction parameters.",
                    409,
                )
            else:
                return json.loads(existing_idem.response_json)

    account_id = account.id
    card_id = card.id
    card_uid = card.card_uid
    card_masked = card.masked_number
    card_daily_limit = int(card.daily_limit_paise)

    def _atm_money_tx(tx_session: Session) -> dict:
        if idempotency_key:
            dup_idem = tx_session.execute(
                select(TransactionIdempotency).where(
                    TransactionIdempotency.customer_id == customer_id,
                    TransactionIdempotency.endpoint == endpoint_tag,
                    TransactionIdempotency.idempotency_key == idempotency_key,
                )
            ).scalar_one_or_none()
            if dup_idem is not None:
                if dup_idem.expires_at and dup_idem.expires_at <= utc_now_iso():
                    tx_session.delete(dup_idem)
                    tx_session.flush()
                elif dup_idem.request_hash != req_hash:
                    raise ApiError(
                        "IDEMPOTENCY_CONFLICT",
                        "Idempotency key was reused with different transaction parameters.",
                        409,
                    )
                else:
                    return json.loads(dup_idem.response_json)

        acct = tx_session.execute(
            select(CustomerAccount).where(CustomerAccount.id == account_id)
        ).scalar_one()
        fresh_card = tx_session.execute(select(Card).where(Card.id == card_id)).scalar_one()
        if acct.status != "active":
            raise ApiError("ACCOUNT_DEACTIVATED", "Account is deactivated.", 403)
        if fresh_card.status != "active":
            raise ApiError("CARD_NOT_ACTIVE", "Card is deactivated or blocked.", 403)

        bal_before = int(acct.balance_paise)
        if payload.transactionType == "withdrawal":
            if bal_before < amount_paise:
                raise ApiError(
                    "INSUFFICIENT_FUNDS",
                    f"Insufficient balance. Available balance is {format_inr_paise(bal_before)}.",
                    400,
                )
            spent_today = _check_card_daily_atm_spend(tx_session, card_id, today_iso)
            if spent_today + amount_paise > card_daily_limit:
                raise ApiError(
                    "CARD_DAILY_LIMIT_EXCEEDED",
                    f"Withdrawal exceeds this card's daily limit of {format_inr_paise(card_daily_limit)}.",
                    400,
                )
            today_utc_start = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00.000Z")
            acct_spent_today = (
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
            if int(acct_spent_today) + amount_paise > int(acct.daily_withdrawal_limit_paise):
                raise ApiError(
                    "DAILY_WITHDRAWAL_LIMIT_EXCEEDED",
                    f"Withdrawal exceeds account's daily withdrawal limit of {format_inr_paise(int(acct.daily_withdrawal_limit_paise))}.",
                    400,
                )
            bal_after = bal_before - amount_paise
            tx_type = "atm_withdrawal"
            direction = "debit"
            notif_event = "atm_withdrawal_completed"
            notif_title = "ATM Withdrawal Completed"
            desc = f"ATM Cash Withdrawal ({card_masked})"
        else:
            bal_after = bal_before + amount_paise
            tx_type = "atm_deposit"
            direction = "credit"
            notif_event = "atm_deposit_completed"
            notif_title = "ATM Deposit Completed"
            desc = f"ATM Cash Deposit ({card_masked})"

        acct.balance_paise = bal_after
        acct.updated_at = utc_now_iso()

        tx_uid = generate_transaction_uid()
        tx_row = Transaction(
            transaction_uid=tx_uid,
            account_id=acct.id,
            customer_id=customer_id,
            card_id=fresh_card.id,
            tx_type=tx_type,
            direction=direction,
            amount_paise=amount_paise,
            balance_before_paise=bal_before,
            balance_after_paise=bal_after,
            amount_in_words=amount_words,
            channel="atm",
            entry_mode="atm",
            value_date=today_iso,
            description=desc,
            status="completed",
            idempotency_key=idempotency_key,
        )
        tx_session.add(tx_row)
        tx_session.flush()

        denom_models: list[TransactionDenomination] = []
        for denom_paise, count, line_total in denom_lines:
            d_row = TransactionDenomination(
                transaction_id=tx_row.id,
                denomination_paise=denom_paise,
                note_count=count,
                line_total_paise=line_total,
            )
            tx_session.add(d_row)
            denom_models.append(d_row)

        create_notification(
            tx_session,
            customer_id=customer_id,
            event_type=notif_event,
            title=notif_title,
            message=f"{format_inr_paise(amount_paise)} {direction}ed via ATM ({card_masked}). New balance: {format_inr_paise(bal_after)}.",
            related_entity_type="transaction",
            related_entity_id=tx_uid,
        )
        record_audit_log(
            tx_session,
            customer_id=customer_id,
            action=tx_type,
            entity_type="transaction",
            entity_id=tx_uid,
            metadata={"amountPaise": amount_paise, "cardUid": card_uid},
        )
        tx_session.flush()

        result = {
            "transactionType": payload.transactionType,
            "balancePaise": bal_after,
            "transaction": serialize_transaction(tx_row, denom_models),
            "enquiryUid": None,
            "receiptAvailable": True,
            "receiptUrl": f"/api/transactions/{tx_uid}/receipt",
            "message": "Successfully Processed",
        }

        if idempotency_key:
            exp_iso = datetime.fromtimestamp(
                datetime.now(timezone.utc).timestamp() + 86400, tz=timezone.utc
            ).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            tx_session.add(
                TransactionIdempotency(
                    customer_id=customer_id,
                    endpoint=endpoint_tag,
                    idempotency_key=idempotency_key,
                    request_hash=req_hash,
                    response_status=200,
                    response_json=json.dumps(result),
                    transaction_id=tx_row.id,
                    expires_at=exp_iso,
                )
            )
        return result

    return execute_immediate_tx(session, _atm_money_tx)


def get_atm_authenticated_balance(
    session: Session, customer_id: int, card_id: int, atm_token: str
) -> dict:
    account = get_primary_account(session, customer_id, require_active=True)
    card = session.execute(
        select(Card).where(Card.id == card_id, Card.customer_id == customer_id)
    ).scalar_one_or_none()
    if card is None:
        raise ApiError("CARD_NOT_FOUND", "Card was not found.", 404)
    if card.status != "active":
        raise ApiError("CARD_NOT_ACTIVE", "Card is deactivated or blocked.", 403)
    verify_atm_token(atm_token, customer_id, card)
    return {
        "balancePaise": int(account.balance_paise),
        "balanceFormatted": format_inr_paise(int(account.balance_paise)),
        "accountNumber": account.account_number,
        "maskedCardNumber": card.masked_number,
    }


def get_atm_mini_statement(
    session: Session, customer_id: int, card_id: int, atm_token: str, limit: int = 10
) -> list[dict]:
    get_primary_account(session, customer_id, require_active=True)
    card = session.execute(
        select(Card).where(Card.id == card_id, Card.customer_id == customer_id)
    ).scalar_one_or_none()
    if card is None:
        raise ApiError("CARD_NOT_FOUND", "Card was not found.", 404)
    if card.status != "active":
        raise ApiError("CARD_NOT_ACTIVE", "Card is deactivated or blocked.", 403)
    verify_atm_token(atm_token, customer_id, card)

    rows = (
        session.execute(
            select(Transaction)
            .where(
                Transaction.customer_id == customer_id,
                Transaction.channel == "atm",
            )
            .order_by(Transaction.created_at.desc(), Transaction.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return [serialize_transaction(r) for r in rows]
