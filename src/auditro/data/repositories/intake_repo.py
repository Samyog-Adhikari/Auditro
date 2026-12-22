"""Supabase repository for staff-created Drive gate intake requests."""
from __future__ import annotations

from typing import Any

from auditro.core.exceptions import GateError
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import EmailIntakeAuthorizationDTO, IntakeRequestDTO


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
                    "p_sender_authenticated": False,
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

    def authorize_email_request(
        self,
        *,
        request_id: str,
        claim_token: str,
    ) -> EmailIntakeAuthorizationDTO:
        """Resolve an authenticated company sender and client membership in Supabase."""
        try:
            response = self.gateway.client.rpc(
                "authorize_email_intake",
                {"p_request_id": request_id, "p_claim_token": claim_token},
            ).execute()
        except Exception as exc:
            raise GateError(
                "Could not authorize the email intake request.", code="INTAKE_AUTH_FAILED"
            ) from exc

        data: Any = getattr(response, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected authorize_email_intake response.")
        return EmailIntakeAuthorizationDTO.model_validate(row)

    def pin_drive_file_metadata(
        self,
        *,
        request_id: str,
        claim_token: str,
        metadata: dict[str, object],
    ) -> IntakeRequestDTO:
        """Pin authorized Drive metadata while the caller holds the active worker lease."""
        try:
            response = self.gateway.client.rpc(
                "pin_intake_file_metadata",
                {
                    "p_request_id": request_id,
                    "p_claim_token": claim_token,
                    "p_file_metadata": metadata,
                },
            ).execute()
        except Exception as exc:
            raise GateError(
                "Could not pin Drive file metadata.", code="INTAKE_METADATA_PIN_FAILED"
            ) from exc

        data: Any = getattr(response, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected pin_intake_file_metadata response.")
        return IntakeRequestDTO.model_validate(row)
