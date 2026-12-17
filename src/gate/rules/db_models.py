"""Database metadata records for versioned rule sets."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Date, Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from gate.db_types import TimestampUUIDMixin, UtcDateTime
from gate.extensions import Base

RULE_SET_STATUSES: tuple[str, ...] = ("draft", "approved", "retired")


class RuleSetRecord(TimestampUUIDMixin, Base):
    """Persisted metadata and approval state for git-versioned YAML rules."""

    __tablename__ = "rule_sets"
    __table_args__ = (UniqueConstraint("gate", "version", name="uq_rule_sets_gate_version"),)

    gate: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*RULE_SET_STATUSES, name="rule_set_status_enum", native_enum=False),
        default="draft",
        nullable=False,
    )
    git_commit: Mapped[str] = mapped_column(String(64), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    effective_from_bs: Mapped[str | None] = mapped_column(String(16), nullable=True)
    effective_from_ad: Mapped[date | None] = mapped_column(Date, nullable=True)
