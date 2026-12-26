"""Tests for guarded development seeding and backend/run.py CLI bootstrap."""

from __future__ import annotations

import pytest

from app import create_app
from app.utils.dev_seed import run_dev_seed
from run import build_cli_parser, main


def test_error_500_handler_returns_sanitized_json(tmp_path):
    db_file = tmp_path / "err500.db"
    app = create_app({"FLASK_ENV": "development", "TESTING": False, "SQLITE_DB_PATH": str(db_file)})
    app.config["PROPAGATE_EXCEPTIONS"] = False

    @app.get("/api/_boom_test")
    def _boom():
        raise RuntimeError("sensitive internal secret trace")

    client = app.test_client()
    resp = client.get("/api/_boom_test")
    assert resp.status_code == 500
    body = resp.get_json()
    assert body["success"] is False
    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert "sensitive" not in str(body)
    app.extensions["db_engine"].dispose()


def test_dev_seed_kb_and_guarded_customers(tmp_path):
    db_file = tmp_path / "seed_test.db"
    app = create_app(
        {
            "FLASK_ENV": "development",
            "TESTING": True,
            "SQLITE_DB_PATH": str(db_file),
            "ALLOW_DEV_SEED": False,
            "LLM_PROVIDER": "unconfigured",
            "LLM_API_KEY": "",
            "EMBEDDING_PROVIDER": "",
            "EMBEDDING_MODEL": "",
            "EMBEDDING_API_KEY": "",
        }
    )

    # Without ALLOW_DEV_SEED or force_cli, customer seeding is rejected
    with pytest.raises(RuntimeError):
        run_dev_seed(app, include_customers=True, dev_password="StrongSeedPassword1!")

    # KB seeding alone always succeeds cleanly
    kb_only = run_dev_seed(app, include_customers=False)
    assert "Mockstra_Bank_Policy.md" in kb_only["kbDocuments"]

    # Explicit force_cli / ALLOW_DEV_SEED creates two locked-format QA accounts idempotently
    res = run_dev_seed(
        app,
        include_customers=True,
        dev_password="StrongSeedPassword1!",
        force_cli=True,
    )
    assert len(res["customers"]) == 2
    assert res["customers"][0]["accountNumber"] == "4829163750280001"
    assert res["customers"][0]["mockIfscCode"] == "MOCK0000001"
    assert res["customers"][1]["accountNumber"] == "4829163750280002"
    assert res["customers"][1]["mockIfscCode"] == "MOCK0000002"

    # Re-running is idempotent
    res2 = run_dev_seed(
        app,
        include_customers=True,
        dev_password="StrongSeedPassword1!",
        force_cli=True,
    )
    assert res2["customers"] == []

    # Production guard rejects dev seeding
    app.config["FLASK_ENV"] = "production"
    with pytest.raises(RuntimeError):
        run_dev_seed(app, include_customers=False)


def test_run_cli_parser_defaults():
    parser = build_cli_parser()
    args = parser.parse_args([])
    assert args.host == "127.0.0.1"
    assert args.port == 5000
    assert args.seed_dev is False
