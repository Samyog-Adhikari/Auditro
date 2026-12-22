"""Repository for querying and appending to immutable activity_log."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from auditro.data.client import SupabaseGateway
from auditro.data.dtos import ActivityItemDTO


class ActivityRepository:
    """Reads and appends records in Supabase public.activity_log."""

    def __init__(self, gateway: SupabaseGateway) -> None:
        self.gateway = gateway

    def list_activity(
        self,
        *,
        actor_id: str | None = None,
        action: str | None = None,
        entity_type: str | None = None,
        client_id: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 100,
    ) -> list[ActivityItemDTO]:
        """Query activity_log ordered newest-first with optional filters."""
        query: Any = (
            self.gateway.client.table("activity_log")
            .select(
                "id,at,actor_id,actor_name,action,entity_type,entity_id,client_id,summary,clients(code)"
            )
            .order("at", desc=True)
            .limit(limit)
        )
        if actor_id:
            query = query.eq("actor_id", actor_id)
        if action:
            query = query.eq("action", action)
        if entity_type:
            query = query.eq("entity_type", entity_type)
        if client_id:
            query = query.eq("client_id", client_id)
        if date_from is not None:
            query = query.gte("at", date_from.isoformat())
        if date_to is not None:
            query = query.lte("at", date_to.isoformat())

        res = query.execute()
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        return [
            ActivityItemDTO.model_validate(
                {
                    **row,
                    "client_code": (
                        row.get("clients", {}).get("code")
                        if isinstance(row.get("clients"), dict)
                        else None
                    ),
                }
            )
            for row in rows
        ]

    def append_activity(
        self,
        *,
        actor_id: str,
        actor_name: str,
        action: str,
        entity_type: str,
        entity_id: str,
        summary: str = "",
        client_id: str | None = None,
    ) -> None:
        """Insert a non-PII activity record into activity_log."""
        self.gateway.client.table("activity_log").insert(
            {
                "actor_id": actor_id,
                "actor_name": actor_name,
                "action": action,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "client_id": client_id,
                "summary": summary,
            }
        ).execute()
