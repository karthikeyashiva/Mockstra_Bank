"""Approval-gated Database 2 OWNER_ENCRYPTION_KEY verification, rotation, and rollback utility.

Re-encrypts ``owner_identity.{full_name_enc, email_enc, dob_enc}`` and recomputes
``owner_identity.{full_name_hmac, email_hmac, dob_hmac}`` plus ``admin_otp_records.email_hmac``
inside an atomic SQLite ``BEGIN IMMEDIATE`` transaction after creating a verified online backup.

NEVER logs, prints, or persists encryption keys, HMAC secrets, or decrypted Owner PII.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from scripts.sqlite_backup import (  # noqa: E402
    backup_sqlite_database,
    restore_sqlite_database,
    verify_sqlite_database,
)

_HKDF_SALT = b"mockstra-owner-db2-salt"
_HKDF_ENC_INFO = b"mockstra-owner-aes256gcm-v1"
_HKDF_MAC_INFO = b"mockstra-owner-hmac-v1"
_AES_GCM_AAD = b"mockstra-db2-owner"

_ROTATE_CONFIRM_PHRASE = "ROTATE-DB2-OWNER-KEY"
_ROLLBACK_CONFIRM_PHRASE = "ROLLBACK-DB2-OWNER-KEY"


def _fmt_iso_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _normalize_name(raw_name: str) -> str:
    return " ".join(raw_name.strip().split()).lower()


def _normalize_email(raw_email: str) -> str:
    return raw_email.strip().lower()


def _is_placeholder_key(raw_key: str) -> bool:
    cleaned = raw_key.strip()
    return (
        not cleaned
        or cleaned.startswith("REPLACE_WITH_")
        or cleaned.startswith("CHANGE_TO_")
    )


def _derive_keys(master_key: str) -> tuple[bytes, bytes]:
    """Derive 256-bit AES-GCM and HMAC-SHA256 keys matching owner_service._derive_owner_keys()."""
    ikm = master_key.strip().encode("utf-8")
    enc_key = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_HKDF_SALT,
        info=_HKDF_ENC_INFO,
    ).derive(ikm)
    mac_key = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_HKDF_SALT,
        info=_HKDF_MAC_INFO,
    ).derive(ikm)
    return enc_key, mac_key


def _encrypt_with_enc_key(enc_key: bytes, plaintext: str) -> str:
    nonce = secrets.token_bytes(12)
    ct = AESGCM(enc_key).encrypt(nonce, plaintext.encode("utf-8"), _AES_GCM_AAD)
    return "v1:" + base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def _decrypt_with_enc_key(enc_key: bytes, ciphertext: str) -> str:
    if not ciphertext.startswith("v1:"):
        raise ValueError("Unsupported ciphertext version prefix.")
    blob = base64.urlsafe_b64decode(ciphertext[3:].encode("ascii"))
    if len(blob) < 29:
        raise ValueError("Malformed AES-GCM ciphertext payload.")
    nonce, ct = blob[:12], blob[12:]
    return AESGCM(enc_key).decrypt(nonce, ct, _AES_GCM_AAD).decode("utf-8")


def _hmac_with_mac_key(mac_key: bytes, field_name: str, canonical_value: str) -> str:
    msg = f"{field_name}:{canonical_value}".encode("utf-8")
    return hmac.new(mac_key, msg, hashlib.sha256).hexdigest()


def _open_readonly_sqlite(db_path: Path) -> sqlite3.Connection:
    """Open SQLite strictly read-only, using immutable=1 only when -wal is absent or 0 bytes."""
    wal_path = Path(f"{db_path}-wal")
    use_immutable = not wal_path.exists() or wal_path.stat().st_size == 0
    uri = db_path.resolve().as_uri() + ("?mode=ro&immutable=1" if use_immutable else "?mode=ro")
    conn = sqlite3.connect(uri, uri=True, timeout=10.0)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _validate_decrypted_owner_fields(full_name: str, email: str, dob: str) -> bool:
    clean_name = full_name.strip()
    clean_email = email.strip()
    clean_dob = dob.strip()
    if not clean_name or "@" not in clean_email or len(clean_dob) != 10:
        return False
    try:
        datetime.strptime(clean_dob, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def verify_db2_encryption(
    db_path: str | Path,
    *,
    key: str,
    rejected_key: str | None = None,
    customer_db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Read-only verification of DB2 integrity, AES-GCM decryption, HMACs, and optional DB1 match.

    Returns strictly boolean/count/non-secret metadata (zero PII, zero keys).
    """
    target = Path(db_path).resolve()
    if not target.exists() or target.stat().st_size == 0:
        raise FileNotFoundError(f"DB2 file is missing or empty: {target}")
    if _is_placeholder_key(key):
        raise ValueError("Verification key must be a non-empty, non-placeholder secret.")

    enc_key, mac_key = _derive_keys(key)
    rej_enc: bytes | None = None
    rej_mac: bytes | None = None
    if rejected_key and rejected_key.strip():
        rej_enc, rej_mac = _derive_keys(rejected_key)

    conn = _open_readonly_sqlite(target)
    try:
        integrity = str(conn.execute("PRAGMA integrity_check;").fetchone()[0])
        fk_violations = len(conn.execute("PRAGMA foreign_key_check;").fetchall())
        row = conn.execute(
            """
            SELECT owner_principal_id, mapped_customer_id, mapped_customer_code,
                   full_name_enc, email_enc, dob_enc,
                   full_name_hmac, email_hmac, dob_hmac, status
            FROM owner_identity
            WHERE id = 1
            """
        ).fetchone()
        if row is None:
            return {
                "path": str(target),
                "ok": False,
                "ownerPresent": False,
                "integrity": integrity,
                "foreignKeyViolations": fk_violations,
            }

        pid, mcid, mcode, fn_enc, em_enc, dob_enc, fn_hmac, em_hmac, dob_hmac, status = row
        dec_ok = False
        hmac_self_ok = False
        norm_fn = ""
        norm_em = ""
        norm_dob = ""
        try:
            fn_plain = _decrypt_with_enc_key(enc_key, str(fn_enc))
            em_plain = _decrypt_with_enc_key(enc_key, str(em_enc))
            dob_plain = _decrypt_with_enc_key(enc_key, str(dob_enc))
            dec_ok = _validate_decrypted_owner_fields(fn_plain, em_plain, dob_plain)
            norm_fn = _normalize_name(fn_plain)
            norm_em = _normalize_email(em_plain)
            norm_dob = dob_plain.strip()
            hmac_self_ok = (
                hmac.compare_digest(str(fn_hmac), _hmac_with_mac_key(mac_key, "full_name", norm_fn))
                and hmac.compare_digest(str(em_hmac), _hmac_with_mac_key(mac_key, "email", norm_em))
                and hmac.compare_digest(str(dob_hmac), _hmac_with_mac_key(mac_key, "dob", norm_dob))
            )
        except Exception:
            dec_ok = False
            hmac_self_ok = False

        otp_rows = conn.execute(
            "SELECT email_hmac FROM admin_otp_records WHERE owner_principal_id = ?",
            (pid,),
        ).fetchall()
        expected_em_mac = _hmac_with_mac_key(mac_key, "email", norm_em) if dec_ok else ""
        otp_all_match = dec_ok and all(
            hmac.compare_digest(str(r[0]), expected_em_mac) for r in otp_rows
        )

        rejected_dec_failed: bool | None = None
        rejected_hmac_failed: bool | None = None
        if rej_enc is not None and rej_mac is not None:
            all_failed = True
            for ct in (fn_enc, em_enc, dob_enc):
                try:
                    _decrypt_with_enc_key(rej_enc, str(ct))
                    all_failed = False
                except Exception:
                    pass
            rejected_dec_failed = all_failed
            if dec_ok:
                rej_hmac_any_match = (
                    hmac.compare_digest(str(fn_hmac), _hmac_with_mac_key(rej_mac, "full_name", norm_fn))
                    or hmac.compare_digest(str(em_hmac), _hmac_with_mac_key(rej_mac, "email", norm_em))
                    or hmac.compare_digest(str(dob_hmac), _hmac_with_mac_key(rej_mac, "dob", norm_dob))
                )
                rejected_hmac_failed = not rej_hmac_any_match
            else:
                rejected_hmac_failed = True

        customer_matched: bool | None = None
        if customer_db_path is not None and dec_ok:
            c1_path = Path(customer_db_path).resolve()
            if not c1_path.exists():
                raise FileNotFoundError(f"Customer DB1 file not found: {c1_path}")
            c1 = _open_readonly_sqlite(c1_path)
            try:
                if mcid is not None:
                    c1_row = c1.execute(
                        """
                        SELECT c.email, p.first_name, p.middle_name, p.last_name, p.date_of_birth
                        FROM customers c
                        JOIN customer_profiles p ON p.customer_id = c.id
                        WHERE c.id = ?
                        """,
                        (mcid,),
                    ).fetchone()
                elif mcode is not None:
                    c1_row = c1.execute(
                        """
                        SELECT c.email, p.first_name, p.middle_name, p.last_name, p.date_of_birth
                        FROM customers c
                        JOIN customer_profiles p ON p.customer_id = c.id
                        WHERE c.customer_code = ?
                        """,
                        (mcode,),
                    ).fetchone()
                else:
                    c1_row = c1.execute(
                        """
                        SELECT c.email, p.first_name, p.middle_name, p.last_name, p.date_of_birth
                        FROM customers c
                        JOIN customer_profiles p ON p.customer_id = c.id
                        WHERE lower(c.email) = ? AND c.email_verified = 1 AND c.is_active = 1
                        ORDER BY c.id ASC
                        LIMIT 1
                        """,
                        (norm_em,),
                    ).fetchone()

                if c1_row is not None:
                    c1_full = " ".join(
                        str(v).strip() for v in (c1_row[1], c1_row[2], c1_row[3]) if v and str(v).strip()
                    )
                    c1_norm_fn = _normalize_name(c1_full)
                    c1_norm_em = _normalize_email(str(c1_row[0]))
                    c1_norm_dob = str(c1_row[4]).strip()
                    customer_matched = (
                        norm_fn == c1_norm_fn
                        and norm_em == c1_norm_em
                        and norm_dob == c1_norm_dob
                        and hmac.compare_digest(str(fn_hmac), _hmac_with_mac_key(mac_key, "full_name", c1_norm_fn))
                        and hmac.compare_digest(str(em_hmac), _hmac_with_mac_key(mac_key, "email", c1_norm_em))
                        and hmac.compare_digest(str(dob_hmac), _hmac_with_mac_key(mac_key, "dob", c1_norm_dob))
                    )
                else:
                    customer_matched = False
            finally:
                c1.close()

        ok = (
            integrity.lower() == "ok"
            and fk_violations == 0
            and dec_ok
            and hmac_self_ok
            and otp_all_match
            and (rejected_dec_failed in (None, True))
            and (rejected_hmac_failed in (None, True))
            and (customer_matched in (None, True))
        )
        return {
            "path": str(target),
            "ok": ok,
            "ownerPresent": True,
            "ownerPrincipalId": str(pid),
            "status": str(status),
            "integrity": integrity,
            "foreignKeyViolations": fk_violations,
            "decryptionValidUtf8": dec_ok,
            "hmacSelfMatch": hmac_self_ok,
            "adminOtpCount": len(otp_rows),
            "adminOtpHmacsMatchOwner": otp_all_match,
            "rejectedKeyFailedDecryption": rejected_dec_failed,
            "rejectedKeyFailedHmac": rejected_hmac_failed,
            "customerRecordMatched": customer_matched,
        }
    finally:
        conn.close()


def rotate_owner_encryption_key(
    *,
    db_path: str | Path,
    old_key: str,
    new_key: str,
    backup_path: str | Path | None = None,
    customer_db_path: str | Path | None = None,
    min_key_length: int = 32,
    revoke_active_sessions: bool = True,
) -> dict[str, Any]:
    """Safely back up DB2, atomically re-encrypt Owner PII + recompute HMACs under new_key, and verify."""
    target = Path(db_path).resolve()
    if not target.exists() or target.stat().st_size == 0:
        raise FileNotFoundError(f"DB2 file is missing or empty: {target}")
    if _is_placeholder_key(old_key):
        raise ValueError("OLD_OWNER_ENCRYPTION_KEY cannot be blank or a placeholder.")
    if _is_placeholder_key(new_key):
        raise ValueError("NEW_OWNER_ENCRYPTION_KEY cannot be blank or a placeholder.")
    if old_key.strip() == new_key.strip():
        raise ValueError("NEW_OWNER_ENCRYPTION_KEY must differ from OLD_OWNER_ENCRYPTION_KEY.")
    if len(new_key.strip()) < min_key_length:
        raise ValueError(
            f"NEW_OWNER_ENCRYPTION_KEY must be at least {min_key_length} characters long."
        )

    pre_check = verify_db2_encryption(
        target,
        key=old_key,
        rejected_key=new_key,
        customer_db_path=customer_db_path,
    )
    if not pre_check["ownerPresent"]:
        raise RuntimeError("No owner_identity row (id=1) present in DB2; rotation aborted cleanly.")
    if not pre_check["ok"]:
        raise RuntimeError(f"Pre-rotation verification failed under old key: {pre_check}")

    if backup_path is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        resolved_backup = target.parent / "backups" / f"{target.stem}.pre-key-rotation-{stamp}{target.suffix}"
    else:
        resolved_backup = Path(backup_path).resolve()

    backup_report = backup_sqlite_database(target, resolved_backup)
    backup_sha256 = hashlib.sha256(resolved_backup.read_bytes()).hexdigest()
    backup_crypto_check = verify_db2_encryption(resolved_backup, key=old_key)
    if not backup_crypto_check["ok"]:
        raise RuntimeError(f"Verified backup failed cryptographic read-back check: {backup_crypto_check}")

    old_enc, old_mac = _derive_keys(old_key)
    new_enc, new_mac = _derive_keys(new_key)

    conn = sqlite3.connect(str(target), timeout=10.0)
    otp_updated = 0
    sessions_revoked = 0
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 10000;")
        conn.execute("BEGIN IMMEDIATE;")

        row = conn.execute(
            """
            SELECT owner_principal_id, mapped_customer_id,
                   full_name_enc, email_enc, dob_enc,
                   full_name_hmac, email_hmac, dob_hmac
            FROM owner_identity
            WHERE id = 1
            """
        ).fetchone()
        if row is None:
            raise RuntimeError("owner_identity row disappeared inside rotation transaction.")

        pid, mcid, fn_enc, em_enc, dob_enc, fn_hmac, em_hmac, dob_hmac = row
        fn_plain = _decrypt_with_enc_key(old_enc, str(fn_enc))
        em_plain = _decrypt_with_enc_key(old_enc, str(em_enc))
        dob_plain = _decrypt_with_enc_key(old_enc, str(dob_enc))
        if not _validate_decrypted_owner_fields(fn_plain, em_plain, dob_plain):
            raise RuntimeError("Decrypted DB2 Owner PII failed format validation.")

        norm_fn = _normalize_name(fn_plain)
        norm_em = _normalize_email(em_plain)
        norm_dob = dob_plain.strip()
        old_fn_mac = _hmac_with_mac_key(old_mac, "full_name", norm_fn)
        old_em_mac = _hmac_with_mac_key(old_mac, "email", norm_em)
        old_dob_mac = _hmac_with_mac_key(old_mac, "dob", norm_dob)
        if not (
            hmac.compare_digest(str(fn_hmac), old_fn_mac)
            and hmac.compare_digest(str(em_hmac), old_em_mac)
            and hmac.compare_digest(str(dob_hmac), old_dob_mac)
        ):
            raise RuntimeError("DB2 Owner HMAC mismatch under old key inside transaction.")

        new_fn_enc = _encrypt_with_enc_key(new_enc, fn_plain)
        new_em_enc = _encrypt_with_enc_key(new_enc, em_plain)
        new_dob_enc = _encrypt_with_enc_key(new_enc, dob_plain)
        new_fn_mac = _hmac_with_mac_key(new_mac, "full_name", norm_fn)
        new_em_mac = _hmac_with_mac_key(new_mac, "email", norm_em)
        new_dob_mac = _hmac_with_mac_key(new_mac, "dob", norm_dob)
        now_iso = _fmt_iso_utc()

        conn.execute(
            """
            UPDATE owner_identity
            SET full_name_enc = ?,
                email_enc = ?,
                dob_enc = ?,
                full_name_hmac = ?,
                email_hmac = ?,
                dob_hmac = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (new_fn_enc, new_em_enc, new_dob_enc, new_fn_mac, new_em_mac, new_dob_mac, now_iso),
        )

        otp_rows = conn.execute(
            "SELECT id, email_hmac FROM admin_otp_records WHERE owner_principal_id = ?",
            (pid,),
        ).fetchall()
        for oid, existing_otp_mac in otp_rows:
            if not hmac.compare_digest(str(existing_otp_mac), old_em_mac):
                raise RuntimeError(
                    f"admin_otp_records id={oid} email_hmac did not match current Owner email HMAC; aborting cleanly."
                )
        if otp_rows:
            cur = conn.execute(
                "UPDATE admin_otp_records SET email_hmac = ? WHERE owner_principal_id = ?",
                (new_em_mac, pid),
            )
            otp_updated = int(cur.rowcount or 0)

        if revoke_active_sessions:
            cur_sess = conn.execute(
                """
                UPDATE owner_verification_sessions
                SET revoked_at = ?
                WHERE owner_principal_id = ? AND revoked_at IS NULL
                """,
                (now_iso, pid),
            )
            sessions_revoked = int(cur_sess.rowcount or 0)

        conn.execute(
            """
            INSERT INTO owner_audit_logs (
                owner_principal_id, mapped_customer_id, action, entity_type, entity_id,
                metadata_json, ip_address, created_at
            )
            VALUES (?, ?, 'owner_encryption_key_rotated', 'owner_identity', '1', ?, 'local-cli', ?)
            """,
            (
                pid,
                mcid,
                json.dumps(
                    {
                        "otpRecordsUpdated": otp_updated,
                        "sessionsRevoked": sessions_revoked,
                        "backupSha256Prefix": backup_sha256[:16],
                    }
                ),
                now_iso,
            ),
        )

        fk_post = conn.execute("PRAGMA foreign_key_check;").fetchall()
        quick_post = str(conn.execute("PRAGMA quick_check;").fetchone()[0])
        if fk_post or quick_post.lower() != "ok":
            raise RuntimeError(f"Post-update SQLite check failed: fk={fk_post}, quick={quick_post}")

        conn.commit()
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);").fetchall()
        except sqlite3.Error:
            pass
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()

    post_check = verify_db2_encryption(
        target,
        key=new_key,
        rejected_key=old_key,
        customer_db_path=customer_db_path,
    )
    if not post_check["ok"]:
        raise RuntimeError(
            f"Post-commit read-back verification failed! Restore immediately from verified backup {resolved_backup}: {post_check}"
        )

    return {
        "ok": True,
        "dbPath": str(target),
        "backupPath": str(backup_report["backupPath"]),
        "backupSha256": backup_sha256,
        "ownerPrincipalId": post_check["ownerPrincipalId"],
        "otpRowsUpdated": otp_updated,
        "sessionsRevoked": sessions_revoked,
        "verification": post_check,
    }


def rollback_owner_encryption_key(
    *,
    db_path: str | Path,
    backup_path: str | Path,
    expected_key: str | None = None,
    rejected_key: str | None = None,
    customer_db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Restore DB2 atomically from a verified pre-rotation backup and confirm expected_key read-back."""
    target = Path(db_path).resolve()
    backup = Path(backup_path).resolve()

    backup_integrity = verify_sqlite_database(backup)
    if not backup_integrity["ok"]:
        raise RuntimeError(f"Backup failed integrity verification; rollback aborted: {backup_integrity}")

    if expected_key is not None:
        backup_crypto = verify_db2_encryption(
            backup,
            key=expected_key,
            rejected_key=rejected_key,
            customer_db_path=customer_db_path,
        )
        if not backup_crypto["ok"]:
            raise RuntimeError(f"Backup failed expected-key verification; rollback aborted: {backup_crypto}")

    restore_report = restore_sqlite_database(backup, target)
    conn = sqlite3.connect(str(target), timeout=10.0)
    try:
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);").fetchall()
        except sqlite3.Error:
            pass
    finally:
        conn.close()

    post_verify: dict[str, Any] | None = None
    if expected_key is not None:
        post_verify = verify_db2_encryption(
            target,
            key=expected_key,
            rejected_key=rejected_key,
            customer_db_path=customer_db_path,
        )
        if not post_verify["ok"]:
            raise RuntimeError(f"Post-rollback verification failed: {post_verify}")

    return {
        "ok": True,
        "dbPath": str(target),
        "restoredFrom": restore_report["restoredFrom"],
        "preRestoreBackup": restore_report.get("preRestoreBackup"),
        "integrity": restore_report["integrity"],
        "foreignKeyViolations": restore_report["foreignKeyViolations"],
        "verification": post_verify,
    }


def _resolve_secret_input(env_name: str, prompt_label: str) -> str:
    env_val = (os.getenv(env_name) or "").strip()
    if env_val:
        return env_val
    return getpass.getpass(f"{prompt_label} (input hidden): ").strip()


def _require_approval(provided_phrase: str | None, expected_phrase: str, action_label: str) -> None:
    if provided_phrase is not None:
        if provided_phrase.strip() != expected_phrase:
            raise ValueError(f"Confirmation mismatch for {action_label}; aborted with zero changes.")
        return
    print(f"\n[Approval Gate] {action_label}")
    print("Confirm that Flask/Waitress is STOPPED and you approve modifying the target DB2 file.")
    typed = input(f"Type exact confirmation '{expected_phrase}' to proceed: ").strip()
    if typed != expected_phrase:
        raise ValueError(f"Confirmation mismatch for {action_label}; aborted with zero changes.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Mockstra Bank approval-gated DB2 OWNER_ENCRYPTION_KEY verification, rotation & rollback tool."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_verify = sub.add_parser("verify", help="Read-only verification of DB2 Owner encryption & HMACs")
    p_verify.add_argument("--db", required=True, help="Explicit path to DB2 SQLite file")
    p_verify.add_argument("--customer-db", required=False, help="Optional read-only DB1 path for cross-check")
    p_verify.add_argument("--key-env", default="OWNER_ENCRYPTION_KEY", help="Env var holding key (or hidden prompt)")

    p_rotate = sub.add_parser("rotate", help="Approval-gated backup + atomic DB2 key rotation")
    p_rotate.add_argument("--db", required=True, help="Explicit path to DB2 SQLite file")
    p_rotate.add_argument("--backup-dest", required=False, help="Explicit verified backup destination path")
    p_rotate.add_argument("--customer-db", required=False, help="Optional read-only DB1 path for cross-check")
    p_rotate.add_argument("--old-key-env", default="OLD_OWNER_ENCRYPTION_KEY", help="Env var holding old key")
    p_rotate.add_argument("--new-key-env", default="NEW_OWNER_ENCRYPTION_KEY", help="Env var holding new key")
    p_rotate.add_argument("--confirm", required=False, help=f"Explicit approval phrase ({_ROTATE_CONFIRM_PHRASE})")

    p_rollback = sub.add_parser("rollback", help="Approval-gated DB2 rollback from verified backup")
    p_rollback.add_argument("--db", required=True, help="Explicit path to DB2 SQLite file")
    p_rollback.add_argument("--backup", required=True, help="Explicit path to verified pre-rotation backup")
    p_rollback.add_argument("--customer-db", required=False, help="Optional read-only DB1 path for cross-check")
    p_rollback.add_argument("--expected-key-env", default="OLD_OWNER_ENCRYPTION_KEY", help="Env var holding restored key")
    p_rollback.add_argument("--rejected-key-env", required=False, help="Optional env var of rotated key to prove rejection")
    p_rollback.add_argument("--confirm", required=False, help=f"Explicit approval phrase ({_ROLLBACK_CONFIRM_PHRASE})")

    args = parser.parse_args(argv)
    if args.command == "verify":
        key = _resolve_secret_input(args.key_env, f"Enter {args.key_env}")
        res = verify_db2_encryption(
            args.db,
            key=key,
            customer_db_path=args.customer_db,
        )
    elif args.command == "rotate":
        _require_approval(args.confirm, _ROTATE_CONFIRM_PHRASE, f"DB2 key rotation on {args.db}")
        old_key = _resolve_secret_input(args.old_key_env, f"Enter {args.old_key_env}")
        new_key = _resolve_secret_input(args.new_key_env, f"Enter {args.new_key_env}")
        res = rotate_owner_encryption_key(
            db_path=args.db,
            old_key=old_key,
            new_key=new_key,
            backup_path=args.backup_dest,
            customer_db_path=args.customer_db,
        )
    else:
        _require_approval(args.confirm, _ROLLBACK_CONFIRM_PHRASE, f"DB2 rollback on {args.db}")
        expected_key = _resolve_secret_input(args.expected_key_env, f"Enter {args.expected_key_env}")
        rejected_key = (os.getenv(args.rejected_key_env) or "").strip() if args.rejected_key_env else None
        res = rollback_owner_encryption_key(
            db_path=args.db,
            backup_path=args.backup,
            expected_key=expected_key,
            rejected_key=rejected_key or None,
            customer_db_path=args.customer_db,
        )

    print(json.dumps(res, indent=2))
    return 0 if res.get("ok", False) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nAborted cleanly by user.", file=sys.stderr)
        raise SystemExit(1)
    except Exception as exc:
        print(f"\nError: {exc}", file=sys.stderr)
        raise SystemExit(1)