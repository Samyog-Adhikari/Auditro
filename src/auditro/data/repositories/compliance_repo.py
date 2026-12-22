"""Supabase repository for explicitly configured client compliance deadlines."""
from __future__ import annotations

from typing import Any

from auditro.core.exceptions import GateError
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import ComplianceDeadlineDTO


class ComplianceRepository:
    """Read deadlines through RLS and mutate them through audited RPCs."""

    def __init__(self, gateway: SupabaseGateway) -> None:
        self.gateway = gateway

    def list_deadlines(self) -> list[ComplianceDeadlineDTO]:
        response = (
            self.gateway.client.table("compliance_deadlines")
            .select(
                "*, clients(code,legal_name), "
                "owner:profiles!compliance_deadlines_owner_id_fkey(full_name)"
            )
            .order("due_date_ad")
            .limit(1000)
            .execute()
        )
        rows: list[dict[str, Any]] = getattr(response, "data", None) or []
        return [self._parse(row) for row in rows]

    def create_deadline(self, payload: dict[str, object]) -> ComplianceDeadlineDTO:
        response = self.gateway.client.rpc(
            "create_compliance_deadline",
            {
                "p_client_id": payload["client_id"],
                "p_obligation": payload["obligation"],
                "p_period_bs": payload["period_bs"],
                "p_due_date_bs": payload["due_date_bs"],
                "p_due_date_ad": payload["due_date_ad"],
                "p_owner_id": payload.get("owner_id"),
                "p_source_note": payload["source_note"],
            },
        ).execute()
        data: Any = getattr(response, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected compliance deadline response.")
        return self._parse(row)

    def mark_done(self, deadline_id: str, reason: str) -> ComplianceDeadlineDTO:
        response = self.gateway.client.rpc(
            "complete_compliance_deadline",
            {"p_deadline_id": deadline_id, "p_reason": reason},
        ).execute()
        data: Any = getattr(response, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected completed deadline response.")
        return self._parse(row)

    @staticmethod
    def _parse(row: dict[str, Any]) -> ComplianceDeadlineDTO:
        client = row.get("clients")
        owner = row.get("owner")
        return ComplianceDeadlineDTO(
            id=str(row["id"]),
            client_id=str(row["client_id"]),
            client_code=str(client.get("code") or "") if isinstance(client, dict) else "",
            client_name=(
                str(client.get("legal_name") or "") if isinstance(client, dict) else ""
            ),
            obligation=row["obligation"],
            period_bs=str(row["period_bs"]),
            due_date_bs=str(row["due_date_bs"]),
            due_date_ad=row["due_date_ad"],
            status=row.get("status", "pending"),
            owner_id=str(row["owner_id"]) if row.get("owner_id") else None,
            owner_name=str(owner.get("full_name") or "") if isinstance(owner, dict) else "",
            source_note=str(row.get("source_note") or ""),
            completion_reason=str(row.get("completion_reason") or ""),
            daily_task_id=(
                str(row["daily_task_id"]) if row.get("daily_task_id") else None
            ),
            ticket_id=str(row["ticket_id"]) if row.get("ticket_id") else None,
            created_at=row.get("created_at"),
        )
