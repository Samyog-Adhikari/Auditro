"""Supabase repository for clients and client_services."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from auditro.core.exceptions import GateError
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import ClientDTO, ClientServiceDTO


class ClientRepository:
    """Reads and updates client master and service catalogue tables."""

    def __init__(self, gateway: SupabaseGateway) -> None:
        self.gateway = gateway

    def list_clients(self, *, active_only: bool = False, q: str = "") -> list[ClientDTO]:
        """List clients visible to the authenticated user."""
        query: Any = self.gateway.client.table("clients").select("*").order("code")
        if active_only:
            query = query.eq("is_active", True)
        res = query.execute()
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        clients = [ClientDTO.model_validate(r) for r in rows]
        if q.strip():
            needle = q.strip().casefold()
            clients = [
                c
                for c in clients
                if needle in c.code.casefold()
                or needle in c.legal_name.casefold()
                or needle in c.pan.casefold()
            ]
        return clients

    def create_client(self, payload: dict[str, Any]) -> ClientDTO:
        """Insert a new client record."""
        res = self.gateway.client.table("clients").insert(payload).execute()
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        if not rows:
            raise GateError("Failed to create client.")
        return ClientDTO.model_validate(rows[0])

    def update_client(self, client_id: str, updates: dict[str, Any]) -> ClientDTO:
        """Update an existing client record."""
        res = (
            self.gateway.client.table("clients")
            .update(updates)
            .eq("id", client_id)
            .execute()
        )
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        if not rows:
            raise GateError("Client not found or not updated.")
        return ClientDTO.model_validate(rows[0])

    def list_services(self, client_id: str) -> list[ClientServiceDTO]:
        """List service catalogue items for a client."""
        res = (
            self.gateway.client.table("client_services")
            .select("*")
            .eq("client_id", client_id)
            .order("service_name")
            .execute()
        )
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        out: list[ClientServiceDTO] = []
        for r in rows:
            r_copy = dict(r)
            r_copy["default_rate"] = self._format_rate(r_copy.get("default_rate", "0.00"))
            out.append(ClientServiceDTO.model_validate(r_copy))
        return out

    def upsert_service(self, payload: dict[str, Any]) -> ClientServiceDTO:
        """Insert or update a client service catalogue entry."""
        res = self.gateway.client.table("client_services").upsert(payload).execute()
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        if not rows:
            raise GateError("Failed to save client service.")
        row = dict(rows[0])
        row["default_rate"] = self._format_rate(row.get("default_rate", "0.00"))
        return ClientServiceDTO.model_validate(row)

    @staticmethod
    def _format_rate(value: object) -> str:
        """Format database NUMERIC values without a binary float conversion."""
        return f"{Decimal(str(value or '0.00')):.2f}"
