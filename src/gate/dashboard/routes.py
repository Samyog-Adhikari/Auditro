"""Thin dashboard routes passing frozen §3.3 context contracts to Jinja2 templates."""
from __future__ import annotations

import uuid
from typing import Any

from flask import Blueprint, current_app, redirect, render_template, request
from flask.typing import ResponseReturnValue
from jinja2 import TemplateNotFound

from gate.api.clients import serialize_client, serialize_service
from gate.api.errors import AccessDeniedError
from gate.api.system import compute_system_status
from gate.api.tickets import build_ticket_detail, build_ticket_list, resolve_ticket_or_404
from gate.auth.decorators import current_actor_user, login_required, requires_role
from gate.clients.models import Client
from gate.clients.services import get_client_or_404, list_client_services, list_clients
from gate.config import Settings
from gate.dashboard.contracts import build_ticket_detail_flags
from gate.drive.acl import get_drive_acl, require_client_drive_access
from gate.extensions import get_db
from gate.tickets.models import GATE_TYPES, TICKET_STATUSES

dashboard_bp = Blueprint(
    "dashboard",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static",
)


def _render_or_stub(template_name: str, fallback: str, **context: Any) -> str:
    try:
        return render_template(template_name, **context)
    except TemplateNotFound:
        return fallback


@dashboard_bp.get("/")
@login_required
def index() -> ResponseReturnValue:
    """Redirect root URL to ticket queue."""
    return redirect("/tickets")


@dashboard_bp.get("/partials/system-status")
@login_required
def system_status_partial() -> ResponseReturnValue:
    """Render system degraded/down banners partial for HTMX polling."""
    settings: Settings = current_app.extensions["gate_settings"]
    status = compute_system_status(settings)
    html = _render_or_stub("partials/system_banner.html", "", system_status=status)
    return html, 200


@dashboard_bp.get("/tickets")
@login_required
def tickets_list() -> ResponseReturnValue:
    """Render ticket queue or HTMX table partial matching TASK.md §3.3."""
    actor = current_actor_user()
    settings: Settings = current_app.extensions["gate_settings"]
    page = max(request.args.get("page", default=1, type=int), 1)
    filters = {
        "status": request.args.get("status", ""),
        "gate": request.args.get("gate", ""),
        "client_id": request.args.get("client_id", ""),
        "q": request.args.get("q", ""),
    }

    db = get_db(current_app)
    acl = get_drive_acl(current_app)
    with db.session() as session:
        result = build_ticket_list(
            session,
            actor=actor,
            acl_checker=acl,
            status=filters["status"] or None,
            gate=filters["gate"] or None,
            client_id=filters["client_id"] or None,
            query=filters["q"] or None,
            page=page,
            per_page=25,
        )
        clients_filter = [
            {"id": str(c.id), "code": c.code, "legal_name": c.legal_name}
            for c in list_clients(session, active=True)
            if acl.can_access_client(session, actor, c, action="view")
        ]

    pagination = {
        "page": result["page"],
        "per_page": result["per_page"],
        "total": result["total"],
        "pages": max((result["total"] + result["per_page"] - 1) // result["per_page"], 1),
    }

    if request.headers.get("HX-Request") == "true":
        html = _render_or_stub(
            "tickets/partials/ticket_table.html",
            "<div>Tickets table</div>",
            tickets=result["items"],
            pagination=pagination,
            filters=filters,
        )
        return html, 200

    html = _render_or_stub(
        "tickets/list.html",
        "<h1>Tickets</h1>",
        tickets=result["items"],
        filters=filters,
        pagination=pagination,
        gates=list(GATE_TYPES),
        statuses=list(TICKET_STATUSES),
        clients_filter=clients_filter,
        system_status=compute_system_status(settings),
    )
    return html, 200


@dashboard_bp.get("/tickets/<ticket_no>")
@login_required
def ticket_detail(ticket_no: str) -> ResponseReturnValue:
    """Render ticket detail screen or HTMX round findings partial."""
    actor = current_actor_user()
    settings: Settings = current_app.extensions["gate_settings"]
    round_no = request.args.get("round", type=int)

    db = get_db(current_app)
    with db.session() as session:
        ticket = resolve_ticket_or_404(session, ticket_no)
        if actor.role == "junior" and ticket.submitter_id != actor.id:
            raise AccessDeniedError("Juniors can only view their own tickets.")
        client = session.get(Client, ticket.client_id)
        if client is not None:
            require_client_drive_access(
                current_app, session, actor, client, action="view", ticket_id=str(ticket.id)
            )
        detail = build_ticket_detail(session, ticket, selected_round_no=round_no)

    flags = build_ticket_detail_flags(actor, detail["ticket"])
    if request.headers.get("HX-Request") == "true" and round_no is not None:
        html = _render_or_stub(
            "tickets/partials/round_findings.html",
            "<div>Findings</div>",
            ticket=detail["ticket"],
            selected_round=detail["selected_round"],
            findings=detail["latest_findings"],
            can_waive=flags["can_waive"],
        )
        return html, 200

    html = _render_or_stub(
        "tickets/detail.html",
        f"<h1>{detail['ticket']['ticket_no']}</h1>",
        ticket=detail["ticket"],
        client=detail["client"],
        rounds=detail["rounds"],
        selected_round=detail["selected_round"],
        findings=detail["latest_findings"],
        documents=detail["documents"],
        outputs=detail["outputs"],
        approvals=detail["approvals"],
        ocr_edits=detail["ocr_edits_summary"],
        can_approve=flags["can_approve"],
        can_waive=flags["can_waive"],
        can_release=flags["can_release"],
        system_status=compute_system_status(settings),
    )
    return html, 200


@dashboard_bp.get("/clients")
@requires_role("senior")
def clients_list() -> ResponseReturnValue:
    """Render client master directory for senior+ staff."""
    actor = current_actor_user()
    settings: Settings = current_app.extensions["gate_settings"]
    db = get_db(current_app)
    acl = get_drive_acl(current_app)
    with db.session() as session:
        clients = [
            serialize_client(c)
            for c in list_clients(session)
            if acl.can_access_client(session, actor, c, action="view")
        ]
    html = _render_or_stub(
        "clients/list.html",
        "<h1>Clients</h1>",
        clients=clients,
        system_status=compute_system_status(settings),
    )
    return html, 200


@dashboard_bp.get("/clients/<uuid:client_id>")
@requires_role("senior")
def client_detail(client_id: uuid.UUID) -> ResponseReturnValue:
    """Render a client master record and its agreed service catalogue."""
    actor = current_actor_user()
    settings: Settings = current_app.extensions["gate_settings"]
    db = get_db(current_app)
    with db.session() as session:
        client = get_client_or_404(session, client_id)
        require_client_drive_access(current_app, session, actor, client, action="view")
        services = [serialize_service(s) for s in list_client_services(session, client_id)]
        client_data = serialize_client(client)
    html = _render_or_stub(
        "clients/detail.html",
        f"<h1>{client_data['code']}</h1>",
        client=client_data,
        services=services,
        system_status=compute_system_status(settings),
    )
    return html, 200
