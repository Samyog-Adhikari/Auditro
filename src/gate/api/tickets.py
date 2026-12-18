"""Ticket listing, detail, round, cancel, and requeue REST API endpoints."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, time
from typing import Any

from flask import Blueprint, current_app, g, jsonify, request
from flask.typing import ResponseReturnValue
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from gate.api.errors import AccessDeniedError, GateError
from gate.api.schemas import TicketCancelSchema, TicketRequeueSchema
from gate.approvals.models import Approval
from gate.auth.decorators import (
    current_actor_user,
    has_role_at_least,
    login_required,
    requires_role,
)
from gate.auth.models import User
from gate.clients.models import Client, client_context_dict
from gate.drive.acl import get_drive_acl, require_client_drive_access
from gate.drive.models import Document
from gate.extensions import get_db
from gate.ocr.models import ExtractedField
from gate.outputs.models import OutputArtifact
from gate.tickets.models import Finding, Round, Submission, Ticket
from gate.tickets.services import transition_ticket
from gate.tickets.state_machine import TransitionContext

tickets_api_bp = Blueprint("tickets_api", __name__, url_prefix="/tickets")


def resolve_ticket_or_404(session: Session, ticket_ref: str) -> Ticket:
    """Resolve a ticket by UUID or ticket_no (e.g. QG-2083-0001)."""
    ticket: Ticket | None = None
    try:
        uid = uuid.UUID(ticket_ref)
        ticket = session.get(Ticket, uid)
    except ValueError:
        ticket = session.execute(
            select(Ticket).where(Ticket.ticket_no == ticket_ref.strip())
        ).scalar_one_or_none()
    if ticket is None:
        raise GateError("Ticket not found.", code="TICKET_NOT_FOUND", status_code=404)
    return ticket


def _serialize_finding(f: Finding) -> dict[str, Any]:
    details = f.details or {}
    return {
        "id": str(f.id),
        "rule_id": f.rule_id,
        "severity": f.severity,
        "message": f.message,
        "fix_hint": f.fix_hint,
        "location": f.location,
        "wiki_ref": f.wiki_ref,
        "status_vs_previous": f.status_vs_previous,
        "evidence_confidence": details.get("evidence_confidence", 1.0),
        "evidence": details.get("evidence"),
        "references": details.get("references", []),
        "waiver": details.get("waiver"),
    }


def _serialize_round(rnd: Round) -> dict[str, Any]:
    return {
        "id": str(rnd.id),
        "round_no": rnd.round_no,
        "rule_set_version": rnd.rule_set_version,
        "result": rnd.result,
        "blockers": rnd.blockers,
        "majors": rnd.majors,
        "minors": rnd.minors,
        "infos": rnd.infos,
        "checked_at": rnd.checked_at.isoformat() if rnd.checked_at else None,
        "created_at": rnd.created_at.isoformat(),
    }


def build_ticket_list(
    session: Session,
    *,
    actor: User,
    acl_checker: Any,
    status: str | None = None,
    gate: str | None = None,
    client_id: str | None = None,
    submitter_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    query: str | None = None,
    page: int = 1,
    per_page: int = 25,
) -> dict[str, Any]:
    """Query filtered tickets honoring role visibility and Drive ACL."""
    stmt = (
        select(Ticket, Client, User)
        .join(Client, Ticket.client_id == Client.id)
        .join(User, Ticket.submitter_id == User.id)
    )
    if actor.role == "junior":
        stmt = stmt.where(Ticket.submitter_id == actor.id)
    elif submitter_id:
        try:
            stmt = stmt.where(Ticket.submitter_id == uuid.UUID(submitter_id))
        except ValueError as exc:
            raise GateError("Invalid submitter_id.", code="INVALID_ID", status_code=400) from exc

    if status:
        stmt = stmt.where(Ticket.status == status)
    if gate:
        stmt = stmt.where(Ticket.gate == gate)
    if client_id:
        try:
            stmt = stmt.where(Ticket.client_id == uuid.UUID(client_id))
        except ValueError as exc:
            raise GateError("Invalid client_id.", code="INVALID_ID", status_code=400) from exc
    if date_from:
        dt_from = datetime.combine(datetime.fromisoformat(date_from).date(), time.min, tzinfo=UTC)
        stmt = stmt.where(Ticket.opened_at >= dt_from)
    if date_to:
        dt_to = datetime.combine(datetime.fromisoformat(date_to).date(), time.max, tzinfo=UTC)
        stmt = stmt.where(Ticket.opened_at <= dt_to)
    if query and query.strip():
        pat = f"%{query.strip()}%"
        stmt = stmt.where(
            or_(
                Ticket.ticket_no.ilike(pat),
                Client.code.ilike(pat),
                Client.legal_name.ilike(pat),
            )
        )

    stmt = stmt.order_by(Ticket.opened_at.desc())
    rows = session.execute(stmt).all()

    accessible_rows = [
        (t, c, u)
        for t, c, u in rows
        if acl_checker.can_access_client(session, actor, c, action="view", ticket_id=str(t.id))
    ]
    total = len(accessible_rows)
    start = max(page - 1, 0) * per_page
    paged = accessible_rows[start : start + per_page]

    items: list[dict[str, Any]] = []
    for ticket, client, submitter in paged:
        latest_round = session.execute(
            select(Round).where(
                Round.ticket_id == ticket.id,
                Round.round_no == ticket.current_round,
            )
        ).scalar_one_or_none()
        items.append(
            {
                "id": str(ticket.id),
                "ticket_no": ticket.ticket_no,
                "gate": ticket.gate,
                "client_code": client.code,
                "client_name": client.legal_name,
                "status": ticket.status,
                "current_round": ticket.current_round,
                "origin": ticket.origin,
                "submitter_name": submitter.full_name,
                "opened_at": ticket.opened_at.isoformat(),
                "updated_at": ticket.updated_at.isoformat(),
                "blockers": latest_round.blockers if latest_round else 0,
                "majors": latest_round.majors if latest_round else 0,
            }
        )

    return {"items": items, "total": total, "page": page, "per_page": per_page}


def build_ticket_detail(
    session: Session,
    ticket: Ticket,
    *,
    selected_round_no: int | None = None,
) -> dict[str, Any]:
    """Assemble full ticket detail payload shared by REST API and dashboard."""
    client = session.get(Client, ticket.client_id)
    submitter = session.get(User, ticket.submitter_id)
    rounds = list(
        session.execute(
            select(Round).where(Round.ticket_id == ticket.id).order_by(Round.round_no.asc())
        )
        .scalars()
        .all()
    )
    target_no = selected_round_no or ticket.current_round
    fallback_round = rounds[-1] if rounds else None
    selected_round = next((r for r in rounds if r.round_no == target_no), fallback_round)

    findings: list[dict[str, Any]] = []
    documents: list[dict[str, Any]] = []
    outputs: list[dict[str, Any]] = []
    ocr_edits: list[dict[str, Any]] = []

    if selected_round is not None:
        raw_findings = (
            session.execute(
                select(Finding)
                .where(Finding.round_id == selected_round.id)
                .order_by(Finding.rule_id.asc())
            )
            .scalars()
            .all()
        )
        findings = [_serialize_finding(f) for f in raw_findings]

        raw_docs = (
            session.execute(select(Document).where(Document.round_id == selected_round.id))
            .scalars()
            .all()
        )
        documents = [
            {
                "id": str(d.id),
                "filename": d.filename,
                "capture_type": d.capture_type,
                "pages": d.pages,
                "drive_file_id": d.drive_file_id,
                "drive_revision_id": d.drive_revision_id,
                "sha256": d.sha256,
                "source_changed": d.source_changed,
            }
            for d in raw_docs
        ]

        raw_outputs = (
            session.execute(
                select(OutputArtifact).where(OutputArtifact.round_id == selected_round.id)
            )
            .scalars()
            .all()
        )
        outputs = [
            {
                "id": str(o.id),
                "type": o.type,
                "name": o.name,
                "drive_file_id": o.drive_file_id,
                "sha256": o.sha256,
            }
            for o in raw_outputs
        ]

        raw_edits = (
            session.execute(
                select(ExtractedField).where(
                    ExtractedField.round_id == selected_round.id,
                    ExtractedField.status == "corrected",
                )
            )
            .scalars()
            .all()
        )
        ocr_edits = [
            {
                "field": e.field,
                "value_ocr": e.value_ocr,
                "value_final": e.value_final,
                "verified_at": e.verified_at.isoformat() if e.verified_at else None,
            }
            for e in raw_edits
        ]

    raw_approvals = (
        session.execute(
            select(Approval).where(Approval.ticket_id == ticket.id).order_by(Approval.step_no.asc())
        )
        .scalars()
        .all()
    )
    approvals = [
        {
            "step_no": a.step_no,
            "required_role": a.required_role,
            "approver_id": str(a.approver_id),
            "decision": a.decision,
            "comment": a.comment,
            "decided_at": a.decided_at.isoformat(),
        }
        for a in raw_approvals
    ]

    return {
        "ticket": {
            "id": str(ticket.id),
            "ticket_no": ticket.ticket_no,
            "gate": ticket.gate,
            "origin": ticket.origin,
            "status": ticket.status,
            "current_round": ticket.current_round,
            "rule_set_version": ticket.rule_set_version,
            "submitter_id": str(ticket.submitter_id),
            "submitter_name": submitter.full_name if submitter else "",
            "opened_at": ticket.opened_at.isoformat(),
            "closed_at": ticket.closed_at.isoformat() if ticket.closed_at else None,
            "updated_at": ticket.updated_at.isoformat(),
        },
        "client": client_context_dict(client) if client else {},
        "rounds": [_serialize_round(r) for r in rounds],
        "selected_round": _serialize_round(selected_round) if selected_round else None,
        "latest_findings": findings,
        "documents": documents,
        "outputs": outputs,
        "approvals": approvals,
        "ocr_edits_summary": ocr_edits,
    }


@tickets_api_bp.get("")
@login_required
def list_tickets_endpoint() -> ResponseReturnValue:
    """List tickets with role scoping, filters, and pagination."""
    actor = current_actor_user()
    page = max(request.args.get("page", default=1, type=int), 1)
    per_page = min(max(request.args.get("per_page", default=25, type=int), 1), 100)
    db = get_db(current_app)
    acl = get_drive_acl(current_app)
    with db.session() as session:
        result = build_ticket_list(
            session,
            actor=actor,
            acl_checker=acl,
            status=request.args.get("status") or None,
            gate=request.args.get("gate") or None,
            client_id=request.args.get("client_id") or None,
            submitter_id=request.args.get("submitter_id") or None,
            date_from=request.args.get("date_from") or None,
            date_to=request.args.get("date_to") or None,
            query=request.args.get("q") or None,
            page=page,
            per_page=per_page,
        )
    return jsonify(result), 200


@tickets_api_bp.get("/<ticket_ref>")
@login_required
def get_ticket_endpoint(ticket_ref: str) -> ResponseReturnValue:
    """Return full ticket detail after role and Drive ACL checks."""
    actor = current_actor_user()
    db = get_db(current_app)
    with db.session() as session:
        ticket = resolve_ticket_or_404(session, ticket_ref)
        if actor.role == "junior" and ticket.submitter_id != actor.id:
            raise AccessDeniedError("Juniors can only view their own tickets.")
        client = session.get(Client, ticket.client_id)
        if client is not None:
            require_client_drive_access(
                current_app, session, actor, client, action="view", ticket_id=str(ticket.id)
            )
        detail = build_ticket_detail(session, ticket)
    return jsonify(detail), 200


@tickets_api_bp.get("/<ticket_ref>/rounds/<int:round_no>")
@login_required
def get_ticket_round_endpoint(ticket_ref: str, round_no: int) -> ResponseReturnValue:
    """Return a single round with its submission and findings."""
    actor = current_actor_user()
    db = get_db(current_app)
    with db.session() as session:
        ticket = resolve_ticket_or_404(session, ticket_ref)
        if actor.role == "junior" and ticket.submitter_id != actor.id:
            raise AccessDeniedError("Juniors can only view their own tickets.")
        client = session.get(Client, ticket.client_id)
        if client is not None:
            require_client_drive_access(
                current_app, session, actor, client, action="view", ticket_id=str(ticket.id)
            )
        rnd = session.execute(
            select(Round).where(Round.ticket_id == ticket.id, Round.round_no == round_no)
        ).scalar_one_or_none()
        if rnd is None:
            raise GateError("Round not found.", code="ROUND_NOT_FOUND", status_code=404)
        submission = session.execute(
            select(Submission).where(Submission.round_id == rnd.id)
        ).scalar_one_or_none()
        raw_findings = (
            session.execute(
                select(Finding).where(Finding.round_id == rnd.id).order_by(Finding.rule_id.asc())
            )
            .scalars()
            .all()
        )
        return (
            jsonify(
                {
                    "round": _serialize_round(rnd),
                    "submission": submission.data if submission else None,
                    "findings": [_serialize_finding(f) for f in raw_findings],
                }
            ),
            200,
        )


@tickets_api_bp.post("/<ticket_ref>/cancel")
@login_required
def cancel_ticket_endpoint(ticket_ref: str) -> ResponseReturnValue:
    """Cancel an Unrouted or Returned ticket (submitter or senior+)."""
    actor = current_actor_user()
    payload = TicketCancelSchema.model_validate(request.get_json(silent=True) or {})
    db = get_db(current_app)
    with db.session() as session:
        ticket = resolve_ticket_or_404(session, ticket_ref)
        is_submitter = ticket.submitter_id == actor.id
        if not is_submitter and not has_role_at_least(actor.role, "senior"):
            raise AccessDeniedError("Only the submitter or a senior can cancel this ticket.")
        client = session.get(Client, ticket.client_id)
        if client is not None:
            require_client_drive_access(
                current_app, session, actor, client, action="cancel", ticket_id=str(ticket.id)
            )
        updated = transition_ticket(
            session,
            ticket.id,
            "Cancelled",
            actor_id=actor.id,
            action="ticket.cancelled",
            context=TransitionContext(reason=payload.reason),
            ip=request.remote_addr,
            correlation_id=getattr(g, "correlation_id", ""),
        )
        return jsonify({"status": updated.status, "ticket_no": updated.ticket_no}), 200


@tickets_api_bp.post("/<ticket_ref>/requeue")
@requires_role("admin", exact=True)
def requeue_ticket_endpoint(ticket_ref: str) -> ResponseReturnValue:
    """Requeue a ticket stuck in Error back to AutoChecking (admin only)."""
    actor = current_actor_user()
    payload = TicketRequeueSchema.model_validate(request.get_json(silent=True) or {})
    db = get_db(current_app)
    with db.session() as session:
        ticket = resolve_ticket_or_404(session, ticket_ref)
        updated = transition_ticket(
            session,
            ticket.id,
            "AutoChecking",
            actor_id=actor.id,
            action="ticket.requeued",
            context=TransitionContext(reason=payload.note, admin_override=True),
            ip=request.remote_addr,
            correlation_id=getattr(g, "correlation_id", ""),
        )
        return jsonify({"status": updated.status, "ticket_no": updated.ticket_no}), 200
