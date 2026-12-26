"""Isolated tests for visible-input Owner Setup CLI (`python run.py --setup-owner`)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import text

from app import create_app
from app.extensions import get_admin_db_session, get_db_session
from app.services.owner_service import provision_owner
from scripts import setup_owner
from tests.conftest import register_customer_via_http


def test_owner_setup_cli_visible_inputs_validation_redo_autogenerate_and_no_secret_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify visible inputs, inline retries, MOWN-... auto-gen, REDO, review, and zero secret leaks."""
    assert not hasattr(setup_owner, "getpass")

    cust_db = tmp_path / "cli_cust.db"
    admin_db = tmp_path / "cli_admin.db"
    overrides = {
        "TESTING": True,
        "ALLOW_AUTO_DB_INIT": True,
        "SQLITE_CUSTOMER_DB_PATH": str(cust_db),
        "SQLITE_ADMIN_DB_PATH": str(admin_db),
        "OWNER_ENCRYPTION_KEY": "cli-test-owner-encryption-key-2026",
        "SMTP_USERNAME": "u",
        "SMTP_PASSWORD": "p",
        "SMTP_SENDER_EMAIL": "noreply@example.com",
    }
    # Pre-register matching customer in isolated DB1
    prep_app = create_app(overrides)
    register_customer_via_http(
        prep_app,
        monkeypatch,
        email="visible.owner@example.com",
        first_name="Aarav",
        last_name="Sharma",
    )
    prep_app.extensions["db_engine"].dispose()
    prep_app.extensions["admin_db_engine"].dispose()

    secret_val = "VaultLedger#2026!"
    inputs = iter(
        [
            # First pass: trigger validation errors, mismatch secret, blank Principal ID, REDO at review
            "",  # blank full name -> error
            "Aarav Sharma",
            "15-08-1997",  # wrong DOB format -> error
            "1997-08-15",
            "not-an-email",  # bad email -> error
            "wrong.owner@example.com",
            "n",  # Decline early Steps 1-3 retry to exercise Review Screen REDO path
            "short",  # short secret -> error
            secret_val,
            "MismatchBootSecret#99",  # secret mismatch -> re-prompt both
            secret_val,
            secret_val,
            "",  # Enter -> auto-generate MOWN-...
            "",  # blank Q1 -> error
            "St Xavier",
            "Spiderman",
            "Vikram",
            "REDO",  # Choose REDO on review screen
            # Second pass: clean values & SAVE
            "Aarav Sharma",
            "1997-08-15",
            "visible.owner@example.com",
            secret_val,
            secret_val,
            "",  # Enter -> auto-generate MOWN-...
            "St Xavier High",
            "Iron Man",
            "Arjun",
            "SAVE",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(inputs))

    res = setup_owner.run_interactive_owner_setup(overrides)
    captured = capsys.readouterr().out

    assert res["status"] == "pending_provisioning"
    assert res["ownerPrincipalId"].startswith("MOWN-")
    assert res["recoveryQuestionsConfigured"] is True
    assert res["customerRecordFound"] is True
    assert "Secret Match Status] MISMATCH" in captured
    assert "Secret Match Status] MATCHED" in captured
    assert f"Generated Owner Principal ID: {res['ownerPrincipalId']}" in captured
    assert "FINAL OWNER SETUP REVIEW" in captured
    # Secret must NEVER appear in stdout/logs!
    assert secret_val not in captured
    assert "MismatchBootSecret#99" not in captured

    # Verify DB2 singleton record & zero duplicate rows
    verify_app = create_app(overrides)
    with verify_app.app_context():
        adb = get_admin_db_session()
        assert adb.execute(text("SELECT count(*) FROM owner_identity")).scalar_one() == 1
        assert adb.execute(text("SELECT count(*) FROM owner_recovery_questions")).scalar_one() == 3
    verify_app.extensions["db_engine"].dispose()
    verify_app.extensions["admin_db_engine"].dispose()


def test_owner_setup_cli_cancel_and_active_duplicate_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify CANCEL leaves DB2 empty and ACTIVE singleton Owner rejects duplicate setup."""
    cust_db = tmp_path / "cli_cancel_cust.db"
    admin_db = tmp_path / "cli_cancel_admin.db"
    overrides = {
        "TESTING": True,
        "ALLOW_AUTO_DB_INIT": True,
        "SQLITE_CUSTOMER_DB_PATH": str(cust_db),
        "SQLITE_ADMIN_DB_PATH": str(admin_db),
        "OWNER_ENCRYPTION_KEY": "cli-cancel-owner-key-2026",
    }

    cancel_inputs = iter(
        [
            "Aarav Sharma",
            "1997-08-15",
            "owner@example.com",
            "CancelSecret#2026!",
            "CancelSecret#2026!",
            "MOWN-CUSTOM-01",
            "School A",
            "Hero B",
            "Friend C",
            "CANCEL",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(cancel_inputs))
    with pytest.raises(ValueError, match="cancelled"):
        setup_owner.run_interactive_owner_setup(overrides)

    app_check = create_app(overrides)
    reg = register_customer_via_http(
        app_check,
        monkeypatch,
        email="owner@example.com",
        first_name="Aarav",
        last_name="Sharma",
    )
    with app_check.app_context():
        assert get_admin_db_session().execute(text("SELECT count(*) FROM owner_identity")).scalar_one() == 0
    app_check.extensions["db_engine"].dispose()
    app_check.extensions["admin_db_engine"].dispose()

    # Save valid setup and activate via provision_owner -> rerun CLI MUST fail duplicate guard cleanly
    save_inputs = iter(
        [
            "Aarav Sharma",
            "1997-08-15",
            "owner@example.com",
            "ActiveGuard#2026!",
            "ActiveGuard#2026!",
            "",
            "St Xavier High",
            "Spider-Man",
            "Vikram",
            "SAVE",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(save_inputs))
    setup_res = setup_owner.run_interactive_owner_setup(overrides)

    app_prov = create_app(overrides)
    with app_prov.app_context():
        adb = get_admin_db_session()
        cdb = get_db_session()
        owner_row = {
            "ownerPrincipalId": setup_res["ownerPrincipalId"],
            "customerId": reg["auth"]["customerId"],
            "customerCode": reg["auth"]["customerCode"],
            "email": "owner@example.com",
        }
        provision_owner(
            cdb,
            adb,
            owner_row,
            approve_provisioning=True,
            bootstrap_secret="ActiveGuard#2026!",
        )
    app_prov.extensions["db_engine"].dispose()
    app_prov.extensions["admin_db_engine"].dispose()

    with pytest.raises(ValueError, match="already ACTIVE"):
        setup_owner.run_interactive_owner_setup(overrides)


def test_run_py_setup_owner_subprocess_isolated(tmp_path: Path) -> None:
    """Smoke-test real `python run.py --setup-owner --init-db` process against temp SQLite DBs."""
    backend_dir = Path(__file__).resolve().parent.parent
    env = os.environ.copy()
    env["FLASK_ENV"] = "development"
    env["SQLITE_CUSTOMER_DB_PATH"] = str(tmp_path / "sub_cust.db")
    env["SQLITE_ADMIN_DB_PATH"] = str(tmp_path / "sub_admin.db")
    env["OWNER_ENCRYPTION_KEY"] = "subprocess-isolated-owner-key-2026"
    secret = "CLIWorker#2026!"
    stdin_payload = "\n".join(
        [
            "Subprocess Owner",
            "1995-05-20",
            "sub.owner@example.com",
            secret,
            secret,
            "",
            "Greenwood High",
            "Superman",
            "Rohan",
            "SAVE",
        ]
    ) + "\n"

    proc = subprocess.run(
        [sys.executable, "run.py", "--init-db", "--setup-owner"],
        cwd=str(backend_dir),
        env=env,
        input=stdin_payload,
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr + "\n" + proc.stdout
    assert "[Owner Setup Confirmed]" in proc.stdout
    assert "MOWN-" in proc.stdout
    assert secret not in proc.stdout
    assert secret not in proc.stderr


def test_pending_owner_rerun_preserves_principal_id_blocks_mismatch_and_rotates_cleanly_under_fk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Reproduce Part 22 FK bug & verify fixes: preserve pending ID on Enter, enforce 3-HMAC DB1 match, and allow NEW rotation with PRAGMA foreign_keys=ON."""
    cust_db = tmp_path / "rerun_cust.db"
    admin_db = tmp_path / "rerun_admin.db"
    overrides = {
        "TESTING": True,
        "ALLOW_AUTO_DB_INIT": True,
        "SQLITE_CUSTOMER_DB_PATH": str(cust_db),
        "SQLITE_ADMIN_DB_PATH": str(admin_db),
        "OWNER_ENCRYPTION_KEY": "rerun-fk-fix-owner-key-2026",
        "SMTP_USERNAME": "u",
        "SMTP_PASSWORD": "p",
        "SMTP_SENDER_EMAIL": "noreply@example.com",
    }

    # Register DB1 customer with middle name (exact structure as live MCUST000001)
    app_reg = create_app(overrides)
    with app_reg.app_context():
        cdb = get_db_session()
        adb = get_admin_db_session()
        from app.services.owner_service import setup_owner_identity

        # Pre-seed pending DB2 row with mismatched 1-word name + 3 recovery rows + 1 admin OTP child row!
        first_setup = setup_owner_identity(
            adb,
            cdb,
            full_name="SingleWordOnly",
            dob="1997-08-15",
            email="rerun.owner@example.com",
            bootstrap_secret="InitialPending#2026",
            principal_id="MOWN-PENDING-ORIG1",
            recovery_answers=[(1, "Old School"), (2, "Old Hero"), (3, "Old Friend")],
        )
        orig_pid = first_setup["ownerPrincipalId"]
        assert orig_pid == "MOWN-PENDING-ORIG1"
        adb.execute(
            text(
                """
                INSERT INTO admin_otp_records (
                    owner_principal_id, email_hmac, email_masked, purpose, otp_hash,
                    expires_at, resend_available_at, delivery_status
                )
                VALUES (:pid, 'h', 're***@example.com', 'owner_verification', 'salt$h',
                        '2099-01-01T00:00:00Z', '2099-01-01T00:00:00Z', 'smtp_accepted')
                """
            ),
            {"pid": orig_pid},
        )
        adb.commit()
    app_reg.extensions["db_engine"].dispose()
    app_reg.extensions["admin_db_engine"].dispose()

    app_cust = create_app(overrides)
    reg = register_customer_via_http(
        app_cust,
        monkeypatch,
        email="rerun.owner@example.com",
        first_name="Aarav",
        last_name="Sharma",
    )
    # Give customer a middle name so DB1 full name is "Aarav Vikram Sharma"
    with app_cust.app_context():
        cdb = get_db_session()
        cdb.execute(
            text("UPDATE customer_profiles SET middle_name = 'Vikram' WHERE customer_id = :cid"),
            {"cid": reg["auth"]["customerId"]},
        )
        cdb.commit()
    app_cust.extensions["db_engine"].dispose()
    app_cust.extensions["admin_db_engine"].dispose()

    # Run CLI again:
    # 1) Mismatched name without middle name ("Aarav Sharma") -> SAVE must be blocked -> REDO!
    # 2) Matching 3-part name ("Aarav Vikram Sharma") + Enter on [6/7] -> PRESERVES MOWN-PENDING-ORIG1 & saves without FK error!
    inputs_preserve = iter(
        [
            "Aarav Sharma",  # Missing middle name -> mismatch vs DB1
            "1997-08-15",
            "rerun.owner@example.com",
            "n",  # Proceed once past early DB1 mismatch check to also confirm SAVE review gate blocks it
            "UpdatedBootSecret#2026",
            "UpdatedBootSecret#2026",
            "",  # Enter -> preserves MOWN-PENDING-ORIG1
            "School X",
            "Hero Y",
            "Friend Z",
            "SAVE",  # Blocked because FullName=False in DB1 check!
            "REDO",
            "WrongNameOnly",  # Trigger early Step-3 retry path cleanly too
            "1997-08-15",
            "rerun.owner@example.com",
            "y",  # Accept early retry right at Step 3!
            "Aarav Vikram Sharma",  # Exact 3-part name matching DB1
            "1997-08-15",
            "rerun.owner@example.com",
            "UpdatedBootSecret#2026",
            "UpdatedBootSecret#2026",
            "",  # Enter -> preserves MOWN-PENDING-ORIG1
            "St Xavier High",
            "Iron Man",
            "Vikram",
            "SAVE",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(inputs_preserve))
    rerun_res = setup_owner.run_interactive_owner_setup(overrides)
    out_text = capsys.readouterr().out

    assert "Owner Full Name (visible while typing; exact Customer Profile First + Middle + Last separated by spaces — never concatenated)" in out_text
    assert "Email matched=YES" in out_text
    assert "DOB matched=YES" in out_text
    assert "Full Name matched=NO" in out_text
    assert "Both Email and DOB already match; only Owner Full Name formatting differs" in out_text
    assert "Word count: entered 2 word(s) vs expected 3 word(s)." in out_text
    assert "Word count: entered 1 word(s) vs expected 3 word(s)." in out_text
    assert "That DB1 customer profile has a Middle Name set (3 space-separated parts: First + Middle + Last)" in out_text
    assert "Owner Full Name must contain the exact Customer Profile First + Middle + Last separated by spaces (never concatenated)." in out_text
    assert "Cannot SAVE: active verified DB1 customer records exist" in out_text
    # Ensure diagnostic hint lines never leak DB1's stored First/Middle/Last text, DOB, or email
    diag_lines = [line for line in out_text.splitlines() if "[DB1 Check] MISMATCH" in line or "Cannot SAVE:" in line]
    assert len(diag_lines) >= 2
    for dline in diag_lines:
        assert "Aarav" not in dline
        assert "Vikram" not in dline
        assert "Sharma" not in dline
        assert "1997-08-15" not in dline
        assert "rerun.owner@example.com" not in dline
    assert f"Preserved existing Owner Principal ID: {orig_pid}" in out_text
    assert rerun_res["ownerPrincipalId"] == orig_pid
    assert rerun_res["customerRecordFound"] is True
    assert rerun_res["customerMatchDetails"]["fullNameMatched"] is True

    # Also verify explicit rotation ("NEW" / new principal ID) with active child FK rows STILL passes with foreign_keys=ON!
    app_rot = create_app(overrides)
    with app_rot.app_context():
        adb = get_admin_db_session()
        cdb = get_db_session()
        assert adb.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
        rotated = setup_owner.setup_owner_identity(
            adb,
            cdb,
            full_name="Aarav Vikram Sharma",
            dob="1997-08-15",
            email="rerun.owner@example.com",
            bootstrap_secret="RotatedBootSecret#2026",
            principal_id="MOWN-ROTATED-PENDING-02",
            recovery_answers=[(1, "St Xavier High"), (2, "Iron Man"), (3, "Vikram")],
        )
        assert rotated["ownerPrincipalId"] == "MOWN-ROTATED-PENDING-02"
        assert adb.execute(text("PRAGMA foreign_key_check")).fetchall() == []
        assert adb.execute(text("SELECT count(*) FROM owner_identity")).scalar_one() == 1
        assert adb.execute(text("SELECT count(*) FROM owner_recovery_questions")).scalar_one() == 3

        # Finally, provision cleanly & verify DB1 customer linkage succeeds!
        prov = provision_owner(
            cdb,
            adb,
            {
                "ownerPrincipalId": "MOWN-ROTATED-PENDING-02",
                "customerId": reg["auth"]["customerId"],
                "customerCode": reg["auth"]["customerCode"],
                "email": "rerun.owner@example.com",
            },
            approve_provisioning=True,
            bootstrap_secret="RotatedBootSecret#2026",
        )
        assert prov["owner"]["provisioned"] is True
        assert adb.execute(
            text("SELECT mapped_customer_id, status FROM owner_identity WHERE id = 1")
        ).fetchone() == (reg["auth"]["customerId"], "ACTIVE")
        assert adb.execute(text("PRAGMA foreign_key_check")).fetchall() == []
    app_rot.extensions["db_engine"].dispose()
    app_rot.extensions["admin_db_engine"].dispose()


def test_format_db1_mismatch_hint_non_pii_word_counts_and_match_flags() -> None:
    """Verify non-PII mismatch diagnostics clearly report Email/DOB match state and word counts."""
    email_miss = setup_owner._format_db1_mismatch_hint(
        {
            "emailMatched": False,
            "dobMatched": False,
            "fullNameMatched": False,
            "enteredNamePartCount": 1,
        }
    )
    assert "Email matched=NO" in email_miss
    assert "DOB matched=NO" in email_miss
    assert "Full Name entered words=1" in email_miss

    dob_ok_two_parts = setup_owner._format_db1_mismatch_hint(
        {
            "emailMatched": True,
            "dobMatched": True,
            "fullNameMatched": False,
            "enteredNamePartCount": 1,
            "emailCustomerCode": "MCUST000002",
            "emailCustomerHasMiddleName": False,
            "emailCustomerNamePartCount": 2,
        }
    )
    assert "Email matched=YES (MCUST000002)" in dob_ok_two_parts
    assert "DOB matched=YES" in dob_ok_two_parts
    assert "Full Name matched=NO" in dob_ok_two_parts
    assert "Both Email and DOB already match; only Owner Full Name formatting differs" in dob_ok_two_parts
    assert "Word count: entered 1 word(s) vs expected 2 word(s)." in dob_ok_two_parts

    dob_miss_three_parts = setup_owner._format_db1_mismatch_hint(
        {
            "emailMatched": True,
            "dobMatched": False,
            "fullNameMatched": False,
            "enteredNamePartCount": 1,
            "emailCustomerCode": "MCUST000001",
            "emailCustomerHasMiddleName": True,
            "emailCustomerNamePartCount": 3,
        }
    )
    assert "Email matched=YES (MCUST000001)" in dob_miss_three_parts
    assert "DOB matched=NO" in dob_miss_three_parts
    assert "Both Email and DOB already match" not in dob_miss_three_parts
    assert "Word count: entered 1 word(s) vs expected 3 word(s)." in dob_miss_three_parts
    assert "First + Middle + Last separated by spaces (never concatenated)." in dob_miss_three_parts


def test_owner_setup_cli_rejects_weak_common_pii_and_dob_bootstrap_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify CLI rejects weak, common, PII, and DOB-based Bootstrap Secrets while accepting strong private ones."""
    for bad in (
        "short1!",
        " alllowercase1234!",
        "alllowercase1234!",
        "NoDigitsHere!@#",
        "NoSpecialChar2026",
        "AAAAbbbb1111!",
        "Password@2026Strong",
        "MockstraBank#2026",
        "Boot#123456!Strong",
    ):
        with pytest.raises(ValueError):
            setup_owner._validate_secret_rule(
                bad,
                full_name="Aarav Sharma",
                dob="1997-08-15",
                email="aarav.owner@example.com",
            )

    for pii_or_dob in (
        "AaravVault#2026!",
        "SharmaBoot#2026!",
        "Vault1997-08-15#",
        "Vault#19970815!",
        "Vault#15081997!",
        "Aarav.Owner@2026!",
    ):
        with pytest.raises(ValueError):
            setup_owner._validate_secret_rule(
                pii_or_dob,
                full_name="Aarav Sharma",
                dob="1997-08-15",
                email="aarav.owner@example.com",
            )

    cust_db = tmp_path / "cli_strong_cust.db"
    admin_db = tmp_path / "cli_strong_admin.db"
    overrides = {
        "TESTING": True,
        "ALLOW_AUTO_DB_INIT": True,
        "SQLITE_CUSTOMER_DB_PATH": str(cust_db),
        "SQLITE_ADMIN_DB_PATH": str(admin_db),
        "OWNER_ENCRYPTION_KEY": "cli-strong-owner-key-2026",
    }
    prep_app = create_app(overrides)
    register_customer_via_http(
        prep_app,
        monkeypatch,
        email="strong.owner@example.com",
        first_name="Karthikeya",
        last_name="Puttha",
    )
    prep_app.extensions["db_engine"].dispose()
    prep_app.extensions["admin_db_engine"].dispose()

    inputs = iter(
        [
            "Karthikeya Puttha",
            "1997-08-15",
            "strong.owner@example.com",
            "Password@2026!",
            "Karthikeya#2026!",
            "Vault#19970815!",
            "NimbusVault#7890!",
            "NimbusVault#7890!",
            "",
            "National School",
            "Spider-Man",
            "Rohan",
            "SAVE",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(inputs))
    res = setup_owner.run_interactive_owner_setup(overrides)
    out = capsys.readouterr().out
    assert res["status"] == "pending_provisioning"
    assert res["customerRecordFound"] is True
    assert "NimbusVault#7890!" not in out
    assert "[Validation Error]" in out


