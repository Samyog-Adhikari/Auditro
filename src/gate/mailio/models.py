"""Inbound and outbound email tracking models."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Enum, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from gate.db_types import TEXT_ARRAY_VARIANT, TimestampUUIDMixin, UtcDateTime
from gate.extensions import Base

MAIL_DIRECTIONS: tuple[str, ...] = ("in", "out")
MAIL_STATUSES: tuple[str, ...] = ("received", "processed", "rejected", "error")


class MailMessage(TimestampUUIDMixin, Base):
    """Persisted IMAP/SMTP message for idempotent intake and threading."""

    __tablename__ = "mail_messages"
    __table_args__ = (
        UniqueConstraint("direction", "message_id", name="uq_mail_direction_message_id"),
    )

    direction: Mapped[str] = mapped_column(
        Enum(*MAIL_DIRECTIONS, name="mail_direction_enum", native_enum=False),
        nullable=False,
    )
    mailbox: Mapped[str] = mapped_column(String(128), nullable=False)
    imap_uidvalidity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    imap_uid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    message_id: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    in_reply_to: Mapped[str | None] = mapped_column(String(512), nullable=True)
    references: Mapped[list[str]] = mapped_column(TEXT_ARRAY_VARIANT, default=list, nullable=False)
    from_addr: Mapped[str] = mapped_column(String(320), nullable=False)
    to_addrs: Mapped[str] = mapped_column(Text, nullable=False)
    subject: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    received_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tickets.id"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        Enum(*MAIL_STATUSES, name="mail_status_enum", native_enum=False),
        default="received",
        nullable=False,
    )
    raw_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
