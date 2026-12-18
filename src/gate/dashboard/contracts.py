"""Typed view-model context builders for dashboard Jinja2 templates (TASK.md §3.3)."""
from __future__ import annotations

from typing import Any

from gate.auth.decorators import has_role_at_least
from gate.auth.models import User


def build_ticket_detail_flags(
    actor: User,
    ticket: dict[str, Any],
) -> dict[str, bool]:
    """Compute role/state action visibility flags for tickets/detail.html."""
    status = ticket.get("status", "")
    is_senior = has_role_at_least(actor.role, "senior")
    is_submitter = str(actor.id) == ticket.get("submitter_id")
    return {
        "can_approve": (
            is_senior and not is_submitter and status in {"SeniorReview", "AwaitingFinalApproval"}
        ),
        "can_waive": (
            is_senior and status in {"Returned", "GatePassed", "SeniorReview", "ReturnedBySenior"}
        ),
        "can_release": (is_submitter or is_senior) and status == "Approved",
    }
