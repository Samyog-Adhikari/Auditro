"""Supabase repository for rule_sets metadata."""
from __future__ import annotations

from typing import Any

from auditro.core.exceptions import GateError
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import RuleSetSummaryDTO


class RuleRepository:
    """Reads and activates rule set versions in Supabase."""

    def __init__(self, gateway: SupabaseGateway) -> None:
        self.gateway = gateway

    def list_rule_sets(self, gate: str | None = None) -> list[RuleSetSummaryDTO]:
        """List rule set versions."""
        query: Any = self.gateway.client.table("rule_sets").select("*").order("version", desc=True)
        if gate:
            query = query.eq("gate", gate)
        res = query.execute()
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        return [RuleSetSummaryDTO.model_validate(r) for r in rows]

    def approve_version(
        self,
        *,
        gate: str,
        version: str,
        effective_from_bs: str,
        approved_by: str,
    ) -> RuleSetSummaryDTO:
        """Mark a rule set version as approved."""
        res = (
            self.gateway.client.table("rule_sets")
            .update(
                {
                    "status": "approved",
                    "effective_from_bs": effective_from_bs,
                    "approved_by": approved_by,
                }
            )
            .eq("gate", gate)
            .eq("version", version)
            .execute()
        )
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        if not rows:
            raise GateError(f"RuleSet {gate} v{version} not found.")
        return RuleSetSummaryDTO.model_validate(rows[0])
