"""Approval decision records."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Enum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from gate.db_types import TimestampUUIDMixin, UtcDateTime
from gate.extensions import Base

APPROVAL_DECISIONS: tuple[str, ...] = ("approved", "returned")


class Approval(TimestampUUIDMixin, Base):
    """Approval or return decision recorded per workflow step."""

    __tablename__ = "approvals"

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step_no: Mapped[int] = mapped_column(Integer, nullable=False)
    required_role: Mapped[str] = mapped_column(String(32), nullable=False)
    approver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    decision: Mapped[str] = mapped_column(
        Enum(*APPROVAL_DECISIONS, name="approval_decision_enum", native_enum=False),
        nullable=False,
    )
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
