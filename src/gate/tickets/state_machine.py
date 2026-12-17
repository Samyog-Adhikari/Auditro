"""Declarative ticket state machine transition table and guards."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from gate.api.errors import InvalidTransition
from gate.tickets.models import TICKET_STATUSES


@dataclass(frozen=True)
class TransitionContext:
    """Contextual metadata evaluated by state transition guards."""

    reason: str | None = None
    gate: str | None = None
    admin_override: bool = False


GuardFn = Callable[[TransitionContext], bool]


def _always(_ctx: TransitionContext) -> bool:
    return True


def _requires_reason(ctx: TransitionContext) -> bool:
    return bool(ctx.reason and ctx.reason.strip())


def _requires_gate(ctx: TransitionContext) -> bool:
    return bool(ctx.gate and ctx.gate.strip())


@dataclass(frozen=True)
class TransitionRule:
    """Represents a permitted transition edge and its guard."""

    guard: GuardFn = _always
    guard_error: str = "Transition guard rejected."
    increments_round: bool = False
    sets_closed_at: bool = False


ALLOWED_TRANSITIONS: dict[tuple[str, str], TransitionRule] = {
    ("Submitted", "Rejected"): TransitionRule(
        guard=_requires_reason,
        guard_error="Rejecting a ticket requires a reason.",
        sets_closed_at=True,
    ),
    ("Submitted", "Unrouted"): TransitionRule(),
    ("Submitted", "Ingesting"): TransitionRule(),
    ("Unrouted", "Ingesting"): TransitionRule(
        guard=_requires_gate,
        guard_error="Routing an Unrouted ticket requires selecting a gate.",
    ),
    ("Unrouted", "Cancelled"): TransitionRule(sets_closed_at=True),
    ("Ingesting", "Unreadable"): TransitionRule(
        guard=_requires_reason,
        guard_error="Marking a ticket Unreadable requires a failure reason.",
    ),
    ("Ingesting", "Extracting"): TransitionRule(),
    ("Unreadable", "Submitted"): TransitionRule(increments_round=True),
    ("Extracting", "NeedsVerification"): TransitionRule(),
    ("Extracting", "AutoChecking"): TransitionRule(),
    ("NeedsVerification", "AutoChecking"): TransitionRule(),
    ("AutoChecking", "Returned"): TransitionRule(),
    ("AutoChecking", "GatePassed"): TransitionRule(),
    ("AutoChecking", "Error"): TransitionRule(
        guard=_requires_reason,
        guard_error="Entering Error state requires an error reason.",
    ),
    ("Error", "AutoChecking"): TransitionRule(),
    ("Returned", "Submitted"): TransitionRule(increments_round=True),
    ("Returned", "Cancelled"): TransitionRule(sets_closed_at=True),
    ("GatePassed", "SeniorReview"): TransitionRule(),
    ("SeniorReview", "ReturnedBySenior"): TransitionRule(
        guard=_requires_reason,
        guard_error="Returning a ticket from senior review requires a comment.",
    ),
    ("SeniorReview", "AwaitingFinalApproval"): TransitionRule(),
    ("SeniorReview", "Approved"): TransitionRule(),
    ("ReturnedBySenior", "Submitted"): TransitionRule(increments_round=True),
    ("AwaitingFinalApproval", "ReturnedBySenior"): TransitionRule(
        guard=_requires_reason,
        guard_error="Returning a ticket from final approval requires a comment.",
    ),
    ("AwaitingFinalApproval", "Approved"): TransitionRule(),
    ("Approved", "Released"): TransitionRule(sets_closed_at=True),
}


def validate_transition(
    from_status: str,
    to_status: str,
    context: TransitionContext | None = None,
) -> TransitionRule:
    """Validate that (from_status -> to_status) is permitted and passes its guard.

    Raises:
        InvalidTransition: If either status is unknown, edge is disallowed, or guard fails.
    """
    if from_status not in TICKET_STATUSES or to_status not in TICKET_STATUSES:
        raise InvalidTransition(
            f"Unknown ticket status transition {from_status!r} -> {to_status!r}."
        )
    rule = ALLOWED_TRANSITIONS.get((from_status, to_status))
    if rule is None:
        raise InvalidTransition(f"Transition from {from_status} to {to_status} is not allowed.")
    ctx = context or TransitionContext()
    if not rule.guard(ctx):
        raise InvalidTransition(rule.guard_error)
    return rule
