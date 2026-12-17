"""Append-only audit logging service."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from gate.audit.models import AuditLog
from gate.utils.dates_bs import utc_now


def record_audit(
    session: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: str | uuid.UUID,
    actor_id: uuid.UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    ip: str | None = None,
    correlation_id: str = "",
) -> AuditLog:
    """Append an immutable entry to audit_log within the caller's transaction."""
    entry = AuditLog(
        at=utc_now(),
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        before=before,
        after=after,
        ip=ip,
        correlation_id=correlation_id,
    )
    session.add(entry)
    return entry
