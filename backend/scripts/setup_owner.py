"""Antigravity integrated terminal one-time Owner Setup CLI (Database 2 ONLY).

Collects all Owner identity fields, Bootstrap Authorization Secret (plus confirmation),
Owner Principal ID (auto-generating ``MOWN-...`` on Enter), and all three Owner Recovery
Question answers via visible terminal prompts with inline validation and a final review
screen before committing encrypted values into Database 2.

Bootstrap secrets and recovery answers are never echoed back in saved logs or JSON summaries.
"""

from __future__ import annotations

import json
import re
import secrets
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import text

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app  # noqa: E402
from app.extensions import get_admin_db_session, get_db_session  # noqa: E402
from app.schemas.auth_schema import RECOVERY_QUESTION_TEXTS  # noqa: E402
from app.services.owner_service import (  # noqa: E402
    _normalize_email,
    _normalize_name,
    compute_owner_hmac,
    setup_owner_identity,
    validate_owner_bootstrap_secret,
)
from app.utils.errors import ApiError  # noqa: E402

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DOB_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PRINCIPAL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{3,63}$")


def _read_visible(prompt: str) -> str:
    """Read a visible line from stdin, raising a clear ValueError on unexpected EOF."""
    try:
        return input(prompt)
    except EOFError as exc:
        raise ValueError("Input stream ended before Owner Setup completed. No changes were saved.") from exc


def _prompt_until_valid(
    label: str,
    example: str,
    validator: Callable[[str], str],
    *,
    allow_empty: bool = False,
) -> str:
    """Prompt cleanly with visible typing and re-prompt immediately on validation error."""
    print(f"\n{label}")
    print(f"  Example: {example}")
    while True:
        raw = _read_visible("> ")
        if allow_empty and not raw.strip():
            return ""
        try:
            return validator(raw)
        except ValueError as exc:
            print(f"  [Validation Error] {exc}")


def _validate_full_name(raw: str) -> str:
    cleaned = " ".join(raw.strip().split())
    if len(cleaned) < 2:
        raise ValueError("Owner Full Name is required (at least 2 characters).")
    return cleaned


def _validate_dob(raw: str) -> str:
    cleaned = raw.strip()
    if not _DOB_RE.fullmatch(cleaned):
        raise ValueError("Date of Birth must use strict YYYY-MM-DD format (e.g., 1997-08-15).")
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError("Invalid calendar date for Date of Birth.") from exc
    if parsed.year < 1900 or parsed > datetime.now(timezone.utc).date():
        raise ValueError("Date of Birth must be between 1900-01-01 and today.")
    return cleaned


def _validate_email(raw: str) -> str:
    cleaned = raw.strip().lower()
    if not _EMAIL_RE.fullmatch(cleaned):
        raise ValueError("Enter a valid Registered Email address (e.g., owner@example.com).")
    return cleaned


def _validate_secret_rule(
    raw: str,
    *,
    full_name: str = "",
    dob: str = "",
    email: str = "",
) -> str:
    try:
        return validate_owner_bootstrap_secret(raw, full_name=full_name, dob=dob, email=email)
    except ApiError as exc:
        raise ValueError(exc.message) from exc


def _validate_principal_id(raw: str) -> str:
    cleaned = raw.strip().upper()
    if not _PRINCIPAL_RE.fullmatch(cleaned):
        raise ValueError(
            "Owner Principal ID must be 4-64 characters (letters, digits, '-' or '_', e.g., MOWN-PRIMARY-001)."
        )
    return cleaned


def _validate_recovery_answer(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("Recovery answer cannot be blank. All 3 answers are required.")
    return cleaned


def _prompt_matching_secrets(*, full_name: str = "", dob: str = "", email: str = "") -> str:
    """Collect Bootstrap Authorization Secret and confirmation visibly without echoing secrets in status logs."""
    while True:
        secret1 = _prompt_until_valid(
            "[4/7] One-Time Bootstrap Authorization Secret (visible while typing; min 12 chars, upper/lower/digit/symbol, no PII/DOB)",
            "VaultShield#2026! (private strong passphrase without your name, email, or DOB)",
            lambda raw: _validate_secret_rule(raw, full_name=full_name, dob=dob, email=email),
        )
        print("\n[5/7] Confirm Bootstrap Authorization Secret (visible while typing; re-enter to verify)")
        secret2_raw = _read_visible("> ")
        if secret2_raw != secret2_raw.strip() or secret1 != secret2_raw:
            print("  [Secret Match Status] MISMATCH — Entries do not match. Re-enter both Bootstrap Secret fields.")
            continue
        print("  [Secret Match Status] MATCHED — Both Bootstrap Secret entries match (secret value redacted from logs).")
        return secret1


def _format_db1_mismatch_hint(db1_match: dict[str, Any]) -> str:
    """Build non-PII diagnostic guidance explaining why DB1 3-HMAC verification failed."""
    entered_words = db1_match.get("enteredNamePartCount", 0)
    if not db1_match["emailMatched"]:
        return (
            f"Email matched=NO | DOB matched=NO | Full Name entered words={entered_words}. "
            "No active email-verified customer in DB1 matched that Registered Email address. "
            "Check your registered login email or register/verify the customer account first."
        )
    expected_words = db1_match.get("emailCustomerNamePartCount", 2)
    parts: list[str] = [
        f"Email matched=YES ({db1_match.get('emailCustomerCode') or 'record'})",
        f"DOB matched={'YES' if db1_match['dobMatched'] else 'NO'}",
        f"Full Name matched={'YES' if db1_match['fullNameMatched'] else 'NO'}",
    ]
    if db1_match["dobMatched"] and not db1_match["fullNameMatched"]:
        parts.append("Both Email and DOB already match; only Owner Full Name formatting differs")
    if not db1_match["dobMatched"]:
        parts.append("Verify your Date of Birth uses exact YYYY-MM-DD from your Profile.")
    if not db1_match["fullNameMatched"]:
        if db1_match.get("emailCustomerHasMiddleName"):
            parts.append(
                f"Word count: entered {entered_words} word(s) vs expected {expected_words} word(s). "
                f"That DB1 customer profile has a Middle Name set ({expected_words} space-separated parts: First + Middle + Last). "
                "Owner Full Name must contain the exact Customer Profile First + Middle + Last separated by spaces (never concatenated)."
            )
        else:
            parts.append(
                f"Word count: entered {entered_words} word(s) vs expected {expected_words} word(s). "
                f"That DB1 customer profile has {expected_words} space-separated name parts (First + Last, no Middle Name). "
                "Owner Full Name must contain the exact Customer Profile First + Last separated by spaces."
            )
    return " | ".join(parts)


def _collect_owner_inputs(cust_db: Any = None, pending_principal_id: str | None = None) -> dict[str, Any]:
    """Interactively collect and validate all required Owner Setup fields visibly."""
    while True:
        full_name = _prompt_until_valid(
            "[1/7] Owner Full Name (visible while typing; exact Customer Profile First + Middle + Last separated by spaces — never concatenated)",
            "Aarav Vikram Sharma (enter First Name, Middle Name if set, and Last Name with spaces)",
            _validate_full_name,
        )
        dob = _prompt_until_valid(
            "[2/7] Date of Birth (visible while typing; strict YYYY-MM-DD format)",
            "1997-08-15",
            _validate_dob,
        )
        email = _prompt_until_valid(
            "[3/7] Registered Email Address (visible while typing; must match your Customer account)",
            "owner@example.com",
            _validate_email,
        )
        if cust_db is not None:
            early_match = _check_db1_customer_match(
                cust_db, {"full_name": full_name, "dob": dob, "email": email}
            )
            if early_match["verifiedPoolCount"] == 0:
                print("\n  [DB1 Check] Pre-registration mode (0 active verified DB1 customers yet).")
                break
            if early_match["allMatched"]:
                print(
                    f"\n  [DB1 Check] MATCHED customer {early_match['matchedCustomerCode']} "
                    "(Email, DOB, and Full Name HMACs all verified)."
                )
                break
            print(f"\n  [DB1 Check] MISMATCH — {_format_db1_mismatch_hint(early_match)}")
            choice = _read_visible("  Re-enter Steps 1-3 (Full Name, DOB, Email) now? [Y/n]: ").strip().lower()
            if choice in {"", "y", "yes"}:
                continue
        break
    bootstrap_secret = _prompt_matching_secrets(full_name=full_name, dob=dob, email=email)

    reuse_hint = (
        f"Press Enter to PRESERVE existing pending ID ({pending_principal_id}), type NEW to generate a fresh ID, or type custom ID"
        if pending_principal_id
        else "Press Enter to auto-generate MOWN-... or type e.g. MOWN-PRIMARY-001"
    )
    raw_pid = _prompt_until_valid(
        "[6/7] Owner Principal ID (visible; press Enter to keep pending ID or auto-generate MOWN-...)",
        reuse_hint,
        lambda raw: "NEW" if raw.strip().upper() == "NEW" else _validate_principal_id(raw),
        allow_empty=True,
    )
    if not raw_pid:
        if pending_principal_id:
            principal_id = pending_principal_id
            principal_source = "Preserved existing pending ID"
            print(f"  -> Preserved existing Owner Principal ID: {principal_id}")
        else:
            principal_id = f"MOWN-{secrets.token_hex(8).upper()}"
            principal_source = "Auto-generated"
            print(f"  -> Generated Owner Principal ID: {principal_id}")
    elif raw_pid == "NEW":
        principal_id = f"MOWN-{secrets.token_hex(8).upper()}"
        principal_source = "Auto-generated (new)"
        print(f"  -> Generated Owner Principal ID: {principal_id}")
    else:
        principal_id = raw_pid
        principal_source = "Custom"
        print(f"  -> Selected Owner Principal ID: {principal_id}")

    print("\n[7/7] Owner Recovery Questions (all 3 answers required; visible while typing)")
    recovery_answers: list[tuple[int, str]] = []
    q_examples = {
        1: "St Xavier High",
        2: "Spider-Man",
        3: "Vikram",
    }
    for qnum in (1, 2, 3):
        ans = _prompt_until_valid(
            f"  Q{qnum}. {RECOVERY_QUESTION_TEXTS[qnum]}",
            q_examples[qnum],
            _validate_recovery_answer,
        )
        recovery_answers.append((qnum, ans))

    return {
        "full_name": full_name,
        "dob": dob,
        "email": email,
        "bootstrap_secret": bootstrap_secret,
        "principal_id": principal_id,
        "principal_source": principal_source,
        "recovery_answers": recovery_answers,
    }


def _check_db1_customer_match(cust_db: Any, data: dict[str, Any]) -> dict[str, Any]:
    """Read-only check verifying DB1 customer eligibility across all 3 identity HMACs (never leaks PII)."""
    rows = cust_db.execute(
        text(
            """
            SELECT c.customer_code, c.email, p.first_name, p.middle_name, p.last_name, p.date_of_birth
            FROM customers c
            JOIN customer_profiles p ON p.customer_id = c.id
            WHERE c.is_active = 1 AND c.email_verified = 1
            ORDER BY c.id
            """
        )
    ).mappings().all()
    target_em_mac = compute_owner_hmac("email", _normalize_email(data["email"]))
    target_dob_mac = compute_owner_hmac("dob", data["dob"].strip())
    normalized_input_name = _normalize_name(data["full_name"])
    target_name_mac = compute_owner_hmac("full_name", normalized_input_name)
    entered_parts = len(normalized_input_name.split())

    email_matched = False
    dob_matched = False
    name_matched = False
    email_customer_code: str | None = None
    email_customer_has_middle: bool = False
    email_customer_parts: int = 0
    matched_code: str | None = None
    for row in rows:
        em_ok = target_em_mac == compute_owner_hmac("email", _normalize_email(str(row["email"])))
        dob_ok = target_dob_mac == compute_owner_hmac("dob", str(row["date_of_birth"]).strip())
        middle_raw = str(row["middle_name"] or "").strip()
        c_full = " ".join(
            str(v).strip()
            for v in (row["first_name"], row["middle_name"], row["last_name"])
            if v and str(v).strip()
        )
        nm_ok = target_name_mac == compute_owner_hmac("full_name", _normalize_name(c_full))
        if em_ok:
            email_matched = True
            dob_matched = dob_ok
            name_matched = nm_ok
            email_customer_code = str(row["customer_code"])
            email_customer_has_middle = bool(middle_raw)
            email_customer_parts = len(_normalize_name(c_full).split())
        if em_ok and dob_ok and nm_ok:
            matched_code = str(row["customer_code"])
            break
    return {
        "verifiedPoolCount": len(rows),
        "allMatched": matched_code is not None,
        "matchedCustomerCode": matched_code,
        "emailMatched": email_matched,
        "dobMatched": dob_matched,
        "fullNameMatched": name_matched,
        "enteredNamePartCount": entered_parts,
        "emailCustomerCode": email_customer_code,
        "emailCustomerHasMiddleName": email_customer_has_middle,
        "emailCustomerNamePartCount": email_customer_parts,
    }


def _print_final_review(data: dict[str, Any], db1_match: dict[str, Any]) -> None:
    """Display final review summary without printing plaintext Bootstrap Secret or raw answers to persistent logs."""
    print("\n================ FINAL OWNER SETUP REVIEW (DATABASE 2) ================")
    print("Verify all details before saving encrypted values into Database 2:")
    print(f"  1. Owner Full Name               : {data['full_name']}")
    print(f"  2. Date of Birth                 : {data['dob']}")
    print(f"  3. Registered Email              : {data['email']}")
    print(
        f"  4. Bootstrap Secret Match Status : MATCHED ({len(data['bootstrap_secret'])} chars; secret redacted for safety)"
    )
    print(f"  5. Owner Principal ID            : {data['principal_id']} ({data['principal_source']})")
    for qnum, ans in data["recovery_answers"]:
        print(
            f"  {5 + qnum}. Recovery Q{qnum} ({RECOVERY_QUESTION_TEXTS[qnum]}): Entered ({len(ans)} chars)"
        )
    if db1_match["verifiedPoolCount"] == 0:
        print("  9. DB1 Customer Match Check      : Pre-registration mode (0 active verified DB1 customers yet)")
    elif db1_match["allMatched"]:
        print(
            f"  9. DB1 Customer Match Check      : MATCHED ({db1_match['matchedCustomerCode']} — Email/DOB/Full Name HMACs all match)"
        )
    else:
        print(f"  9. DB1 Customer Match Check      : MISMATCH — {_format_db1_mismatch_hint(db1_match)}")
    print("=======================================================================")


def run_interactive_owner_setup(app_overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run visible interactive terminal Owner Setup and save singleton encrypted DB2 record on confirmation."""
    print("=== Mockstra Bank — Secure One-Time Owner Setup (Database 2) ===")
    print("All inputs below are visible while typing.")
    print("Your Bootstrap Authorization Secret is verified in memory and NEVER written to logs.")

    app = create_app(app_overrides)
    try:
        with app.app_context():
            cust_db = get_db_session()
            admin_db = get_admin_db_session()

            existing = admin_db.execute(
                text("SELECT id, owner_principal_id, status FROM owner_identity WHERE id = 1")
            ).mappings().one_or_none()
            if existing is not None and str(existing["status"]) == "ACTIVE":
                raise ValueError(
                    f"Singleton Owner Principal '{existing['owner_principal_id']}' is already ACTIVE in Database 2. Duplicate Owner records are forbidden."
                )

            pending_pid: str | None = None
            if existing is not None:
                pending_pid = str(existing["owner_principal_id"])
                print(
                    f"\n[Notice] Unprovisioned pending Owner record detected in Database 2 (ID: {pending_pid}). "
                    "Saving will update this singleton record cleanly without creating a duplicate."
                )

            while True:
                collected = _collect_owner_inputs(cust_db=cust_db, pending_principal_id=pending_pid)
                db1_match = _check_db1_customer_match(cust_db, collected)
                _print_final_review(collected, db1_match)
                while True:
                    decision = _read_visible(
                        "\nConfirm action — type SAVE to save, REDO to re-enter all fields, or CANCEL to abort [SAVE/REDO/CANCEL]: "
                    ).strip().upper()
                    if decision in {"SAVE", "YES", "Y"}:
                        if db1_match["verifiedPoolCount"] > 0 and not db1_match["allMatched"]:
                            print(
                                "  [Validation Error] Cannot SAVE: active verified DB1 customer records exist, "
                                "and none matched all 3 identity HMACs (Email, DOB, Full Name = First + Middle + Last). "
                                f"Diagnostic — {_format_db1_mismatch_hint(db1_match)}. "
                                "Type REDO to correct your details or CANCEL to abort."
                            )
                            continue
                        res = setup_owner_identity(
                            admin_db,
                            cust_db,
                            full_name=collected["full_name"],
                            dob=collected["dob"],
                            email=collected["email"],
                            bootstrap_secret=collected["bootstrap_secret"],
                            principal_id=collected["principal_id"],
                            recovery_answers=collected["recovery_answers"],
                        )
                        print("\n[Owner Setup Confirmed]")
                        print(json.dumps(res, indent=2))
                        return res
                    if decision in {"REDO", "R"}:
                        print("\nRestarting Owner Setup inputs from Step 1...")
                        break
                    if decision in {"CANCEL", "NO", "N"}:
                        raise ValueError("Owner Setup cancelled at review screen. No changes were saved to Database 2.")
                    print("  [Validation Error] Enter SAVE, REDO, or CANCEL.")
    finally:
        app.extensions["db_engine"].dispose()
        app.extensions["admin_db_engine"].dispose()


if __name__ == "__main__":
    try:
        run_interactive_owner_setup()
    except KeyboardInterrupt:
        print("\nOwner Setup interrupted cleanly. No changes were saved to Database 2.", file=sys.stderr)
        raise SystemExit(1)
    except Exception as exc:
        print(f"\nOwner setup stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
