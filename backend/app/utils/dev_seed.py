"""Development-only SQLite seeding for Mockstra Bank Knowledge Base & optional QA test accounts.

NEVER runs in production and is never invoked automatically for registered users.
"""

from __future__ import annotations

import secrets
from typing import Any

from flask import Flask
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.extensions import get_db_session
from app.models.account import CustomerAccount
from app.models.base import utc_now_iso
from app.models.customer import (
    Customer,
    CustomerAddress,
    CustomerProfile,
    CustomerRecoveryQuestion,
    CustomerSignature,
)
from app.schemas.auth_schema import RECOVERY_QUESTION_TEXTS
from app.security.hashing import (
    generate_opaque_token,
    hash_password,
    hash_recovery_answer,
)
from app.services.identifier_service import (
    allocate_account_number,
    allocate_mock_ifsc,
    generate_customer_code,
)
from app.services.notification_service import create_notification
from app.services.rag_service import ingest_knowledge_base_text
from app.utils.sqlite_tx import execute_immediate_tx

MOCKSTRA_KB_DOCUMENTS: list[tuple[str, str]] = [
    (
        "Mockstra_Bank_Policy.md",
        """# Mockstra Bank Policy Guide

Mockstra Bank — Your Digital Banking Experience (Founder & Administered by Karthikeyashivaputtha).
This platform is an educational digital banking simulation backed exclusively by SQLite.

## Identifiers
- Every customer savings account receives a unique 16-digit account number beginning with 482916375028 (e.g., 4829163750280001).
- Every account receives an 11-character uppercase Mockstra routing code beginning with MOCK0 (e.g., MOCK0000001). These are fictional identifiers for Mockstra simulation only and are not real RBI IFSC codes.

## Account Deactivation & Reactivation
- New accounts start Active with zero balance (₹0.00).
- Deactivating a bank account prevents new deposits, withdrawals, transfers, ATM use, and card applications while keeping balances intact.
- Reactivation requires Brevo Email OTP verification or all three enrolled Security Recovery Questions.
""",
    ),
    (
        "Mockstra_ATM_and_Cards_Guide.md",
        """# Mockstra ATM & Cards Reference Guide

## Eligible Card Categories
Customers with Active bank accounts can apply for Debit, Credit, Shopping, or Prepaid cards using a 4-digit PIN.

## ATM Security Rules
- ATM Cash Deposit, ATM Cash Withdrawal, and Balance Enquiry require selecting an eligible active card and verifying its 4-digit PIN.
- Three consecutive wrong ATM PIN attempts automatically block that card while leaving the customer's bank account and other cards unaffected.
- Blocked or deactivated cards can be reactivated in Cards Management using Brevo Email OTP or all three Security Recovery Questions plus a new 4-digit PIN.
- Currency cash denominations supported across Deposit, Withdrawal, ATM, and Transfer slips are ₹2000, ₹500, ₹200, ₹100, ₹50, ₹20, ₹10, ₹5, and ₹1.
""",
    ),
]


def seed_knowledge_base(session: Session) -> list[str]:
    """Idempotently ingest the 5-Level Blueprint and policy guides into SQLite FTS5."""
    from app.services.knowledge_base_service import sync_blueprint_knowledge_base

    summary = sync_blueprint_knowledge_base(session, policy_docs=MOCKSTRA_KB_DOCUMENTS)
    return list(summary["titles"])


def seed_dev_customers(
    session: Session,
    *,
    dev_password: str,
) -> list[dict[str, Any]]:
    """Create two isolated QA operator accounts strictly in dev mode when customer table is empty."""
    existing_count = session.execute(select(func.count(Customer.id))).scalar_one()
    if int(existing_count or 0) > 0:
        return []

    pw_hash = hash_password(dev_password)
    recovery_hashes = {
        1: hash_recovery_answer("Mockstra Academy"),
        2: hash_recovery_answer("Ada Lovelace"),
        3: hash_recovery_answer("Grace Hopper"),
    }

    specs = [
        {
            "email": "qa.operator1@mockstra.local",
            "first": "QA",
            "last": "CustomerOne",
            "gender": "Prefer not to say / Not specified",
            "dob": "1997-04-12",
            "city": "Bengaluru",
            "district": "Bengaluru Urban",
            "state": "Karnataka",
        },
        {
            "email": "qa.operator2@mockstra.local",
            "first": "QA",
            "last": "CustomerTwo",
            "gender": "Male",
            "dob": "1995-11-20",
            "city": "Hyderabad",
            "district": "Hyderabad",
            "state": "Telangana",
        },
    ]

    def _seed_tx(tx_sess: Session) -> list[dict[str, Any]]:
        created_rows: list[dict[str, Any]] = []
        now_iso = utc_now_iso()
        for idx, spec in enumerate(specs, start=1):
            acct_num = allocate_account_number(tx_sess)
            mock_ifsc = allocate_mock_ifsc(tx_sess)
            cust = Customer(
                customer_code=f"TMP-SEED-{idx}-{generate_opaque_token(4)}",
                email=spec["email"],
                password_hash=pw_hash,
                role="customer",
                is_active=1,
                email_verified=1,
                email_verified_at=now_iso,
            )
            tx_sess.add(cust)
            tx_sess.flush()
            cust.customer_code = generate_customer_code(cust.id)

            tx_sess.add(
                CustomerProfile(
                    customer_id=cust.id,
                    first_name=spec["first"],
                    middle_name="",
                    last_name=spec["last"],
                    gender=spec["gender"],
                    date_of_birth=spec["dob"],
                    mobile_number=None,
                )
            )
            for addr_type in ("current", "permanent"):
                tx_sess.add(
                    CustomerAddress(
                        customer_id=cust.id,
                        address_type=addr_type,
                        house_number=f"{100 + idx}A",
                        street_area="Developer Test Avenue",
                        city=spec["city"],
                        district=spec["district"],
                        state=spec["state"],
                        same_as_current=1 if addr_type == "permanent" else 0,
                    )
                )
            tx_sess.add(
                CustomerSignature(
                    customer_id=cust.id,
                    signature_type="type",
                    typed_text=f"{spec['first']} {spec['last']}",
                    font_family="Dancing Script",
                )
            )
            for qnum in (1, 2, 3):
                tx_sess.add(
                    CustomerRecoveryQuestion(
                        customer_id=cust.id,
                        question_number=qnum,
                        question_text=RECOVERY_QUESTION_TEXTS[qnum],
                        answer_hash=recovery_hashes[qnum],
                    )
                )
            tx_sess.add(
                CustomerAccount(
                    customer_id=cust.id,
                    account_number=acct_num,
                    mock_ifsc_code=mock_ifsc,
                    account_type="savings",
                    currency="INR",
                    balance_paise=0,
                    status="active",
                )
            )
            create_notification(
                tx_sess,
                customer_id=cust.id,
                event_type="account_status_changed",
                title="Dev QA Account Ready",
                message=f"Simulated account {acct_num} ({mock_ifsc}) created via dev seed with ₹0.00 balance.",
                related_entity_type="account",
                related_entity_id=acct_num,
            )
            created_rows.append(
                {
                    "email": spec["email"],
                    "accountNumber": acct_num,
                    "mockIfscCode": mock_ifsc,
                }
            )
        return created_rows

    return execute_immediate_tx(session, _seed_tx)


def run_dev_seed(
    app: Flask,
    *,
    include_customers: bool = False,
    dev_password: str | None = None,
    force_cli: bool = False,
) -> dict[str, Any]:
    """Run guarded dev-only seeding inside Flask app context."""
    env = str(app.config.get("FLASK_ENV", "development")).lower()
    if env == "production":
        raise RuntimeError("Refusing to run dev seed when FLASK_ENV=production.")
    if include_customers and not (app.config.get("ALLOW_DEV_SEED") or force_cli):
        raise RuntimeError("Set ALLOW_DEV_SEED=true or pass --seed-dev to seed QA accounts.")

    with app.app_context():
        db = get_db_session()
        kb_titles = seed_knowledge_base(db)
        seeded_customers: list[dict[str, Any]] = []
        ephemeral_pw: str | None = None
        if include_customers:
            pw = dev_password or f"MockDev!{secrets.token_hex(6)}"
            ephemeral_pw = pw if not dev_password else None
            seeded_customers = seed_dev_customers(db, dev_password=pw)
        return {
            "kbDocuments": kb_titles,
            "customers": seeded_customers,
            "generatedPassword": ephemeral_pw,
        }
