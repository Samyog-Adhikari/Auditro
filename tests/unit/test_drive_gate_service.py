"""Drive Link Gate source authorization, shared evaluation, and OAuth callback tests."""
from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

import httpx
import pytest

from auditro.core.exceptions import GateError
from auditro.data.dtos import CheckFileResultDTO, ClientDTO, DriveFileMetadataDTO
from auditro.rules.models import HistoryContext
from auditro.services.drive_gate_service import DriveGateService
from auditro.services.drive_oauth_callback import DriveOAuthCallbackReceiver
from auditro.services.drive_service import XLSX_MIME


class _FakeDriveService:
    def __init__(self, *, metadata: DriveFileMetadataDTO, source: Path) -> None:
        self.metadata = metadata
        self.source = source
        self.resolved_client_folder: str | None = None

    def resolve_client_file(self, **kwargs: Any) -> DriveFileMetadataDTO:
        self.resolved_client_folder = kwargs["client_folder_id"]
        return self.metadata

    def download_resolved_file(
        self,
        metadata: DriveFileMetadataDTO,
        *,
        dest_path: Path,
        **kwargs: Any,
    ) -> Path:
        assert metadata.revision_id == "rev-12"
        dest_path.write_bytes(self.source.read_bytes())
        return dest_path


def test_drive_gate_checks_selected_client_file_with_shared_ticket_service(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.xlsx"
    source.write_bytes(b"source workbook")
    metadata = DriveFileMetadataDTO(
        id="drive-file-1",
        name="invoice.xlsx",
        mime_type=XLSX_MIME,
        parents=["client-folder-1"],
        drive_id="shared-drive-1",
        revision_id="rev-12",
        md5_checksum="checksum",
        can_download=True,
    )
    drive = _FakeDriveService(metadata=metadata, source=source)
    result = CheckFileResultDTO(
        file_path="downloaded.xlsx",
        file_sha256="digest",
        gate="bill",
        client_code="ABC",
        rule_set_version="bill-v1",
        passed=True,
        blockers=0,
        majors=0,
        minors=0,
        infos=0,
    )

    class _TicketService:
        def __init__(self) -> None:
            self.drive_events: list[dict[str, str | None]] = []

        def load_history_context(self, **kwargs: Any) -> HistoryContext:
            assert kwargs["client_id"] == "client-1"
            return HistoryContext(used_invoice_numbers=["INV-OLD"])

        def check_local_file(self, file_path: Path, **kwargs: Any) -> CheckFileResultDTO:
            assert file_path.suffix == ".xlsx"
            assert kwargs["gate"] == "bill"
            assert kwargs["client"].code == "ABC"
            assert kwargs["history"].used_invoice_numbers == ["INV-OLD"]
            return result

        def log_drive_access_event(
            self,
            *,
            file_id: str,
            action: str,
            result: str,
            client_id: str | None = None,
            ticket_id: str | None = None,
        ) -> bool:
            self.drive_events.append(
                {
                    "file_id": file_id,
                    "action": action,
                    "result": result,
                    "client_id": client_id,
                    "ticket_id": ticket_id,
                }
            )
            return True

    client = ClientDTO(
        id="client-1",
        code="ABC",
        legal_name="ABC Trading",
        pan="601234567",
        drive_folder_id="client-folder-1",
    )
    ticket_service = _TicketService()
    checked = DriveGateService(drive, ticket_service).check_link(  # type: ignore[arg-type]
        "https://drive.google.com/file/d/drive-file-1/view",
        client=client,
        user_email="staff@firm.example",
    )
    try:
        assert checked.result is result
        assert checked.metadata.revision_id == "rev-12"
        assert checked.source_path.is_file()
        assert drive.resolved_client_folder == "client-folder-1"
        assert checked.audit_recorded
        assert [event["action"] for event in ticket_service.drive_events] == [
            "check",
            "download",
        ]
        assert all(event["client_id"] == "client-1" for event in ticket_service.drive_events)
    finally:
        checked.temporary_directory.cleanup()


def test_drive_gate_rejects_inactive_client_before_drive_lookup(tmp_path: Path) -> None:
    source = tmp_path / "source.xlsx"
    source.write_bytes(b"source")
    drive = _FakeDriveService(
        metadata=DriveFileMetadataDTO(
            id="drive-file-1", name="invoice.xlsx", mime_type=XLSX_MIME
        ),
        source=source,
    )
    client = ClientDTO(
        id="client-1",
        code="ABC",
        legal_name="ABC Trading",
        pan="601234567",
        is_active=False,
        drive_folder_id="client-folder-1",
    )

    with pytest.raises(GateError) as exc_info:
        DriveGateService(drive, object()).check_link(  # type: ignore[arg-type]
            "https://drive.google.com/file/d/drive-file-1/view",
            client=client,
            user_email="staff@firm.example",
        )
    assert exc_info.value.code == "CLIENT_INACTIVE"
    assert drive.resolved_client_folder is None


def _unused_loopback_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_drive_oauth_callback_returns_only_state_verified_code() -> None:
    port = _unused_loopback_port()
    callback = DriveOAuthCallbackReceiver(f"http://127.0.0.1:{port}/callback", "state-1")
    try:
        response = httpx.get(
            f"http://127.0.0.1:{port}/callback?state=state-1&code=opaque-code", timeout=2
        )
        assert response.status_code == 200
        assert callback.wait_for_code(timeout_s=1) == "opaque-code"
    finally:
        callback.close()


def test_drive_oauth_callback_rejects_wrong_state() -> None:
    port = _unused_loopback_port()
    callback = DriveOAuthCallbackReceiver(f"http://127.0.0.1:{port}/callback", "expected")
    try:
        response = httpx.get(
            f"http://127.0.0.1:{port}/callback?state=attacker&code=opaque-code", timeout=2
        )
        assert response.status_code == 400
        with pytest.raises(GateError) as exc_info:
            callback.wait_for_code(timeout_s=1)
        assert exc_info.value.code == "DRIVE_OAUTH_DENIED"
    finally:
        callback.close()
