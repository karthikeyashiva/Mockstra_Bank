"""Encrypted Database 2 (Owner & Admin Security) service and cross-DB read-only Admin orchestration."""

from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import json
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from flask import current_app, request
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.extensions import get_dual_database_diagnostics
from app.schemas.auth_schema import RECOVERY_QUESTION_TEXTS
from app.security.hashing import (
    digest_token,
    generate_opaque_token,
    generate_secure_otp,
    hash_otp,
    hash_password,
    hash_recovery_answer,
    verify_otp,
    verify_password,
    verify_recovery_answer,
)
from app.services.email_service import send_otp_via_brevo_smtp
from app.utils.errors import ApiError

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

OWNER_OTP_PURPOSES = {"owner_verification", "owner_provisioning", "owner_recovery"}
_ENV_BRIDGE_NO_BOOTSTRAP = "__ENV_BRIDGE_NO_BOOTSTRAP__"


def _fmt_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _parse_iso(ts: str) -> datetime:
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return datetime.fromisoformat(ts)


def _normalize_name(raw_name: str | None) -> str:
    return " ".join((raw_name or "").strip().split()).lower()


def _normalize_email(raw_email: str | None) -> str:
    return (raw_email or "").strip().lower()


def _mask_email(email: str) -> str:
    local, sep, domain = email.strip().partition("@")
    if not sep:
        return "***"
    if len(local) <= 2:
        masked = f"{local[0]}*" if local else "*"
    else:
        masked = f"{local[:2]}{'*' * (len(local) - 2)}"
    return f"{masked}@{domain}"


def _compute_age(dob_str: str | None) -> int | None:
    if not dob_str:
        return None
    try:
        dob = date.fromisoformat(dob_str.strip())
    except ValueError:
        return None
    today = datetime.now(timezone.utc).date()
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def _derive_owner_keys() -> tuple[bytes, bytes]:
    """Derive separated 256-bit AES-GCM and HMAC-SHA256 keys from server config outside SQLite."""
    cfg = current_app.config
    env = str(cfg.get("FLASK_ENV", "development")).lower()
    testing = bool(cfg.get("TESTING", False))
    raw_master = str(cfg.get("OWNER_ENCRYPTION_KEY") or "").strip()
    if not raw_master:
        if env == "production" and not testing:
            raise ApiError(
                "OWNER_KEY_UNCONFIGURED",
                "OWNER_ENCRYPTION_KEY must be set in environment for production Admin security.",
                503,
            )
        raw_master = str(cfg.get("SECRET_KEY") or "")
    ikm = raw_master.encode("utf-8")
    enc_key = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"mockstra-owner-db2-salt",
        info=b"mockstra-owner-aes256gcm-v1",
    ).derive(ikm)
    mac_key = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"mockstra-owner-db2-salt",
        info=b"mockstra-owner-hmac-v1",
    ).derive(ikm)
    return enc_key, mac_key


def encrypt_owner_field(plaintext: str) -> str:
    enc_key, _ = _derive_owner_keys()
    nonce = secrets.token_bytes(12)
    ct = AESGCM(enc_key).encrypt(nonce, plaintext.encode("utf-8"), b"mockstra-db2-owner")
    return "v1:" + base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def decrypt_owner_field(ciphertext: str) -> str:
    if not ciphertext.startswith("v1:"):
        return ciphertext
    enc_key, _ = _derive_owner_keys()
    blob = base64.urlsafe_b64decode(ciphertext[3:].encode("ascii"))
    nonce, ct = blob[:12], blob[12:]
    return AESGCM(enc_key).decrypt(nonce, ct, b"mockstra-db2-owner").decode("utf-8")


def compute_owner_hmac(field_name: str, canonical_value: str) -> str:
    _, mac_key = _derive_owner_keys()
    msg = f"{field_name}:{canonical_value}".encode("utf-8")
    return hmac.new(mac_key, msg, hashlib.sha256).hexdigest()


def _sanitize_csv_cell(val: Any) -> Any:
    """Prevent spreadsheet formula injection while preserving numeric/boolean types cleanly."""
    if not isinstance(val, str):
        return val
    stripped = val.lstrip()
    if stripped and stripped[0] in {"=", "+", "-", "@", "\t", "\r"}:
        return "'" + val
    return val


def _format_wait_seconds(seconds: int) -> str:
    secs = max(1, int(seconds))
    if secs < 60:
        return f"{secs} second" if secs == 1 else f"{secs} seconds"
    mins = (secs + 59) // 60
    if mins < 60:
        return f"{mins} minute" if mins == 1 else f"{mins} minutes"
    hours, rem = divmod(mins, 60)
    h_text = f"{hours} hour" if hours == 1 else f"{hours} hours"
    return h_text if rem == 0 else f"{h_text} {rem} minutes"


def _record_admin_audit(
    admin_db: Session,
    *,
    principal_id: str,
    customer_id: int | None,
    action: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    admin_db.execute(
        text(
            """
            INSERT INTO owner_audit_logs (
                owner_principal_id, mapped_customer_id, action, entity_type, entity_id,
                metadata_json, ip_address
            )
            VALUES (:pid, :cid, :action, :etype, :eid, :meta, :ip)
            """
        ),
        {
            "pid": principal_id,
            "cid": customer_id,
            "action": action,
            "etype": entity_type,
            "eid": entity_id,
            "meta": json.dumps(metadata or {}),
            "ip": request.remote_addr if request else None,
        },
    )


def _check_admin_rate_limit(
    admin_db: Session,
    bucket_key: str,
    *,
    max_attempts: int,
    window_seconds: int,
    lockout_seconds: int,
    error_message: str,
) -> None:
    now = datetime.now(timezone.utc)
    now_iso = _fmt_iso(now)
    row = admin_db.execute(
        text(
            """
            SELECT bucket_key, window_start, attempt_count, locked_until
            FROM admin_rate_limits
            WHERE bucket_key = :key
            LIMIT 1
            """
        ),
        {"key": bucket_key},
    ).mappings().one_or_none()

    if row is None:
        admin_db.execute(
            text(
                """
                INSERT INTO admin_rate_limits (bucket_key, window_start, attempt_count, locked_until, updated_at)
                VALUES (:key, :ws, 1, NULL, :now)
                """
            ),
            {"key": bucket_key, "ws": now_iso, "now": now_iso},
        )
        return

    if row["locked_until"]:
        locked_dt = _parse_iso(str(row["locked_until"]))
        if locked_dt > now:
            retry_after = max(1, int((locked_dt - now).total_seconds()))
            raise ApiError(
                "RATE_LIMITED",
                error_message,
                status_code=429,
                details={"retryAfterSeconds": retry_after},
            )
        admin_db.execute(
            text(
                """
                UPDATE admin_rate_limits
                SET window_start = :now, attempt_count = 1, locked_until = NULL, updated_at = :now
                WHERE bucket_key = :key
                """
            ),
            {"key": bucket_key, "now": now_iso},
        )
        return

    win_start = _parse_iso(str(row["window_start"]))
    if (now - win_start).total_seconds() >= window_seconds:
        admin_db.execute(
            text(
                """
                UPDATE admin_rate_limits
                SET window_start = :now, attempt_count = 1, locked_until = NULL, updated_at = :now
                WHERE bucket_key = :key
                """
            ),
            {"key": bucket_key, "now": now_iso},
        )
        return

    if int(row["attempt_count"]) >= max_attempts:
        locked_until = _fmt_iso(now + timedelta(seconds=lockout_seconds))
        admin_db.execute(
            text(
                """
                UPDATE admin_rate_limits
                SET locked_until = :lu, updated_at = :now
                WHERE bucket_key = :key
                """
            ),
            {"key": bucket_key, "lu": locked_until, "now": now_iso},
        )
        admin_db.commit()  # Always persist lockout before raising 429
        raise ApiError(
            "RATE_LIMITED",
            error_message,
            status_code=429,
            details={"retryAfterSeconds": lockout_seconds},
        )

    admin_db.execute(
        text(
            """
            UPDATE admin_rate_limits
            SET attempt_count = attempt_count + 1, updated_at = :now
            WHERE bucket_key = :key
            """
        ),
        {"key": bucket_key, "now": now_iso},
    )


def _reset_admin_rate_limit(admin_db: Session, bucket_key: str) -> None:
    admin_db.execute(text("DELETE FROM admin_rate_limits WHERE bucket_key = :key"), {"key": bucket_key})


_COMMON_WEAK_SECRET_EXACT = {
    "password",
    "password1234",
    "passphrase",
    "changeme1234",
    "letmein12345",
    "welcome12345",
    "qwertyuiop12",
    "123456789012",
    "mockstrabank",
    "mockstraadmin",
    "ownerbootstrap",
    "admin1234567",
}

_COMMON_WEAK_SECRET_STEMS = (
    "password",
    "passphrase",
    "changeme",
    "letmein",
    "qwerty",
    "welcome",
    "mockstrabank",
    "123456",
    "654321",
    "012345",
    "abcdef",
    "asdfgh",
    "zxcvbn",
)

_GENERIC_ROLE_WORDS = {
    "owner",
    "admin",
    "administrator",
    "platform",
    "bank",
    "security",
    "user",
    "test",
    "mockstra",
}


def validate_owner_bootstrap_secret(
    bootstrap_secret: str,
    *,
    full_name: str = "",
    dob: str = "",
    email: str = "",
) -> str:
    """Enforce strong Owner Bootstrap Secret rules rejecting PII, DOB patterns, weak complexity, and common secrets."""
    raw = str(bootstrap_secret or "")
    cleaned = raw.strip()
    if raw != cleaned:
        raise ApiError(
            "WEAK_BOOTSTRAP_SECRET",
            "Bootstrap Authorization Secret must not start or end with whitespace.",
            400,
        )
    if len(cleaned) < 12:
        raise ApiError(
            "WEAK_BOOTSTRAP_SECRET",
            "One-time bootstrap authorization secret must be at least 12 characters.",
            400,
        )
    has_upper = any(c.isupper() for c in cleaned)
    has_lower = any(c.islower() for c in cleaned)
    has_digit = any(c.isdigit() for c in cleaned)
    has_symbol = any(not c.isalnum() and not c.isspace() for c in cleaned)
    if not (has_upper and has_lower and has_digit and has_symbol):
        raise ApiError(
            "WEAK_BOOTSTRAP_SECRET",
            "Bootstrap Authorization Secret must include uppercase, lowercase, a digit, and a special character.",
            400,
        )

    lower = cleaned.lower()
    if re.search(r"(.)\1{3,}", lower):
        raise ApiError(
            "WEAK_BOOTSTRAP_SECRET",
            "Bootstrap Authorization Secret must not contain long repeated characters.",
            400,
        )

    norm_alnum = re.sub(r"[^a-z0-9]", "", lower)
    if norm_alnum in _COMMON_WEAK_SECRET_EXACT or any(stem in norm_alnum for stem in _COMMON_WEAK_SECRET_STEMS):
        raise ApiError(
            "WEAK_BOOTSTRAP_SECRET",
            "Bootstrap Authorization Secret uses a commonly guessed word or sequence. Choose a private unique passphrase.",
            400,
        )

    clean_dob = (dob or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", clean_dob):
        yyyy, mm, dd = clean_dob.split("-")
        dob_variants = {
            clean_dob,
            f"{yyyy}{mm}{dd}",
            f"{dd}{mm}{yyyy}",
            f"{mm}{dd}{yyyy}",
            f"{dd}-{mm}-{yyyy}",
            f"{mm}-{dd}-{yyyy}",
            f"{yyyy}/{mm}/{dd}",
            f"{dd}/{mm}/{yyyy}",
            f"{yyyy[2:]}{mm}{dd}",
            f"{yyyy}{mm}",
            f"{mm}{yyyy}",
        }
        if any(tok in lower or tok.replace("-", "").replace("/", "") in norm_alnum for tok in dob_variants):
            raise ApiError(
                "WEAK_BOOTSTRAP_SECRET",
                "Bootstrap Authorization Secret must not contain Date of Birth patterns.",
                400,
            )

    if full_name:
        compact_name = re.sub(r"[^a-z0-9]", "", full_name.lower())
        if len(compact_name) >= 5 and compact_name not in _GENERIC_ROLE_WORDS and compact_name in norm_alnum:
            raise ApiError(
                "WEAK_BOOTSTRAP_SECRET",
                "Bootstrap Authorization Secret must not contain personal name details.",
                400,
            )
        for token in re.split(r"[\s._-]+", full_name.lower()):
            tok = re.sub(r"[^a-z0-9]", "", token)
            if len(tok) >= 4 and tok not in _GENERIC_ROLE_WORDS and tok in lower:
                raise ApiError(
                    "WEAK_BOOTSTRAP_SECRET",
                    "Bootstrap Authorization Secret must not contain personal name details.",
                    400,
                )

    if email:
        norm_em = email.strip().lower()
        if len(norm_em) >= 5 and norm_em in lower:
            raise ApiError(
                "WEAK_BOOTSTRAP_SECRET",
                "Bootstrap Authorization Secret must not contain email details.",
                400,
            )
        local_part = norm_em.partition("@")[0]
        for token in re.split(r"[._+-]+", local_part):
            tok = re.sub(r"[^a-z0-9]", "", token)
            if len(tok) >= 4 and tok not in _GENERIC_ROLE_WORDS and tok in lower:
                raise ApiError(
                    "WEAK_BOOTSTRAP_SECRET",
                    "Bootstrap Authorization Secret must not contain email details.",
                    400,
                )

    return cleaned


def setup_owner_identity(
    admin_db: Session,
    cust_db: Session | None = None,
    *,
    full_name: str,
    dob: str,
    email: str,
    bootstrap_secret: str,
    principal_id: str | None = None,
    recovery_answers: list[tuple[int, str]] | None = None,
) -> dict[str, Any]:
    """One-time secure Owner setup storing AES-GCM encrypted identity + keyed HMACs in Database 2."""
    clean_name = " ".join(full_name.strip().split())
    clean_dob = dob.strip()
    clean_email = _normalize_email(email)
    if not clean_name:
        raise ApiError("INVALID_OWNER_NAME", "Owner full name is required.", 400)
    try:
        parsed_dob = date.fromisoformat(clean_dob)
        if parsed_dob > datetime.now(timezone.utc).date() or parsed_dob.year < 1900:
            raise ValueError("out of range")
    except ValueError as exc:
        raise ApiError("INVALID_OWNER_DOB", "Owner DOB must be a valid date (YYYY-MM-DD).", 400) from exc
    if "@" not in clean_email or "." not in clean_email.split("@")[-1]:
        raise ApiError("INVALID_OWNER_EMAIL", "Owner registered email is invalid.", 400)
    clean_bootstrap = validate_owner_bootstrap_secret(
        bootstrap_secret,
        full_name=clean_name,
        dob=clean_dob,
        email=clean_email,
    )

    existing = admin_db.execute(
        text("SELECT id, owner_principal_id, status FROM owner_identity WHERE id = 1")
    ).mappings().one_or_none()
    if existing is not None and str(existing["status"]) == "REVOKED":
        raise ApiError("OWNER_REVOKED", "Owner privilege has been revoked.", 403)
    if existing is not None and str(existing["status"]) == "ACTIVE":
        raise ApiError(
            "OWNER_ALREADY_PROVISIONED",
            "An active singleton Owner Principal is already provisioned in Database 2.",
            409,
        )

    old_pid = str(existing["owner_principal_id"]) if existing is not None else None
    requested_pid = (principal_id or "").strip().upper()
    pid = (requested_pid or old_pid or f"MOWN-{secrets.token_hex(8).upper()}").strip()
    now_iso = _fmt_iso(datetime.now(timezone.utc))

    params = {
        "pid": pid,
        "fn_enc": encrypt_owner_field(clean_name),
        "em_enc": encrypt_owner_field(clean_email),
        "dob_enc": encrypt_owner_field(clean_dob),
        "fn_mac": compute_owner_hmac("full_name", _normalize_name(clean_name)),
        "em_mac": compute_owner_hmac("email", clean_email),
        "dob_mac": compute_owner_hmac("dob", clean_dob),
        "boot_hash": hash_password(clean_bootstrap),
        "now": now_iso,
    }

    try:
        if existing is None:
            admin_db.execute(
                text(
                    """
                    INSERT INTO owner_identity (
                        id, owner_principal_id, mapped_customer_id, mapped_customer_code,
                        full_name_enc, email_enc, dob_enc,
                        full_name_hmac, email_hmac, dob_hmac,
                        bootstrap_secret_hash, role, status, provisioned_at, created_at, updated_at
                    )
                    VALUES (
                        1, :pid, NULL, NULL,
                        :fn_enc, :em_enc, :dob_enc,
                        :fn_mac, :em_mac, :dob_mac,
                        :boot_hash, 'OWNER_ADMIN', 'pending_provisioning', NULL, :now, :now
                    )
                    """
                ),
                params,
            )
        else:
            # Child tables reference owner_identity(owner_principal_id) with ON UPDATE NO ACTION.
            # When intentionally rotating a pending Principal ID, clear pending children BEFORE updating parent key
            # so PRAGMA foreign_keys = ON stays strictly satisfied without bypassing constraints.
            if old_pid and pid != old_pid:
                admin_db.execute(
                    text("DELETE FROM owner_recovery_questions WHERE owner_principal_id = :old_pid"),
                    {"old_pid": old_pid},
                )
                admin_db.execute(
                    text("DELETE FROM admin_otp_records WHERE owner_principal_id = :old_pid"),
                    {"old_pid": old_pid},
                )
                admin_db.execute(
                    text("DELETE FROM owner_verification_sessions WHERE owner_principal_id = :old_pid"),
                    {"old_pid": old_pid},
                )

            admin_db.execute(
                text(
                    """
                    UPDATE owner_identity
                    SET owner_principal_id = :pid,
                        mapped_customer_id = NULL,
                        mapped_customer_code = NULL,
                        full_name_enc = :fn_enc,
                        email_enc = :em_enc,
                        dob_enc = :dob_enc,
                        full_name_hmac = :fn_mac,
                        email_hmac = :em_mac,
                        dob_hmac = :dob_mac,
                        bootstrap_secret_hash = :boot_hash,
                        status = 'pending_provisioning',
                        provisioned_at = NULL,
                        updated_at = :now
                    WHERE id = 1
                    """
                ),
                params,
            )

        if recovery_answers is not None:
            by_q = {int(num): str(ans).strip() for num, ans in recovery_answers if str(ans).strip()}
            if set(by_q.keys()) != {1, 2, 3}:
                raise ApiError("RECOVERY_INCOMPLETE", "All 3 Owner recovery answers must be non-empty.", 400)
            admin_db.execute(
                text("DELETE FROM owner_recovery_questions WHERE owner_principal_id = :pid"),
                {"pid": pid},
            )
            for qnum in (1, 2, 3):
                admin_db.execute(
                    text(
                        """
                        INSERT INTO owner_recovery_questions (
                            owner_principal_id, question_number, question_text, answer_hash,
                            failed_attempts, locked_until, updated_at
                        )
                        VALUES (:pid, :qnum, :qtext, :ahash, 0, NULL, :now)
                        """
                    ),
                    {
                        "pid": pid,
                        "qnum": qnum,
                        "qtext": RECOVERY_QUESTION_TEXTS[qnum],
                        "ahash": hash_recovery_answer(by_q[qnum]),
                        "now": now_iso,
                    },
                )

        _record_admin_audit(
            admin_db,
            principal_id=pid,
            customer_id=None,
            action="owner_terminal_setup_saved",
            entity_type="owner_identity",
            entity_id="1",
            metadata={"recoveryQuestionsEnrolled": bool(recovery_answers), "preservedPrincipalId": old_pid == pid},
        )
        admin_db.commit()
    except Exception:
        admin_db.rollback()
        raise

    customer_found = False
    matched_customer_code: str | None = None
    match_details = {
        "verifiedCustomerPoolCount": 0,
        "emailMatched": False,
        "dobMatched": False,
        "fullNameMatched": False,
    }
    if cust_db is not None:
        all_custs = cust_db.execute(
            text(
                """
                SELECT c.id, c.customer_code, c.email, c.email_verified, c.is_active,
                       p.first_name, p.middle_name, p.last_name, p.date_of_birth
                FROM customers c
                JOIN customer_profiles p ON p.customer_id = c.id
                WHERE c.is_active = 1 AND c.email_verified = 1
                """
            )
        ).mappings().all()
        match_details["verifiedCustomerPoolCount"] = len(all_custs)
        for crow in all_custs:
            c_full = " ".join(
                str(v).strip()
                for v in (crow["first_name"], crow["middle_name"], crow["last_name"])
                if v and str(v).strip()
            )
            em_ok = hmac.compare_digest(params["em_mac"], compute_owner_hmac("email", _normalize_email(str(crow["email"]))))
            dob_ok = hmac.compare_digest(params["dob_mac"], compute_owner_hmac("dob", str(crow["date_of_birth"]).strip()))
            nm_ok = hmac.compare_digest(params["fn_mac"], compute_owner_hmac("full_name", _normalize_name(c_full)))
            if em_ok:
                match_details["emailMatched"] = True
                match_details["dobMatched"] = dob_ok
                match_details["fullNameMatched"] = nm_ok
            if em_ok and dob_ok and nm_ok:
                customer_found = True
                matched_customer_code = str(crow["customer_code"])
                break

    db2_uuid = admin_db.execute(
        text("SELECT database_instance_uuid FROM database_identity WHERE id = 1")
    ).scalar_one_or_none()
    return {
        "ownerPrincipalId": pid,
        "emailMasked": _mask_email(clean_email),
        "status": "pending_provisioning",
        "recoveryQuestionsConfigured": bool(recovery_answers),
        "customerRecordFound": customer_found,
        "matchedCustomerCode": matched_customer_code,
        "customerMatchDetails": match_details,
        "adminDbUuid": str(db2_uuid or ""),
    }


def _bootstrap_env_owner_if_empty(admin_db: Session) -> dict[str, Any] | None:
    """Read encrypted DB2 owner row, or seed encrypted pending row strictly when explicit env vars exist."""
    row = admin_db.execute(
        text(
            """
            SELECT id, owner_principal_id, mapped_customer_id, mapped_customer_code,
                   full_name_enc, email_enc, dob_enc,
                   full_name_hmac, email_hmac, dob_hmac,
                   bootstrap_secret_hash, role, status, provisioned_at
            FROM owner_identity
            WHERE id = 1
            """
        )
    ).mappings().one_or_none()
    if row is not None:
        return dict(row)

    cfg = current_app.config
    env_name = (cfg.get("OWNER_FULL_NAME") or "").strip()
    env_dob = (cfg.get("OWNER_DOB") or "").strip()
    env_email = _normalize_email(cfg.get("OWNER_EMAIL"))
    env_pid = (cfg.get("OWNER_PRINCIPAL_ID") or "").strip()
    if not (env_name and env_dob and env_email and env_pid):
        return None

    now_iso = _fmt_iso(datetime.now(timezone.utc))
    admin_db.execute(
        text(
            """
            INSERT INTO owner_identity (
                id, owner_principal_id, mapped_customer_id, mapped_customer_code,
                full_name_enc, email_enc, dob_enc,
                full_name_hmac, email_hmac, dob_hmac,
                bootstrap_secret_hash, role, status, provisioned_at, created_at, updated_at
            )
            VALUES (
                1, :pid, NULL, NULL,
                :fn_enc, :em_enc, :dob_enc,
                :fn_mac, :em_mac, :dob_mac,
                :boot_hash, 'OWNER_ADMIN', 'pending_provisioning', NULL, :now, :now
            )
            """
        ),
        {
            "pid": env_pid,
            "fn_enc": encrypt_owner_field(env_name),
            "em_enc": encrypt_owner_field(env_email),
            "dob_enc": encrypt_owner_field(env_dob),
            "fn_mac": compute_owner_hmac("full_name", _normalize_name(env_name)),
            "em_mac": compute_owner_hmac("email", env_email),
            "dob_mac": compute_owner_hmac("dob", env_dob),
            "boot_hash": _ENV_BRIDGE_NO_BOOTSTRAP,
            "now": now_iso,
        },
    )
    admin_db.commit()
    return dict(
        admin_db.execute(
            text(
                """
                SELECT id, owner_principal_id, mapped_customer_id, mapped_customer_code,
                       full_name_enc, email_enc, dob_enc,
                       full_name_hmac, email_hmac, dob_hmac,
                       bootstrap_secret_hash, role, status, provisioned_at
                FROM owner_identity
                WHERE id = 1
                """
            )
        ).mappings().one()
    )


def _fetch_customer_record(cust_db: Session, customer_id: int):
    return cust_db.execute(
        text(
            """
            SELECT c.id, c.customer_code, c.email, c.email_verified, c.is_active,
                   p.first_name, p.middle_name, p.last_name, p.date_of_birth,
                   coalesce(a.account_number, '') AS account_number,
                   coalesce(a.mock_ifsc_code, '') AS mock_ifsc_code
            FROM customers c
            JOIN customer_profiles p ON p.customer_id = c.id
            LEFT JOIN customer_accounts a ON a.customer_id = c.id
            WHERE c.id = :cid
            LIMIT 1
            """
        ),
        {"cid": customer_id},
    ).fetchone()


def require_eligible_owner(
    cust_db: Session,
    admin_db: Session,
    customer: Any,
    *,
    allow_setup: bool = False,
) -> dict[str, Any]:
    """Authenticate Owner strictly via Database 2 encrypted principal & keyed HMACs (never Account/IFSC)."""
    identity = _bootstrap_env_owner_if_empty(admin_db)
    if identity is None:
        raise ApiError(
            "OWNER_NOT_PROVISIONED",
            "Admin access is unavailable until the immutable owner identity is configured.",
            403,
        )
    if str(identity["status"]) == "REVOKED":
        raise ApiError("OWNER_REVOKED", "Owner privilege has been revoked.", 403)

    row = _fetch_customer_record(cust_db, int(customer.id))
    if row is None or str(row.is_active) != "1":
        raise ApiError("ADMIN_FORBIDDEN", "Owner verification unavailable for this customer.", 403)
    if int(row.email_verified or 0) != 1:
        raise ApiError(
            "OWNER_EMAIL_UNVERIFIED",
            "Owner email must be verified before Admin setup or access.",
            403,
        )

    cust_full_name = " ".join(
        str(val).strip() for val in (row.first_name, row.middle_name, row.last_name) if val and str(val).strip()
    )
    name_ok = hmac.compare_digest(
        str(identity["full_name_hmac"]),
        compute_owner_hmac("full_name", _normalize_name(cust_full_name)),
    )
    dob_ok = hmac.compare_digest(
        str(identity["dob_hmac"]),
        compute_owner_hmac("dob", str(row.date_of_birth).strip()),
    )
    email_ok = hmac.compare_digest(
        str(identity["email_hmac"]),
        compute_owner_hmac("email", _normalize_email(str(row.email))),
    )
    # Generic error: NEVER reveal which individual attribute mismatched
    if not (name_ok and dob_ok and email_ok):
        raise ApiError("ADMIN_FORBIDDEN", "This customer is not the authorized owner.", 403)

    status = str(identity["status"])
    if status != "ACTIVE":
        if not allow_setup:
            raise ApiError(
                "OWNER_NOT_PROVISIONED",
                "Admin access is unavailable until initial Owner provisioning is completed.",
                403,
            )
    else:
        mapped_cid = identity["mapped_customer_id"]
        if mapped_cid is not None and int(mapped_cid) != int(row.id):
            raise ApiError("ADMIN_FORBIDDEN", "This customer is not the provisioned owner.", 403)

    pid = str(identity["owner_principal_id"])
    has_recovery = (
        int(
            admin_db.execute(
                text(
                    "SELECT count(*) FROM owner_recovery_questions WHERE owner_principal_id = :pid"
                ),
                {"pid": pid},
            ).scalar_one()
            or 0
        )
        == 3
    )
    owner_email = decrypt_owner_field(str(identity["email_enc"]))
    owner_name = decrypt_owner_field(str(identity["full_name_enc"]))
    owner_dob = decrypt_owner_field(str(identity["dob_enc"]))
    bootstrap_required = str(identity["bootstrap_secret_hash"]) != _ENV_BRIDGE_NO_BOOTSTRAP
    provisioned = status == "ACTIVE"

    return {
        "customerId": int(row.id),
        "customerCode": row.customer_code,
        "ownerPrincipalId": pid,
        "role": "OWNER_ADMIN",
        "email": owner_email,
        "emailVerified": True,
        "fullName": owner_name,
        "dateOfBirth": owner_dob,
        "age": _compute_age(owner_dob),
        "accountNumber": row.account_number,
        "mockIfscCode": row.mock_ifsc_code,
        "provisioned": provisioned,
        "setupRequired": not provisioned,
        "bootstrapRequired": bootstrap_required,
        "recoveryQuestionsConfigured": has_recovery,
    }


def require_active_owner_session(
    admin_db: Session,
    owner: dict[str, Any],
    *,
    required_level: str = "full",
) -> None:
    """Validate short-lived Database 2 Admin session token on every privileged request."""
    token = (request.headers.get("X-Owner-Session-Token") or "").strip()
    if not token:
        raise ApiError("OWNER_SESSION_REQUIRED", "Fresh owner verification is required.", 401)
    row = admin_db.execute(
        text(
            """
            SELECT id, auth_level FROM owner_verification_sessions
            WHERE token_hash = :token_hash
              AND owner_principal_id = :pid
              AND mapped_customer_id = :cid
              AND revoked_at IS NULL
              AND expires_at > strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            """
        ),
        {
            "token_hash": digest_token(token),
            "pid": owner["ownerPrincipalId"],
            "cid": owner["customerId"],
        },
    ).mappings().one_or_none()
    if row is None or str(row["auth_level"]) != required_level:
        raise ApiError("OWNER_SESSION_EXPIRED", "Owner verification expired or insufficient. Verify again.", 401)


def revoke_owner_sessions(
    admin_db: Session,
    *,
    principal_id: str,
    mapped_customer_id: int | None = None,
    action: str = "owner_sessions_revoked",
) -> None:
    now_iso = _fmt_iso(datetime.now(timezone.utc))
    admin_db.execute(
        text(
            """
            UPDATE owner_verification_sessions
            SET revoked_at = :now
            WHERE owner_principal_id = :pid
              AND revoked_at IS NULL
            """
        ),
        {"now": now_iso, "pid": principal_id},
    )
    _record_admin_audit(
        admin_db,
        principal_id=principal_id,
        customer_id=mapped_customer_id,
        action=action,
        entity_type="owner_session",
        entity_id=principal_id,
    )
    admin_db.commit()


def get_admin_otp_quota_status(admin_db: Session, principal_id: str) -> dict[str, Any]:
    """Enforce strict 5/hour and 10/day quotas per Owner Principal strictly inside Database 2."""
    now = datetime.now(timezone.utc)
    hourly_limit = int(current_app.config.get("OTP_HOURLY_LIMIT_PER_EMAIL", 5))
    daily_limit = int(current_app.config.get("OTP_DAILY_LIMIT_PER_EMAIL", 10))
    hour_ago_iso = _fmt_iso(now - timedelta(hours=1))
    today_prefix = now.strftime("%Y-%m-%d")

    hour_rows = (
        admin_db.execute(
            text(
                """
                SELECT created_at FROM admin_otp_records
                WHERE owner_principal_id = :pid
                  AND delivery_status = 'smtp_accepted'
                  AND created_at >= :hour_ago
                ORDER BY created_at ASC
                """
            ),
            {"pid": principal_id, "hour_ago": hour_ago_iso},
        )
        .scalars()
        .all()
    )
    hourly_count = len(hour_rows)
    hourly_retry_sec = 0
    if hourly_count >= hourly_limit and hour_rows:
        oldest = _parse_iso(str(hour_rows[0]))
        hourly_retry_sec = max(1, int((oldest + timedelta(hours=1) - now).total_seconds()))

    daily_count = int(
        admin_db.execute(
            text(
                """
                SELECT count(*) FROM admin_otp_records
                WHERE owner_principal_id = :pid
                  AND delivery_status = 'smtp_accepted'
                  AND created_at LIKE :today_prefix
                """
            ),
            {"pid": principal_id, "today_prefix": f"{today_prefix}%"},
        ).scalar_one()
        or 0
    )
    daily_retry_sec = 0
    if daily_count >= daily_limit:
        tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        daily_retry_sec = max(1, int((tomorrow - now).total_seconds()))

    return {
        "hourlyCount": hourly_count,
        "hourlyLimit": hourly_limit,
        "hourlyReached": hourly_count >= hourly_limit,
        "hourlyRetryAfterSeconds": hourly_retry_sec,
        "dailyCount": daily_count,
        "dailyLimit": daily_limit,
        "dailyReached": daily_count >= daily_limit,
        "dailyRetryAfterSeconds": daily_retry_sec,
    }


def send_admin_otp(admin_db: Session, owner: dict[str, Any], *, purpose: str = "owner_verification") -> dict[str, Any]:
    """Generate & transmit 6-digit Admin OTP strictly stored & rate-limited inside Database 2."""
    if purpose not in OWNER_OTP_PURPOSES:
        raise ApiError("INVALID_OTP_PURPOSE", "Unsupported Admin OTP purpose.", 400)
    cfg = current_app.config
    pid = owner["ownerPrincipalId"]
    norm_email = _normalize_email(owner["email"])
    email_mac = compute_owner_hmac("email", norm_email)
    otp_len = int(cfg.get("OTP_LENGTH", 6))
    expiry_min = int(cfg.get("OTP_EXPIRY_MINUTES", 5))
    cooldown_sec = int(cfg.get("OTP_RESEND_COOLDOWN", 60))
    max_attempts = int(cfg.get("OTP_MAX_ATTEMPTS", 5))
    now = datetime.now(timezone.utc)
    ip_addr = request.remote_addr if request else None

    latest = admin_db.execute(
        text(
            """
            SELECT id, resend_available_at FROM admin_otp_records
            WHERE owner_principal_id = :pid
              AND delivery_status = 'smtp_accepted'
            ORDER BY id DESC
            LIMIT 1
            """
        ),
        {"pid": pid},
    ).mappings().one_or_none()
    if latest is not None:
        resend_dt = _parse_iso(str(latest["resend_available_at"]))
        if resend_dt > now:
            wait_sec = max(1, int((resend_dt - now).total_seconds()))
            raise ApiError(
                "OTP_COOLDOWN",
                f"Please wait {wait_sec} seconds before requesting a new OTP.",
                429,
                details={"retryAfterSeconds": wait_sec},
            )

    quota = get_admin_otp_quota_status(admin_db, pid)
    if quota["dailyReached"]:
        retry_sec = int(quota["dailyRetryAfterSeconds"])
        raise ApiError(
            "OTP_DAILY_LIMIT_REACHED",
            f"Daily limit of {quota['dailyLimit']} Owner OTP requests reached. Try again in {_format_wait_seconds(retry_sec)} or use your Owner Recovery Questions.",
            429,
            details={"dailyLimitReached": True, "retryAfterSeconds": retry_sec},
        )
    if quota["hourlyReached"]:
        retry_sec = int(quota["hourlyRetryAfterSeconds"])
        raise ApiError(
            "OTP_HOURLY_LIMIT_REACHED",
            f"Hourly limit of {quota['hourlyLimit']} Owner OTP requests reached. Next request available in {_format_wait_seconds(retry_sec)}.",
            429,
            details={"hourlyLimitReached": True, "retryAfterSeconds": retry_sec},
        )

    raw_otp = generate_secure_otp(otp_len)
    otp_digest = hash_otp(raw_otp, norm_email, purpose, cfg["SECRET_KEY"])
    now_iso = _fmt_iso(now)
    expires_at = _fmt_iso(now + timedelta(minutes=expiry_min))
    resend_at = _fmt_iso(now + timedelta(seconds=cooldown_sec))

    admin_db.execute(
        text(
            """
            INSERT INTO admin_otp_records (
                owner_principal_id, email_hmac, email_masked, purpose, otp_hash,
                attempts, max_attempts, status, expires_at, resend_available_at,
                delivery_status, request_ip, created_at
            )
            VALUES (
                :pid, :em_mac, :em_mask, :purpose, :otp_hash,
                0, :max_att, 'pending', :exp, :resend,
                'queued', :ip, :now
            )
            """
        ),
        {
            "pid": pid,
            "em_mac": email_mac,
            "em_mask": _mask_email(norm_email),
            "purpose": purpose,
            "otp_hash": otp_digest,
            "max_att": max_attempts,
            "exp": expires_at,
            "resend": resend_at,
            "ip": ip_addr,
            "now": now_iso,
        },
    )
    otp_id = int(admin_db.execute(text("SELECT last_insert_rowid()")).scalar_one())

    try:
        send_otp_via_brevo_smtp(recipient_email=norm_email, otp_code=raw_otp, purpose=purpose)
    except ApiError as exc:
        admin_db.execute(
            text(
                """
                UPDATE admin_otp_records
                SET delivery_status = 'failed', status = 'invalidated', smtp_error_code = :code
                WHERE id = :oid
                """
            ),
            {"code": exc.code, "oid": otp_id},
        )
        _record_admin_audit(
            admin_db,
            principal_id=pid,
            customer_id=owner["customerId"],
            action="owner_otp_delivery_failed",
            entity_type="admin_otp_records",
            entity_id=str(otp_id),
            metadata={"purpose": purpose, "error": exc.code},
        )
        admin_db.commit()
        raise

    admin_db.execute(
        text(
            """
            UPDATE admin_otp_records
            SET status = 'invalidated'
            WHERE owner_principal_id = :pid
              AND status = 'pending'
              AND id != :oid
            """
        ),
        {"pid": pid, "oid": otp_id},
    )
    admin_db.execute(
        text("UPDATE admin_otp_records SET delivery_status = 'smtp_accepted' WHERE id = :oid"),
        {"oid": otp_id},
    )
    _record_admin_audit(
        admin_db,
        principal_id=pid,
        customer_id=owner["customerId"],
        action="owner_otp_sent_smtp",
        entity_type="admin_otp_records",
        entity_id=str(otp_id),
        metadata={"purpose": purpose},
    )
    admin_db.commit()
    return {
        "status": "smtp_accepted",
        "message": "OTP Sent Successfully via Brevo SMTP (check inbox/spam).",
        "expiresInSeconds": expiry_min * 60,
        "resendCooldownSeconds": cooldown_sec,
        "dailyLimitReached": False,
    }


def _issue_admin_session(
    admin_db: Session,
    owner: dict[str, Any],
    *,
    auth_level: str = "full",
    ttl_minutes: int = 10,
) -> str:
    raw_token = generate_opaque_token(32)
    expires_at = _fmt_iso(datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes))
    admin_db.execute(
        text(
            """
            UPDATE owner_verification_sessions
            SET revoked_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE owner_principal_id = :pid AND revoked_at IS NULL
            """
        ),
        {"pid": owner["ownerPrincipalId"]},
    )
    admin_db.execute(
        text(
            """
            INSERT INTO owner_verification_sessions (
                owner_principal_id, mapped_customer_id, token_hash, auth_level, expires_at
            )
            VALUES (:pid, :cid, :hash, :level, :exp)
            """
        ),
        {
            "pid": owner["ownerPrincipalId"],
            "cid": owner["customerId"],
            "hash": digest_token(raw_token),
            "level": auth_level,
            "exp": expires_at,
        },
    )
    return raw_token


def verify_admin_otp_and_issue_session(
    admin_db: Session,
    owner: dict[str, Any],
    *,
    otp: str,
    purpose: str = "owner_verification",
) -> dict[str, Any]:
    """Verify Owner OTP in Database 2, log attempt, and issue short-lived Admin session."""
    pid = owner["ownerPrincipalId"]
    norm_email = _normalize_email(owner["email"])
    now = datetime.now(timezone.utc)

    latest = admin_db.execute(
        text(
            """
            SELECT id, purpose, otp_hash, attempts, max_attempts, status, expires_at
            FROM admin_otp_records
            WHERE owner_principal_id = :pid
              AND delivery_status = 'smtp_accepted'
            ORDER BY id DESC
            LIMIT 1
            """
        ),
        {"pid": pid},
    ).mappings().one_or_none()

    def _log_failure(code: str, msg: str, status_code: int, details: dict[str, Any] | None = None) -> None:
        admin_db.execute(
            text(
                """
                INSERT INTO owner_verification_attempts (owner_principal_id, mapped_customer_id, method, succeeded, ip_address)
                VALUES (:pid, :cid, 'email_otp', 0, :ip)
                """
            ),
            {
                "pid": pid,
                "cid": owner["customerId"],
                "ip": request.remote_addr if request else None,
            },
        )
        _record_admin_audit(
            admin_db,
            principal_id=pid,
            customer_id=owner["customerId"],
            action="owner_verification_failed",
            entity_type="admin_otp_records",
            entity_id=code,
            metadata={"purpose": purpose, "result": "failed"},
        )
        admin_db.commit()
        raise ApiError(code, msg, status_code, details=details)

    if latest is None or str(latest["purpose"]) != purpose:
        _log_failure("OTP_NOT_FOUND", "Invalid OTP: please request an owner verification OTP first.", 400)
    assert latest is not None
    oid = int(latest["id"])
    status = str(latest["status"])
    attempts = int(latest["attempts"])
    max_attempts = int(latest["max_attempts"])

    if status == "verified":
        _log_failure("OTP_REUSED", "Invalid OTP: this OTP has already been used.", 400)
    if status == "invalidated":
        _log_failure("OTP_INVALIDATED", "Invalid OTP: a newer OTP was requested.", 400)
    if status == "exhausted" or attempts >= max_attempts:
        admin_db.execute(
            text("UPDATE admin_otp_records SET status = 'exhausted' WHERE id = :oid"),
            {"oid": oid},
        )
        _log_failure("OTP_EXHAUSTED", "Maximum OTP verification attempts exceeded. Request a new OTP.", 429)
    if _parse_iso(str(latest["expires_at"])) <= now or status == "expired":
        admin_db.execute(
            text("UPDATE admin_otp_records SET status = 'expired' WHERE id = :oid"),
            {"oid": oid},
        )
        _log_failure("OTP_EXPIRED", "OTP Expired. Please request a new OTP.", 400)

    if not verify_otp(str(latest["otp_hash"]), otp.strip(), norm_email, purpose, current_app.config["SECRET_KEY"]):
        new_attempts = attempts + 1
        next_status = "exhausted" if new_attempts >= max_attempts else status
        admin_db.execute(
            text("UPDATE admin_otp_records SET attempts = :att, status = :st WHERE id = :oid"),
            {"att": new_attempts, "st": next_status, "oid": oid},
        )
        remaining = max(0, max_attempts - new_attempts)
        _log_failure(
            "INVALID_OTP",
            f"Invalid OTP. {remaining} attempt(s) remaining.",
            400,
            details={"attemptsRemaining": remaining},
        )

    verified_at = _fmt_iso(now)
    admin_db.execute(
        text("UPDATE admin_otp_records SET status = 'verified', verified_at = :va WHERE id = :oid"),
        {"va": verified_at, "oid": oid},
    )
    raw_token = _issue_admin_session(admin_db, owner, auth_level="full", ttl_minutes=10)
    admin_db.execute(
        text(
            """
            INSERT INTO owner_verification_attempts (owner_principal_id, mapped_customer_id, method, succeeded, ip_address)
            VALUES (:pid, :cid, 'email_otp', 1, :ip)
            """
        ),
        {
            "pid": pid,
            "cid": owner["customerId"],
            "ip": request.remote_addr if request else None,
        },
    )
    _record_admin_audit(
        admin_db,
        principal_id=pid,
        customer_id=owner["customerId"],
        action="owner_verification_succeeded",
        entity_type="admin_otp_records",
        entity_id=str(oid),
        metadata={"purpose": purpose, "result": "succeeded"},
    )
    admin_db.commit()
    return {
        "verified": True,
        "verifiedAt": verified_at,
        "ownerSessionToken": raw_token,
        "provisioned": owner["provisioned"],
        "setupRequired": owner["setupRequired"],
        "message": "Email OTP Verified Successfully.",
    }


def provision_owner(
    cust_db: Session,
    admin_db: Session,
    owner: dict[str, Any],
    *,
    approve_provisioning: bool,
    bootstrap_secret: str | None = None,
) -> dict[str, Any]:
    """One-time atomic Owner activation in Database 2 linked to verified Customer DB1 identity."""
    if approve_provisioning is not True:
        raise ApiError(
            "PROVISION_APPROVAL_REQUIRED",
            "Explicit owner provisioning confirmation is required.",
            400,
        )

    row = admin_db.execute(
        text("SELECT id, status, bootstrap_secret_hash, owner_principal_id FROM owner_identity WHERE id = 1")
    ).mappings().one_or_none()
    if row is None:
        raise ApiError("OWNER_NOT_PROVISIONED", "Run terminal Owner Setup before provisioning.", 403)
    if str(row["status"]) == "REVOKED":
        raise ApiError("OWNER_REVOKED", "Owner privilege has been revoked.", 403)
    if str(row["status"]) == "ACTIVE":
        raise ApiError("OWNER_ALREADY_PROVISIONED", "Owner identity is already provisioned.", 409)
    if str(row["status"]) != "pending_provisioning":
        raise ApiError("OWNER_PROVISIONING_INVALID", "Owner identity cannot be provisioned in its current state.", 403)

    stored_boot_hash = str(row["bootstrap_secret_hash"])
    if stored_boot_hash != _ENV_BRIDGE_NO_BOOTSTRAP:
        boot_bucket = f"owner_boot:{row['owner_principal_id']}"
        _check_admin_rate_limit(
            admin_db,
            boot_bucket,
            max_attempts=5,
            window_seconds=900,
            lockout_seconds=900,
            error_message="Too many incorrect Owner Bootstrap Secret attempts. Try again in 15 minutes.",
        )
        admin_db.flush()
        candidate_secret = (bootstrap_secret or "").strip()
        if not candidate_secret or not verify_password(stored_boot_hash, candidate_secret):
            admin_db.execute(
                text(
                    """
                    INSERT INTO owner_verification_attempts (owner_principal_id, mapped_customer_id, method, succeeded, ip_address)
                    VALUES (:pid, :cid, 'bootstrap_secret', 0, :ip)
                    """
                ),
                {
                    "pid": owner["ownerPrincipalId"],
                    "cid": owner["customerId"],
                    "ip": request.remote_addr if request else None,
                },
            )
            admin_db.commit()
            raise ApiError(
                "OWNER_PROVISIONING_INVALID",
                "Owner provisioning verification failed.",
                403,
            )
        _reset_admin_rate_limit(admin_db, boot_bucket)

    now_iso = _fmt_iso(datetime.now(timezone.utc))
    try:
        res_upd = admin_db.execute(
            text(
                """
                UPDATE owner_identity
                SET mapped_customer_id = :cid,
                    mapped_customer_code = :ccode,
                    status = 'ACTIVE',
                    provisioned_at = :now,
                    updated_at = :now
                WHERE id = 1
                  AND status = 'pending_provisioning'
                """
            ),
            {
                "cid": owner["customerId"],
                "ccode": owner["customerCode"],
                "now": now_iso,
            },
        )
        if int(res_upd.rowcount or 0) != 1:
            raise ApiError("OWNER_PROVISIONING_INVALID", "Owner identity could not be activated.", 409)
        _record_admin_audit(
            admin_db,
            principal_id=owner["ownerPrincipalId"],
            customer_id=owner["customerId"],
            action="owner_provisioned",
            entity_type="owner_identity",
            entity_id="1",
            metadata={"ownerPrincipalId": owner["ownerPrincipalId"]},
        )
        admin_db.commit()
    except Exception:
        admin_db.rollback()
        raise

    # Read back securely from Database 2 to confirm persistence
    refreshed = require_eligible_owner(cust_db, admin_db, type("_C", (), {"id": owner["customerId"]})(), allow_setup=False)
    if not refreshed["provisioned"]:
        raise ApiError("OWNER_PROVISION_VERIFY_FAILED", "Provisioned owner read-back failed.", 500)
    return {
        "provisioned": True,
        "setupRequired": False,
        "owner": refreshed,
    }


def get_owner_recovery_options(admin_db: Session, owner: dict[str, Any]) -> dict[str, Any]:
    """Unlock DB2 Owner recovery questions ONLY after daily Admin OTP limit (10/day) is exhausted."""
    pid = owner["ownerPrincipalId"]
    quota = get_admin_otp_quota_status(admin_db, pid)
    q_rows = admin_db.execute(
        text(
            """
            SELECT question_number, question_text
            FROM owner_recovery_questions
            WHERE owner_principal_id = :pid
            ORDER BY question_number ASC
            """
        ),
        {"pid": pid},
    ).mappings().all()
    has_q = len(q_rows) == 3
    unlocked = bool(quota["dailyReached"] and has_q and owner["bootstrapRequired"])
    return {
        "otpDailyLimitReached": bool(quota["dailyReached"]),
        "recoveryConfigured": has_q,
        "fallbackAvailable": unlocked,
        "questions": (
            [{"questionNumber": int(r["question_number"]), "questionText": str(r["question_text"])} for r in q_rows]
            if unlocked
            else []
        ),
    }


def verify_owner_recovery_step1(
    admin_db: Session,
    owner: dict[str, Any],
    *,
    answers: list[dict[str, Any]],
) -> dict[str, Any]:
    """Verify all 3 DB2 Owner Recovery Questions -> issue RESTRICTED step-1 token (never full Admin access)."""
    pid = owner["ownerPrincipalId"]
    quota = get_admin_otp_quota_status(admin_db, pid)
    if not quota["dailyReached"]:
        raise ApiError(
            "OTP_REQUIRED",
            "Owner recovery questions unlock only after the daily Email OTP quota is reached.",
            400,
        )

    _check_admin_rate_limit(
        admin_db,
        f"owner_rec:{pid}",
        max_attempts=5,
        window_seconds=1800,
        lockout_seconds=1800,
        error_message="Owner recovery locked for 30 minutes due to repeated incorrect answers.",
    )
    admin_db.flush()

    q_rows = admin_db.execute(
        text(
            """
            SELECT question_number, answer_hash
            FROM owner_recovery_questions
            WHERE owner_principal_id = :pid
            """
        ),
        {"pid": pid},
    ).mappings().all()
    by_q = {int(r["question_number"]): str(r["answer_hash"]) for r in q_rows}
    if len(by_q) != 3:
        raise ApiError("RECOVERY_NOT_CONFIGURED", "Owner recovery questions are not enrolled in Database 2.", 400)

    provided: dict[int, str] = {}
    for item in answers:
        if not isinstance(item, dict):
            raise ApiError(
                "RECOVERY_INCOMPLETE",
                "Each recovery answer must be an object with questionNumber and answer.",
                400,
            )
        try:
            qnum = int(item.get("questionNumber", 0))
        except (TypeError, ValueError) as exc:
            raise ApiError("RECOVERY_INCOMPLETE", "Invalid recovery questionNumber.", 400) from exc
        ans = str(item.get("answer") or "")
        provided[qnum] = ans
    if set(provided.keys()) != {1, 2, 3} or not all(
        verify_recovery_answer(by_q[qnum], provided[qnum]) for qnum in (1, 2, 3)
    ):
        admin_db.execute(
            text(
                """
                UPDATE owner_recovery_questions
                SET failed_attempts = failed_attempts + 1
                WHERE owner_principal_id = :pid
                """
            ),
            {"pid": pid},
        )
        admin_db.execute(
            text(
                """
                INSERT INTO owner_verification_attempts (owner_principal_id, mapped_customer_id, method, succeeded, ip_address)
                VALUES (:pid, :cid, 'recovery_questions', 0, :ip)
                """
            ),
            {"pid": pid, "cid": owner["customerId"], "ip": request.remote_addr if request else None},
        )
        _record_admin_audit(
            admin_db,
            principal_id=pid,
            customer_id=owner["customerId"],
            action="owner_recovery_questions_failed",
            entity_type="owner_recovery_questions",
            entity_id=pid,
        )
        admin_db.commit()
        raise ApiError("RECOVERY_ANSWERS_INVALID", "Owner recovery answers could not be verified.", 400)

    _reset_admin_rate_limit(admin_db, f"owner_rec:{pid}")
    admin_db.execute(
        text(
            """
            UPDATE owner_recovery_questions
            SET failed_attempts = 0, locked_until = NULL
            WHERE owner_principal_id = :pid
            """
        ),
        {"pid": pid},
    )
    step1_token = _issue_admin_session(admin_db, owner, auth_level="recovery_step1", ttl_minutes=5)
    admin_db.execute(
        text(
            """
            INSERT INTO owner_verification_attempts (owner_principal_id, mapped_customer_id, method, succeeded, ip_address)
            VALUES (:pid, :cid, 'recovery_questions', 1, :ip)
            """
        ),
        {"pid": pid, "cid": owner["customerId"], "ip": request.remote_addr if request else None},
    )
    _record_admin_audit(
        admin_db,
        principal_id=pid,
        customer_id=owner["customerId"],
        action="owner_recovery_step1_verified",
        entity_type="owner_recovery_questions",
        entity_id=pid,
    )
    admin_db.commit()
    return {
        "recoveryStep1Verified": True,
        "recoveryStepToken": step1_token,
        "message": "Recovery answers verified. Enter your Owner Bootstrap Secret to complete Admin verification.",
    }


def complete_owner_recovery_with_bootstrap(
    admin_db: Session,
    owner: dict[str, Any],
    *,
    recovery_step_token: str,
    bootstrap_secret: str,
) -> dict[str, Any]:
    """Require strong Bootstrap Secret in addition to restricted recovery step token before issuing full Admin session."""
    pid = owner["ownerPrincipalId"]
    if not recovery_step_token.strip():
        raise ApiError("OWNER_RECOVERY_STEP1_REQUIRED", "Complete recovery questions first.", 401)
    step_row = admin_db.execute(
        text(
            """
            SELECT id FROM owner_verification_sessions
            WHERE token_hash = :th
              AND owner_principal_id = :pid
              AND mapped_customer_id = :cid
              AND auth_level = 'recovery_step1'
              AND revoked_at IS NULL
              AND expires_at > strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            """
        ),
        {"th": digest_token(recovery_step_token.strip()), "pid": pid, "cid": owner["customerId"]},
    ).mappings().one_or_none()
    if step_row is None:
        raise ApiError("OWNER_RECOVERY_STEP1_INVALID", "Restricted recovery authorization is invalid or expired.", 401)

    boot_bucket = f"owner_boot:{pid}"
    _check_admin_rate_limit(
        admin_db,
        boot_bucket,
        max_attempts=5,
        window_seconds=900,
        lockout_seconds=900,
        error_message="Too many incorrect Owner Bootstrap Secret attempts. Try again in 15 minutes.",
    )
    admin_db.flush()

    ident = admin_db.execute(
        text("SELECT bootstrap_secret_hash FROM owner_identity WHERE id = 1")
    ).mappings().one()
    stored_boot = str(ident["bootstrap_secret_hash"])
    if stored_boot == _ENV_BRIDGE_NO_BOOTSTRAP or not verify_password(stored_boot, bootstrap_secret.strip()):
        admin_db.execute(
            text(
                """
                INSERT INTO owner_verification_attempts (owner_principal_id, mapped_customer_id, method, succeeded, ip_address)
                VALUES (:pid, :cid, 'bootstrap_secret', 0, :ip)
                """
            ),
            {"pid": pid, "cid": owner["customerId"], "ip": request.remote_addr if request else None},
        )
        admin_db.commit()
        raise ApiError("INVALID_BOOTSTRAP_SECRET", "Bootstrap authorization secret is incorrect.", 403)
    _reset_admin_rate_limit(admin_db, boot_bucket)

    full_token = _issue_admin_session(admin_db, owner, auth_level="full", ttl_minutes=10)
    admin_db.execute(
        text(
            """
            INSERT INTO owner_verification_attempts (owner_principal_id, mapped_customer_id, method, succeeded, ip_address)
            VALUES (:pid, :cid, 'bootstrap_secret', 1, :ip)
            """
        ),
        {"pid": pid, "cid": owner["customerId"], "ip": request.remote_addr if request else None},
    )
    _record_admin_audit(
        admin_db,
        principal_id=pid,
        customer_id=owner["customerId"],
        action="owner_recovery_completed",
        entity_type="owner_session",
        entity_id=pid,
    )
    admin_db.commit()
    return {
        "verified": True,
        "ownerSessionToken": full_token,
        "provisioned": owner["provisioned"],
        "setupRequired": owner["setupRequired"],
        "message": "Owner Recovery Verification Successful.",
    }


# ---------------------------------------------------------------------------
# Controlled Cross-Database Admin Read/Analytics/Export Operations
# ---------------------------------------------------------------------------

def get_admin_dashboard_summary(cust_db: Session, admin_db: Session) -> dict[str, Any]:
    summary = cust_db.execute(
        text(
            """
            SELECT
              (SELECT count(*) FROM customers) AS total_customers,
              (SELECT count(*) FROM customers WHERE is_active = 1) AS active_customers,
              (SELECT count(*) FROM customers WHERE is_active = 0) AS inactive_customers,
              (SELECT count(*) FROM customer_accounts) AS total_accounts,
              (SELECT count(*) FROM customer_accounts WHERE status = 'active') AS active_accounts,
              (SELECT coalesce(sum(balance_paise), 0) FROM customer_accounts) AS total_balance_paise,
              (SELECT count(*) FROM cards) AS total_cards,
              (SELECT count(*) FROM cards WHERE status = 'active') AS active_cards,
              (SELECT count(*) FROM cards WHERE status IN ('deactivated', 'blocked_pin')) AS deactivated_cards,
              (SELECT count(*) FROM cards WHERE status = 'blocked_pin') AS blocked_pin_cards,
              (SELECT count(*) FROM transactions) AS total_transactions,
              (SELECT count(*) FROM transactions WHERE tx_type = 'deposit') AS deposits_count,
              (SELECT coalesce(sum(amount_paise), 0) FROM transactions WHERE tx_type = 'deposit') AS deposits_paise,
              (SELECT count(*) FROM transactions WHERE tx_type = 'withdrawal') AS withdrawals_count,
              (SELECT coalesce(sum(amount_paise), 0) FROM transactions WHERE tx_type = 'withdrawal') AS withdrawals_paise,
              (SELECT count(*) FROM transactions WHERE tx_type IN ('atm_deposit', 'atm_withdrawal')) AS atm_transactions_count,
              (SELECT coalesce(sum(amount_paise), 0) FROM transactions WHERE tx_type IN ('atm_deposit', 'atm_withdrawal')) AS atm_transactions_paise,
              (SELECT count(*) FROM transactions WHERE tx_type = 'transfer_sent') AS money_transfers_count,
              (SELECT coalesce(sum(amount_paise), 0) FROM transactions WHERE tx_type = 'transfer_sent') AS money_transfers_paise,
              (SELECT coalesce(sum(CASE WHEN tx_type != 'transfer_received' THEN amount_paise ELSE 0 END), 0) FROM transactions) AS total_transaction_volume_paise,
              (SELECT count(*) FROM ai_conversations) AS ai_usage,
              (SELECT count(*) FROM ai_messages) AS ai_messages_count,
              (SELECT count(*) FROM ai_documents) AS ai_documents_count,
              (SELECT count(*) FROM support_requests) AS support_requests_total,
              (SELECT count(*) FROM support_requests WHERE status IN ('open', 'in_review')) AS support_requests_open,
              (SELECT count(*) FROM notifications WHERE event_type = 'security_warning') AS security_alerts_count
            """
        )
    ).mappings().one()
    data = dict(summary)
    data["databaseDiagnostics"] = get_dual_database_diagnostics(cust_db, admin_db)
    return data


def list_admin_customers(cust_db: Session, *, search: str = "", status_filter: str = "") -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: dict[str, Any] = {}
    if status_filter == "active":
        clauses.append("c.is_active = 1")
    elif status_filter == "inactive":
        clauses.append("c.is_active = 0")
    if search:
        clauses.append(
            """(
                lower(c.customer_code) LIKE :search
                OR lower(c.email) LIKE :search
                OR lower(p.first_name || ' ' || coalesce(p.middle_name || ' ', '') || p.last_name) LIKE :search
                OR coalesce(a.account_number, '') LIKE :search
                OR lower(coalesce(a.mock_ifsc_code, '')) LIKE :search
            )"""
        )
        params["search"] = f"%{search.strip().lower()}%"

    rows = cust_db.execute(
        text(
            f"""
            SELECT c.id, c.customer_code, c.email, c.is_active, c.created_at,
                   p.first_name, p.middle_name, p.last_name, p.date_of_birth, p.mobile_number,
                   a.account_number, a.mock_ifsc_code, a.balance_paise, a.status
            FROM customers c
            JOIN customer_profiles p ON p.customer_id = c.id
            LEFT JOIN customer_accounts a ON a.customer_id = c.id
            WHERE {' AND '.join(clauses)}
            ORDER BY c.created_at DESC
            """
        ),
        params,
    ).mappings().all()
    return [dict(r) for r in rows]


def get_admin_customer_detail(cust_db: Session, customer_id: int) -> dict[str, Any]:
    row = cust_db.execute(
        text(
            """
            SELECT c.id, c.customer_code, c.email, c.email_verified, c.is_active, c.created_at,
                   p.first_name, p.middle_name, p.last_name, p.gender,
                   p.date_of_birth, p.mobile_number,
                   a.id AS account_id, a.account_number, a.mock_ifsc_code,
                   a.balance_paise, a.status AS account_status
            FROM customers c
            JOIN customer_profiles p ON p.customer_id = c.id
            LEFT JOIN customer_accounts a ON a.customer_id = c.id
            WHERE c.id = :cid
            """
        ),
        {"cid": customer_id},
    ).mappings().one_or_none()
    if row is None:
        raise ApiError("CUSTOMER_NOT_FOUND", "Customer was not found.", 404)
    transactions = cust_db.execute(
        text(
            """
            SELECT transaction_uid, tx_type, direction, amount_paise,
                   status, channel, value_date, created_at
            FROM transactions
            WHERE customer_id = :cid
            ORDER BY created_at DESC
            LIMIT 100
            """
        ),
        {"cid": customer_id},
    ).mappings().all()
    cards = cust_db.execute(
        text(
            """
            SELECT card_uid, card_category, masked_number, status,
                   consecutive_pin_failures, daily_limit_paise, created_at
            FROM cards
            WHERE customer_id = :cid
            ORDER BY created_at DESC
            """
        ),
        {"cid": customer_id},
    ).mappings().all()
    ai_usage = cust_db.execute(
        text("SELECT count(*) FROM ai_conversations WHERE customer_id = :cid"),
        {"cid": customer_id},
    ).scalar_one()
    customer_dict = dict(row)
    customer_dict["age"] = _compute_age(customer_dict.get("date_of_birth"))
    return {
        "customer": customer_dict,
        "transactions": [dict(item) for item in transactions],
        "cards": [dict(item) for item in cards],
        "aiConversationCount": int(ai_usage),
    }


def build_transaction_filters(args: Any) -> tuple[str, dict[str, Any]]:
    search = (args.get("search") or "").strip().lower()
    tx_type = (args.get("txType") or "").strip().lower()
    status_filter = (args.get("status") or "").strip().lower()
    date_from = (args.get("dateFrom") or "").strip()
    date_to = (args.get("dateTo") or "").strip()

    clauses = ["1 = 1"]
    params: dict[str, Any] = {}
    if tx_type and tx_type in ALLOWED_TX_TYPES:
        clauses.append("t.tx_type = :tx_type")
        params["tx_type"] = tx_type
    if status_filter:
        clauses.append("lower(t.status) = :status_filter")
        params["status_filter"] = status_filter
    if date_from:
        clauses.append("t.value_date >= :date_from")
        params["date_from"] = date_from
    if date_to:
        clauses.append("t.value_date <= :date_to")
        params["date_to"] = date_to
    if search:
        clauses.append(
            """(
                lower(t.transaction_uid) LIKE :search
                OR lower(coalesce(sender.account_number, '')) LIKE :search
                OR lower(coalesce(t.counterparty_account_number, '')) LIKE :search
                OR lower(coalesce(t.counterparty_name, '')) LIKE :search
            )"""
        )
        params["search"] = f"%{search}%"
    return " AND ".join(clauses), params


def list_admin_transactions(
    cust_db: Session,
    args: Any,
    *,
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    where_sql, params = build_transaction_filters(args)
    total = int(
        cust_db.execute(
            text(
                f"""
                SELECT count(*)
                FROM transactions t
                LEFT JOIN customer_accounts sender ON sender.id = t.account_id
                WHERE {where_sql}
                """
            ),
            params,
        ).scalar_one()
        or 0
    )
    rows = cust_db.execute(
        text(
            f"""
            SELECT t.transaction_uid, t.tx_type, t.direction, t.amount_paise,
                   t.status, t.channel, t.value_date, t.created_at,
                   sender.customer_id, sender.account_number,
                   t.counterparty_account_number, t.counterparty_name
            FROM transactions t
            LEFT JOIN customer_accounts sender ON sender.id = t.account_id
            WHERE {where_sql}
            ORDER BY t.created_at DESC
            LIMIT :limit OFFSET :offset
            """
        ),
        {**params, "limit": max(1, min(limit, 1000)), "offset": max(0, offset)},
    ).mappings().all()
    return {"items": [dict(r) for r in rows], "total": total}


def get_admin_analytics(cust_db: Session, period: str) -> dict[str, Any]:
    if period not in {"daily", "monthly", "yearly"}:
        raise ApiError("INVALID_REPORT_PERIOD", "Period must be daily, monthly or yearly.", 400)
    fmt = {"daily": "%Y-%m-%d", "monthly": "%Y-%m", "yearly": "%Y"}[period]
    tx_rows = cust_db.execute(
        text(
            """
            SELECT strftime(:fmt, created_at) AS period,
                   count(*) AS transaction_count,
                   coalesce(sum(CASE WHEN direction='credit' THEN amount_paise ELSE 0 END), 0) AS credit_paise,
                   coalesce(sum(CASE WHEN direction='debit' THEN amount_paise ELSE 0 END), 0) AS debit_paise
            FROM transactions
            GROUP BY strftime(:fmt, created_at)
            ORDER BY period DESC
            """
        ),
        {"fmt": fmt},
    ).mappings().all()
    reg_rows = cust_db.execute(
        text(
            """
            SELECT strftime(:fmt, created_at) AS period, count(*) AS customer_count
            FROM customers
            GROUP BY strftime(:fmt, created_at)
            ORDER BY period DESC
            """
        ),
        {"fmt": fmt},
    ).mappings().all()
    return {
        "period": period,
        "transactions": [dict(r) for r in tx_rows],
        "registrations": [dict(r) for r in reg_rows],
    }


def list_admin_support_requests(cust_db: Session, *, limit: int = 200) -> list[dict[str, Any]]:
    rows = cust_db.execute(
        text(
            """
            SELECT sr.request_uid, sr.customer_id, c.customer_code, sr.category,
                   sr.subject, sr.status, sr.created_at, sr.updated_at
            FROM support_requests sr
            JOIN customers c ON c.id = sr.customer_id
            ORDER BY sr.created_at DESC
            LIMIT :limit
            """
        ),
        {"limit": max(1, min(limit, 500))},
    ).mappings().all()
    return [dict(r) for r in rows]


def list_platform_audit_logs(cust_db: Session, *, limit: int = 200) -> list[dict[str, Any]]:
    rows = cust_db.execute(
        text(
            """
            SELECT id, customer_id, actor_type, action, entity_type, entity_id,
                   metadata_json, ip_address, created_at
            FROM audit_logs
            ORDER BY created_at DESC
            LIMIT :limit
            """
        ),
        {"limit": max(1, min(limit, 500))},
    ).mappings().all()
    return [dict(r) for r in rows]


def list_owner_audit_logs(admin_db: Session, principal_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
    rows = admin_db.execute(
        text(
            """
            SELECT id, owner_principal_id, mapped_customer_id AS customer_id, action,
                   entity_type, entity_id, metadata_json, ip_address, created_at
            FROM owner_audit_logs
            WHERE owner_principal_id = :pid
            ORDER BY created_at DESC
            LIMIT :limit
            """
        ),
        {"pid": principal_id, "limit": max(1, min(limit, 500))},
    ).mappings().all()
    return [dict(r) for r in rows]


def export_admin_csv(
    cust_db: Session,
    admin_db: Session,
    owner: dict[str, Any],
    *,
    report_type: str,
    args: Any,
) -> tuple[str, str]:
    """Generate formula-injection-safe CSV export and record audit log strictly in Database 2."""
    norm_type = (report_type or "customers").strip().lower()
    if norm_type == "transactions":
        rows = list_admin_transactions(cust_db, args, limit=1000)["items"]
        fieldnames = [
            "transaction_uid",
            "tx_type",
            "direction",
            "amount_paise",
            "status",
            "channel",
            "value_date",
            "created_at",
            "account_number",
            "counterparty_account_number",
            "counterparty_name",
        ]
    elif norm_type == "analytics":
        period = (args.get("period") or "monthly").strip().lower()
        ana = get_admin_analytics(cust_db, period if period in {"daily", "monthly", "yearly"} else "monthly")
        reg_map = {str(r["period"]): int(r["customer_count"]) for r in ana["registrations"]}
        tx_map = {str(r["period"]): r for r in ana["transactions"]}
        all_periods = sorted(set(tx_map.keys()) | set(reg_map.keys()), reverse=True)
        rows = [
            {
                "period": p,
                "transaction_count": int(tx_map.get(p, {}).get("transaction_count", 0)),
                "credit_paise": int(tx_map.get(p, {}).get("credit_paise", 0)),
                "debit_paise": int(tx_map.get(p, {}).get("debit_paise", 0)),
                "customer_registrations": int(reg_map.get(p, 0)),
            }
            for p in all_periods
        ]
        fieldnames = ["period", "transaction_count", "credit_paise", "debit_paise", "customer_registrations"]
    elif norm_type == "audit":
        rows = list_owner_audit_logs(admin_db, owner["ownerPrincipalId"], limit=1000)
        fieldnames = ["id", "owner_principal_id", "customer_id", "action", "entity_type", "entity_id", "metadata_json", "ip_address", "created_at"]
    elif norm_type == "platform_audit":
        rows = list_platform_audit_logs(cust_db, limit=500)
        fieldnames = ["id", "customer_id", "actor_type", "action", "entity_type", "entity_id", "metadata_json", "ip_address", "created_at"]
    elif norm_type == "support_requests":
        rows = list_admin_support_requests(cust_db, limit=500)
        fieldnames = ["request_uid", "customer_code", "category", "subject", "status", "created_at", "updated_at"]
    else:
        norm_type = "customers"
        rows = list_admin_customers(
            cust_db,
            search=(args.get("search") or ""),
            status_filter=(args.get("status") or ""),
        )
        fieldnames = [
            "customer_code",
            "email",
            "is_active",
            "created_at",
            "first_name",
            "middle_name",
            "last_name",
            "date_of_birth",
            "mobile_number",
            "account_number",
            "mock_ifsc_code",
            "balance_paise",
            "status",
        ]

    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: _sanitize_csv_cell(row.get(k)) for k in fieldnames})

    _record_admin_audit(
        admin_db,
        principal_id=owner["ownerPrincipalId"],
        customer_id=owner["customerId"],
        action="owner_report_export",
        entity_type=norm_type,
        entity_id=norm_type,
        metadata={"filtersApplied": sorted(args.keys())},
    )
    admin_db.commit()
    return output.getvalue(), f"mockstra_{norm_type}.csv"
