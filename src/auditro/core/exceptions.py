"""Domain exceptions shared across Auditro core, data, services, and UI."""
from __future__ import annotations


class GateError(Exception):
    """Base domain exception with structured error code."""

    code: str = "GATE_ERROR"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code


class InvalidTransition(GateError):
    """Raised when a ticket or task state transition is not permitted."""

    code = "STATE_TRANSITION_INVALID"


class TaskAlreadyClaimedError(GateError):
    """Raised when another staff member claimed a daily task first."""

    code = "TASK_ALREADY_CLAIMED"


class SubmissionParseError(GateError):
    """Raised when an input file cannot be parsed into a submission."""

    code = "SUBMISSION_PARSE_ERROR"


class AccessDeniedError(GateError):
    """Raised when role, RLS, or Google Drive access checks fail."""

    code = "ACCESS_DENIED"


class AuthError(GateError):
    """Raised when authentication or session refresh fails."""

    code = "AUTH_ERROR"
