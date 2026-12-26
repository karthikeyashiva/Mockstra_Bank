"""Customer notification routes."""

from __future__ import annotations

from flask import Blueprint, g, request

from app.extensions import get_db_session
from app.security.decorators import require_auth
from app.services.notification_service import (
    list_customer_notifications,
    mark_all_notifications_read,
    mark_notification_read,
)
from app.utils.errors import ok_response

notifications_bp = Blueprint("notifications", __name__, url_prefix="/api/notifications")


@notifications_bp.get("")
@require_auth(require_csrf=False)
def route_list_notifications():
    limit = min(100, max(1, request.args.get("limit", default=50, type=int)))
    db = get_db_session()
    data = list_customer_notifications(db, g.current_customer.id, limit=limit)
    return ok_response(data)


@notifications_bp.patch("/<int:notification_id>/read")
@require_auth()
def route_mark_notification_read(notification_id: int):
    db = get_db_session()
    item = mark_notification_read(db, g.current_customer.id, notification_id)
    return ok_response(item)


@notifications_bp.patch("/read-all")
@require_auth()
def route_mark_all_notifications_read():
    db = get_db_session()
    res = mark_all_notifications_read(db, g.current_customer.id)
    return ok_response(res)
