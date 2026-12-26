"""Customer registration, authentication, and password recovery services."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from flask import current_app, request
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.account import CustomerAccount
from app.models.base import utc_now_iso
from app.models.customer import (
    Customer,
    CustomerAddress,
    CustomerDocument,
    CustomerProfile,
    CustomerRecoveryQuestion,
    CustomerSignature,
    RegistrationSession,
    SecurityRateLimit,
)
from app.security.file_validation import validate_image_upload, validate_pdf_upload
from app.security.hashing import (
    digest_token,
    generate_opaque_token,
    hash_password,
    hash_recovery_answer,
    sha256_bytes,
    verify_password,
    verify_recovery_answer,
)
from app.security.rate_limit import check_rate_limit, reset_rate_limit
from app.security.sessions import create_auth_session, revoke_all_customer_sessions
from app.schemas.auth_schema import (
    RECOVERY_QUESTION_TEXTS,
    LoginPayload,
    RegisterCustomerPayload,
    ResetPasswordPayload,
)
from app.services.audit_service import record_audit_log
from app.services.identifier_service import (
    allocate_account_number,
    allocate_mock_ifsc,
    generate_customer_code,
)
from app.services.notification_service import create_notification
from app.services.otp_service import is_daily_otp_limit_reached
from app.utils.errors import ApiError
from app.utils.sqlite_tx import execute_immediate_tx


def _fmt_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _parse_iso(ts: str) -> datetime:
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return datetime.fromisoformat(ts)


def create_or_get_registration_session(session: Session, raw_token: str | None = None) -> tuple[RegistrationSession, str]:
    """Create or resume a temporary registration draft session (stores zero plaintext secrets)."""
    now = datetime.now(timezone.utc)
    if raw_token:
        reg_sess = session.execute(
            select(RegistrationSession).where(
                RegistrationSession.session_token_hash == digest_token(raw_token),
                RegistrationSession.status == "active",
            )
        ).scalar_one_or_none()
        if reg_sess is not None and _parse_iso(reg_sess.expires_at) > now:
            return reg_sess, raw_token

    new_token = generate_opaque_token(24)
    reg_sess = RegistrationSession(
        session_token_hash=digest_token(new_token),
        draft_payload_json="{}",
        status="active",
        expires_at=_fmt_iso(now + timedelta(hours=6)),
    )
    session.add(reg_sess)
    session.commit()
    return reg_sess, new_token


def _get_active_reg_session(session: Session, raw_token: str) -> RegistrationSession:
    reg_sess = session.execute(
        select(RegistrationSession).where(
            RegistrationSession.session_token_hash == digest_token(raw_token),
            RegistrationSession.status == "active",
        )
    ).scalar_one_or_none()
    if reg_sess is None or _parse_iso(reg_sess.expires_at) <= datetime.now(timezone.utc):
        raise ApiError(
            "REGISTRATION_SESSION_INVALID",
            "Registration session is missing or expired. Please reload registration.",
            400,
        )
    return reg_sess


def upload_registration_media(
    session: Session,
    *,
    raw_token: str,
    media_kind: str,
    raw_bytes: bytes | None,
    filename: str | None,
    signature_type: str | None = None,
    typed_text: str | None = None,
    remove: bool = False,
) -> dict:
    """Persist temporary profile photo, PDF, or signature separately in registration_sessions."""
    reg_sess = _get_active_reg_session(session, raw_token)
    max_bytes = int(current_app.config["MAX_UPLOAD_BYTES"])

    if media_kind == "photo":
        if remove:
            reg_sess.temp_photo_blob = None
            reg_sess.temp_photo_mime = None
            reg_sess.temp_photo_name = None
            session.commit()
            return {"kind": "photo", "removed": True}
        if raw_bytes is None:
            raise ApiError("MISSING_FILE", "Profile photo file is required.", 400)
        clean_name, mime, byte_size, _ = validate_image_upload(raw_bytes, filename, max_bytes)
        reg_sess.temp_photo_blob = raw_bytes
        reg_sess.temp_photo_mime = mime
        reg_sess.temp_photo_name = clean_name
        session.commit()
        return {"kind": "photo", "filename": clean_name, "mimeType": mime, "byteSize": byte_size}

    if media_kind == "pdf":
        if remove:
            reg_sess.temp_pdf_blob = None
            reg_sess.temp_pdf_mime = None
            reg_sess.temp_pdf_name = None
            session.commit()
            return {"kind": "pdf", "removed": True}
        if raw_bytes is None:
            raise ApiError("MISSING_FILE", "PDF file is required.", 400)
        clean_name, mime, byte_size, _, pages = validate_pdf_upload(raw_bytes, filename, max_bytes)
        reg_sess.temp_pdf_blob = raw_bytes
        reg_sess.temp_pdf_mime = mime
        reg_sess.temp_pdf_name = clean_name
        session.commit()
        return {
            "kind": "pdf",
            "filename": clean_name,
            "mimeType": mime,
            "byteSize": byte_size,
            "pageCount": pages,
        }

    if media_kind == "signature":
        if remove:
            reg_sess.temp_signature_type = None
            reg_sess.temp_signature_text = None
            reg_sess.temp_signature_blob = None
            reg_sess.temp_signature_mime = None
            session.commit()
            return {"kind": "signature", "removed": True}
        if signature_type == "type":
            clean_txt = (typed_text or "").strip()
            if not clean_txt:
                raise ApiError("SIGNATURE_REQUIRED", "Typed signature text is required.", 400)
            reg_sess.temp_signature_type = "type"
            reg_sess.temp_signature_text = clean_txt
            reg_sess.temp_signature_blob = None
            reg_sess.temp_signature_mime = None
            session.commit()
            return {"kind": "signature", "signatureType": "type", "typedText": clean_txt}
        if signature_type in {"draw", "upload"}:
            if raw_bytes is None:
                raise ApiError("MISSING_FILE", "Signature image data is required.", 400)
            clean_name, mime, byte_size, _ = validate_image_upload(
                raw_bytes,
                filename,
                max_bytes,
                min_width=40,
                min_height=20,
            )
            reg_sess.temp_signature_type = signature_type
            reg_sess.temp_signature_text = None
            reg_sess.temp_signature_blob = raw_bytes
            reg_sess.temp_signature_mime = mime
            session.commit()
            return {
                "kind": "signature",
                "signatureType": signature_type,
                "filename": clean_name,
                "mimeType": mime,
                "byteSize": byte_size,
            }
        raise ApiError("INVALID_SIGNATURE_TYPE", "Signature type must be type, draw, or upload.", 400)

    raise ApiError("INVALID_MEDIA_KIND", "Unsupported registration media category.", 400)


def complete_customer_registration(
    session: Session,
    payload: RegisterCustomerPayload,
) -> tuple[dict, str]:
    """Transactionally create customer, BLOBs, signature, recovery hashes, and unique account."""
    reg_sess = _get_active_reg_session(session, payload.registrationSessionToken)

    if reg_sess.email_verified != 1 or (reg_sess.email or "").lower() != payload.email:
        raise ApiError(
            "EMAIL_NOT_VERIFIED",
            "Email must be verified via OTP before completing registration.",
            400,
            field_errors={"email": "Verify this email address via Brevo SMTP OTP first."},
        )

    if payload.signatureType in {"draw", "upload"} and not reg_sess.temp_signature_blob:
        raise ApiError(
            "SIGNATURE_REQUIRED",
            "Please save your drawn or uploaded signature image before completing registration.",
            400,
        )

    existing = session.execute(
        select(Customer).where(Customer.email == payload.email)
    ).scalar_one_or_none()
    if existing is not None:
        raise ApiError(
            "EMAIL_ALREADY_REGISTERED",
            "An account with this email address already exists.",
            409,
        )

    perm_addr = payload.currentAddress if payload.sameAsCurrentAddress else payload.permanentAddress
    assert perm_addr is not None

    password_hash = hash_password(payload.password)
    recovery_hashes = {
        q.questionNumber: hash_recovery_answer(q.answer) for q in payload.recoveryAnswers
    }
    ttl_hours = int(current_app.config.get("SESSION_TTL_HOURS", 12))

    def _tx(tx_session: Session) -> tuple[dict, str]:
        # Re-read registration session cleanly inside IMMEDIATE tx
        active_reg = tx_session.execute(
            select(RegistrationSession).where(
                RegistrationSession.id == reg_sess.id,
                RegistrationSession.status == "active",
            )
        ).scalar_one_or_none()
        if active_reg is None:
            raise ApiError("REGISTRATION_ALREADY_COMPLETED", "Registration already completed.", 409)

        dup = tx_session.execute(
            select(Customer).where(Customer.email == payload.email)
        ).scalar_one_or_none()
        if dup is not None:
            raise ApiError("EMAIL_ALREADY_REGISTERED", "Email address already registered.", 409)

        # Allocate unique 16-digit account number and 11-char Mock IFSC inside same IMMEDIATE tx
        account_number = allocate_account_number(tx_session)
        mock_ifsc_code = allocate_mock_ifsc(tx_session)
        temp_code = f"TMP-{generate_opaque_token(8)}"
        now_iso = utc_now_iso()

        customer = Customer(
            customer_code=temp_code,
            email=payload.email,
            password_hash=password_hash,
            role="customer",
            is_active=1,
            email_verified=1,
            email_verified_at=now_iso,
            last_login_at=now_iso,
        )
        tx_session.add(customer)
        tx_session.flush()
        customer.customer_code = generate_customer_code(customer.id)

        tx_session.add(
            CustomerProfile(
                customer_id=customer.id,
                first_name=payload.firstName,
                middle_name=payload.middleName,
                last_name=payload.lastName,
                gender=payload.gender,
                date_of_birth=payload.dateOfBirth,
                mobile_number=payload.mobileNumber,
            )
        )

        tx_session.add(
            CustomerAddress(
                customer_id=customer.id,
                address_type="current",
                house_number=payload.currentAddress.houseNumber,
                street_area=payload.currentAddress.streetArea,
                city=payload.currentAddress.city,
                district=payload.currentAddress.district,
                state=payload.currentAddress.state,
                same_as_current=0,
            )
        )
        tx_session.add(
            CustomerAddress(
                customer_id=customer.id,
                address_type="permanent",
                house_number=perm_addr.houseNumber,
                street_area=perm_addr.streetArea,
                city=perm_addr.city,
                district=perm_addr.district,
                state=perm_addr.state,
                same_as_current=1 if payload.sameAsCurrentAddress else 0,
            )
        )

        # Persist Photo BLOB separately from PDF BLOB
        if active_reg.temp_photo_blob:
            tx_session.add(
                CustomerDocument(
                    customer_id=customer.id,
                    doc_category="profile_photo",
                    original_filename=active_reg.temp_photo_name or "profile.png",
                    mime_type=active_reg.temp_photo_mime or "image/png",
                    byte_size=len(active_reg.temp_photo_blob),
                    sha256_hex=sha256_bytes(active_reg.temp_photo_blob),
                    content_blob=active_reg.temp_photo_blob,
                    is_active=1,
                )
            )

        if active_reg.temp_pdf_blob:
            tx_session.add(
                CustomerDocument(
                    customer_id=customer.id,
                    doc_category="pdf_attachment",
                    original_filename=active_reg.temp_pdf_name or "document.pdf",
                    mime_type=active_reg.temp_pdf_mime or "application/pdf",
                    byte_size=len(active_reg.temp_pdf_blob),
                    sha256_hex=sha256_bytes(active_reg.temp_pdf_blob),
                    content_blob=active_reg.temp_pdf_blob,
                    is_active=1,
                )
            )

        sig_doc_id: int | None = None
        if payload.signatureType == "upload" and active_reg.temp_signature_blob:
            sig_doc = CustomerDocument(
                customer_id=customer.id,
                doc_category="signature_upload",
                original_filename="signature.png",
                mime_type=active_reg.temp_signature_mime or "image/png",
                byte_size=len(active_reg.temp_signature_blob),
                sha256_hex=sha256_bytes(active_reg.temp_signature_blob),
                content_blob=active_reg.temp_signature_blob,
                is_active=1,
            )
            tx_session.add(sig_doc)
            tx_session.flush()
            sig_doc_id = sig_doc.id

        tx_session.add(
            CustomerSignature(
                customer_id=customer.id,
                signature_type=payload.signatureType,
                typed_text=(payload.signatureTypedText or "").strip()
                if payload.signatureType == "type"
                else None,
                font_family="Dancing Script" if payload.signatureType == "type" else None,
                image_blob=active_reg.temp_signature_blob
                if payload.signatureType in {"draw", "upload"}
                else None,
                image_mime_type=active_reg.temp_signature_mime
                if payload.signatureType in {"draw", "upload"}
                else None,
                document_id=sig_doc_id,
            )
        )

        for qnum in (1, 2, 3):
            tx_session.add(
                CustomerRecoveryQuestion(
                    customer_id=customer.id,
                    question_number=qnum,
                    question_text=RECOVERY_QUESTION_TEXTS[qnum],
                    answer_hash=recovery_hashes[qnum],
                )
            )

        account = CustomerAccount(
            customer_id=customer.id,
            account_number=account_number,
            mock_ifsc_code=mock_ifsc_code,
            account_type="savings",
            currency="INR",
            balance_paise=0,
            status="active",
        )
        tx_session.add(account)

        create_notification(
            tx_session,
            customer_id=customer.id,
            event_type="account_status_changed",
            title="Welcome to Mockstra Bank",
            message=f"Your simulated savings account {account_number} ({mock_ifsc_code}) is active with ₹0.00 balance.",
            related_entity_type="account",
            related_entity_id=account_number,
        )

        record_audit_log(
            tx_session,
            customer_id=customer.id,
            action="customer_registered",
            entity_type="customer_account",
            entity_id=account_number,
            metadata={"mockIfscCode": mock_ifsc_code},
        )

        # Clear sensitive temporary blobs from registration session
        active_reg.status = "completed"
        active_reg.temp_photo_blob = None
        active_reg.temp_pdf_blob = None
        active_reg.temp_signature_blob = None
        active_reg.draft_payload_json = json.dumps({"completedCustomerId": customer.id})

        raw_sess, raw_csrf, expires_at = create_auth_session(
            tx_session, customer.id, ttl_hours=ttl_hours
        )
        full_name = " ".join(
            p for p in (payload.firstName, payload.middleName, payload.lastName) if p
        )
        auth_payload = {
            "customerId": customer.id,
            "customerCode": customer.customer_code,
            "email": customer.email,
            "role": customer.role,
            "fullName": full_name,
            "csrfToken": raw_csrf,
            "emailVerified": True,
            "expiresAt": expires_at,
            "accountNumber": account_number,
            "mockIfscCode": mock_ifsc_code,
        }
        return auth_payload, raw_sess

    return execute_immediate_tx(session, _tx)


LOGIN_MAX_ATTEMPTS = 5
LOGIN_LOCKOUT_SECONDS = 900
LOGIN_IP_MAX_ATTEMPTS = 25
LOGIN_IP_WINDOW_SECONDS = 900


def _format_remaining_duration(seconds: int) -> str:
    secs = max(1, int(seconds))
    mins, rem = divmod(secs, 60)
    if mins >= 1 and rem == 0:
        return f"{mins} minute" if mins == 1 else f"{mins} minutes"
    if mins >= 1:
        m_label = "minute" if mins == 1 else "minutes"
        s_label = "second" if rem == 1 else "seconds"
        return f"{mins} {m_label} {rem} {s_label}"
    return "1 second" if secs == 1 else f"{secs} seconds"


def _increment_failure_bucket(
    session: Session,
    *,
    bucket_key: str,
    window_seconds: int,
    max_attempts: int,
    lockout_seconds: int,
    now: datetime,
) -> tuple[SecurityRateLimit, str | None]:
    """Increment persistent failure bucket AFTER password check; set locked_until at max_attempts."""
    now_iso = _fmt_iso(now)
    record = session.execute(
        select(SecurityRateLimit).where(SecurityRateLimit.bucket_key == bucket_key)
    ).scalar_one_or_none()
    if record is None:
        record = SecurityRateLimit(
            bucket_key=bucket_key,
            window_start=now_iso,
            attempt_count=1,
            locked_until=None,
            updated_at=now_iso,
        )
        session.add(record)
    else:
        win_start = _parse_iso(record.window_start)
        if record.locked_until and _parse_iso(record.locked_until) <= now:
            record.locked_until = None
            record.attempt_count = 1
            record.window_start = now_iso
        elif (now - win_start).total_seconds() >= window_seconds:
            record.attempt_count = 1
            record.window_start = now_iso
            record.locked_until = None
        else:
            record.attempt_count += 1
        record.updated_at = now_iso

    locked_until_iso: str | None = None
    if int(record.attempt_count) >= max_attempts:
        locked_until_iso = _fmt_iso(now + timedelta(seconds=lockout_seconds))
        record.locked_until = locked_until_iso
    return record, locked_until_iso


def login_customer(session: Session, payload: LoginPayload) -> tuple[dict, str]:
    """Authenticate email + Argon2id password with synced SQLite lockout & remaining time."""
    ip_addr = request.remote_addr if request else "local"
    now = datetime.now(timezone.utc)
    now_iso = _fmt_iso(now)

    ip_bucket = f"login_ip:{ip_addr}"
    ip_rl = session.execute(
        select(SecurityRateLimit).where(SecurityRateLimit.bucket_key == ip_bucket)
    ).scalar_one_or_none()
    if ip_rl is not None and ip_rl.locked_until:
        ip_lock_dt = _parse_iso(ip_rl.locked_until)
        if ip_lock_dt > now:
            retry_after = max(1, int((ip_lock_dt - now).total_seconds()))
            raise ApiError(
                "RATE_LIMITED",
                f"Too many failed sign-in attempts from this network. Try again in {_format_remaining_duration(retry_after)}.",
                429,
                details={"retryAfterSeconds": retry_after, "lockedUntil": ip_rl.locked_until},
            )
        session.delete(ip_rl)
        session.flush()

    email_bucket = f"login_email:{payload.email}"
    email_rl = session.execute(
        select(SecurityRateLimit).where(SecurityRateLimit.bucket_key == email_bucket)
    ).scalar_one_or_none()
    customer = session.execute(
        select(Customer).where(Customer.email == payload.email)
    ).scalar_one_or_none()

    active_locks: list[datetime] = []
    if email_rl is not None and email_rl.locked_until:
        active_locks.append(_parse_iso(email_rl.locked_until))
    if customer is not None and customer.login_locked_until:
        active_locks.append(_parse_iso(customer.login_locked_until))

    future_locks = [dt for dt in active_locks if dt > now]
    if future_locks:
        lock_dt = max(future_locks)
        retry_after = max(1, int((lock_dt - now).total_seconds()))
        rem_text = _format_remaining_duration(retry_after)
        raise ApiError(
            "RATE_LIMITED",
            f"Account sign-in temporarily locked after repeated failures. Try again in {rem_text} or reset your password.",
            429,
            details={"retryAfterSeconds": retry_after, "lockedUntil": _fmt_iso(lock_dt)},
        )

    # Clear expired lockout/window cleanly so fresh authentication attempts start clean.
    cleanup_needed = False
    if email_rl is not None:
        if email_rl.locked_until or (now - _parse_iso(email_rl.window_start)).total_seconds() >= LOGIN_LOCKOUT_SECONDS:
            session.delete(email_rl)
            email_rl = None
            cleanup_needed = True
    if customer is not None and (customer.login_locked_until is not None or (cleanup_needed and customer.failed_login_count > 0)):
        customer.login_locked_until = None
        if customer.failed_login_count > 0:
            customer.failed_login_count = 0
        cleanup_needed = True
    if cleanup_needed:
        session.commit()

    if customer is None or not verify_password(customer.password_hash, payload.password):
        _, _ = _increment_failure_bucket(
            session,
            bucket_key=ip_bucket,
            window_seconds=LOGIN_IP_WINDOW_SECONDS,
            max_attempts=LOGIN_IP_MAX_ATTEMPTS,
            lockout_seconds=LOGIN_LOCKOUT_SECONDS,
            now=now,
        )
        email_rec, locked_until_iso = _increment_failure_bucket(
            session,
            bucket_key=email_bucket,
            window_seconds=LOGIN_LOCKOUT_SECONDS,
            max_attempts=LOGIN_MAX_ATTEMPTS,
            lockout_seconds=LOGIN_LOCKOUT_SECONDS,
            now=now,
        )
        attempts_used = int(email_rec.attempt_count)
        remaining_attempts = max(0, LOGIN_MAX_ATTEMPTS - attempts_used)

        if customer is not None:
            customer.failed_login_count = attempts_used
            if locked_until_iso:
                customer.login_locked_until = locked_until_iso
                record_audit_log(
                    session,
                    customer_id=customer.id,
                    action="login_locked_out",
                    entity_type="customer",
                    entity_id=str(customer.id),
                    metadata={"failedAttempts": attempts_used, "lockedUntil": locked_until_iso},
                )
                create_notification(
                    session,
                    customer_id=customer.id,
                    event_type="security_warning",
                    title="Account Sign-In Temporarily Locked",
                    message="Sign-in was temporarily locked for 15 minutes after 5 incorrect password attempts. Wait 15 minutes or reset your password via Email OTP.",
                    related_entity_type="customer",
                    related_entity_id=customer.customer_code,
                )
            else:
                record_audit_log(
                    session,
                    customer_id=customer.id,
                    action="login_failed",
                    entity_type="customer",
                    entity_id=str(customer.id),
                    metadata={"failedAttempts": attempts_used, "attemptsRemaining": remaining_attempts},
                )
        session.commit()

        if locked_until_iso:
            raise ApiError(
                "RATE_LIMITED",
                "Account sign-in temporarily locked after repeated failures. Try again in 15 minutes or reset your password.",
                429,
                details={"retryAfterSeconds": LOGIN_LOCKOUT_SECONDS, "lockedUntil": locked_until_iso},
            )
        raise ApiError(
            "INVALID_CREDENTIALS",
            f"Invalid email or password. {remaining_attempts} attempt(s) remaining before temporary lockout.",
            401,
            details={"attemptsRemaining": remaining_attempts},
        )

    if customer.is_active != 1:
        raise ApiError("CUSTOMER_DISABLED", "This profile is disabled.", 403)

    reset_rate_limit(session, email_bucket)
    customer.failed_login_count = 0
    customer.login_locked_until = None
    customer.last_login_at = now_iso

    profile = session.execute(
        select(CustomerProfile).where(CustomerProfile.customer_id == customer.id)
    ).scalar_one()
    full_name = " ".join(
        p for p in (profile.first_name, profile.middle_name, profile.last_name) if p
    )

    ttl_hours = int(current_app.config.get("SESSION_TTL_HOURS", 12))
    raw_sess, raw_csrf, expires_at = create_auth_session(
        session, customer.id, ttl_hours=ttl_hours
    )
    record_audit_log(
        session,
        customer_id=customer.id,
        action="login_succeeded",
        entity_type="customer",
        entity_id=str(customer.id),
    )
    session.commit()

    return (
        {
            "customerId": customer.id,
            "customerCode": customer.customer_code,
            "email": customer.email,
            "role": customer.role,
            "fullName": full_name,
            "csrfToken": raw_csrf,
            "emailVerified": bool(customer.email_verified),
            "expiresAt": expires_at,
        },
        raw_sess,
    )


def get_forgot_password_options(session: Session, email: str) -> dict:
    """Return whether enrolled fallback recovery is unlocked without leaking unverified account details."""
    norm_email = email.strip().lower()
    customer = session.execute(
        select(Customer).where(Customer.email == norm_email, Customer.is_active == 1)
    ).scalar_one_or_none()
    if customer is None:
        return {
            "otpDailyLimitReached": False,
            "fallbackAvailable": False,
            "questions": [],
        }

    enrolled_rows = (
        session.execute(
            select(CustomerRecoveryQuestion)
            .where(CustomerRecoveryQuestion.customer_id == customer.id)
            .order_by(CustomerRecoveryQuestion.question_number.asc())
        )
        .scalars()
        .all()
    )
    has_enrolled_questions = len(enrolled_rows) == 3
    limit_reached = is_daily_otp_limit_reached(
        session, norm_email, "forgot_password", customer_id=customer.id
    )
    fallback_available = bool(has_enrolled_questions and limit_reached)
    return {
        "otpDailyLimitReached": limit_reached,
        "fallbackAvailable": fallback_available,
        "questions": (
            [
                {"questionNumber": int(r.question_number), "questionText": r.question_text}
                for r in enrolled_rows
            ]
            if fallback_available
            else []
        ),
    }


def verify_three_recovery_questions(
    session: Session,
    *,
    customer_id: int,
    answers: list[dict] | list,
) -> None:
    """Verify all three recovery question answers with strict rate limits & lockouts."""
    bucket = f"recovery_q:{customer_id}"
    check_rate_limit(
        session,
        bucket,
        max_attempts=5,
        window_seconds=1800,
        lockout_seconds=1800,
        error_message="Recovery questions locked for 30 minutes due to repeated incorrect answers.",
    )
    session.flush()

    stored_rows = (
        session.execute(
            select(CustomerRecoveryQuestion).where(
                CustomerRecoveryQuestion.customer_id == customer_id
            )
        )
        .scalars()
        .all()
    )
    by_q = {row.question_number: row for row in stored_rows}
    if len(by_q) != 3:
        raise ApiError("RECOVERY_NOT_CONFIGURED", "Recovery questions are not configured.", 400)

    provided: dict[int, str] = {}
    for item in answers:
        qnum = item.questionNumber if hasattr(item, "questionNumber") else int(item["questionNumber"])
        ans = item.answer if hasattr(item, "answer") else str(item["answer"])
        provided[qnum] = ans

    if set(provided.keys()) != {1, 2, 3}:
        raise ApiError("RECOVERY_INCOMPLETE", "All three recovery questions must be answered.", 400)

    all_match = all(
        verify_recovery_answer(by_q[qnum].answer_hash, provided[qnum]) for qnum in (1, 2, 3)
    )
    if not all_match:
        for row in by_q.values():
            row.failed_attempts += 1
        session.commit()
        raise ApiError(
            "RECOVERY_ANSWERS_INVALID",
            "Verification failed: recovery details could not be verified.",
            400,
        )

    reset_rate_limit(session, bucket)
    for row in by_q.values():
        row.failed_attempts = 0
        row.locked_until = None


def reset_customer_password(session: Session, payload: ResetPasswordPayload) -> dict:
    """Validate short-lived single-use reset authorization (or 3 recovery Qs), update password, and clear customer lockout."""
    ip_addr = request.remote_addr if request else "local"
    now = datetime.now(timezone.utc)
    now_iso = _fmt_iso(now)

    check_rate_limit(
        session,
        f"pw_reset_ip:{ip_addr}",
        max_attempts=30,
        window_seconds=900,
        error_message="Too many password reset attempts. Please try again later.",
    )
    session.commit()

    customer = session.execute(
        select(Customer).where(Customer.email == payload.email)
    ).scalar_one_or_none()

    if payload.verificationMode == "otp":
        raw_reset_token = (payload.resetToken or "").strip()
        if not raw_reset_token:
            raise ApiError(
                "RESET_AUTH_MISSING",
                "Password reset authorization is missing. Confirm your Email OTP first.",
                401,
            )

        auth_row = session.execute(
            text(
                """
                SELECT id, customer_id, email, otp_id, expires_at, used_at, revoked_at
                FROM password_reset_authorizations
                WHERE token_hash = :token_hash
                LIMIT 1
                """
            ),
            {"token_hash": digest_token(raw_reset_token)},
        ).mappings().one_or_none()

        if auth_row is None:
            raise ApiError(
                "RESET_AUTH_INVALID",
                "Password reset authorization is invalid. Request and confirm a fresh Email OTP.",
                400,
            )
        if (
            customer is None
            or int(auth_row["customer_id"]) != int(customer.id)
            or str(auth_row["email"]).lower() != customer.email.lower()
        ):
            raise ApiError(
                "RESET_AUTH_CUSTOMER_MISMATCH",
                "Password reset authorization does not match this customer email.",
                403,
            )
        if customer.is_active != 1:
            raise ApiError("CUSTOMER_DISABLED", "This profile is disabled.", 403)
        if auth_row["used_at"] is not None:
            raise ApiError(
                "RESET_AUTH_REUSED",
                "This password reset authorization has already been used. Request and confirm a new Email OTP.",
                400,
            )
        if auth_row["revoked_at"] is not None:
            raise ApiError(
                "RESET_AUTH_REVOKED",
                "This password reset authorization was superseded or revoked. Request and confirm a new Email OTP.",
                400,
            )
        if _parse_iso(str(auth_row["expires_at"])) <= now:
            raise ApiError(
                "RESET_AUTH_EXPIRED",
                "Password reset authorization expired. Request and confirm a fresh Email OTP.",
                400,
            )

        consume = session.execute(
            text(
                """
                UPDATE password_reset_authorizations
                SET used_at = :now
                WHERE id = :auth_id
                  AND customer_id = :cid
                  AND used_at IS NULL
                  AND revoked_at IS NULL
                """
            ),
            {"now": now_iso, "auth_id": auth_row["id"], "cid": customer.id},
        )
        if int(consume.rowcount or 0) != 1:
            raise ApiError(
                "RESET_AUTH_REUSED",
                "This password reset authorization has already been used.",
                400,
            )
    else:
        if customer is None:
            raise ApiError(
                "RESET_VERIFICATION_FAILED",
                "Password reset verification failed. Check your details and try again.",
                400,
            )
        if customer.is_active != 1:
            raise ApiError("CUSTOMER_DISABLED", "This profile is disabled.", 403)
        if not is_daily_otp_limit_reached(
            session, payload.email, "forgot_password", customer_id=customer.id
        ):
            raise ApiError(
                "OTP_REQUIRED",
                "Please use Brevo email OTP verification first (recovery questions unlock once daily OTP limit is reached).",
                400,
            )
        assert payload.recoveryAnswers is not None
        verify_three_recovery_questions(
            session,
            customer_id=customer.id,
            answers=payload.recoveryAnswers,
        )

    assert customer is not None
    customer.password_hash = hash_password(payload.newPassword)
    customer.failed_login_count = 0
    customer.login_locked_until = None
    revoke_all_customer_sessions(session, customer.id)
    reset_rate_limit(session, f"login_email:{customer.email}")
    reset_rate_limit(session, f"pw_reset_ip:{ip_addr}")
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
        {"now": now_iso, "cid": customer.id},
    )

    create_notification(
        session,
        customer_id=customer.id,
        event_type="password_updated",
        title="Password Updated",
        message="Your Mockstra Bank account password was updated and prior sessions were signed out.",
        related_entity_type="customer",
        related_entity_id=customer.customer_code,
    )
    record_audit_log(
        session,
        customer_id=customer.id,
        action="password_reset_completed",
        entity_type="customer",
        entity_id=customer.customer_code,
        metadata={"mode": payload.verificationMode, "lockoutCleared": True},
    )
    session.commit()
    return {"message": "Password updated successfully. Please sign in with your new password."}
