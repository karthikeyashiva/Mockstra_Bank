"""SQLite-derived Daily, Monthly, Yearly, and Custom Range Transaction Analytics."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.transaction import Transaction
from app.security.decorators import get_primary_account
from app.services.transaction_service import serialize_transaction
from app.utils.errors import ApiError

ANALYTICS_CATEGORIES: list[tuple[str, str, str]] = [
    ("deposit", "Deposit", "credit"),
    ("withdrawal", "Cash Withdrawal", "debit"),
    ("atm_withdrawal", "ATM Withdrawal", "debit"),
    ("atm_deposit", "ATM Deposit", "credit"),
    ("transfer_sent", "Money Transferred", "debit"),
    ("transfer_received", "Money Received", "credit"),
]


def _resolve_date_window(
    period: str, date_from: str | None, date_to: str | None
) -> tuple[str, str]:
    today = date.today()
    if date_from and date_to:
        try:
            d1 = date.fromisoformat(date_from)
            d2 = date.fromisoformat(date_to)
        except ValueError:
            raise ApiError("INVALID_DATE_RANGE", "Dates must use YYYY-MM-DD format.", 400)
        if d1 > d2:
            raise ApiError("INVALID_DATE_RANGE", "Start date must not be after end date.", 400)
        return d1.isoformat(), d2.isoformat()

    if period == "daily":
        return (today - timedelta(days=13)).isoformat(), today.isoformat()
    if period == "monthly":
        start = date(today.year, today.month, 1)
        # Go back 11 months cleanly
        y = start.year
        m = start.month - 11
        while m <= 0:
            m += 12
            y -= 1
        return date(y, m, 1).isoformat(), today.isoformat()
    if period == "yearly":
        return date(today.year - 4, 1, 1).isoformat(), today.isoformat()
    # custom fallback to last 30 days if unspecified
    return (today - timedelta(days=29)).isoformat(), today.isoformat()


def _bucket_key(value_date: str, period: str) -> str:
    if period == "monthly":
        return value_date[:7]
    if period == "yearly":
        return value_date[:4]
    return value_date


def compute_transaction_analytics(
    session: Session,
    customer_id: int,
    *,
    period: str = "daily",
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict:
    """Compute real SQLite analytics across categories, series, and balances."""
    if period not in {"daily", "monthly", "yearly", "custom"}:
        raise ApiError("INVALID_PERIOD", "Period must be daily, monthly, yearly, or custom.", 400)

    account = get_primary_account(session, customer_id, require_active=False)
    start_date, end_date = _resolve_date_window(period, date_from, date_to)

    # Starting balance right before start_date
    prior_tx = session.execute(
        select(Transaction)
        .where(
            Transaction.customer_id == customer_id,
            Transaction.status == "completed",
            Transaction.value_date < start_date,
        )
        .order_by(Transaction.created_at.desc(), Transaction.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    starting_balance_paise = int(prior_tx.balance_after_paise) if prior_tx is not None else 0

    rows = (
        session.execute(
            select(Transaction)
            .where(
                Transaction.customer_id == customer_id,
                Transaction.status == "completed",
                Transaction.value_date >= start_date,
                Transaction.value_date <= end_date,
            )
            .order_by(Transaction.created_at.asc(), Transaction.id.asc())
        )
        .scalars()
        .all()
    )

    cat_totals: dict[str, int] = {k: 0 for k, _, _ in ANALYTICS_CATEGORIES}
    cat_counts: dict[str, int] = {k: 0 for k, _, _ in ANALYTICS_CATEGORIES}
    credit_total = 0
    debit_total = 0

    series_map: dict[str, dict[str, int | str]] = {}
    running_balance = starting_balance_paise

    for tx in rows:
        amt = int(tx.amount_paise)
        if tx.direction == "credit":
            credit_total += amt
            running_balance += amt
        else:
            debit_total += amt
            running_balance -= amt

        if tx.tx_type in cat_totals:
            cat_totals[tx.tx_type] += amt
            cat_counts[tx.tx_type] += 1

        bkey = _bucket_key(tx.value_date, period)
        if bkey not in series_map:
            series_map[bkey] = {
                "bucketLabel": bkey,
                "creditPaise": 0,
                "debitPaise": 0,
                "netFlowPaise": 0,
            }
        b = series_map[bkey]
        if tx.direction == "credit":
            b["creditPaise"] = int(b["creditPaise"]) + amt
            b["netFlowPaise"] = int(b["netFlowPaise"]) + amt
        else:
            b["debitPaise"] = int(b["debitPaise"]) + amt
            b["netFlowPaise"] = int(b["netFlowPaise"]) - amt

    closing_balance_paise = (
        int(rows[-1].balance_after_paise) if rows else starting_balance_paise
    )
    net_cash_flow_paise = credit_total - debit_total

    categories = [
        {
            "category": tx_type,
            "label": label,
            "totalPaise": cat_totals[tx_type],
            "count": cat_counts[tx_type],
            "direction": direction,
        }
        for tx_type, label, direction in ANALYTICS_CATEGORIES
    ]

    return {
        "period": period,
        "startDate": start_date,
        "endDate": end_date,
        "startingBalancePaise": starting_balance_paise,
        "closingBalancePaise": closing_balance_paise,
        "totalCreditPaise": credit_total,
        "totalDebitPaise": debit_total,
        "netCashFlowPaise": net_cash_flow_paise,
        "totalTransactionCount": len(rows),
        "categories": categories,
        "series": [series_map[k] for k in sorted(series_map.keys())],
        "transactions": [serialize_transaction(r) for r in reversed(rows[-100:])],
    }
