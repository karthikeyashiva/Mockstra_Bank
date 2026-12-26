"""Persistent SQLite notification service for banking and security events."""

from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.base import utc_now_iso
from app.models.system import Notification
from app.utils.errors import ApiError


def create_notification(
    session: Session,
    *,
    customer_id: int,
    event_type: str,
    title: str,
    message: str,
    related_entity_type: str | None = None,
    related_entity_id: str | None = None,
) -> Notification:
    notif = Notification(
        customer_id=customer_id,
        event_type=event_type,
        title=title,
        message=message,
        related_entity_type=related_entity_type,
        related_entity_id=related_entity_id,
        is_read=0,
    )
    session.add(notif)
    return notif


def serialize_notification(row: Notification) -> dict:
    return {
        "id": row.id,
        "eventType": row.event_type,
        "title": row.title,
        "message": row.message,
        "relatedEntityType": row.related_entity_type,
        "relatedEntityId": row.related_entity_id,
        "isRead": bool(row.is_read),
        "readAt": row.read_at,
        "createdAt": row.created_at,
    }


def list_customer_notifications(session: Session, customer_id: int, limit: int = 50) -> dict:
    items = (
        session.execute(
            select(Notification)
            .where(Notification.customer_id == customer_id)
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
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
        "items": [serialize_notification(n) for n in items],
        "unreadCount": int(unread_count),
    }


def mark_notification_read(session: Session, customer_id: int, notification_id: int) -> dict:
    notif = session.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.customer_id == customer_id,
        )
    ).scalar_one_or_none()
    if notif is None:
        raise ApiError("NOTIFICATION_NOT_FOUND", "Notification was not found.", 404)
    if notif.is_read == 0:
        notif.is_read = 1
        notif.read_at = utc_now_iso()
    session.commit()
    return serialize_notification(notif)


def mark_all_notifications_read(session: Session, customer_id: int) -> dict:
    now = utc_now_iso()
    res = session.execute(
        update(Notification)
        .where(Notification.customer_id == customer_id, Notification.is_read == 0)
        .values(is_read=1, read_at=now)
    )
    session.commit()
    return {"markedCount": int(res.rowcount or 0)}
