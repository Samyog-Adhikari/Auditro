"""Business rules for creating app-originated Drive gate requests."""
from __future__ import annotations

import re

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import ClientDTO, IntakeRequestDTO, UserProfileDTO
from auditro.data.repositories.intake_repo import IntakeRepository

_DRIVE_FILE_ID = re.compile(r"^[A-Za-z0-9_-]{1,200}$")


class IntakeService:
    """Validate staff request fields before delegating authorization to Supabase RLS/RPC."""

    def __init__(self, repo: IntakeRepository) -> None:
        self.repo = repo

    def create_app_request(
        self,
        actor: UserProfileDTO,
        *,
        client: ClientDTO,
        gate: str,
        drive_file_id: str,
        request_key: str,
    ) -> IntakeRequestDTO:
        """Queue one Drive file for a staff member's selected client and gate."""
        if not actor.is_active:
            raise AccessDeniedError("Inactive users cannot create Drive gate requests.")
        if not client.is_active:
            raise GateError("The selected client is inactive.", code="CLIENT_INACTIVE")
        if gate != "bill":
            raise GateError(
                "Only the #bill Drive gate is enabled in this task.", code="GATE_UNSUPPORTED"
            )

        clean_request_key = request_key.strip()
        if (
            not clean_request_key
            or len(clean_request_key) > 255
            or any(ord(char) < 32 for char in request_key)
        ):
            raise GateError("A valid intake request key is required.", code="INTAKE_KEY_INVALID")

        clean_file_id = drive_file_id.strip()
        if not _DRIVE_FILE_ID.fullmatch(clean_file_id):
            raise GateError("A canonical Drive file ID is required.", code="DRIVE_FILE_ID_INVALID")

        return self.repo.create_app_request(
            request_key=clean_request_key,
            client_id=client.id,
            client_code=client.code,
            gate=gate,
            drive_file_id=clean_file_id,
        )
