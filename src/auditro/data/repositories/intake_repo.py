"""Supabase repository for staff-created Drive gate intake requests."""
from __future__ import annotations

from typing import Any

from auditro.core.exceptions import GateError
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import IntakeRequestDTO


class IntakeRepository:
    """Create and read intake requests through the signed-in user's Supabase client."""

    def __init__(self, gateway: SupabaseGateway) -> None:
        self.gateway = gateway

    def create_app_request(
        self,
        *,
        request_key: str,
        client_id: str,
        client_code: str,
        gate: str,
        drive_file_id: str,
    ) -> IntakeRequestDTO:
        """Create an app request through the RLS-aware, idempotent RPC."""
        try:
            response = self.gateway.client.rpc(
                "create_intake_request",
                {
                    "p_channel": "app",
                    "p_request_key": request_key,
                    "p_message_id": None,
                    "p_sender_email": None,
                    "p_client_id": client_id,
                    "p_client_code": client_code,
                    "p_gate": gate,
                    "p_drive_file_id": drive_file_id,
                },
            ).execute()
        except Exception as exc:
            raise GateError(
                "Could not create the Drive gate request.", code="INTAKE_CREATE_FAILED"
            ) from exc

        data: Any = getattr(response, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected create_intake_request response.")
        return IntakeRequestDTO.model_validate(row)
