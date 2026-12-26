"""Concurrency-safe backend generators for Account Numbers, Mock IFSCs, UIDs, and Card numbers."""

from __future__ import annotations

import secrets
import uuid

from flask import current_app
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.security.hashing import digest_token
from app.utils.errors import ApiError


def allocate_account_number(session: Session, prefix: str | None = None) -> str:
    """Allocate next unique 16-digit account number (4829163750280001..9999).

    Must execute inside an active SQLite IMMEDIATE write transaction.
    Halts cleanly at exhaustion; never wraps around or reuses suffixes.
    """
    acct_prefix = (prefix or current_app.config["ACCOUNT_NUMBER_PREFIX"]).strip()
    row = session.execute(
        text(
            """
            UPDATE account_number_sequences
            SET last_value = last_value + 1,
                is_exhausted = CASE WHEN last_value + 1 >= max_value THEN 1 ELSE 0 END,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE prefix = :prefix
              AND is_active = 1
              AND is_exhausted = 0
              AND last_value < max_value
            RETURNING last_value
            """
        ),
        {"prefix": acct_prefix},
    ).fetchone()

    if row is None:
        raise ApiError(
            "ACCOUNT_SEQUENCE_EXHAUSTED",
            "Account number sequence capacity (9,999) for the configured prefix has been exhausted. Configure a new prefix before issuing new accounts.",
            503,
        )

    seq_val = int(row[0])
    return f"{acct_prefix}{seq_val:04d}"


def allocate_mock_ifsc(session: Session, prefix: str | None = None) -> str:
    """Allocate next unique 11-char Mockstra routing code (MOCK0000001..999999)."""
    ifsc_prefix = (prefix or current_app.config["MOCK_IFSC_PREFIX"]).strip().upper()
    row = session.execute(
        text(
            """
            UPDATE mock_ifsc_sequences
            SET last_value = last_value + 1,
                is_exhausted = CASE WHEN last_value + 1 >= max_value THEN 1 ELSE 0 END,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE prefix = :prefix
              AND is_active = 1
              AND is_exhausted = 0
              AND last_value < max_value
            RETURNING last_value
            """
        ),
        {"prefix": ifsc_prefix},
    ).fetchone()

    if row is None:
        raise ApiError(
            "IFSC_SEQUENCE_EXHAUSTED",
            "Mock IFSC sequence capacity for the configured prefix has been exhausted.",
            503,
        )

    seq_val = int(row[0])
    return f"{ifsc_prefix}0{seq_val:06d}"


def generate_customer_code(customer_id: int) -> str:
    return f"MCUST{customer_id:06d}"


def generate_transaction_uid() -> str:
    return f"MTX{uuid.uuid4().hex[:16].upper()}"


def generate_enquiry_uid() -> str:
    return f"MENQ{uuid.uuid4().hex[:14].upper()}"


def generate_card_identifiers() -> tuple[str, str, str, str]:
    """Generate fictional 9000-series simulation card identifiers.

    Returns ``(card_uid, card_number_hash, card_last4, masked_number)``.
    Never implies Visa/Mastercard/RBI issuance and never stores raw full PAN.
    """
    card_uid = f"MCRD{uuid.uuid4().hex[:14].upper()}"
    body = "".join(str(secrets.randbelow(10)) for _ in range(12))
    simulated_pan = f"9000{body}"
    last4 = simulated_pan[-4:]
    masked = f"9000 •••• •••• {last4}"
    return card_uid, digest_token(simulated_pan), last4, masked
