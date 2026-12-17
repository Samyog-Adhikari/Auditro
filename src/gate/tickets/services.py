"""Ticket creation, numbering, and transactional state-transition services."""
from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from gate.api.errors import GateError
from gate.audit.service import record_audit
from gate.tickets.models import Round, Ticket, TicketSequence
from gate.tickets.state_machine import TransitionContext, validate_transition
from gate.utils.dates_bs import ad_to_bs, bs_year_from_str, utc_now

OnApprovedCallback = Callable[[Session, Ticket], None]


def next_ticket_number(session: Session, bs_year: int | None = None) -> str:
    """Allocate the next atomic QG-<BS_YEAR>-<0000> ticket number."""
    year = bs_year if bs_year is not None else bs_year_from_str(ad_to_bs(utc_now().date()))
    seq = session.execute(
        select(TicketSequence).where(TicketSequence.bs_year == year).with_for_update()
    ).scalar_one_or_none()
    if seq is None:
        seq = TicketSequence(bs_year=year, last_number=1)
        session.add(seq)
        session.flush()
    else:
        seq.last_number += 1
        session.flush()
    return f"QG-{year:04d}-{seq.last_number:04d}"


def create_ticket(
    session: Session,
    *,
    gate: str,
    origin: str,
    client_id: uuid.UUID,
    submitter_id: uuid.UUID,
    initial_status: str = "Submitted",
    bs_year: int | None = None,
    ip: str | None = None,
    correlation_id: str = "",
) -> Ticket:
    """Create a ticket with Round 1 and record its creation audit log."""
    now = utc_now()
    ticket_no = next_ticket_number(session, bs_year=bs_year)
    ticket = Ticket(
        ticket_no=ticket_no,
        gate=gate,
        origin=origin,
        client_id=client_id,
        submitter_id=submitter_id,
        status=initial_status,
        current_round=1,
        opened_at=now,
    )
    session.add(ticket)
    session.flush()

    first_round = Round(
        ticket_id=ticket.id,
        round_no=1,
        submitted_by=submitter_id,
        result="pending",
    )
    session.add(first_round)
    session.flush()

    record_audit(
        session,
        action="ticket.created",
        entity_type="ticket",
        entity_id=ticket.id,
        actor_id=submitter_id,
        before=None,
        after={"ticket_no": ticket.ticket_no, "status": ticket.status, "round": 1},
        ip=ip,
        correlation_id=correlation_id,
    )
    return ticket


def transition_ticket(
    session: Session,
    ticket_id: uuid.UUID,
    to_status: str,
    *,
    actor_id: uuid.UUID | None,
    action: str | None = None,
    context: TransitionContext | None = None,
    ip: str | None = None,
    correlation_id: str = "",
    on_approved: OnApprovedCallback | None = None,
) -> Ticket:
    """Lock a ticket row, validate transition + guards, apply state & audit entry atomically."""
    ticket = session.execute(
        select(Ticket).where(Ticket.id == ticket_id).with_for_update()
    ).scalar_one_or_none()
    if ticket is None:
        raise GateError("Ticket not found.", code="TICKET_NOT_FOUND", status_code=404)

    ctx = context or TransitionContext()
    rule = validate_transition(ticket.status, to_status, ctx)

    before_state: dict[str, Any] = {
        "status": ticket.status,
        "current_round": ticket.current_round,
        "gate": ticket.gate,
    }
    ticket.status = to_status
    if ctx.gate:
        ticket.gate = ctx.gate
    if rule.increments_round:
        ticket.current_round += 1
        session.add(
            Round(
                ticket_id=ticket.id,
                round_no=ticket.current_round,
                submitted_by=actor_id or ticket.submitter_id,
                result="pending",
            )
        )
    if rule.sets_closed_at:
        ticket.closed_at = utc_now()

    if to_status == "Approved" and on_approved is not None:
        on_approved(session, ticket)

    after_state: dict[str, Any] = {
        "status": ticket.status,
        "current_round": ticket.current_round,
        "gate": ticket.gate,
    }
    if ctx.reason:
        after_state["reason"] = ctx.reason

    record_audit(
        session,
        action=action or f"ticket.transition.{to_status}",
        entity_type="ticket",
        entity_id=ticket.id,
        actor_id=actor_id,
        before=before_state,
        after=after_state,
        ip=ip,
        correlation_id=correlation_id,
    )
    session.flush()
    return ticket
