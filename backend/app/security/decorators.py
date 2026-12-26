"""Route decorators enforcing authenticated sessions, CSRF checks, and active accounts."""

from __future__ import annotations

from functools import wraps

from flask import current_app, g, request
from sqlalchemy import select

from app.extensions import get_db_session
from app.models.account import CustomerAccount
from app.models.customer import Customer
from app.security.sessions import get_valid_auth_session, verify_csrf_for_session
from app.utils.errors import ApiError


def _extract_raw_session_token() -> str | None:
    cookie_name = current_app.config["SESSION_COOKIE_NAME"]
    token = request.cookies.get(cookie_name)
    if token:
        return token
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip()
    return None


def require_auth(require_csrf: bool = True):
    """Ensure the request carries a valid non-revoked session and CSRF token on mutations."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            db = get_db_session()
            raw_token = _extract_raw_session_token()
            auth_session = get_valid_auth_session(db, raw_token)
            if auth_session is None:
                raise ApiError("UNAUTHORIZED", "Authentication required. Please sign in.", 401)

            if require_csrf and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
                csrf_header = request.headers.get("X-CSRF-Token")
                if not verify_csrf_for_session(auth_session, csrf_header):
                    raise ApiError(
                        "CSRF_INVALID",
                        "Missing or invalid CSRF token. Please refresh your session.",
                        403,
                    )

            customer = db.execute(
                select(Customer).where(Customer.id == auth_session.customer_id)
            ).scalar_one_or_none()
            if customer is None or customer.is_active != 1:
                raise ApiError("UNAUTHORIZED", "Customer account is unavailable.", 401)

            g.current_customer = customer
            g.current_auth_session = auth_session
            g.current_raw_session_token = raw_token
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def get_primary_account(db, customer_id: int, *, require_active: bool = False) -> CustomerAccount:
    account = db.execute(
        select(CustomerAccount).where(CustomerAccount.customer_id == customer_id)
    ).scalar_one_or_none()
    if account is None:
        raise ApiError("ACCOUNT_NOT_FOUND", "Primary savings account was not found.", 404)
    if require_active and account.status != "active":
        raise ApiError(
            "ACCOUNT_DEACTIVATED",
            "This bank account is currently deactivated. Reactivate your account before conducting transactions or applying for cards.",
            403,
        )
    return account
