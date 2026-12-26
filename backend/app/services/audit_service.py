"""Security and operational audit log service (never stores passwords, OTPs, PINs, or keys)."""

from __future__ import annotations

import json
from typing import Any

from flask import request
from sqlalchemy.orm import Session

from app.models.system import AuditLog

_SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "confirm_password",
    "new_password",
    "pin",
    "pin_hash",
    "new_pin",
    "confirm_new_pin",
    "otp",
    "otp_hash",
    "api_key",
    "smtp_password",
    "owner_encryption_key",
    "secret",
    "secret_key",
    "bootstrap_secret",
    "answer",
    "answer_hash",
    "token",
    "reset_token",
    "recovery_token",
    "csrf_token",
    "session_token",
    "owner_session_token",
    "atm_session_token",
    "cvv",
    "cvc",
    "authorization",
}


def _scrub_value(val: Any) -> Any:
    if isinstance(val, dict):
        return {
            k: ("[REDACTED]" if str(k).lower() in _SENSITIVE_KEYS else _scrub_value(v))
            for k, v in val.items()
        }
    if isinstance(val, list):
        return [_scrub_value(item) for item in val]
    return val


def _redact_metadata(meta: dict[str, Any] | None) -> str:
    if not meta:
        return "{}"
    return json.dumps(_scrub_value(meta), default=str)


def record_audit_log(
    session: Session,
    *,
    customer_id: int | None,
    actor_type: str = "customer",
    action: str,
    entity_type: str,
    entity_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditLog:
    row = AuditLog(
        customer_id=customer_id,
        actor_type=actor_type,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        metadata_json=_redact_metadata(metadata),
        ip_address=request.remote_addr if request else None,
        user_agent=(request.headers.get("User-Agent", "")[:250] if request else None),
    )
    session.add(row)
    return row
