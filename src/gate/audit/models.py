"""Append-only audit log model."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from gate.db_types import JSON_VARIANT, UtcDateTime
from gate.extensions import Base
from gate.utils.dates_bs import utc_now


class AuditLog(Base):
    """Immutable audit log entry (INSERT + SELECT only for app DB role)."""

    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_entity_at", "entity_type", "entity_id", "at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    at: Mapped[datetime] = mapped_column(UtcDateTime(), default=utc_now, nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    before: Mapped[dict[str, Any] | None] = mapped_column(JSON_VARIANT, nullable=True)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSON_VARIANT, nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    correlation_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
