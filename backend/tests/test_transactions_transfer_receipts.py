"""HTTP route tests for Deposit, Withdrawal, Money Transfer, Idempotency, History, and PDF Receipts."""

from __future__ import annotations

import io
import sqlite3

import pytest
from pypdf import PdfReader
from sqlalchemy import text

from app.extensions import get_db_session
from tests.conftest import register_customer_via_http


def test_deposit_withdrawal_ownership_limits_and_idempotency(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enforce integer-paise denomination validation, ownership, no negative balance, and idempotency."""
    u1 = register_customer_via_http(app, monkeypatch, email="tx.owner1@example.com", first_name="Karan")
    u2 = register_customer_via_http(app, monkeypatch, email="tx.owner2@example.com", first_name="Riya")
    c1, h1, a1 = u1["client"], u1["csrfHeaders"], u1["auth"]
    c2, h2, a2 = u2["client"], u2["csrfHeaders"], u2["auth"]

    # Reject negative, fractional, and zero note counts
    for bad_denom in ({"2000": -1}, {"500": 1.5}, {"100": "2.5"}, {"500": 0}):
        bad_resp = c1.post(
            "/api/deposit",
            headers=h1,
            json={
                "valueDate": "2026-12-23",
                "entryMode": "auto",
                "targetAccountNumber": a1["accountNumber"],
                "targetIfscCode": a1["mockIfscCode"],
                "denominations": bad_denom,
            },
        )
        assert bad_resp.status_code == 400

    # Reject unauthorized cross-customer account deposit & withdrawal (403)
    cross_dep = c1.post(
        "/api/deposit",
        headers=h1,
        json={
            "valueDate": "2026-12-23",
            "entryMode": "manual",
            "targetAccountNumber": a2["accountNumber"],
            "targetIfscCode": a2["mockIfscCode"],
            "denominations": {"500": 2},
        },
    )
    assert cross_dep.status_code == 403
    assert cross_dep.get_json()["error"]["code"] == "UNAUTHORIZED_ACCOUNT_ACCESS"

    # Valid deposit of ₹3,300 (2000x1 + 500x2 + 100x3) with Idempotency-Key
    dep_headers = {**h1, "Idempotency-Key": "dep-idem-1001"}
    dep_payload = {
        "valueDate": "2026-12-23",
        "entryMode": "auto",
        "targetAccountNumber": a1["accountNumber"],
        "targetIfscCode": a1["mockIfscCode"],
        "denominations": {"2000": 1, "500": 2, "100": 3},
        "description": "Salary Counter Deposit",
    }
    dep1 = c1.post("/api/deposit", headers=dep_headers, json=dep_payload)
    assert dep1.status_code == 200
    tx_data = dep1.get_json()["data"]
    assert tx_data["amountPaise"] == 330_000
    assert tx_data["balanceAfterPaise"] == 330_000
    assert tx_data["amountInWords"] == "Three Thousand Three Hundred Rupees Only"

    # Identical retry returns cached transaction WITHOUT double-crediting
    dep_replay = c1.post("/api/deposit", headers=dep_headers, json=dep_payload)
    assert dep_replay.status_code == 200
    assert dep_replay.get_json()["data"]["transactionUid"] == tx_data["transactionUid"]
    assert c1.get("/api/dashboard/summary").get_json()["data"]["kpis"]["balancePaise"] == 330_000

    # Same Idempotency-Key with altered payload -> 409 conflict
    dep_conflict = c1.post(
        "/api/deposit",
        headers=dep_headers,
        json={**dep_payload, "denominations": {"500": 1}},
    )
    assert dep_conflict.status_code == 409
    assert dep_conflict.get_json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    # Attempting to withdraw more than balance fails cleanly without going negative
    over_wd = c1.post(
        "/api/withdraw",
        headers=h1,
        json={
            "valueDate": "2026-12-23",
            "entryMode": "auto",
            "accountNumber": a1["accountNumber"],
            "mockIfscCode": a1["mockIfscCode"],
            "denominations": {"2000": 2},
        },
    )
    assert over_wd.status_code == 400
    assert over_wd.get_json()["error"]["code"] == "INSUFFICIENT_FUNDS"

    # Cross-account withdrawal rejected cleanly
    cross_wd = c2.post(
        "/api/withdraw",
        headers=h2,
        json={
            "valueDate": "2026-12-23",
            "entryMode": "manual",
            "accountNumber": a1["accountNumber"],
            "mockIfscCode": a1["mockIfscCode"],
            "denominations": {"500": 1},
        },
    )
    assert cross_wd.status_code == 403

    # Valid withdrawal of ₹1,300 leaves ₹2,000
    wd_ok = c1.post(
        "/api/withdraw",
        headers={**h1, "Idempotency-Key": "wd-idem-2001"},
        json={
            "valueDate": "2026-12-23",
            "entryMode": "auto",
            "accountNumber": a1["accountNumber"],
            "mockIfscCode": a1["mockIfscCode"],
            "denominations": {"500": 2, "100": 3},
        },
    )
    assert wd_ok.status_code == 200
    assert wd_ok.get_json()["data"]["balanceAfterPaise"] == 200_000

    # Deposit/withdrawal histories return exact scoped records
    assert c1.get("/api/deposit/history").get_json()["data"]["total"] == 1
    assert c1.get("/api/withdraw/history").get_json()["data"]["total"] == 1


def test_atomic_money_transfer_history_pdf_receipts_and_immutability_triggers(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify atomic transfer debit+credit, rollback, searchable history, PDF receipts, and DB immutability."""
    s = register_customer_via_http(app, monkeypatch, email="sender.tx@example.com", first_name="Nikhil", last_name="Sen")
    r = register_customer_via_http(app, monkeypatch, email="receiver.tx@example.com", first_name="Tanya", last_name="Roy")
    cs, hs, sa = s["client"], s["csrfHeaders"], s["auth"]
    cr, ra = r["client"], r["auth"]

    # Fund sender with ₹10,000
    assert (
        cs.post(
            "/api/deposit",
            headers=hs,
            json={
                "valueDate": "2026-12-23",
                "entryMode": "auto",
                "targetAccountNumber": sa["accountNumber"],
                "targetIfscCode": sa["mockIfscCode"],
                "denominations": {"2000": 5},
            },
        ).status_code
        == 200
    )

    # Self-transfer blocked
    self_v = cs.post(
        "/api/transfer/verify-recipient",
        headers=hs,
        json={"accountNumber": sa["accountNumber"], "mockIfscCode": sa["mockIfscCode"]},
    )
    assert self_v.status_code == 400
    assert self_v.get_json()["error"]["code"] == "SELF_TRANSFER_NOT_ALLOWED"

    # Recipient lookup returns masked email & active status
    ver = cs.post(
        "/api/transfer/verify-recipient",
        headers=hs,
        json={"accountNumber": ra["accountNumber"], "mockIfscCode": ra["mockIfscCode"]},
    )
    assert ver.status_code == 200
    ver_data = ver.get_json()["data"]
    assert ver_data["verified"] is True
    assert ver_data["accountStatus"] == "active"
    assert ver_data["recipientEmailMasked"].endswith("@example.com")
    assert "receiver.tx" not in ver_data["recipientEmailMasked"]

    # Insufficient transfer leaves both balances untouched (atomicity)
    fail_trf = cs.post(
        "/api/transfer",
        headers=hs,
        json={
            "valueDate": "2026-12-23",
            "recipientAccountNumber": ra["accountNumber"],
            "recipientIfscCode": ra["mockIfscCode"],
            "denominations": {"2000": 6},
        },
    )
    assert fail_trf.status_code == 400
    assert cs.get("/api/dashboard/summary").get_json()["data"]["kpis"]["balancePaise"] == 1_000_000
    assert cr.get("/api/dashboard/summary").get_json()["data"]["kpis"]["balancePaise"] == 0

    # Valid transfer of ₹4,500 w/ idempotency replay protection
    trf_headers = {**hs, "Idempotency-Key": "trf-idem-1"}
    trf_body = {
        "valueDate": "2026-12-23",
        "recipientAccountNumber": ra["accountNumber"],
        "recipientIfscCode": ra["mockIfscCode"],
        "denominations": {"2000": 2, "500": 1},
        "description": "Tuition Support",
    }
    trf1 = cs.post("/api/transfer", headers=trf_headers, json=trf_body)
    assert trf1.status_code == 200
    trf_tx = trf1.get_json()["data"]
    assert trf_tx["amountPaise"] == 450_000
    assert trf_tx["balanceAfterPaise"] == 550_000

    # Idempotency replay does NOT transfer twice
    trf_replay = cs.post("/api/transfer", headers=trf_headers, json=trf_body)
    assert trf_replay.status_code == 200
    assert trf_replay.get_json()["data"]["transactionUid"] == trf_tx["transactionUid"]

    # Receiver dashboard & transfer history reflect credit
    assert cr.get("/api/dashboard/summary").get_json()["data"]["kpis"]["balancePaise"] == 450_000
    r_hist = cr.get("/api/transfer/history").get_json()["data"]
    assert r_hist["total"] == 1
    r_tx_uid = r_hist["items"][0]["transactionUid"]

    # Search, sort, filter, detail, and cross-customer isolation on /api/transactions
    search_res = cs.get("/api/transactions?search=Tuition&txType=transfer_sent&sortBy=amount&sortDir=desc")
    assert search_res.status_code == 200
    assert search_res.get_json()["data"]["total"] == 1

    # Sender cannot read or download receiver's credit transaction receipt UID
    assert cs.get(f"/api/transactions/{r_tx_uid}").status_code == 404
    assert cs.get(f"/api/transactions/{r_tx_uid}/receipt").status_code == 404

    # Real PDF receipt validation via pypdf (no PINs, passwords, or full unmasked account numbers)
    pdf_resp = cs.get(f"/api/transactions/{trf_tx['transactionUid']}/receipt")
    assert pdf_resp.status_code == 200
    assert pdf_resp.mimetype == "application/pdf"
    reader = PdfReader(io.BytesIO(pdf_resp.data))
    pdf_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert trf_tx["transactionUid"] in pdf_text
    assert "INR 4,500.00" in pdf_text
    assert "Mockstra Bank" in pdf_text
    assert "DEBIT" in pdf_text
    assert "Nikhil Sen" in pdf_text
    assert "Tanya Roy" in pdf_text
    assert f"XXXX XXXX XXXX {sa['accountNumber'][-4:]}" in pdf_text
    assert f"XXXX XXXX XXXX {ra['accountNumber'][-4:]}" in pdf_text
    assert sa["accountNumber"] not in pdf_text
    assert ra["accountNumber"] not in pdf_text
    assert "Tuition Support" in pdf_text

    # Receiver's credit PDF receipt confirms CREDIT clearly with masked sender & beneficiary
    r_pdf_resp = cr.get(f"/api/transactions/{r_tx_uid}/receipt")
    assert r_pdf_resp.status_code == 200
    r_pdf_text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(r_pdf_resp.data)).pages)
    assert "CREDIT" in r_pdf_text
    assert f"XXXX XXXX XXXX {sa['accountNumber'][-4:]}" in r_pdf_text
    assert f"XXXX XXXX XXXX {ra['accountNumber'][-4:]}" in r_pdf_text
    assert sa["accountNumber"] not in r_pdf_text
    assert ra["accountNumber"] not in r_pdf_text

    # Database ledger immutability triggers forbid DELETE and amount tamper UPDATE
    with app.app_context():
        db = get_db_session()
        with pytest.raises(Exception) as del_exc:
            db.execute(text("DELETE FROM transactions WHERE transaction_uid = :u"), {"u": trf_tx["transactionUid"]})
        assert "cannot be deleted" in str(del_exc.value).lower() or isinstance(del_exc.value.__cause__, sqlite3.DatabaseError)
        db.rollback()

        with pytest.raises(Exception) as upd_exc:
            db.execute(text("UPDATE transactions SET amount_paise = 1 WHERE transaction_uid = :u"), {"u": trf_tx["transactionUid"]})
        assert "immutable" in str(upd_exc.value).lower() or isinstance(upd_exc.value.__cause__, sqlite3.DatabaseError)
        db.rollback()


def test_deposit_and_withdrawal_optional_blank_description_and_idempotency(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Allow omitted/blank description without forcing default label, include description in idempotency hash, and render PDFs cleanly."""
    u = register_customer_via_http(app, monkeypatch, email="desc.opt@example.com", first_name="Meera", last_name="Nair")
    c, h, a = u["client"], u["csrfHeaders"], u["auth"]

    # 1. Deposit with explicit empty string description persists "" (NOT "Cash Deposit")
    dep_blank = c.post(
        "/api/deposit",
        headers={**h, "Idempotency-Key": "desc-dep-blank-1"},
        json={
            "valueDate": "2026-12-23",
            "entryMode": "auto",
            "targetAccountNumber": a["accountNumber"],
            "targetIfscCode": a["mockIfscCode"],
            "denominations": {"500": 4},
            "description": "",
        },
    )
    assert dep_blank.status_code == 200
    dep_blank_data = dep_blank.get_json()["data"]
    assert dep_blank_data["description"] == ""

    # Same Idempotency-Key with different description -> 409 conflict
    dep_desc_conflict = c.post(
        "/api/deposit",
        headers={**h, "Idempotency-Key": "desc-dep-blank-1"},
        json={
            "valueDate": "2026-12-23",
            "entryMode": "auto",
            "targetAccountNumber": a["accountNumber"],
            "targetIfscCode": a["mockIfscCode"],
            "denominations": {"500": 4},
            "description": "Altered Remark",
        },
    )
    assert dep_desc_conflict.status_code == 409
    assert dep_desc_conflict.get_json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    # Blank deposit PDF omits empty Description row & masks account number
    blank_pdf_resp = c.get(f"/api/transactions/{dep_blank_data['transactionUid']}/receipt")
    assert blank_pdf_resp.status_code == 200
    blank_pdf_text = "\n".join(
        page.extract_text() or "" for page in PdfReader(io.BytesIO(blank_pdf_resp.data)).pages
    )
    assert dep_blank_data["transactionUid"] in blank_pdf_text
    assert f"XXXX XXXX XXXX {a['accountNumber'][-4:]}" in blank_pdf_text
    assert a["accountNumber"] not in blank_pdf_text
    assert "Description:" not in blank_pdf_text

    # 2. Withdrawal with omitted/whitespace description persists "" (NOT "Cash Withdrawal")
    wd_omitted = c.post(
        "/api/withdraw",
        headers={**h, "Idempotency-Key": "desc-wd-blank-1"},
        json={
            "valueDate": "2026-12-23",
            "entryMode": "auto",
            "accountNumber": a["accountNumber"],
            "mockIfscCode": a["mockIfscCode"],
            "denominations": {"500": 1},
            "description": "   ",
        },
    )
    assert wd_omitted.status_code == 200
    wd_blank_data = wd_omitted.get_json()["data"]
    assert wd_blank_data["description"] == ""

    # 3. Deposit & Withdrawal with custom descriptions persist accurately in history & PDF receipt
    dep_custom = c.post(
        "/api/deposit",
        headers={**h, "Idempotency-Key": "desc-dep-custom-1"},
        json={
            "valueDate": "2026-12-23",
            "entryMode": "auto",
            "targetAccountNumber": a["accountNumber"],
            "targetIfscCode": a["mockIfscCode"],
            "denominations": {"100": 5},
            "description": "Branch Counter Savings",
        },
    )
    assert dep_custom.status_code == 200
    dep_custom_data = dep_custom.get_json()["data"]
    assert dep_custom_data["description"] == "Branch Counter Savings"

    wd_custom = c.post(
        "/api/withdraw",
        headers={**h, "Idempotency-Key": "desc-wd-custom-1"},
        json={
            "valueDate": "2026-12-23",
            "entryMode": "auto",
            "accountNumber": a["accountNumber"],
            "mockIfscCode": a["mockIfscCode"],
            "denominations": {"100": 2},
            "description": "Travel Petty Cash",
        },
    )
    assert wd_custom.status_code == 200
    wd_custom_data = wd_custom.get_json()["data"]
    assert wd_custom_data["description"] == "Travel Petty Cash"

    # History reflects exact descriptions (blank and custom)
    hist_items = c.get("/api/transactions?pageSize=20").get_json()["data"]["items"]
    by_uid = {item["transactionUid"]: item for item in hist_items}
    assert by_uid[dep_blank_data["transactionUid"]]["description"] == ""
    assert by_uid[wd_blank_data["transactionUid"]]["description"] == ""
    assert by_uid[dep_custom_data["transactionUid"]]["description"] == "Branch Counter Savings"
    assert by_uid[wd_custom_data["transactionUid"]]["description"] == "Travel Petty Cash"

    # Custom PDF receipt includes description cleanly
    wd_pdf_resp = c.get(f"/api/transactions/{wd_custom_data['transactionUid']}/receipt")
    assert wd_pdf_resp.status_code == 200
    wd_pdf_text = "\n".join(
        page.extract_text() or "" for page in PdfReader(io.BytesIO(wd_pdf_resp.data)).pages
    )
    assert "Travel Petty Cash" in wd_pdf_text
    assert "DEBIT" in wd_pdf_text


def test_transfer_idempotency_after_beneficiary_deactivation_and_indian_pdf_formatting(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify idempotent retry returns cached 200 after beneficiary deactivation and PDFs use Indian INR grouping."""
    s = register_customer_via_http(app, monkeypatch, email="idem.sender@example.com", first_name="Aarav")
    r = register_customer_via_http(app, monkeypatch, email="idem.recv@example.com", first_name="Meera")
    cs, hs, sa = s["client"], s["csrfHeaders"], s["auth"]
    cr, hr, ra = r["client"], r["csrfHeaders"], r["auth"]

    # Deposit ₹1,50,000 cleanly via Denominations
    dep = cs.post(
        "/api/deposit",
        headers={**hs, "Idempotency-Key": "indian-dep-1"},
        json={
            "valueDate": "2026-12-26",
            "entryMode": "auto",
            "targetAccountNumber": sa["accountNumber"],
            "targetIfscCode": sa["mockIfscCode"],
            "denominations": {"2000": 75},
            "description": "Bonus ₹1,50,000",
        },
    )
    assert dep.status_code == 200
    dep_uid = dep.get_json()["data"]["transactionUid"]

    # PDF receipt uses Indian grouping and converts ₹ to INR for Helvetica compatibility
    pdf_resp = cs.get(f"/api/transactions/{dep_uid}/receipt")
    assert pdf_resp.status_code == 200
    pdf_txt = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf_resp.data)).pages)
    assert "INR 1,50,000.00" in pdf_txt
    assert "Bonus INR 1,50,000" in pdf_txt

    # Commit transfer with Idempotency-Key, then deactivate beneficiary -> identical retry returns cached 200
    trf_payload = {
        "valueDate": "2026-12-26",
        "recipientAccountNumber": ra["accountNumber"],
        "recipientIfscCode": ra["mockIfscCode"],
        "amountPaise": 250_000,
        "description": "Rent",
    }
    first = cs.post("/api/transfer", headers={**hs, "Idempotency-Key": "trf-post-deact-1"}, json=trf_payload)
    assert first.status_code == 200
    first_uid = first.get_json()["data"]["transactionUid"]

    assert (
        cr.post(
            "/api/customer/account-status",
            headers=hr,
            json={"action": "deactivate", "reason": "Temporary pause"},
        ).status_code
        == 200
    )

    retry = cs.post("/api/transfer", headers={**hs, "Idempotency-Key": "trf-post-deact-1"}, json=trf_payload)
    assert retry.status_code == 200
    assert retry.get_json()["data"]["transactionUid"] == first_uid

    conflict = cs.post(
        "/api/transfer",
        headers={**hs, "Idempotency-Key": "trf-post-deact-1"},
        json={**trf_payload, "amountPaise": 260_000},
    )
    assert conflict.status_code == 409
    assert conflict.get_json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
