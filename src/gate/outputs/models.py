"""Generated output artifact tracking model (O1-O7)."""
from __future__ import annotations

import uuid

from sqlalchemy import Enum, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from gate.db_types import TimestampUUIDMixin
from gate.extensions import Base

OUTPUT_TYPES: tuple[str, ...] = ("O1", "O2", "O3", "O4", "O5", "O6", "O7")


class OutputArtifact(TimestampUUIDMixin, Base):
    """Tracks generated Gate outputs and their Drive file IDs."""

    __tablename__ = "outputs"

    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rounds.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    type: Mapped[str] = mapped_column(
        Enum(*OUTPUT_TYPES, name="output_type_enum", native_enum=False),
        nullable=False,
    )
    drive_file_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
