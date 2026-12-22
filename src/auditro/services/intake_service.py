"""Business rules for creating app-originated Drive gate requests."""
from __future__ import annotations

import re

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import (
    ClientDTO,
    DriveFileMetadataDTO,
    EmailIntakeAuthorizationDTO,
    IntakeRequestDTO,
    UserProfileDTO,
)
from auditro.data.repositories.intake_repo import IntakeRepository
from auditro.services.drive_service import DriveService

_DRIVE_FILE_ID = re.compile(r"^[A-Za-z0-9_-]{1,200}$")


class IntakeService:
    """Validate staff request fields before delegating authorization to Supabase RLS/RPC."""

    def __init__(
        self,
        repo: IntakeRepository,
        *,
        drive_service: DriveService | None = None,
    ) -> None:
        self.repo = repo
        self.drive_service = drive_service

    def resolve_app_drive_file(
        self,
        actor: UserProfileDTO,
        *,
        client: ClientDTO,
        drive_link: str,
    ) -> DriveFileMetadataDTO:
        """Validate a pasted link with the signed-in staff member's Drive OAuth token."""
        if not actor.is_active:
            raise AccessDeniedError("Inactive users cannot access Drive files.")
        if not client.is_active:
            raise GateError("The selected client is inactive.", code="CLIENT_INACTIVE")
        if self.drive_service is None:
            raise GateError("Google Drive is not configured.", code="DRIVE_CONFIG")
        return self.drive_service.resolve_client_file(
            drive_link=drive_link,
            client_folder_id=client.drive_folder_id,
            user_email=actor.email,
        )

    def authorize_email_request(
        self,
        *,
        request_id: str,
        claim_token: str,
    ) -> EmailIntakeAuthorizationDTO:
        """Resolve verified email sender and client membership using the worker RPC."""
        if not request_id.strip() or not claim_token.strip():
            raise GateError("An intake request ID is required.", code="INTAKE_ID_INVALID")
        return self.repo.authorize_email_request(
            request_id=request_id,
            claim_token=claim_token,
        )

    def pin_drive_file_metadata(
        self,
        *,
        request_id: str,
        claim_token: str,
        metadata: DriveFileMetadataDTO,
    ) -> IntakeRequestDTO:
        """Pin the metadata that was checked before a worker downloads the source."""
        if not claim_token.strip():
            raise GateError(
                "A worker claim is required to pin Drive metadata.", code="INTAKE_CLAIM_INVALID"
            )
        return self.repo.pin_drive_file_metadata(
            request_id=request_id,
            claim_token=claim_token,
            metadata={
                "drive_file_id": metadata.id,
                "revision_id": metadata.revision_id,
                "md5": metadata.md5_checksum,
                "modified_at": metadata.modified_time.isoformat()
                if metadata.modified_time is not None
                else None,
                "filename": metadata.name,
                "mime_type": metadata.mime_type,
                "size_bytes": metadata.size_bytes,
            },
        )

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
            len(clean_request_key) < 8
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
