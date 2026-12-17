"""Ticket, round, submission, attachment, and finding models."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from gate.db_types import JSON_VARIANT, TimestampUUIDMixin, UtcDateTime
from gate.extensions import Base

GATE_TYPES: tuple[str, ...] = ("bill", "vat", "tds", "ledger", "bank", "payroll", "itr", "mail")
TICKET_ORIGINS: tuple[str, ...] = ("mail", "drive")
TICKET_STATUSES: tuple[str, ...] = (
    "Submitted",
    "Rejected",
    "Unrouted",
    "Ingesting",
    "Unreadable",
    "Extracting",
    "NeedsVerification",
    "AutoChecking",
    "Returned",
    "GatePassed",
    "SeniorReview",
    "ReturnedBySenior",
    "AwaitingFinalApproval",
    "Approved",
    "Released",
    "Cancelled",
    "Error",
)
ROUND_RESULTS: tuple[str, ...] = ("pending", "passed", "failed")
FINDING_SEVERITIES: tuple[str, ...] = ("blocker", "major", "minor", "info")
FINDING_DIFF_STATUSES: tuple[str, ...] = ("new", "still_open", "resolved")


class TicketSequence(Base):
    """Atomic per-BS-year counter for QG-<BS_YEAR>-<0000> numbering."""

    __tablename__ = "ticket_sequences"

    bs_year: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_number: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Ticket(TimestampUUIDMixin, Base):
    """Review ticket spanning one or more submission rounds."""

    __tablename__ = "tickets"
    __table_args__ = (
        Index("ix_tickets_client_gate_status", "client_id", "gate", "status"),
        CheckConstraint("current_round >= 0", name="ck_tickets_round_nonneg"),
    )

    ticket_no: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    gate: Mapped[str] = mapped_column(
        Enum(*GATE_TYPES, name="gate_type_enum", native_enum=False),
        nullable=False,
    )
    origin: Mapped[str] = mapped_column(
        Enum(*TICKET_ORIGINS, name="ticket_origin_enum", native_enum=False),
        default="mail",
        nullable=False,
    )
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), nullable=False)
    submitter_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*TICKET_STATUSES, name="ticket_status_enum", native_enum=False),
        default="Submitted",
        nullable=False,
    )
    current_round: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    rule_set_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    opened_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    assigned_senior_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"),
        nullable=True,
    )

    rounds: Mapped[list[Round]] = relationship(
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="Round.round_no",
    )


class Round(TimestampUUIDMixin, Base):
    """Single submission-and-check iteration on a ticket."""

    __tablename__ = "rounds"
    __table_args__ = (
        UniqueConstraint("ticket_id", "round_no", name="uq_rounds_ticket_round_no"),
        Index("ix_rounds_ticket_round", "ticket_id", "round_no"),
    )

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"),
        nullable=False,
    )
    round_no: Mapped[int] = mapped_column(Integer, nullable=False)
    submitted_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    mail_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("mail_messages.id"),
        nullable=True,
    )
    submission_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rule_set_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    result: Mapped[str] = mapped_column(
        Enum(*ROUND_RESULTS, name="round_result_enum", native_enum=False),
        default="pending",
        nullable=False,
    )
    blockers: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    majors: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    minors: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    infos: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    checked_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)

    ticket: Mapped[Ticket] = relationship(back_populates="rounds")
    findings: Mapped[list[Finding]] = relationship(
        back_populates="round",
        cascade="all, delete-orphan",
    )


class Submission(TimestampUUIDMixin, Base):
    """Normalized parsed submission payload for a round."""

    __tablename__ = "submissions"

    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rounds.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    gate: Mapped[str] = mapped_column(
        Enum(*GATE_TYPES, name="submission_gate_enum", native_enum=False),
        nullable=False,
    )
    data: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False)
    source_file_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)


class Attachment(TimestampUUIDMixin, Base):
    """Raw attachment stored outside web root for a round."""

    __tablename__ = "attachments"

    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rounds.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)


class Finding(TimestampUUIDMixin, Base):
    """Rule finding produced for a round."""

    __tablename__ = "findings"
    __table_args__ = (Index("ix_findings_round_severity", "round_id", "severity"),)

    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rounds.id", ondelete="CASCADE"),
        nullable=False,
    )
    rule_id: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(
        Enum(*FINDING_SEVERITIES, name="finding_severity_enum", native_enum=False),
        nullable=False,
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    fix_hint: Mapped[str | None] = mapped_column(Text, nullable=True)
    location: Mapped[dict[str, Any] | None] = mapped_column(JSON_VARIANT, nullable=True)
    wiki_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status_vs_previous: Mapped[str] = mapped_column(
        Enum(*FINDING_DIFF_STATUSES, name="finding_diff_enum", native_enum=False),
        default="new",
        nullable=False,
    )
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON_VARIANT, nullable=True)

    round: Mapped[Round] = relationship(back_populates="findings")
