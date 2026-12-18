"""Consistent JSON error handling for domain, validation, and HTTP errors."""
from __future__ import annotations

from flask import Flask, Response, g, jsonify
from pydantic import ValidationError as PydanticValidationError
from werkzeug.exceptions import HTTPException

from gate.exceptions import (
    AccessDeniedError,
    GateError,
    InvalidTransition,
    SubmissionParseError,
)

__all__ = [
    "AccessDeniedError",
    "GateError",
    "InvalidTransition",
    "SubmissionParseError",
    "register_error_handlers",
]


def _error_response(code: str, message: str, status_code: int) -> tuple[Response, int]:
    correlation_id = getattr(g, "correlation_id", "")
    payload = {
        "error": {
            "code": code,
            "message": message,
            "correlation_id": correlation_id,
        }
    }
    return jsonify(payload), status_code


def register_error_handlers(app: Flask) -> None:
    """Register unified domain, validation, and HTTP error handlers."""

    @app.errorhandler(GateError)
    def handle_gate_error(exc: GateError) -> tuple[Response, int]:
        return _error_response(exc.code, exc.message, exc.status_code)

    @app.errorhandler(PydanticValidationError)
    def handle_pydantic_error(exc: PydanticValidationError) -> tuple[Response, int]:
        return _error_response("VALIDATION_ERROR", str(exc), 422)

    @app.errorhandler(HTTPException)
    def handle_http_error(exc: HTTPException) -> tuple[Response, int]:
        code = (exc.name or "HTTP_ERROR").upper().replace(" ", "_")
        return _error_response(code, exc.description or exc.name or "HTTP error", exc.code or 500)
