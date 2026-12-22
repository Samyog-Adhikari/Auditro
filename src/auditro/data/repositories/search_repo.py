"""RLS-scoped global search over client, ticket, and invoice records."""
from __future__ import annotations

from typing import Any

from auditro.data.client import SupabaseGateway
from auditro.data.dtos import SearchResultDTO


class SearchRepository:
    """Search only authenticated tables and never log the user's search text."""

    def __init__(self, gateway: SupabaseGateway) -> None:
        self.gateway = gateway

    def search(self, query: str, *, limit: int = 10) -> list[SearchResultDTO]:
        pattern = f"%{_escape_like(query)}%"
        results: list[SearchResultDTO] = []
        seen: set[tuple[str, str]] = set()

        for field, kind in (("code", "client"), ("legal_name", "client"), ("pan", "PAN")):
            response = (
                self.gateway.client.table("clients")
                .select("id,code,legal_name")
                .ilike(field, pattern)
                .limit(limit)
                .execute()
            )
            rows: list[dict[str, Any]] = getattr(response, "data", None) or []
            for row in rows:
                client_id = str(row.get("id") or "")
                if not client_id or ("client", client_id) in seen:
                    continue
                seen.add(("client", client_id))
                code = str(row.get("code") or "")
                legal_name = str(row.get("legal_name") or "")
                results.append(
                    SearchResultDTO(
                        kind=kind,  # type: ignore[arg-type]
                        title=legal_name or code,
                        subtitle=(
                            f"Client {code} — PAN match"
                            if kind == "PAN"
                            else f"Client {code}"
                        ),
                        target_view="clients",
                        target_id=client_id,
                    )
                )

        ticket_response = (
            self.gateway.client.table("tickets")
            .select("id,ticket_no,gate,client_id,clients(code)")
            .ilike("ticket_no", pattern)
            .limit(limit)
            .execute()
        )
        ticket_rows: list[dict[str, Any]] = getattr(ticket_response, "data", None) or []
        for row in ticket_rows:
            ticket_id = str(row.get("id") or "")
            if not ticket_id or ("ticket", ticket_id) in seen:
                continue
            seen.add(("ticket", ticket_id))
            relation = row.get("clients")
            code = str(relation.get("code") or "") if isinstance(relation, dict) else ""
            results.append(
                SearchResultDTO(
                    kind="ticket",
                    title=str(row.get("ticket_no") or "Ticket"),
                    subtitle=f"Gate #{row.get('gate') or ''} · Client {code}",
                    target_view="tickets",
                    target_id=ticket_id,
                )
            )

        invoice_response = (
            self.gateway.client.table("submissions")
            .select(
                "id,data,rounds!inner(ticket_id,tickets!inner(id,ticket_no,gate,clients(code)))"
            )
            .ilike("data->header->>invoice_no", pattern)
            .limit(limit)
            .execute()
        )
        invoice_rows: list[dict[str, Any]] = getattr(invoice_response, "data", None) or []
        for row in invoice_rows:
            round_relation = row.get("rounds")
            ticket = round_relation.get("tickets") if isinstance(round_relation, dict) else None
            if not isinstance(ticket, dict):
                continue
            ticket_id = str(ticket.get("id") or "")
            if not ticket_id or ("invoice", str(row.get("id") or ticket_id)) in seen:
                continue
            invoice_data = row.get("data")
            header = invoice_data.get("header") if isinstance(invoice_data, dict) else None
            invoice_no = header.get("invoice_no") if isinstance(header, dict) else ""
            if not invoice_no:
                continue
            seen.add(("invoice", str(row.get("id") or ticket_id)))
            relation = ticket.get("clients")
            code = str(relation.get("code") or "") if isinstance(relation, dict) else ""
            results.append(
                SearchResultDTO(
                    kind="invoice",
                    title=f"Invoice {invoice_no}",
                    subtitle=f"Ticket {ticket.get('ticket_no') or ''} · Client {code}",
                    target_view="tickets",
                    target_id=ticket_id,
                )
            )
        return results[:limit]


def _escape_like(value: str) -> str:
    """Treat user-entered percent and underscore as literal search characters."""
    return value.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
