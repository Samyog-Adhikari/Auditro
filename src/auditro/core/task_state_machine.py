"""Declarative Daily Task state machine transition table and guards."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from auditro.core.exceptions import InvalidTransition

DAILY_TASK_STATUSES: tuple[str, ...] = (
    "Open",
    "Assigned",
    "Claimed",
    "InProgress",
    "WaitingReview",
    "Done",
    "Cancelled",
)


@dataclass(frozen=True)
class TaskTransitionContext:
    """Metadata evaluated by daily task transition guards."""

    reason: str | None = None
    is_admin_or_manager: bool = False
    is_assignee: bool = False


GuardFn = Callable[[TaskTransitionContext], bool]


def _always(_ctx: TaskTransitionContext) -> bool:
    return True


def _requires_reason(ctx: TaskTransitionContext) -> bool:
    return bool(ctx.reason and ctx.reason.strip())


@dataclass(frozen=True)
class TaskTransitionRule:
    """Permitted daily task edge with optional guard."""

    guard: GuardFn = _always
    guard_error: str = "Task transition guard rejected."


ALLOWED_TASK_TRANSITIONS: dict[tuple[str, str], TaskTransitionRule] = {
    ("Open", "Assigned"): TaskTransitionRule(),
    ("Open", "Claimed"): TaskTransitionRule(),
    ("Open", "Cancelled"): TaskTransitionRule(
        guard=_requires_reason,
        guard_error="Cancelling a task requires a reason.",
    ),
    ("Assigned", "InProgress"): TaskTransitionRule(),
    ("Assigned", "Assigned"): TaskTransitionRule(
        guard=_requires_reason,
        guard_error="Reassigning a task requires a reason.",
    ),
    ("Assigned", "Open"): TaskTransitionRule(
        guard=_requires_reason,
        guard_error="Unassigning a task requires a reason.",
    ),
    ("Assigned", "Cancelled"): TaskTransitionRule(
        guard=_requires_reason,
        guard_error="Cancelling a task requires a reason.",
    ),
    ("Claimed", "InProgress"): TaskTransitionRule(),
    ("Claimed", "Assigned"): TaskTransitionRule(
        guard=_requires_reason,
        guard_error="Reassigning a claimed task requires a reason.",
    ),
    ("Claimed", "Open"): TaskTransitionRule(
        guard=_requires_reason,
        guard_error="Releasing a claimed task requires a reason.",
    ),
    ("InProgress", "WaitingReview"): TaskTransitionRule(),
    ("InProgress", "Done"): TaskTransitionRule(),
    ("InProgress", "Open"): TaskTransitionRule(
        guard=_requires_reason,
        guard_error="Releasing an in-progress task requires a reason.",
    ),
    ("WaitingReview", "InProgress"): TaskTransitionRule(
        guard=_requires_reason,
        guard_error="Returning a task requires a comment.",
    ),
    ("WaitingReview", "Done"): TaskTransitionRule(),
}


def validate_task_transition(
    from_status: str,
    to_status: str,
    context: TaskTransitionContext | None = None,
) -> TaskTransitionRule:
    """Validate that (from_status -> to_status) is permitted for daily_tasks."""
    if from_status not in DAILY_TASK_STATUSES or to_status not in DAILY_TASK_STATUSES:
        raise InvalidTransition(f"Unknown task transition {from_status!r} -> {to_status!r}.")
    rule = ALLOWED_TASK_TRANSITIONS.get((from_status, to_status))
    if rule is None:
        raise InvalidTransition(f"Task transition {from_status} -> {to_status} is not allowed.")
    ctx = context or TaskTransitionContext()
    if not rule.guard(ctx):
        raise InvalidTransition(rule.guard_error)
    return rule
