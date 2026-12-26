"""Backend configuration loaded strictly from environment variables (no hardcoded secrets)."""

from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_ROOT / ".env", override=False)

CANONICAL_SCHEMA_VERSION = "2026.12.24.3"
_CONFIG_LOGGER = logging.getLogger("mockstra.config")


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    cleaned = str(value).strip().lower()
    if not cleaned:
        return default
    return cleaned in {"1", "true", "yes", "on"}


def _as_int(value: Any, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    cleaned = str(value).strip()
    if not cleaned:
        return default
    return int(cleaned)


def _is_placeholder_secret(value: str) -> bool:
    cleaned = value.strip()
    return (
        not cleaned
        or cleaned.startswith("REPLACE_WITH_")
        or cleaned.startswith("CHANGE_TO_")
    )


def _resolve_sqlite_path(
    raw_path: str,
    *,
    env: str,
    testing: bool,
    var_name: str,
    default_filename: str,
) -> str:
    cleaned = raw_path.strip()
    if cleaned == ":memory:":
        if env == "production" and not testing:
            raise RuntimeError(f"In-memory SQLite database ({var_name}) is forbidden when FLASK_ENV=production.")
        return ":memory:"
    if not cleaned:
        if env == "production" and not testing:
            raise RuntimeError(f"{var_name} must be explicitly set to an absolute path in production.")
        return str((BACKEND_ROOT / "instance" / default_filename).resolve())

    candidate = Path(cleaned)
    if env == "production" and not testing and not candidate.is_absolute():
        raise RuntimeError(
            f"{var_name} must be an absolute filesystem path in production (never a relative fallback)."
        )
    resolved = candidate if candidate.is_absolute() else (BACKEND_ROOT / candidate)
    return str(resolved.resolve())


def _derive_sibling_admin_path(customer_db_path: str) -> str:
    if customer_db_path == ":memory:":
        return ":memory:"
    cust = Path(customer_db_path).resolve()
    if cust.name == "mockstra_customer_banking.db":
        return str(cust.with_name("mockstra_owner_admin_security.db"))
    return str(cust.with_name(f"{cust.stem}.owner_admin_security{cust.suffix or '.db'}"))


def build_config(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build runtime Flask configuration dict with strictly separated Customer (DB1) and Admin (DB2) SQLite paths."""
    override_map = dict(overrides or {})
    env = str(override_map.get("FLASK_ENV", os.getenv("FLASK_ENV", "development"))).strip().lower()
    testing = bool(override_map.get("TESTING", False))

    raw_secret = str(override_map.get("SECRET_KEY", os.getenv("SECRET_KEY", ""))).strip()
    if _is_placeholder_secret(raw_secret):
        if env == "production" and not testing:
            raise RuntimeError("SECRET_KEY must be set explicitly in production.")
        # Ephemeral dev/test secret per process — never reused in production
        raw_secret = secrets.token_urlsafe(48)

    if "SQLITE_CUSTOMER_DB_PATH" in override_map:
        raw_cust_path = str(override_map["SQLITE_CUSTOMER_DB_PATH"])
    elif "SQLITE_DB_PATH" in override_map:
        raw_cust_path = str(override_map["SQLITE_DB_PATH"])
    else:
        default_cust_dev = str((BACKEND_ROOT / "instance" / "mockstra_customer_banking.db").resolve())
        env_cust_primary = (os.getenv("SQLITE_CUSTOMER_DB_PATH") or "").strip()
        env_cust_alias = (os.getenv("SQLITE_DB_PATH") or "").strip()
        if env_cust_primary and env_cust_alias:
            p1 = _resolve_sqlite_path(
                env_cust_primary,
                env=env,
                testing=testing,
                var_name="SQLITE_CUSTOMER_DB_PATH",
                default_filename="mockstra_customer_banking.db",
            )
            p2 = _resolve_sqlite_path(
                env_cust_alias,
                env=env,
                testing=testing,
                var_name="SQLITE_DB_PATH",
                default_filename="mockstra_customer_banking.db",
            )
            if p1 != p2:
                _CONFIG_LOGGER.warning(
                    "SQLITE_CUSTOMER_DB_PATH and SQLITE_DB_PATH resolve to different paths; using SQLITE_CUSTOMER_DB_PATH (%s).",
                    p1,
                )
        env_cust = env_cust_primary or env_cust_alias
        raw_cust_path = env_cust if env_cust else ("" if env == "production" and not testing else default_cust_dev)

    customer_db_path = _resolve_sqlite_path(
        raw_cust_path,
        env=env,
        testing=testing,
        var_name="SQLITE_CUSTOMER_DB_PATH",
        default_filename="mockstra_customer_banking.db",
    )

    cust_overridden = ("SQLITE_CUSTOMER_DB_PATH" in override_map) or ("SQLITE_DB_PATH" in override_map)
    if "SQLITE_ADMIN_DB_PATH" in override_map:
        raw_admin_path = str(override_map["SQLITE_ADMIN_DB_PATH"])
    elif cust_overridden or testing:
        # Never inherit a live DB2 path from .env when callers override DB1 or run under TESTING=True
        raw_admin_path = (
            ""
            if env == "production" and not testing and not cust_overridden
            else _derive_sibling_admin_path(customer_db_path)
        )
    else:
        env_admin = (os.getenv("SQLITE_ADMIN_DB_PATH") or "").strip()
        if env_admin:
            raw_admin_path = env_admin
        elif env == "production" and not testing:
            raw_admin_path = ""
        else:
            raw_admin_path = _derive_sibling_admin_path(customer_db_path)

    admin_db_path = _resolve_sqlite_path(
        raw_admin_path,
        env=env,
        testing=testing,
        var_name="SQLITE_ADMIN_DB_PATH",
        default_filename="mockstra_owner_admin_security.db",
    )

    if customer_db_path != ":memory:" and admin_db_path != ":memory:":
        if Path(customer_db_path).resolve() == Path(admin_db_path).resolve():
            raise RuntimeError(
                "SQLITE_CUSTOMER_DB_PATH and SQLITE_ADMIN_DB_PATH MUST point to two physically separate SQLite files."
            )

    default_cors = "" if (env == "production" and not testing) else "http://localhost:5173,http://127.0.0.1:5173"
    cors_env = os.getenv("CORS_ALLOWED_ORIGINS")
    cors_raw = override_map.get("CORS_ALLOWED_ORIGINS", default_cors if cors_env is None else cors_env)
    if isinstance(cors_raw, (list, tuple, set)):
        cors_origins = [str(origin).strip() for origin in cors_raw if str(origin).strip()]
    else:
        cors_origins = [origin.strip() for origin in str(cors_raw).split(",") if origin.strip()]

    default_auto_init = False if (env == "production" and not testing) else True
    allow_auto_init = _as_bool(
        override_map.get("ALLOW_AUTO_DB_INIT"),
        _as_bool(os.getenv("ALLOW_AUTO_DB_INIT"), default_auto_init),
    )

    raw_owner_key = str(override_map.get("OWNER_ENCRYPTION_KEY", os.getenv("OWNER_ENCRYPTION_KEY", ""))).strip()
    if _is_placeholder_secret(raw_owner_key):
        raw_owner_key = ""
    if not raw_owner_key and env == "production" and not testing:
        raise RuntimeError("OWNER_ENCRYPTION_KEY must be set explicitly in production.")

    llm_api_key = os.getenv("LLM_API_KEY", "").strip()
    voice_stt_provider = os.getenv("VOICE_STT_PROVIDER", "").strip().lower()
    voice_tts_provider = os.getenv("VOICE_TTS_PROVIDER", "").strip().lower()

    cfg: dict[str, Any] = {
        "FLASK_ENV": env,
        "TESTING": testing,
        "SECRET_KEY": raw_secret,
        "OWNER_ENCRYPTION_KEY": raw_owner_key,
        "SESSION_COOKIE_NAME": "mockstra_session",
        "SESSION_COOKIE_SECURE": _as_bool(os.getenv("SESSION_COOKIE_SECURE"), env == "production"),
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_TTL_HOURS": _as_int(os.getenv("SESSION_TTL_HOURS"), 12),
        "CORS_ALLOWED_ORIGINS": cors_origins,
        "MAX_UPLOAD_BYTES": _as_int(os.getenv("MAX_UPLOAD_BYTES"), 10 * 1024 * 1024),
        # Opt-in WSGI ProxyFix (enable ONLY behind a trusted reverse proxy)
        "TRUST_PROXY_HEADERS": _as_bool(
            override_map.get("TRUST_PROXY_HEADERS", os.getenv("TRUST_PROXY_HEADERS")), False
        ),
        "PROXY_FIX_X_FOR": max(0, _as_int(override_map.get("PROXY_FIX_X_FOR", os.getenv("PROXY_FIX_X_FOR")), 1)),
        "PROXY_FIX_X_PROTO": max(0, _as_int(override_map.get("PROXY_FIX_X_PROTO", os.getenv("PROXY_FIX_X_PROTO")), 1)),
        "PROXY_FIX_X_HOST": max(0, _as_int(override_map.get("PROXY_FIX_X_HOST", os.getenv("PROXY_FIX_X_HOST")), 1)),
        "PROXY_FIX_X_PREFIX": max(0, _as_int(override_map.get("PROXY_FIX_X_PREFIX", os.getenv("PROXY_FIX_X_PREFIX")), 0)),
        # Dual Physical SQLite Databases
        "SQLITE_DB_PATH": customer_db_path,  # backwards-compatible alias for Database 1
        "SQLITE_CUSTOMER_DB_PATH": customer_db_path,
        "SQLITE_ADMIN_DB_PATH": admin_db_path,
        "SQLITE_BUSY_TIMEOUT_MS": _as_int(os.getenv("SQLITE_BUSY_TIMEOUT_MS"), 10_000),
        "ALLOW_AUTO_DB_INIT": allow_auto_init,
        "SCHEMA_VERSION": CANONICAL_SCHEMA_VERSION,
        # Mandatory locked prefixes (never auto-mutated)
        "ACCOUNT_NUMBER_PREFIX": os.getenv("ACCOUNT_NUMBER_PREFIX", "482916375028").strip(),
        "MOCK_IFSC_PREFIX": os.getenv("MOCK_IFSC_PREFIX", "MOCK").strip().upper(),
        # Brevo SMTP ONLY
        "SMTP_HOST": os.getenv("SMTP_HOST", "smtp-relay.brevo.com").strip(),
        "SMTP_PORT": _as_int(os.getenv("SMTP_PORT"), 587),
        "SMTP_USERNAME": os.getenv("SMTP_USERNAME", "").strip(),
        "SMTP_PASSWORD": os.getenv("SMTP_PASSWORD", "").strip(),
        "SMTP_SENDER_EMAIL": os.getenv("SMTP_SENDER_EMAIL", "").strip(),
        "SMTP_SENDER_NAME": os.getenv("SMTP_SENDER_NAME", "Mockstra Bank").strip(),
        "SMTP_USE_TLS": _as_bool(os.getenv("SMTP_USE_TLS"), True),
        # OTP Controls (Per-Person 5/hr & 10/day + purpose tracking)
        "OTP_LENGTH": _as_int(os.getenv("OTP_LENGTH"), 6),
        "OTP_EXPIRY_MINUTES": _as_int(os.getenv("OTP_EXPIRY_MINUTES"), 5),
        "OTP_RESEND_COOLDOWN": _as_int(os.getenv("OTP_RESEND_COOLDOWN"), 60),
        "OTP_MAX_ATTEMPTS": _as_int(os.getenv("OTP_MAX_ATTEMPTS"), 5),
        "OTP_HOURLY_LIMIT_PER_EMAIL": _as_int(os.getenv("OTP_HOURLY_LIMIT_PER_EMAIL"), 5),
        "OTP_DAILY_LIMIT_PER_EMAIL": _as_int(os.getenv("OTP_DAILY_LIMIT_PER_EMAIL"), 10),
        # Transaction limits (paise)
        "SINGLE_DEPOSIT_MAX_PAISE": _as_int(os.getenv("SINGLE_DEPOSIT_MAX_PAISE"), 50_000_000),
        "SINGLE_WITHDRAWAL_MAX_PAISE": _as_int(os.getenv("SINGLE_WITHDRAWAL_MAX_PAISE"), 10_000_000),
        "SINGLE_ATM_MAX_PAISE": _as_int(os.getenv("SINGLE_ATM_MAX_PAISE"), 5_000_000),
        "SINGLE_TRANSFER_MAX_PAISE": _as_int(os.getenv("SINGLE_TRANSFER_MAX_PAISE"), 25_000_000),
        # AI / LLM / RAG / Voice / Search
        "LLM_PROVIDER": os.getenv("LLM_PROVIDER", "unconfigured").strip().lower(),
        "LLM_API_KEY": llm_api_key,
        "LLM_MODEL": os.getenv("LLM_MODEL", "").strip(),
        "LLM_BASE_URL": os.getenv("LLM_BASE_URL", "").strip(),
        "EMBEDDING_PROVIDER": os.getenv("EMBEDDING_PROVIDER", "").strip().lower(),
        "EMBEDDING_MODEL": os.getenv("EMBEDDING_MODEL", "").strip(),
        "EMBEDDING_API_KEY": os.getenv("EMBEDDING_API_KEY", "").strip(),
        "OCR_PROVIDER": os.getenv("OCR_PROVIDER", "local").strip().lower(),
        "TESSERACT_CMD": os.getenv("TESSERACT_CMD", "").strip(),
        "PADDLEOCR_PYTHON": os.getenv("PADDLEOCR_PYTHON", "").strip(),
        "PADDLEOCR_VERSION": os.getenv("PADDLEOCR_VERSION", "PP-OCRv4").strip(),
        "OCR_TIMEOUT_SECONDS": _as_int(os.getenv("OCR_TIMEOUT_SECONDS"), 120),
        "VOICE_STT_PROVIDER": voice_stt_provider,
        "VOICE_STT_API_KEY": os.getenv("VOICE_STT_API_KEY", "").strip(),
        "VOICE_STT_MODEL": os.getenv("VOICE_STT_MODEL", "").strip(),
        "VOICE_TTS_PROVIDER": voice_tts_provider,
        "VOICE_TTS_API_KEY": os.getenv("VOICE_TTS_API_KEY", "").strip(),
        "VOICE_TTS_MODEL": os.getenv("VOICE_TTS_MODEL", "").strip(),
        "VOICE_TTS_VOICE": os.getenv("VOICE_TTS_VOICE", "").strip(),
        "VOICE_WORKER_PYTHON": os.getenv("VOICE_WORKER_PYTHON", "").strip(),
        "VOICE_WHISPER_MODEL": os.getenv("VOICE_WHISPER_MODEL", "base").strip(),
        "VOICE_WHISPER_CACHE_DIR": os.getenv("VOICE_WHISPER_CACHE_DIR", "").strip(),
        "VOICE_PIPER_DIR": os.getenv("VOICE_PIPER_DIR", "").strip(),
        "VOICE_INDICCONFORMER_URL": os.getenv("VOICE_INDICCONFORMER_URL", "").strip(),
        "WEB_SEARCH_PROVIDER": os.getenv("WEB_SEARCH_PROVIDER", "").strip().lower(),
        "WEB_SEARCH_API_KEY": os.getenv("WEB_SEARCH_API_KEY", "").strip(),
        "ALLOW_DEV_SEED": _as_bool(os.getenv("ALLOW_DEV_SEED"), False),
        # Optional non-hardcoded env fallback for legacy/test setups; primary store is encrypted Database 2
        "OWNER_FULL_NAME": (
            os.getenv("OWNER_FULL_NAME") or os.getenv("OWNER_DISPLAY_NAME") or ""
        ).strip(),
        "OWNER_DOB": (
            os.getenv("OWNER_DOB") or os.getenv("OWNER_DATE_OF_BIRTH") or ""
        ).strip(),
        "OWNER_EMAIL": os.getenv("OWNER_EMAIL", "").strip().lower(),
        "OWNER_PRINCIPAL_ID": os.getenv("OWNER_PRINCIPAL_ID", "").strip(),
    }

    if override_map:
        normalized_keys = {
            "SECRET_KEY",
            "OWNER_ENCRYPTION_KEY",
            "SQLITE_DB_PATH",
            "SQLITE_CUSTOMER_DB_PATH",
            "SQLITE_ADMIN_DB_PATH",
            "ALLOW_AUTO_DB_INIT",
            "CORS_ALLOWED_ORIGINS",
            "TRUST_PROXY_HEADERS",
            "PROXY_FIX_X_FOR",
            "PROXY_FIX_X_PROTO",
            "PROXY_FIX_X_HOST",
            "PROXY_FIX_X_PREFIX",
        }
        for key, value in override_map.items():
            if key not in normalized_keys:
                cfg[key] = value
        if "SESSION_COOKIE_SECURE" in override_map:
            cfg["SESSION_COOKIE_SECURE"] = _as_bool(
                override_map["SESSION_COOKIE_SECURE"], env == "production"
            )
        if "ALLOW_DEV_SEED" in override_map:
            cfg["ALLOW_DEV_SEED"] = _as_bool(override_map["ALLOW_DEV_SEED"], False)
    return cfg
