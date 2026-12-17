"""Approved history facts, counterparties, and waiver exceptions models."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, Date, Enum, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from gate.db_types import JSON_VARIANT, TimestampUUIDMixin, UtcDateTime
from gate.extensions import Base

HISTORY_TRUST_LEVELS: tuple[str, ...] = ("high", "medium", "legacy-unverified")
WAIVER_STATUSES: tuple[str, ...] = ("active", "expired", "revoked")


class Counterparty(TimestampUUIDMixin, Base):
    """Known buyer or vendor per client for duplicate and PAN-change checks."""

    __tablename__ = "counterparties"

    client_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    pan: Mapped[str | None] = mapped_column(String(32), nullable=True)
    first_seen: Mapped[date] = mapped_column(Date, nullable=False)
    last_seen: Mapped[date] = mapped_column(Date, nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class HistoryFact(TimestampUUIDMixin, Base):
    """Immutable approved or backfilled client history record."""

    __tablename__ = "history_facts"
    __table_args__ = (
        Index("ix_history_client_gate_type_key", "client_id", "gate", "fact_type", "key"),
        Index("ix_history_client_period", "client_id", "period_bs"),
    )

    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), nullable=False)
    gate: Mapped[str] = mapped_column(String(32), nullable=False)
    fact_type: Mapped[str] = mapped_column(String(64), nullable=False)
    key: Mapped[str] = mapped_column(String(255), nullable=False)
    period_bs: Mapped[str] = mapped_column(String(16), nullable=False)
    date_bs: Mapped[str] = mapped_column(String(16), nullable=False)
    date_ad: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    counterparty_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("counterparties.id"),
        nullable=True,
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, default=dict, nullable=False)
    source_ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tickets.id"),
        nullable=True,
    )
    source_drive_file_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_revision: Mapped[str | None] = mapped_column(String(128), nullable=True)
    trust: Mapped[str] = mapped_column(
        Enum(*HISTORY_TRUST_LEVELS, name="history_trust_enum", native_enum=False),
        default="high",
        nullable=False,
    )
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("history_facts.id"),
        nullable=True,
    )


class ExceptionWaiver(TimestampUUIDMixin, Base):
    """Accepted senior exception suppressing a history-based finding."""

    __tablename__ = "exceptions"

    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), nullable=False)
    gate: Mapped[str] = mapped_column(String(32), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(32), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    status: Mapped[str] = mapped_column(
        Enum(*WAIVER_STATUSES, name="waiver_status_enum", native_enum=False),
        default="active",
        nullable=False,
    )
