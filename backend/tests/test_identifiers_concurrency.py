"""Concurrency-safe Account Number (4829163750280001+) & Mock IFSC (MOCK0000001+) tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import re

import pytest
from sqlalchemy import select, update

from app.extensions import get_db_session
from app.models import AccountNumberSequence, MockIfscSequence
from app.schemas.auth_schema import AddressPayload, RecoveryAnswerPayload, RegisterCustomerPayload
from app.services import auth_service, otp_service
from app.services.identifier_service import allocate_account_number, allocate_mock_ifsc
from app.utils.errors import ApiError
from app.utils.sqlite_tx import execute_immediate_tx
from tests.conftest import register_customer_via_http


def test_sequential_account_number_and_mock_ifsc_via_http(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """First accounts must strictly start at 4829163750280001 / MOCK0000001 cleanly."""
    c1 = register_customer_via_http(app, monkeypatch, email="seq1@example.com", first_name="One")
    c2 = register_customer_via_http(app, monkeypatch, email="seq2@example.com", first_name="Two")
    c3 = register_customer_via_http(app, monkeypatch, email="seq3@example.com", first_name="Three")

    assert c1["auth"]["accountNumber"] == "4829163750280001"
    assert c1["auth"]["mockIfscCode"] == "MOCK0000001"
    assert c2["auth"]["accountNumber"] == "4829163750280002"
    assert c2["auth"]["mockIfscCode"] == "MOCK0000002"
    assert c3["auth"]["accountNumber"] == "4829163750280003"
    assert c3["auth"]["mockIfscCode"] == "MOCK0000003"

    for acct_obj in (c1, c2, c3):
        acct_num = acct_obj["auth"]["accountNumber"]
        ifsc = acct_obj["auth"]["mockIfscCode"]
        assert re.fullmatch(r"482916375028\d{4}", acct_num)
        assert re.fullmatch(r"MOCK0\d{6}", ifsc)


def test_concurrent_registration_allocation_zero_duplicates(app) -> None:
    """Multi-threaded WAL SQLite BEGIN IMMEDIATE allocations never duplicate or skip suffixes."""
    factory = app.extensions["db_session_factory"]

    def _allocate_pair(idx: int) -> tuple[str, str]:
        with app.app_context():
            sess = factory()
            try:
                def _tx(tx_s):
                    return allocate_account_number(tx_s), allocate_mock_ifsc(tx_s)

                return execute_immediate_tx(sess, _tx, max_retries=10, base_delay_sec=0.01)
            finally:
                sess.close()

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_allocate_pair, range(12)))

    acct_nums = [r[0] for r in results]
    ifsc_codes = [r[1] for r in results]

    assert len(set(acct_nums)) == 12
    assert len(set(ifsc_codes)) == 12
    assert sorted(acct_nums) == [f"482916375028{i:04d}" for i in range(1, 13)]
    assert sorted(ifsc_codes) == [f"MOCK0{i:06d}" for i in range(1, 13)]


def test_sequence_exhaustion_halts_cleanly_without_wraparound(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reaching suffix 9999 halts further account issuance cleanly with HTTP 503."""
    with app.app_context():
        db = get_db_session()
        db.execute(
            update(AccountNumberSequence)
            .where(AccountNumberSequence.prefix == "482916375028")
            .values(last_value=9998, is_exhausted=0)
        )
        db.commit()

    # Registration #9999 succeeds
    last_ok = register_customer_via_http(app, monkeypatch, email="last9999@example.com")
    assert last_ok["auth"]["accountNumber"] == "4829163750289999"

    # Next registration attempts to allocate suffix > 9999 -> must fail 503 cleanly
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    captured: dict[str, str] = {}
    orig_gen = otp_service.generate_secure_otp

    def _spy(length: int = 6) -> str:
        c = orig_gen(length)
        captured["otp"] = c
        return c

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy)

    c = app.test_client()
    tok = c.post("/api/auth/session", json={}).get_json()["data"]["registrationSessionToken"]
    c.post("/api/email/send-otp", json={"email": "over10000@example.com", "purpose": "registration", "registrationSessionToken": tok})
    c.post("/api/email/verify-otp", json={"email": "over10000@example.com", "otp": captured["otp"], "purpose": "registration", "registrationSessionToken": tok})

    over_resp = c.post(
        "/api/auth/register",
        json={
            "registrationSessionToken": tok,
            "firstName": "Over",
            "lastName": "Limit",
            "gender": "Male",
            "dateOfBirth": "1999-01-01",
            "email": "over10000@example.com",
            "currentAddress": {
                "houseNumber": "9",
                "streetArea": "Main",
                "city": "Delhi",
                "district": "New Delhi",
                "state": "Delhi",
            },
            "sameAsCurrentAddress": True,
            "signatureType": "type",
            "signatureTypedText": "Over Limit",
            "password": "StrongPass!2026",
            "confirmPassword": "StrongPass!2026",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "School"},
                {"questionNumber": 2, "answer": "Hero"},
                {"questionNumber": 3, "answer": "Friend"},
            ],
        },
    )
    assert over_resp.status_code == 503
    assert over_resp.get_json()["error"]["code"] == "ACCOUNT_SEQUENCE_EXHAUSTED"

    # Also check Mock IFSC exhaustion cleanly raises 503
    with app.app_context():
        db = get_db_session()
        seq = db.execute(select(AccountNumberSequence)).scalar_one()
        assert seq.is_exhausted == 1
        assert seq.last_value == 9999

        db.execute(
            update(MockIfscSequence)
            .where(MockIfscSequence.prefix == "MOCK")
            .values(last_value=999999, is_exhausted=0)
        )
        db.commit()
        with pytest.raises(ApiError) as exc_info:
            execute_immediate_tx(db, lambda tx_s: allocate_mock_ifsc(tx_s))
        assert exc_info.value.code == "IFSC_SEQUENCE_EXHAUSTED"
        assert AddressPayload and RecoveryAnswerPayload and RegisterCustomerPayload and auth_service
