"""Dashboard summary route returning real SQLite balances, card counts, and KPIs."""

from __future__ import annotations

from flask import Blueprint, g

from app.extensions import get_db_session
from app.security.decorators import require_auth
from app.services.customer_service import get_dashboard_summary
from app.utils.errors import ok_response

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/api/dashboard")


@dashboard_bp.get("/summary")
@require_auth(require_csrf=False)
def route_dashboard_summary():
    db = get_db_session()
    summary = get_dashboard_summary(db, g.current_customer.id)
    return ok_response(summary)
