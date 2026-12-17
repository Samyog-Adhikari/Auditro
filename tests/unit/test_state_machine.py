"""Unit tests for M1-T2 state machine transitions, guards, and transactional audit."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from gate import create_app
from gate.api.errors import GateError, InvalidTransition
from gate.audit.models import AuditLog
from gate.auth.models import User
from gate.clients.models import Client
from gate.config import Settings
from gate.extensions import Base, get_db
from gate.tickets.models import TICKET_STATUSES
from gate.tickets.services import create_ticket, transition_ticket
from gate.tickets.state_machine import (
    ALLOWED_TRANSITIONS,
    TransitionContext,
    validate_transition,
)


def _setup_db() -> tuple[Session, uuid.UUID, uuid.UUID]:
    app = create_app(Settings(gate_env="test", database_url="sqlite+pysqlite:///:memory:"))
    db = get_db(app)
    Base.metadata.create_all(db.engine)
    session = db.session_factory()
    user = User(email="junior@firm.com.np", full_name="Junior One", role="junior")
    client = Client(code="C001", legal_name="Client One Pvt Ltd", pan="123456789")
    session.add_all([user, client])
    session.commit()
    return session, user.id, client.id


def test_all_allowed_transitions_and_guards() -> None:
    for (src, dst), _rule in ALLOWED_TRANSITIONS.items():
        ctx = TransitionContext(reason="valid reason", gate="bill")
        validate_transition(src, dst, ctx)


def test_all_disallowed_transitions_raise_invalid_transition() -> None:
    for src in TICKET_STATUSES:
        for dst in TICKET_STATUSES:
            if (src, dst) not in ALLOWED_TRANSITIONS:
                with pytest.raises(InvalidTransition):
                    validate_transition(src, dst, TransitionContext(reason="r", gate="bill"))


def test_guard_failures_raise_invalid_transition() -> None:
    with pytest.raises(InvalidTransition):
        validate_transition("SeniorReview", "ReturnedBySenior", TransitionContext(reason="   "))
    with pytest.raises(InvalidTransition):
        validate_transition("Unrouted", "Ingesting", TransitionContext(gate=None))
    with pytest.raises(InvalidTransition):
        validate_transition("Submitted", "Rejected", TransitionContext(reason=None))
    with pytest.raises(InvalidTransition):
        validate_transition("NonExistent", "Submitted")


def test_lifecycle_writes_audit_log_and_increments_rounds() -> None:
    session, user_id, client_id = _setup_db()
    try:
        ticket = create_ticket(
            session,
            gate="bill",
            origin="mail",
            client_id=client_id,
            submitter_id=user_id,
            bs_year=2083,
            correlation_id="corr-1",
        )
        assert ticket.ticket_no == "QG-2083-0001"
        assert ticket.current_round == 1

        transition_ticket(session, ticket.id, "Ingesting", actor_id=user_id)
        transition_ticket(session, ticket.id, "Extracting", actor_id=user_id)
        transition_ticket(session, ticket.id, "AutoChecking", actor_id=user_id)
        transition_ticket(session, ticket.id, "Returned", actor_id=user_id)
        transition_ticket(session, ticket.id, "Submitted", actor_id=user_id)
        assert ticket.current_round == 2
        assert len(ticket.rounds) == 2

        transition_ticket(session, ticket.id, "Ingesting", actor_id=user_id)
        transition_ticket(session, ticket.id, "Extracting", actor_id=user_id)
        transition_ticket(session, ticket.id, "AutoChecking", actor_id=user_id)
        transition_ticket(session, ticket.id, "GatePassed", actor_id=user_id)
        transition_ticket(session, ticket.id, "SeniorReview", actor_id=user_id)

        approved_hook_called = False

        def _on_approved(_s: Session, _t: object) -> None:
            nonlocal approved_hook_called
            approved_hook_called = True

        transition_ticket(
            session,
            ticket.id,
            "Approved",
            actor_id=user_id,
            on_approved=_on_approved,
        )
        assert approved_hook_called is True
        transition_ticket(session, ticket.id, "Released", actor_id=user_id)
        assert ticket.closed_at is not None
        session.commit()

        logs = session.execute(
            select(AuditLog).where(AuditLog.entity_id == str(ticket.id))
        ).scalars().all()
        assert len(logs) == 13
    finally:
        session.close()


def test_transition_missing_ticket_raises_404() -> None:
    session, user_id, _ = _setup_db()
    try:
        with pytest.raises(GateError) as exc_info:
            transition_ticket(session, uuid.uuid4(), "Ingesting", actor_id=user_id)
        assert exc_info.value.status_code == 404
    finally:
        session.close()
