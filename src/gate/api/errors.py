"""Domain exceptions and consistent JSON error handling."""
from __future__ import annotations

from flask import Flask, Response, g, jsonify
from pydantic import ValidationError as PydanticValidationError
from werkzeug.exceptions import HTTPException


class GateError(Exception):
    """Base domain exception mapped to the standard JSON error envelope."""

    status_code: int = 400
    code: str = "GATE_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code


class InvalidTransition(GateError):
    """Raised when a ticket state transition is not permitted."""

    status_code = 409
    code = "TICKET_STATE_INVALID"


class SubmissionParseError(GateError):
    """Raised when an input file cannot be parsed into a submission."""

    status_code = 422
    code = "SUBMISSION_PARSE_ERROR"


class AccessDeniedError(GateError):
    """Raised when role or Google Drive access checks fail."""

    status_code = 403
    code = "DRIVE_ACCESS_DENIED"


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
