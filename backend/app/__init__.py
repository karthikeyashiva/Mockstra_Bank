"""Mockstra Bank Flask application factory (SQLite ONLY, restrictive CORS, security headers)."""

from __future__ import annotations

from typing import Any

from flask import Flask, Response, make_response, request
from werkzeug.middleware.proxy_fix import ProxyFix

from app.config import build_config
from app.extensions import init_extensions
from app.routes import ALL_BLUEPRINTS
from app.utils.errors import ok_response, register_error_handlers


def create_app(config_overrides: dict[str, Any] | None = None) -> Flask:
    """Create and configure the Mockstra Bank Flask REST API application."""
    app = Flask("mockstra_bank")
    cfg = build_config(config_overrides)
    app.config.update(cfg)
    app.config["MAX_CONTENT_LENGTH"] = int(app.config.get("MAX_UPLOAD_BYTES", 10 * 1024 * 1024)) + 1_048_576

    if bool(app.config.get("TRUST_PROXY_HEADERS", False)):
        app.wsgi_app = ProxyFix(  # type: ignore[method-assign]
            app.wsgi_app,
            x_for=max(0, int(app.config.get("PROXY_FIX_X_FOR", 1))),
            x_proto=max(0, int(app.config.get("PROXY_FIX_X_PROTO", 1))),
            x_host=max(0, int(app.config.get("PROXY_FIX_X_HOST", 1))),
            x_prefix=max(0, int(app.config.get("PROXY_FIX_X_PREFIX", 0))),
        )

    init_extensions(app)
    register_error_handlers(app)

    for bp in ALL_BLUEPRINTS:
        app.register_blueprint(bp)

    @app.get("/api/health")
    def route_health():
        return ok_response(
            {
                "status": "ok",
                "service": "Mockstra Bank API",
                "database": "sqlite",
            }
        )

    @app.before_request
    def _handle_cors_preflight() -> Response | None:
        if request.method == "OPTIONS" and request.path.startswith("/api/"):
            resp = make_response("", 204)
            return resp
        return None

    @app.after_request
    def _apply_cors_and_security_headers(response: Response) -> Response:
        origin = request.headers.get("Origin", "").strip()
        allowed_origins = set(app.config.get("CORS_ALLOWED_ORIGINS") or [])
        if origin and origin in allowed_origins:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Headers"] = (
                "Content-Type, X-CSRF-Token, Idempotency-Key, X-ATM-Session-Token, X-Owner-Session-Token"
            )
            response.headers["Access-Control-Allow-Methods"] = (
                "GET, POST, PUT, PATCH, DELETE, OPTIONS"
            )
            response.headers.add("Vary", "Origin")

        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "camera=(), geolocation=()")
        response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        if request.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
            if response.mimetype == "application/json":
                response.headers.setdefault(
                    "Content-Security-Policy",
                    "default-src 'none'; frame-ancestors 'none'",
                )
        if str(app.config.get("FLASK_ENV", "")).lower() == "production" and request.is_secure:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response

    return app
