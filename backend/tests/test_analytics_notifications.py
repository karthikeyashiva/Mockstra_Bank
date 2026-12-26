"""HTTP route tests for Analytics, Dashboard KPIs, Notifications, and Account Status Locking."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from app.services import otp_service
from tests.conftest import register_customer_via_http


def test_analytics_periods_categories_notifications_and_account_deactivation(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify SQLite integer-paise analytics across all 6 categories, notification reads, and account locks."""
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    otp_codes: list[str] = []
    orig_gen = otp_service.generate_secure_otp

    def _spy(length: int = 6) -> str:
        c = orig_gen(length)
        otp_codes.append(c)
        return c

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy)

    u1 = register_customer_via_http(app, monkeypatch, email="ana.main@example.com", first_name="Ishaan")
    u2 = register_customer_via_http(app, monkeypatch, email="ana.peer@example.com", first_name="Kavya")
    c1, h1, a1 = u1["client"], u1["csrfHeaders"], u1["auth"]
    c2, h2, a2 = u2["client"], u2["csrfHeaders"], u2["auth"]

    # Create Debit card on u1 + fund u2 to test all 6 categories on u1
    card_id = c1.post(
        "/api/cards/apply",
        headers=h1,
        json={"cardCategory": "debit", "pin": "3141", "confirmPin": "3141"},
    ).get_json()["data"]["card"]["id"]
    atm_tok = c1.post("/api/atm/verify-pin", headers=h1, json={"cardId": card_id, "pin": "3141"}).get_json()["data"]["atmSessionToken"]

    today_dt = date.today()
    d_prev = (today_dt - timedelta(days=1)).isoformat()
    d_today = today_dt.isoformat()

    # 1. Deposit ₹5,000
    c1.post(
        "/api/deposit",
        headers=h1,
        json={
            "valueDate": d_prev,
            "entryMode": "auto",
            "targetAccountNumber": a1["accountNumber"],
            "targetIfscCode": a1["mockIfscCode"],
            "denominations": {"2000": 2, "500": 2},
        },
    )
    # 2. Cash Withdrawal ₹1,000
    c1.post(
        "/api/withdraw",
        headers=h1,
        json={
            "valueDate": d_prev,
            "entryMode": "auto",
            "accountNumber": a1["accountNumber"],
            "mockIfscCode": a1["mockIfscCode"],
            "denominations": {"500": 2},
        },
    )
    # 3. ATM Deposit ₹2,000
    c1.post(
        "/api/atm/transaction",
        headers=h1,
        json={
            "cardId": card_id,
            "atmSessionToken": atm_tok,
            "transactionType": "deposit",
            "amountPaise": 200_000,
        },
    )
    # 4. ATM Withdrawal ₹500
    c1.post(
        "/api/atm/transaction",
        headers=h1,
        json={
            "cardId": card_id,
            "atmSessionToken": atm_tok,
            "transactionType": "withdrawal",
            "amountPaise": 50_000,
        },
    )
    # 5. Money Sent ₹1,500 to u2
    c1.post(
        "/api/transfer",
        headers=h1,
        json={
            "valueDate": d_today,
            "recipientAccountNumber": a2["accountNumber"],
            "recipientIfscCode": a2["mockIfscCode"],
            "denominations": {"500": 3},
        },
    )
    # 6. Money Received ₹400 from u2
    c2.post(
        "/api/transfer",
        headers=h2,
        json={
            "valueDate": d_today,
            "recipientAccountNumber": a1["accountNumber"],
            "recipientIfscCode": a1["mockIfscCode"],
            "denominations": {"200": 2},
        },
    )
    # Expected closing balance on u1 = 5000 - 1000 + 2000 - 500 - 1500 + 400 = ₹4,400 (440000 paise)

    # Verify Dashboard KPIs match ledger identically
    dash = c1.get("/api/dashboard/summary").get_json()["data"]
    assert dash["kpis"]["balancePaise"] == 440_000
    assert dash["kpis"]["totalDepositPaise"] == 700_000
    assert dash["kpis"]["totalWithdrawalPaise"] == 150_000
    assert dash["kpis"]["totalAtmDepositPaise"] == 200_000
    assert dash["kpis"]["totalAtmWithdrawalPaise"] == 50_000
    assert dash["kpis"]["totalMoneySentPaise"] == 150_000
    assert dash["kpis"]["totalMoneyReceivedPaise"] == 40_000
    assert dash["kpis"]["moneyTransactionCount"] == 2

    # Custom analytics across all 6 transaction dates (including today's UTC ATM value_date)
    ana = c1.get(f"/api/analytics/custom?dateFrom={d_prev}&dateTo={d_today}")
    assert ana.status_code == 200
    rep = ana.get_json()["data"]
    assert rep["totalCreditPaise"] == 740_000
    assert rep["totalDebitPaise"] == 300_000
    assert rep["netCashFlowPaise"] == 440_000
    assert rep["startingBalancePaise"] == 0
    assert rep["closingBalancePaise"] == 440_000
    assert rep["totalTransactionCount"] == 6
    by_cat = {c["category"]: c["totalPaise"] for c in rep["categories"]}
    assert by_cat == {
        "deposit": 500_000,
        "withdrawal": 100_000,
        "atm_withdrawal": 50_000,
        "atm_deposit": 200_000,
        "transfer_sent": 150_000,
        "transfer_received": 40_000,
    }

    # Monthly, yearly, daily routes & custom range validation
    assert c1.get("/api/analytics/daily").status_code == 200
    assert c1.get("/api/analytics/monthly").status_code == 200
    assert c1.get("/api/analytics/yearly").status_code == 200
    assert c1.get("/api/analytics/custom").status_code == 400
    assert c1.get("/api/analytics/custom?dateFrom=2026-12-25&dateTo=2026-12-20").status_code == 400

    # Notifications check: u1 has unread notifications; u2 cannot mark u1's notification read
    n_list = c1.get("/api/notifications").get_json()["data"]
    assert n_list["unreadCount"] >= 6
    first_nid = n_list["items"][0]["id"]
    assert c2.patch(f"/api/notifications/{first_nid}/read", headers=h2).status_code == 404

    one_read = c1.patch(f"/api/notifications/{first_nid}/read", headers=h1)
    assert one_read.status_code == 200
    assert one_read.get_json()["data"]["isRead"] is True

    all_read = c1.patch("/api/notifications/read-all", headers=h1)
    assert all_read.status_code == 200
    assert c1.get("/api/notifications").get_json()["data"]["unreadCount"] == 0

    # Deactivate account -> financial transactions & new card applications must return 403
    deact = c1.post("/api/customer/account-status", headers=h1, json={"action": "deactivate", "reason": "Audit pause"})
    assert deact.status_code == 200
    assert (
        c1.post(
            "/api/deposit",
            headers=h1,
            json={
                "valueDate": d_today,
                "entryMode": "auto",
                "targetAccountNumber": a1["accountNumber"],
                "targetIfscCode": a1["mockIfscCode"],
                "denominations": {"100": 1},
            },
        ).status_code
        == 403
    )
    assert (
        c1.post(
            "/api/cards/apply",
            headers=h1,
            json={"cardCategory": "prepaid", "pin": "1234", "confirmPin": "1234"},
        ).status_code
        == 403
    )

    # Reactivate account cleanly via Brevo OTP
    assert (
        c1.post(
            "/api/email/send-otp",
            headers=h1,
            json={"email": u1["email"], "purpose": "account_reactivation"},
        ).status_code
        == 200
    )
    react = c1.post(
        "/api/customer/account-status",
        headers=h1,
        json={"action": "reactivate", "verificationMode": "otp", "otp": otp_codes[-1]},
    )
    assert react.status_code == 200
    assert react.get_json()["data"]["status"] == "active"


def test_blank_profile_name_rejected_deactivated_preview_and_analytics_closing_balance(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify whitespace-only names return 422, dashboard returns deactivatedCardPreview, and analytics closingBalance matches ledger chronology."""
    u = register_customer_via_http(app, monkeypatch, email="closing.bal@example.com", first_name="Ishaan")
    c, h = u["client"], u["csrfHeaders"]

    blank_name = c.put("/api/customer/profile", headers=h, json={"firstName": "   "})
    assert blank_name.status_code == 422

    # Issue a card and deactivate it; confirm dashboard includes deactivatedCardPreview
    card_res = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "debit", "pin": "1122", "confirmPin": "1122"},
    )
    assert card_res.status_code == 201
    cid = card_res.get_json()["data"]["card"]["id"]
    assert c.post("/api/cards/deactivate", headers=h, json={"cardId": cid, "reason": "Test"}).status_code == 200
    dash = c.get("/api/dashboard/summary").get_json()["data"]
    assert dash["deactivatedCardPreview"] is not None
    assert dash["deactivatedCardPreview"]["status"] == "deactivated"

    # Deposit today (balance 500000), then deposit with backdated valueDate 2020-01-15 (balance 700000)
    today_iso = date.today().isoformat()
    assert (
        c.post(
            "/api/deposit",
            headers=h,
            json={
                "valueDate": today_iso,
                "entryMode": "auto",
                "targetAccountNumber": u["auth"]["accountNumber"],
                "targetIfscCode": u["auth"]["mockIfscCode"],
                "denominations": {"500": 10},
            },
        ).status_code
        == 200
    )
    assert (
        c.post(
            "/api/deposit",
            headers=h,
            json={
                "valueDate": "2020-01-15",
                "entryMode": "auto",
                "targetAccountNumber": u["auth"]["accountNumber"],
                "targetIfscCode": u["auth"]["mockIfscCode"],
                "denominations": {"2000": 1},
            },
        ).status_code
        == 200
    )
    analytics = c.get(f"/api/analytics/custom?dateFrom=2020-01-01&dateTo={today_iso}").get_json()["data"]
    assert analytics["closingBalancePaise"] == 700_000
