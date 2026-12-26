"""Production WSGI entrypoint for Mockstra Bank (Waitress & single-worker Gunicorn ready)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app


def create_wsgi_app(config_overrides: dict[str, Any] | None = None):
    """Build and return the configured Mockstra Bank Flask WSGI application."""
    return create_app(config_overrides)


# Standard PEP 3333 WSGI callable (`waitress-serve wsgi:application`, `gunicorn wsgi:application`)
application = create_wsgi_app()
app = application


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Serve Mockstra Bank WSGI app via Waitress or validate production boot readiness."
    )
    parser.add_argument("--host", default=os.getenv("WSGI_HOST", os.getenv("FLASK_HOST", "127.0.0.1")))
    parser.add_argument("--port", type=int, default=int(os.getenv("WSGI_PORT", os.getenv("FLASK_PORT", "5000"))))
    parser.add_argument("--threads", type=int, default=int(os.getenv("WSGI_THREADS", "4")))
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate production configuration, CORS/cookie hardening, and DB1+DB2 readiness without serving.",
    )
    return parser


def _validate_runtime_summary() -> dict[str, Any]:
    rt1 = dict(application.extensions.get("db_runtime") or {})
    rt2 = dict(application.extensions.get("admin_db_runtime") or {})
    db1_file = str(rt1.get("pragmaDatabaseListFile") or "")
    db2_file = str(rt2.get("pragmaDatabaseListFile") or "")
    physically_separated = (
        bool(db1_file)
        and bool(db2_file)
        and db1_file != db2_file
        and str(rt1.get("databaseInstanceUuid") or "") != str(rt2.get("databaseInstanceUuid") or "")
    )
    if not physically_separated or rt1.get("integrity") != "ok" or rt2.get("integrity") != "ok":
        raise RuntimeError("Dual SQLite runtime validation failed (DB1/DB2 separation or integrity check).")
    if not rt1.get("writable") or not rt2.get("writable"):
        raise RuntimeError("Dual SQLite runtime validation failed (DB1 or DB2 is not writable).")
    return {
        "env": str(application.config.get("FLASK_ENV", "development")),
        "trustProxy": bool(application.config.get("TRUST_PROXY_HEADERS", False)),
        "sessionCookieSecure": bool(application.config.get("SESSION_COOKIE_SECURE", False)),
        "corsOriginCount": len(application.config.get("CORS_ALLOWED_ORIGINS") or []),
        "db1Integrity": rt1.get("integrity"),
        "db2Integrity": rt2.get("integrity"),
        "physicallySeparated": physically_separated,
    }


def main(argv: list[str] | None = None) -> int:
    args = _build_cli_parser().parse_args(argv)
    summary = _validate_runtime_summary()
    if args.check:
        print(
            f"[Mockstra WSGI Check] env={summary['env']} "
            f"trustProxy={summary['trustProxy']} "
            f"cookieSecure={summary['sessionCookieSecure']} "
            f"corsOrigins={summary['corsOriginCount']} "
            f"db1={summary['db1Integrity']} db2={summary['db2Integrity']} "
            f"separated={summary['physicallySeparated']}"
        )
        return 0

    from waitress import serve

    trust_proxy = bool(application.config.get("TRUST_PROXY_HEADERS", False))
    serve_kwargs: dict[str, Any] = {
        "host": args.host,
        "port": int(args.port),
        "threads": max(1, int(args.threads)),
    }
    if trust_proxy:
        serve_kwargs["trusted_proxy"] = os.getenv("WAITRESS_TRUSTED_PROXY", "127.0.0.1")
        serve_kwargs["trusted_proxy_headers"] = os.getenv(
            "WAITRESS_TRUSTED_PROXY_HEADERS",
            "x-forwarded-for x-forwarded-proto x-forwarded-host",
        )
    serve(application, **serve_kwargs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
