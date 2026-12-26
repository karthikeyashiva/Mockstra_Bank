"""Local development & CLI entrypoint for Mockstra Bank Flask API (Dual-DB SQLite ONLY)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from app.extensions import get_db_session
from app.utils.dev_seed import run_dev_seed, seed_knowledge_base


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run Mockstra Bank Flask API server.")
    parser.add_argument("--host", default=os.getenv("FLASK_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("FLASK_PORT", "5000")))
    parser.add_argument(
        "--seed-dev",
        action="store_true",
        help="Explicitly seed dev-only QA customer accounts when DB is empty (disabled in production).",
    )
    parser.add_argument(
        "--dev-password",
        default=os.getenv("DEV_SEED_PASSWORD"),
        help="Optional password for --seed-dev QA accounts (generates random password if omitted).",
    )
    parser.add_argument(
        "--init-db",
        action="store_true",
        help="Explicitly authorize first-time DB1 + DB2 SQLite initialization (required on empty production volumes).",
    )
    parser.add_argument(
        "--setup-owner",
        action="store_true",
        help="Run interactive terminal one-time Owner Setup storing encrypted identity into Database 2.",
    )
    parser.add_argument("--debug", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_cli_parser().parse_args(argv)
    if args.setup_owner:
        from scripts.setup_owner import run_interactive_owner_setup

        try:
            run_interactive_owner_setup({"ALLOW_AUTO_DB_INIT": True} if args.init_db else None)
            return 0
        except KeyboardInterrupt:
            print("\nOwner Setup interrupted cleanly. No changes were saved.", file=sys.stderr)
            return 1
        except Exception as exc:
            print(f"\nOwner Setup stopped: {exc}", file=sys.stderr)
            return 1

    overrides = {"ALLOW_AUTO_DB_INIT": True} if args.init_db else None
    app = create_app(overrides)

    env = str(app.config.get("FLASK_ENV", "development")).lower()
    if args.init_db:
        with app.app_context():
            seed_knowledge_base(get_db_session())
        rt1 = app.extensions.get("db_runtime", {})
        rt2 = app.extensions.get("admin_db_runtime", {})
        print(
            f"[Mockstra DB Init] customerUuid={rt1.get('databaseInstanceUuid')} "
            f"adminUuid={rt2.get('databaseInstanceUuid')} "
            f"env={rt1.get('environmentName')} version={rt1.get('schemaVersion')}"
        )
        if env == "production" and not args.seed_dev:
            return 0
    if env == "production":
        if args.seed_dev:
            raise RuntimeError("Refusing to run --seed-dev when FLASK_ENV=production.")
        with app.app_context():
            seed_knowledge_base(get_db_session())
    else:
        result = run_dev_seed(
            app,
            include_customers=bool(args.seed_dev),
            dev_password=args.dev_password,
            force_cli=bool(args.seed_dev),
        )
        if args.seed_dev and result["customers"]:
            print("[Mockstra Dev Seed] Created QA accounts:")
            for cust in result["customers"]:
                print(
                    f"  - {cust['email']} | Account: {cust['accountNumber']} | IFSC: {cust['mockIfscCode']}"
                )
            if result["generatedPassword"]:
                print(f"  - Ephemeral QA Password: {result['generatedPassword']}")

    app.run(host=args.host, port=args.port, debug=args.debug)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
