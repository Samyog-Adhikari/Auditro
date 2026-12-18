"""Pydantic v2 request and response schemas for `/api/v1` endpoints."""
from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from gate.utils.money import parse_decimal


class ClientCreateSchema(BaseModel):
    """Payload to create a client master record."""

    code: str = Field(min_length=1, max_length=32)
    legal_name: str = Field(min_length=1, max_length=255)
    pan: str = Field(min_length=1, max_length=32)
    vat_registered: bool = False
    vat_no: str | None = None
    pan_required_on_invoice: bool = True
    invoice_series: str = ""
    payment_terms_days: int = Field(default=30, ge=0, le=365)
    risk_level: Literal["low", "medium", "high"] = "low"
    is_active: bool = True
    notes: str | None = None
    drive_folder_id: str | None = None
    drive_inbox_ids: dict[str, str] = Field(default_factory=dict)
    drive_output_id: str | None = None
    drive_approved_id: str | None = None
    drive_archive_id: str | None = None


class ClientUpdateSchema(BaseModel):
    """Payload to patch a client master record."""

    legal_name: str | None = Field(default=None, min_length=1, max_length=255)
    pan: str | None = Field(default=None, min_length=1, max_length=32)
    vat_registered: bool | None = None
    vat_no: str | None = None
    pan_required_on_invoice: bool | None = None
    invoice_series: str | None = None
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    risk_level: Literal["low", "medium", "high"] | None = None
    is_active: bool | None = None
    notes: str | None = None
    drive_folder_id: str | None = None
    drive_inbox_ids: dict[str, str] | None = None
    drive_output_id: str | None = None
    drive_approved_id: str | None = None
    drive_archive_id: str | None = None


class ServiceItemCreateSchema(BaseModel):
    """Payload to add a service item to a client's catalogue."""

    service_name: str = Field(min_length=1, max_length=255)
    default_rate: str | Decimal
    unit: str = Field(default="unit", min_length=1, max_length=32)
    vat_applicable: bool = True
    tds_applicable: bool = False
    tds_category: str | None = None
    is_active: bool = True

    @field_validator("default_rate")
    @classmethod
    def _validate_rate(cls, val: str | Decimal) -> Decimal:
        dec = parse_decimal(val)
        if dec < Decimal("0"):
            raise ValueError("default_rate cannot be negative.")
        return dec


class ServiceItemUpdateSchema(BaseModel):
    """Payload to update a client service item."""

    service_name: str | None = Field(default=None, min_length=1, max_length=255)
    default_rate: str | Decimal | None = None
    unit: str | None = Field(default=None, min_length=1, max_length=32)
    vat_applicable: bool | None = None
    tds_applicable: bool | None = None
    tds_category: str | None = None
    is_active: bool | None = None

    @field_validator("default_rate")
    @classmethod
    def _validate_rate(cls, val: str | Decimal | None) -> Decimal | None:
        if val is None:
            return None
        dec = parse_decimal(val)
        if dec < Decimal("0"):
            raise ValueError("default_rate cannot be negative.")
        return dec


class TicketCancelSchema(BaseModel):
    """Optional reason when cancelling a ticket."""

    reason: str | None = None


class TicketRequeueSchema(BaseModel):
    """Optional note when admin requeues an Error ticket."""

    note: str | None = None
