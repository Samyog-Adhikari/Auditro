"""Supabase repository for Quality Review Gate tickets, rounds, and findings."""
from __future__ import annotations

from typing import Any

from auditro.core.exceptions import GateError
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import FindingDTO, RoundDTO, TicketDetailDTO, TicketSummaryDTO


class TicketRepository:
    """Reads and mutates tickets via Supabase tables and atomic RPCs."""

    def __init__(self, gateway: SupabaseGateway) -> None:
        self.gateway = gateway

    def list_tickets(
        self,
        *,
        status: str | None = None,
        gate: str | None = None,
    ) -> list[TicketSummaryDTO]:
        """List tickets scoped by RLS."""
        query: Any = (
            self.gateway.client.table("tickets")
            .select("*, clients(code), profiles!tickets_submitter_id_fkey(full_name)")
            .order("created_at", desc=True)
        )
        if status:
            query = query.eq("status", status)
        if gate:
            query = query.eq("gate", gate)
        res = query.execute()
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        return [self._parse_ticket(r) for r in rows]

    def get_ticket_detail(self, ticket_id: str, round_no: int | None = None) -> TicketDetailDTO:
        """Fetch ticket summary, rounds, findings, outputs, and approvals."""
        t_res = (
            self.gateway.client.table("tickets")
            .select("*, clients(code), profiles!tickets_submitter_id_fkey(full_name)")
            .eq("id", ticket_id)
            .single()
            .execute()
        )
        t_row: dict[str, Any] = getattr(t_res, "data", None) or {}
        if not t_row:
            raise GateError("Ticket not found.")
        ticket = self._parse_ticket(t_row)

        r_res = (
            self.gateway.client.table("rounds")
            .select("*")
            .eq("ticket_id", ticket_id)
            .order("round_no")
            .execute()
        )
        r_rows: list[dict[str, Any]] = getattr(r_res, "data", None) or []
        rounds = [RoundDTO.model_validate(r) for r in r_rows]

        target_round = round_no or ticket.current_round
        selected_round = next((item for item in rounds if item.round_no == target_round), None)
        findings: list[FindingDTO] = []
        if selected_round is not None:
            f_res = (
                self.gateway.client.table("findings")
                .select("*")
                .eq("round_id", selected_round.id)
                .execute()
            )
            f_rows: list[dict[str, Any]] = getattr(f_res, "data", None) or []
            findings = [FindingDTO.model_validate(f) for f in f_rows]

        return TicketDetailDTO(ticket=ticket, rounds=rounds, findings=findings)

    def create_ticket_with_round(
        self,
        *,
        client_id: str,
        gate: str,
        submitted_by: str,
        status: str,
        rule_set_version: str,
        passed: bool,
        blockers: int,
        majors: int,
        minors: int,
        infos: int,
        findings: list[dict[str, Any]],
    ) -> TicketSummaryDTO:
        """Allocate next ticket_no via RPC and insert ticket + round 1 + findings."""
        seq_res = self.gateway.client.rpc("next_ticket_no", {}).execute()
        ticket_no = str(getattr(seq_res, "data", "") or "")
        if not ticket_no:
            raise GateError("Failed to allocate ticket number.")

        t_res = (
            self.gateway.client.table("tickets")
            .insert(
                {
                    "ticket_no": ticket_no,
                    "client_id": client_id,
                    "gate": gate,
                    "status": status,
                    "current_round": 1,
                    "submitter_id": submitted_by,
                }
            )
            .execute()
        )
        t_rows: list[dict[str, Any]] = getattr(t_res, "data", None) or []
        if not t_rows:
            raise GateError("Failed to create ticket.")
        ticket = self._parse_ticket(t_rows[0])

        self.gateway.client.table("rounds").insert(
            {
                "ticket_id": ticket.id,
                "round_no": 1,
                "submitted_by": submitted_by,
                "rule_set_version": rule_set_version,
                "passed": passed,
                "blockers": blockers,
                "majors": majors,
                "minors": minors,
                "infos": infos,
            }
        ).execute()

        if findings:
            payloads = [{**f, "ticket_id": ticket.id, "round_no": 1} for f in findings]
            self.gateway.client.table("findings").insert(payloads).execute()

        return ticket

    def route_unrouted(self, ticket_id: str, client_id: str, gate: str) -> TicketSummaryDTO:
        """Route an Unrouted ticket through the access-checked Supabase RPC."""
        res = self.gateway.client.rpc(
            "route_unrouted_ticket",
            {"p_ticket_id": ticket_id, "p_client_id": client_id, "p_gate": gate},
        ).execute()
        data: Any = getattr(res, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected route_unrouted_ticket response.")
        return self._parse_ticket(row)

    def transition_ticket(self, ticket_id: str, to_status: str, comment: str | None = None) -> None:
        """Execute atomic transition_ticket RPC."""
        self.gateway.client.rpc(
            "transition_ticket",
            {"p_ticket_id": ticket_id, "p_to_status": to_status, "p_reason": comment or ""},
        ).execute()

    @staticmethod
    def _parse_ticket(row: dict[str, Any]) -> TicketSummaryDTO:
        client_rel = row.get("clients")
        prof_rel = row.get("profiles")
        return TicketSummaryDTO(
            id=str(row["id"]),
            ticket_no=str(row["ticket_no"]),
            client_id=row.get("client_id"),
            client_code=client_rel.get("code") if isinstance(client_rel, dict) else None,
            gate=str(row.get("gate") or "bill"),
            status=row.get("status", "Submitted"),
            current_round=int(row.get("current_round") or 1),
            submitted_by=row.get("submitter_id", row.get("submitted_by")),
            submitted_by_name=(
                str(prof_rel.get("full_name") or "") if isinstance(prof_rel, dict) else ""
            ),
            created_at=row.get("created_at"),
            updated_at=row.get("updated_at"),
        )
