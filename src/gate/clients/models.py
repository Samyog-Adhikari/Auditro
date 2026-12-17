"""Client master and service catalogue models."""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, Enum, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from gate.db_types import JSON_VARIANT, TimestampUUIDMixin
from gate.extensions import Base

RISK_LEVELS: tuple[str, ...] = ("low", "medium", "high")


class Client(TimestampUUIDMixin, Base):
    """Client master record used by intake, Drive ACL, and rules."""

    __tablename__ = "clients"

    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    legal_name: Mapped[str] = mapped_column(String(255), nullable=False)
    pan: Mapped[str] = mapped_column(String(32), nullable=False)
    vat_registered: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    vat_no: Mapped[str | None] = mapped_column(String(32), nullable=True)
    pan_required_on_invoice: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    invoice_series: Mapped[str] = mapped_column(Text, default="", nullable=False)
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    risk_level: Mapped[str] = mapped_column(
        Enum(*RISK_LEVELS, name="client_risk_enum", native_enum=False),
        default="low",
        nullable=False,
    )
    default_senior_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"),
        nullable=True,
    )
    default_partner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"),
        nullable=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    drive_folder_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    drive_inbox_ids: Mapped[dict[str, str]] = mapped_column(
        JSON_VARIANT,
        default=dict,
        nullable=False,
    )
    drive_output_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    drive_approved_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    drive_archive_id: Mapped[str | None] = mapped_column(String(128), nullable=True)

    services: Mapped[list[ClientService]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
    )


class ClientService(TimestampUUIDMixin, Base):
    """Agreed client service catalogue item."""

    __tablename__ = "client_services"

    client_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    service_name: Mapped[str] = mapped_column(String(255), nullable=False)
    default_rate: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), default="unit", nullable=False)
    vat_applicable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    tds_applicable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    tds_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    client: Mapped[Client] = relationship(back_populates="services")


def client_context_dict(client: Client) -> dict[str, Any]:
    """Build a serializable client summary without sensitive logs."""
    return {
        "id": str(client.id),
        "code": client.code,
        "legal_name": client.legal_name,
        "vat_registered": client.vat_registered,
        "risk_level": client.risk_level,
        "is_active": client.is_active,
    }
