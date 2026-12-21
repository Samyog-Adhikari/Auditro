"""Declarative Quality Review Gate ticket state machine and guards."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from auditro.core.exceptions import InvalidTransition

TICKET_STATUSES: tuple[str, ...] = (
    "Submitted",
    "Received",
    "Parsed",
    "NeedsVerification",
    "Unrouted",
    "Failed",
    "ReadyForApproval",
    "Approved",
    "Returned",
    "Released",
)


@dataclass(frozen=True)
class TicketTransitionContext:
    """Context evaluated by ticket state transition guards."""

    blockers: int = 0
    majors: int = 0
    unverified_count: int = 0
    actor_role: str = "junior"
    actor_id: str = ""
    submitter_id: str = ""
    comment: str | None = None
    has_routed_gate_and_client: bool = False


TicketGuardFn = Callable[[TicketTransitionContext], bool]


def _always(_ctx: TicketTransitionContext) -> bool:
    return True


def _no_blockers_or_majors(ctx: TicketTransitionContext) -> bool:
    return ctx.blockers == 0 and ctx.majors == 0


def _has_blockers_or_majors(ctx: TicketTransitionContext) -> bool:
    return ctx.blockers > 0 or ctx.majors > 0


def _needs_verification(ctx: TicketTransitionContext) -> bool:
    return ctx.unverified_count > 0


def _all_verified(ctx: TicketTransitionContext) -> bool:
    return ctx.unverified_count == 0


def _requires_comment(ctx: TicketTransitionContext) -> bool:
    return bool(ctx.comment and ctx.comment.strip())


def _is_senior_plus(ctx: TicketTransitionContext) -> bool:
    return ctx.actor_role in {"senior", "manager", "partner", "admin"}


def _can_approve(ctx: TicketTransitionContext) -> bool:
    return _is_senior_plus(ctx) and (
        not ctx.submitter_id or ctx.actor_id != ctx.submitter_id
    )


def _routed(ctx: TicketTransitionContext) -> bool:
    return ctx.has_routed_gate_and_client


@dataclass(frozen=True)
class TicketTransitionRule:
    """Permitted ticket state transition edge with optional guard."""

    guard: TicketGuardFn = _always
    guard_error: str = "Ticket transition guard rejected."


ALLOWED_TICKET_TRANSITIONS: dict[tuple[str, str], TicketTransitionRule] = {
    ("Submitted", "Received"): TicketTransitionRule(),
    ("Received", "Parsed"): TicketTransitionRule(),
    ("Received", "Unrouted"): TicketTransitionRule(),
    ("Unrouted", "Parsed"): TicketTransitionRule(
        guard=_routed,
        guard_error="Routing an Unrouted ticket requires both gate and client.",
    ),
    ("Parsed", "NeedsVerification"): TicketTransitionRule(
        guard=_needs_verification,
        guard_error="NeedsVerification requires at least one unverified OCR field.",
    ),
    ("Parsed", "Failed"): TicketTransitionRule(
        guard=_has_blockers_or_majors,
        guard_error="Parsed -> Failed requires at least one blocker or major finding.",
    ),
    ("Parsed", "ReadyForApproval"): TicketTransitionRule(
        guard=lambda ctx: _all_verified(ctx) and _no_blockers_or_majors(ctx),
        guard_error="ReadyForApproval requires 0 unverified fields and 0 blockers/majors.",
    ),
    ("NeedsVerification", "Failed"): TicketTransitionRule(
        guard=lambda ctx: _all_verified(ctx) and _has_blockers_or_majors(ctx),
        guard_error="Verification must complete with blockers/majors to transition to Failed.",
    ),
    ("NeedsVerification", "ReadyForApproval"): TicketTransitionRule(
        guard=lambda ctx: _all_verified(ctx) and _no_blockers_or_majors(ctx),
        guard_error="All fields must be verified and 0 blockers/majors remain.",
    ),
    ("Failed", "Submitted"): TicketTransitionRule(),  # Resubmission round
    ("ReadyForApproval", "Approved"): TicketTransitionRule(
        guard=_can_approve,
        guard_error="Approval requires senior+ role and approver cannot be submitter.",
    ),
    ("ReadyForApproval", "Returned"): TicketTransitionRule(
        guard=lambda ctx: _is_senior_plus(ctx) and _requires_comment(ctx),
        guard_error="Returning a ticket requires senior+ role and a non-empty comment.",
    ),
    ("Returned", "Submitted"): TicketTransitionRule(),  # Resubmission round
    ("Approved", "Released"): TicketTransitionRule(
        guard=_is_senior_plus,
        guard_error="Releasing an approved ticket requires senior+ role.",
    ),
}


def validate_ticket_transition(
    from_status: str,
    to_status: str,
    context: TicketTransitionContext | None = None,
) -> TicketTransitionRule:
    """Validate that (from_status -> to_status) is permitted for Gate tickets."""
    if from_status not in TICKET_STATUSES or to_status not in TICKET_STATUSES:
        raise InvalidTransition(f"Unknown ticket transition {from_status!r} -> {to_status!r}.")
    rule = ALLOWED_TICKET_TRANSITIONS.get((from_status, to_status))
    if rule is None:
        raise InvalidTransition(
            f"Ticket transition {from_status!r} -> {to_status!r} is not allowed."
        )
    ctx = context or TicketTransitionContext()
    if not rule.guard(ctx):
        raise InvalidTransition(rule.guard_error)
    return rule
