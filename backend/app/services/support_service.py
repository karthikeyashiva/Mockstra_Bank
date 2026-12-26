"""Customer-owned persistent SQLite support request service."""

from __future__ import annotations

import secrets
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.base import utc_now_iso
from app.services.audit_service import record_audit_log
from app.services.notification_service import create_notification
from app.utils.errors import ApiError

ALLOWED_SUPPORT_CATEGORIES = {
    "account",
    "card",
    "transaction",
    "otp_security",
    "general",
}


def _generate_support_uid() -> str:
    return f"SUP-{secrets.token_hex(6).upper()}"


def serialize_support_request(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "requestUid": str(row["request_uid"]),
        "customerId": int(row["customer_id"]),
        "category": str(row["category"]),
        "subject": str(row["subject"]),
        "description": str(row["description"]),
        "status": str(row["status"]),
        "resolutionNote": row["resolution_note"],
        "createdAt": str(row["created_at"]),
        "updatedAt": str(row["updated_at"]),
    }


def create_support_request(
    session: Session,
    customer_id: int,
    *,
    category: str,
    subject: str,
    description: str,
) -> dict[str, Any]:
    """Create and persist a customer-owned support ticket in SQLite."""
    clean_cat = category.strip().lower()
    if clean_cat not in ALLOWED_SUPPORT_CATEGORIES:
        raise ApiError("INVALID_SUPPORT_CATEGORY", "Unsupported support request category.", 400)
    clean_subj = " ".join(subject.strip().split())
    clean_desc = description.strip()
    if len(clean_subj) < 3 or len(clean_subj) > 140:
        raise ApiError("INVALID_SUBJECT", "Subject must be between 3 and 140 characters.", 400)
    if len(clean_desc) < 10 or len(clean_desc) > 2000:
        raise ApiError(
            "INVALID_DESCRIPTION",
            "Description must be between 10 and 2000 characters.",
            400,
        )

    uid = _generate_support_uid()
    now = utc_now_iso()
    session.execute(
        text(
            """
            INSERT INTO support_requests (
                request_uid, customer_id, category, subject, description, status, created_at, updated_at
            )
            VALUES (:uid, :cid, :cat, :subj, :desc, 'open', :now, :now)
            """
        ),
        {
            "uid": uid,
            "cid": customer_id,
            "cat": clean_cat,
            "subj": clean_subj,
            "desc": clean_desc,
            "now": now,
        },
    )
    created = (
        session.execute(
            text(
                """
                SELECT id, request_uid, customer_id, category, subject, description, status,
                       resolution_note, created_at, updated_at
                FROM support_requests
                WHERE request_uid = :uid AND customer_id = :cid
                LIMIT 1
                """
            ),
            {"uid": uid, "cid": customer_id},
        )
        .mappings()
        .one()
    )
    create_notification(
        session,
        customer_id=customer_id,
        event_type="account_status_changed",
        title="Support Request Submitted",
        message=f"Your support request {uid} ({clean_subj}) has been recorded with status Open.",
        related_entity_type="support_request",
        related_entity_id=uid,
    )
    record_audit_log(
        session,
        customer_id=customer_id,
        action="support_request_created",
        entity_type="support_request",
        entity_id=uid,
        metadata={"category": clean_cat},
    )
    session.commit()
    return serialize_support_request(created)


def list_customer_support_requests(session: Session, customer_id: int) -> list[dict[str, Any]]:
    rows = (
        session.execute(
            text(
                """
                SELECT id, request_uid, customer_id, category, subject, description, status,
                       resolution_note, created_at, updated_at
                FROM support_requests
                WHERE customer_id = :cid
                ORDER BY created_at DESC, id DESC
                LIMIT 100
                """
            ),
            {"cid": customer_id},
        )
        .mappings()
        .all()
    )
    return [serialize_support_request(r) for r in rows]


def close_customer_support_request(
    session: Session,
    customer_id: int,
    request_uid: str,
    *,
    note: str | None = None,
) -> dict[str, Any]:
    now = utc_now_iso()
    clean_uid = request_uid.strip().upper()
    row = (
        session.execute(
            text(
                """
                SELECT id, status FROM support_requests
                WHERE request_uid = :uid AND customer_id = :cid
                LIMIT 1
                """
            ),
            {"uid": clean_uid, "cid": customer_id},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise ApiError("SUPPORT_REQUEST_NOT_FOUND", "Support request was not found.", 404)
    if str(row["status"]) == "closed":
        raise ApiError(
            "SUPPORT_REQUEST_ALREADY_CLOSED",
            "Support request is already closed and cannot be reopened or modified.",
            400,
        )

    clean_note = note.strip() if note and note.strip() else None
    session.execute(
        text(
            """
            UPDATE support_requests
            SET status = 'closed',
                resolution_note = coalesce(:note, resolution_note),
                updated_at = :now
            WHERE id = :rid AND customer_id = :cid
            """
        ),
        {"rid": row["id"], "cid": customer_id, "note": clean_note, "now": now},
    )
    record_audit_log(
        session,
        customer_id=customer_id,
        action="support_request_closed",
        entity_type="support_request",
        entity_id=clean_uid,
        metadata={"status": "closed"},
    )
    session.commit()
    updated = (
        session.execute(
            text(
                """
                SELECT id, request_uid, customer_id, category, subject, description, status,
                       resolution_note, created_at, updated_at
                FROM support_requests
                WHERE id = :rid AND customer_id = :cid
                LIMIT 1
                """
            ),
            {"rid": row["id"], "cid": customer_id},
        )
        .mappings()
        .one()
    )
    return serialize_support_request(updated)
