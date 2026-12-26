"""Focused stabilization regression tests covering the 6 verified blockers."""

from __future__ import annotations

import importlib
import pathlib

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.models import Base, Customer, CustomerAccount, CustomerDocument, Notification
from app.routes.email_routes import email_bp
from app.schemas.ai_schema import AiChatPayload
from app.schemas.auth_schema import AddressPayload, RecoveryAnswerPayload, RegisterCustomerPayload
from app.schemas.banking_schema import (
    AccountStatusPayload,
    ApplyCardPayload,
    AtmTransactionPayload,
    AtmVerifyPinPayload,
    DepositPayload,
    MoneyTransferPayload,
    VerifyRecipientPayload,
)
from app.services import (
    analytics_service,
    atm_service,
    auth_service,
    card_service,
    customer_service,
    llm_service,
    notification_service,
    otp_service,
    rag_service,
    transaction_service,
)
from app.utils.errors import ApiError
from tests.conftest import make_test_png_bytes


def _create_verified_customer(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    *,
    email: str,
    first_name: str,
    last_name: str,
    gender: str = "Prefer not to say / Not specified",
) -> dict:
    """Register a full verified customer via SQLite using mocked Brevo SMTP."""
    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)

    captured_otp: dict[str, str] = {}
    orig_gen = otp_service.generate_secure_otp

    def _spy_gen(length: int = 6) -> str:
        val = orig_gen(length)
        captured_otp["code"] = val
        return val

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy_gen)
    session.get_bind()  # keep bound check clear

    # Temporarily configure non-placeholder SMTP config strings so send_email_otp issues OTP cleanly
    reg_sess, reg_token = auth_service.create_or_get_registration_session(session)
    assert reg_sess.id > 0

    with pytest.MonkeyPatch.context():
        otp_service.send_email_otp(
            session,
            email=email,
            purpose="registration",
            registration_session_token=reg_token,
        )
        otp_service.verify_email_otp(
            session,
            email=email,
            otp=captured_otp["code"],
            purpose="registration",
            registration_session_token=reg_token,
        )

    addr = AddressPayload(
        houseNumber="42B",
        streetArea="Mockstra Residency",
        city="Bengaluru",
        district="Bengaluru Urban",
        state="Karnataka",
    )
    payload = RegisterCustomerPayload(
        registrationSessionToken=reg_token,
        firstName=first_name,
        middleName="",
        lastName=last_name,
        gender=gender,
        dateOfBirth="1998-05-14",
        mobileNumber="+919876543210",
        email=email,
        currentAddress=addr,
        sameAsCurrentAddress=True,
        permanentAddress=None,
        signatureType="type",
        signatureTypedText=f"{first_name} {last_name}",
        password="StrongPassword!123",
        confirmPassword="StrongPassword!123",
        recoveryAnswers=[
            RecoveryAnswerPayload(questionNumber=1, answer="National Public School"),
            RecoveryAnswerPayload(questionNumber=2, answer="Captain Marvel"),
            RecoveryAnswerPayload(questionNumber=3, answer="Rohan"),
        ],
    )
    auth_data, _raw_sess = auth_service.complete_customer_registration(session, payload)
    return auth_data


def test_python314_orm_imports_and_ddl_parity(db_session: Session) -> None:
    """Fix 1: All backend packages and 26 ORM models import and map cleanly against schema.sql."""
    backend_app = pathlib.Path(__file__).resolve().parent.parent / "app"
    py_files = sorted(backend_app.glob("**/*.py"))
    assert len(py_files) >= 46
    for f in py_files:
        rel = f.relative_to(backend_app.parent).with_suffix("")
        parts = list(rel.parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        importlib.import_module(".".join(parts))

    engine = db_session.get_bind()
    insp = inspect(engine)
    assert len(Base.metadata.tables) == 27

    for table_name, table_obj in Base.metadata.tables.items():
        ddl_cols = {c["name"]: c["nullable"] for c in insp.get_columns(table_name)}
        for col in table_obj.columns:
            assert col.name in ddl_cols
            if not col.primary_key:
                assert bool(col.nullable) == bool(ddl_cols[col.name])


def test_money_transfer_notifications_and_masked_recipient(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fixes 2 & 5: Valid transfer_sent/transfer_received notifications and masked recipient verification."""
    sender = _create_verified_customer(
        db_session,
        monkeypatch,
        email="alice.sender@example.com",
        first_name="Alice",
        last_name="Verma",
        gender="Female",
    )
    recipient = _create_verified_customer(
        db_session,
        monkeypatch,
        email="bobjohnson@example.com",
        first_name="Bob",
        last_name="Johnson",
        gender="Male",
    )
    assert sender["accountNumber"] == "4829163750280001"
    assert sender["mockIfscCode"] == "MOCK0000001"
    assert recipient["accountNumber"] == "4829163750280002"
    assert recipient["mockIfscCode"] == "MOCK0000002"

    # Deposit ₹5,000 into sender
    dep_res = transaction_service.execute_cash_deposit(
        db_session,
        sender["customerId"],
        DepositPayload(
            valueDate="2026-12-23",
            entryMode="auto",
            targetAccountNumber=sender["accountNumber"],
            targetIfscCode=sender["mockIfscCode"],
            denominations={"2000": 2, "500": 2},
        ),
        idempotency_key="dep-1",
    )
    assert dep_res["txType"] == "deposit"
    assert dep_res["amountPaise"] == 500_000
    assert dep_res["balanceAfterPaise"] == 500_000

    # Fix 5: verify_transfer_recipient masks account/email, omits gender/photo & returns active accountStatus
    verified_rec = transaction_service.verify_transfer_recipient(
        db_session,
        sender["customerId"],
        VerifyRecipientPayload(
            accountNumber=recipient["accountNumber"],
            mockIfscCode=recipient["mockIfscCode"],
        ),
    )
    assert set(verified_rec.keys()) == {
        "maskedAccountNumber",
        "accountLast4",
        "mockIfscCode",
        "recipientName",
        "recipientEmailMasked",
        "accountStatus",
        "verified",
    }
    assert verified_rec["maskedAccountNumber"].endswith(recipient["accountNumber"][-4:])
    assert verified_rec["accountLast4"] == recipient["accountNumber"][-4:]
    assert recipient["accountNumber"] not in verified_rec["maskedAccountNumber"]
    assert "recipientGender" not in verified_rec
    assert "accountNumber" not in verified_rec
    assert "recipientMobileMasked" not in verified_rec
    assert "recipientPhotoUrl" not in verified_rec
    assert verified_rec["accountStatus"] == "active"
    assert verified_rec["verified"] is True
    assert "recipientEmail" not in verified_rec
    assert verified_rec["recipientEmailMasked"] != "bobjohnson@example.com"
    assert verified_rec["recipientEmailMasked"].endswith("@example.com")
    assert "*" in verified_rec["recipientEmailMasked"]

    # Edge check on short email local parts
    assert transaction_service.mask_email("a@x.com") == "*@x.com"
    assert transaction_service.mask_email("ab@x.com") == "a*@x.com"

    # Fix 2: execute_money_transfer emits 'transfer_sent' and 'transfer_received' cleanly
    transfer_tx = transaction_service.execute_money_transfer(
        db_session,
        sender["customerId"],
        MoneyTransferPayload(
            valueDate="2026-12-23",
            recipientAccountNumber=recipient["accountNumber"],
            recipientIfscCode=recipient["mockIfscCode"],
            amountPaise=150_000,
            description="Rent Split",
        ),
        idempotency_key="trf-1",
    )
    assert transfer_tx["txType"] == "transfer_sent"
    assert transfer_tx["amountPaise"] == 150_000
    assert transfer_tx["balanceAfterPaise"] == 350_000

    s_notif = db_session.execute(
        select(Notification)
        .where(
            Notification.customer_id == sender["customerId"],
            Notification.event_type == "transfer_sent",
        )
    ).scalar_one()
    r_notif = db_session.execute(
        select(Notification)
        .where(
            Notification.customer_id == recipient["customerId"],
            Notification.event_type == "transfer_received",
        )
    ).scalar_one()
    assert s_notif.event_type == "transfer_sent"
    assert r_notif.event_type == "transfer_received"

    # Deactivate recipient account -> verify_transfer_recipient reports deactivated status without leak
    customer_service.change_account_status(
        db_session,
        recipient["customerId"],
        AccountStatusPayload(action="deactivate", reason="Temporary lock"),
    )
    deact_rec = transaction_service.verify_transfer_recipient(
        db_session,
        sender["customerId"],
        VerifyRecipientPayload(
            accountNumber=recipient["accountNumber"],
            mockIfscCode=recipient["mockIfscCode"],
        ),
    )
    assert deact_rec["accountStatus"] == "deactivated"
    assert deact_rec["verified"] is False

    with pytest.raises(ApiError) as exc_info:
        transaction_service.execute_money_transfer(
            db_session,
            sender["customerId"],
            MoneyTransferPayload(
                valueDate="2026-12-23",
                recipientAccountNumber=recipient["accountNumber"],
                recipientIfscCode=recipient["mockIfscCode"],
                denominations={"100": 1},
            ),
        )
    assert exc_info.value.code == "RECIPIENT_ACCOUNT_INACTIVE"


def test_document_uploaded_at_and_frontend_dto_alignment(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fixes 3 & 4: Document uploaded_at fix + exact alignment with all frontend TypeScript DTOs."""
    cust = _create_verified_customer(
        db_session,
        monkeypatch,
        email="dto.check@example.com",
        first_name="Meera",
        last_name="Nair",
    )
    cid = cust["customerId"]

    # Fix 3: Upload PNG document BLOB & list via customer_service.list_customer_documents (uploaded_at)
    png_bytes = make_test_png_bytes()
    saved_doc = customer_service.save_customer_document(
        db_session,
        cid,
        doc_category="profile_photo",
        raw_bytes=png_bytes,
        filename="avatar.png",
    )
    expected_doc_keys = {
        "id",
        "docCategory",
        "originalFilename",
        "mimeType",
        "byteSize",
        "sha256Hex",
        "isActive",
        "downloadUrl",
        "uploadedAt",
    }
    assert set(saved_doc.keys()) == expected_doc_keys
    assert saved_doc["uploadedAt"]

    listed_docs = customer_service.list_customer_documents(db_session, cid)
    assert len(listed_docs) == 1
    assert set(listed_docs[0].keys()) == expected_doc_keys
    assert listed_docs[0]["downloadUrl"] == f"/api/customer/documents/{saved_doc['id']}"

    # Check ORM relationship access on Customer after Fix 1
    orm_customer = db_session.execute(select(Customer).where(Customer.id == cid)).scalar_one()
    assert orm_customer.profile is not None
    assert orm_customer.signature is not None
    assert len(orm_customer.documents) == 1
    assert isinstance(orm_customer.documents[0], CustomerDocument)

    # Fix 4a: CustomerProfile DTO
    profile_dto = customer_service.serialize_customer_profile(db_session, cid)
    assert set(profile_dto.keys()) == {
        "customerId",
        "customerCode",
        "email",
        "emailVerified",
        "emailVerifiedAt",
        "firstName",
        "middleName",
        "lastName",
        "fullName",
        "gender",
        "dateOfBirth",
        "age",
        "mobileNumber",
        "currentAddress",
        "permanentAddress",
        "profilePhotoUrl",
        "pdfAttachment",
        "signature",
        "recoveryQuestionsConfigured",
        "createdAt",
    }
    assert profile_dto["profilePhotoUrl"] == f"/api/customer/documents/{saved_doc['id']}"
    assert set(profile_dto["currentAddress"].keys()) == {
        "id",
        "addressType",
        "houseNumber",
        "streetArea",
        "city",
        "district",
        "state",
        "sameAsCurrent",
        "updatedAt",
    }
    assert set(profile_dto["signature"].keys()) == {
        "signatureType",
        "typedText",
        "fontFamily",
        "imageUrl",
        "imageMimeType",
        "updatedAt",
    }

    # Fix 4b: BankCard & CardListSummary DTOs
    card_res = card_service.apply_for_card(
        db_session,
        cid,
        ApplyCardPayload(cardCategory="debit", pin="2468", confirmPin="2468"),
    )
    card_dto = card_res["card"]
    assert set(card_dto.keys()) == {
        "id",
        "cardUid",
        "customerId",
        "accountId",
        "cardCategory",
        "displayName",
        "cardLast4",
        "maskedNumber",
        "cardNetworkLabel",
        "expiryMonth",
        "expiryYear",
        "dailyLimitPaise",
        "status",
        "consecutivePinFailures",
        "blockedAt",
        "reactivatedAt",
        "createdAt",
    }
    cards_summary = card_service.list_customer_cards(db_session, cid)
    assert set(cards_summary.keys()) == {"activeCards", "deactivatedCards", "counts"}
    assert cards_summary["counts"] == {"activated": 1, "deactivated": 0, "blockedPin": 0, "total": 1}

    # Fix 4c: AtmVerifyPinResponse & AtmTransactionResponse DTOs
    pin_ok = atm_service.verify_atm_card_pin(
        db_session, cid, AtmVerifyPinPayload(cardId=card_dto["id"], pin="2468")
    )
    assert set(pin_ok.keys()) == {
        "verified",
        "cardId",
        "cardBlocked",
        "attemptsRemaining",
        "atmSessionToken",
        "cardholderName",
        "cardholderEmail",
        "message",
    }
    atm_dep = atm_service.execute_atm_transaction(
        db_session,
        cid,
        AtmTransactionPayload(
            cardId=card_dto["id"],
            atmSessionToken=pin_ok["atmSessionToken"],
            transactionType="deposit",
            denominations={"500": 4},
        ),
        idempotency_key="atm-dep-1",
    )
    assert set(atm_dep.keys()) == {
        "transactionType",
        "balancePaise",
        "transaction",
        "enquiryUid",
        "receiptAvailable",
        "receiptUrl",
        "message",
    }
    assert atm_dep["balancePaise"] == 200_000
    assert atm_dep["transaction"]["txType"] == "atm_deposit"

    bal_enq = atm_service.execute_atm_transaction(
        db_session,
        cid,
        AtmTransactionPayload(
            cardId=card_dto["id"],
            atmSessionToken=pin_ok["atmSessionToken"],
            transactionType="balance_enquiry",
        ),
    )
    assert set(bal_enq.keys()) == {
        "transactionType",
        "balancePaise",
        "transaction",
        "enquiryUid",
        "receiptAvailable",
        "receiptUrl",
        "message",
    }
    assert bal_enq["transaction"] is None
    assert bal_enq["enquiryUid"] is not None

    # Fix 4d: DashboardSummary DTO
    dash = customer_service.get_dashboard_summary(db_session, cid)
    assert set(dash.keys()) == {
        "profile",
        "account",
        "cardCounts",
        "kpis",
        "unreadNotifications",
        "primaryCardPreview",
        "deactivatedCardPreview",
    }
    assert set(dash["cardCounts"].keys()) == {
        "activeCards",
        "deactivatedCards",
        "deactivatedOnlyCards",
        "blockedPinCards",
        "totalCards",
    }
    assert set(dash["kpis"].keys()) == {
        "balancePaise",
        "totalDepositPaise",
        "totalWithdrawalPaise",
        "totalAtmDepositPaise",
        "totalAtmWithdrawalPaise",
        "totalMoneySentPaise",
        "totalMoneyReceivedPaise",
        "totalCardCount",
        "moneyTransactionCount",
    }
    assert dash["kpis"]["balancePaise"] == 200_000
    assert dash["kpis"]["totalAtmDepositPaise"] == 200_000

    # Fix 4e: Paginated LedgerTransaction & AnalyticsReport DTOs
    hist = transaction_service.list_transactions_history(db_session, cid)
    assert set(hist.keys()) == {"items", "total", "page", "pageSize", "totalPages"}
    assert hist["total"] == 1
    assert set(hist["items"][0].keys()) == {
        "id",
        "transactionUid",
        "accountId",
        "customerId",
        "cardId",
        "counterpartyAccountNumber",
        "counterpartyIfsc",
        "counterpartyName",
        "transferPairId",
        "reversalOfTransactionId",
        "txType",
        "direction",
        "amountPaise",
        "balanceBeforePaise",
        "balanceAfterPaise",
        "amountInWords",
        "channel",
        "entryMode",
        "valueDate",
        "description",
        "status",
        "denominations",
        "createdAt",
    }

    report = analytics_service.compute_transaction_analytics(db_session, cid, period="daily")
    assert set(report.keys()) == {
        "period",
        "startDate",
        "endDate",
        "startingBalancePaise",
        "closingBalancePaise",
        "totalCreditPaise",
        "totalDebitPaise",
        "netCashFlowPaise",
        "totalTransactionCount",
        "categories",
        "series",
        "transactions",
    }
    assert set(report["categories"][0].keys()) == {
        "category",
        "label",
        "totalPaise",
        "count",
        "direction",
    }
    assert set(report["series"][0].keys()) == {
        "bucketLabel",
        "creditPaise",
        "debitPaise",
        "netFlowPaise",
    }

    # Fix 4f: AI / RAG DTOs (unconfigured error + mocked LLM DTO contract, zero live API calls)
    ingested = rag_service.ingest_customer_document(
        db_session,
        customer_id=cid,
        conversation_id=None,
        raw_bytes=b"Mockstra Bank ATM daily limit policy details.",
        filename="policy.txt",
    )
    assert set(ingested.keys()) == {
        "documentId",
        "filename",
        "mimeType",
        "byteSize",
        "docKind",
        "ingestionStatus",
        "contentUrl",
    }
    monkeypatch.setattr(
        llm_service,
        "invoke_configured_llm",
        lambda msgs, **kwargs: (
            "Daily ATM limit depends on card configuration.",
            "mock-unit",
            "test-model",
        ),
    )
    chat_res = llm_service.process_ai_chat(
        db_session,
        cid,
        AiChatPayload(
            message="What is the ATM policy?",
            attachmentDocumentIds=[ingested["documentId"]],
            requestAudioResponse=False,
            useWebSearch=False,
        ),
    )
    assert set(chat_res.keys()) == {
        "conversationId",
        "userMessage",
        "assistantMessage",
        "providerStatus",
    }
    assert chat_res["providerStatus"] == "configured"
    assert set(chat_res["assistantMessage"].keys()) == {
        "id",
        "conversationId",
        "role",
        "contentText",
        "attachments",
        "sourceReferences",
        "audioUrl",
        "audioDurationSec",
        "modelProvider",
        "modelName",
        "createdAt",
    }
    assert chat_res["assistantMessage"]["sourceReferences"][0]["sourceType"] == "rag_document"
    assert set(chat_res["assistantMessage"]["sourceReferences"][0].keys()) == {
        "documentId",
        "filename",
        "pageNumber",
        "excerpt",
        "sourceType",
    }


def test_email_otp_routes_dto_and_no_fake_delivery(
    flask_test_app, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify email OTP route DTOs match SendOtpResponse/VerifyOtpResponse and fail cleanly when unconfigured."""
    flask_test_app.register_blueprint(email_bp)
    client = flask_test_app.test_client()

    # Unconfigured Brevo creds must explicitly fail (503) instead of faking success
    unconf_resp = client.post(
        "/api/email/send-otp",
        json={"email": "otp.dto@example.com", "purpose": "registration"},
    )
    assert unconf_resp.status_code == 503
    assert unconf_resp.get_json()["success"] is False

    monkeypatch.setattr(otp_service, "send_otp_via_brevo_smtp", lambda **kwargs: None)
    captured: dict[str, str] = {}
    orig_gen = otp_service.generate_secure_otp

    def _spy(length: int = 6) -> str:
        c = orig_gen(length)
        captured["otp"] = c
        return c

    monkeypatch.setattr(otp_service, "generate_secure_otp", _spy)

    send_resp = client.post(
        "/api/email/send-otp",
        json={"email": "otp.dto@example.com", "purpose": "registration"},
    )
    assert send_resp.status_code == 200
    send_body = send_resp.get_json()
    assert send_body["success"] is True
    assert set(send_body["data"].keys()) >= {
        "status",
        "message",
        "expiresInSeconds",
        "resendCooldownSeconds",
    }

    verify_resp = client.post(
        "/api/email/verify-otp",
        json={
            "email": "otp.dto@example.com",
            "otp": captured["otp"],
            "purpose": "registration",
        },
    )
    assert verify_resp.status_code == 200
    verify_body = verify_resp.get_json()
    assert verify_body["success"] is True
    assert set(verify_body["data"].keys()) == {"verified", "verifiedAt", "message"}
    assert verify_body["data"]["verified"] is True
    assert verify_body["data"]["message"] == "Email Verified"



def test_sqlite_backup_restore_and_pre_migration_safety(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Part 7 online SQLite backup, restore, integrity/FK checks, and additive migration safety backup."""
    import sqlite3
    import sys

    backend_dir = pathlib.Path(__file__).resolve().parent.parent
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))

    from app import create_app
    from scripts.sqlite_backup import (
        backup_sqlite_database,
        restore_sqlite_database,
        verify_sqlite_database,
    )
    from tests.conftest import register_customer_via_http

    db_file = tmp_path / "persist_primary.db"
    backup_file = tmp_path / "backups" / "persist.bak.db"

    app1 = create_app(
        {
            "TESTING": True,
            "SQLITE_DB_PATH": str(db_file),
            "SMTP_USERNAME": "u",
            "SMTP_PASSWORD": "p",
            "SMTP_SENDER_EMAIL": "noreply@example.com",
        }
    )
    reg = register_customer_via_http(
        app1, monkeypatch, email="persist.user@example.com", first_name="Persist"
    )
    acc_num = reg["auth"]["accountNumber"]

    # Create online backup + verify integrity/foreign keys
    bak_report = backup_sqlite_database(db_file, backup_file)
    assert bak_report["ok"] is True
    assert bak_report["foreignKeyViolations"] == 0

    # Verify data survives fresh app restart on the same SQLite file
    app2 = create_app({"TESTING": True, "SQLITE_DB_PATH": str(db_file)})
    verify_live = verify_sqlite_database(db_file)
    assert verify_live["ok"] is True
    assert app2.extensions["db_runtime"]["integrity"] == "ok"

    # Restore backup to another path and confirm account row preserved
    restored_path = tmp_path / "restored.db"
    res_report = restore_sqlite_database(backup_file, restored_path)
    assert res_report["ok"] is True
    conn = sqlite3.connect(str(restored_path))
    row = conn.execute(
        "SELECT account_number FROM customer_accounts WHERE account_number = ?",
        (acc_num,),
    ).fetchone()
    conn.close()
    assert row is not None and row[0] == acc_num


def test_sqlite_quarantine_dry_run_execute_and_rollback(tmp_path: pathlib.Path) -> None:
    """Verify reversible SPEC-07 quarantine preserves active/golden DBs and rolls back with SHA-256 checks."""
    import json
    import sys

    backend_dir = pathlib.Path(__file__).resolve().parent.parent
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))

    from app import create_app
    from scripts.sqlite_backup import (
        backup_sqlite_database,
        quarantine_legacy_files,
        restore_quarantined_files,
    )

    inst = tmp_path / "instance"
    backups = inst / "backups"
    inst.mkdir()
    backups.mkdir()

    db1 = inst / "mockstra_bank.db"
    db2 = inst / "mockstra_admin_security.db"
    app = create_app(
        {
            "TESTING": True,
            "SQLITE_CUSTOMER_DB_PATH": str(db1),
            "SQLITE_ADMIN_DB_PATH": str(db2),
        }
    )
    app.extensions["db_engine"].dispose()
    app.extensions["admin_db_engine"].dispose()

    backup_sqlite_database(db1, backups / "mockstra_bank.golden.db")
    backup_sqlite_database(db2, backups / "mockstra_admin_security.golden.db")
    stale_root = inst / "mockstra-browser-test.db"
    stale_root.write_bytes(b"scratch-db-bytes")
    stale_bak = backups / "mockstra_bank.pre-cutover-20261224.backup.db"
    stale_bak.write_bytes(b"legacy-bak-bytes")

    # 1. Dry run leaves every file untouched
    dry = quarantine_legacy_files(inst, execute=False)
    assert dry["ok"] is True
    assert dry["dryRun"] is True
    assert dry["keepCount"] == 4  # db1, db2, golden db1, golden db2
    assert dry["candidateCount"] == 2
    assert stale_root.exists() and stale_bak.exists()

    # 2. Execute moves ONLY candidates into _archive_pending_approval and verifies DB1 & DB2
    moved = quarantine_legacy_files(inst, execute=True)
    assert moved["ok"] is True
    assert moved["movedCount"] == 2
    assert db1.exists() and db2.exists()
    assert (backups / "mockstra_bank.golden.db").exists()
    assert not stale_root.exists() and not stale_bak.exists()
    manifest_path = pathlib.Path(moved["manifestPath"])
    assert manifest_path.exists()
    assert len(json.loads(manifest_path.read_text(encoding="utf-8"))) == 2

    # 3. Rollback restores exact files and hashes cleanly
    rb = restore_quarantined_files(manifest_path)
    assert rb["ok"] is True
    assert rb["restoredCount"] == 2
    assert stale_root.read_bytes() == b"scratch-db-bytes"
    assert stale_bak.read_bytes() == b"legacy-bak-bytes"
