"""Client master and service catalogue services with audit logging."""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from gate.api.errors import GateError
from gate.audit.service import record_audit
from gate.clients.models import Client, ClientService
from gate.utils.money import quantize_money


def _client_snapshot(client: Client) -> dict[str, Any]:
    return {
        "code": client.code,
        "legal_name": client.legal_name,
        "pan": client.pan,
        "vat_registered": client.vat_registered,
        "vat_no": client.vat_no,
        "pan_required_on_invoice": client.pan_required_on_invoice,
        "invoice_series": client.invoice_series,
        "payment_terms_days": client.payment_terms_days,
        "risk_level": client.risk_level,
        "is_active": client.is_active,
        "drive_folder_id": client.drive_folder_id,
    }


def list_clients(
    session: Session,
    *,
    active: bool | None = None,
    query: str | None = None,
) -> list[Client]:
    """List clients ordered by code with optional active and text filters."""
    stmt = select(Client)
    if active is not None:
        stmt = stmt.where(Client.is_active == active)
    if query and query.strip():
        pattern = f"%{query.strip()}%"
        stmt = stmt.where(or_(Client.code.ilike(pattern), Client.legal_name.ilike(pattern)))
    stmt = stmt.order_by(Client.code.asc())
    return list(session.execute(stmt).scalars().all())


def get_client_or_404(session: Session, client_id: uuid.UUID) -> Client:
    """Return Client by UUID or raise 404 GateError."""
    client = session.get(Client, client_id)
    if client is None:
        raise GateError("Client not found.", code="CLIENT_NOT_FOUND", status_code=404)
    return client


def create_client(
    session: Session,
    data: dict[str, Any],
    *,
    actor_id: uuid.UUID,
    ip: str | None = None,
    correlation_id: str = "",
) -> Client:
    """Create a new client master record and write an audit entry."""
    code = str(data["code"]).strip().upper()
    existing = session.execute(select(Client).where(Client.code == code)).scalar_one_or_none()
    if existing is not None:
        raise GateError(
            f"Client code {code!r} already exists.",
            code="CLIENT_EXISTS",
            status_code=409,
        )

    client = Client(
        code=code,
        legal_name=str(data["legal_name"]).strip(),
        pan=str(data["pan"]).strip(),
        vat_registered=bool(data.get("vat_registered", False)),
        vat_no=data.get("vat_no"),
        pan_required_on_invoice=bool(data.get("pan_required_on_invoice", True)),
        invoice_series=str(data.get("invoice_series", "")),
        payment_terms_days=int(data.get("payment_terms_days", 30)),
        risk_level=str(data.get("risk_level", "low")),
        is_active=bool(data.get("is_active", True)),
        notes=data.get("notes"),
        drive_folder_id=data.get("drive_folder_id"),
        drive_inbox_ids=dict(data.get("drive_inbox_ids") or {}),
        drive_output_id=data.get("drive_output_id"),
        drive_approved_id=data.get("drive_approved_id"),
        drive_archive_id=data.get("drive_archive_id"),
    )
    session.add(client)
    session.flush()

    record_audit(
        session,
        action="client.created",
        entity_type="client",
        entity_id=client.id,
        actor_id=actor_id,
        before=None,
        after=_client_snapshot(client),
        ip=ip,
        correlation_id=correlation_id,
    )
    return client


def update_client(
    session: Session,
    client_id: uuid.UUID,
    updates: dict[str, Any],
    *,
    actor_id: uuid.UUID,
    ip: str | None = None,
    correlation_id: str = "",
) -> Client:
    """Update mutable client master fields and log before/after snapshots."""
    client = get_client_or_404(session, client_id)
    before = _client_snapshot(client)

    allowed_fields = {
        "legal_name",
        "pan",
        "vat_registered",
        "vat_no",
        "pan_required_on_invoice",
        "invoice_series",
        "payment_terms_days",
        "risk_level",
        "is_active",
        "notes",
        "drive_folder_id",
        "drive_inbox_ids",
        "drive_output_id",
        "drive_approved_id",
        "drive_archive_id",
    }
    for key, value in updates.items():
        if key in allowed_fields and value is not None:
            setattr(client, key, value)
    session.flush()

    record_audit(
        session,
        action="client.updated",
        entity_type="client",
        entity_id=client.id,
        actor_id=actor_id,
        before=before,
        after=_client_snapshot(client),
        ip=ip,
        correlation_id=correlation_id,
    )
    return client


def list_client_services(session: Session, client_id: uuid.UUID) -> list[ClientService]:
    """Return service catalogue items for a client ordered by name."""
    get_client_or_404(session, client_id)
    stmt = (
        select(ClientService)
        .where(ClientService.client_id == client_id)
        .order_by(ClientService.service_name.asc())
    )
    return list(session.execute(stmt).scalars().all())


def create_client_service(
    session: Session,
    client_id: uuid.UUID,
    data: dict[str, Any],
    *,
    actor_id: uuid.UUID,
    ip: str | None = None,
    correlation_id: str = "",
) -> ClientService:
    """Create a client service catalogue item with Decimal rate and audit log."""
    get_client_or_404(session, client_id)
    rate = quantize_money(Decimal(str(data["default_rate"])), 2)
    item = ClientService(
        client_id=client_id,
        service_name=str(data["service_name"]).strip(),
        default_rate=rate,
        unit=str(data.get("unit", "unit")).strip() or "unit",
        vat_applicable=bool(data.get("vat_applicable", True)),
        tds_applicable=bool(data.get("tds_applicable", False)),
        tds_category=data.get("tds_category"),
        is_active=bool(data.get("is_active", True)),
    )
    session.add(item)
    session.flush()

    record_audit(
        session,
        action="client_service.created",
        entity_type="client_service",
        entity_id=item.id,
        actor_id=actor_id,
        before=None,
        after={
            "client_id": str(client_id),
            "service_name": item.service_name,
            "default_rate": f"{item.default_rate:.2f}",
            "vat_applicable": item.vat_applicable,
        },
        ip=ip,
        correlation_id=correlation_id,
    )
    return item


def update_client_service(
    session: Session,
    client_id: uuid.UUID,
    service_id: uuid.UUID,
    updates: dict[str, Any],
    *,
    actor_id: uuid.UUID,
    ip: str | None = None,
    correlation_id: str = "",
) -> ClientService:
    """Update a client service catalogue item and write an audit entry."""
    item = session.execute(
        select(ClientService).where(
            ClientService.id == service_id,
            ClientService.client_id == client_id,
        )
    ).scalar_one_or_none()
    if item is None:
        raise GateError("Service item not found.", code="SERVICE_NOT_FOUND", status_code=404)

    before = {
        "service_name": item.service_name,
        "default_rate": f"{item.default_rate:.2f}",
        "vat_applicable": item.vat_applicable,
        "is_active": item.is_active,
    }
    mutable_fields = (
        "service_name",
        "unit",
        "vat_applicable",
        "tds_applicable",
        "tds_category",
        "is_active",
    )
    for key in mutable_fields:
        if key in updates and updates[key] is not None:
            setattr(item, key, updates[key])
    if "default_rate" in updates and updates["default_rate"] is not None:
        item.default_rate = quantize_money(Decimal(str(updates["default_rate"])), 2)
    session.flush()

    record_audit(
        session,
        action="client_service.updated",
        entity_type="client_service",
        entity_id=item.id,
        actor_id=actor_id,
        before=before,
        after={
            "service_name": item.service_name,
            "default_rate": f"{item.default_rate:.2f}",
            "vat_applicable": item.vat_applicable,
            "is_active": item.is_active,
        },
        ip=ip,
        correlation_id=correlation_id,
    )
    return item
