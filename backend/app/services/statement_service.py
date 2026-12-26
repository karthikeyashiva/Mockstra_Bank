"""Authoritative date-range Account Statement generator (PDF via ReportLab & CSV with injection escaping)."""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timezone
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.account import CustomerAccount
from app.models.customer import Customer, CustomerProfile
from app.models.transaction import Transaction
from app.security.file_validation import sanitize_filename
from app.utils.errors import ApiError
from app.utils.indian_words import format_inr_paise

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

ALLOWED_STATEMENT_FORMATS = {"pdf", "csv"}

ALLOWED_TX_TYPES = {
    "deposit",
    "withdrawal",
    "atm_deposit",
    "atm_withdrawal",
    "transfer_sent",
    "transfer_received",
    "adjustment",
    "reversal",
}

TX_TYPE_LABELS = {
    "deposit": "Cash Deposit",
    "withdrawal": "Cash Withdrawal",
    "atm_deposit": "ATM Deposit",
    "atm_withdrawal": "ATM Withdrawal",
    "transfer_sent": "Transfer Sent",
    "transfer_received": "Transfer Received",
    "adjustment": "Account Adjustment",
    "reversal": "Transaction Reversal",
}


def _sanitize_csv_cell(val: Any) -> Any:
    """Prevent spreadsheet formula injection while preserving numeric/boolean types cleanly."""
    if not isinstance(val, str):
        return val
    if val and val[0] in {"=", "+", "-", "@", "\t", "\r", "\n"}:
        return "'" + val
    stripped = val.lstrip()
    if stripped and stripped[0] in {"=", "+", "-", "@"}:
        return "'" + val
    return val


def _fmt_pdf_inr(paise: int) -> str:
    """Format integer paise using Indian digit grouping with ASCII-safe 'INR' prefix for ReportLab Type1."""
    return format_inr_paise(int(paise)).replace("₹", "INR ")


def _fmt_plain_inr(paise: int) -> str:
    rupees, rem = divmod(abs(int(paise)), 100)
    sign = "-" if paise < 0 else ""
    return f"{sign}{rupees}.{rem:02d}"


def _mask_account_number(account_number: str) -> str:
    last4 = account_number[-4:] if len(account_number) >= 4 else account_number
    return f"XXXX XXXX XXXX {last4}"


def _validate_iso_date(raw_value: str | None, field_name: str) -> str | None:
    if raw_value is None:
        return None
    cleaned = raw_value.strip()
    if not cleaned:
        return None
    if not _ISO_DATE_RE.match(cleaned):
        raise ApiError(
            "INVALID_DATE_RANGE",
            f"{field_name} must use YYYY-MM-DD format.",
            400,
        )
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ApiError(
            "INVALID_DATE_RANGE",
            f"{field_name} is not a valid calendar date.",
            400,
        ) from exc
    return parsed.isoformat()


def validate_statement_params(
    export_format: str | None,
    date_from: str | None,
    date_to: str | None,
    tx_type: str | None,
) -> tuple[str, str | None, str | None, str | None]:
    """Validate and normalize statement export parameters."""
    fmt = (export_format or "pdf").strip().lower()
    if fmt not in ALLOWED_STATEMENT_FORMATS:
        raise ApiError(
            "INVALID_STATEMENT_FORMAT",
            "Statement format must be 'pdf' or 'csv'.",
            400,
        )

    clean_from = _validate_iso_date(date_from, "dateFrom")
    clean_to = _validate_iso_date(date_to, "dateTo")
    if clean_from and clean_to and clean_from > clean_to:
        raise ApiError(
            "INVALID_DATE_RANGE",
            "Start date (dateFrom) must not be after end date (dateTo).",
            400,
        )

    clean_type = (tx_type or "").strip().lower() or None
    if clean_type == "all":
        clean_type = None
    if clean_type is not None and clean_type not in ALLOWED_TX_TYPES:
        raise ApiError(
            "INVALID_TX_TYPE",
            "Unsupported transaction type filter for statement export.",
            400,
        )

    return fmt, clean_from, clean_to, clean_type


def _collect_statement_context(
    session: Session,
    customer_id: int,
    *,
    date_from: str | None,
    date_to: str | None,
    tx_type: str | None,
) -> dict[str, Any]:
    """Query authoritative customer, account, opening/closing balance, and filtered ledger rows."""
    customer = session.execute(
        select(Customer).where(Customer.id == customer_id)
    ).scalar_one_or_none()
    if customer is None:
        raise ApiError("CUSTOMER_NOT_FOUND", "Customer record was not found.", 404)

    profile = session.execute(
        select(CustomerProfile).where(CustomerProfile.customer_id == customer_id)
    ).scalar_one_or_none()
    if profile is None:
        raise ApiError("PROFILE_NOT_FOUND", "Customer profile was not found.", 404)

    account = session.execute(
        select(CustomerAccount).where(CustomerAccount.customer_id == customer_id)
    ).scalar_one_or_none()
    if account is None:
        raise ApiError("ACCOUNT_NOT_FOUND", "Primary savings account was not found.", 404)

    if date_from:
        prior_tx = session.execute(
            select(Transaction)
            .where(
                Transaction.customer_id == customer_id,
                Transaction.account_id == account.id,
                Transaction.status == "completed",
                Transaction.value_date < date_from,
            )
            .order_by(
                Transaction.value_date.desc(),
                Transaction.created_at.desc(),
                Transaction.id.desc(),
            )
            .limit(1)
        ).scalar_one_or_none()
        opening_balance_paise = int(prior_tx.balance_after_paise) if prior_tx is not None else 0
    else:
        opening_balance_paise = 0

    if date_to:
        end_tx = session.execute(
            select(Transaction)
            .where(
                Transaction.customer_id == customer_id,
                Transaction.account_id == account.id,
                Transaction.status == "completed",
                Transaction.value_date <= date_to,
            )
            .order_by(
                Transaction.value_date.desc(),
                Transaction.created_at.desc(),
                Transaction.id.desc(),
            )
            .limit(1)
        ).scalar_one_or_none()
        closing_balance_paise = (
            int(end_tx.balance_after_paise) if end_tx is not None else opening_balance_paise
        )
    else:
        closing_balance_paise = int(account.balance_paise)

    where_clauses = [
        Transaction.customer_id == customer_id,
        Transaction.account_id == account.id,
    ]
    if date_from:
        where_clauses.append(Transaction.value_date >= date_from)
    if date_to:
        where_clauses.append(Transaction.value_date <= date_to)
    if tx_type:
        where_clauses.append(Transaction.tx_type == tx_type)

    rows = (
        session.execute(
            select(Transaction)
            .where(*where_clauses)
            .order_by(
                Transaction.value_date.asc(),
                Transaction.created_at.asc(),
                Transaction.id.asc(),
            )
        )
        .scalars()
        .all()
    )

    total_credits_paise = 0
    total_debits_paise = 0
    credit_count = 0
    debit_count = 0
    for row in rows:
        if row.status != "completed":
            continue
        amt = int(row.amount_paise)
        if row.direction == "credit":
            total_credits_paise += amt
            credit_count += 1
        else:
            total_debits_paise += amt
            debit_count += 1

    full_name = " ".join(
        p for p in [profile.first_name, profile.middle_name or "", profile.last_name] if p.strip()
    )

    return {
        "customer": customer,
        "profile": profile,
        "account": account,
        "fullName": full_name,
        "maskedAccount": _mask_account_number(account.account_number),
        "dateFrom": date_from,
        "dateTo": date_to,
        "txType": tx_type,
        "openingBalancePaise": opening_balance_paise,
        "closingBalancePaise": closing_balance_paise,
        "totalCreditsPaise": total_credits_paise,
        "totalDebitsPaise": total_debits_paise,
        "creditCount": credit_count,
        "debitCount": debit_count,
        "rows": list(rows),
        "generatedAtUtc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
    }


def _render_statement_pdf(ctx: dict[str, Any]) -> bytes:
    """Build a paginated, ReportLab-rendered Account Statement PDF."""
    customer: Customer = ctx["customer"]
    account: CustomerAccount = ctx["account"]
    rows: list[Transaction] = ctx["rows"]

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=24 * mm,
        bottomMargin=20 * mm,
        title="Mockstra Bank Account Statement",
        author="Mockstra Bank",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "MockstraTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=17,
        leading=21,
        textColor=colors.HexColor("#172033"),
        spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "MockstraSubtitle",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#4B5565"),
    )
    section_style = ParagraphStyle(
        "MockstraSection",
        parent=styles["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=10.5,
        leading=13,
        textColor=colors.HexColor("#172033"),
        spaceBefore=4,
        spaceAfter=4,
    )
    cell_style = ParagraphStyle(
        "MockstraCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=7.5,
        leading=9.5,
        textColor=colors.HexColor("#172033"),
    )
    cell_bold = ParagraphStyle(
        "MockstraCellBold",
        parent=cell_style,
        fontName="Helvetica-Bold",
    )
    cell_right = ParagraphStyle(
        "MockstraCellRight",
        parent=cell_style,
        alignment=2,
    )
    uid_style = ParagraphStyle(
        "MockstraUidCell",
        parent=cell_style,
        fontSize=7.0,
        leading=9.0,
    )

    def _draw_chrome(canvas_obj, _doc_obj) -> None:
        canvas_obj.saveState()
        width, height = A4
        # Top accent line
        canvas_obj.setStrokeColor(colors.HexColor("#C78BEF"))
        canvas_obj.setLineWidth(1.5)
        canvas_obj.line(12 * mm, height - 16 * mm, width - 12 * mm, height - 16 * mm)
        canvas_obj.setFont("Helvetica-Bold", 8.5)
        canvas_obj.setFillColor(colors.HexColor("#172033"))
        canvas_obj.drawString(12 * mm, height - 13.5 * mm, "Mockstra Bank — Official Simulated Account Statement")
        canvas_obj.setFont("Helvetica", 8)
        canvas_obj.setFillColor(colors.HexColor("#64748B"))
        canvas_obj.drawRightString(width - 12 * mm, height - 13.5 * mm, f"Acct: {ctx['maskedAccount']}")

        # Bottom disclaimer & page number
        canvas_obj.setStrokeColor(colors.HexColor("#E2E8F0"))
        canvas_obj.setLineWidth(0.75)
        canvas_obj.line(12 * mm, 14.5 * mm, width - 12 * mm, 14.5 * mm)
        canvas_obj.setFont("Helvetica-Oblique", 7.5)
        canvas_obj.setFillColor(colors.HexColor("#64748B"))
        canvas_obj.drawString(
            12 * mm,
            10 * mm,
            "SIMULATED BANKING STATEMENT (NON-PRODUCTION). Derived strictly from Mockstra SQLite ledger; PINs, passwords, and full card PANs are never included.",
        )
        canvas_obj.drawRightString(width - 12 * mm, 10 * mm, f"Page {canvas_obj.getPageNumber()}")
        canvas_obj.restoreState()

    date_from_label = ctx["dateFrom"] or "Account Inception"
    date_to_label = ctx["dateTo"] or "Present"
    period_label = f"{date_from_label} to {date_to_label}"
    tx_filter_label = (
        TX_TYPE_LABELS.get(ctx["txType"], ctx["txType"]) if ctx["txType"] else "All Transaction Types"
    )
    net_flow_paise = ctx["totalCreditsPaise"] - ctx["totalDebitsPaise"]

    story: list[Any] = [
        Paragraph("Mockstra Bank — Account Statement", title_style),
        Paragraph(
            "Your Digital Banking Experience | Founder &amp; Administered by Karthikeyashivaputtha",
            subtitle_style,
        ),
        Paragraph(
            "SIMULATED DIGITAL BANKING STATEMENT (NON-PRODUCTION FINANCIAL INSTRUMENT)",
            subtitle_style,
        ),
        Spacer(1, 5 * mm),
    ]

    meta_data = [
        [
            Paragraph("<b>Account Holder</b>", cell_style),
            Paragraph(xml_escape(f"{ctx['fullName']} ({customer.email})"), cell_style),
            Paragraph("<b>Customer ID</b>", cell_style),
            Paragraph(xml_escape(customer.customer_code), cell_style),
        ],
        [
            Paragraph("<b>Account Number</b>", cell_style),
            Paragraph(xml_escape(f"{account.account_number} ({ctx['maskedAccount']})"), cell_style),
            Paragraph("<b>Mock IFSC Code</b>", cell_style),
            Paragraph(xml_escape(account.mock_ifsc_code), cell_style),
        ],
        [
            Paragraph("<b>Account Type / Status</b>", cell_style),
            Paragraph(xml_escape(f"{account.account_type.title()} / {account.status.title()}"), cell_style),
            Paragraph("<b>Statement Period</b>", cell_style),
            Paragraph(xml_escape(period_label), cell_style),
        ],
        [
            Paragraph("<b>Filter Applied</b>", cell_style),
            Paragraph(xml_escape(tx_filter_label), cell_style),
            Paragraph("<b>Generated (UTC)</b>", cell_style),
            Paragraph(xml_escape(ctx["generatedAtUtc"]), cell_style),
        ],
    ]
    meta_table = Table(meta_data, colWidths=[33 * mm, 71 * mm, 30 * mm, 52 * mm])
    meta_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#CBD5E1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(meta_table)
    story.append(Spacer(1, 4 * mm))

    story.append(Paragraph("Statement Summary", section_style))
    summary_data = [
        [
            Paragraph("<b>Opening Balance</b>", cell_bold),
            Paragraph(
                f"<b>Total Credits ({ctx['creditCount']})</b>",
                cell_bold,
            ),
            Paragraph(
                f"<b>Total Debits ({ctx['debitCount']})</b>",
                cell_bold,
            ),
            Paragraph("<b>Net Flow</b>", cell_bold),
            Paragraph("<b>Closing Balance</b>", cell_bold),
        ],
        [
            Paragraph(xml_escape(_fmt_pdf_inr(ctx["openingBalancePaise"])), cell_bold),
            Paragraph(xml_escape(_fmt_pdf_inr(ctx["totalCreditsPaise"])), cell_bold),
            Paragraph(xml_escape(_fmt_pdf_inr(ctx["totalDebitsPaise"])), cell_bold),
            Paragraph(xml_escape(_fmt_pdf_inr(net_flow_paise)), cell_bold),
            Paragraph(xml_escape(_fmt_pdf_inr(ctx["closingBalancePaise"])), cell_bold),
        ],
    ]
    summary_table = Table(summary_data, colWidths=[37.2 * mm, 37.2 * mm, 37.2 * mm, 37.2 * mm, 37.2 * mm])
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1E8FB")),
                ("BACKGROUND", (0, 1), (-1, 1), colors.white),
                ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#C78BEF")),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(summary_table)
    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph(f"Ledger Transactions ({len(rows)})", section_style))

    header_style = ParagraphStyle(
        "MockstraTableHeader",
        parent=cell_bold,
        textColor=colors.white,
    )
    header_right = ParagraphStyle(
        "MockstraTableHeaderRight",
        parent=header_style,
        alignment=2,
    )

    tx_table_rows: list[list[Any]] = [
        [
            Paragraph("Date", header_style),
            Paragraph("Reference ID", header_style),
            Paragraph("Type", header_style),
            Paragraph("Description / Counterparty", header_style),
            Paragraph("Debit", header_right),
            Paragraph("Credit", header_right),
            Paragraph("Balance", header_right),
        ]
    ]

    if not rows:
        tx_table_rows.append(
            [
                Paragraph("—", cell_style),
                Paragraph("—", cell_style),
                Paragraph("—", cell_style),
                Paragraph("No transactions recorded in the selected date range or filter.", cell_style),
                Paragraph("—", cell_right),
                Paragraph("—", cell_right),
                Paragraph(xml_escape(_fmt_pdf_inr(ctx["closingBalancePaise"])), cell_right),
            ]
        )
    else:
        for row in rows:
            type_label = TX_TYPE_LABELS.get(row.tx_type, row.tx_type)
            detail_parts = [row.description or type_label]
            if row.counterparty_name:
                cp_acct = f" ({row.counterparty_account_number})" if row.counterparty_account_number else ""
                detail_parts.append(f"Counterparty: {row.counterparty_name}{cp_acct}")
            if row.status != "completed":
                detail_parts.append(f"Status: {row.status.upper()}")
            detail_text = xml_escape(" | ".join(detail_parts))

            debit_str = _fmt_pdf_inr(int(row.amount_paise)) if row.direction == "debit" else ""
            credit_str = _fmt_pdf_inr(int(row.amount_paise)) if row.direction == "credit" else ""
            bal_str = _fmt_pdf_inr(int(row.balance_after_paise))

            tx_table_rows.append(
                [
                    Paragraph(xml_escape(row.value_date), cell_style),
                    Paragraph(xml_escape(row.transaction_uid), uid_style),
                    Paragraph(xml_escape(type_label), cell_style),
                    Paragraph(detail_text, cell_style),
                    Paragraph(xml_escape(debit_str), cell_right),
                    Paragraph(xml_escape(credit_str), cell_right),
                    Paragraph(xml_escape(bal_str), cell_right),
                ]
            )

    tx_table = Table(
        tx_table_rows,
        colWidths=[19 * mm, 35 * mm, 22 * mm, 44 * mm, 22 * mm, 22 * mm, 22 * mm],
        repeatRows=1,
    )
    tx_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#172033")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#CBD5E1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#E2E8F0")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(tx_table)

    doc.build(story, onFirstPage=_draw_chrome, onLaterPages=_draw_chrome)
    return buf.getvalue()


def _render_statement_csv(ctx: dict[str, Any]) -> bytes:
    """Build a formula-injection-safe CSV export strictly for the authenticated customer."""
    account: CustomerAccount = ctx["account"]
    rows: list[Transaction] = ctx["rows"]
    fieldnames = [
        "transaction_uid",
        "value_date",
        "created_at",
        "tx_type",
        "direction",
        "amount_paise",
        "amount_inr",
        "balance_before_paise",
        "balance_before_inr",
        "balance_after_paise",
        "balance_after_inr",
        "channel",
        "status",
        "counterparty_name",
        "counterparty_account_number",
        "counterparty_ifsc",
        "description",
        "account_number",
        "account_masked",
        "mock_ifsc_code",
    ]

    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        record = {
            "transaction_uid": row.transaction_uid,
            "value_date": row.value_date,
            "created_at": row.created_at,
            "tx_type": row.tx_type,
            "direction": row.direction,
            "amount_paise": int(row.amount_paise),
            "amount_inr": _fmt_plain_inr(int(row.amount_paise)),
            "balance_before_paise": int(row.balance_before_paise),
            "balance_before_inr": _fmt_plain_inr(int(row.balance_before_paise)),
            "balance_after_paise": int(row.balance_after_paise),
            "balance_after_inr": _fmt_plain_inr(int(row.balance_after_paise)),
            "channel": row.channel,
            "status": row.status,
            "counterparty_name": row.counterparty_name or "",
            "counterparty_account_number": row.counterparty_account_number or "",
            "counterparty_ifsc": row.counterparty_ifsc or "",
            "description": row.description or "",
            "account_number": account.account_number,
            "account_masked": ctx["maskedAccount"],
            "mock_ifsc_code": account.mock_ifsc_code,
        }
        writer.writerow({k: _sanitize_csv_cell(record[k]) for k in fieldnames})

    return output.getvalue().encode("utf-8")


def build_account_statement(
    session: Session,
    customer_id: int,
    *,
    export_format: str | None = "pdf",
    date_from: str | None = None,
    date_to: str | None = None,
    tx_type: str | None = None,
) -> tuple[bytes, str, str]:
    """Generate customer-scoped Account Statement bytes, MIME type, and safe filename."""
    fmt, clean_from, clean_to, clean_type = validate_statement_params(
        export_format, date_from, date_to, tx_type
    )
    ctx = _collect_statement_context(
        session,
        customer_id,
        date_from=clean_from,
        date_to=clean_to,
        tx_type=clean_type,
    )

    last4 = ctx["account"].account_number[-4:]
    from_slug = clean_from or "all"
    to_slug = clean_to or "latest"
    raw_filename = f"Mockstra_Statement_{last4}_{from_slug}_to_{to_slug}.{fmt}"
    safe_filename = sanitize_filename(raw_filename, f"Mockstra_Statement.{fmt}").replace('"', "")

    if fmt == "csv":
        return _render_statement_csv(ctx), "text/csv", safe_filename
    return _render_statement_pdf(ctx), "application/pdf", safe_filename
