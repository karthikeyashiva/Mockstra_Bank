"""End-to-end banking workflow tests for MB-05 through MB-11 on isolated SQLite DB1 + DB2."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io

import pytest
from pypdf import PdfReader
from sqlalchemy import select, text

from app.extensions import get_admin_db_session, get_db_session
from app.models import (
    Card,
    CardSecurityAttempt,
    Customer,
    CustomerAccount,
    EmailVerificationOtp,
    Notification,
    Transaction,
)
from app.services import otp_service, owner_service
from app.services.owner_service import setup_owner_identity
from tests.conftest import register_customer_via_http


def _install_otp_spy(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    codes: list[str] = []
    orig_gen = otp_service.generate_secure_otp

    def _spy(length: int = 6) -> str:
        code = orig_gen(length)
        codes.append(code)
        return code

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy)
    return codes


def _exhaust_daily_otp_via_http(
    app,
    client,
    *,
    email: str,
    purpose: str,
    headers: dict[str, str] | None = None,
) -> None:
    """Exhaust remaining per-person OTP_DAILY_LIMIT_PER_EMAIL through real /api/email/send-otp calls."""
    daily_limit = int(app.config.get("OTP_DAILY_LIMIT_PER_EMAIL", 10))
    orig_hourly = app.config.get("OTP_HOURLY_LIMIT_PER_EMAIL", 5)
    app.config["OTP_HOURLY_LIMIT_PER_EMAIL"] = max(daily_limit + 5, int(orig_hourly))
    try:
        with app.app_context():
            db = get_db_session()
            already_used = int(otp_service.get_otp_quota_status(db, email, purpose)["dailyCount"])
        remaining = max(0, daily_limit - already_used)

        for idx in range(remaining):
            with app.app_context():
                db = get_db_session()
                latest = (
                    db.execute(
                        select(EmailVerificationOtp)
                        .where(
                            EmailVerificationOtp.email == email,
                            EmailVerificationOtp.purpose == purpose,
                        )
                        .order_by(EmailVerificationOtp.id.desc())
                        .limit(1)
                    )
                    .scalar_one_or_none()
                )
                if latest is not None:
                    latest.resend_available_at = "2020-01-01T00:00:00.000Z"
                    db.commit()

            resp = client.post(
                "/api/email/send-otp",
                headers=headers or {},
                json={"email": email, "purpose": purpose},
            )
            assert resp.status_code == 200, f"OTP send #{idx + 1} failed: {resp.get_json()}"

        # One more request after daily limit hits OTP_DAILY_LIMIT_REACHED
        with app.app_context():
            db = get_db_session()
            latest = (
                db.execute(
                    select(EmailVerificationOtp)
                    .where(
                        EmailVerificationOtp.email == email,
                        EmailVerificationOtp.purpose == purpose,
                    )
                    .order_by(EmailVerificationOtp.id.desc())
                    .limit(1)
                )
                .scalar_one()
            )
            latest.resend_available_at = "2020-01-01T00:00:00.000Z"
            db.commit()

        over = client.post(
            "/api/email/send-otp",
            headers=headers or {},
            json={"email": email, "purpose": purpose},
        )
        assert over.status_code == 429
        assert over.get_json()["error"]["code"] == "OTP_DAILY_LIMIT_REACHED"
    finally:
        app.config["OTP_HOURLY_LIMIT_PER_EMAIL"] = orig_hourly


def test_mb05_two_customer_fund_transfer_e2e(app, monkeypatch: pytest.MonkeyPatch) -> None:
    """MB-05: Lookup masking, self/inactive/insufficient checks, idempotency, atomic ledger pair, notifications, PDF & IDOR."""
    otp_codes = _install_otp_spy(monkeypatch)
    sender = register_customer_via_http(
        app, monkeypatch, email="mb05.sender@example.com", first_name="Aarav", last_name="Mehta"
    )
    recipient = register_customer_via_http(
        app, monkeypatch, email="mb05.recipient@example.com", first_name="Diya", last_name="Kapoor"
    )
    outsider = register_customer_via_http(
        app, monkeypatch, email="mb05.outsider@example.com", first_name="Kabir", last_name="Joshi"
    )

    cs, hs, sa = sender["client"], sender["csrfHeaders"], sender["auth"]
    cr, hr, ra = recipient["client"], recipient["csrfHeaders"], recipient["auth"]
    co = outsider["client"]

    # Fund sender with ₹20,000
    dep = cs.post(
        "/api/deposit",
        headers=hs,
        json={
            "valueDate": "2026-12-24",
            "entryMode": "auto",
            "targetAccountNumber": sa["accountNumber"],
            "targetIfscCode": sa["mockIfscCode"],
            "denominations": {"2000": 10},
        },
    )
    assert dep.status_code == 200
    assert dep.get_json()["data"]["balanceAfterPaise"] == 2_000_000

    # Self-transfer rejected on lookup and execution
    self_lookup = cs.post(
        "/api/transfer/verify-recipient",
        headers=hs,
        json={"accountNumber": sa["accountNumber"], "mockIfscCode": sa["mockIfscCode"]},
    )
    assert self_lookup.status_code == 400
    assert self_lookup.get_json()["error"]["code"] == "SELF_TRANSFER_NOT_ALLOWED"

    self_exec = cs.post(
        "/api/transfer",
        headers=hs,
        json={
            "valueDate": "2026-12-24",
            "recipientAccountNumber": sa["accountNumber"],
            "recipientIfscCode": sa["mockIfscCode"],
            "denominations": {"500": 1},
        },
    )
    assert self_exec.status_code == 400
    assert self_exec.get_json()["error"]["code"] == "SELF_TRANSFER_NOT_ALLOWED"

    # Recipient lookup masks email & confirms active status
    lookup_ok = cs.post(
        "/api/transfer/verify-recipient",
        headers=hs,
        json={"accountNumber": ra["accountNumber"], "mockIfscCode": ra["mockIfscCode"]},
    )
    assert lookup_ok.status_code == 200
    l_data = lookup_ok.get_json()["data"]
    assert l_data["verified"] is True
    assert l_data["accountStatus"] == "active"
    assert l_data["recipientName"] == "Diya Kapoor"
    assert l_data["recipientEmailMasked"].endswith("@example.com")
    assert "mb05.recipient" not in l_data["recipientEmailMasked"]

    # Deactivated recipient rejected cleanly without moving funds
    assert cr.post("/api/customer/account-status", headers=hr, json={"action": "deactivate"}).status_code == 200
    deact_lookup = cs.post(
        "/api/transfer/verify-recipient",
        headers=hs,
        json={"accountNumber": ra["accountNumber"], "mockIfscCode": ra["mockIfscCode"]},
    )
    assert deact_lookup.status_code == 200
    assert deact_lookup.get_json()["data"]["accountStatus"] == "deactivated"
    assert deact_lookup.get_json()["data"]["verified"] is False

    deact_trf = cs.post(
        "/api/transfer",
        headers=hs,
        json={
            "valueDate": "2026-12-24",
            "recipientAccountNumber": ra["accountNumber"],
            "recipientIfscCode": ra["mockIfscCode"],
            "denominations": {"500": 2},
        },
    )
    assert deact_trf.status_code == 400
    assert deact_trf.get_json()["error"]["code"] == "RECIPIENT_ACCOUNT_INACTIVE"

    # Reactivate recipient so transfer can proceed
    assert (
        cr.post(
            "/api/email/send-otp",
            headers=hr,
            json={"email": recipient["email"], "purpose": "account_reactivation"},
        ).status_code
        == 200
    )
    assert (
        cr.post(
            "/api/customer/account-status",
            headers=hr,
            json={"action": "reactivate", "verificationMode": "otp", "otp": otp_codes[-1]},
        ).status_code
        == 200
    )

    # Insufficient balance rejected atomically (neither balance altered, 0 transfer rows)
    insuff = cs.post(
        "/api/transfer",
        headers=hs,
        json={
            "valueDate": "2026-12-24",
            "recipientAccountNumber": ra["accountNumber"],
            "recipientIfscCode": ra["mockIfscCode"],
            "denominations": {"2000": 11},
        },
    )
    assert insuff.status_code == 400
    assert insuff.get_json()["error"]["code"] == "INSUFFICIENT_FUNDS"
    assert cs.get("/api/dashboard/summary").get_json()["data"]["kpis"]["balancePaise"] == 2_000_000
    assert cr.get("/api/dashboard/summary").get_json()["data"]["kpis"]["balancePaise"] == 0

    # Successful atomic transfer of ₹7,500 with Idempotency-Key
    idem_headers = {**hs, "Idempotency-Key": "mb05-trf-7500"}
    trf_payload = {
        "valueDate": "2026-12-24",
        "recipientAccountNumber": ra["accountNumber"],
        "recipientIfscCode": ra["mockIfscCode"],
        "denominations": {"2000": 3, "500": 3},
        "description": "Project Milestone Transfer",
    }
    trf1 = cs.post("/api/transfer", headers=idem_headers, json=trf_payload)
    assert trf1.status_code == 200
    s_tx = trf1.get_json()["data"]
    assert s_tx["txType"] == "transfer_sent"
    assert s_tx["direction"] == "debit"
    assert s_tx["amountPaise"] == 750_000
    assert s_tx["balanceBeforePaise"] == 2_000_000
    assert s_tx["balanceAfterPaise"] == 1_250_000

    # Duplicate Idempotency-Key replay returns cached transaction without double debit
    replay = cs.post("/api/transfer", headers=idem_headers, json=trf_payload)
    assert replay.status_code == 200
    assert replay.get_json()["data"]["transactionUid"] == s_tx["transactionUid"]

    # Same Idempotency-Key with altered payload returns 409 IDEMPOTENCY_CONFLICT
    conflict = cs.post(
        "/api/transfer",
        headers=idem_headers,
        json={**trf_payload, "denominations": {"500": 1}},
    )
    assert conflict.status_code == 409
    assert conflict.get_json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    # Verify balanced ledger pair & notifications in DB
    r_hist = cr.get("/api/transfer/history").get_json()["data"]
    assert r_hist["total"] == 1
    r_tx = r_hist["items"][0]
    assert r_tx["txType"] == "transfer_received"
    assert r_tx["direction"] == "credit"
    assert r_tx["amountPaise"] == 750_000
    assert r_tx["balanceBeforePaise"] == 0
    assert r_tx["balanceAfterPaise"] == 750_000
    assert r_tx["transferPairId"] == s_tx["transferPairId"]

    with app.app_context():
        db = get_db_session()
        pair_rows = (
            db.execute(
                select(Transaction).where(Transaction.transfer_pair_id == s_tx["transferPairId"])
            )
            .scalars()
            .all()
        )
        assert len(pair_rows) == 2
        assert {r.tx_type for r in pair_rows} == {"transfer_sent", "transfer_received"}

        s_notif = db.execute(
            select(Notification).where(
                Notification.customer_id == sa["customerId"],
                Notification.event_type == "transfer_sent",
            )
        ).scalar_one()
        r_notif = db.execute(
            select(Notification).where(
                Notification.customer_id == ra["customerId"],
                Notification.event_type == "transfer_received",
            )
        ).scalar_one()
        assert "7,500.00" in s_notif.message
        assert "7,500.00" in r_notif.message

    # Both sender and recipient can download their own PDF receipts
    s_pdf = cs.get(f"/api/transactions/{s_tx['transactionUid']}/receipt")
    assert s_pdf.status_code == 200
    assert s_pdf.mimetype == "application/pdf"
    s_text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(s_pdf.data)).pages)
    assert s_tx["transactionUid"] in s_text
    assert "INR 7,500.00" in s_text

    r_pdf = cr.get(f"/api/transactions/{r_tx['transactionUid']}/receipt")
    assert r_pdf.status_code == 200
    assert r_pdf.mimetype == "application/pdf"
    r_text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(r_pdf.data)).pages)
    assert r_tx["transactionUid"] in r_text
    assert "INR 7,500.00" in r_text

    # Cross-customer receipt & transaction IDOR denied with 404
    assert cs.get(f"/api/transactions/{r_tx['transactionUid']}/receipt").status_code == 404
    assert cr.get(f"/api/transactions/{s_tx['transactionUid']}/receipt").status_code == 404
    assert co.get(f"/api/transactions/{s_tx['transactionUid']}/receipt").status_code == 404
    assert co.get(f"/api/transactions/{r_tx['transactionUid']}/receipt").status_code == 404


def test_mb06_blocked_card_pin_recovery_and_replacement_e2e(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MB-06: 3-strike ATM PIN lock, 4th attempt block, OTP + Recovery Questions recovery, token invalidation & isolation."""
    otp_codes = _install_otp_spy(monkeypatch)
    user = register_customer_via_http(
        app, monkeypatch, email="mb06.cards@example.com", first_name="Rohan", last_name="Desai"
    )
    c, h = user["client"], user["csrfHeaders"]

    card_keep = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "debit", "pin": "1111", "confirmPin": "1111"},
    ).get_json()["data"]["card"]
    card_target = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "debit", "pin": "2222", "confirmPin": "2222"},
    ).get_json()["data"]["card"]
    card_deact = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "credit", "pin": "3333", "confirmPin": "3333"},
    ).get_json()["data"]["card"]
    assert c.post("/api/cards/deactivate", headers=h, json={"cardId": card_deact["id"]}).status_code == 200

    # 3 consecutive wrong ATM PIN attempts block ONLY card_target
    for expected_rem in (2, 1):
        wrong = c.post("/api/atm/verify-pin", headers=h, json={"cardId": card_target["id"], "pin": "9999"})
        assert wrong.status_code == 401
        assert wrong.get_json()["error"]["details"]["attemptsRemaining"] == expected_rem

    strike3 = c.post("/api/atm/verify-pin", headers=h, json={"cardId": card_target["id"], "pin": "9999"})
    assert strike3.status_code == 403
    assert strike3.get_json()["error"]["code"] == "CARD_PIN_BLOCKED"

    # 4th ATM attempt (even with original valid PIN 2222) rejected cleanly
    fourth = c.post("/api/atm/verify-pin", headers=h, json={"cardId": card_target["id"], "pin": "2222"})
    assert fourth.status_code == 403
    assert fourth.get_json()["error"]["code"] == "CARD_BLOCKED_PIN"

    # Unrelated active card & bank account remain active
    assert c.get("/api/dashboard/summary").get_json()["data"]["account"]["status"] == "active"
    assert c.post("/api/atm/verify-pin", headers=h, json={"cardId": card_keep["id"], "pin": "1111"}).status_code == 200

    # Verify DB statuses cleanly
    with app.app_context():
        db = get_db_session()
        target_row = db.execute(select(Card).where(Card.id == card_target["id"])).scalar_one()
        keep_row = db.execute(select(Card).where(Card.id == card_keep["id"])).scalar_one()
        deact_row = db.execute(select(Card).where(Card.id == card_deact["id"])).scalar_one()
        attempts = db.execute(select(CardSecurityAttempt).where(CardSecurityAttempt.card_id == card_target["id"])).scalars().all()
        warn_notifs = db.execute(select(Notification).where(Notification.customer_id == user["auth"]["customerId"], Notification.event_type == "security_warning")).scalars().all()
        assert target_row.status == "blocked_pin"
        assert target_row.consecutive_pin_failures == 3
        assert len(attempts) == 4  # 3 failures + 1 blocked 4th attempt
        assert len(warn_notifs) == 1
        assert keep_row.status == "active"
        assert deact_row.status == "deactivated"

    # Recover via Email OTP: issue first recovery token, then supersede it with second OTP verification
    assert (
        c.post(
            "/api/email/send-otp",
            headers=h,
            json={"email": user["email"], "purpose": "card_reactivation"},
        ).status_code
        == 200
    )
    ver_otp_1 = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={
            "cardId": card_target["id"],
            "verificationMode": "otp",
            "purpose": "reactivate",
            "otp": otp_codes[-1],
        },
    )
    assert ver_otp_1.status_code == 200
    prior_tok = ver_otp_1.get_json()["data"]["recoveryToken"]

    with app.app_context():
        db = get_db_session()
        latest_otp = (
            db.execute(
                select(EmailVerificationOtp)
                .where(EmailVerificationOtp.email == user["email"], EmailVerificationOtp.purpose == "card_reactivation")
                .order_by(EmailVerificationOtp.id.desc())
                .limit(1)
            )
            .scalar_one()
        )
        latest_otp.resend_available_at = "2020-01-01T00:00:00.000Z"
        db.commit()

    assert (
        c.post(
            "/api/email/send-otp",
            headers=h,
            json={"email": user["email"], "purpose": "card_reactivation"},
        ).status_code
        == 200
    )
    ver_otp_2 = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={
            "cardId": card_target["id"],
            "verificationMode": "otp",
            "purpose": "reactivate",
            "otp": otp_codes[-1],
        },
    )
    assert ver_otp_2.status_code == 200
    active_tok = ver_otp_2.get_json()["data"]["recoveryToken"]

    # Prior token was invalidated when new token issued
    stale_use = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={
            "cardId": card_target["id"],
            "verificationMode": "otp",
            "recoveryToken": prior_tok,
            "newPin": "4829",
            "confirmNewPin": "4829",
        },
    )
    assert stale_use.status_code == 400
    assert stale_use.get_json()["error"]["code"] == "RECOVERY_AUTH_REVOKED"

    # Active OTP token reactivates ONLY card_target with new PIN 4829
    react_otp = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={
            "cardId": card_target["id"],
            "verificationMode": "otp",
            "recoveryToken": active_tok,
            "newPin": "4829",
            "confirmNewPin": "4829",
        },
    )
    assert react_otp.status_code == 200
    assert react_otp.get_json()["data"]["status"] == "active"
    assert react_otp.get_json()["data"]["consecutivePinFailures"] == 0

    # Old PIN rejected, new PIN 4829 accepted at ATM
    assert c.post("/api/atm/verify-pin", headers=h, json={"cardId": card_target["id"], "pin": "2222"}).status_code == 401
    assert c.post("/api/atm/verify-pin", headers=h, json={"cardId": card_target["id"], "pin": "4829"}).status_code == 200

    # Block card_target again and test 3 Recovery Questions fallback + prior token invalidation
    for _ in range(2):
        assert c.post("/api/atm/verify-pin", headers=h, json={"cardId": card_target["id"], "pin": "0000"}).status_code == 401
    assert c.post("/api/atm/verify-pin", headers=h, json={"cardId": card_target["id"], "pin": "0000"}).status_code == 403

    # Wrong recovery answers rejected cleanly
    bad_q = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={
            "cardId": card_target["id"],
            "verificationMode": "recovery_questions",
            "purpose": "reactivate",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "Wrong School"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
        },
    )
    assert bad_q.status_code == 400
    assert bad_q.get_json()["error"]["code"] == "RECOVERY_ANSWERS_INVALID"

    # Correct recovery answers issue token; verify superseding invalidates prior token
    q_verify_1 = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={
            "cardId": card_target["id"],
            "verificationMode": "recovery_questions",
            "purpose": "reactivate",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "St Xavier High"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
        },
    )
    assert q_verify_1.status_code == 200
    q_tok_1 = q_verify_1.get_json()["data"]["recoveryToken"]

    q_verify_2 = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={
            "cardId": card_target["id"],
            "verificationMode": "recovery_questions",
            "purpose": "reactivate",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "  st xavier high "},
                {"questionNumber": 2, "answer": "spider-man"},
                {"questionNumber": 3, "answer": "vikram"},
            ],
        },
    )
    assert q_verify_2.status_code == 200
    q_tok_2 = q_verify_2.get_json()["data"]["recoveryToken"]

    assert (
        c.post(
            "/api/cards/reactivate",
            headers=h,
            json={
                "cardId": card_target["id"],
                "verificationMode": "recovery_questions",
                "recoveryToken": q_tok_1,
                "newPin": "5931",
                "confirmNewPin": "5931",
            },
        ).status_code
        == 400
    )

    react_q = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={
            "cardId": card_target["id"],
            "verificationMode": "recovery_questions",
            "recoveryToken": q_tok_2,
            "newPin": "5931",
            "confirmNewPin": "5931",
        },
    )
    assert react_q.status_code == 200
    assert react_q.get_json()["data"]["status"] == "active"

    # Old PIN 4829 fails; new PIN 5931 succeeds; unrelated cards remain completely isolated
    assert c.post("/api/atm/verify-pin", headers=h, json={"cardId": card_target["id"], "pin": "4829"}).status_code == 401
    assert c.post("/api/atm/verify-pin", headers=h, json={"cardId": card_target["id"], "pin": "5931"}).status_code == 200

    cards_summary = c.get("/api/cards").get_json()["data"]
    assert {x["id"] for x in cards_summary["activeCards"]} == {card_keep["id"], card_target["id"]}
    assert [x["id"] for x in cards_summary["deactivatedCards"]] == [card_deact["id"]]
    assert cards_summary["deactivatedCards"][0]["status"] == "deactivated"


def test_mb07_active_card_pin_reset_and_atm_flow_e2e(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MB-07: /api/cards/reset-pin failure/rate-limit behavior, ATM deposit/withdraw/balance enquiry & limits."""
    _install_otp_spy(monkeypatch)
    user = register_customer_via_http(
        app, monkeypatch, email="mb07.atm@example.com", first_name="Sneha", last_name="Patel"
    )
    c, h, auth = user["client"], user["csrfHeaders"], user["auth"]

    card = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "debit", "pin": "1234", "confirmPin": "1234", "dailyLimitPaise": 300_000},
    ).get_json()["data"]["card"]

    # Initial ATM session with old PIN 1234
    old_atm_tok = c.post("/api/atm/verify-pin", headers=h, json={"cardId": card["id"], "pin": "1234"}).get_json()["data"]["atmSessionToken"]

    # Wrong currentPin increments consecutive_pin_failures (1, 2) without blocking yet
    for expected_fail in (1, 2):
        bad_reset = c.post(
            "/api/cards/reset-pin",
            headers=h,
            json={
                "cardId": card["id"],
                "verificationMode": "current_pin",
                "currentPin": "0000",
                "newPin": "4567",
                "confirmNewPin": "4567",
            },
        )
        assert bad_reset.status_code == 400
        assert bad_reset.get_json()["error"]["code"] == "INVALID_PIN"
        with app.app_context():
            db = get_db_session()
            card_row = db.execute(select(Card).where(Card.id == card["id"])).scalar_one()
            assert card_row.consecutive_pin_failures == expected_fail
            assert card_row.status == "active"

    # Valid currentPin succeeds, resets consecutivePinFailures to 0, & invalidates prior ATM session
    ok_reset = c.post(
        "/api/cards/reset-pin",
        headers=h,
        json={
            "cardId": card["id"],
            "verificationMode": "current_pin",
            "currentPin": "1234",
            "newPin": "6482",
            "confirmNewPin": "6482",
        },
    )
    assert ok_reset.status_code == 200
    assert ok_reset.get_json()["data"]["consecutivePinFailures"] == 0

    assert c.get(f"/api/atm/balance?cardId={card['id']}", headers={"X-ATM-Session-Token": old_atm_tok}).status_code == 401
    assert c.post("/api/atm/verify-pin", headers=h, json={"cardId": card["id"], "pin": "1234"}).status_code == 401

    new_atm_res = c.post("/api/atm/verify-pin", headers=h, json={"cardId": card["id"], "pin": "6482"})
    assert new_atm_res.status_code == 200
    atm_tok = new_atm_res.get_json()["data"]["atmSessionToken"]

    # ATM Deposit ₹3,000
    dep = c.post(
        "/api/atm/transaction",
        headers={**h, "Idempotency-Key": "mb07-atm-dep"},
        json={
            "cardId": card["id"],
            "atmSessionToken": atm_tok,
            "transactionType": "deposit",
            "denominations": {"500": 6},
        },
    )
    assert dep.status_code == 200
    assert dep.get_json()["data"]["balancePaise"] == 300_000

    # ATM Withdraw ₹2,000 -> remaining ₹1,000
    wd = c.post(
        "/api/atm/transaction",
        headers={**h, "Idempotency-Key": "mb07-atm-wd"},
        json={
            "cardId": card["id"],
            "atmSessionToken": atm_tok,
            "transactionType": "withdrawal",
            "amountPaise": 200_000,
        },
    )
    assert wd.status_code == 200
    assert wd.get_json()["data"]["balancePaise"] == 100_000

    # ATM Balance Enquiry & Mini-Statement
    enq = c.post(
        "/api/atm/transaction",
        headers=h,
        json={
            "cardId": card["id"],
            "atmSessionToken": atm_tok,
            "transactionType": "balance_enquiry",
        },
    )
    assert enq.status_code == 200
    assert enq.get_json()["data"]["enquiryUid"].startswith("MENQ")
    assert enq.get_json()["data"]["balancePaise"] == 100_000

    bal_get = c.get(f"/api/atm/balance?cardId={card['id']}", headers={"X-ATM-Session-Token": atm_tok})
    assert bal_get.status_code == 200
    assert bal_get.get_json()["data"]["balancePaise"] == 100_000

    mini = c.get(f"/api/atm/mini-statement?cardId={card['id']}", headers={"X-ATM-Session-Token": atm_tok})
    assert mini.status_code == 200
    assert len(mini.get_json()["data"]["items"]) == 2

    # Insufficient balance ATM withdrawal rejected cleanly
    insuff = c.post(
        "/api/atm/transaction",
        headers=h,
        json={
            "cardId": card["id"],
            "atmSessionToken": atm_tok,
            "transactionType": "withdrawal",
            "amountPaise": 150_000,
        },
    )
    assert insuff.status_code == 400
    assert insuff.get_json()["error"]["code"] == "INSUFFICIENT_FUNDS"

    # Top up via branch deposit so balance >= daily limit, then exceed card daily ₹3,000 limit (already ₹2,000 spent)
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    assert (
        c.post(
            "/api/deposit",
            headers=h,
            json={
                "valueDate": today_iso,
                "entryMode": "auto",
                "targetAccountNumber": auth["accountNumber"],
                "targetIfscCode": auth["mockIfscCode"],
                "denominations": {"2000": 2},
            },
        ).status_code
        == 200
    )
    over_limit = c.post(
        "/api/atm/transaction",
        headers=h,
        json={
            "cardId": card["id"],
            "atmSessionToken": atm_tok,
            "transactionType": "withdrawal",
            "amountPaise": 150_000,
        },
    )
    assert over_limit.status_code == 400
    assert over_limit.get_json()["error"]["code"] == "CARD_DAILY_LIMIT_EXCEEDED"

    # Recovery-questions rate limit on /api/cards/reset-pin locks after 5 failed attempts
    for _ in range(5):
        bad_rq = c.post(
            "/api/cards/reset-pin",
            headers=h,
            json={
                "cardId": card["id"],
                "verificationMode": "recovery_questions",
                "recoveryAnswers": [
                    {"questionNumber": 1, "answer": "Wrong"},
                    {"questionNumber": 2, "answer": "Wrong"},
                    {"questionNumber": 3, "answer": "Wrong"},
                ],
                "newPin": "9999",
                "confirmNewPin": "9999",
            },
        )
        assert bad_rq.status_code == 400
        assert bad_rq.get_json()["error"]["code"] == "RECOVERY_ANSWERS_INVALID"

    rate_limited = c.post(
        "/api/cards/reset-pin",
        headers=h,
        json={
            "cardId": card["id"],
            "verificationMode": "recovery_questions",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "St Xavier High"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
            "newPin": "9999",
            "confirmNewPin": "9999",
        },
    )
    assert rate_limited.status_code == 429
    assert rate_limited.get_json()["error"]["code"] == "RATE_LIMITED"

    # 3 wrong currentPin attempts on /api/cards/reset-pin block the card; 4th attempt rejected cleanly
    card_lock = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "credit", "pin": "2468", "confirmPin": "2468"},
    ).get_json()["data"]["card"]
    for _ in range(2):
        assert (
            c.post(
                "/api/cards/reset-pin",
                headers=h,
                json={
                    "cardId": card_lock["id"],
                    "verificationMode": "current_pin",
                    "currentPin": "0000",
                    "newPin": "9876",
                    "confirmNewPin": "9876",
                },
            ).status_code
            == 400
        )
    lock_3 = c.post(
        "/api/cards/reset-pin",
        headers=h,
        json={
            "cardId": card_lock["id"],
            "verificationMode": "current_pin",
            "currentPin": "0000",
            "newPin": "9876",
            "confirmNewPin": "9876",
        },
    )
    assert lock_3.status_code == 403
    assert lock_3.get_json()["error"]["code"] == "CARD_PIN_BLOCKED"

    lock_4 = c.post(
        "/api/cards/reset-pin",
        headers=h,
        json={
            "cardId": card_lock["id"],
            "verificationMode": "current_pin",
            "currentPin": "2468",
            "newPin": "9876",
            "confirmNewPin": "9876",
        },
    )
    assert lock_4.status_code == 400
    assert lock_4.get_json()["error"]["code"] == "CARD_NOT_ACTIVE"


def test_mb08_credit_shopping_prepaid_cards_lifecycle_e2e(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MB-08: Apply credit, shopping & prepaid cards, verify serialization, limits, deactivation, filters, & notifications."""
    user = register_customer_via_http(
        app, monkeypatch, email="mb08.cards@example.com", first_name="Neha", last_name="Kulkarni"
    )
    c, h, auth = user["client"], user["csrfHeaders"], user["auth"]

    issued: dict[str, dict] = {}
    for cat, pin, limit in (
        ("credit", "2121", 2_000_000),
        ("shopping", "3232", 1_000_000),
        ("prepaid", "4343", 500_000),
    ):
        resp = c.post(
            "/api/cards/apply",
            headers=h,
            json={"cardCategory": cat, "pin": pin, "confirmPin": pin, "dailyLimitPaise": limit},
        )
        assert resp.status_code == 201
        data = resp.get_json()["data"]
        assert data["applicationUid"].startswith("MAPP")
        card = data["card"]
        assert card["cardCategory"] == cat
        assert card["displayName"] == "Neha Kulkarni"
        assert card["maskedNumber"].startswith("9000 ")
        assert card["dailyLimitPaise"] == limit
        assert card["status"] == "active"
        assert "pin" not in card and "pinHash" not in card
        issued[cat] = card

    # ATM eligibility: credit IS eligible, shopping & prepaid are excluded and rejected at /api/atm/verify-pin
    atm_cards = c.get("/api/atm/cards").get_json()["data"]["eligibleCards"]
    assert [x["id"] for x in atm_cards] == [issued["credit"]["id"]]
    assert atm_cards[0]["cashAdvanceEnabled"] is True

    for non_atm_cat in ("shopping", "prepaid"):
        pin_pin = "3232" if non_atm_cat == "shopping" else "4343"
        rej = c.post("/api/atm/verify-pin", headers=h, json={"cardId": issued[non_atm_cat]["id"], "pin": pin_pin})
        assert rej.status_code == 400
        assert rej.get_json()["error"]["code"] == "CARD_NOT_ATM_ELIGIBLE"

    # Update daily limits cleanly; reject out-of-range limit
    upd_shop = c.patch(
        "/api/cards/limit",
        headers=h,
        json={"cardId": issued["shopping"]["id"], "dailyLimitPaise": 1_500_000},
    )
    assert upd_shop.status_code == 200
    assert upd_shop.get_json()["data"]["dailyLimitPaise"] == 1_500_000

    bad_lim = c.patch(
        "/api/cards/limit",
        headers=h,
        json={"cardId": issued["prepaid"]["id"], "dailyLimitPaise": 0},
    )
    assert bad_lim.status_code == 422

    # Deactivate shopping card -> filter routes & deactivated limit guard work cleanly
    deact = c.post(
        "/api/cards/deactivate",
        headers=h,
        json={"cardId": issued["shopping"]["id"], "reason": "E-commerce pause"},
    )
    assert deact.status_code == 200
    assert deact.get_json()["data"]["status"] == "deactivated"

    assert (
        c.patch(
            "/api/cards/limit",
            headers=h,
            json={"cardId": issued["shopping"]["id"], "dailyLimitPaise": 900_000},
        ).status_code
        == 403
    )

    active_route = c.get("/api/cards/active").get_json()["data"]
    assert {x["cardCategory"] for x in active_route["activeCards"]} == {"credit", "prepaid"}
    assert active_route["deactivatedCards"] == []
    assert active_route["counts"] == {"activated": 2, "deactivated": 1, "blockedPin": 0, "total": 3}

    deact_route = c.get("/api/cards/deactivated").get_json()["data"]
    assert active_route["counts"] == deact_route["counts"]
    assert deact_route["activeCards"] == []
    assert [x["cardCategory"] for x in deact_route["deactivatedCards"]] == ["shopping"]

    assert {x["cardCategory"] for x in c.get("/api/cards?status=active").get_json()["data"]["activeCards"]} == {
        "credit",
        "prepaid",
    }
    assert [x["cardCategory"] for x in c.get("/api/cards?status=deactivated").get_json()["data"]["deactivatedCards"]] == [
        "shopping"
    ]
    assert c.get("/api/cards?status=unknown").status_code == 400

    # Bank account remains unaffected and notifications recorded for creation + deactivation
    assert c.get("/api/dashboard/summary").get_json()["data"]["account"]["status"] == "active"
    with app.app_context():
        db = get_db_session()
        notifs = (
            db.execute(
                select(Notification).where(Notification.customer_id == auth["customerId"])
            )
            .scalars()
            .all()
        )
        created_titles = {n.title for n in notifs if n.event_type == "card_created"}
        deact_titles = {n.title for n in notifs if n.event_type == "card_deactivated"}
        assert created_titles == {"Credit Card Activated", "Shopping Card Activated", "Prepaid Card Activated"}
        assert deact_titles == {"Shopping Card Deactivated"}


def test_mb09_account_deactivation_and_reactivation_e2e(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MB-09: Deactivated account blocks all banking ops (403); OTP + recovery-question reactivation restores cleanly."""
    otp_codes = _install_otp_spy(monkeypatch)
    u1 = register_customer_via_http(
        app, monkeypatch, email="mb09.primary@example.com", first_name="Vikram", last_name="Rao"
    )
    u2 = register_customer_via_http(
        app, monkeypatch, email="mb09.peer@example.com", first_name="Pooja", last_name="Iyer"
    )
    c1, h1, a1 = u1["client"], u1["csrfHeaders"], u1["auth"]
    a2 = u2["auth"]

    # Fund u1 and issue active debit card + ATM session before deactivation
    assert (
        c1.post(
            "/api/deposit",
            headers=h1,
            json={
                "valueDate": "2026-12-24",
                "entryMode": "auto",
                "targetAccountNumber": a1["accountNumber"],
                "targetIfscCode": a1["mockIfscCode"],
                "denominations": {"500": 10},
            },
        ).status_code
        == 200
    )
    card = c1.post(
        "/api/cards/apply",
        headers=h1,
        json={"cardCategory": "debit", "pin": "5566", "confirmPin": "5566"},
    ).get_json()["data"]["card"]
    atm_tok = c1.post("/api/atm/verify-pin", headers=h1, json={"cardId": card["id"], "pin": "5566"}).get_json()["data"]["atmSessionToken"]

    # Deactivate bank account
    deact = c1.post(
        "/api/customer/account-status",
        headers=h1,
        json={"action": "deactivate", "reason": "Travel freeze"},
    )
    assert deact.status_code == 200
    assert deact.get_json()["data"]["status"] == "deactivated"

    # All banking operations must return 403 ACCOUNT_DEACTIVATED
    blocked_calls = [
        c1.post(
            "/api/deposit",
            headers=h1,
            json={
                "valueDate": "2026-12-24",
                "entryMode": "auto",
                "targetAccountNumber": a1["accountNumber"],
                "targetIfscCode": a1["mockIfscCode"],
                "denominations": {"500": 1},
            },
        ),
        c1.post(
            "/api/withdraw",
            headers=h1,
            json={
                "valueDate": "2026-12-24",
                "entryMode": "auto",
                "accountNumber": a1["accountNumber"],
                "mockIfscCode": a1["mockIfscCode"],
                "denominations": {"500": 1},
            },
        ),
        c1.post(
            "/api/transfer/verify-recipient",
            headers=h1,
            json={"accountNumber": a2["accountNumber"], "mockIfscCode": a2["mockIfscCode"]},
        ),
        c1.post(
            "/api/transfer",
            headers=h1,
            json={
                "valueDate": "2026-12-24",
                "recipientAccountNumber": a2["accountNumber"],
                "recipientIfscCode": a2["mockIfscCode"],
                "denominations": {"500": 1},
            },
        ),
        c1.post("/api/atm/verify-pin", headers=h1, json={"cardId": card["id"], "pin": "5566"}),
        c1.post(
            "/api/atm/transaction",
            headers=h1,
            json={
                "cardId": card["id"],
                "atmSessionToken": atm_tok,
                "transactionType": "withdrawal",
                "amountPaise": 50_000,
            },
        ),
        c1.get(f"/api/atm/balance?cardId={card['id']}", headers={"X-ATM-Session-Token": atm_tok}),
        c1.post(
            "/api/cards/apply",
            headers=h1,
            json={"cardCategory": "prepaid", "pin": "7788", "confirmPin": "7788"},
        ),
    ]
    for resp in blocked_calls:
        assert resp.status_code == 403
        assert resp.get_json()["error"]["code"] == "ACCOUNT_DEACTIVATED"

    # Recovery questions blocked before daily OTP limit reached
    early_rq = c1.post(
        "/api/customer/account-status",
        headers=h1,
        json={
            "action": "reactivate",
            "verificationMode": "recovery_questions",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "St Xavier High"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
        },
    )
    assert early_rq.status_code == 400
    assert early_rq.get_json()["error"]["code"] == "OTP_REQUIRED"

    # Send account_reactivation OTP, test invalid OTP failure, then valid OTP reactivation
    assert (
        c1.post(
            "/api/email/send-otp",
            headers=h1,
            json={"email": u1["email"], "purpose": "account_reactivation"},
        ).status_code
        == 200
    )
    bad_otp = "000000" if otp_codes[-1] != "000000" else "999999"
    bad_react = c1.post(
        "/api/customer/account-status",
        headers=h1,
        json={"action": "reactivate", "verificationMode": "otp", "otp": bad_otp},
    )
    assert bad_react.status_code == 400
    assert bad_react.get_json()["error"]["code"] == "INVALID_OTP"

    ok_react = c1.post(
        "/api/customer/account-status",
        headers=h1,
        json={"action": "reactivate", "verificationMode": "otp", "otp": otp_codes[-1]},
    )
    assert ok_react.status_code == 200
    assert ok_react.get_json()["data"]["status"] == "active"

    # Deactivate again, exhaust daily OTP quota, and reactivate via 3 recovery questions
    assert c1.post("/api/customer/account-status", headers=h1, json={"action": "deactivate"}).status_code == 200
    assert c1.get("/api/customer/reactivation-options").get_json()["data"]["fallbackAvailable"] is False

    _exhaust_daily_otp_via_http(app, c1, email=u1["email"], purpose="account_reactivation", headers=h1)
    opts_after = c1.get("/api/customer/reactivation-options").get_json()["data"]
    assert opts_after["otpDailyLimitReached"] is True
    assert opts_after["fallbackAvailable"] is True

    wrong_rq = c1.post(
        "/api/customer/account-status",
        headers=h1,
        json={
            "action": "reactivate",
            "verificationMode": "recovery_questions",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "Wrong School"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
        },
    )
    assert wrong_rq.status_code == 400
    assert wrong_rq.get_json()["error"]["code"] == "RECOVERY_ANSWERS_INVALID"

    good_rq = c1.post(
        "/api/customer/account-status",
        headers=h1,
        json={
            "action": "reactivate",
            "verificationMode": "recovery_questions",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "St Xavier High"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
        },
    )
    assert good_rq.status_code == 200
    assert good_rq.get_json()["data"]["status"] == "active"

    # Banking operations resume cleanly after reactivation
    assert (
        c1.post(
            "/api/deposit",
            headers=h1,
            json={
                "valueDate": "2026-12-24",
                "entryMode": "auto",
                "targetAccountNumber": a1["accountNumber"],
                "targetIfscCode": a1["mockIfscCode"],
                "denominations": {"500": 2},
            },
        ).status_code
        == 200
    )
    assert (
        c1.post(
            "/api/transfer",
            headers=h1,
            json={
                "valueDate": "2026-12-24",
                "recipientAccountNumber": a2["accountNumber"],
                "recipientIfscCode": a2["mockIfscCode"],
                "denominations": {"500": 1},
            },
        ).status_code
        == 200
    )
    assert (
        c1.post(
            "/api/atm/transaction",
            headers=h1,
            json={
                "cardId": card["id"],
                "atmSessionToken": atm_tok,
                "transactionType": "balance_enquiry",
            },
        ).status_code
        == 200
    )
    assert (
        c1.post(
            "/api/cards/apply",
            headers=h1,
            json={"cardCategory": "prepaid", "pin": "7788", "confirmPin": "7788"},
        ).status_code
        == 201
    )


def test_mb10_customer_support_tickets_e2e(app, monkeypatch: pytest.MonkeyPatch) -> None:
    """MB-10: Support ticket create/list/IDOR close/owner close/closed immutability/Admin visibility."""
    _install_otp_spy(monkeypatch)
    monkeypatch.setattr(owner_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    owner_codes: list[str] = []
    orig_owner_gen = owner_service.generate_secure_otp

    def _cap_owner(length: int = 6) -> str:
        code = orig_owner_gen(length)
        owner_codes.append(code)
        return code

    monkeypatch.setattr(owner_service, "generate_secure_otp", _cap_owner)
    app.config["SMTP_USERNAME"] = "test-smtp"
    app.config["SMTP_PASSWORD"] = "test-smtp-pass"
    app.config["SMTP_SENDER_EMAIL"] = "noreply@mockstra.local"

    owner_cust = register_customer_via_http(
        app, monkeypatch, email="mb10.owner@example.com", first_name="Aarav", last_name="Owner"
    )
    u1 = register_customer_via_http(
        app, monkeypatch, email="mb10.cust1@example.com", first_name="Meera", last_name="Nair"
    )
    u2 = register_customer_via_http(
        app, monkeypatch, email="mb10.cust2@example.com", first_name="Dev", last_name="Sen"
    )

    c1, h1 = u1["client"], u1["csrfHeaders"]
    c2, h2 = u2["client"], u2["csrfHeaders"]
    oc, oh = owner_cust["client"], owner_cust["csrfHeaders"]

    with app.app_context():
        setup_owner_identity(
            get_admin_db_session(),
            get_db_session(),
            full_name="Aarav Owner",
            dob="1997-08-15",
            email="mb10.owner@example.com",
            bootstrap_secret="TicketVault#2026!",
            principal_id="MOWN-MB10-001",
        )

    # Create ticket for u1
    create_resp = c1.post(
        "/api/customer/support-requests",
        headers=h1,
        json={
            "category": "card",
            "subject": "ATM card limit clarification",
            "description": "Need confirmation on daily ATM card withdrawal limits.",
        },
    )
    assert create_resp.status_code == 201
    ticket = create_resp.get_json()["data"]
    uid = ticket["requestUid"]
    assert uid.startswith("SUP-")
    assert ticket["status"] == "open"

    # List isolated per customer
    u1_list = c1.get("/api/customer/support-requests").get_json()["data"]["items"]
    u2_list = c2.get("/api/customer/support-requests").get_json()["data"]["items"]
    assert [x["requestUid"] for x in u1_list] == [uid]
    assert u2_list == []

    # Cross-customer close denied
    assert (
        c2.patch(
            f"/api/customer/support-requests/{uid}/close",
            headers=h2,
            json={"note": "Unauthorized close"},
        ).status_code
        == 404
    )

    # Owner close succeeds
    close_resp = c1.patch(
        f"/api/customer/support-requests/{uid}/close",
        headers=h1,
        json={"note": "Resolved after checking limit rules."},
    )
    assert close_resp.status_code == 200
    assert close_resp.get_json()["data"]["status"] == "closed"
    assert close_resp.get_json()["data"]["resolutionNote"] == "Resolved after checking limit rules."

    # Closed ticket cannot reopen or be modified/re-closed
    reclose = c1.patch(
        f"/api/customer/support-requests/{uid}/close",
        headers=h1,
        json={"status": "open", "note": "Attempted reopen"},
    )
    assert reclose.status_code == 400
    assert reclose.get_json()["error"]["code"] == "SUPPORT_REQUEST_ALREADY_CLOSED"
    assert c1.patch(f"/api/customer/support-requests/{uid}/reopen", headers=h1, json={}).status_code == 404
    assert c1.get("/api/customer/support-requests").get_json()["data"]["items"][0]["status"] == "closed"

    # Non-owner and unprovisioned owner denied; active Owner session sees ticket in /api/admin/support-requests
    assert c1.get("/api/admin/support-requests").status_code == 403
    assert oc.get("/api/admin/support-requests").status_code == 403

    assert (
        oc.post(
            "/api/admin/send-otp",
            headers=oh,
            json={"email": owner_cust["email"], "purpose": "owner_verification"},
        ).status_code
        == 200
    )
    ver = oc.post(
        "/api/admin/verify-otp",
        headers=oh,
        json={"email": owner_cust["email"], "otp": owner_codes[-1], "purpose": "owner_verification"},
    )
    assert ver.status_code == 200
    admin_tok = ver.get_json()["data"]["ownerSessionToken"]
    admin_h = {**oh, "X-Owner-Session-Token": admin_tok}

    assert (
        oc.post(
            "/api/admin/provision",
            headers=admin_h,
            json={"approveProvisioning": True, "bootstrapSecret": "TicketVault#2026!"},
        ).status_code
        == 201
    )

    # Without X-Owner-Session-Token after provisioning returns 401
    assert oc.get("/api/admin/support-requests").status_code == 401

    admin_sr = oc.get("/api/admin/support-requests", headers=admin_h)
    assert admin_sr.status_code == 200
    items = admin_sr.get_json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["request_uid"] == uid
    assert items[0]["customer_code"] == u1["auth"]["customerCode"]
    assert items[0]["status"] == "closed"


def test_mb11_forgot_password_daily_quota_recovery_fallback_e2e(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MB-11: Daily OTP exhaustion unlocks 3 recovery questions safely; wrong answers lock; reset clears sign-in lockout."""
    _install_otp_spy(monkeypatch)
    u1 = register_customer_via_http(
        app, monkeypatch, email="mb11.user1@example.com", first_name="Kavya", last_name="Menon"
    )
    u2 = register_customer_via_http(
        app, monkeypatch, email="mb11.user2@example.com", first_name="Arjun", last_name="Bhat"
    )
    u3 = register_customer_via_http(
        app, monkeypatch, email="mb11.user3@example.com", first_name="Nisha", last_name="Verma"
    )
    c1, c2, c3 = u1["client"], u2["client"], u3["client"]

    # Before quota exhaustion: recovery questions stay locked
    pre_opts = c1.post("/api/auth/forgot-password", json={"email": u1["email"]}).get_json()["data"]
    assert pre_opts == {"otpDailyLimitReached": False, "fallbackAvailable": False, "questions": []}

    pre_reset = c1.post(
        "/api/auth/reset-password",
        json={
            "email": u1["email"],
            "verificationMode": "recovery_questions",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "St Xavier High"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
            "newPassword": "FreshStrongPass!2026",
            "confirmPassword": "FreshStrongPass!2026",
        },
    )
    assert pre_reset.status_code == 400
    assert pre_reset.get_json()["error"]["code"] == "OTP_REQUIRED"

    # Exhaust daily OTP quota for u1 via /api/email/send-otp
    _exhaust_daily_otp_via_http(app, c1, email=u1["email"], purpose="forgot_password")

    # /api/auth/forgot-password unlocks ONLY for u1, NOT u2 or unknown email
    u1_opts = c1.post("/api/auth/forgot-password", json={"email": u1["email"]}).get_json()["data"]
    assert u1_opts["otpDailyLimitReached"] is True
    assert u1_opts["fallbackAvailable"] is True
    assert [q["questionNumber"] for q in u1_opts["questions"]] == [1, 2, 3]

    assert c2.post("/api/auth/forgot-password", json={"email": u2["email"]}).get_json()["data"]["fallbackAvailable"] is False
    assert c1.post("/api/auth/forgot-password", json={"email": "nobody.mb11@example.com"}).get_json()["data"] == {
        "otpDailyLimitReached": False,
        "fallbackAvailable": False,
        "questions": [],
    }

    # Lock u1 sign-in with 5 consecutive failed logins
    for _ in range(4):
        assert c1.post("/api/auth/login", json={"email": u1["email"], "password": "WrongPassword!1"}).status_code == 401
    lock_resp = c1.post("/api/auth/login", json={"email": u1["email"], "password": "WrongPassword!1"})
    assert lock_resp.status_code == 429
    assert lock_resp.get_json()["error"]["code"] == "RATE_LIMITED"

    # Wrong recovery answers rejected cleanly
    bad_ans = c1.post(
        "/api/auth/reset-password",
        json={
            "email": u1["email"],
            "verificationMode": "recovery_questions",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "Wrong School"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
            "newPassword": "FreshStrongPass!2026",
            "confirmPassword": "FreshStrongPass!2026",
        },
    )
    assert bad_ans.status_code == 400
    assert bad_ans.get_json()["error"]["code"] == "RECOVERY_ANSWERS_INVALID"

    # Password shorter than 12 chars rejected cleanly (422)
    short_pw = c1.post(
        "/api/auth/reset-password",
        json={
            "email": u1["email"],
            "verificationMode": "recovery_questions",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "St Xavier High"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
            "newPassword": "Short!12",
            "confirmPassword": "Short!12",
        },
    )
    assert short_pw.status_code == 422

    # 3 correct answers + >=12 char strong password succeeds, revokes prior session & clears sign-in lockout
    ok_reset = c1.post(
        "/api/auth/reset-password",
        json={
            "email": u1["email"],
            "verificationMode": "recovery_questions",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "  st   xavier high "},
                {"questionNumber": 2, "answer": "spider-man"},
                {"questionNumber": 3, "answer": "vikram"},
            ],
            "newPassword": "RecoveredPass!2026",
            "confirmPassword": "RecoveredPass!2026",
        },
    )
    assert ok_reset.status_code == 200
    assert c1.get("/api/customer/profile").status_code == 401

    with app.app_context():
        db = get_db_session()
        cust1 = db.execute(select(Customer).where(Customer.email == u1["email"])).scalar_one()
        assert cust1.failed_login_count == 0
        assert cust1.login_locked_until is None

    # Old password rejected, new password accepted even though sign-in had been locked out
    assert c1.post("/api/auth/login", json={"email": u1["email"], "password": u1["password"]}).status_code == 401
    assert c1.post("/api/auth/login", json={"email": u1["email"], "password": "RecoveredPass!2026"}).status_code == 200

    # u3: 5 wrong recovery answers trigger 30-min lockout (429 RATE_LIMITED) on 6th attempt
    _exhaust_daily_otp_via_http(app, c3, email=u3["email"], purpose="forgot_password")
    for _ in range(5):
        r_bad = c3.post(
            "/api/auth/reset-password",
            json={
                "email": u3["email"],
                "verificationMode": "recovery_questions",
                "recoveryAnswers": [
                    {"questionNumber": 1, "answer": "Nope"},
                    {"questionNumber": 2, "answer": "Nope"},
                    {"questionNumber": 3, "answer": "Nope"},
                ],
                "newPassword": "RecoveredPass!2026",
                "confirmPassword": "RecoveredPass!2026",
            },
        )
        assert r_bad.status_code == 400
        assert r_bad.get_json()["error"]["code"] == "RECOVERY_ANSWERS_INVALID"

    r_locked = c3.post(
        "/api/auth/reset-password",
        json={
            "email": u3["email"],
            "verificationMode": "recovery_questions",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "St Xavier High"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
            "newPassword": "RecoveredPass!2026",
            "confirmPassword": "RecoveredPass!2026",
        },
    )
    assert r_locked.status_code == 429
    assert r_locked.get_json()["error"]["code"] == "RATE_LIMITED"
