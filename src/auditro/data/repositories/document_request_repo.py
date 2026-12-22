"""Supabase repository for client document requests and lifecycle RPCs."""

from __future__ import annotations

from typing import Any

from auditro.core.exceptions import GateError
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import DocumentRequestDTO


class DocumentRequestRepository:
    """Read client-scoped document requests and mutate through audited RPCs."""

    def __init__(self, gateway: SupabaseGateway) -> None:
        self.gateway = gateway

    def list_requests(self) -> list[DocumentRequestDTO]:
        response = (
            self.gateway.client.table("client_document_requests")
            .select(
                "*, clients(code,legal_name), "
                "owner:profiles!client_document_requests_owner_id_fkey(full_name)"
            )
            .order("created_at", desc=True)
            .limit(1000)
            .execute()
        )
        rows: list[dict[str, Any]] = getattr(response, "data", None) or []
        return [self._parse(row) for row in rows]

    def create_request(self, payload: dict[str, object]) -> DocumentRequestDTO:
        response = self.gateway.client.rpc(
            "create_client_document_request",
            {
                "p_client_id": payload["client_id"],
                "p_document_kind": payload["document_kind"],
                "p_period_bs": payload["period_bs"],
                "p_due_date_bs": payload["due_date_bs"],
                "p_due_date_ad": payload["due_date_ad"],
                "p_owner_id": payload["owner_id"],
                "p_reminder_draft": payload["reminder_draft"],
                "p_daily_task_id": payload["daily_task_id"],
                "p_ticket_id": payload["ticket_id"],
            },
        ).execute()
        return self._parse_rpc_row(response)

    def transition(self, request_id: str, status: str, reason: str) -> DocumentRequestDTO:
        response = self.gateway.client.rpc(
            "transition_client_document_request",
            {
                "p_request_id": request_id,
                "p_status": status,
                "p_reason": reason,
            },
        ).execute()
        return self._parse_rpc_row(response)

    @classmethod
    def _parse_rpc_row(cls, response: object) -> DocumentRequestDTO:
        data: Any = getattr(response, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected document request response.")
        return cls._parse(row)

    @staticmethod
    def _parse(row: dict[str, Any]) -> DocumentRequestDTO:
        client = row.get("clients")
        owner = row.get("owner")
        return DocumentRequestDTO(
            id=str(row["id"]),
            client_id=str(row["client_id"]),
            client_code=str(client.get("code") or "") if isinstance(client, dict) else "",
            client_name=(str(client.get("legal_name") or "") if isinstance(client, dict) else ""),
            document_kind=str(row["document_kind"]),
            period_bs=str(row.get("period_bs") or ""),
            due_date_bs=(str(row["due_date_bs"]) if row.get("due_date_bs") else None),
            due_date_ad=row.get("due_date_ad"),
            owner_id=str(row["owner_id"]) if row.get("owner_id") else None,
            owner_name=str(owner.get("full_name") or "") if isinstance(owner, dict) else "",
            status=row.get("status", "waiting"),
            reminder_draft=str(row.get("reminder_draft") or ""),
            daily_task_id=(str(row["daily_task_id"]) if row.get("daily_task_id") else None),
            ticket_id=str(row["ticket_id"]) if row.get("ticket_id") else None,
            created_at=row.get("created_at"),
        )
