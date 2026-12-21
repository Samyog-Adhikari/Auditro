"""Approval matrix evaluation, ticket sign-off, and finding waiver service."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.core.state_machine import TicketTransitionContext, validate_ticket_transition
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import TicketSummaryDTO, UserProfileDTO, WaiverDTO

NON_WAIVABLE_BLOCKERS: frozenset[str] = frozenset(
    {
        "PARSE-001",
        "PARSE-002",
        "PARSE-003",
        "BILL-001",
        "BILL-002",
        "BILL-004",
        "BILL-005",
        "BILL-007",
        "BILL-012",
        "BILL-013",
        "BILL-014",
        "BILL-015",
        "BILL-016",
        "BILL-017",
    }
)


class ApprovalService:
    """Evaluates approval matrix steps, executes sign-offs, and manages waivers."""

    def __init__(
        self,
        gateway: SupabaseGateway | None,
        *,
        matrix_path: Path,
    ) -> None:
        self.gateway = gateway
        self.matrix_path = matrix_path

    def required_steps(
        self,
        *,
        gate: str,
        grand_total: Decimal = Decimal("0.00"),
        risk_level: str = "low",
    ) -> list[str]:
        """Return ordered required approver roles from approval_matrix.yaml."""
        raw: dict[str, Any] = yaml.safe_load(self.matrix_path.read_text(encoding="utf-8")) or {}
        gate_cfg = (raw.get("gates") or {}).get(gate) or raw.get("default") or {}
        steps = [str(s["role"]) for s in (gate_cfg.get("steps") or []) if "role" in s]
        for esc in gate_cfg.get("escalate") or []:
            when = esc.get("when") or {}
            clauses = when.get("any") or []
            triggered = False
            for c in clauses:
                ref = c.get("ref")
                if ref == "header.grand_total" and "gt" in c:
                    if grand_total > Decimal(str(c["gt"])):
                        triggered = True
                elif ref == "client.risk_level" and "equals" in c and risk_level == c["equals"]:
                    triggered = True
            if triggered:
                for extra in esc.get("add_steps") or []:
                    role = str(extra["role"])
                    if role not in steps:
                        steps.append(role)
        return steps or ["senior"]

    def approve_ticket(
        self,
        actor: UserProfileDTO,
        ticket: TicketSummaryDTO,
        *,
        comment: str | None = None,
    ) -> None:
        """Approve a ReadyForApproval ticket (senior+, submitter != approver)."""
        ctx = TicketTransitionContext(
            actor_role=actor.role,
            actor_id=actor.id,
            submitter_id=ticket.submitted_by or "",
            comment=comment,
        )
        validate_ticket_transition(ticket.status, "Approved", ctx)
        if self.gateway is None:
            raise GateError("Supabase gateway is not configured.")
        self.gateway.client.rpc(
            "approve_ticket",
            {"p_ticket_id": ticket.id, "p_comment": comment or ""},
        ).execute()

    def return_ticket(
        self,
        actor: UserProfileDTO,
        ticket: TicketSummaryDTO,
        *,
        comment: str,
    ) -> None:
        """Return a ReadyForApproval ticket with mandatory comment."""
        ctx = TicketTransitionContext(
            actor_role=actor.role,
            actor_id=actor.id,
            submitter_id=ticket.submitted_by or "",
            comment=comment,
        )
        validate_ticket_transition(ticket.status, "Returned", ctx)
        if self.gateway is None:
            raise GateError("Supabase gateway is not configured.")
        self.gateway.client.rpc(
            "transition_ticket",
            {"p_ticket_id": ticket.id, "p_to_status": "Returned", "p_comment": comment},
        ).execute()

    def release_ticket(self, actor: UserProfileDTO, ticket: TicketSummaryDTO) -> None:
        """Release an Approved ticket."""
        ctx = TicketTransitionContext(actor_role=actor.role, actor_id=actor.id)
        validate_ticket_transition(ticket.status, "Released", ctx)
        if self.gateway is None:
            raise GateError("Supabase gateway is not configured.")
        self.gateway.client.rpc(
            "transition_ticket",
            {"p_ticket_id": ticket.id, "p_to_status": "Released", "p_comment": None},
        ).execute()

    def waive_finding(
        self,
        actor: UserProfileDTO,
        *,
        finding_id: str,
        rule_id: str,
        reason: str,
        expires_at: datetime | None = None,
    ) -> None:
        """Waive an eligible finding; blocks arithmetic, identity, and exact-duplicate Blockers."""
        if actor.role not in {"senior", "manager", "partner", "admin"}:
            raise AccessDeniedError("Senior or higher role required to waive findings.")
        if rule_id in NON_WAIVABLE_BLOCKERS:
            raise GateError(
                f"Rule {rule_id} is a non-waivable arithmetic/identity/duplicate Blocker.",
                code="WAIVER_FORBIDDEN",
            )
        if not reason.strip():
            raise GateError("A written justification reason is required for waivers.")
        if self.gateway is None:
            raise GateError("Supabase gateway is not configured.")
        self.gateway.client.rpc(
            "waive_finding",
            {
                "p_finding_id": finding_id,
                "p_reason": reason.strip(),
                "p_expires_at": expires_at.isoformat() if expires_at else None,
            },
        ).execute()

    def list_waivers(self, *, client_id: str | None = None) -> list[WaiverDTO]:
        """List active/historical waivers from Supabase exceptions table."""
        if self.gateway is None:
            return []
        query: Any = (
            self.gateway.client.table("exceptions")
            .select("*")
            .order("created_at", desc=True)
        )
        if client_id:
            query = query.eq("client_id", client_id)
        res = query.execute()
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        return [WaiverDTO.model_validate(r) for r in rows]
