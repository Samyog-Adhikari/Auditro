"""OCR pages, extracted fields, and layout profile models."""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Enum, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from gate.db_types import JSON_VARIANT, TimestampUUIDMixin, UtcDateTime
from gate.extensions import Base

FIELD_STATUSES: tuple[str, ...] = ("template", "accepted", "unverified", "verified", "corrected")


class OcrPage(TimestampUUIDMixin, Base):
    """OCR result per page and pass, cached by document SHA-256."""

    __tablename__ = "ocr_pages"

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    page_no: Mapped[int] = mapped_column(Integer, nullable=False)
    pass_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    engine: Mapped[str] = mapped_column(String(64), default="tesseract5", nullable=False)
    langs: Mapped[str] = mapped_column(String(32), default="eng+nep", nullable=False)
    mean_conf: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0"), nullable=False)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    words: Mapped[list[dict[str, Any]]] = mapped_column(JSON_VARIANT, default=list, nullable=False)
    rotation: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    deskew_deg: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"), nullable=False)


class ExtractedField(TimestampUUIDMixin, Base):
    """Extracted submission field with OCR evidence and human verification state."""

    __tablename__ = "extracted_fields"

    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rounds.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("documents.id"),
        nullable=True,
    )
    field: Mapped[str] = mapped_column(String(128), nullable=False)
    value_raw: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_ocr: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_final: Mapped[str | None] = mapped_column(Text, nullable=True)
    page_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bbox: Mapped[list[float] | None] = mapped_column(JSON_VARIANT, nullable=True)
    method: Mapped[str] = mapped_column(String(32), default="template", nullable=False)
    ocr_conf: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("1"), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*FIELD_STATUSES, name="extracted_field_status_enum", native_enum=False),
        default="unverified",
        nullable=False,
    )
    verified_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)


class LayoutProfile(TimestampUUIDMixin, Base):
    """Deterministic vendor/client extraction zone profile."""

    __tablename__ = "layout_profiles"

    client_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clients.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    gate: Mapped[str] = mapped_column(String(32), nullable=False)
    match: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False)
    fields: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
