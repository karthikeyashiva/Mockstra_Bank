"""Simulated cards management, application records, deactivation, and secure recovery services."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Sequence

from flask import request
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.account import CustomerAccount
from app.models.base import utc_now_iso
from app.models.card import Card, CardApplicationRecord, CardSecurityAttempt
from app.models.customer import Customer, CustomerProfile
from app.schemas.banking_schema import (
    ApplyCardPayload,
    CardDeactivatePayload,
    CardLimitPayload,
    CardReactivatePayload,
    CardRecoveryInvalidatePayload,
    CardRecoveryVerifyPayload,
    CardResetPinPayload,
)
from app.security.decorators import get_primary_account
from app.security.hashing import digest_token, generate_opaque_token, hash_pin, verify_pin
from app.services.audit_service import record_audit_log
from app.services.auth_service import verify_three_recovery_questions
from app.services.identifier_service import generate_card_identifiers
from app.services.notification_service import create_notification
from app.services.otp_service import is_daily_otp_limit_reached, verify_email_otp
from app.utils.errors import ApiError
from app.utils.indian_words import format_inr_paise
from app.utils.sqlite_tx import execute_immediate_tx

CARD_CATEGORY_LABELS = {
    "debit": "Debit Card",
    "credit": "Credit Card",
    "shopping": "Shopping Card",
    "prepaid": "Prepaid Card",
}


def serialize_card(card: Card) -> dict:
    """Serialize Card ORM row matching frontend BankCard DTO."""
    return {
        "id": card.id,
        "cardUid": card.card_uid,
        "customerId": card.customer_id,
        "accountId": card.account_id,
        "cardCategory": card.card_category,
        "displayName": card.display_name,
        "cardLast4": card.card_last4,
        "maskedNumber": card.masked_number,
        "cardNetworkLabel": card.card_network_label,
        "expiryMonth": int(card.expiry_month),
        "expiryYear": int(card.expiry_year),
        "dailyLimitPaise": int(card.daily_limit_paise),
        "status": card.status,
        "consecutivePinFailures": int(card.consecutive_pin_failures),
        "blockedAt": card.blocked_at,
        "reactivatedAt": card.reactivated_at,
        "createdAt": card.created_at,
    }


def _record_card_security_attempt(
    session: Session,
    *,
    card_id: int,
    customer_id: int,
    attempt_type: str,
    success: bool,
    failure_count_after: int,
) -> None:
    session.add(
        CardSecurityAttempt(
            card_id=card_id,
            customer_id=customer_id,
            attempt_type=attempt_type,
            success=1 if success else 0,
            failure_count_after=failure_count_after,
            ip_address=request.remote_addr if request else None,
            user_agent=(request.headers.get("User-Agent", "")[:250] if request else None),
        )
    )


def compute_card_status_counts(cards: Sequence[Card]) -> dict[str, int]:
    """Compute unified card status counts across Dashboard, Cards Management, and ATM."""
    active = sum(1 for c in cards if c.status == "active")
    deactivated_only = sum(1 for c in cards if c.status == "deactivated")
    blocked_pin = sum(1 for c in cards if c.status == "blocked_pin")
    return {
        "active": active,
        "deactivatedOnly": deactivated_only,
        "blockedPin": blocked_pin,
        "deactivatedTotal": deactivated_only + blocked_pin,
        "total": len(cards),
    }


def list_customer_cards(session: Session, customer_id: int, status_filter: str | None = None) -> dict:
    """List customer's cards matching frontend CardListSummary DTO."""
    query = select(Card).where(Card.customer_id == customer_id).order_by(Card.created_at.desc(), Card.id.desc())
    all_cards = session.execute(query).scalars().all()

    active_cards = [serialize_card(c) for c in all_cards if c.status == "active"]
    deactivated_cards = [
        serialize_card(c) for c in all_cards if c.status in {"deactivated", "blocked_pin"}
    ]
    counts = compute_card_status_counts(all_cards)

    return {
        "activeCards": [] if status_filter == "deactivated" else active_cards,
        "deactivatedCards": [] if status_filter == "active" else deactivated_cards,
        "counts": {
            "activated": counts["active"],
            "deactivated": counts["deactivatedOnly"],
            "blockedPin": counts["blockedPin"],
            "total": counts["total"],
        },
    }


def apply_for_card(session: Session, customer_id: int, payload: ApplyCardPayload) -> dict:
    """Create a simulated card linked to the active customer account with a 4-digit PIN hash."""
    account = get_primary_account(session, customer_id, require_active=True)
    profile = session.execute(
        select(CustomerProfile).where(CustomerProfile.customer_id == customer_id)
    ).scalar_one_or_none()
    if profile is None:
        raise ApiError("PROFILE_NOT_FOUND", "Customer profile was not found.", 404)

    cardholder_name = " ".join(
        p for p in [profile.first_name, profile.middle_name or "", profile.last_name] if p.strip()
    )
    account_id = account.id
    pin_hashed = hash_pin(payload.pin)
    now_dt = datetime.now(timezone.utc)
    exp_month = now_dt.month
    exp_year = max(2026, now_dt.year + 5)

    def _tx(tx_session: Session) -> dict:
        acct = tx_session.execute(
            select(CustomerAccount).where(CustomerAccount.id == account_id)
        ).scalar_one()
        if acct.status != "active":
            raise ApiError("ACCOUNT_DEACTIVATED", "Account must be active to issue a card.", 403)

        card_uid, card_number_hash, card_last4, masked_number = generate_card_identifiers()
        card = Card(
            card_uid=card_uid,
            customer_id=customer_id,
            account_id=acct.id,
            card_category=payload.cardCategory,
            display_name=cardholder_name,
            card_number_hash=card_number_hash,
            card_last4=card_last4,
            masked_number=masked_number,
            card_network_label="Mockstra Sim",
            expiry_month=exp_month,
            expiry_year=exp_year,
            pin_hash=pin_hashed,
            daily_limit_paise=payload.dailyLimitPaise,
            status="active",
            consecutive_pin_failures=0,
        )
        tx_session.add(card)
        tx_session.flush()

        app_uid = f"MAPP{card_uid[4:]}"
        tx_session.add(
            CardApplicationRecord(
                application_uid=app_uid,
                customer_id=customer_id,
                account_id=acct.id,
                card_category=payload.cardCategory,
                card_id=card.id,
                status="approved",
            )
        )

        label = CARD_CATEGORY_LABELS[payload.cardCategory]
        create_notification(
            tx_session,
            customer_id=customer_id,
            event_type="card_created",
            title=f"{label} Activated",
            message=f"Your simulated {label} ({masked_number}) has been issued and is now Active.",
            related_entity_type="card",
            related_entity_id=card_uid,
        )
        record_audit_log(
            tx_session,
            customer_id=customer_id,
            action="card_applied_and_issued",
            entity_type="card",
            entity_id=card_uid,
            metadata={"cardCategory": payload.cardCategory, "maskedNumber": masked_number},
        )
        return {
            "card": serialize_card(card),
            "applicationUid": app_uid,
        }

    return execute_immediate_tx(session, _tx)


def update_card_daily_limit(session: Session, customer_id: int, payload: CardLimitPayload) -> dict:
    """Update transaction daily limit for a customer's card."""
    card = session.execute(
        select(Card).where(Card.id == payload.cardId, Card.customer_id == customer_id)
    ).scalar_one_or_none()
    if card is None:
        raise ApiError("CARD_NOT_FOUND", "Card was not found.", 404)
    if card.status != "active":
        raise ApiError(
            "CARD_NOT_ACTIVE",
            "Daily limit can only be updated for an active card.",
            403,
        )

    card.daily_limit_paise = payload.dailyLimitPaise
    card.updated_at = utc_now_iso()
    record_audit_log(
        session,
        customer_id=customer_id,
        action="card_limit_updated",
        entity_type="card",
        entity_id=card.card_uid,
        metadata={"dailyLimitPaise": payload.dailyLimitPaise},
    )
    session.commit()
    return serialize_card(card)


def deactivate_customer_card(
    session: Session, customer_id: int, payload: CardDeactivatePayload
) -> dict:
    """Deactivate a specific card without affecting the underlying bank account."""
    card = session.execute(
        select(Card).where(Card.id == payload.cardId, Card.customer_id == customer_id)
    ).scalar_one_or_none()
    if card is None:
        raise ApiError("CARD_NOT_FOUND", "Card was not found.", 404)
    if card.status != "active":
        raise ApiError("CARD_NOT_ACTIVE", "Selected card is already deactivated or blocked.", 400)

    card.status = "deactivated"
    card.blocked_at = utc_now_iso()
    card.updated_at = card.blocked_at

    _record_card_security_attempt(
        session,
        card_id=card.id,
        customer_id=customer_id,
        attempt_type="card_deactivate",
        success=True,
        failure_count_after=int(card.consecutive_pin_failures),
    )
    label = CARD_CATEGORY_LABELS.get(card.card_category, "Card")
    create_notification(
        session,
        customer_id=customer_id,
        event_type="card_deactivated",
        title=f"{label} Deactivated",
        message=f"Your {label} ({card.masked_number}) was deactivated. Your bank account remains unaffected.",
        related_entity_type="card",
        related_entity_id=card.card_uid,
    )
    record_audit_log(
        session,
        customer_id=customer_id,
        action="card_deactivated",
        entity_type="card",
        entity_id=card.card_uid,
        metadata={"reason": payload.reason or "customer_request"},
    )
    session.commit()
    return serialize_card(card)


def _parse_iso(ts: str) -> datetime:
    cleaned = ts[:-1] + "+00:00" if ts.endswith("Z") else ts
    dt = datetime.fromisoformat(cleaned)
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _fmt_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


_COMMON_WEAK_PINS = frozenset(
    {
        "0123",
        "1234",
        "2345",
        "3456",
        "4567",
        "5678",
        "6789",
        "7890",
        "9876",
        "8765",
        "7654",
        "6543",
        "5432",
        "4321",
        "3210",
        "0987",
        "2580",
        "0852",
        "1122",
        "2211",
        "0007",
        "1004",
        "1357",
        "2468",
    }
)


def _is_weak_card_pin(pin: str) -> bool:
    """Return True if a 4-digit PIN uses repeated, alternating, paired, sequential, or trivial patterns."""
    if len(set(pin)) == 1:
        return True
    if pin[0] == pin[2] and pin[1] == pin[3]:
        return True
    if pin[0] == pin[1] and pin[2] == pin[3]:
        return True
    return pin in _COMMON_WEAK_PINS


def _dob_derived_pins(date_of_birth: str | None) -> set[str]:
    """Return 4-digit PIN patterns derived from an ISO YYYY-MM-DD date of birth."""
    if not date_of_birth or len(date_of_birth) != 10:
        return set()
    parts = date_of_birth.split("-")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        return set()
    yyyy, mm, dd = parts
    yy = yyyy[-2:]
    return {
        yyyy,
        f"{dd}{mm}",
        f"{mm}{dd}",
        f"{yy}{mm}",
        f"{mm}{yy}",
        f"{dd}{yy}",
        f"{yy}{dd}",
    }


def _validate_new_card_pin(
    session: Session,
    *,
    customer_id: int,
    card: Card,
    new_pin: str,
) -> None:
    """Enforce secure card PIN policy on reactivation & PIN reset (no reuse, weak patterns, or DOB)."""
    if verify_pin(card.pin_hash, new_pin):
        msg = (
            "New PIN cannot reuse your blocked or previous card PIN. Choose a different 4-digit PIN."
            if card.status == "blocked_pin"
            else "New PIN cannot be the same as your current card PIN. Choose a different 4-digit PIN."
        )
        raise ApiError("PIN_REUSE_FORBIDDEN", msg, 400)

    if _is_weak_card_pin(new_pin):
        raise ApiError(
            "WEAK_CARD_PIN",
            "Chosen PIN is too weak. Avoid repeated, alternating, paired, sequential, or common 4-digit patterns.",
            400,
        )

    dob = session.execute(
        select(CustomerProfile.date_of_birth).where(CustomerProfile.customer_id == customer_id)
    ).scalar_one_or_none()
    if new_pin in _dob_derived_pins(dob):
        raise ApiError(
            "DOB_DERIVED_CARD_PIN",
            "New PIN cannot be derived from your date of birth.",
            400,
        )


def _assert_card_recovery_token_valid(
    session: Session,
    *,
    customer_id: int,
    card_id: int,
    verification_method: str,
    raw_token: str,
) -> tuple[int, str]:
    """Validate a short-lived single-use card recovery token without consuming it yet."""
    token_cleaned = raw_token.strip()
    if not token_cleaned:
        raise ApiError(
            "RECOVERY_AUTH_MISSING",
            "Card recovery verification is missing. Please confirm OTP or verify your recovery answers first.",
            401,
        )
    now = datetime.now(timezone.utc)
    now_iso = _fmt_iso(now)
    auth_row = session.execute(
        text(
            """
            SELECT id, customer_id, card_id, verification_method, expires_at, used_at, revoked_at
            FROM card_recovery_authorizations
            WHERE token_hash = :token_hash
            LIMIT 1
            """
        ),
        {"token_hash": digest_token(token_cleaned)},
    ).mappings().one_or_none()

    if auth_row is None:
        raise ApiError(
            "RECOVERY_AUTH_INVALID",
            "Recovery verification is invalid or expired. Please verify your identity again.",
            400,
        )
    if int(auth_row["customer_id"]) != int(customer_id):
        raise ApiError(
            "RECOVERY_AUTH_CUSTOMER_MISMATCH",
            "Recovery verification does not match this authenticated customer.",
            403,
        )
    if int(auth_row["card_id"]) != int(card_id):
        raise ApiError(
            "RECOVERY_AUTH_CARD_MISMATCH",
            "Recovery verification was issued for a different card. Please verify again for this card.",
            403,
        )
    if str(auth_row["verification_method"]) != verification_method:
        raise ApiError(
            "RECOVERY_AUTH_MODE_MISMATCH",
            "Verification method changed. Please complete verification for the active method.",
            400,
        )
    if auth_row["used_at"] is not None:
        raise ApiError(
            "RECOVERY_AUTH_REUSED",
            "This recovery verification has already been used. Please verify again.",
            400,
        )
    if auth_row["revoked_at"] is not None:
        raise ApiError(
            "RECOVERY_AUTH_REVOKED",
            "Prior verification was invalidated. Please complete identity verification again.",
            400,
        )
    if _parse_iso(str(auth_row["expires_at"])) <= now:
        raise ApiError(
            "RECOVERY_AUTH_EXPIRED",
            "Recovery verification has expired. Please verify again.",
            400,
        )
    return int(auth_row["id"]), now_iso


def _consume_card_recovery_token(
    session: Session,
    *,
    customer_id: int,
    card_id: int,
    verification_method: str,
    raw_token: str,
) -> None:
    """Validate and atomically consume a short-lived single-use card recovery token."""
    auth_id, now_iso = _assert_card_recovery_token_valid(
        session,
        customer_id=customer_id,
        card_id=card_id,
        verification_method=verification_method,
        raw_token=raw_token,
    )
    consume = session.execute(
        text(
            """
            UPDATE card_recovery_authorizations
            SET used_at = :now
            WHERE id = :auth_id
              AND customer_id = :cid
              AND card_id = :card_id
              AND used_at IS NULL
              AND revoked_at IS NULL
            """
        ),
        {
            "now": now_iso,
            "auth_id": auth_id,
            "cid": customer_id,
            "card_id": card_id,
        },
    )
    if int(consume.rowcount or 0) != 1:
        raise ApiError(
            "RECOVERY_AUTH_REUSED",
            "This recovery verification has already been used.",
            400,
        )


def verify_card_recovery_identity(
    session: Session, customer_id: int, payload: CardRecoveryVerifyPayload
) -> dict:
    """Step 1 of card recovery/PIN reset: verify OTP or all 3 recovery questions and issue bound token."""
    customer = session.execute(
        select(Customer).where(Customer.id == customer_id)
    ).scalar_one_or_none()
    card = session.execute(
        select(Card).where(Card.id == payload.cardId, Card.customer_id == customer_id)
    ).scalar_one_or_none()
    if customer is None or card is None:
        raise ApiError("CARD_NOT_FOUND", "Card was not found.", 404)
    if payload.purpose == "reactivate" and card.status == "active":
        raise ApiError("CARD_ALREADY_ACTIVE", "Card is already active.", 400)
    if payload.purpose == "reset_pin" and card.status != "active":
        raise ApiError(
            "CARD_NOT_ACTIVE",
            "Card must be reactivated before resetting PIN directly.",
            400,
        )

    otp_id: int | None = None
    if payload.verificationMode == "otp":
        assert payload.otp is not None
        otp_row = verify_email_otp(
            session,
            email=customer.email,
            otp=payload.otp.strip(),
            purpose="card_reactivation",
            expected_customer_id=customer_id,
        )
        otp_id = otp_row.id
        success_message = "Email OTP Verified Successfully."
    else:
        assert payload.recoveryAnswers is not None
        verify_three_recovery_questions(
            session,
            customer_id=customer_id,
            answers=payload.recoveryAnswers,
        )
        success_message = "Recovery Questions Verified Successfully."

    now = datetime.now(timezone.utc)
    now_iso = _fmt_iso(now)
    ttl_seconds = 900
    expires_at = _fmt_iso(now + timedelta(seconds=ttl_seconds))
    raw_token = generate_opaque_token(32)
    ip_addr = request.remote_addr if request else None

    # Invalidate any unconsumed recovery authorizations for this customer to preserve card/method isolation.
    session.execute(
        text(
            """
            UPDATE card_recovery_authorizations
            SET revoked_at = :now
            WHERE customer_id = :cid
              AND used_at IS NULL
              AND revoked_at IS NULL
            """
        ),
        {"now": now_iso, "cid": customer_id},
    )
    session.execute(
        text(
            """
            INSERT INTO card_recovery_authorizations (
                customer_id, card_id, verification_method, otp_id, token_hash, expires_at, request_ip
            )
            VALUES (:cid, :card_id, :method, :otp_id, :token_hash, :expires_at, :ip)
            """
        ),
        {
            "cid": customer_id,
            "card_id": card.id,
            "method": payload.verificationMode,
            "otp_id": otp_id,
            "token_hash": digest_token(raw_token),
            "expires_at": expires_at,
            "ip": ip_addr,
        },
    )
    record_audit_log(
        session,
        customer_id=customer_id,
        action="card_recovery_verified",
        entity_type="card",
        entity_id=card.card_uid,
        metadata={
            "verificationMode": payload.verificationMode,
            "purpose": payload.purpose,
            "expiresInSeconds": ttl_seconds,
        },
    )
    session.commit()
    return {
        "recoveryToken": raw_token,
        "cardId": card.id,
        "verificationMode": payload.verificationMode,
        "purpose": payload.purpose,
        "expiresInSeconds": ttl_seconds,
        "verified": True,
        "message": success_message,
    }


def invalidate_card_recovery_tokens(
    session: Session,
    customer_id: int,
    payload: CardRecoveryInvalidatePayload,
) -> dict:
    """Explicitly revoke unused card recovery tokens when user switches method or selected card."""
    now_iso = _fmt_iso(datetime.now(timezone.utc))
    if payload.recoveryToken and payload.recoveryToken.strip():
        res = session.execute(
            text(
                """
                UPDATE card_recovery_authorizations
                SET revoked_at = :now
                WHERE customer_id = :cid
                  AND token_hash = :token_hash
                  AND used_at IS NULL
                  AND revoked_at IS NULL
                """
            ),
            {
                "now": now_iso,
                "cid": customer_id,
                "token_hash": digest_token(payload.recoveryToken.strip()),
            },
        )
    elif payload.cardId is not None:
        res = session.execute(
            text(
                """
                UPDATE card_recovery_authorizations
                SET revoked_at = :now
                WHERE customer_id = :cid
                  AND card_id = :card_id
                  AND used_at IS NULL
                  AND revoked_at IS NULL
                """
            ),
            {"now": now_iso, "cid": customer_id, "card_id": payload.cardId},
        )
    else:
        res = session.execute(
            text(
                """
                UPDATE card_recovery_authorizations
                SET revoked_at = :now
                WHERE customer_id = :cid
                  AND used_at IS NULL
                  AND revoked_at IS NULL
                """
            ),
            {"now": now_iso, "cid": customer_id},
        )
    session.commit()
    return {"revoked": int(res.rowcount or 0)}


def reactivate_customer_card(
    session: Session, customer_id: int, payload: CardReactivatePayload
) -> dict:
    """Consume bound recovery auth (or inline OTP/questions), validate PIN policy, and reactivate card."""
    customer = session.execute(
        select(Customer).where(Customer.id == customer_id)
    ).scalar_one_or_none()
    pre_card = session.execute(
        select(Card).where(Card.id == payload.cardId, Card.customer_id == customer_id)
    ).scalar_one_or_none()
    if customer is None or pre_card is None:
        raise ApiError("CARD_NOT_FOUND", "Card was not found.", 404)
    if pre_card.status == "active":
        raise ApiError("CARD_ALREADY_ACTIVE", "Card is already active.", 400)

    has_recovery_token = bool(payload.recoveryToken and payload.recoveryToken.strip())
    if has_recovery_token:
        assert payload.recoveryToken is not None
        _assert_card_recovery_token_valid(
            session,
            customer_id=customer_id,
            card_id=pre_card.id,
            verification_method=payload.verificationMode,
            raw_token=payload.recoveryToken,
        )
    elif payload.verificationMode == "otp":
        assert payload.otp is not None
        verify_email_otp(
            session,
            email=customer.email,
            otp=payload.otp,
            purpose="card_reactivation",
            expected_customer_id=customer_id,
        )
    else:
        assert payload.recoveryAnswers is not None
        verify_three_recovery_questions(
            session,
            customer_id=customer_id,
            answers=payload.recoveryAnswers,
        )
        # Persist rate-limit reset before execute_immediate_tx starts a fresh transaction.
        session.commit()

    # Validate PIN policy AFTER verifying identity (avoids PIN oracle) and BEFORE consuming token.
    _validate_new_card_pin(
        session,
        customer_id=customer_id,
        card=pre_card,
        new_pin=payload.newPin,
    )

    new_pin_hash = hash_pin(payload.newPin)

    def _tx(tx_session: Session) -> dict:
        card = tx_session.execute(
            select(Card).where(Card.id == payload.cardId, Card.customer_id == customer_id)
        ).scalar_one_or_none()
        if card is None:
            raise ApiError("CARD_NOT_FOUND", "Card was not found.", 404)
        if card.status == "active":
            raise ApiError("CARD_ALREADY_ACTIVE", "Card is already active.", 400)

        _validate_new_card_pin(
            tx_session,
            customer_id=customer_id,
            card=card,
            new_pin=payload.newPin,
        )

        if has_recovery_token:
            assert payload.recoveryToken is not None
            _consume_card_recovery_token(
                tx_session,
                customer_id=customer_id,
                card_id=card.id,
                verification_method=payload.verificationMode,
                raw_token=payload.recoveryToken,
            )

        now = utc_now_iso()
        card.pin_hash = new_pin_hash
        card.status = "active"
        card.consecutive_pin_failures = 0
        card.reactivated_at = now
        card.updated_at = now

        tx_session.execute(
            text(
                """
                UPDATE card_recovery_authorizations
                SET revoked_at = :now
                WHERE customer_id = :cid
                  AND card_id = :card_id
                  AND used_at IS NULL
                  AND revoked_at IS NULL
                """
            ),
            {"now": now, "cid": customer_id, "card_id": card.id},
        )

        _record_card_security_attempt(
            tx_session,
            card_id=card.id,
            customer_id=customer_id,
            attempt_type="card_reactivate",
            success=True,
            failure_count_after=0,
        )
        label = CARD_CATEGORY_LABELS.get(card.card_category, "Card")
        create_notification(
            tx_session,
            customer_id=customer_id,
            event_type="card_reactivated",
            title=f"{label} Reactivated",
            message=f"Your {label} ({card.masked_number}) has been successfully reactivated and your new PIN has been set.",
            related_entity_type="card",
            related_entity_id=card.card_uid,
        )
        record_audit_log(
            tx_session,
            customer_id=customer_id,
            action="card_reactivated",
            entity_type="card",
            entity_id=card.card_uid,
            metadata={"verificationMode": payload.verificationMode},
        )
        return serialize_card(card)

    return execute_immediate_tx(session, _tx)


def reset_card_pin(session: Session, customer_id: int, payload: CardResetPinPayload) -> dict:
    """Reset PIN on an active card via current PIN or bound recovery authorization."""
    pre_customer = session.execute(
        select(Customer).where(Customer.id == customer_id)
    ).scalar_one_or_none()
    pre_card = session.execute(
        select(Card).where(Card.id == payload.cardId, Card.customer_id == customer_id)
    ).scalar_one_or_none()
    if pre_customer is None or pre_card is None:
        raise ApiError("CARD_NOT_FOUND", "Card was not found.", 404)
    if pre_card.status != "active":
        raise ApiError(
            "CARD_NOT_ACTIVE",
            "Card must be reactivated before resetting PIN directly.",
            400,
        )

    has_recovery_token = (
        payload.verificationMode != "current_pin"
        and bool(payload.recoveryToken and payload.recoveryToken.strip())
    )
    if has_recovery_token:
        assert payload.recoveryToken is not None
        _assert_card_recovery_token_valid(
            session,
            customer_id=customer_id,
            card_id=pre_card.id,
            verification_method=payload.verificationMode,
            raw_token=payload.recoveryToken,
        )
    elif payload.verificationMode == "otp":
        assert payload.otp is not None
        verify_email_otp(
            session,
            email=pre_customer.email,
            otp=payload.otp,
            purpose="card_reactivation",
            expected_customer_id=customer_id,
        )
    elif payload.verificationMode == "recovery_questions":
        assert payload.recoveryAnswers is not None
        verify_three_recovery_questions(
            session,
            customer_id=customer_id,
            answers=payload.recoveryAnswers,
        )
        # Persist rate-limit reset before execute_immediate_tx starts a fresh transaction.
        session.commit()

    if payload.verificationMode != "current_pin":
        _validate_new_card_pin(
            session,
            customer_id=customer_id,
            card=pre_card,
            new_pin=payload.newPin,
        )

    new_pin_hash = hash_pin(payload.newPin)

    def _tx(tx_session: Session) -> tuple[dict | None, ApiError | None]:
        card = tx_session.execute(
            select(Card).where(Card.id == payload.cardId, Card.customer_id == customer_id)
        ).scalar_one_or_none()
        if card is None:
            return None, ApiError("CARD_NOT_FOUND", "Card was not found.", 404)
        if card.status != "active":
            return None, ApiError(
                "CARD_NOT_ACTIVE",
                "Card must be reactivated before resetting PIN directly.",
                400,
            )

        if payload.verificationMode == "current_pin":
            assert payload.currentPin is not None
            if not verify_pin(card.pin_hash, payload.currentPin):
                card.consecutive_pin_failures += 1
                blocked = card.consecutive_pin_failures >= 3
                if blocked:
                    card.status = "blocked_pin"
                    card.blocked_at = utc_now_iso()
                    card.updated_at = card.blocked_at
                _record_card_security_attempt(
                    tx_session,
                    card_id=card.id,
                    customer_id=customer_id,
                    attempt_type="pin_reset",
                    success=False,
                    failure_count_after=card.consecutive_pin_failures,
                )
                if blocked:
                    label = CARD_CATEGORY_LABELS.get(card.card_category, "Card")
                    create_notification(
                        tx_session,
                        customer_id=customer_id,
                        event_type="security_warning",
                        title=f"{label} Blocked (3 Wrong PINs)",
                        message=f"Your {label} ({card.masked_number}) was locked after 3 incorrect PIN attempts. Use Card Recovery to reactivate.",
                        related_entity_type="card",
                        related_entity_id=card.card_uid,
                    )
                    record_audit_log(
                        tx_session,
                        customer_id=customer_id,
                        action="card_pin_reset_blocked_pin",
                        entity_type="card",
                        entity_id=card.card_uid,
                        metadata={"failureCount": int(card.consecutive_pin_failures)},
                    )
                    return None, ApiError(
                        "CARD_PIN_BLOCKED",
                        "Card blocked after 3 consecutive incorrect PIN attempts. Use Card Recovery to reactivate.",
                        403,
                    )
                record_audit_log(
                    tx_session,
                    customer_id=customer_id,
                    action="card_pin_reset_failed",
                    entity_type="card",
                    entity_id=card.card_uid,
                    metadata={"failureCount": int(card.consecutive_pin_failures)},
                )
                return None, ApiError("INVALID_PIN", "Current card PIN is incorrect.", 400)

        _validate_new_card_pin(
            tx_session,
            customer_id=customer_id,
            card=card,
            new_pin=payload.newPin,
        )

        if has_recovery_token:
            assert payload.recoveryToken is not None
            _consume_card_recovery_token(
                tx_session,
                customer_id=customer_id,
                card_id=card.id,
                verification_method=payload.verificationMode,
                raw_token=payload.recoveryToken,
            )

        now = utc_now_iso()
        card.pin_hash = new_pin_hash
        card.consecutive_pin_failures = 0
        card.updated_at = now
        tx_session.execute(
            text(
                """
                UPDATE card_recovery_authorizations
                SET revoked_at = :now
                WHERE customer_id = :cid
                  AND card_id = :card_id
                  AND used_at IS NULL
                  AND revoked_at IS NULL
                """
            ),
            {"now": now, "cid": customer_id, "card_id": card.id},
        )
        _record_card_security_attempt(
            tx_session,
            card_id=card.id,
            customer_id=customer_id,
            attempt_type="pin_reset",
            success=True,
            failure_count_after=0,
        )
        record_audit_log(
            tx_session,
            customer_id=customer_id,
            action="card_pin_reset",
            entity_type="card",
            entity_id=card.card_uid,
            metadata={"verificationMode": payload.verificationMode},
        )
        return serialize_card(card), None

    result, err_to_raise = execute_immediate_tx(session, _tx)
    if err_to_raise is not None:
        raise err_to_raise
    assert result is not None
    return result
