"""Shared Pydantic request parsing helper for Flask blueprints."""

from __future__ import annotations

from typing import TypeVar

from flask import request
from pydantic import BaseModel, ValidationError

from app.utils.errors import ApiError

TModel = TypeVar("TModel", bound=BaseModel)


def parse_json_body(model_cls: type[TModel]) -> TModel:
    """Parse JSON request body cleanly with Pydantic v2 field-level error reporting."""
    raw = request.get_json(silent=True)
    if raw is None or not isinstance(raw, dict):
        raise ApiError("INVALID_JSON", "Valid JSON request object is required.", 400)
    try:
        return model_cls.model_validate(raw)
    except ValidationError as exc:
        field_errors: dict[str, str] = {}
        first_msg = "Validation failed."
        for err in exc.errors():
            loc = ".".join(str(p) for p in err.get("loc", [])) or "body"
            msg = str(err.get("msg", "Invalid value")).removeprefix("Value error, ")
            if loc not in field_errors:
                field_errors[loc] = msg
            if first_msg == "Validation failed.":
                first_msg = msg
        raise ApiError("VALIDATION_ERROR", first_msg, 422, field_errors=field_errors)
