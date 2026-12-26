"""Authoritative PDF receipt generator for committed SQLite transactions (no PIN/full PAN)."""

from __future__ import annotations

import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.account import CustomerAccount
from app.models.card import Card
from app.models.customer import Customer, CustomerProfile
from app.models.transaction import Transaction, TransactionDenomination
from app.utils.errors import ApiError
from app.utils.indian_words import format_inr_paise

TX_LABELS = {
    "deposit": "Cash Deposit",
    "withdrawal": "Cash Withdrawal",
    "atm_deposit": "ATM Deposit",
    "atm_withdrawal": "ATM Withdrawal",
    "transfer_sent": "Money Transfer (Sent)",
    "transfer_received": "Money Transfer (Received)",
    "adjustment": "Adjustment",
    "reversal": "Reversal",
}


def _fmt_pdf_inr(paise: int) -> str:
    return format_inr_paise(int(paise)).replace("₹", "INR ")


def _pdf_safe_text(val: str) -> str:
    """Replace non-WinAnsi rupee symbols cleanly for Type1 Helvetica PDF output."""
    return str(val).replace("₹", "INR ")


def _mask_account_number(account_number: str | None) -> str:
    if not account_number:
        return "—"
    digits = "".join(ch for ch in account_number if ch.isdigit())
    if len(digits) >= 4:
        return f"XXXX XXXX XXXX {digits[-4:]}"
    return account_number.strip() or "—"


def build_transaction_receipt_pdf(
    session: Session, customer_id: int, transaction_uid: str
) -> tuple[bytes, str]:
    """Generate a downloadable PDF receipt exclusively from a committed transaction row."""
    tx = session.execute(
        select(Transaction).where(
            Transaction.transaction_uid == transaction_uid,
            Transaction.customer_id == customer_id,
        )
    ).scalar_one_or_none()
    if tx is None:
        raise ApiError("TRANSACTION_NOT_FOUND", "Receipt transaction was not found.", 404)

    account = session.execute(
        select(CustomerAccount).where(CustomerAccount.id == tx.account_id)
    ).scalar_one()
    customer = session.execute(select(Customer).where(Customer.id == customer_id)).scalar_one()
    profile = session.execute(
        select(CustomerProfile).where(CustomerProfile.customer_id == customer_id)
    ).scalar_one()
    card = (
        session.execute(select(Card).where(Card.id == tx.card_id)).scalar_one_or_none()
        if tx.card_id
        else None
    )
    denoms = (
        session.execute(
            select(TransactionDenomination)
            .where(TransactionDenomination.transaction_id == tx.id)
            .order_by(TransactionDenomination.denomination_paise.desc())
        )
        .scalars()
        .all()
    )

    full_name = " ".join(
        p for p in [profile.first_name, profile.middle_name or "", profile.last_name] if p.strip()
    )
    masked_own_account = _mask_account_number(account.account_number)
    masked_cp_account = (
        _mask_account_number(tx.counterparty_account_number)
        if tx.counterparty_account_number
        else None
    )
    clean_description = (tx.description or "").strip()
    if tx.tx_type == "transfer_sent":
        direction_clarity = "DEBIT (Amount Debited from Sender Account)"
    elif tx.tx_type == "transfer_received":
        direction_clarity = "CREDIT (Amount Credited to Beneficiary Account)"
    elif tx.direction == "credit":
        direction_clarity = "CREDIT (Amount Credited to Account)"
    else:
        direction_clarity = "DEBIT (Amount Debited from Account)"

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4

    def _draw_footer() -> None:
        c.setFont("Helvetica-Oblique", 8.5)
        c.setFillColor(colors.HexColor("#64748B"))
        c.drawString(
            22 * mm,
            18 * mm,
            "Note: Generated strictly from committed Mockstra Bank SQLite ledger. Sensitive PINs, passwords, and full account/card PANs are never included.",
        )

    # Header banner
    c.setFillColor(colors.HexColor("#172033"))
    c.setFont("Helvetica-Bold", 18)
    c.drawString(22 * mm, height - 24 * mm, "Mockstra Bank")
    c.setFont("Helvetica", 10)
    c.setFillColor(colors.HexColor("#4B5565"))
    c.drawString(22 * mm, height - 30 * mm, "Your Digital Banking Experience | Founder & Administered by Karthikeyashivaputtha")
    c.drawString(22 * mm, height - 35 * mm, "SIMULATED DIGITAL BANKING RECEIPT (NON-PRODUCTION FINANCIAL INSTRUMENT)")

    c.setStrokeColor(colors.HexColor("#C78BEF"))
    c.setLineWidth(1.5)
    c.line(22 * mm, height - 40 * mm, width - 22 * mm, height - 40 * mm)

    y = height - 52 * mm
    rows: list[tuple[str, str]] = [
        ("Transaction ID", tx.transaction_uid),
        ("Transaction Type", TX_LABELS.get(tx.tx_type, tx.tx_type)),
        ("Status", tx.status.upper()),
        ("Value Date", tx.value_date),
        ("Timestamp (UTC)", tx.created_at),
        ("Debit / Credit", direction_clarity),
    ]

    if tx.tx_type == "transfer_sent":
        rows.extend(
            [
                ("Sender", f"{full_name} ({customer.email})"),
                ("Sender Account", masked_own_account),
                ("Sender Mock IFSC", account.mock_ifsc_code),
                (
                    "Beneficiary",
                    f"{tx.counterparty_name or 'Recipient'}",
                ),
                ("Beneficiary Account", masked_cp_account or "—"),
                ("Beneficiary Mock IFSC", tx.counterparty_ifsc or "—"),
            ]
        )
    elif tx.tx_type == "transfer_received":
        rows.extend(
            [
                ("Sender", f"{tx.counterparty_name or 'Sender'}"),
                ("Sender Account", masked_cp_account or "—"),
                ("Sender Mock IFSC", tx.counterparty_ifsc or "—"),
                ("Beneficiary", f"{full_name} ({customer.email})"),
                ("Beneficiary Account", masked_own_account),
                ("Beneficiary Mock IFSC", account.mock_ifsc_code),
            ]
        )
    else:
        rows.extend(
            [
                ("Account Holder", f"{full_name} ({customer.email})"),
                ("Account Number", masked_own_account),
                ("Mock IFSC Code", account.mock_ifsc_code),
            ]
        )

    rows.extend(
        [
            ("Amount", _fmt_pdf_inr(int(tx.amount_paise))),
            ("Amount in Words", tx.amount_in_words),
            ("Balance Before", _fmt_pdf_inr(int(tx.balance_before_paise))),
            ("Closing Balance", _fmt_pdf_inr(int(tx.balance_after_paise))),
            ("Channel", tx.channel.replace("_", " ").title()),
        ]
    )

    if clean_description:
        rows.append(("Description", clean_description))
    if card is not None:
        rows.append(("Card Used (Masked)", f"{card.card_category.title()} ({card.masked_number})"))
    if tx.counterparty_account_number and tx.tx_type not in {"transfer_sent", "transfer_received"}:
        rows.append(
            (
                "Counterparty",
                f"{tx.counterparty_name or ''} | {masked_cp_account} ({tx.counterparty_ifsc or ''})",
            )
        )

    max_val_width = width - 94 * mm
    for label, val in rows:
        wrapped_lines = simpleSplit(_pdf_safe_text(val), "Helvetica", 10, max_val_width) or [""]
        needed_height = max(1, len(wrapped_lines)) * 5.0 * mm + 2.5 * mm
        if y - needed_height < 28 * mm:
            _draw_footer()
            c.showPage()
            y = height - 24 * mm

        c.setFont("Helvetica-Bold", 10)
        c.setFillColor(colors.HexColor("#374151"))
        c.drawString(22 * mm, y, f"{label}:")
        c.setFont("Helvetica", 10)
        c.setFillColor(colors.HexColor("#172033"))
        for idx, line_txt in enumerate(wrapped_lines):
            c.drawString(72 * mm, y - idx * 4.8 * mm, line_txt)
        y -= needed_height

    if denoms:
        if y < 44 * mm:
            _draw_footer()
            c.showPage()
            y = height - 24 * mm
        y -= 3 * mm
        c.setFont("Helvetica-Bold", 11)
        c.setFillColor(colors.HexColor("#172033"))
        c.drawString(22 * mm, y, "Cash Denomination Breakdown")
        y -= 6.5 * mm
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(22 * mm, y, "Note")
        c.drawString(58 * mm, y, "Count")
        c.drawString(90 * mm, y, "Line Amount")
        y -= 5.5 * mm
        c.setFont("Helvetica", 9.5)
        for d in denoms:
            if d.note_count == 0:
                continue
            if y < 28 * mm:
                _draw_footer()
                c.showPage()
                y = height - 24 * mm
                c.setFont("Helvetica", 9.5)
            c.drawString(22 * mm, y, f"INR {int(d.denomination_paise // 100)}")
            c.drawString(58 * mm, y, str(d.note_count))
            c.drawString(90 * mm, y, _fmt_pdf_inr(int(d.line_total_paise)))
            y -= 5.2 * mm

    _draw_footer()
    c.showPage()
    c.save()
    return buf.getvalue(), f"Mockstra_Receipt_{tx.transaction_uid}.pdf"
