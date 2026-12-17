"""Google Drive pinned documents, sync state, and access audit log models."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, Enum, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from gate.db_types import TimestampUUIDMixin, UtcDateTime
from gate.extensions import Base

CAPTURE_TYPES: tuple[str, ...] = ("native_pdf", "scan", "photo", "excel", "docx", "other")


class Document(TimestampUUIDMixin, Base):
    """Pinned source file associated with a ticket round."""

    __tablename__ = "documents"

    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rounds.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    drive_file_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    drive_revision_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    drive_md5: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    pages: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    capture_type: Mapped[str] = mapped_column(
        Enum(*CAPTURE_TYPES, name="capture_type_enum", native_enum=False),
        default="other",
        nullable=False,
    )
    working_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    purged_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    source_changed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class DriveSyncState(TimestampUUIDMixin, Base):
    """Persisted Drive changes.list startPageToken per Shared Drive."""

    __tablename__ = "drive_sync_state"

    drive_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    page_token: Mapped[str] = mapped_column(String(256), nullable=False)
    last_success_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)


class DriveAccessLog(Base):
    """Audit record of every Drive read, write, impersonation, and denial."""

    __tablename__ = "drive_access_log"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False, index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    file_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    result: Mapped[str] = mapped_column(String(32), nullable=False)
    impersonated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tickets.id"), nullable=True)
