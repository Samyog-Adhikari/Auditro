"""Drive access-control protocol and M1 active-user default implementation."""
from __future__ import annotations

from typing import Protocol, cast

from flask import Flask
from sqlalchemy.orm import Session

from gate.api.errors import AccessDeniedError
from gate.auth.models import User
from gate.clients.models import Client


class DriveAccessChecker(Protocol):
    """Protocol implemented by Drive ACL enforcement (stubbed in M1, full Drive in M4)."""

    def can_access_client(
        self,
        session: Session,
        user: User,
        client: Client,
        *,
        action: str = "view",
        ticket_id: str | None = None,
    ) -> bool:
        """Return True if user may access client Drive resources for action."""


class ActiveUserDriveAccessStub:
    """M1 placeholder ACL checker allowing active users until Drive integration lands in M4."""

    def can_access_client(
        self,
        session: Session,
        user: User,
        client: Client,
        *,
        action: str = "view",
        ticket_id: str | None = None,
    ) -> bool:
        del session, client, action, ticket_id
        return bool(user.is_active)


def get_drive_acl(app: Flask) -> DriveAccessChecker:
    """Return the configured DriveAccessChecker from app extensions."""
    checker = app.extensions.get("gate_drive_acl")
    if checker is None:
        checker = ActiveUserDriveAccessStub()
        app.extensions["gate_drive_acl"] = checker
    return cast(DriveAccessChecker, checker)


def require_client_drive_access(
    app: Flask,
    session: Session,
    user: User,
    client: Client,
    *,
    action: str = "view",
    ticket_id: str | None = None,
) -> None:
    """Enforce Drive access on client resources or raise AccessDeniedError (403)."""
    checker = get_drive_acl(app)
    if not checker.can_access_client(session, user, client, action=action, ticket_id=ticket_id):
        raise AccessDeniedError("You do not have Google Drive access to this client.")
