"""Unit tests for the Quality Review Gate ticket state machine."""
from __future__ import annotations

import pytest

from auditro.core.exceptions import InvalidTransition
from auditro.core.state_machine import (
    TicketTransitionContext,
    validate_ticket_transition,
)


def test_allowed_happy_path_transitions() -> None:
    validate_ticket_transition("Submitted", "Received")
    validate_ticket_transition("Received", "Parsed")
    validate_ticket_transition("Received", "Unrouted")
    validate_ticket_transition(
        "Unrouted",
        "Parsed",
        TicketTransitionContext(has_routed_gate_and_client=True),
    )
    validate_ticket_transition(
        "Parsed",
        "NeedsVerification",
        TicketTransitionContext(unverified_count=2),
    )
    validate_ticket_transition(
        "NeedsVerification",
        "ReadyForApproval",
        TicketTransitionContext(unverified_count=0, blockers=0, majors=0),
    )
    validate_ticket_transition(
        "ReadyForApproval",
        "Approved",
        TicketTransitionContext(actor_role="senior", actor_id="u2", submitter_id="u1"),
    )
    validate_ticket_transition(
        "Approved",
        "Released",
        TicketTransitionContext(actor_role="manager"),
    )


def test_failure_return_and_resubmit_transitions() -> None:
    validate_ticket_transition(
        "Parsed",
        "Failed",
        TicketTransitionContext(blockers=1, majors=0),
    )
    validate_ticket_transition("Failed", "Submitted")
    validate_ticket_transition(
        "ReadyForApproval",
        "Returned",
        TicketTransitionContext(actor_role="senior", comment="Fix PAN"),
    )
    validate_ticket_transition("Returned", "Submitted")


def test_forbidden_and_guard_rejected_transitions() -> None:
    with pytest.raises(InvalidTransition, match="Unknown"):
        validate_ticket_transition("NonExistent", "Parsed")
    with pytest.raises(InvalidTransition, match="not allowed"):
        validate_ticket_transition("Submitted", "Approved")
    with pytest.raises(InvalidTransition, match="approver cannot be submitter"):
        validate_ticket_transition(
            "ReadyForApproval",
            "Approved",
            TicketTransitionContext(actor_role="senior", actor_id="u1", submitter_id="u1"),
        )
    with pytest.raises(InvalidTransition, match="non-empty comment"):
        validate_ticket_transition(
            "ReadyForApproval",
            "Returned",
            TicketTransitionContext(actor_role="senior", comment="   "),
        )
    with pytest.raises(InvalidTransition, match="0 blockers/majors"):
        validate_ticket_transition(
            "Parsed",
            "ReadyForApproval",
            TicketTransitionContext(blockers=1, unverified_count=0),
        )
    with pytest.raises(InvalidTransition, match="both gate and client"):
        validate_ticket_transition(
            "Unrouted",
            "Parsed",
            TicketTransitionContext(has_routed_gate_and_client=False),
        )
