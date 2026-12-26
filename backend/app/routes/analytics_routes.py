"""SQLite-backed Transaction Analytics REST API blueprint."""

from __future__ import annotations

from flask import Blueprint, g, request

from app.extensions import get_db_session
from app.security.decorators import require_auth
from app.services.analytics_service import compute_transaction_analytics
from app.utils.errors import ApiError, ok_response

analytics_bp = Blueprint("analytics", __name__, url_prefix="/api/analytics")


def _analytics_response(period: str, *, require_dates: bool = False):
    date_from = (request.args.get("dateFrom") or "").strip() or None
    date_to = (request.args.get("dateTo") or "").strip() or None
    if require_dates and (not date_from or not date_to):
        raise ApiError(
            "DATE_RANGE_REQUIRED",
            "Both dateFrom and dateTo (YYYY-MM-DD) are required for custom analytics.",
            400,
        )
    db = get_db_session()
    report = compute_transaction_analytics(
        db,
        g.current_customer.id,
        period=period,
        date_from=date_from,
        date_to=date_to,
    )
    return ok_response(report)


@analytics_bp.get("/daily")
@require_auth(require_csrf=False)
def route_analytics_daily():
    return _analytics_response("daily")


@analytics_bp.get("/monthly")
@require_auth(require_csrf=False)
def route_analytics_monthly():
    return _analytics_response("monthly")


@analytics_bp.get("/yearly")
@require_auth(require_csrf=False)
def route_analytics_yearly():
    return _analytics_response("yearly")


@analytics_bp.get("/custom")
@require_auth(require_csrf=False)
def route_analytics_custom():
    return _analytics_response("custom", require_dates=True)
