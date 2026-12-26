"""Persistent SQLite-backed sliding-window rate limiter & lockouts (no Redis)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.customer import SecurityRateLimit
from app.utils.errors import ApiError


def _parse_iso(ts: str) -> datetime:
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return datetime.fromisoformat(ts)


def _fmt_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def check_rate_limit(
    session: Session,
    bucket_key: str,
    *,
    max_attempts: int,
    window_seconds: int,
    lockout_seconds: int | None = None,
    error_message: str = "Too many attempts. Please wait before trying again.",
) -> None:
    """Enforce persistent rate limit inside the current transaction or flush."""
    now = datetime.now(timezone.utc)
    record = session.execute(
        select(SecurityRateLimit).where(SecurityRateLimit.bucket_key == bucket_key)
    ).scalar_one_or_none()

    if record is None:
        session.add(
            SecurityRateLimit(
                bucket_key=bucket_key,
                window_start=_fmt_iso(now),
                attempt_count=1,
                locked_until=None,
                updated_at=_fmt_iso(now),
            )
        )
        return

    if record.locked_until:
        locked_dt = _parse_iso(record.locked_until)
        if locked_dt > now:
            retry_after = max(1, int((locked_dt - now).total_seconds()))
            raise ApiError(
                "RATE_LIMITED",
                error_message,
                status_code=429,
                details={"retryAfterSeconds": retry_after},
            )
        record.locked_until = None
        record.attempt_count = 0
        record.window_start = _fmt_iso(now)

    window_start = _parse_iso(record.window_start)
    if (now - window_start).total_seconds() >= window_seconds:
        record.window_start = _fmt_iso(now)
        record.attempt_count = 1
        record.updated_at = _fmt_iso(now)
        return

    if record.attempt_count >= max_attempts:
        lock_sec = lockout_seconds if lockout_seconds is not None else window_seconds
        record.locked_until = _fmt_iso(now + timedelta(seconds=lock_sec))
        record.updated_at = _fmt_iso(now)
        session.commit()
        raise ApiError(
            "RATE_LIMITED",
            error_message,
            status_code=429,
            details={"retryAfterSeconds": lock_sec},
        )

    record.attempt_count += 1
    record.updated_at = _fmt_iso(now)


def reset_rate_limit(session: Session, bucket_key: str) -> None:
    record = session.execute(
        select(SecurityRateLimit).where(SecurityRateLimit.bucket_key == bucket_key)
    ).scalar_one_or_none()
    if record is not None:
        session.delete(record)
