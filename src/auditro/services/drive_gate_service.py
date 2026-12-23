"""Authorized local Drive source download and shared #bill evaluation."""
from __future__ import annotations

import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import CheckFileResultDTO, ClientDTO, ClientServiceDTO, DriveFileMetadataDTO
from auditro.services.drive_service import SUPPORTED_BILL_MIME_EXTENSIONS, DriveService
from auditro.services.ticket_service import TicketService


@dataclass(frozen=True)
class DriveGateCheckResult:
    """Local findings plus the pinned Drive metadata and its temporary source file."""

    result: CheckFileResultDTO
    metadata: DriveFileMetadataDTO
    source_path: Path
    temporary_directory: tempfile.TemporaryDirectory[str]
    audit_recorded: bool = False


class DriveGateService:
    """Authorize one Drive file under the selected client's folder and run shared rules."""

    def __init__(self, drive_service: DriveService, ticket_service: TicketService) -> None:
        self.drive_service = drive_service
        self.ticket_service = ticket_service

    def check_link(
        self,
        drive_link: str,
        *,
        client: ClientDTO,
        user_email: str,
        services: list[ClientServiceDTO] | None = None,
    ) -> DriveGateCheckResult:
        """Download a pinned, client-folder-authorized revision and run ``#bill`` rules."""
        if not client.is_active:
            raise GateError("The selected client is inactive.", code="CLIENT_INACTIVE")
        if not client.drive_folder_id:
            raise GateError(
                "The selected client has no configured Drive folder.",
                code="DRIVE_FOLDER_NOT_CONFIGURED",
            )
        file_id: str | None = None
        temporary_directory: tempfile.TemporaryDirectory[str] | None = None
        try:
            file_id = DriveService.parse_file_id(drive_link)
            metadata = self.drive_service.resolve_client_file(
                drive_link=drive_link,
                client_folder_id=client.drive_folder_id,
                user_email=user_email,
            )
            allowed_extensions = SUPPORTED_BILL_MIME_EXTENSIONS.get(metadata.mime_type, frozenset())
            suffix = Path(metadata.name).suffix.casefold()
            if suffix not in allowed_extensions:
                raise GateError(
                    "The Drive file extension does not match its supported file type.",
                    code="DRIVE_UNSUPPORTED_FILE",
                )

            temporary_directory = tempfile.TemporaryDirectory(prefix="auditro-drive-gate-")
            source_path = Path(temporary_directory.name) / f"{uuid.uuid4().hex}{suffix}"
            self.drive_service.download_resolved_file(
                metadata,
                dest_path=source_path,
                user_email=user_email,
            )
            result = self.ticket_service.check_local_file(
                source_path,
                client=client,
                services=services,
                gate="bill",
                history=self.ticket_service.load_history_context(client_id=client.id),
            )
        except Exception as exc:
            if file_id:
                result_code = "denied" if isinstance(exc, AccessDeniedError) else "unavailable"
                self.ticket_service.log_drive_access_event(
                    file_id=file_id,
                    action="check",
                    result=result_code,
                    client_id=client.id,
                )
            if temporary_directory is not None:
                temporary_directory.cleanup()
            raise
        audit_recorded = self.ticket_service.log_drive_access_event(
            file_id=metadata.id,
            action="check",
            result="allowed",
            client_id=client.id,
        )
        audit_recorded = (
            self.ticket_service.log_drive_access_event(
                file_id=metadata.id,
                action="download",
                result="allowed",
                client_id=client.id,
            )
            and audit_recorded
        )
        return DriveGateCheckResult(
            result=result,
            metadata=metadata,
            source_path=source_path,
            temporary_directory=temporary_directory,
            audit_recorded=audit_recorded,
        )
