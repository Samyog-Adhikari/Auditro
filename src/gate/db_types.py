"""Shared SQLAlchemy 2.0 column types, mixins, and enum constants."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Text, Uuid
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from gate.utils.dates_bs import utc_now

JSON_VARIANT: Any = JSONB().with_variant(JSON(), "sqlite")
TEXT_ARRAY_VARIANT: Any = ARRAY(Text()).with_variant(JSON(), "sqlite")


class UtcDateTime(TypeDecorator[datetime]):
    """Store UTC timestamps and ensure timezone-aware UTC datetimes on load."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=utc_now().tzinfo)
        return value.astimezone(utc_now().tzinfo)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=utc_now().tzinfo)
        return value


class TimestampUUIDMixin:
    """Common UUID primary key plus UTC created_at/updated_at timestamps."""

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UtcDateTime(),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )
