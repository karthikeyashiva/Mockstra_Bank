"""Dual physical SQLite engines (DB1 Customer Banking + DB2 Owner/Admin Security), PRAGMA checks & session lifecycle."""

from __future__ import annotations

import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flask import Flask, g
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

SCHEMA_PATH = Path(__file__).resolve().parent / "database" / "schema.sql"
ADMIN_SCHEMA_PATH = Path(__file__).resolve().parent / "database" / "admin_schema.sql"


def _apply_sqlite_pragmas(dbapi_connection: Any, busy_timeout_ms: int, is_memory: bool) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON;")
    cursor.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)};")
    cursor.execute("PRAGMA temp_store = MEMORY;")
    if not is_memory:
        cursor.execute("PRAGMA journal_mode = WAL;")
        cursor.execute("PRAGMA synchronous = NORMAL;")
    cursor.close()


def create_sqlite_engine(
    db_path: str,
    busy_timeout_ms: int = 10_000,
    *,
    allow_create: bool = True,
) -> Engine:
    """Create SQLAlchemy Engine configured strictly for one authoritative physical SQLite path."""
    is_memory = db_path == ":memory:"
    if not is_memory:
        target = Path(db_path).resolve()
        if not allow_create and (not target.exists() or target.stat().st_size == 0):
            raise RuntimeError(
                f"Authoritative SQLite database is missing or empty ({target}) and automatic creation is disabled. "
                "Mount your persistent volume or run explicit initialization (python run.py --init-db)."
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite+pysqlite:///{target}"
        engine = create_engine(
            url,
            connect_args={"timeout": busy_timeout_ms / 1000.0, "check_same_thread": False},
            future=True,
        )
    else:
        engine = create_engine(
            "sqlite+pysqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            future=True,
        )

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn: sqlite3.Connection, _connection_record: Any) -> None:
        _apply_sqlite_pragmas(dbapi_conn, busy_timeout_ms, is_memory)

    return engine


def _backup_sqlite_file_before_migration(db_file: Path) -> Path:
    """Create an online SQLite backup copy before running schema migrations on an existing DB."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_path = db_file.with_name(f"{db_file.stem}.pre-migration-{stamp}{db_file.suffix}")
    src = sqlite3.connect(str(db_file))
    dst = sqlite3.connect(str(backup_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return backup_path


def _ensure_customer_profile_gender_check(raw_conn: Any) -> bool:
    """Ensure existing DB1 customer_profiles CHECK constraint allows the 4 canonical gender labels cleanly."""
    cursor = raw_conn.cursor()
    row = cursor.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='customer_profiles'"
    ).fetchone()
    cursor.close()
    ddl_sql = str(row[0] if row else "")
    if not ddl_sql or ("'Prefer not to say'" in ddl_sql and "'Not specified'" in ddl_sql):
        return False

    raw_conn.executescript(
        """
        PRAGMA foreign_keys = OFF;
        BEGIN IMMEDIATE;
        ALTER TABLE customer_profiles RENAME TO customer_profiles_pre_gender_migration;
        CREATE TABLE customer_profiles (
            customer_id   INTEGER PRIMARY KEY
                                  REFERENCES customers(id) ON DELETE CASCADE,
            first_name    TEXT    NOT NULL CHECK (length(trim(first_name)) > 0),
            middle_name   TEXT    NOT NULL DEFAULT '',
            last_name     TEXT    NOT NULL CHECK (length(trim(last_name)) > 0),
            gender        TEXT    NOT NULL CHECK (gender IN ('Male', 'Female', 'Prefer not to say', 'Not specified', 'Prefer not to say / Not specified')),
            date_of_birth TEXT    NOT NULL
                                  CHECK (length(date_of_birth) = 10
                                         AND date_of_birth GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
            mobile_number TEXT    CHECK (mobile_number IS NULL OR length(trim(mobile_number)) BETWEEN 7 AND 20),
            updated_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        );
        INSERT INTO customer_profiles (
            customer_id, first_name, middle_name, last_name, gender, date_of_birth, mobile_number, updated_at
        )
        SELECT
            customer_id, first_name, middle_name, last_name, gender, date_of_birth, mobile_number, updated_at
        FROM customer_profiles_pre_gender_migration;
        DROP TABLE customer_profiles_pre_gender_migration;
        COMMIT;
        PRAGMA foreign_keys = ON;
        """
    )
    return True


def _ensure_ai_documents_video_kind_check(raw_conn: Any) -> bool:
    """Ensure existing DB1 ai_documents CHECK constraint allows 'video' without rewriting child FK targets."""
    cursor = raw_conn.cursor()
    row = cursor.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='ai_documents'"
    ).fetchone()
    cursor.close()
    ddl_sql = str(row[0] if row else "")
    if not ddl_sql or "'video'" in ddl_sql:
        return False

    raw_conn.executescript(
        """
        PRAGMA foreign_keys = OFF;
        PRAGMA legacy_alter_table = ON;
        BEGIN IMMEDIATE;
        ALTER TABLE ai_documents RENAME TO ai_documents_pre_video_migration;
        CREATE TABLE ai_documents (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id       INTEGER REFERENCES customers(id) ON DELETE CASCADE,
            conversation_id   INTEGER REFERENCES ai_conversations(id) ON DELETE SET NULL,
            original_filename TEXT    NOT NULL,
            mime_type         TEXT    NOT NULL,
            doc_kind          TEXT    NOT NULL
                                      CHECK (doc_kind IN ('pdf', 'image', 'text', 'knowledge_base', 'video')),
            byte_size         INTEGER NOT NULL CHECK (byte_size > 0),
            sha256_hex        TEXT    NOT NULL CHECK (length(sha256_hex) = 64),
            content_blob      BLOB    NOT NULL,
            extracted_text    TEXT    NOT NULL DEFAULT '',
            page_count        INTEGER NOT NULL DEFAULT 1 CHECK (page_count >= 1),
            ingestion_status  TEXT    NOT NULL DEFAULT 'pending'
                                      CHECK (ingestion_status IN ('pending', 'processed', 'failed')),
            error_message     TEXT,
            created_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        );
        INSERT INTO ai_documents (
            id, customer_id, conversation_id, original_filename, mime_type,
            doc_kind, byte_size, sha256_hex, content_blob, extracted_text,
            page_count, ingestion_status, error_message, created_at
        )
        SELECT
            id, customer_id, conversation_id, original_filename, mime_type,
            doc_kind, byte_size, sha256_hex, content_blob, extracted_text,
            page_count, ingestion_status, error_message, created_at
        FROM ai_documents_pre_video_migration;
        DROP TABLE ai_documents_pre_video_migration;
        CREATE INDEX IF NOT EXISTS idx_ai_documents_owner
            ON ai_documents(customer_id, ingestion_status);
        COMMIT;
        PRAGMA legacy_alter_table = OFF;
        PRAGMA foreign_keys = ON;
        """
    )
    return True


def _upsert_database_identity(
    cursor: Any,
    *,
    environment_name: str,
    schema_version: str,
) -> dict[str, str]:
    existing_identity = cursor.execute(
        """
        SELECT database_instance_uuid, environment_name, schema_version, initialized_at
        FROM database_identity
        WHERE id = 1
        """
    ).fetchone()
    if existing_identity is None:
        new_uuid = str(uuid.uuid4())
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        cursor.execute(
            """
            INSERT INTO database_identity (
                id, database_instance_uuid, environment_name, schema_version, initialized_at
            )
            VALUES (1, ?, ?, ?, ?)
            """,
            (new_uuid, environment_name, schema_version, now_iso),
        )
        return {
            "databaseInstanceUuid": new_uuid,
            "environmentName": environment_name,
            "schemaVersion": schema_version,
            "initializedAt": now_iso,
        }

    db_uuid, db_env, db_ver, init_at = (
        str(existing_identity[0]),
        str(existing_identity[1]),
        str(existing_identity[2]),
        str(existing_identity[3]),
    )
    if db_ver != schema_version or db_env != environment_name:
        cursor.execute(
            """
            UPDATE database_identity
            SET schema_version = ?, environment_name = ?
            WHERE id = 1
            """,
            (schema_version, environment_name),
        )
    return {
        "databaseInstanceUuid": db_uuid,
        "environmentName": environment_name,
        "schemaVersion": schema_version,
        "initializedAt": init_at,
    }


def initialize_database(
    engine: Engine,
    *,
    environment_name: str = "development",
    schema_version: str = "2026.12.24.3",
    allow_create: bool = True,
    schema_path: Path | None = None,
    domain: str = "customer_banking",
) -> dict[str, Any]:
    """Apply canonical DDL, safe additive migrations, DB identity, PRAGMA database_list, and checks."""
    active_schema_path = schema_path or (ADMIN_SCHEMA_PATH if domain == "owner_admin_security" else SCHEMA_PATH)
    ddl = active_schema_path.read_text(encoding="utf-8")
    db_file: Path | None = None
    if engine.url.database and engine.url.database != ":memory:":
        db_file = Path(engine.url.database).resolve()

    migrations_applied: list[str] = []
    backup_created: str | None = None
    sentinel_table = "owner_identity" if domain == "owner_admin_security" else "customers"

    raw_conn = engine.raw_connection()
    try:
        cursor = raw_conn.cursor()

        db_list_rows = cursor.execute("PRAGMA database_list;").fetchall()
        main_row = next((r for r in db_list_rows if str(r[1]) == "main"), None)
        pragma_file = str(main_row[2] if main_row is not None and len(main_row) > 2 else "")
        if db_file is not None:
            if not pragma_file or Path(pragma_file).resolve() != db_file:
                cursor.close()
                raise RuntimeError(
                    f"SQLite PRAGMA database_list mismatch ({domain}): expected {db_file}, opened {pragma_file!r}."
                )

        has_sentinel_table = cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            (sentinel_table,),
        ).fetchone()
        if not allow_create and has_sentinel_table is None:
            cursor.close()
            raise RuntimeError(
                f"Authoritative SQLite database ({domain}) lacks initialized tables and automatic "
                "creation is disabled in this environment. Run `python run.py --init-db` intentionally."
            )

        has_db_identity = cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='database_identity'"
        ).fetchone()
        has_support_table = cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='support_requests'"
        ).fetchone()
        has_pw_reset_table = cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='password_reset_authorizations'"
        ).fetchone()
        prof_row = cursor.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='customer_profiles'"
        ).fetchone()
        ai_docs_row = cursor.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='ai_documents'"
        ).fetchone()
        legacy_owner_tables = cursor.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type='table'
              AND name IN ('owner_identity', 'owner_verification_attempts', 'owner_verification_sessions', 'owner_audit_logs')
            """
        ).fetchall()
        needs_gender_update = (
            domain == "customer_banking"
            and prof_row is not None
            and ("'Prefer not to say'" not in str(prof_row[0] or "") or "'Not specified'" not in str(prof_row[0] or ""))
        )
        needs_ai_docs_video_update = (
            domain == "customer_banking"
            and ai_docs_row is not None
            and "'video'" not in str(ai_docs_row[0] or "")
        )
        needs_legacy_owner_cleanup = domain == "customer_banking" and len(legacy_owner_tables) > 0
        needs_customer_migration = (
            domain == "customer_banking"
            and has_sentinel_table is not None
            and (
                has_db_identity is None
                or has_support_table is None
                or has_pw_reset_table is None
                or needs_gender_update
                or needs_ai_docs_video_update
                or needs_legacy_owner_cleanup
            )
        )
        cursor.close()

        if (
            needs_customer_migration
            and db_file is not None
            and db_file.exists()
            and db_file.stat().st_size > 0
        ):
            raw_conn.commit()
            backup_path = _backup_sqlite_file_before_migration(db_file)
            backup_created = str(backup_path)

        raw_conn.executescript(ddl)

        if domain == "customer_banking" and has_sentinel_table is not None:
            if has_db_identity is None:
                migrations_applied.append("database_identity")
            if has_support_table is None:
                migrations_applied.append("support_requests")
            if has_pw_reset_table is None:
                migrations_applied.append("password_reset_authorizations")
            if _ensure_customer_profile_gender_check(raw_conn):
                migrations_applied.append("customer_profiles_gender_4_options")
            if _ensure_ai_documents_video_kind_check(raw_conn):
                migrations_applied.append("ai_documents_video_doc_kind")

        cursor = raw_conn.cursor()
        identity_record = _upsert_database_identity(
            cursor,
            environment_name=environment_name,
            schema_version=schema_version,
        )

        fk_violations = cursor.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_violations:
            cursor.close()
            raise RuntimeError(
                f"SQLite foreign_key_check failed ({domain}) after initialization: {fk_violations}"
            )

        quick_row = cursor.execute("PRAGMA quick_check;").fetchone()
        quick_status = str(quick_row[0] if quick_row is not None else "")
        cursor.close()
        if quick_status.lower() != "ok":
            raise RuntimeError(f"SQLite quick_check failed ({domain}): {quick_status}")

        raw_conn.commit()
    finally:
        raw_conn.close()

    return {
        "domain": domain,
        "migrations_applied": migrations_applied,
        "backup_created": backup_created,
        "integrity": "ok",
        "pragma_database_list_file": pragma_file,
        "identity": identity_record,
    }


def validate_database_runtime(
    app: Flask,
    init_report: dict[str, Any],
    *,
    db_path: str,
    domain: str = "customer_banking",
) -> dict[str, Any]:
    """Record active SQLite runtime diagnostics without mutating data or leaking secrets."""
    flask_env = str(app.config.get("FLASK_ENV", "development")).lower()
    is_memory = db_path == ":memory:"
    logger = logging.getLogger("mockstra.database")

    resolved_path = ":memory:" if is_memory else str(Path(db_path).resolve())
    writable = True
    size_bytes = 0
    if not is_memory:
        target = Path(resolved_path)
        size_bytes = target.stat().st_size if target.exists() else 0
        try:
            probe_conn = sqlite3.connect(resolved_path, timeout=2.0)
            probe_conn.execute("PRAGMA quick_check;").fetchone()
            probe_conn.close()
        except sqlite3.Error as exc:
            writable = False
            logger.warning("SQLite runtime check warning (%s) for %s: %s", domain, resolved_path, exc)

        if flask_env == "production" and "instance" in target.parts:
            logger.warning(
                "Production FLASK_ENV (%s) is using relative instance SQLite path (%s). "
                "Mount a persistent disk and point configuration to that volume.",
                domain,
                resolved_path,
            )

    ident = dict(init_report.get("identity") or {})
    return {
        "domain": domain,
        "environment": flask_env,
        "dbPath": resolved_path,
        "pragmaDatabaseListFile": init_report.get("pragma_database_list_file", ""),
        "databaseInstanceUuid": ident.get("databaseInstanceUuid", ""),
        "environmentName": ident.get("environmentName", flask_env),
        "schemaVersion": ident.get("schemaVersion", ""),
        "initializedAt": ident.get("initializedAt", ""),
        "isMemory": is_memory,
        "writable": writable,
        "sizeBytes": size_bytes,
        "migrationsApplied": init_report.get("migrations_applied", []),
        "preMigrationBackup": init_report.get("backup_created"),
        "integrity": init_report.get("integrity", "unknown"),
    }


def _read_single_db_identity(session: Session, domain: str) -> dict[str, Any]:
    ident_row = session.execute(
        text(
            """
            SELECT database_instance_uuid, environment_name, schema_version, initialized_at
            FROM database_identity
            WHERE id = 1
            """
        )
    ).mappings().one_or_none()
    db_list = session.execute(text("PRAGMA database_list")).fetchall()
    main_row = next((r for r in db_list if str(r[1]) == "main"), None)
    pragma_file = str(main_row[2] if main_row is not None and len(main_row) > 2 else "")
    return {
        "domain": domain,
        "databaseInstanceUuid": str(ident_row["database_instance_uuid"]) if ident_row else "",
        "environmentName": str(ident_row["environment_name"]) if ident_row else "",
        "schemaVersion": str(ident_row["schema_version"]) if ident_row else "",
        "initializedAt": str(ident_row["initialized_at"]) if ident_row else "",
        "pragmaDatabaseListFile": pragma_file,
    }


def get_database_identity(session: Session) -> dict[str, Any]:
    """Read authoritative SQLite identity & PRAGMA database_list directly via active request Session."""
    return _read_single_db_identity(session, "customer_banking")


def get_dual_database_diagnostics(cust_session: Session, admin_session: Session) -> dict[str, Any]:
    """Read authoritative identities & physical PRAGMA paths for both Customer DB1 and Owner/Admin DB2."""
    cust_info = _read_single_db_identity(cust_session, "customer_banking")
    admin_info = _read_single_db_identity(admin_session, "owner_admin_security")
    return {
        **cust_info,  # preserves top-level backwards-compatible keys for existing dashboard callers
        "customerBankingDb": cust_info,
        "ownerAdminSecurityDb": admin_info,
        "physicallySeparated": (
            bool(cust_info["pragmaDatabaseListFile"])
            and bool(admin_info["pragmaDatabaseListFile"])
            and cust_info["pragmaDatabaseListFile"] != admin_info["pragmaDatabaseListFile"]
            and cust_info["databaseInstanceUuid"] != admin_info["databaseInstanceUuid"]
        ),
    }


def init_extensions(app: Flask) -> None:
    """Attach separate SQLite engines & sessionmakers for Customer Banking (DB1) and Owner/Admin Security (DB2)."""
    cust_db_path = app.config["SQLITE_CUSTOMER_DB_PATH"]
    admin_db_path = app.config["SQLITE_ADMIN_DB_PATH"]
    if cust_db_path != ":memory:" and admin_db_path != ":memory:":
        if Path(cust_db_path).resolve() == Path(admin_db_path).resolve():
            raise RuntimeError("Customer Banking DB and Owner/Admin Security DB must be separate physical SQLite files.")

    busy_ms = int(app.config.get("SQLITE_BUSY_TIMEOUT_MS", 10_000))
    allow_create = bool(app.config.get("ALLOW_AUTO_DB_INIT", False))
    env_name = str(app.config.get("FLASK_ENV", "development"))
    schema_version = str(app.config.get("SCHEMA_VERSION", "2026.12.24.3"))

    cust_engine = create_sqlite_engine(cust_db_path, busy_ms, allow_create=allow_create)
    cust_init = initialize_database(
        cust_engine,
        environment_name=env_name,
        schema_version=schema_version,
        allow_create=allow_create,
        schema_path=SCHEMA_PATH,
        domain="customer_banking",
    )
    cust_factory = sessionmaker(bind=cust_engine, autoflush=False, expire_on_commit=False, future=True)
    app.extensions["db_engine"] = cust_engine
    app.extensions["db_session_factory"] = cust_factory
    app.extensions["db_runtime"] = validate_database_runtime(
        app, cust_init, db_path=cust_db_path, domain="customer_banking"
    )

    admin_engine = create_sqlite_engine(admin_db_path, busy_ms, allow_create=allow_create)
    admin_init = initialize_database(
        admin_engine,
        environment_name=env_name,
        schema_version=schema_version,
        allow_create=allow_create,
        schema_path=ADMIN_SCHEMA_PATH,
        domain="owner_admin_security",
    )
    split_migrations = _split_legacy_owner_tables_to_admin_db(app, cust_engine, admin_engine)
    if split_migrations:
        cust_migs = list(app.extensions["db_runtime"].get("migrationsApplied") or [])
        cust_migs.extend(split_migrations)
        app.extensions["db_runtime"]["migrationsApplied"] = cust_migs

    admin_factory = sessionmaker(bind=admin_engine, autoflush=False, expire_on_commit=False, future=True)
    app.extensions["admin_db_engine"] = admin_engine
    app.extensions["admin_db_session_factory"] = admin_factory
    app.extensions["admin_db_runtime"] = validate_database_runtime(
        app, admin_init, db_path=admin_db_path, domain="owner_admin_security"
    )

    @app.teardown_appcontext
    def _close_request_sessions(_exception: BaseException | None = None) -> None:
        cust_sess: Session | None = g.pop("db_session", None)
        if cust_sess is not None:
            cust_sess.close()
        admin_sess: Session | None = g.pop("admin_db_session", None)
        if admin_sess is not None:
            admin_sess.close()


def _split_legacy_owner_tables_to_admin_db(
    app: Flask,
    cust_engine: Engine,
    admin_engine: Engine,
) -> list[str]:
    """Migrate any non-empty legacy DB1 owner rows safely into DB2 and drop obsolete DB1 owner_* tables."""
    applied: list[str] = []
    cust_raw = cust_engine.raw_connection()
    admin_raw = admin_engine.raw_connection()
    try:
        c_cur = cust_raw.cursor()
        legacy_names = {
            str(r[0])
            for r in c_cur.execute(
                """
                SELECT name FROM sqlite_master
                WHERE type='table'
                  AND name IN ('owner_identity', 'owner_verification_attempts', 'owner_verification_sessions', 'owner_audit_logs')
                """
            ).fetchall()
        }
        if not legacy_names:
            c_cur.close()
            return applied

        a_cur = admin_raw.cursor()
        if "owner_identity" in legacy_names:
            c_cur.execute("PRAGMA table_info(owner_identity)")
            col_list = [str(r[1]) for r in c_cur.fetchall()]
            cols = set(col_list)
            rows = c_cur.execute("SELECT * FROM owner_identity").fetchall()
            if rows:
                existing_db2 = a_cur.execute("SELECT count(*) FROM owner_identity").fetchone()[0]
                if int(existing_db2) == 0 and {"customer_id", "display_name", "email"}.issubset(cols):
                    row_map = dict(zip(col_list, rows[0]))
                    cust_row = c_cur.execute(
                        "SELECT customer_code, date_of_birth FROM customers c JOIN customer_profiles cp ON cp.customer_id = c.id WHERE c.id = ?",
                        (row_map["customer_id"],),
                    ).fetchone()
                    dob_val = str(cust_row[1]) if cust_row and cust_row[1] else "1970-01-01"
                    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
                    with app.app_context():
                        from app.security.hashing import hash_password
                        from app.services.owner_service import compute_owner_hmac, encrypt_owner_field

                        raw_name = str(row_map.get("display_name") or "").strip()
                        raw_email = str(row_map.get("email") or "").strip().lower()
                        if raw_name and "@" in raw_email:
                            import secrets
                            pid = f"MOWN-MIG-{secrets.token_hex(6).upper()}"
                            a_cur.execute(
                                """
                                INSERT INTO owner_identity (
                                    id, owner_principal_id, mapped_customer_id, mapped_customer_code,
                                    full_name_enc, email_enc, dob_enc,
                                    full_name_hmac, email_hmac, dob_hmac,
                                    bootstrap_secret_hash, role, status, provisioned_at, created_at, updated_at
                                ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OWNER_ADMIN', 'pending_provisioning', NULL, ?, ?)
                                """,
                                (
                                    pid,
                                    row_map["customer_id"],
                                    str(cust_row[0]) if cust_row else None,
                                    encrypt_owner_field(raw_name),
                                    encrypt_owner_field(raw_email),
                                    encrypt_owner_field(dob_val),
                                    compute_owner_hmac("full_name", " ".join(raw_name.lower().split())),
                                    compute_owner_hmac("email", raw_email),
                                    compute_owner_hmac("dob", dob_val),
                                    hash_password(secrets.token_urlsafe(32)),
                                    str(row_map.get("provisioned_at") or now_str),
                                    now_str,
                                ),
                            )

        if "owner_audit_logs" in legacy_names:
            c_audit_rows = c_cur.execute("SELECT customer_id, action, entity_type, entity_id, metadata_json, ip_address, created_at FROM owner_audit_logs").fetchall()
            if c_audit_rows:
                db2_audit_cnt = int(a_cur.execute("SELECT count(*) FROM owner_audit_logs").fetchone()[0])
                if db2_audit_cnt == 0:
                    for ar in c_audit_rows:
                        a_cur.execute(
                            """
                            INSERT INTO owner_audit_logs (
                                owner_principal_id, customer_id, action, entity_type, entity_id, metadata_json, ip_address, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            ("LEGACY_MIGRATED", ar[0], ar[1], ar[2], ar[3], ar[4], ar[5], ar[6]),
                        )
        a_cur.close()
        admin_raw.commit()

        c_cur.close()
        cust_raw.commit()
        cust_raw.executescript(
            """
            PRAGMA foreign_keys = OFF;
            BEGIN IMMEDIATE;
            DROP TABLE IF EXISTS owner_audit_logs;
            DROP TABLE IF EXISTS owner_verification_sessions;
            DROP TABLE IF EXISTS owner_verification_attempts;
            DROP TABLE IF EXISTS owner_identity;
            COMMIT;
            PRAGMA foreign_keys = ON;
            """
        )
        chk1 = cust_raw.cursor()
        fk1 = chk1.execute("PRAGMA foreign_key_check;").fetchall()
        q1 = str(chk1.execute("PRAGMA quick_check;").fetchone()[0])
        chk1.close()
        if fk1 or q1.lower() != "ok":
            raise RuntimeError(f"DB1 integrity verification failed after legacy owner split: fk={fk1}, quick={q1}")
        chk2 = admin_raw.cursor()
        fk2 = chk2.execute("PRAGMA foreign_key_check;").fetchall()
        q2 = str(chk2.execute("PRAGMA quick_check;").fetchone()[0])
        chk2.close()
        if fk2 or q2.lower() != "ok":
            raise RuntimeError(f"DB2 integrity verification failed after legacy owner split: fk={fk2}, quick={q2}")

        applied.append("legacy_owner_tables_split_to_db2")
    finally:
        admin_raw.close()
        cust_raw.close()
    return applied


def get_db_session(app: Flask | None = None) -> Session:
    """Return the active request-scoped SQLAlchemy Session for Database 1 (Customer Banking)."""
    from flask import current_app

    target_app = app or current_app
    if "db_session" not in g:
        factory: sessionmaker = target_app.extensions["db_session_factory"]
        g.db_session = factory()
    return g.db_session


def get_admin_db_session(app: Flask | None = None) -> Session:
    """Return the active request-scoped SQLAlchemy Session for Database 2 (Owner & Admin Security)."""
    from flask import current_app

    target_app = app or current_app
    if "admin_db_session" not in g:
        factory: sessionmaker = target_app.extensions["admin_db_session_factory"]
        g.admin_db_session = factory()
    return g.admin_db_session
