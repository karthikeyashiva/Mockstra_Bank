"""Tests for customer date-range Account Statement export (PDF & CSV) and security guarantees."""

from __future__ import annotations

import csv
import io

import pytest
from pypdf import PdfReader

from tests.conftest import register_customer_via_http


def _deposit(client, headers, acct: str, ifsc: str, value_date: str, denom: dict[str, int], desc: str):
    resp = client.post(
        "/api/deposit",
        headers=headers,
        json={
            "valueDate": value_date,
            "entryMode": "auto",
            "targetAccountNumber": acct,
            "targetIfscCode": ifsc,
            "denominations": denom,
            "description": desc,
        },
    )
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["data"]


def _withdraw(client, headers, acct: str, ifsc: str, value_date: str, denom: dict[str, int], desc: str):
    resp = client.post(
        "/api/withdraw",
        headers=headers,
        json={
            "valueDate": value_date,
            "entryMode": "auto",
            "accountNumber": acct,
            "mockIfscCode": ifsc,
            "denominations": denom,
            "description": desc,
        },
    )
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["data"]


def test_statement_requires_authentication(client) -> None:
    resp = client.get("/api/transactions/statement?format=pdf")
    assert resp.status_code == 401


def test_statement_pdf_and_csv_date_filtering_isolation_and_formula_escaping(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify PDF/CSV rendering, opening/closing balance math, formula escaping, and zero cross-customer leaks."""
    u1 = register_customer_via_http(
        app,
        monkeypatch,
        email="stmt.alice@example.com",
        first_name="Alice",
        last_name="Nair",
        password="AliceSecret!2026",
    )
    u2 = register_customer_via_http(
        app,
        monkeypatch,
        email="stmt.bob@example.com",
        first_name="Bob",
        last_name="Menon",
        password="BobSecret!2026",
    )
    c1, h1, a1 = u1["client"], u1["csrfHeaders"], u1["auth"]
    c2, h2, a2 = u2["client"], u2["csrfHeaders"], u2["auth"]

    # Alice transactions across dates + CSV formula-injection attempt in description
    tx_early = _deposit(
        c1, h1, a1["accountNumber"], a1["mockIfscCode"],
        "2026-12-01", {"2000": 2}, "Opening Salary Deposit",
    )  # +4,000.00 -> bal 4,000.00
    tx_mid_dep = _deposit(
        c1, h1, a1["accountNumber"], a1["mockIfscCode"],
        "2026-12-10", {"500": 3}, "=SUM(A1:A2) Bonus",
    )  # +1,500.00 -> bal 5,500.00
    tx_mid_wd = _withdraw(
        c1, h1, a1["accountNumber"], a1["mockIfscCode"],
        "2026-12-12", {"500": 1}, "+CMD|'/C calc'!A0 Refund",
    )  # -500.00 -> bal 5,000.00
    tx_late = _deposit(
        c1, h1, a1["accountNumber"], a1["mockIfscCode"],
        "2026-12-20", {"500": 2}, "@IMPORTXML Late Deposit",
    )  # +1,000.00 -> bal 6,000.00
    tx_late_minus = _deposit(
        c1, h1, a1["accountNumber"], a1["mockIfscCode"],
        "2026-12-21", {"200": 1}, "-1+1 Tabular Injection",
    )  # +200.00 -> bal 6,200.00

    # Bob transaction (must NEVER appear in Alice's statement)
    tx_bob = _deposit(
        c2, h2, a2["accountNumber"], a2["mockIfscCode"],
        "2026-12-10", {"2000": 5}, "Bob Private Deposit",
    )

    # 1. PDF statement for Alice over [2026-12-05, 2026-12-15]
    pdf_resp = c1.get(
        "/api/transactions/statement?format=pdf&dateFrom=2026-12-05&dateTo=2026-12-15"
    )
    assert pdf_resp.status_code == 200
    assert pdf_resp.mimetype == "application/pdf"
    assert pdf_resp.data.startswith(b"%PDF-")
    assert "attachment;" in (pdf_resp.headers.get("Content-Disposition") or "")
    assert ".pdf" in (pdf_resp.headers.get("Content-Disposition") or "")
    assert pdf_resp.headers.get("Cache-Control") == "private, no-store"

    reader = PdfReader(io.BytesIO(pdf_resp.data))
    pdf_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "Mockstra Bank" in pdf_text
    assert "Account Statement" in pdf_text
    assert "Alice Nair" in pdf_text
    assert a1["accountNumber"] in pdf_text
    assert f"XXXX XXXX XXXX {a1['accountNumber'][-4:]}" in pdf_text
    assert a1["mockIfscCode"] in pdf_text
    assert "2026-12-05 to 2026-12-15" in pdf_text
    # Opening = 4,000.00, Credits = 1,500.00, Debits = 500.00, Closing = 5,000.00
    assert "INR 4,000.00" in pdf_text
    assert "INR 1,500.00" in pdf_text
    assert "INR 500.00" in pdf_text
    assert "INR 5,000.00" in pdf_text
    assert "SIMULATED" in pdf_text.upper()

    # Included vs excluded transactions & zero cross-customer leaks & zero secret leaks
    assert tx_mid_dep["transactionUid"] in pdf_text
    assert tx_mid_wd["transactionUid"] in pdf_text
    assert tx_early["transactionUid"] not in pdf_text
    assert tx_late["transactionUid"] not in pdf_text
    assert tx_late_minus["transactionUid"] not in pdf_text
    assert tx_bob["transactionUid"] not in pdf_text
    assert a2["accountNumber"] not in pdf_text
    assert "Bob Menon" not in pdf_text
    assert "AliceSecret!2026" not in pdf_text

    # 2. CSV statement for Alice over [2026-12-05, 2026-12-15]
    csv_resp = c1.get(
        "/api/transactions/statement?format=csv&dateFrom=2026-12-05&dateTo=2026-12-15"
    )
    assert csv_resp.status_code == 200
    assert csv_resp.mimetype == "text/csv"
    assert "attachment;" in (csv_resp.headers.get("Content-Disposition") or "")
    assert ".csv" in (csv_resp.headers.get("Content-Disposition") or "")
    assert csv_resp.headers.get("Cache-Control") == "private, no-store"

    csv_text = csv_resp.data.decode("utf-8")
    parsed_rows = list(csv.DictReader(io.StringIO(csv_text)))
    assert len(parsed_rows) == 2
    assert [r["transaction_uid"] for r in parsed_rows] == [
        tx_mid_dep["transactionUid"],
        tx_mid_wd["transactionUid"],
    ]
    # Formula injection payloads MUST be escaped with leading single quote
    assert parsed_rows[0]["description"] == "'=SUM(A1:A2) Bonus"
    assert parsed_rows[1]["description"] == "'+CMD|'/C calc'!A0 Refund"
    assert all(r["account_number"] == a1["accountNumber"] for r in parsed_rows)
    assert tx_bob["transactionUid"] not in csv_text

    # 3. txType filter works cleanly for both CSV and PDF
    csv_wd_only = c1.get(
        "/api/transactions/statement?format=csv&dateFrom=2026-12-01&dateTo=2026-12-31&txType=withdrawal"
    )
    assert csv_wd_only.status_code == 200
    wd_rows = list(csv.DictReader(io.StringIO(csv_wd_only.data.decode("utf-8"))))
    assert len(wd_rows) == 1
    assert wd_rows[0]["transaction_uid"] == tx_mid_wd["transactionUid"]

    # 3b. @ and - formula payloads are also escaped in full-range CSV
    csv_late = c1.get(
        "/api/transactions/statement?format=csv&dateFrom=2026-12-20&dateTo=2026-12-21"
    )
    assert csv_late.status_code == 200
    late_rows = list(csv.DictReader(io.StringIO(csv_late.data.decode("utf-8"))))
    assert [r["description"] for r in late_rows] == [
        "'@IMPORTXML Late Deposit",
        "'-1+1 Tabular Injection",
    ]

    # 4. Empty date range produces valid empty-table PDF and header-only CSV
    empty_pdf = c1.get(
        "/api/transactions/statement?format=pdf&dateFrom=2026-11-01&dateTo=2026-11-30"
    )
    assert empty_pdf.status_code == 200
    assert empty_pdf.data.startswith(b"%PDF-")
    empty_csv = c1.get(
        "/api/transactions/statement?format=csv&dateFrom=2026-11-01&dateTo=2026-11-30"
    )
    assert empty_csv.status_code == 200
    assert list(csv.DictReader(io.StringIO(empty_csv.data.decode("utf-8")))) == []


def test_statement_validation_and_multipage_pdf(app, monkeypatch: pytest.MonkeyPatch) -> None:
    """Validate malformed dates, reversed ranges, invalid formats/types, and multi-page pagination."""
    u = register_customer_via_http(app, monkeypatch, email="stmt.pages@example.com")
    c, h, a = u["client"], u["csrfHeaders"], u["auth"]

    bad_format = c.get("/api/transactions/statement?format=xlsx")
    assert bad_format.status_code == 400
    assert bad_format.get_json()["error"]["code"] == "INVALID_STATEMENT_FORMAT"

    bad_date = c.get("/api/transactions/statement?format=pdf&dateFrom=24-12-2026")
    assert bad_date.status_code == 400
    assert bad_date.get_json()["error"]["code"] == "INVALID_DATE_RANGE"

    bad_calendar = c.get("/api/transactions/statement?format=csv&dateTo=2026-02-30")
    assert bad_calendar.status_code == 400
    assert bad_calendar.get_json()["error"]["code"] == "INVALID_DATE_RANGE"

    reversed_range = c.get(
        "/api/transactions/statement?format=pdf&dateFrom=2026-12-25&dateTo=2026-12-01"
    )
    assert reversed_range.status_code == 400
    assert reversed_range.get_json()["error"]["code"] == "INVALID_DATE_RANGE"

    bad_type = c.get("/api/transactions/statement?format=csv&txType=crypto_swap")
    assert bad_type.status_code == 400
    assert bad_type.get_json()["error"]["code"] == "INVALID_TX_TYPE"

    # Generate enough transactions to span multiple A4 pages cleanly
    for idx in range(42):
        _deposit(
            c,
            h,
            a["accountNumber"],
            a["mockIfscCode"],
            "2026-12-18",
            {"100": 1},
            f"Multi-page ledger entry #{idx + 1} with extended description text",
        )

    multi_pdf = c.get("/api/transactions/statement?format=pdf")
    assert multi_pdf.status_code == 200
    assert multi_pdf.data.startswith(b"%PDF-")
    reader = PdfReader(io.BytesIO(multi_pdf.data))
    assert len(reader.pages) >= 2
    full_text = "\n".join(p.extract_text() or "" for p in reader.pages)
    assert "Multi-page ledger entry #1" in full_text
    assert "Multi-page ledger entry #42" in full_text
