"""Online SQLite backup, integrity verification, and safe restore utility (Mockstra Bank)."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ACTIVE_AND_GOLDEN_NAMES = {
    "mockstra_bank.db",
    "mockstra_bank.db-shm",
    "mockstra_bank.db-wal",
    "mockstra_admin_security.db",
    "mockstra_admin_security.db-shm",
    "mockstra_admin_security.db-wal",
}

BACKUP_KEEP_NAMES = {
    "mockstra_bank.golden.db",
    "mockstra_bank.golden.db-shm",
    "mockstra_bank.golden.db-wal",
    "mockstra_admin_security.golden.db",
    "mockstra_admin_security.golden.db-shm",
    "mockstra_admin_security.golden.db-wal",
    "mockstra_bank.verified.db",
    "mockstra_bank.verified.db-shm",
    "mockstra_bank.verified.db-wal",
    "mockstra_admin_security.verified.db",
    "mockstra_admin_security.verified.db-shm",
    "mockstra_admin_security.verified.db-wal",
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def _open_readonly_sqlite(db_path: Path) -> tuple[sqlite3.Connection, bool]:
    """Open SQLite strictly read-only, using immutable=1 only when -wal is absent or 0 bytes."""
    wal_path = Path(f"{db_path}-wal")
    use_immutable = not wal_path.exists() or wal_path.stat().st_size == 0
    uri = db_path.resolve().as_uri() + ("?mode=ro&immutable=1" if use_immutable else "?mode=ro")
    return sqlite3.connect(uri, uri=True, timeout=10.0), use_immutable


def verify_sqlite_database(db_path: str | Path) -> dict[str, Any]:
    """Run read-only PRAGMA integrity_check and foreign_key_check on a SQLite database file."""
    path = Path(db_path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"SQLite database file not found: {path}")

    conn, use_immutable = _open_readonly_sqlite(path)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        integrity = str(conn.execute("PRAGMA integrity_check;").fetchone()[0])
        fk_rows = conn.execute("PRAGMA foreign_key_check;").fetchall()
        journal = str(conn.execute("PRAGMA journal_mode;").fetchone()[0])
        if use_immutable and journal.lower() == "delete":
            with path.open("rb") as fh:
                header = fh.read(20)
            if len(header) >= 20 and header[18:20] == b"\x02\x02":
                journal = "wal"
        table_count = int(
            conn.execute(
                "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%';"
            ).fetchone()[0]
        )
    finally:
        conn.close()

    ok = integrity.lower() == "ok" and len(fk_rows) == 0
    return {
        "path": str(path),
        "ok": ok,
        "integrity": integrity,
        "foreignKeyViolations": len(fk_rows),
        "journalMode": journal,
        "tableCount": table_count,
        "sizeBytes": path.stat().st_size,
    }


def backup_sqlite_database(
    source_db: str | Path,
    dest_db: str | Path | None = None,
) -> dict[str, Any]:
    """Create a transactionally consistent online backup using sqlite3.Connection.backup()."""
    src_path = Path(source_db).resolve()
    if not src_path.exists():
        raise FileNotFoundError(f"Source SQLite database not found: {src_path}")

    if dest_db is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        dst_path = src_path.with_name(f"{src_path.stem}.backup-{stamp}{src_path.suffix}")
    else:
        dst_path = Path(dest_db).resolve()

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    src, _ = _open_readonly_sqlite(src_path)
    dst = sqlite3.connect(str(dst_path), timeout=10.0)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    report = verify_sqlite_database(dst_path)
    if not report["ok"]:
        raise RuntimeError(f"Backup verification failed: {report}")
    report["sourcePath"] = str(src_path)
    report["backupPath"] = str(dst_path)
    return report


def restore_sqlite_database(
    backup_db: str | Path,
    target_db: str | Path,
) -> dict[str, Any]:
    """Verify a SQLite backup copy and atomically restore it to target_db via online backup."""
    backup_path = Path(backup_db).resolve()
    target_path = Path(target_db).resolve()

    backup_report = verify_sqlite_database(backup_path)
    if not backup_report["ok"]:
        raise RuntimeError(f"Refusing to restore invalid backup: {backup_report}")

    pre_restore_copy: str | None = None
    if target_path.exists() and target_path.stat().st_size > 0:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        safety_path = target_path.with_name(f"{target_path.stem}.pre-restore-{stamp}{target_path.suffix}")
        safety_report = backup_sqlite_database(target_path, safety_path)
        pre_restore_copy = str(safety_report["backupPath"])

    target_path.parent.mkdir(parents=True, exist_ok=True)
    src, _ = _open_readonly_sqlite(backup_path)
    dst = sqlite3.connect(str(target_path), timeout=10.0)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    restored_report = verify_sqlite_database(target_path)
    if not restored_report["ok"]:
        raise RuntimeError(f"Restored database failed integrity verification: {restored_report}")
    restored_report["preRestoreBackup"] = pre_restore_copy
    restored_report["restoredFrom"] = str(backup_path)
    return restored_report


def classify_instance_files(
    instance_dir: str | Path,
    *,
    archive_dir_name: str = "_archive_pending_approval",
) -> dict[str, Any]:
    """Read-only inventory & classification of files in backend/instance/ (live DBs never touched)."""
    root = Path(instance_dir).resolve()
    if not root.exists():
        raise FileNotFoundError(f"Instance directory not found: {root}")

    keep_files: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    archive_root = root / archive_dir_name

    for child in sorted(root.rglob("*")):
        if not child.is_file():
            continue
        if archive_root in child.parents:
            continue
        rel = child.relative_to(root).as_posix()
        sha = _sha256_file(child)
        size = child.stat().st_size

        if rel in ACTIVE_AND_GOLDEN_NAMES or rel.startswith("backups/") and child.name in BACKUP_KEEP_NAMES:
            keep_files.append({"relativePath": rel, "sizeBytes": size, "sha256": sha})
            continue

        bucket = "backups" if rel.startswith("backups/") else "instance_root"
        candidates.append(
            {
                "relativePath": rel,
                "bucket": bucket,
                "sizeBytes": size,
                "sha256": sha,
                "sourcePath": str(child),
                "destPath": str((archive_root / bucket / child.name).resolve()),
            }
        )

    return {
        "instanceDir": str(root),
        "archiveDir": str(archive_root),
        "keepCount": len(keep_files),
        "candidateCount": len(candidates),
        "keepFiles": keep_files,
        "candidates": candidates,
    }


def quarantine_legacy_files(
    instance_dir: str | Path,
    *,
    archive_dir: str | Path | None = None,
    execute: bool = False,
) -> dict[str, Any]:
    """Plan (dry-run) or execute reversible quarantine of non-active SQLite files with SHA-256 manifest."""
    root = Path(instance_dir).resolve()
    plan = classify_instance_files(root)
    target_archive = Path(archive_dir).resolve() if archive_dir else Path(plan["archiveDir"])
    if archive_dir:
        for item in plan["candidates"]:
            item["destPath"] = str((target_archive / item["bucket"] / Path(item["sourcePath"]).name).resolve())

    db1 = root / "mockstra_bank.db"
    db2 = root / "mockstra_admin_security.db"
    pre_checks = {}
    if db1.exists():
        pre_checks["db1"] = verify_sqlite_database(db1)
    if db2.exists():
        pre_checks["db2"] = verify_sqlite_database(db2)

    if not execute:
        return {
            "ok": True,
            "executed": False,
            "dryRun": True,
            "instanceDir": str(root),
            "archiveDir": str(target_archive),
            "keepCount": plan["keepCount"],
            "candidateCount": plan["candidateCount"],
            "candidates": plan["candidates"],
            "activeDbVerification": pre_checks,
        }

    (target_archive / "instance_root").mkdir(parents=True, exist_ok=True)
    (target_archive / "backups").mkdir(parents=True, exist_ok=True)

    manifest_entries: list[dict[str, Any]] = []
    for item in plan["candidates"]:
        src = Path(item["sourcePath"])
        dst = Path(item["destPath"])
        if dst.exists():
            raise FileExistsError(f"Refusing to overwrite existing quarantined file: {dst}")
        shutil.move(str(src), str(dst))
        moved_sha = _sha256_file(dst)
        if moved_sha != item["sha256"]:
            raise RuntimeError(f"SHA-256 mismatch after moving {src} -> {dst}")
        manifest_entries.append({**item, "movedAt": datetime.now(timezone.utc).isoformat()})

    manifest_path = target_archive / "MANIFEST_SHA256.json"
    manifest_path.write_text(json.dumps(manifest_entries, indent=2), encoding="utf-8")

    post_checks = {}
    if db1.exists():
        post_checks["db1"] = verify_sqlite_database(db1)
        if not post_checks["db1"]["ok"]:
            raise RuntimeError(f"Active DB1 verification failed post-quarantine: {post_checks['db1']}")
    if db2.exists():
        post_checks["db2"] = verify_sqlite_database(db2)
        if not post_checks["db2"]["ok"]:
            raise RuntimeError(f"Active DB2 verification failed post-quarantine: {post_checks['db2']}")

    return {
        "ok": True,
        "executed": True,
        "dryRun": False,
        "movedCount": len(manifest_entries),
        "manifestPath": str(manifest_path),
        "activeDbVerification": post_checks,
    }


def restore_quarantined_files(manifest_path: str | Path) -> dict[str, Any]:
    """Reverse Phase 1 quarantine safely from MANIFEST_SHA256.json with SHA-256 checks."""
    manifest_file = Path(manifest_path).resolve()
    if not manifest_file.exists():
        raise FileNotFoundError(f"Quarantine manifest not found: {manifest_file}")
    entries = json.loads(manifest_file.read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        raise ValueError("Invalid quarantine manifest JSON format.")

    restored: list[str] = []
    for entry in entries:
        src = Path(entry["sourcePath"])
        dst = Path(entry["destPath"])
        if not dst.exists():
            continue
        if _sha256_file(dst) != entry["sha256"]:
            raise RuntimeError(f"SHA-256 mismatch verifying quarantined file: {dst}")
        if src.exists():
            raise FileExistsError(f"Refusing to overwrite existing source file: {src}")
        src.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dst), str(src))
        restored.append(str(src))

    return {
        "ok": True,
        "restoredCount": len(restored),
        "restoredFiles": restored,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mockstra Bank SQLite backup & verification utility")
    sub = parser.add_subparsers(dest="command", required=True)

    p_verify = sub.add_parser("verify", help="Run PRAGMA integrity_check and foreign_key_check")
    p_verify.add_argument("--db", required=True, help="Path to SQLite database file")

    p_backup = sub.add_parser("backup", help="Create verified online SQLite backup")
    p_backup.add_argument("--source", required=True, help="Source SQLite database file")
    p_backup.add_argument("--dest", required=False, help="Destination backup file path")

    p_restore = sub.add_parser("restore", help="Verify backup and restore to target SQLite file")
    p_restore.add_argument("--backup", required=True, help="Verified backup SQLite file")
    p_restore.add_argument("--target", required=True, help="Target SQLite database file")

    p_quarantine = sub.add_parser(
        "quarantine",
        help="Dry-run or execute reversible quarantine of non-active SQLite files (live DBs untouched)",
    )
    p_quarantine.add_argument("--instance-dir", required=True, help="Path to backend/instance directory")
    p_quarantine.add_argument("--archive-dir", required=False, help="Destination quarantine directory")
    p_quarantine.add_argument(
        "--execute",
        action="store_true",
        help="Actually move non-active files (omit for read-only dry-run plan)",
    )

    p_unq = sub.add_parser("restore-quarantine", help="Reverse Phase 1 quarantine via MANIFEST_SHA256.json")
    p_unq.add_argument("--manifest", required=True, help="Path to MANIFEST_SHA256.json")

    args = parser.parse_args(argv)
    if args.command == "verify":
        result = verify_sqlite_database(args.db)
    elif args.command == "backup":
        result = backup_sqlite_database(args.source, args.dest)
    elif args.command == "restore":
        result = restore_sqlite_database(args.backup, args.target)
    elif args.command == "quarantine":
        result = quarantine_legacy_files(
            args.instance_dir,
            archive_dir=args.archive_dir,
            execute=bool(args.execute),
        )
    else:
        result = restore_quarantined_files(args.manifest)

    print(json.dumps(result, indent=2))
    return 0 if result.get("ok", False) else 1


if __name__ == "__main__":
    sys.exit(main())
