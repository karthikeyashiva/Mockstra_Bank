"""Server-side revocable SQLite auth sessions and CSRF protection."""

from __future__ import annotations

import hmac
from datetime import datetime, timedelta, timezone

from flask import current_app, request
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.base import utc_now_iso
from app.models.customer import AuthSession
from app.security.hashing import digest_token, generate_opaque_token


def _fmt_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _parse_iso(ts: str) -> datetime:
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return datetime.fromisoformat(ts)


def create_auth_session(
    session: Session,
    customer_id: int,
    ttl_hours: int = 12,
) -> tuple[str, str, str]:
    """Create a persisted session row and return ``(raw_session_token, raw_csrf_token, expires_at)``."""
    raw_session = generate_opaque_token(32)
    raw_csrf = generate_opaque_token(24)
    expires_at = _fmt_iso(datetime.now(timezone.utc) + timedelta(hours=ttl_hours))

    row = AuthSession(
        customer_id=customer_id,
        session_token_hash=digest_token(raw_session),
        csrf_token_hash=digest_token(raw_csrf),
        ip_address=request.remote_addr if request else None,
        user_agent=(request.headers.get("User-Agent", "")[:250] if request else None),
        expires_at=expires_at,
        revoked_at=None,
    )
    session.add(row)
    session.flush()
    return raw_session, raw_csrf, expires_at


def get_valid_auth_session(db: Session, raw_session_token: str | None) -> AuthSession | None:
    if not raw_session_token:
        return None
    token_hash = digest_token(raw_session_token)
    row = db.execute(
        select(AuthSession).where(AuthSession.session_token_hash == token_hash)
    ).scalar_one_or_none()
    if row is None or row.revoked_at is not None:
        return None
    if _parse_iso(row.expires_at) <= datetime.now(timezone.utc):
        return None
    return row


def verify_csrf_for_session(auth_session: AuthSession, header_token: str | None) -> bool:
    if not header_token:
        return False
    return hmac.compare_digest(auth_session.csrf_token_hash, digest_token(header_token))


def revoke_session_by_token(db: Session, raw_session_token: str | None) -> None:
    if not raw_session_token:
        return
    token_hash = digest_token(raw_session_token)
    db.execute(
        update(AuthSession)
        .where(AuthSession.session_token_hash == token_hash, AuthSession.revoked_at.is_(None))
        .values(revoked_at=utc_now_iso())
    )


def revoke_all_customer_sessions(db: Session, customer_id: int) -> None:
    """Revoke every active session for a customer (enforced on password reset)."""
    db.execute(
        update(AuthSession)
        .where(AuthSession.customer_id == customer_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=utc_now_iso())
    )


def set_session_cookie(response, raw_session_token: str) -> None:
    cookie_name = current_app.config["SESSION_COOKIE_NAME"]
    ttl_sec = int(current_app.config["SESSION_TTL_HOURS"]) * 3600
    response.set_cookie(
        cookie_name,
        raw_session_token,
        max_age=ttl_sec,
        httponly=bool(current_app.config.get("SESSION_COOKIE_HTTPONLY", True)),
        secure=bool(current_app.config.get("SESSION_COOKIE_SECURE", False)),
        samesite=current_app.config.get("SESSION_COOKIE_SAMESITE", "Lax"),
        path="/",
    )


def clear_session_cookie(response) -> None:
    cookie_name = current_app.config["SESSION_COOKIE_NAME"]
    response.delete_cookie(cookie_name, path="/")
