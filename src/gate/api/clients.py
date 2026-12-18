"""Client master and service catalogue REST API endpoints."""
from __future__ import annotations

import uuid
from typing import Any

from flask import Blueprint, current_app, g, jsonify, request
from flask.typing import ResponseReturnValue

from gate.api.errors import GateError
from gate.api.schemas import (
    ClientCreateSchema,
    ClientUpdateSchema,
    ServiceItemCreateSchema,
    ServiceItemUpdateSchema,
)
from gate.auth.decorators import current_actor_user, requires_role
from gate.clients.models import Client, ClientService
from gate.clients.services import (
    create_client,
    create_client_service,
    get_client_or_404,
    list_client_services,
    list_clients,
    update_client,
    update_client_service,
)
from gate.drive.acl import get_drive_acl
from gate.extensions import get_db

clients_api_bp = Blueprint("clients_api", __name__, url_prefix="/clients")


def serialize_client(client: Client) -> dict[str, Any]:
    """Serialize a Client ORM row to JSON-safe dict."""
    return {
        "id": str(client.id),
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
        "notes": client.notes,
        "drive_folder_id": client.drive_folder_id,
        "drive_inbox_ids": client.drive_inbox_ids,
        "drive_output_id": client.drive_output_id,
        "drive_approved_id": client.drive_approved_id,
        "drive_archive_id": client.drive_archive_id,
        "created_at": client.created_at.isoformat(),
        "updated_at": client.updated_at.isoformat(),
    }


def serialize_service(item: ClientService) -> dict[str, Any]:
    """Serialize a ClientService ORM row with Decimal rate formatted as string."""
    return {
        "id": str(item.id),
        "client_id": str(item.client_id),
        "service_name": item.service_name,
        "default_rate": f"{item.default_rate:.2f}",
        "unit": item.unit,
        "vat_applicable": item.vat_applicable,
        "tds_applicable": item.tds_applicable,
        "tds_category": item.tds_category,
        "is_active": item.is_active,
    }


def _parse_uuid(raw: str, label: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise GateError(f"Invalid {label} ID.", code="INVALID_ID", status_code=400) from exc


@clients_api_bp.get("")
@requires_role("senior")
def get_clients() -> ResponseReturnValue:
    """List clients with optional active and query filters."""
    actor = current_actor_user()
    active_param = request.args.get("active")
    active: bool | None = None
    if active_param is not None and active_param != "":
        active = active_param.lower() in {"true", "1", "yes"}
    query = request.args.get("q")

    db = get_db(current_app)
    acl = get_drive_acl(current_app)
    with db.session() as session:
        rows = list_clients(session, active=active, query=query)
        visible = [
            serialize_client(c)
            for c in rows
            if acl.can_access_client(session, actor, c, action="view")
        ]
    return jsonify({"items": visible}), 200


@clients_api_bp.post("")
@requires_role("senior")
def post_client() -> ResponseReturnValue:
    """Create a new client master record."""
    actor = current_actor_user()
    payload = ClientCreateSchema.model_validate(request.get_json(silent=True) or {})
    db = get_db(current_app)
    with db.session() as session:
        client = create_client(
            session,
            payload.model_dump(),
            actor_id=actor.id,
            ip=request.remote_addr,
            correlation_id=getattr(g, "correlation_id", ""),
        )
        return jsonify({"client": serialize_client(client)}), 201


@clients_api_bp.patch("/<client_id>")
@requires_role("senior")
def patch_client(client_id: str) -> ResponseReturnValue:
    """Update a client master record."""
    actor = current_actor_user()
    cid = _parse_uuid(client_id, "client")
    payload = ClientUpdateSchema.model_validate(request.get_json(silent=True) or {})
    db = get_db(current_app)
    with db.session() as session:
        client = update_client(
            session,
            cid,
            payload.model_dump(exclude_unset=True),
            actor_id=actor.id,
            ip=request.remote_addr,
            correlation_id=getattr(g, "correlation_id", ""),
        )
        return jsonify({"client": serialize_client(client)}), 200


@clients_api_bp.get("/<client_id>/services")
@requires_role("senior")
def get_services(client_id: str) -> ResponseReturnValue:
    """List service catalogue entries for a client."""
    cid = _parse_uuid(client_id, "client")
    db = get_db(current_app)
    with db.session() as session:
        items = list_client_services(session, cid)
        return jsonify({"items": [serialize_service(item) for item in items]}), 200


@clients_api_bp.post("/<client_id>/services")
@requires_role("senior")
def post_service(client_id: str) -> ResponseReturnValue:
    """Add a service item to a client's catalogue."""
    actor = current_actor_user()
    cid = _parse_uuid(client_id, "client")
    payload = ServiceItemCreateSchema.model_validate(request.get_json(silent=True) or {})
    db = get_db(current_app)
    with db.session() as session:
        get_client_or_404(session, cid)
        item = create_client_service(
            session,
            cid,
            payload.model_dump(),
            actor_id=actor.id,
            ip=request.remote_addr,
            correlation_id=getattr(g, "correlation_id", ""),
        )
        return jsonify({"item": serialize_service(item)}), 201


@clients_api_bp.patch("/<client_id>/services/<service_id>")
@requires_role("senior")
def patch_service(client_id: str, service_id: str) -> ResponseReturnValue:
    """Update an existing client service catalogue item."""
    actor = current_actor_user()
    cid = _parse_uuid(client_id, "client")
    sid = _parse_uuid(service_id, "service")
    payload = ServiceItemUpdateSchema.model_validate(request.get_json(silent=True) or {})
    db = get_db(current_app)
    with db.session() as session:
        item = update_client_service(
            session,
            cid,
            sid,
            payload.model_dump(exclude_unset=True),
            actor_id=actor.id,
            ip=request.remote_addr,
            correlation_id=getattr(g, "correlation_id", ""),
        )
        return jsonify({"item": serialize_service(item)}), 200
