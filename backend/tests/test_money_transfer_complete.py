"""Comprehensive E2E tests for privacy-safe, manual-amount Money Transfer."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import io

import pytest
from pypdf import PdfReader
from sqlalchemy import select

from app.extensions import get_db_session
from app.models.account import CustomerAccount
from app.models.system import Notification
from app.models.transaction import Transaction
from app.services import transfer_service
from app.services.transfer_service import MoneyTransferPayload
from tests.conftest import register_customer_via_http


def _deposit_cash(client, csrf_headers: dict[str, str], auth: dict, denominations: dict[str, int]) -> None:
    resp = client.post(
        "/api/deposit",
        headers=csrf_headers,
        json={
            "valueDate": "2026-12-25",
            "entryMode": "auto",
            "targetAccountNumber": auth["accountNumber"],
            "targetIfscCode": auth["mockIfscCode"],
            "denominations": denominations,
        },
    )
    assert resp.status_code == 200, resp.get_json()


def test_privacy_safe_beneficiary_verification_and_photo_lockdown(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lookup verifies matching account+IFSC on same row without leaking private PII or photo."""
    s = register_customer_via_http(
        app, monkeypatch, email="sender.privacy@example.com", first_name="Aarav", last_name="Mehta"
    )
    r = register_customer_via_http(
        app,
        monkeypatch,
        email="beneficiary.secret@example.com",
        first_name="Priya",
        last_name="Nair",
        gender="Female",
        with_photo=True,
    )
    cs, hs, sa = s["client"], s["csrfHeaders"], s["auth"]
    ra = r["auth"]

    # Wrong IFSC paired with valid account number must fail with 404
    mismatch = cs.post(
        "/api/transfer/verify-recipient",
        headers=hs,
        json={"accountNumber": ra["accountNumber"], "mockIfscCode": sa["mockIfscCode"]},
    )
    assert mismatch.status_code == 404
    assert mismatch.get_json()["error"]["code"] == "RECIPIENT_NOT_FOUND"

    # Self-transfer blocked
    self_lookup = cs.post(
        "/api/transfer/verify-recipient",
        headers=hs,
        json={"accountNumber": sa["accountNumber"], "mockIfscCode": sa["mockIfscCode"]},
    )
    assert self_lookup.status_code == 400
    assert self_lookup.get_json()["error"]["code"] == "SELF_TRANSFER_NOT_ALLOWED"

    # Valid lookup returns strictly permitted privacy-safe fields
    ok = cs.post(
        "/api/transfer/verify-recipient",
        headers=hs,
        json={"accountNumber": ra["accountNumber"], "mockIfscCode": ra["mockIfscCode"].lower()},
    )
    assert ok.status_code == 200
    data = ok.get_json()["data"]
    assert set(data.keys()) == {
        "maskedAccountNumber",
        "accountLast4",
        "mockIfscCode",
        "recipientName",
        "recipientEmailMasked",
        "accountStatus",
        "verified",
    }
    assert data["maskedAccountNumber"] == f"•••• •••• •••• {ra['accountNumber'][-4:]}"
    assert data["accountLast4"] == ra["accountNumber"][-4:]
    assert data["mockIfscCode"] == ra["mockIfscCode"]
    assert data["recipientName"] == "Priya Nair"
    assert data["recipientEmailMasked"].endswith("@example.com")
    assert "beneficiary.secret" not in data["recipientEmailMasked"]
    assert ra["accountNumber"] not in str(data)
    assert data["accountStatus"] == "active"
    assert data["verified"] is True

    # Ensure sensitive keys are strictly absent
    for forbidden in (
        "accountNumber",
        "recipientGender",
        "recipientMobileMasked",
        "recipientPhotoUrl",
        "signature",
    ):
        assert forbidden not in data

    # Recipient photo endpoint must not leak beneficiary portrait
    photo_resp = cs.get(
        f"/api/transfer/recipient-photo?accountNumber={ra['accountNumber']}&mockIfscCode={ra['mockIfscCode']}"
    )
    assert photo_resp.status_code == 403
    assert photo_resp.get_json()["error"]["code"] == "RECIPIENT_PHOTO_RESTRICTED"


def test_recipient_lookup_rate_limit_enforced(app, monkeypatch: pytest.MonkeyPatch) -> None:
    """Repeated beneficiary lookups exceeding limit return 429 RATE_LIMITED."""
    s = register_customer_via_http(app, monkeypatch, email="ratelimit.sender@example.com")
    r = register_customer_via_http(app, monkeypatch, email="ratelimit.rec@example.com")
    cs, hs, ra = s["client"], s["csrfHeaders"], r["auth"]

    for _ in range(30):
        res = cs.post(
            "/api/transfer/verify-recipient",
            headers=hs,
            json={"accountNumber": ra["accountNumber"], "mockIfscCode": ra["mockIfscCode"]},
        )
        assert res.status_code == 200

    blocked = cs.post(
        "/api/transfer/verify-recipient",
        headers=hs,
        json={"accountNumber": ra["accountNumber"], "mockIfscCode": ra["mockIfscCode"]},
    )
    assert blocked.status_code == 429
    assert blocked.get_json()["error"]["code"] == "RATE_LIMITED"


def test_manual_amount_transfer_atomic_notifications_idempotency_and_blank_description(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Manual numeric transfer works without denominations, emits exact notifications, and enforces idempotency."""
    s = register_customer_via_http(
        app, monkeypatch, email="manual.sender@example.com", first_name="Rohan", last_name="Kapoor"
    )
    r = register_customer_via_http(
        app, monkeypatch, email="manual.rec@example.com", first_name="Ananya", last_name="Verma"
    )
    cs, hs, sa = s["client"], s["csrfHeaders"], s["auth"]
    cr, ra = r["client"], r["auth"]

    _deposit_cash(cs, hs, sa, {"2000": 5})  # ₹10,000.00 = 1,000,000 paise

    # Reject invalid manual amounts cleanly
    for bad_payload in (
        {"amountPaise": 0},
        {"amountPaise": -500},
        {"amountPaise": 12.5},
        {"amountPaise": True},
        {"amountRupees": "0"},
        {"amountRupees": "-100"},
        {"amountRupees": "10.123"},
        {"amountRupees": "not-a-number"},
    ):
        bad = cs.post(
            "/api/transfer",
            headers=hs,
            json={
                "valueDate": "2026-12-25",
                "recipientAccountNumber": ra["accountNumber"],
                "recipientIfscCode": ra["mockIfscCode"],
                **bad_payload,
            },
        )
        assert bad.status_code == 422

    # Transfer ₹2,500.50 (250,050 paise) directly via amountPaise WITHOUT denominations, blank description
    idem_headers = {**hs, "Idempotency-Key": "manual-trf-001"}
    payload_1 = {
        "valueDate": "2026-12-25",
        "recipientAccountNumber": ra["accountNumber"],
        "recipientIfscCode": ra["mockIfscCode"],
        "amountPaise": 250_050,
        "denominations": {"2000": 99},  # Must be ignored when amountPaise is explicitly supplied!
        "description": "   ",
    }
    resp_1 = cs.post("/api/transfer", headers=idem_headers, json=payload_1)
    assert resp_1.status_code == 200, resp_1.get_json()
    tx_1 = resp_1.get_json()["data"]
    assert tx_1["amountPaise"] == 250_050
    assert tx_1["balanceBeforePaise"] == 1_000_000
    assert tx_1["balanceAfterPaise"] == 749_950
    assert tx_1["amountInWords"] == "Two Thousand Five Hundred Rupees and Fifty Paise Only"
    assert tx_1["description"] == ""
    assert tx_1["status"] == "completed"
    assert tx_1["senderName"] == "Rohan Kapoor"
    assert tx_1["beneficiaryName"] == "Ananya Verma"
    assert tx_1["maskedSenderAccount"] == f"•••• •••• •••• {sa['accountNumber'][-4:]}"
    assert tx_1["maskedBeneficiaryAccount"] == f"•••• •••• •••• {ra['accountNumber'][-4:]}"
    assert tx_1["counterpartyAccountNumber"] == tx_1["maskedBeneficiaryAccount"]
    assert tx_1["denominations"] == []

    # Idempotent replay returns same transaction without double-debit
    replay = cs.post("/api/transfer", headers=idem_headers, json=payload_1)
    assert replay.status_code == 200
    assert replay.get_json()["data"]["transactionUid"] == tx_1["transactionUid"]

    # Same Idempotency-Key with altered amount returns 409 conflict
    conflict = cs.post(
        "/api/transfer",
        headers=idem_headers,
        json={**payload_1, "amountPaise": 100_000},
    )
    assert conflict.status_code == 409
    assert conflict.get_json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    # Second transfer using amountRupees decimal string + explicit description
    resp_2 = cs.post(
        "/api/transfer",
        headers={**hs, "Idempotency-Key": "manual-trf-002"},
        json={
            "valueDate": "2026-12-25",
            "recipientAccountNumber": ra["accountNumber"],
            "recipientIfscCode": ra["mockIfscCode"],
            "amountRupees": "1250.75",
            "description": "Studio Rent",
        },
    )
    assert resp_2.status_code == 200, resp_2.get_json()
    tx_2 = resp_2.get_json()["data"]
    assert tx_2["amountPaise"] == 125_075
    assert tx_2["balanceAfterPaise"] == 624_875
    assert tx_2["description"] == "Studio Rent"

    # Verify exact balances & exact required notifications in SQLite
    assert cs.get("/api/dashboard/summary").get_json()["data"]["kpis"]["balancePaise"] == 624_875
    assert cr.get("/api/dashboard/summary").get_json()["data"]["kpis"]["balancePaise"] == 375_125

    with app.app_context():
        db = get_db_session()
        s_notifs = (
            db.execute(
                select(Notification)
                .where(
                    Notification.customer_id == sa["customerId"],
                    Notification.event_type == "transfer_sent",
                )
                .order_by(Notification.id.asc())
            )
            .scalars()
            .all()
        )
        r_notifs = (
            db.execute(
                select(Notification)
                .where(
                    Notification.customer_id == ra["customerId"],
                    Notification.event_type == "transfer_received",
                )
                .order_by(Notification.id.asc())
            )
            .scalars()
            .all()
        )
        assert len(s_notifs) == 2
        assert len(r_notifs) == 2
        assert (
            s_notifs[0].message
            == "Your account has been debited by ₹2,500.50 for a transfer to Ananya Verma."
        )
        assert (
            r_notifs[0].message
            == "Your account has been credited by ₹2,500.50 from Rohan Kapoor."
        )
        assert (
            s_notifs[1].message
            == "Your account has been debited by ₹1,250.75 for a transfer to Ananya Verma."
        )
        assert (
            r_notifs[1].message
            == "Your account has been credited by ₹1,250.75 from Rohan Kapoor."
        )

    # PDF receipt uses masked beneficiary account (never raw 16 digits)
    pdf_resp = cs.get(f"/api/transactions/{tx_2['transactionUid']}/receipt")
    assert pdf_resp.status_code == 200
    pdf_text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf_resp.data)).pages)
    assert tx_2["transactionUid"] in pdf_text
    assert "INR 1,250.75" in pdf_text
    assert ra["accountNumber"] not in pdf_text


def test_transfer_failures_limits_and_atomic_rollback(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mid-transaction failure, daily/single limits, inactive accounts, and currency mismatch roll back cleanly."""
    s = register_customer_via_http(app, monkeypatch, email="fail.sender@example.com", first_name="Kabir")
    r = register_customer_via_http(app, monkeypatch, email="fail.rec@example.com", first_name="Meera")
    cs, hs, sa = s["client"], s["csrfHeaders"], s["auth"]
    cr, hr, ra = r["client"], r["csrfHeaders"], r["auth"]

    _deposit_cash(cs, hs, sa, {"2000": 5})  # ₹10,000

    # Simulate failure right after debit/credit flush -> full rollback of balances, ledger, notifications
    def _boom(*_args, **_kwargs):
        raise RuntimeError("Simulated mid-tx notification persistence failure")

    monkeypatch.setattr(transfer_service, "create_notification", _boom)

    with pytest.raises(RuntimeError):
        with app.app_context():
            transfer_service.execute_money_transfer(
                get_db_session(),
                sa["customerId"],
                MoneyTransferPayload(
                    valueDate="2026-12-25",
                    recipientAccountNumber=ra["accountNumber"],
                    recipientIfscCode=ra["mockIfscCode"],
                    amountPaise=300_000,
                    description="Should rollback",
                ),
            )

    monkeypatch.undo()
    with app.app_context():
        db = get_db_session()
        s_acct = db.execute(
            select(CustomerAccount).where(CustomerAccount.customer_id == sa["customerId"])
        ).scalar_one()
        r_acct = db.execute(
            select(CustomerAccount).where(CustomerAccount.customer_id == ra["customerId"])
        ).scalar_one()
        assert int(s_acct.balance_paise) == 1_000_000
        assert int(r_acct.balance_paise) == 0
        txs = db.execute(
            select(Transaction).where(Transaction.tx_type.in_(["transfer_sent", "transfer_received"]))
        ).scalars().all()
        assert len(txs) == 0

    # Daily limit exceeded check (set sender daily transfer limit to ₹4,000)
    with app.app_context():
        db = get_db_session()
        s_acct = db.execute(
            select(CustomerAccount).where(CustomerAccount.customer_id == sa["customerId"])
        ).scalar_one()
        s_acct.daily_transfer_limit_paise = 400_000
        db.commit()

    over_daily = cs.post(
        "/api/transfer",
        headers=hs,
        json={
            "valueDate": "2026-12-25",
            "recipientAccountNumber": ra["accountNumber"],
            "recipientIfscCode": ra["mockIfscCode"],
            "amountPaise": 450_000,
        },
    )
    assert over_daily.status_code == 400
    assert over_daily.get_json()["error"]["code"] == "DAILY_TRANSFER_LIMIT_EXCEEDED"

    # Single transfer limit check
    over_single = cs.post(
        "/api/transfer",
        headers=hs,
        json={
            "valueDate": "2026-12-25",
            "recipientAccountNumber": ra["accountNumber"],
            "recipientIfscCode": ra["mockIfscCode"],
            "amountPaise": 30_000_000,
        },
    )
    assert over_single.status_code == 400
    assert over_single.get_json()["error"]["code"] == "TRANSFER_LIMIT_EXCEEDED"

    # Deactivated recipient rejected
    assert cr.post("/api/customer/account-status", headers=hr, json={"action": "deactivate"}).status_code == 200
    deact = cs.post(
        "/api/transfer",
        headers=hs,
        json={
            "valueDate": "2026-12-25",
            "recipientAccountNumber": ra["accountNumber"],
            "recipientIfscCode": ra["mockIfscCode"],
            "amountPaise": 100_000,
        },
    )
    assert deact.status_code == 400
    assert deact.get_json()["error"]["code"] == "RECIPIENT_ACCOUNT_INACTIVE"


def test_concurrent_transfers_preserve_balance_and_prevent_overdraft(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Concurrent transfers contending on the same sender account preserve exact monetary conservation."""
    s = register_customer_via_http(app, monkeypatch, email="conc.sender@example.com")
    r = register_customer_via_http(app, monkeypatch, email="conc.rec@example.com")
    cs, hs, sa = s["client"], s["csrfHeaders"], s["auth"]
    ra = r["auth"]

    _deposit_cash(cs, hs, sa, {"2000": 3})  # ₹6,000 = 600,000 paise

    factory = app.extensions["db_session_factory"]

    def _run_concurrent(idx: int) -> str:
        with app.app_context():
            sess = factory()
            try:
                transfer_service.execute_money_transfer(
                    sess,
                    sa["customerId"],
                    MoneyTransferPayload(
                        valueDate="2026-12-25",
                        recipientAccountNumber=ra["accountNumber"],
                        recipientIfscCode=ra["mockIfscCode"],
                        amountPaise=400_000,  # ₹4,000 each -> only ONE can succeed!
                        description=f"Concurrent-{idx}",
                    ),
                )
                return "ok"
            except Exception as exc:
                return getattr(exc, "code", type(exc).__name__)
            finally:
                sess.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(_run_concurrent, [1, 2]))

    assert sorted(outcomes) == ["INSUFFICIENT_FUNDS", "ok"]
    with app.app_context():
        db = get_db_session()
        s_bal = db.execute(
            select(CustomerAccount.balance_paise).where(CustomerAccount.customer_id == sa["customerId"])
        ).scalar_one()
        r_bal = db.execute(
            select(CustomerAccount.balance_paise).where(CustomerAccount.customer_id == ra["customerId"])
        ).scalar_one()
        assert int(s_bal) == 200_000
        assert int(r_bal) == 400_000
        assert int(s_bal) + int(r_bal) == 600_000
