"""Secure per-person OTP issuance, Brevo dispatch, cooldown, aggregate quotas, and single-use verification."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from flask import current_app, request
from sqlalchemy import func, or_, select, text, update
from sqlalchemy.orm import Session

from app.models.customer import Customer, EmailVerificationOtp, RegistrationSession, SecurityRateLimit
from app.security.hashing import (
    digest_token,
    generate_opaque_token,
    generate_secure_otp,
    hash_otp,
    verify_otp,
)
from app.security.rate_limit import check_rate_limit
from app.services.audit_service import record_audit_log
from app.services.email_service import send_otp_via_brevo_smtp
from app.utils.errors import ApiError

CUSTOMER_OTP_PURPOSES = ("registration", "forgot_password", "account_reactivation", "card_reactivation")


def _fmt_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _parse_iso(ts: str) -> datetime:
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return datetime.fromisoformat(ts)


def _today_utc_prefix() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _format_wait_seconds(seconds: int) -> str:
    secs = max(1, int(seconds))
    if secs < 60:
        return f"{secs} second" if secs == 1 else f"{secs} seconds"
    mins = (secs + 59) // 60
    if mins < 60:
        return f"{mins} minute" if mins == 1 else f"{mins} minutes"
    hours, rem_mins = divmod(mins, 60)
    h_text = f"{hours} hour" if hours == 1 else f"{hours} hours"
    if rem_mins == 0:
        return h_text
    return f"{h_text} {rem_mins} minutes"


def get_otp_quota_status(
    session: Session,
    email: str,
    purpose: str,
    *,
    customer_id: int | None = None,
) -> dict:
    """Enforce aggregate per-person hourly (5/hr) & daily (10/day) OTP limits across ALL purposes, plus per-purpose counts."""
    norm_email = email.strip().lower()
    now = datetime.now(timezone.utc)
    hourly_limit = int(current_app.config.get("OTP_HOURLY_LIMIT_PER_EMAIL", 5))
    daily_limit = int(current_app.config.get("OTP_DAILY_LIMIT_PER_EMAIL", 10))
    hour_ago_iso = _fmt_iso(now - timedelta(hours=1))
    today_prefix = _today_utc_prefix()

    effective_cid = customer_id
    if effective_cid is None:
        cust_match = session.execute(
            select(Customer.id).where(Customer.email == norm_email)
        ).scalar_one_or_none()
        if cust_match is not None:
            effective_cid = int(cust_match)

    person_filter = (
        or_(
            EmailVerificationOtp.customer_id == effective_cid,
            EmailVerificationOtp.email == norm_email,
        )
        if effective_cid is not None
        else (EmailVerificationOtp.email == norm_email)
    )

    hour_rows = (
        session.execute(
            select(EmailVerificationOtp.created_at, EmailVerificationOtp.purpose)
            .where(
                person_filter,
                EmailVerificationOtp.purpose.in_(CUSTOMER_OTP_PURPOSES),
                EmailVerificationOtp.delivery_status == "smtp_accepted",
                EmailVerificationOtp.created_at >= hour_ago_iso,
            )
            .order_by(EmailVerificationOtp.created_at.asc())
        )
        .all()
    )
    hourly_count = len(hour_rows)
    purpose_hourly_count = sum(1 for _, row_purpose in hour_rows if row_purpose == purpose)
    hourly_retry_sec = 0
    if hourly_count >= hourly_limit and hour_rows:
        oldest_in_hour = _parse_iso(str(hour_rows[0][0]))
        hourly_retry_sec = max(1, int((oldest_in_hour + timedelta(hours=1) - now).total_seconds()))

    daily_rows = (
        session.execute(
            select(EmailVerificationOtp.purpose)
            .where(
                person_filter,
                EmailVerificationOtp.purpose.in_(CUSTOMER_OTP_PURPOSES),
                EmailVerificationOtp.delivery_status == "smtp_accepted",
                EmailVerificationOtp.created_at.like(f"{today_prefix}%"),
            )
        )
        .scalars()
        .all()
    )
    daily_count = len(daily_rows)
    purpose_daily_count = sum(1 for row_purpose in daily_rows if row_purpose == purpose)
    daily_retry_sec = 0
    if daily_count >= daily_limit:
        tomorrow_utc = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        daily_retry_sec = max(1, int((tomorrow_utc - now).total_seconds()))

    return {
        "customerId": effective_cid,
        "scope": "per_person",
        "hourlyCount": hourly_count,
        "purposeHourlyCount": purpose_hourly_count,
        "hourlyLimit": hourly_limit,
        "hourlyReached": hourly_count >= hourly_limit,
        "hourlyRetryAfterSeconds": hourly_retry_sec,
        "dailyCount": daily_count,
        "purposeDailyCount": purpose_daily_count,
        "dailyLimit": daily_limit,
        "dailyReached": daily_count >= daily_limit,
        "dailyRetryAfterSeconds": daily_retry_sec,
    }


def is_daily_otp_limit_reached(
    session: Session, email: str, purpose: str, *, customer_id: int | None = None
) -> bool:
    return bool(get_otp_quota_status(session, email, purpose, customer_id=customer_id)["dailyReached"])


def _enforce_destination_non_enumerating_throttle(
    session: Session,
    *,
    norm_email: str,
    purpose: str,
    cooldown_sec: int,
    hourly_limit: int,
    daily_limit: int,
    now: datetime,
) -> None:
    """Apply identical cooldown & per-person hourly/daily tracking for unregistered/inactive emails on forgot_password."""
    cooldown_bucket = f"otp_cd:{purpose}:{norm_email}"
    cd_row = session.execute(
        select(SecurityRateLimit).where(SecurityRateLimit.bucket_key == cooldown_bucket)
    ).scalar_one_or_none()
    if cd_row is not None and cd_row.locked_until:
        until = _parse_iso(cd_row.locked_until)
        if until > now:
            wait_sec = max(1, int((until - now).total_seconds()))
            raise ApiError(
                "OTP_COOLDOWN",
                f"Please wait {wait_sec} seconds before requesting a new OTP.",
                429,
                details={"retryAfterSeconds": wait_sec},
            )

    # Enforce aggregate per-destination email buckets (prevents bypassing via purpose switching)
    check_rate_limit(
        session,
        f"otp_dest_hr_person:{norm_email}",
        max_attempts=hourly_limit,
        window_seconds=3600,
        error_message=f"Hourly limit of {hourly_limit} OTP requests reached. Please try again later.",
    )
    check_rate_limit(
        session,
        f"otp_dest_day_person:{norm_email}",
        max_attempts=daily_limit,
        window_seconds=86400,
        error_message=f"Daily limit of {daily_limit} OTP requests reached.",
    )

    until_iso = _fmt_iso(now + timedelta(seconds=cooldown_sec))
    now_iso = _fmt_iso(now)
    if cd_row is None:
        session.add(
            SecurityRateLimit(
                bucket_key=cooldown_bucket,
                window_start=now_iso,
                attempt_count=1,
                locked_until=until_iso,
                updated_at=now_iso,
            )
        )
    else:
        cd_row.window_start = now_iso
        cd_row.attempt_count += 1
        cd_row.locked_until = until_iso
        cd_row.updated_at = now_iso
    session.commit()


def send_email_otp(
    session: Session,
    *,
    email: str,
    purpose: str,
    registration_session_token: str | None = None,
    customer_id: int | None = None,
) -> dict:
    """Issue a new 6-digit Customer OTP and send via Brevo SMTP enforcing per-person 5/hr & 10/day quotas."""
    if purpose == "owner_verification":
        raise ApiError(
            "ADMIN_ENDPOINT_REQUIRED",
            "Owner verification OTPs must be sent through Database 2 /api/admin/send-otp.",
            403,
        )
    if purpose not in CUSTOMER_OTP_PURPOSES:
        raise ApiError("INVALID_OTP_PURPOSE", "Unsupported customer OTP purpose.", 400)

    norm_email = email.strip().lower()
    now = datetime.now(timezone.utc)
    cooldown_sec = int(current_app.config.get("OTP_RESEND_COOLDOWN", 60))
    expiry_min = int(current_app.config.get("OTP_EXPIRY_MINUTES", 5))
    max_attempts = int(current_app.config.get("OTP_MAX_ATTEMPTS", 5))
    hourly_limit = int(current_app.config.get("OTP_HOURLY_LIMIT_PER_EMAIL", 5))
    daily_limit = int(current_app.config.get("OTP_DAILY_LIMIT_PER_EMAIL", 10))
    otp_len = int(current_app.config.get("OTP_LENGTH", 6))
    ip_addr = request.remote_addr if request else None

    if ip_addr:
        check_rate_limit(
            session,
            f"otp_send_ip:{ip_addr}",
            max_attempts=30,
            window_seconds=3600,
            error_message="Too many OTP requests from this network address. Try again later.",
        )

    resolved_customer_id = customer_id
    reg_sess: RegistrationSession | None = None
    if purpose == "registration":
        existing_cust = session.execute(
            select(Customer).where(Customer.email == norm_email)
        ).scalar_one_or_none()
        if existing_cust is not None:
            raise ApiError(
                "EMAIL_ALREADY_REGISTERED",
                "An account with this email address already exists. Please sign in.",
                409,
            )
        if registration_session_token:
            reg_sess = session.execute(
                select(RegistrationSession).where(
                    RegistrationSession.session_token_hash == digest_token(registration_session_token),
                    RegistrationSession.status == "active",
                )
            ).scalar_one_or_none()
            if reg_sess is not None:
                if reg_sess.email and reg_sess.email != norm_email:
                    reg_sess.email_verified = 0
                    reg_sess.verified_otp_id = None
                reg_sess.email = norm_email
    elif purpose == "forgot_password":
        existing_cust = session.execute(
            select(Customer).where(Customer.email == norm_email)
        ).scalar_one_or_none()
        if existing_cust is None or existing_cust.is_active != 1:
            _enforce_destination_non_enumerating_throttle(
                session,
                norm_email=norm_email,
                purpose=purpose,
                cooldown_sec=cooldown_sec,
                hourly_limit=hourly_limit,
                daily_limit=daily_limit,
                now=now,
            )
            record_audit_log(
                session,
                customer_id=existing_cust.id if existing_cust is not None else None,
                action="forgot_password_otp_suppressed",
                entity_type="email_verification_otp",
                entity_id=purpose,
                metadata={"reason": "non_enumerating_neutral"},
            )
            session.commit()
            return {
                "status": "smtp_accepted",
                "message": "If an account exists for that email address, an OTP has been sent (check inbox/spam).",
                "expiresInSeconds": expiry_min * 60,
                "resendCooldownSeconds": cooldown_sec,
                "dailyLimitReached": False,
            }
        resolved_customer_id = existing_cust.id
    elif purpose in {"account_reactivation", "card_reactivation"}:
        existing_cust = session.execute(
            select(Customer).where(Customer.email == norm_email)
        ).scalar_one_or_none()
        if existing_cust is None:
            raise ApiError(
                "EMAIL_NOT_REGISTERED",
                "No Mockstra Bank account was found for that email address in this environment.",
                404,
            )
        if existing_cust.is_active != 1:
            raise ApiError("CUSTOMER_DISABLED", "This customer profile is disabled.", 403)
        if resolved_customer_id is not None and int(resolved_customer_id) != int(existing_cust.id):
            raise ApiError(
                "EMAIL_CUSTOMER_MISMATCH",
                "Email address does not match the authenticated customer account.",
                403,
            )
        resolved_customer_id = existing_cust.id

    latest = session.execute(
        select(EmailVerificationOtp)
        .where(
            EmailVerificationOtp.email == norm_email,
            EmailVerificationOtp.purpose == purpose,
            EmailVerificationOtp.delivery_status == "smtp_accepted",
        )
        .order_by(EmailVerificationOtp.id.desc())
        .limit(1)
    ).scalar_one_or_none()

    if latest is not None:
        resend_dt = _parse_iso(latest.resend_available_at)
        if resend_dt > now:
            wait_sec = max(1, int((resend_dt - now).total_seconds()))
            raise ApiError(
                "OTP_COOLDOWN",
                f"Please wait {wait_sec} seconds before requesting a new OTP.",
                429,
                details={"retryAfterSeconds": wait_sec},
            )

    quota = get_otp_quota_status(
        session,
        norm_email,
        purpose,
        customer_id=resolved_customer_id,
    )
    if quota["dailyReached"]:
        retry_sec = int(quota["dailyRetryAfterSeconds"])
        raise ApiError(
            "OTP_DAILY_LIMIT_REACHED",
            f"Daily per-person limit of {quota['dailyLimit']} OTP requests reached. Try again in {_format_wait_seconds(retry_sec)} or use your enrolled recovery method.",
            429,
            details={
                "dailyLimitReached": True,
                "retryAfterSeconds": retry_sec,
                "scope": "per_person",
                "dailyCount": quota["dailyCount"],
                "purposeDailyCount": quota["purposeDailyCount"],
            },
        )
    if quota["hourlyReached"]:
        retry_sec = int(quota["hourlyRetryAfterSeconds"])
        raise ApiError(
            "OTP_HOURLY_LIMIT_REACHED",
            f"Hourly per-person limit of {quota['hourlyLimit']} OTP requests reached. Another request is available in {_format_wait_seconds(retry_sec)}.",
            429,
            details={
                "hourlyLimitReached": True,
                "retryAfterSeconds": retry_sec,
                "scope": "per_person",
                "hourlyCount": quota["hourlyCount"],
                "purposeHourlyCount": quota["purposeHourlyCount"],
            },
        )

    raw_otp = generate_secure_otp(otp_len)
    otp_digest = hash_otp(raw_otp, norm_email, purpose, current_app.config["SECRET_KEY"])

    otp_row = EmailVerificationOtp(
        email=norm_email,
        purpose=purpose,
        registration_session_id=reg_sess.id if reg_sess else None,
        customer_id=resolved_customer_id,
        otp_hash=otp_digest,
        attempts=0,
        max_attempts=max_attempts,
        status="pending",
        expires_at=_fmt_iso(now + timedelta(minutes=expiry_min)),
        resend_available_at=_fmt_iso(now + timedelta(seconds=cooldown_sec)),
        delivery_status="queued",
        request_ip=ip_addr,
    )
    session.add(otp_row)
    session.flush()

    try:
        send_otp_via_brevo_smtp(recipient_email=norm_email, otp_code=raw_otp, purpose=purpose)
    except ApiError as exc:
        otp_row.delivery_status = "failed"
        otp_row.status = "invalidated"
        otp_row.smtp_error_code = exc.code
        record_audit_log(
            session,
            customer_id=resolved_customer_id,
            action="otp_delivery_failed",
            entity_type="email_verification_otp",
            entity_id=str(otp_row.id),
            metadata={"purpose": purpose, "error": exc.code},
        )
        session.commit()
        raise

    session.execute(
        update(EmailVerificationOtp)
        .where(
            EmailVerificationOtp.email == norm_email,
            EmailVerificationOtp.purpose == purpose,
            EmailVerificationOtp.status == "pending",
            EmailVerificationOtp.id != otp_row.id,
        )
        .values(status="invalidated")
    )
    otp_row.delivery_status = "smtp_accepted"
    record_audit_log(
        session,
        customer_id=resolved_customer_id,
        action="otp_sent_smtp",
        entity_type="email_verification_otp",
        entity_id=str(otp_row.id),
        metadata={
            "purpose": purpose,
            "personHourlyCount": quota["hourlyCount"] + 1,
            "personDailyCount": quota["dailyCount"] + 1,
            "purposeHourlyCount": quota["purposeHourlyCount"] + 1,
            "purposeDailyCount": quota["purposeDailyCount"] + 1,
        },
    )
    session.commit()

    return {
        "status": "smtp_accepted",
        "message": (
            "If an account exists for that email address, an OTP has been sent (check inbox/spam)."
            if purpose == "forgot_password"
            else "OTP Sent Successfully via Brevo SMTP (check inbox/spam)."
        ),
        "expiresInSeconds": expiry_min * 60,
        "resendCooldownSeconds": cooldown_sec,
        "dailyLimitReached": False,
    }


def verify_email_otp(
    session: Session,
    *,
    email: str,
    otp: str,
    purpose: str,
    registration_session_token: str | None = None,
    mark_verified_in_session: bool = True,
    expected_customer_id: int | None = None,
) -> EmailVerificationOtp:
    """Verify a submitted 6-digit Customer OTP enforcing expiry, single use, ownership, and attempt limits."""
    if purpose == "owner_verification":
        raise ApiError(
            "ADMIN_ENDPOINT_REQUIRED",
            "Owner verification OTPs must be verified through Database 2 /api/admin/verify-otp.",
            403,
        )
    norm_email = email.strip().lower()
    now = datetime.now(timezone.utc)

    latest = session.execute(
        select(EmailVerificationOtp)
        .where(
            EmailVerificationOtp.email == norm_email,
            EmailVerificationOtp.purpose == purpose,
            EmailVerificationOtp.delivery_status == "smtp_accepted",
        )
        .order_by(EmailVerificationOtp.id.desc())
        .limit(1)
    ).scalar_one_or_none()

    if latest is None:
        if purpose == "forgot_password":
            raise ApiError(
                "INVALID_OTP",
                "Invalid or expired OTP. Please verify your code or request a new OTP.",
                400,
            )
        raise ApiError("OTP_NOT_FOUND", "Invalid OTP: please request a verification OTP first.", 400)

    if (
        expected_customer_id is not None
        and latest.customer_id is not None
        and int(latest.customer_id) != int(expected_customer_id)
    ):
        raise ApiError("EMAIL_CUSTOMER_MISMATCH", "OTP does not belong to the authenticated customer.", 403)

    if latest.status == "verified":
        raise ApiError("OTP_REUSED", "Invalid OTP: this OTP has already been used.", 400)

    if latest.status == "invalidated":
        raise ApiError("OTP_INVALIDATED", "Invalid OTP: a newer OTP was requested.", 400)

    if latest.status == "exhausted" or latest.attempts >= latest.max_attempts:
        latest.status = "exhausted"
        session.commit()
        raise ApiError("OTP_EXHAUSTED", "Maximum OTP verification attempts exceeded. Request a new OTP.", 429)

    if _parse_iso(latest.expires_at) <= now or latest.status == "expired":
        latest.status = "expired"
        session.commit()
        raise ApiError("OTP_EXPIRED", "OTP Expired. Please request a new OTP.", 400)

    if not verify_otp(latest.otp_hash, otp.strip(), norm_email, purpose, current_app.config["SECRET_KEY"]):
        latest.attempts += 1
        if latest.attempts >= latest.max_attempts:
            latest.status = "exhausted"
        session.commit()
        remaining = max(0, latest.max_attempts - latest.attempts)
        raise ApiError(
            "INVALID_OTP",
            f"Invalid OTP. {remaining} attempt(s) remaining.",
            400,
            details={"attemptsRemaining": remaining},
        )

    if purpose == "forgot_password":
        target_cust = (
            session.execute(select(Customer).where(Customer.id == latest.customer_id)).scalar_one_or_none()
            if latest.customer_id is not None
            else session.execute(select(Customer).where(Customer.email == norm_email)).scalar_one_or_none()
        )
        if target_cust is None or target_cust.email.lower() != norm_email or target_cust.is_active != 1:
            raise ApiError(
                "INVALID_OTP",
                "Invalid or expired OTP. Please verify your code or request a new OTP.",
                400,
            )
        latest.customer_id = target_cust.id

    now_iso = _fmt_iso(now)
    latest.status = "verified"
    latest.verified_at = now_iso

    if purpose == "registration" and mark_verified_in_session and registration_session_token:
        reg_sess = session.execute(
            select(RegistrationSession).where(
                RegistrationSession.session_token_hash == digest_token(registration_session_token),
                RegistrationSession.status == "active",
            )
        ).scalar_one_or_none()
        if reg_sess is not None:
            reg_sess.email = norm_email
            reg_sess.email_verified = 1
            reg_sess.verified_otp_id = latest.id

    if purpose == "forgot_password" and latest.customer_id is not None:
        reset_ttl_sec = int(current_app.config.get("PASSWORD_RESET_TOKEN_TTL_SECONDS", 900))
        reset_token = generate_opaque_token(32)
        reset_expires_at = _fmt_iso(now + timedelta(seconds=reset_ttl_sec))
        ip_addr = request.remote_addr if request else None

        session.execute(
            text(
                """
                UPDATE password_reset_authorizations
                SET revoked_at = :now
                WHERE customer_id = :cid
                  AND used_at IS NULL
                  AND revoked_at IS NULL
                """
            ),
            {"now": now_iso, "cid": latest.customer_id},
        )
        session.execute(
            text(
                """
                INSERT INTO password_reset_authorizations (
                    customer_id, email, otp_id, token_hash, expires_at, request_ip
                )
                VALUES (:cid, :email, :otp_id, :token_hash, :expires_at, :ip)
                """
            ),
            {
                "cid": latest.customer_id,
                "email": norm_email,
                "otp_id": latest.id,
                "token_hash": digest_token(reset_token),
                "expires_at": reset_expires_at,
                "ip": ip_addr,
            },
        )
        setattr(latest, "_issued_reset_token", reset_token)
        setattr(latest, "_issued_reset_ttl", reset_ttl_sec)
        record_audit_log(
            session,
            customer_id=latest.customer_id,
            action="password_reset_authorized",
            entity_type="email_verification_otp",
            entity_id=str(latest.id),
            metadata={"purpose": "forgot_password", "expiresInSeconds": reset_ttl_sec},
        )

    record_audit_log(
        session,
        customer_id=latest.customer_id,
        action="otp_verified",
        entity_type="email_verification_otp",
        entity_id=str(latest.id),
        metadata={"purpose": purpose},
    )
    session.commit()
    return latest
