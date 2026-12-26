"""Uniform JSON error types and Flask response helpers."""

from __future__ import annotations

from typing import Any

from flask import Flask, jsonify
from pydantic import ValidationError


class ApiError(Exception):
    """Domain error mapped cleanly into standard JSON error envelope."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        field_errors: dict[str, str] | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.field_errors = field_errors
        self.details = details


def ok_response(data: Any, message: str | None = None, status_code: int = 200):
    payload: dict[str, Any] = {"success": True, "data": data}
    if message:
        payload["message"] = message
    return jsonify(payload), status_code


def error_response(
    code: str,
    message: str,
    status_code: int = 400,
    field_errors: dict[str, str] | None = None,
    details: dict[str, Any] | None = None,
):
    err: dict[str, Any] = {"code": code, "message": message}
    if field_errors:
        err["fieldErrors"] = field_errors
    if details:
        err["details"] = details
    return jsonify({"success": False, "error": err}), status_code


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(ApiError)
    def _handle_api_error(exc: ApiError):
        return error_response(
            code=exc.code,
            message=exc.message,
            status_code=exc.status_code,
            field_errors=exc.field_errors,
            details=exc.details,
        )

    @app.errorhandler(ValidationError)
    def _handle_pydantic_error(exc: ValidationError):
        field_errors: dict[str, str] = {}
        for err in exc.errors():
            loc = ".".join(str(x) for x in err.get("loc", [])) or "body"
            field_errors[loc] = err.get("msg", "Invalid value.")
        return error_response(
            code="VALIDATION_ERROR",
            message="Please check the highlighted input fields.",
            status_code=422,
            field_errors=field_errors,
        )

    @app.errorhandler(404)
    def _handle_404(_err):
        return error_response("NOT_FOUND", "Requested resource was not found.", 404)

    @app.errorhandler(413)
    def _handle_413(_err):
        return error_response("PAYLOAD_TOO_LARGE", "Uploaded file exceeds server upload capacity limit.", 413)

    @app.errorhandler(405)
    def _handle_405(_err):
        return error_response("METHOD_NOT_ALLOWED", "HTTP method is not allowed for this route.", 405)

    @app.errorhandler(500)
    def _handle_500(_err):
        return error_response(
            "INTERNAL_SERVER_ERROR",
            "An unexpected internal server error occurred.",
            500,
        )
