"""HTTP route tests for Cards Management, ATM Eligibility, 3-Strike PIN Lock, and Recovery."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.extensions import get_db_session
from app.models import (
    AuditLog,
    CardSecurityAttempt,
    Customer,
    CustomerRecoveryQuestion,
    EmailVerificationOtp,
    Notification,
)
from app.services import otp_service
from tests.conftest import register_customer_via_http


def test_cards_lifecycle_deactivation_isolation_and_recovery_fallback(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Apply debit/credit/shopping cards, deactivate 1 card, and reactivate via OTP & recovery fallback."""
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    otp_codes: list[str] = []
    orig_gen = otp_service.generate_secure_otp

    def _spy(length: int = 6) -> str:
        c = orig_gen(length)
        otp_codes.append(c)
        return c

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy)

    u = register_customer_via_http(app, monkeypatch, email="cards.user@example.com", first_name="Sonia")
    c, h = u["client"], u["csrfHeaders"]

    # Initial card counts are strictly 0
    init_cards = c.get("/api/cards").get_json()["data"]
    assert init_cards["counts"] == {"activated": 0, "deactivated": 0, "blockedPin": 0, "total": 0}

    # Apply Debit Card (counts -> 1 active), Credit Card (2), Shopping Card (3)
    debit_resp = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "debit", "pin": "1357", "confirmPin": "1357", "dailyLimitPaise": 500_000},
    )
    assert debit_resp.status_code == 201
    debit_card = debit_resp.get_json()["data"]["card"]
    assert debit_card["maskedNumber"].startswith("9000 ")
    assert "pin" not in debit_card

    credit_resp = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "credit", "pin": "2468", "confirmPin": "2468", "dailyLimitPaise": 1_000_000},
    )
    assert credit_resp.status_code == 201
    credit_card = credit_resp.get_json()["data"]["card"]

    shop_resp = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "shopping", "pin": "9876", "confirmPin": "9876"},
    )
    assert shop_resp.status_code == 201

    after_apply = c.get("/api/cards").get_json()["data"]
    assert after_apply["counts"] == {"activated": 3, "deactivated": 0, "blockedPin": 0, "total": 3}

    # ATM eligible cards list NEVER shows Shopping card or ordinary Savings account
    atm_list = c.get("/api/atm/cards").get_json()["data"]
    atm_ids = {card["id"] for card in atm_list["eligibleCards"]}
    assert atm_ids == {debit_card["id"], credit_card["id"]}

    # Update daily limit cleanly
    lim_resp = c.patch("/api/cards/limit", headers=h, json={"cardId": debit_card["id"], "dailyLimitPaise": 300_000})
    assert lim_resp.status_code == 200
    assert lim_resp.get_json()["data"]["dailyLimitPaise"] == 300_000

    # Deactivate Debit Card -> moves to Deactivated Cards; bank account remains ACTIVE
    deact_resp = c.post(
        "/api/cards/deactivate",
        headers=h,
        json={"cardId": debit_card["id"], "reason": "Misplaced temporarily"},
    )
    assert deact_resp.status_code == 200
    assert deact_resp.get_json()["data"]["status"] == "deactivated"

    assert len(c.get("/api/cards/active").get_json()["data"]["activeCards"]) == 2
    assert len(c.get("/api/cards/deactivated").get_json()["data"]["deactivatedCards"]) == 1
    assert c.get("/api/dashboard/summary").get_json()["data"]["account"]["status"] == "active"

    # Reactivate Debit Card via Brevo OTP (purpose='card_reactivation') with fresh PIN -> moves to Active Cards
    send_otp = c.post(
        "/api/email/send-otp",
        headers=h,
        json={"email": u["email"], "purpose": "card_reactivation"},
    )
    assert send_otp.status_code == 200

    react_resp = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={
            "cardId": debit_card["id"],
            "verificationMode": "otp",
            "otp": otp_codes[-1],
            "newPin": "4829",
            "confirmNewPin": "4829",
        },
    )
    assert react_resp.status_code == 200
    assert react_resp.get_json()["data"]["status"] == "active"
    assert c.get("/api/cards").get_json()["data"]["counts"]["activated"] == 3
    assert c.get("/api/cards").get_json()["data"]["counts"]["deactivated"] == 0

    # Also test Credit Card 3-strike ATM PIN lock + Recovery Questions fallback once daily OTP limit reached
    for expected_rem in (2, 1):
        wrong = c.post("/api/atm/verify-pin", headers=h, json={"cardId": credit_card["id"], "pin": "0000"})
        assert wrong.status_code == 401
        assert wrong.get_json()["error"]["details"]["attemptsRemaining"] == expected_rem

    strike3 = c.post("/api/atm/verify-pin", headers=h, json={"cardId": credit_card["id"], "pin": "0000"})
    assert strike3.status_code == 403
    assert strike3.get_json()["error"]["code"] == "CARD_PIN_BLOCKED"

    # Other Debit Card and bank account remain completely active & unaffected!
    assert c.get("/api/dashboard/summary").get_json()["data"]["account"]["status"] == "active"
    atm_post_lock = c.get("/api/atm/cards").get_json()["data"]
    assert [x["id"] for x in atm_post_lock["eligibleCards"]] == [debit_card["id"]]
    assert atm_post_lock["deactivatedCardsCount"] == 1

    # Verify card_security_attempts and security_warning notification persisted
    with app.app_context():
        db = get_db_session()
        attempts = db.execute(select(CardSecurityAttempt).where(CardSecurityAttempt.card_id == credit_card["id"])).scalars().all()
        assert len(attempts) == 3

        cust = db.execute(select(Customer).where(Customer.email == u["email"])).scalar_one()
        limit = int(app.config.get("OTP_DAILY_LIMIT_PER_EMAIL", 10))
        for idx in range(limit):
            db.add(
                EmailVerificationOtp(
                    email=u["email"],
                    purpose="card_reactivation",
                    customer_id=cust.id,
                    otp_hash=f"salt$cardhash{idx}",
                    status="invalidated",
                    expires_at="2099-01-01T00:00:00.000Z",
                    resend_available_at="2020-01-01T00:00:00.000Z",
                    delivery_status="smtp_accepted",
                )
            )
        db.commit()

    # Reactivate blocked Credit Card via 3 recovery questions
    rec_react = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={
            "cardId": credit_card["id"],
            "verificationMode": "recovery_questions",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "St Xavier High"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
            "newPin": "5931",
            "confirmNewPin": "5931",
        },
    )
    assert rec_react.status_code == 200
    assert rec_react.get_json()["data"]["status"] == "active"
    assert rec_react.get_json()["data"]["consecutivePinFailures"] == 0


def test_atm_transactions_balance_enquiry_limits_and_pin_reset_invalidation(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify ATM deposit/withdrawal/balance enquiry, limits, mini-statement, PDF receipt, and PIN reset."""
    u = register_customer_via_http(app, monkeypatch, email="atm.flow@example.com", first_name="Rohan")
    u_other = register_customer_via_http(app, monkeypatch, email="atm.other@example.com", first_name="Zoya")
    c, h = u["client"], u["csrfHeaders"]
    c_other, h_other = u_other["client"], u_other["csrfHeaders"]

    card_res = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "debit", "pin": "1122", "confirmPin": "1122", "dailyLimitPaise": 200_000},
    )
    card_id = card_res.get_json()["data"]["card"]["id"]

    # Another customer cannot verify PIN or deactivate someone else's cardId (404)
    assert c_other.post("/api/atm/verify-pin", headers=h_other, json={"cardId": card_id, "pin": "0000"}).status_code == 404
    assert c_other.post("/api/cards/deactivate", headers=h_other, json={"cardId": card_id}).status_code == 404

    # Unauthenticated ATM balance route without token -> 401
    assert c.get(f"/api/atm/balance?cardId={card_id}").status_code == 401

    pin_res = c.post("/api/atm/verify-pin", headers=h, json={"cardId": card_id, "pin": "1122"})
    assert pin_res.status_code == 200
    atm_token = pin_res.get_json()["data"]["atmSessionToken"]

    # ATM Deposit ₹3,000 via denominations + Idempotency-Key
    atm_dep = c.post(
        "/api/atm/transaction",
        headers={**h, "Idempotency-Key": "atm-dep-1"},
        json={
            "cardId": card_id,
            "atmSessionToken": atm_token,
            "transactionType": "deposit",
            "denominations": {"500": 6},
        },
    )
    assert atm_dep.status_code == 200
    assert atm_dep.get_json()["data"]["balancePaise"] == 300_000
    dep_uid = atm_dep.get_json()["data"]["transaction"]["transactionUid"]

    # ATM Withdrawal exceeding card's daily ₹2,000 limit fails cleanly
    over_daily = c.post(
        "/api/atm/transaction",
        headers=h,
        json={
            "cardId": card_id,
            "atmSessionToken": atm_token,
            "transactionType": "withdrawal",
            "amountPaise": 250_000,
        },
    )
    assert over_daily.status_code == 400
    assert over_daily.get_json()["error"]["code"] == "CARD_DAILY_LIMIT_EXCEEDED"

    # ATM Withdrawal within card limit (₹1,500) succeeds
    wd_ok = c.post(
        "/api/atm/transaction",
        headers={**h, "Idempotency-Key": "atm-wd-1"},
        json={
            "cardId": card_id,
            "atmSessionToken": atm_token,
            "transactionType": "withdrawal",
            "amountPaise": 150_000,
        },
    )
    assert wd_ok.status_code == 200
    assert wd_ok.get_json()["data"]["balancePaise"] == 150_000

    # ATM Balance Enquiry audits without modifying balance or transactions
    bal_enq = c.post(
        "/api/atm/transaction",
        headers=h,
        json={
            "cardId": card_id,
            "atmSessionToken": atm_token,
            "transactionType": "balance_enquiry",
        },
    )
    assert bal_enq.status_code == 200
    assert bal_enq.get_json()["data"]["enquiryUid"].startswith("MENQ")
    assert bal_enq.get_json()["data"]["balancePaise"] == 150_000

    # Authenticated balance & mini-statement endpoints
    bal_get = c.get(f"/api/atm/balance?cardId={card_id}", headers={"X-ATM-Session-Token": atm_token})
    assert bal_get.status_code == 200
    assert bal_get.get_json()["data"]["balancePaise"] == 150_000

    mini = c.get(f"/api/atm/mini-statement?cardId={card_id}", headers={"X-ATM-Session-Token": atm_token})
    assert mini.status_code == 200
    assert len(mini.get_json()["data"]["items"]) == 2
    assert c.get(f"/api/transactions/{dep_uid}/receipt").status_code == 200

    # Resetting card PIN invalidates prior atmSessionToken immediately
    reset_pin = c.post(
        "/api/cards/reset-pin",
        headers=h,
        json={
            "cardId": card_id,
            "verificationMode": "current_pin",
            "currentPin": "1122",
            "newPin": "6482",
            "confirmNewPin": "6482",
        },
    )
    assert reset_pin.status_code == 200

    stale_bal = c.get(f"/api/atm/balance?cardId={card_id}", headers={"X-ATM-Session-Token": atm_token})
    assert stale_bal.status_code == 401
    assert stale_bal.get_json()["error"]["code"] == "ATM_SESSION_EXPIRED"


def test_atm_fourth_attempt_rejected_and_selected_card_isolation_recovery(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Issue 5 (4th attempt rejected on blocked card) & Issue 6 (selected-card isolation + recovery questions + PIN replacement)."""
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    u = register_customer_via_http(app, monkeypatch, email="iso.cards@example.com", first_name="Mira")
    c, h = u["client"], u["csrfHeaders"]

    d1 = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "debit", "pin": "1111", "confirmPin": "1111"},
    ).get_json()["data"]["card"]
    c2 = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "credit", "pin": "2222", "confirmPin": "2222"},
    ).get_json()["data"]["card"]

    # Block Card 1 via 3 wrong ATM PIN strikes
    for _ in range(2):
        assert c.post("/api/atm/verify-pin", headers=h, json={"cardId": d1["id"], "pin": "0000"}).status_code == 401
    assert c.post("/api/atm/verify-pin", headers=h, json={"cardId": d1["id"], "pin": "0000"}).status_code == 403

    # 4th attempt (even with original correct PIN 1111) MUST be rejected with CARD_BLOCKED_PIN
    fourth = c.post("/api/atm/verify-pin", headers=h, json={"cardId": d1["id"], "pin": "1111"})
    assert fourth.status_code == 403
    assert fourth.get_json()["error"]["code"] == "CARD_BLOCKED_PIN"

    # Also deactivate Card 2 manually -> now both Card 1 (blocked_pin) and Card 2 (deactivated) are inactive
    assert c.post("/api/cards/deactivate", headers=h, json={"cardId": c2["id"], "reason": "Travel hold"}).status_code == 200

    # Recover ONLY selected Card 2 via Recovery Questions directly & replace PIN -> Card 1 stays blocked_pin
    rec_c2 = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={
            "cardId": c2["id"],
            "verificationMode": "recovery_questions",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "St Xavier High"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
            "newPin": "7391",
            "confirmNewPin": "7391",
        },
    )
    assert rec_c2.status_code == 200
    assert rec_c2.get_json()["data"]["status"] == "active"

    summary = c.get("/api/cards").get_json()["data"]
    assert [x["id"] for x in summary["activeCards"]] == [c2["id"]]
    assert [x["id"] for x in summary["deactivatedCards"]] == [d1["id"]]
    assert summary["deactivatedCards"][0]["status"] == "blocked_pin"

    # Old PIN for Card 2 fails at ATM, new PIN succeeds
    assert c.post("/api/atm/verify-pin", headers=h, json={"cardId": c2["id"], "pin": "2222"}).status_code == 401
    ok_new = c.post("/api/atm/verify-pin", headers=h, json={"cardId": c2["id"], "pin": "7391"})
    assert ok_new.status_code == 200


def test_two_step_card_recovery_token_binding_and_invalidation(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Part 3 2-step OTP/Questions verify -> card- & method-bound single-use recovery token -> PIN replacement."""
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    otp_codes: list[str] = []
    orig_gen = otp_service.generate_secure_otp

    def _spy(length: int = 6) -> str:
        c = orig_gen(length)
        otp_codes.append(c)
        return c

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy)

    u = register_customer_via_http(app, monkeypatch, email="twostep.card@example.com", first_name="Kiran")
    c, h = u["client"], u["csrfHeaders"]

    card1 = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "debit", "pin": "1111", "confirmPin": "1111"},
    ).get_json()["data"]["card"]
    card2 = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "credit", "pin": "2222", "confirmPin": "2222"},
    ).get_json()["data"]["card"]

    # Deactivate both cards
    assert c.post("/api/cards/deactivate", headers=h, json={"cardId": card1["id"]}).status_code == 200
    assert c.post("/api/cards/deactivate", headers=h, json={"cardId": card2["id"]}).status_code == 200

    # Send card recovery OTP
    assert c.post(
        "/api/email/send-otp",
        headers=h,
        json={"email": u["email"], "purpose": "card_reactivation"},
    ).status_code == 200

    # Wrong OTP fails step-1 verification cleanly without issuing token
    bad_verify = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={
            "cardId": card1["id"],
            "verificationMode": "otp",
            "purpose": "reactivate",
            "otp": "000000",
        },
    )
    assert bad_verify.status_code == 400
    assert bad_verify.get_json()["error"]["code"] == "INVALID_OTP"

    # Correct OTP succeeds & returns recoveryToken bound to card1 + 'otp'
    good_verify = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={
            "cardId": card1["id"],
            "verificationMode": "otp",
            "purpose": "reactivate",
            "otp": otp_codes[-1],
        },
    )
    assert good_verify.status_code == 200
    verify_data = good_verify.get_json()["data"]
    assert verify_data["verified"] is True
    assert verify_data["message"] == "Email OTP Verified Successfully."
    tok_card1 = verify_data["recoveryToken"]

    # Cross-card isolation: token issued for card1 MUST NOT reactivate card2
    cross_card = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={
            "cardId": card2["id"],
            "verificationMode": "otp",
            "recoveryToken": tok_card1,
            "newPin": "8146",
            "confirmNewPin": "8146",
        },
    )
    assert cross_card.status_code == 403
    assert cross_card.get_json()["error"]["code"] == "RECOVERY_AUTH_CARD_MISMATCH"

    # Switching method mismatch on same card rejected
    mode_mismatch = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={
            "cardId": card1["id"],
            "verificationMode": "recovery_questions",
            "recoveryToken": tok_card1,
            "newPin": "8146",
            "confirmNewPin": "8146",
        },
    )
    assert mode_mismatch.status_code == 400
    assert mode_mismatch.get_json()["error"]["code"] == "RECOVERY_AUTH_MODE_MISMATCH"

    # Explicit invalidation (method/card switch in UI) revokes token
    inv = c.post(
        "/api/cards/recovery/invalidate",
        headers=h,
        json={"cardId": card1["id"], "recoveryToken": tok_card1},
    )
    assert inv.status_code == 200
    assert inv.get_json()["data"]["revoked"] == 1

    revoked_use = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={
            "cardId": card1["id"],
            "verificationMode": "otp",
            "recoveryToken": tok_card1,
            "newPin": "8146",
            "confirmNewPin": "8146",
        },
    )
    assert revoked_use.status_code == 400
    assert revoked_use.get_json()["error"]["code"] == "RECOVERY_AUTH_REVOKED"

    # Verify step 1 via wrong recovery questions fails
    bad_q = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={
            "cardId": card1["id"],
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

    # Correct all 3 answers succeed with exact message and reactivate ONLY card1
    good_q = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={
            "cardId": card1["id"],
            "verificationMode": "recovery_questions",
            "purpose": "reactivate",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "St Xavier High"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
        },
    )
    assert good_q.status_code == 200
    q_data = good_q.get_json()["data"]
    assert q_data["message"] == "Recovery Questions Verified Successfully."

    react_ok = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={
            "cardId": card1["id"],
            "verificationMode": "recovery_questions",
            "recoveryToken": q_data["recoveryToken"],
            "newPin": "9264",
            "confirmNewPin": "9264",
        },
    )
    assert react_ok.status_code == 200
    assert (
        react_ok.get_json()["message"]
        == "Your card has been successfully reactivated and your new PIN has been set."
    )
    assert react_ok.get_json()["data"]["status"] == "active"

    # Token is single-use and cannot be replayed
    reused = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={
            "cardId": card1["id"],
            "verificationMode": "recovery_questions",
            "recoveryToken": q_data["recoveryToken"],
            "newPin": "9264",
            "confirmNewPin": "9264",
        },
    )
    assert reused.status_code == 400


def test_daily_limit_value_date_bypass_and_atm_account_limit_blocked(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ensure valueDate rotation cannot bypass daily limits & ATM withdrawals respect account daily limit."""
    from datetime import datetime, timezone

    u = register_customer_via_http(app, monkeypatch, email="limits.sec@example.com", first_name="Kavya")
    c, h = u["client"], u["csrfHeaders"]
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    dep = c.post(
        "/api/deposit",
        headers=h,
        json={
            "valueDate": today_iso,
            "entryMode": "auto",
            "targetAccountNumber": u["auth"]["accountNumber"],
            "targetIfscCode": u["auth"]["mockIfscCode"],
            "denominations": {"2000": 75},
        },
    )
    assert dep.status_code == 200  # ₹1,50,000 deposited

    # Withdraw ₹80,000 today
    w1 = c.post(
        "/api/withdraw",
        headers=h,
        json={
            "valueDate": today_iso,
            "entryMode": "auto",
            "accountNumber": u["auth"]["accountNumber"],
            "mockIfscCode": u["auth"]["mockIfscCode"],
            "denominations": {"2000": 40},
        },
    )
    assert w1.status_code == 200

    # Rotating valueDate to an arbitrary other date on the same day MUST still hit the ₹1,00,000 daily account limit
    w_bypass = c.post(
        "/api/withdraw",
        headers=h,
        json={
            "valueDate": "2020-01-15",
            "entryMode": "auto",
            "accountNumber": u["auth"]["accountNumber"],
            "mockIfscCode": u["auth"]["mockIfscCode"],
            "denominations": {"2000": 15},
        },
    )
    assert w_bypass.status_code == 400
    assert w_bypass.get_json()["error"]["code"] == "DAILY_WITHDRAWAL_LIMIT_EXCEEDED"

    # ATM withdrawal must ALSO enforce the account's ₹1,00,000 daily limit even when card limit is ₹5,00,000
    card_res = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "debit", "pin": "2468", "confirmPin": "2468", "dailyLimitPaise": 50_000_000},
    )
    assert card_res.status_code == 201
    card_id = card_res.get_json()["data"]["card"]["id"]
    atm_tok = c.post("/api/atm/verify-pin", headers=h, json={"cardId": card_id, "pin": "2468"}).get_json()["data"]["atmSessionToken"]

    atm_over = c.post(
        "/api/atm/transaction",
        headers=h,
        json={
            "cardId": card_id,
            "atmSessionToken": atm_tok,
            "transactionType": "withdrawal",
            "amountPaise": 30_00_000,
        },
    )
    assert atm_over.status_code == 400
    assert atm_over.get_json()["error"]["code"] == "DAILY_WITHDRAWAL_LIMIT_EXCEEDED"


def test_card_limit_requires_active_card_and_pin_reset_locks_on_three_failures(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify deactivated card limit changes return 403 and 3 wrong PIN resets lock card atomically."""
    u = register_customer_via_http(app, monkeypatch, email="pinlock.sec@example.com", first_name="Rhea")
    c, h = u["client"], u["csrfHeaders"]

    card_res = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "debit", "pin": "1357", "confirmPin": "1357"},
    )
    assert card_res.status_code == 201
    card_id = card_res.get_json()["data"]["card"]["id"]

    # Deactivate card -> limit update MUST return 403 CARD_NOT_ACTIVE
    assert c.post("/api/cards/deactivate", headers=h, json={"cardId": card_id, "reason": "Pause"}).status_code == 200
    lim_blocked = c.patch("/api/cards/limit", headers=h, json={"cardId": card_id, "dailyLimitPaise": 1_000_000})
    assert lim_blocked.status_code == 403
    assert lim_blocked.get_json()["error"]["code"] == "CARD_NOT_ACTIVE"

    # Fresh active card: 3 wrong current-PIN attempts on reset-pin must block to blocked_pin cleanly
    card2_res = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "credit", "pin": "2468", "confirmPin": "2468"},
    )
    assert card2_res.status_code == 201
    card2_id = card2_res.get_json()["data"]["card"]["id"]

    for attempt in (1, 2):
        bad = c.post(
            "/api/cards/reset-pin",
            headers=h,
            json={
                "cardId": card2_id,
                "verificationMode": "current_pin",
                "currentPin": "9999",
                "newPin": "5555",
                "confirmNewPin": "5555",
            },
        )
        assert bad.status_code == 400
        assert bad.get_json()["error"]["code"] == "INVALID_PIN"

    third = c.post(
        "/api/cards/reset-pin",
        headers=h,
        json={
            "cardId": card2_id,
            "verificationMode": "current_pin",
            "currentPin": "9999",
            "newPin": "5555",
            "confirmNewPin": "5555",
        },
    )
    assert third.status_code == 403
    assert third.get_json()["error"]["code"] == "CARD_PIN_BLOCKED"

    listed = c.get("/api/cards").get_json()["data"]
    deact_match = [item for item in listed["deactivatedCards"] if item["id"] == card2_id]
    assert len(deact_match) == 1
    assert deact_match[0]["status"] == "blocked_pin"


def test_dashboard_cards_atm_parity_when_card_blocked_pin(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify 1st/2nd/3rd wrong PIN lock, blocked_pin parity across Dashboard/Cards/ATM, and reactivation refresh."""
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    otp_codes: list[str] = []
    orig_gen = otp_service.generate_secure_otp

    def _spy(length: int = 6) -> str:
        code = orig_gen(length)
        otp_codes.append(code)
        return code

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy)

    u = register_customer_via_http(app, monkeypatch, email="parity.pin@example.com", first_name="Aanya")
    c, h = u["client"], u["csrfHeaders"]

    card1 = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "debit", "pin": "1234", "confirmPin": "1234", "dailyLimitPaise": 500_000},
    ).get_json()["data"]["card"]

    # First verify valid ATM session token before locking, so we can verify blocked_pin also blocks ATM execution
    ok_pin = c.post("/api/atm/verify-pin", headers=h, json={"cardId": card1["id"], "pin": "1234"})
    assert ok_pin.status_code == 200
    stale_atm_token = ok_pin.get_json()["data"]["atmSessionToken"]

    # 1st & 2nd wrong ATM PIN -> 2 then 1 attempt remaining
    w1 = c.post("/api/atm/verify-pin", headers=h, json={"cardId": card1["id"], "pin": "0000"})
    assert w1.status_code == 401
    assert w1.get_json()["error"]["details"]["attemptsRemaining"] == 2

    w2 = c.post("/api/atm/verify-pin", headers=h, json={"cardId": card1["id"], "pin": "0000"})
    assert w2.status_code == 401
    assert w2.get_json()["error"]["details"]["attemptsRemaining"] == 1

    # 3rd wrong ATM PIN -> status='blocked_pin'
    w3 = c.post("/api/atm/verify-pin", headers=h, json={"cardId": card1["id"], "pin": "0000"})
    assert w3.status_code == 403
    assert w3.get_json()["error"]["code"] == "CARD_PIN_BLOCKED"
    assert w3.get_json()["error"]["details"]["cardBlocked"] is True
    assert w3.get_json()["error"]["details"]["attemptsRemaining"] == 0

    # Further operations on blocked_pin card are strictly blocked
    assert (
        c.post("/api/atm/verify-pin", headers=h, json={"cardId": card1["id"], "pin": "1234"}).status_code
        == 403
    )
    assert (
        c.post(
            "/api/atm/transaction",
            headers=h,
            json={
                "cardId": card1["id"],
                "atmSessionToken": stale_atm_token,
                "transactionType": "balance_enquiry",
            },
        ).status_code
        == 403
    )
    assert (
        c.post(
            "/api/cards/reset-pin",
            headers=h,
            json={
                "cardId": card1["id"],
                "verificationMode": "current_pin",
                "currentPin": "1234",
                "newPin": "4321",
                "confirmNewPin": "4321",
            },
        ).status_code
        == 400
    )
    assert (
        c.patch("/api/cards/limit", headers=h, json={"cardId": card1["id"], "dailyLimitPaise": 200_000}).status_code
        == 403
    )

    # Dashboard, Cards Management, and ATM counts MUST all agree: 0 active, 1 deactivated/blocked
    dash = c.get("/api/dashboard/summary").get_json()["data"]
    assert dash["cardCounts"] == {
        "activeCards": 0,
        "deactivatedCards": 1,
        "deactivatedOnlyCards": 0,
        "blockedPinCards": 1,
        "totalCards": 1,
    }
    assert dash["deactivatedCardPreview"] is not None
    assert dash["deactivatedCardPreview"]["status"] == "blocked_pin"

    cards_summary = c.get("/api/cards").get_json()["data"]
    assert cards_summary["counts"] == {"activated": 0, "deactivated": 0, "blockedPin": 1, "total": 1}
    assert len(cards_summary["deactivatedCards"]) == 1
    assert cards_summary["deactivatedCards"][0]["status"] == "blocked_pin"

    atm_summary = c.get("/api/atm/cards").get_json()["data"]
    assert atm_summary["activeCardsCount"] == 0
    assert atm_summary["deactivatedCardsCount"] == 1
    assert atm_summary["blockedPinCardsCount"] == 1
    assert atm_summary["eligibleCards"] == []

    # Verify security audit logs, card_security_attempts, and security_warning notification persisted
    with app.app_context():
        db = get_db_session()
        cust = db.execute(select(Customer).where(Customer.email == u["email"])).scalar_one()
        attempts = (
            db.execute(select(CardSecurityAttempt).where(CardSecurityAttempt.card_id == card1["id"]))
            .scalars()
            .all()
        )
        failed_attempts = [a for a in attempts if a.success == 0]
        assert len(failed_attempts) == 4
        assert [a.failure_count_after for a in failed_attempts] == [1, 2, 3, 3]
        blocked_logs = (
            db.execute(
                select(AuditLog).where(
                    AuditLog.customer_id == cust.id,
                    AuditLog.action == "atm_card_blocked_pin",
                )
            )
            .scalars()
            .all()
        )
        assert len(blocked_logs) == 1
        warn_notifs = (
            db.execute(
                select(Notification).where(
                    Notification.customer_id == cust.id,
                    Notification.event_type == "security_warning",
                )
            )
            .scalars()
            .all()
        )
        assert len(warn_notifs) >= 1

    # Add a 2nd card and manually deactivate it -> Dashboard counts show 0 active, 2 deactivated (1 deactivated + 1 blocked_pin)
    card2 = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "credit", "pin": "5678", "confirmPin": "5678"},
    ).get_json()["data"]["card"]
    assert c.post("/api/cards/deactivate", headers=h, json={"cardId": card2["id"], "reason": "Hold"}).status_code == 200

    dash_mixed = c.get("/api/dashboard/summary").get_json()["data"]
    assert dash_mixed["cardCounts"] == {
        "activeCards": 0,
        "deactivatedCards": 2,
        "deactivatedOnlyCards": 1,
        "blockedPinCards": 1,
        "totalCards": 2,
    }

    # Reactivate blocked Card 1 via OTP + new PIN -> Dashboard & Cards counts update immediately
    assert c.post("/api/email/send-otp", headers=h, json={"email": u["email"], "purpose": "card_reactivation"}).status_code == 200
    ver = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={"cardId": card1["id"], "verificationMode": "otp", "purpose": "reactivate", "otp": otp_codes[-1]},
    )
    assert ver.status_code == 200
    tok = ver.get_json()["data"]["recoveryToken"]

    react = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={
            "cardId": card1["id"],
            "verificationMode": "otp",
            "recoveryToken": tok,
            "newPin": "4829",
            "confirmNewPin": "4829",
        },
    )
    assert react.status_code == 200
    assert react.get_json()["data"]["status"] == "active"
    assert react.get_json()["data"]["consecutivePinFailures"] == 0

    dash_after = c.get("/api/dashboard/summary").get_json()["data"]
    assert dash_after["cardCounts"] == {
        "activeCards": 1,
        "deactivatedCards": 1,
        "deactivatedOnlyCards": 1,
        "blockedPinCards": 0,
        "totalCards": 2,
    }
    assert c.post("/api/atm/verify-pin", headers=h, json={"cardId": card1["id"], "pin": "4829"}).status_code == 200


def test_recovery_questions_unicode_normalization_lockout_and_reenrollment(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify NFKC/whitespace normalization, 5-attempt recovery lockout, and secure re-enrollment."""
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    otp_codes: list[str] = []
    orig_gen = otp_service.generate_secure_otp

    def _spy(length: int = 6) -> str:
        code = orig_gen(length)
        otp_codes.append(code)
        return code

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy)

    # Unauthenticated access to recovery questions is rejected
    anon = app.test_client()
    assert anon.get("/api/customer/recovery-questions").status_code == 401

    u = register_customer_via_http(app, monkeypatch, email="rec.norm@example.com", first_name="Kavya")
    c, h = u["client"], u["csrfHeaders"]

    q_resp = c.get("/api/customer/recovery-questions")
    assert q_resp.status_code == 200
    q_data = q_resp.get_json()["data"]
    assert q_data["configured"] is True
    assert [q["questionNumber"] for q in q_data["questions"]] == [1, 2, 3]
    assert q_data["questions"][0]["questionText"] == "What is your school name?"
    assert "answerHash" not in q_data["questions"][0]
    assert "answer_hash" not in q_data["questions"][0]

    card = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "debit", "pin": "2244", "confirmPin": "2244"},
    ).get_json()["data"]["card"]
    assert c.post("/api/cards/deactivate", headers=h, json={"cardId": card["id"]}).status_code == 200

    # Unicode NFKC full-width characters + NBSP + internal whitespace + mixed case match stored hashes
    norm_verify = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={
            "cardId": card["id"],
            "verificationMode": "recovery_questions",
            "purpose": "reactivate",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "  st\u00a0  xavier   HIGH\t"},
                {"questionNumber": 2, "answer": "Ｓｐｉｄｅｒ－Ｍａｎ"},
                {"questionNumber": 3, "answer": "  VIKRAM  "},
            ],
        },
    )
    assert norm_verify.status_code == 200
    assert norm_verify.get_json()["data"]["verified"] is True

    # 5 wrong recovery attempts followed by 6th attempt -> 429 RATE_LIMITED lockout
    for _ in range(5):
        wrong_q = c.post(
            "/api/cards/recovery/verify",
            headers=h,
            json={
                "cardId": card["id"],
                "verificationMode": "recovery_questions",
                "purpose": "reactivate",
                "recoveryAnswers": [
                    {"questionNumber": 1, "answer": "Wrong School"},
                    {"questionNumber": 2, "answer": "Spider-Man"},
                    {"questionNumber": 3, "answer": "Vikram"},
                ],
            },
        )
        assert wrong_q.status_code == 400
        assert wrong_q.get_json()["error"]["code"] == "RECOVERY_ANSWERS_INVALID"

    locked_q = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={
            "cardId": card["id"],
            "verificationMode": "recovery_questions",
            "purpose": "reactivate",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "St Xavier High"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
        },
    )
    assert locked_q.status_code == 429
    assert locked_q.get_json()["error"]["code"] == "RATE_LIMITED"

    # Re-enroll recovery questions: send OTP with purpose='account_reactivation'
    assert (
        c.post(
            "/api/email/send-otp",
            headers=h,
            json={"email": u["email"], "purpose": "account_reactivation"},
        ).status_code
        == 200
    )
    valid_otp = otp_codes[-1]

    # Wrong current password returns 401 WITHOUT burning the OTP
    bad_pw = c.post(
        "/api/customer/recovery-questions",
        headers=h,
        json={
            "currentPassword": "WrongPassword!999",
            "otp": valid_otp,
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "Delhi Public School"},
                {"questionNumber": 2, "answer": "Iron Man"},
                {"questionNumber": 3, "answer": "Ananya"},
            ],
        },
    )
    assert bad_pw.status_code == 401
    assert bad_pw.get_json()["error"]["code"] == "INVALID_PASSWORD"

    # Wrong OTP returns 400 INVALID_OTP
    bad_otp = c.post(
        "/api/customer/recovery-questions",
        headers=h,
        json={
            "currentPassword": u["password"],
            "otp": "000000",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "Delhi Public School"},
                {"questionNumber": 2, "answer": "Iron Man"},
                {"questionNumber": 3, "answer": "Ananya"},
            ],
        },
    )
    assert bad_otp.status_code == 400
    assert bad_otp.get_json()["error"]["code"] == "INVALID_OTP"

    # Blank/whitespace answer rejected with 422 before consuming OTP
    blank_ans = c.post(
        "/api/customer/recovery-questions",
        headers=h,
        json={
            "currentPassword": u["password"],
            "otp": valid_otp,
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "   "},
                {"questionNumber": 2, "answer": "Iron Man"},
                {"questionNumber": 3, "answer": "Ananya"},
            ],
        },
    )
    assert blank_ans.status_code == 422

    # Valid re-enrollment succeeds, clears lockout, and resets failed_attempts
    reenroll_ok = c.post(
        "/api/customer/recovery-questions",
        headers=h,
        json={
            "currentPassword": u["password"],
            "otp": valid_otp,
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "Delhi Public School"},
                {"questionNumber": 2, "answer": "Iron Man"},
                {"questionNumber": 3, "answer": "Ananya"},
            ],
        },
    )
    assert reenroll_ok.status_code == 200
    assert reenroll_ok.get_json()["data"]["configured"] is True

    # Reusing the same OTP after re-enrollment is rejected
    reuse_otp = c.post(
        "/api/customer/recovery-questions",
        headers=h,
        json={
            "currentPassword": u["password"],
            "otp": valid_otp,
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "Other"},
                {"questionNumber": 2, "answer": "Other"},
                {"questionNumber": 3, "answer": "Other"},
            ],
        },
    )
    assert reuse_otp.status_code == 400
    assert reuse_otp.get_json()["error"]["code"] == "OTP_REUSED"

    # Verify DB failed_attempts reset and zero plaintext answers in audit log
    with app.app_context():
        db = get_db_session()
        cust = db.execute(select(Customer).where(Customer.email == u["email"])).scalar_one()
        q_rows = (
            db.execute(select(CustomerRecoveryQuestion).where(CustomerRecoveryQuestion.customer_id == cust.id))
            .scalars()
            .all()
        )
        assert all(r.failed_attempts == 0 and r.locked_until is None for r in q_rows)
        reenroll_audit = db.execute(
            select(AuditLog).where(
                AuditLog.customer_id == cust.id,
                AuditLog.action == "recovery_questions_reenrolled",
            )
        ).scalar_one()
        assert "Delhi Public School" not in reenroll_audit.metadata_json
        assert "Ananya" not in reenroll_audit.metadata_json

    # Old answers no longer work; new answers verify and reactivate card immediately (rate limit was cleared)
    old_fail = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={
            "cardId": card["id"],
            "verificationMode": "recovery_questions",
            "purpose": "reactivate",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "St Xavier High"},
                {"questionNumber": 2, "answer": "Spider-Man"},
                {"questionNumber": 3, "answer": "Vikram"},
            ],
        },
    )
    assert old_fail.status_code == 400
    assert old_fail.get_json()["error"]["code"] == "RECOVERY_ANSWERS_INVALID"

    new_ok = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={
            "cardId": card["id"],
            "verificationMode": "recovery_questions",
            "purpose": "reactivate",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "  delhi\u00a0 public   SCHOOL "},
                {"questionNumber": 2, "answer": "iron man"},
                {"questionNumber": 3, "answer": "ANANYA"},
            ],
        },
    )
    assert new_ok.status_code == 200
    tok = new_ok.get_json()["data"]["recoveryToken"]

    react_done = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={
            "cardId": card["id"],
            "verificationMode": "recovery_questions",
            "recoveryToken": tok,
            "newPin": "5931",
            "confirmNewPin": "5931",
        },
    )
    assert react_done.status_code == 200
    assert react_done.get_json()["data"]["status"] == "active"


def test_card_pin_policy_rejects_reuse_weak_and_dob_pins(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify card reactivation & PIN reset strictly block PIN reuse, weak PINs, and DOB-derived PINs without burning valid recovery token."""
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    otp_codes: list[str] = []
    orig_gen = otp_service.generate_secure_otp

    def _spy(length: int = 6) -> str:
        code = orig_gen(length)
        otp_codes.append(code)
        return code

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy)

    u = register_customer_via_http(app, monkeypatch, email="pin.policy@example.com", first_name="Aarav")
    c, h = u["client"], u["csrfHeaders"]

    card = c.post(
        "/api/cards/apply",
        headers=h,
        json={"cardCategory": "debit", "pin": "4829", "confirmPin": "4829"},
    ).get_json()["data"]["card"]

    for _ in range(2):
        assert c.post("/api/atm/verify-pin", headers=h, json={"cardId": card["id"], "pin": "0000"}).status_code == 401
    assert c.post("/api/atm/verify-pin", headers=h, json={"cardId": card["id"], "pin": "0000"}).status_code == 403

    assert c.post("/api/email/send-otp", headers=h, json={"email": u["email"], "purpose": "card_reactivation"}).status_code == 200
    tok = c.post(
        "/api/cards/recovery/verify",
        headers=h,
        json={"cardId": card["id"], "verificationMode": "otp", "purpose": "reactivate", "otp": otp_codes[-1]},
    ).get_json()["data"]["recoveryToken"]

    # Reused blocked PIN rejected without consuming token
    reuse = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={"cardId": card["id"], "verificationMode": "otp", "recoveryToken": tok, "newPin": "4829", "confirmNewPin": "4829"},
    )
    assert reuse.status_code == 400
    assert reuse.get_json()["error"]["code"] == "PIN_REUSE_FORBIDDEN"

    # Weak sequential/repeated/paired PINs rejected without consuming token
    for weak_pin in ("1234", "4321", "1111", "7788", "1212"):
        weak = c.post(
            "/api/cards/reactivate",
            headers=h,
            json={"cardId": card["id"], "verificationMode": "otp", "recoveryToken": tok, "newPin": weak_pin, "confirmNewPin": weak_pin},
        )
        assert weak.status_code == 400
        assert weak.get_json()["error"]["code"] == "WEAK_CARD_PIN"

    # DOB-derived PINs (fixture DOB is 1997-08-15) rejected without consuming token
    for dob_pin in ("1997", "1508", "0815"):
        dob_res = c.post(
            "/api/cards/reactivate",
            headers=h,
            json={"cardId": card["id"], "verificationMode": "otp", "recoveryToken": tok, "newPin": dob_pin, "confirmNewPin": dob_pin},
        )
        assert dob_res.status_code == 400
        assert dob_res.get_json()["error"]["code"] == "DOB_DERIVED_CARD_PIN"

    # Strong non-DOB non-reused PIN still succeeds using the preserved token
    ok_res = c.post(
        "/api/cards/reactivate",
        headers=h,
        json={"cardId": card["id"], "verificationMode": "otp", "recoveryToken": tok, "newPin": "6482", "confirmNewPin": "6482"},
    )
    assert ok_res.status_code == 200
    assert ok_res.get_json()["data"]["status"] == "active"


def test_card_recovery_otp_expired_reused_and_cross_customer_blocked(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify expired/reused Email OTP rejection and unauthorized cross-customer card recovery rejection."""
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    otp_codes: list[str] = []
    orig_gen = otp_service.generate_secure_otp

    def _spy(length: int = 6) -> str:
        code = orig_gen(length)
        otp_codes.append(code)
        return code

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy)

    u1 = register_customer_via_http(app, monkeypatch, email="owner.card@example.com", first_name="Meera")
    u2 = register_customer_via_http(app, monkeypatch, email="intruder.card@example.com", first_name="Vikrant")
    c1, h1 = u1["client"], u1["csrfHeaders"]
    c2, h2 = u2["client"], u2["csrfHeaders"]

    card = c1.post(
        "/api/cards/apply",
        headers=h1,
        json={"cardCategory": "debit", "pin": "1111", "confirmPin": "1111"},
    ).get_json()["data"]["card"]
    assert c1.post("/api/cards/deactivate", headers=h1, json={"cardId": card["id"]}).status_code == 200

    # Unauthorized customer cannot verify or reactivate u1's card
    assert (
        c2.post(
            "/api/cards/recovery/verify",
            headers=h2,
            json={
                "cardId": card["id"],
                "verificationMode": "recovery_questions",
                "purpose": "reactivate",
                "recoveryAnswers": [
                    {"questionNumber": 1, "answer": "St Xavier High"},
                    {"questionNumber": 2, "answer": "Spider-Man"},
                    {"questionNumber": 3, "answer": "Vikram"},
                ],
            },
        ).status_code
        == 404
    )
    assert (
        c2.post(
            "/api/cards/reactivate",
            headers=h2,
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
        ).status_code
        == 404
    )

    # Send OTP and force-expire it in DB -> rejected with OTP_EXPIRED
    assert (
        c1.post(
            "/api/email/send-otp",
            headers=h1,
            json={"email": u1["email"], "purpose": "card_reactivation"},
        ).status_code
        == 200
    )
    expired_code = otp_codes[-1]
    with app.app_context():
        db = get_db_session()
        otp_row = (
            db.execute(
                select(EmailVerificationOtp)
                .where(EmailVerificationOtp.email == u1["email"], EmailVerificationOtp.purpose == "card_reactivation")
                .order_by(EmailVerificationOtp.id.desc())
                .limit(1)
            )
            .scalar_one()
        )
        otp_row.expires_at = "2020-01-01T00:00:00.000Z"
        otp_row.resend_available_at = "2020-01-01T00:00:00.000Z"
        db.commit()

    exp_res = c1.post(
        "/api/cards/recovery/verify",
        headers=h1,
        json={"cardId": card["id"], "verificationMode": "otp", "purpose": "reactivate", "otp": expired_code},
    )
    assert exp_res.status_code == 400
    assert exp_res.get_json()["error"]["code"] == "OTP_EXPIRED"

    # Request fresh OTP, verify once (consumes OTP), then replay same OTP -> rejected with OTP_REUSED
    assert (
        c1.post(
            "/api/email/send-otp",
            headers=h1,
            json={"email": u1["email"], "purpose": "card_reactivation"},
        ).status_code
        == 200
    )
    fresh_code = otp_codes[-1]
    ok_res = c1.post(
        "/api/cards/recovery/verify",
        headers=h1,
        json={"cardId": card["id"], "verificationMode": "otp", "purpose": "reactivate", "otp": fresh_code},
    )
    assert ok_res.status_code == 200

    replay_res = c1.post(
        "/api/cards/recovery/verify",
        headers=h1,
        json={"cardId": card["id"], "verificationMode": "otp", "purpose": "reactivate", "otp": fresh_code},
    )
    assert replay_res.status_code == 400
    assert replay_res.get_json()["error"]["code"] == "OTP_REUSED"
