"""Domain exceptions shared across lower and higher Gate layers."""
from __future__ import annotations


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
