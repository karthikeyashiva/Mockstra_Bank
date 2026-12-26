"""Customer profile, document BLOB management, account status, and dashboard KPI services."""

from __future__ import annotations

from datetime import date

from flask import current_app
from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from app.models.account import CustomerAccount
from app.models.base import utc_now_iso
from app.models.card import Card
from app.models.customer import (
    Customer,
    CustomerAddress,
    CustomerDocument,
    CustomerProfile,
    CustomerRecoveryQuestion,
    CustomerSignature,
)
from app.models.system import Notification
from app.models.transaction import Transaction
from app.schemas.auth_schema import RECOVERY_QUESTION_TEXTS, UpdateRecoveryQuestionsPayload
from app.schemas.banking_schema import AccountStatusPayload, UpdateProfilePayload
from app.security.file_validation import validate_image_upload, validate_pdf_upload
from app.security.hashing import hash_recovery_answer, sha256_bytes, verify_password
from app.security.rate_limit import check_rate_limit, reset_rate_limit
from app.services.audit_service import record_audit_log
from app.services.auth_service import verify_three_recovery_questions
from app.services.card_service import compute_card_status_counts
from app.services.notification_service import create_notification
from app.services.otp_service import is_daily_otp_limit_reached, verify_email_otp
from app.utils.errors import ApiError
from app.utils.indian_words import format_inr_paise
from app.utils.sqlite_tx import execute_immediate_tx


def _compute_age(dob_iso: str) -> int:
    try:
        birth = date.fromisoformat(dob_iso)
    except ValueError:
        return 0
    today = date.today()
    years = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
    return max(0, years)


def _format_dob_display(dob_iso: str) -> str:
    try:
        dt = date.fromisoformat(dob_iso)
        return dt.strftime("%d/%m/%Y")
    except ValueError:
        return dob_iso


def _serialize_address(addr: CustomerAddress | None) -> dict | None:
    if addr is None:
        return None
    return {
        "id": addr.id,
        "addressType": addr.address_type,
        "houseNumber": addr.house_number,
        "streetArea": addr.street_area,
        "city": addr.city,
        "district": addr.district,
        "state": addr.state,
        "sameAsCurrent": bool(addr.same_as_current),
        "updatedAt": addr.updated_at,
    }


def _serialize_document(doc: CustomerDocument) -> dict:
    return {
        "id": doc.id,
        "docCategory": doc.doc_category,
        "originalFilename": doc.original_filename,
        "mimeType": doc.mime_type,
        "byteSize": int(doc.byte_size),
        "sha256Hex": doc.sha256_hex,
        "isActive": bool(doc.is_active),
        "downloadUrl": f"/api/customer/documents/{doc.id}",
        "uploadedAt": doc.uploaded_at,
    }


def serialize_account(account: CustomerAccount) -> dict:
    return {
        "id": account.id,
        "customerId": account.customer_id,
        "accountNumber": account.account_number,
        "mockIfscCode": account.mock_ifsc_code,
        "accountType": account.account_type,
        "currency": account.currency,
        "balancePaise": int(account.balance_paise),
        "status": account.status,
        "deactivatedAt": account.deactivated_at,
        "deactivationReason": account.deactivation_reason,
        "dailyWithdrawalLimitPaise": int(account.daily_withdrawal_limit_paise),
        "dailyTransferLimitPaise": int(account.daily_transfer_limit_paise),
        "createdAt": account.created_at,
        "updatedAt": account.updated_at,
    }


def serialize_customer_profile(session: Session, customer_id: int) -> dict:
    """Return full authenticated customer profile matching frontend CustomerProfile DTO."""
    customer = session.execute(
        select(Customer).where(Customer.id == customer_id)
    ).scalar_one_or_none()
    if customer is None:
        raise ApiError("CUSTOMER_NOT_FOUND", "Customer record was not found.", 404)

    profile = session.execute(
        select(CustomerProfile).where(CustomerProfile.customer_id == customer_id)
    ).scalar_one_or_none()
    if profile is None:
        raise ApiError("PROFILE_NOT_FOUND", "Customer profile was not found.", 404)

    addresses = session.execute(
        select(CustomerAddress).where(CustomerAddress.customer_id == customer_id)
    ).scalars().all()
    addr_by_type = {a.address_type: a for a in addresses}

    docs = session.execute(
        select(CustomerDocument)
        .where(
            CustomerDocument.customer_id == customer_id,
            CustomerDocument.is_active == 1,
        )
        .order_by(CustomerDocument.id.desc())
    ).scalars().all()

    profile_photo_doc = next((d for d in docs if d.doc_category == "profile_photo"), None)
    pdf_doc = next((d for d in docs if d.doc_category == "pdf_attachment"), None)

    signature = session.execute(
        select(CustomerSignature).where(CustomerSignature.customer_id == customer_id)
    ).scalar_one_or_none()

    recovery_count = (
        session.execute(
            select(func.count(CustomerRecoveryQuestion.id)).where(
                CustomerRecoveryQuestion.customer_id == customer_id
            )
        ).scalar_one()
        or 0
    )

    full_name = " ".join(
        p for p in [profile.first_name, profile.middle_name or "", profile.last_name] if p.strip()
    )
    current_addr = addr_by_type.get("current")
    perm_addr = addr_by_type.get("permanent")

    return {
        "customerId": customer.id,
        "customerCode": customer.customer_code,
        "email": customer.email,
        "emailVerified": bool(customer.email_verified),
        "emailVerifiedAt": customer.email_verified_at,
        "firstName": profile.first_name,
        "middleName": profile.middle_name or "",
        "lastName": profile.last_name,
        "fullName": full_name,
        "gender": profile.gender,
        "dateOfBirth": profile.date_of_birth,
        "age": _compute_age(profile.date_of_birth),
        "mobileNumber": profile.mobile_number,
        "currentAddress": _serialize_address(current_addr),
        "permanentAddress": _serialize_address(perm_addr),
        "profilePhotoUrl": (
            f"/api/customer/documents/{profile_photo_doc.id}"
            if profile_photo_doc is not None
            else None
        ),
        "pdfAttachment": _serialize_document(pdf_doc) if pdf_doc is not None else None,
        "signature": (
            {
                "signatureType": signature.signature_type,
                "typedText": signature.typed_text,
                "fontFamily": signature.font_family,
                "imageUrl": (
                    "/api/customer/signature/blob"
                    if signature.image_blob is not None
                    else None
                ),
                "imageMimeType": signature.image_mime_type,
                "updatedAt": signature.updated_at,
            }
            if signature is not None
            else None
        ),
        "recoveryQuestionsConfigured": int(recovery_count) == 3,
        "createdAt": customer.created_at,
    }


def update_customer_profile(
    session: Session, customer_id: int, payload: UpdateProfilePayload
) -> dict:
    """Update editable customer profile fields and addresses cleanly."""
    profile = session.execute(
        select(CustomerProfile).where(CustomerProfile.customer_id == customer_id)
    ).scalar_one_or_none()
    if profile is None:
        raise ApiError("PROFILE_NOT_FOUND", "Customer profile was not found.", 404)

    now = utc_now_iso()
    if payload.firstName is not None:
        profile.first_name = payload.firstName.strip()
    if payload.middleName is not None:
        profile.middle_name = payload.middleName.strip()
    if payload.lastName is not None:
        profile.last_name = payload.lastName.strip()
    if "mobileNumber" in payload.model_fields_set:
        profile.mobile_number = payload.mobileNumber
    profile.updated_at = now

    current_addr = session.execute(
        select(CustomerAddress).where(
            CustomerAddress.customer_id == customer_id,
            CustomerAddress.address_type == "current",
        )
    ).scalar_one_or_none()
    perm_addr = session.execute(
        select(CustomerAddress).where(
            CustomerAddress.customer_id == customer_id,
            CustomerAddress.address_type == "permanent",
        )
    ).scalar_one_or_none()

    if payload.currentAddress is not None and current_addr is not None:
        current_addr.house_number = payload.currentAddress.houseNumber
        current_addr.street_area = payload.currentAddress.streetArea
        current_addr.city = payload.currentAddress.city
        current_addr.district = payload.currentAddress.district
        current_addr.state = payload.currentAddress.state
        current_addr.updated_at = now

    sync_perm = (
        payload.sameAsCurrentAddress
        if payload.sameAsCurrentAddress is not None
        else (bool(perm_addr.same_as_current) if perm_addr is not None else False)
    )
    if perm_addr is not None:
        if sync_perm and current_addr is not None:
            perm_addr.house_number = current_addr.house_number
            perm_addr.street_area = current_addr.street_area
            perm_addr.city = current_addr.city
            perm_addr.district = current_addr.district
            perm_addr.state = current_addr.state
            perm_addr.same_as_current = 1
            perm_addr.updated_at = now
        elif payload.permanentAddress is not None:
            perm_addr.house_number = payload.permanentAddress.houseNumber
            perm_addr.street_area = payload.permanentAddress.streetArea
            perm_addr.city = payload.permanentAddress.city
            perm_addr.district = payload.permanentAddress.district
            perm_addr.state = payload.permanentAddress.state
            perm_addr.same_as_current = 0
            perm_addr.updated_at = now
        elif payload.sameAsCurrentAddress is False:
            perm_addr.same_as_current = 0
            perm_addr.updated_at = now

    record_audit_log(
        session,
        customer_id=customer_id,
        action="customer_profile_updated",
        entity_type="customer_profile",
        entity_id=str(customer_id),
        metadata={"fieldsUpdated": sorted(payload.model_fields_set)},
    )
    session.commit()
    return serialize_customer_profile(session, customer_id)


def save_customer_document(
    session: Session,
    customer_id: int,
    *,
    doc_category: str,
    raw_bytes: bytes,
    filename: str | None,
) -> dict:
    """Validate and store a profile photo or PDF attachment BLOB in SQLite."""
    max_bytes = int(current_app.config.get("MAX_UPLOAD_BYTES", 10 * 1024 * 1024))
    if doc_category == "profile_photo":
        clean_name, mime_type, byte_size, sha_hex = validate_image_upload(
            raw_bytes, filename, max_bytes
        )
    elif doc_category == "pdf_attachment":
        clean_name, mime_type, byte_size, sha_hex, _ = validate_pdf_upload(
            raw_bytes, filename, max_bytes
        )
    else:
        raise ApiError("INVALID_DOC_CATEGORY", "Unsupported customer document category.", 400)

    def _tx(tx_session: Session) -> dict:
        tx_session.execute(
            update(CustomerDocument)
            .where(
                CustomerDocument.customer_id == customer_id,
                CustomerDocument.doc_category == doc_category,
                CustomerDocument.is_active == 1,
            )
            .values(is_active=0)
        )
        new_doc = CustomerDocument(
            customer_id=customer_id,
            doc_category=doc_category,
            original_filename=clean_name,
            mime_type=mime_type,
            byte_size=byte_size,
            sha256_hex=sha_hex,
            content_blob=raw_bytes,
            is_active=1,
        )
        tx_session.add(new_doc)
        tx_session.flush()
        record_audit_log(
            tx_session,
            customer_id=customer_id,
            action="customer_document_uploaded",
            entity_type="customer_document",
            entity_id=str(new_doc.id),
            metadata={"docCategory": doc_category, "mimeType": mime_type, "byteSize": byte_size},
        )
        return _serialize_document(new_doc)

    return execute_immediate_tx(session, _tx)


def remove_customer_document(session: Session, customer_id: int, doc_category: str) -> dict:
    """Deactivate the active document of a given category for the customer."""
    if doc_category not in {"profile_photo", "pdf_attachment"}:
        raise ApiError("INVALID_DOC_CATEGORY", "Unsupported customer document category.", 400)
    res = session.execute(
        update(CustomerDocument)
        .where(
            CustomerDocument.customer_id == customer_id,
            CustomerDocument.doc_category == doc_category,
            CustomerDocument.is_active == 1,
        )
        .values(is_active=0)
    )
    record_audit_log(
        session,
        customer_id=customer_id,
        action="customer_document_removed",
        entity_type="customer_document",
        entity_id=doc_category,
    )
    session.commit()
    return {"removed": int(res.rowcount or 0) > 0, "docCategory": doc_category}


def list_customer_documents(session: Session, customer_id: int) -> list[dict]:
    rows = (
        session.execute(
            select(CustomerDocument)
            .where(
                CustomerDocument.customer_id == customer_id,
                CustomerDocument.is_active == 1,
            )
            .order_by(CustomerDocument.id.desc())
        )
        .scalars()
        .all()
    )
    return [_serialize_document(d) for d in rows]


def get_customer_document_blob(
    session: Session, customer_id: int, document_id: int
) -> tuple[bytes, str, str]:
    """Return authorized customer's document binary bytes cleanly."""
    doc = session.execute(
        select(CustomerDocument).where(
            CustomerDocument.id == document_id,
            CustomerDocument.customer_id == customer_id,
            CustomerDocument.is_active == 1,
        )
    ).scalar_one_or_none()
    if doc is None:
        raise ApiError("DOCUMENT_NOT_FOUND", "Document was not found.", 404)
    return bytes(doc.content_blob), doc.mime_type, doc.original_filename


def get_customer_signature_blob(session: Session, customer_id: int) -> tuple[bytes, str]:
    """Return authorized customer's signature image BLOB if image-backed."""
    sig = session.execute(
        select(CustomerSignature).where(CustomerSignature.customer_id == customer_id)
    ).scalar_one_or_none()
    if sig is None or sig.image_blob is None:
        raise ApiError("SIGNATURE_IMAGE_NOT_FOUND", "Signature image not available.", 404)
    return bytes(sig.image_blob), (sig.image_mime_type or "image/png")


def change_account_status(
    session: Session, customer_id: int, payload: AccountStatusPayload
) -> dict:
    """Deactivate or securely reactivate the customer's bank account."""
    customer = session.execute(
        select(Customer).where(Customer.id == customer_id)
    ).scalar_one_or_none()
    account = session.execute(
        select(CustomerAccount).where(CustomerAccount.customer_id == customer_id)
    ).scalar_one_or_none()
    if customer is None or account is None:
        raise ApiError("ACCOUNT_NOT_FOUND", "Customer bank account was not found.", 404)

    if payload.action == "deactivate":
        if account.status == "deactivated":
            raise ApiError("ALREADY_DEACTIVATED", "Account is already deactivated.", 400)
        account.status = "deactivated"
        account.deactivated_at = utc_now_iso()
        account.deactivation_reason = (payload.reason or "Customer requested account deactivation").strip()
        create_notification(
            session,
            customer_id=customer_id,
            event_type="account_status_changed",
            title="Bank Account Deactivated",
            message=f"Account {account.account_number} has been deactivated. Financial operations and card applications are disabled until reactivation.",
            related_entity_type="account",
            related_entity_id=account.account_number,
        )
        record_audit_log(
            session,
            customer_id=customer_id,
            action="account_deactivated",
            entity_type="customer_account",
            entity_id=account.account_number,
            metadata={"reason": account.deactivation_reason},
        )
        session.commit()
        return {
            "status": account.status,
            "accountNumber": account.account_number,
            "deactivatedAt": account.deactivated_at,
        }

    # Reactivation requires email OTP or 3-recovery-question fallback
    if account.status == "active":
        raise ApiError("ALREADY_ACTIVE", "Account is already active.", 400)
    if not payload.verificationMode:
        raise ApiError(
            "VERIFICATION_REQUIRED",
            "Account reactivation requires email OTP or recovery questions verification.",
            400,
        )

    if payload.verificationMode == "otp":
        if not payload.otp or len(payload.otp.strip()) != 6 or not payload.otp.strip().isdigit():
            raise ApiError("INVALID_OTP", "A valid 6-digit email OTP is required.", 400)
        verify_email_otp(
            session,
            email=customer.email,
            otp=payload.otp.strip(),
            purpose="account_reactivation",
        )
    else:
        if not is_daily_otp_limit_reached(
            session, customer.email, "account_reactivation", customer_id=customer_id
        ):
            raise ApiError(
                "OTP_REQUIRED",
                "Use Brevo email OTP verification first (recovery questions unlock if daily OTP limit is exhausted).",
                400,
            )
        if not payload.recoveryAnswers or len(payload.recoveryAnswers) != 3:
            raise ApiError("RECOVERY_INCOMPLETE", "All three recovery questions must be answered.", 400)
        verify_three_recovery_questions(
            session,
            customer_id=customer_id,
            answers=payload.recoveryAnswers,
        )

    account.status = "active"
    account.deactivated_at = None
    account.deactivation_reason = None
    create_notification(
        session,
        customer_id=customer_id,
        event_type="account_status_changed",
        title="Bank Account Reactivated",
        message=f"Account {account.account_number} has been reactivated after security verification.",
        related_entity_type="account",
        related_entity_id=account.account_number,
    )
    record_audit_log(
        session,
        customer_id=customer_id,
        action="account_reactivated",
        entity_type="customer_account",
        entity_id=account.account_number,
        metadata={"verificationMode": payload.verificationMode},
    )
    session.commit()
    return {
        "status": account.status,
        "accountNumber": account.account_number,
        "deactivatedAt": None,
    }


def get_authorized_account_balance(
    session: Session,
    customer_id: int,
    *,
    expected_customer_id: int | None = None,
) -> dict:
    """Retrieve verified authenticated customer's live DB1 account balance and masked identifier only."""
    if not customer_id or int(customer_id) <= 0:
        raise ApiError("UNAUTHORIZED", "Authentication required to access live account balance.", 401)
    if expected_customer_id is not None and int(expected_customer_id) != int(customer_id):
        raise ApiError("FORBIDDEN", "You are not authorized to access another customer's account balance.", 403)

    customer = session.execute(select(Customer).where(Customer.id == customer_id)).scalar_one_or_none()
    if customer is None or customer.is_active != 1:
        raise ApiError("UNAUTHORIZED", "Customer account is unavailable.", 401)

    summary = get_dashboard_summary(session, customer_id)
    acct = summary["account"]
    if int(acct["customerId"]) != int(customer_id):
        raise ApiError("FORBIDDEN", "Account ownership verification failed.", 403)

    acct_num = str(acct["accountNumber"])
    masked_acct = f"••••{acct_num[-4:]}"
    balance_paise = int(acct["balancePaise"])
    return {
        "customerId": int(acct["customerId"]),
        "customerCode": str(customer.customer_code),
        "accountNumberLast4": acct_num[-4:],
        "maskedAccountNumber": masked_acct,
        "accountType": acct["accountType"],
        "currency": acct["currency"],
        "balancePaise": balance_paise,
        "balanceFormatted": format_inr_paise(balance_paise),
        "accountStatus": acct["status"],
        "mockIfscCode": acct["mockIfscCode"],
    }


def get_account_reactivation_options(session: Session, customer_id: int) -> dict:
    """Return whether customer recovery questions are unlocked on security tab load without bypassing OTP."""
    customer = session.execute(select(Customer).where(Customer.id == customer_id)).scalar_one_or_none()
    if customer is None:
        raise ApiError("CUSTOMER_NOT_FOUND", "Customer record was not found.", 404)
    q_count = session.execute(
        select(func.count(CustomerRecoveryQuestion.id)).where(
            CustomerRecoveryQuestion.customer_id == customer_id
        )
    ).scalar_one()
    limit_reached = is_daily_otp_limit_reached(
        session, customer.email, "account_reactivation", customer_id=customer_id
    )
    return {
        "otpDailyLimitReached": limit_reached,
        "fallbackAvailable": bool(limit_reached and int(q_count or 0) == 3),
    }


def get_customer_recovery_questions(session: Session, customer_id: int) -> dict:
    """Return configured recovery question numbers and prompts without exposing answer hashes."""
    customer = session.execute(select(Customer).where(Customer.id == customer_id)).scalar_one_or_none()
    if customer is None:
        raise ApiError("CUSTOMER_NOT_FOUND", "Customer record was not found.", 404)

    rows = (
        session.execute(
            select(CustomerRecoveryQuestion)
            .where(CustomerRecoveryQuestion.customer_id == customer_id)
            .order_by(CustomerRecoveryQuestion.question_number.asc())
        )
        .scalars()
        .all()
    )
    return {
        "configured": len(rows) == 3,
        "questions": [
            {
                "questionNumber": int(r.question_number),
                "questionText": r.question_text,
                "updatedAt": r.updated_at,
            }
            for r in rows
        ],
    }


def update_customer_recovery_questions(
    session: Session, customer_id: int, payload: UpdateRecoveryQuestionsPayload
) -> dict:
    """Re-enroll all 3 recovery question answers after verifying account password and Brevo Email OTP."""
    customer = session.execute(select(Customer).where(Customer.id == customer_id)).scalar_one_or_none()
    if customer is None:
        raise ApiError("CUSTOMER_NOT_FOUND", "Customer record was not found.", 404)
    if customer.is_active != 1:
        raise ApiError("CUSTOMER_DISABLED", "This customer profile is disabled.", 403)

    pw_bucket = f"recovery_reenroll_pw:{customer_id}"
    check_rate_limit(
        session,
        pw_bucket,
        max_attempts=5,
        window_seconds=900,
        lockout_seconds=900,
        error_message="Too many incorrect password attempts. Please wait 15 minutes before retrying.",
    )
    if not verify_password(customer.password_hash, payload.currentPassword):
        session.commit()
        raise ApiError("INVALID_PASSWORD", "Current account password is incorrect.", 401)

    reset_rate_limit(session, pw_bucket)
    session.flush()

    verify_email_otp(
        session,
        email=customer.email,
        otp=payload.otp.strip(),
        purpose="account_reactivation",
        expected_customer_id=customer_id,
    )

    recovery_hashes = {
        int(q.questionNumber): hash_recovery_answer(q.answer) for q in payload.recoveryAnswers
    }
    now = utc_now_iso()
    customer_code = customer.customer_code

    def _tx(tx_session: Session) -> None:
        existing_rows = (
            tx_session.execute(
                select(CustomerRecoveryQuestion).where(
                    CustomerRecoveryQuestion.customer_id == customer_id
                )
            )
            .scalars()
            .all()
        )
        by_qnum = {int(r.question_number): r for r in existing_rows}

        for qnum in (1, 2, 3):
            row = by_qnum.get(qnum)
            if row is not None:
                row.question_text = RECOVERY_QUESTION_TEXTS[qnum]
                row.answer_hash = recovery_hashes[qnum]
                row.failed_attempts = 0
                row.locked_until = None
                row.updated_at = now
            else:
                tx_session.add(
                    CustomerRecoveryQuestion(
                        customer_id=customer_id,
                        question_number=qnum,
                        question_text=RECOVERY_QUESTION_TEXTS[qnum],
                        answer_hash=recovery_hashes[qnum],
                        failed_attempts=0,
                        locked_until=None,
                        updated_at=now,
                    )
                )

        reset_rate_limit(tx_session, f"recovery_q:{customer_id}")
        create_notification(
            tx_session,
            customer_id=customer_id,
            event_type="security_warning",
            title="Recovery Questions Updated",
            message="Your three security recovery questions were re-enrolled and recovery attempt counters were reset.",
            related_entity_type="customer",
            related_entity_id=customer_code,
        )
        record_audit_log(
            tx_session,
            customer_id=customer_id,
            action="recovery_questions_reenrolled",
            entity_type="customer",
            entity_id=customer_code,
            metadata={"questionsUpdated": [1, 2, 3]},
        )

    execute_immediate_tx(session, _tx)
    return get_customer_recovery_questions(session, customer_id)


def get_dashboard_summary(session: Session, customer_id: int) -> dict:
    """Compute real SQLite KPI totals and card counts matching frontend DashboardSummary DTO."""
    profile_data = serialize_customer_profile(session, customer_id)
    account = session.execute(
        select(CustomerAccount).where(CustomerAccount.customer_id == customer_id)
    ).scalar_one_or_none()
    if account is None:
        raise ApiError("ACCOUNT_NOT_FOUND", "Primary savings account was not found.", 404)
    account_data = serialize_account(account)

    cards = (
        session.execute(
            select(Card)
            .where(Card.customer_id == customer_id)
            .order_by(Card.created_at.desc(), Card.id.desc())
        )
        .scalars()
        .all()
    )
    active_cards = [c for c in cards if c.status == "active"]
    inactive_cards = [c for c in cards if c.status in {"deactivated", "blocked_pin"}]
    counts = compute_card_status_counts(cards)
    preview_card = active_cards[0] if active_cards else (cards[0] if cards else None)
    deactivated_preview = inactive_cards[0] if inactive_cards else None

    agg = session.execute(
        select(
            func.coalesce(
                func.sum(
                    case(
                        (Transaction.tx_type.in_(["deposit", "atm_deposit"]), Transaction.amount_paise),
                        else_=0,
                    )
                ),
                0,
            ).label("total_deposits"),
            func.coalesce(
                func.sum(
                    case(
                        (Transaction.tx_type.in_(["withdrawal", "atm_withdrawal"]), Transaction.amount_paise),
                        else_=0,
                    )
                ),
                0,
            ).label("total_withdrawals"),
            func.coalesce(
                func.sum(case((Transaction.tx_type == "atm_deposit", Transaction.amount_paise), else_=0)),
                0,
            ).label("atm_deposits"),
            func.coalesce(
                func.sum(case((Transaction.tx_type == "atm_withdrawal", Transaction.amount_paise), else_=0)),
                0,
            ).label("atm_withdrawals"),
            func.coalesce(
                func.sum(case((Transaction.tx_type == "transfer_sent", Transaction.amount_paise), else_=0)),
                0,
            ).label("money_sent"),
            func.coalesce(
                func.sum(case((Transaction.tx_type == "transfer_received", Transaction.amount_paise), else_=0)),
                0,
            ).label("money_received"),
            func.coalesce(
                func.sum(
                    case(
                        (Transaction.tx_type.in_(["transfer_sent", "transfer_received"]), 1),
                        else_=0,
                    )
                ),
                0,
            ).label("transfer_count"),
        ).where(
            Transaction.customer_id == customer_id,
            Transaction.status == "completed",
        )
    ).one()

    unread_count = (
        session.execute(
            select(func.count(Notification.id)).where(
                Notification.customer_id == customer_id,
                Notification.is_read == 0,
            )
        ).scalar_one()
        or 0
    )

    return {
        "profile": profile_data,
        "account": account_data,
        "cardCounts": {
            "activeCards": counts["active"],
            "deactivatedCards": counts["deactivatedTotal"],
            "deactivatedOnlyCards": counts["deactivatedOnly"],
            "blockedPinCards": counts["blockedPin"],
            "totalCards": counts["total"],
        },
        "kpis": {
            "balancePaise": int(account.balance_paise),
            "totalDepositPaise": int(agg.total_deposits),
            "totalWithdrawalPaise": int(agg.total_withdrawals),
            "totalAtmDepositPaise": int(agg.atm_deposits),
            "totalAtmWithdrawalPaise": int(agg.atm_withdrawals),
            "totalMoneySentPaise": int(agg.money_sent),
            "totalMoneyReceivedPaise": int(agg.money_received),
            "totalCardCount": len(cards),
            "moneyTransactionCount": int(agg.transfer_count),
        },
        "unreadNotifications": int(unread_count),
        "primaryCardPreview": (
            {
                "cardUid": preview_card.card_uid,
                "cardCategory": preview_card.card_category,
                "maskedNumber": preview_card.masked_number,
                "expiryMonth": int(preview_card.expiry_month),
                "expiryYear": int(preview_card.expiry_year),
                "status": preview_card.status,
            }
            if preview_card is not None
            else None
        ),
        "deactivatedCardPreview": (
            {
                "cardUid": deactivated_preview.card_uid,
                "cardCategory": deactivated_preview.card_category,
                "maskedNumber": deactivated_preview.masked_number,
                "expiryMonth": int(deactivated_preview.expiry_month),
                "expiryYear": int(deactivated_preview.expiry_year),
                "status": deactivated_preview.status,
            }
            if deactivated_preview is not None
            else None
        ),
    }
