"""Unit coverage for M14-T1 app intake DTO, service, and repository contract."""
from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import (
    ClientDTO,
    DriveFileMetadataDTO,
    EmailIntakeAuthorizationDTO,
    IntakeRequestDTO,
    UserProfileDTO,
)
from auditro.data.repositories.intake_repo import IntakeRepository
from auditro.services.intake_service import IntakeService


def _profile(*, active: bool = True) -> UserProfileDTO:
    return UserProfileDTO(
        id="00000000-0000-0000-0000-000000000001",
        email="staff@example.com",
        full_name="Test Staff",
        role="junior",
        is_active=active,
    )


def _client(*, active: bool = True) -> ClientDTO:
    return ClientDTO(
        id="00000000-0000-0000-0000-000000000002",
        code="ACME01",
        legal_name="Acme Limited",
        pan="123456789",
        is_active=active,
    )


def _request() -> IntakeRequestDTO:
    now = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
    return IntakeRequestDTO(
        id="00000000-0000-0000-0000-000000000003",
        channel="app",
        request_key="app-request-0001",
        actor_id="00000000-0000-0000-0000-000000000001",
        client_id="00000000-0000-0000-0000-000000000002",
        client_code="ACME01",
        gate="bill",
        drive_file_id="1AbcDefGhijk_123456",
        status="queued",
        created_at=now,
        updated_at=now,
    )


class _FakeIntakeRepo:
    def __init__(self) -> None:
        self.kwargs: dict[str, str] | None = None

    def create_app_request(self, **kwargs: str) -> IntakeRequestDTO:
        self.kwargs = kwargs
        return _request()


class _FakeRpc:
    def __init__(self, row: dict[str, Any]) -> None:
        self.row = row

    def execute(self) -> SimpleNamespace:
        return SimpleNamespace(data=[self.row])


class _FakeClient:
    def __init__(self, row: dict[str, Any]) -> None:
        self.row = row
        self.rpc_calls: list[tuple[str, dict[str, Any]]] = []

    def rpc(self, name: str, params: dict[str, Any]) -> _FakeRpc:
        self.rpc_calls.append((name, params))
        return _FakeRpc(self.row)


class _FakeGateway:
    def __init__(self, row: dict[str, Any]) -> None:
        self.client = _FakeClient(row)


def test_intake_service_creates_bill_request_and_normalizes_inputs() -> None:
    repo = _FakeIntakeRepo()
    service = IntakeService(repo=repo)  # type: ignore[arg-type]

    result = service.create_app_request(
        _profile(),
        client=_client(),
        gate="bill",
        drive_file_id="  1AbcDefGhijk_123456  ",
        request_key="  app-request-0001  ",
    )

    assert result.status == "queued"
    assert repo.kwargs == {
        "request_key": "app-request-0001",
        "client_id": "00000000-0000-0000-0000-000000000002",
        "client_code": "ACME01",
        "gate": "bill",
        "drive_file_id": "1AbcDefGhijk_123456",
    }


def test_intake_service_rejects_inactive_actor_or_client() -> None:
    service = IntakeService(repo=_FakeIntakeRepo())  # type: ignore[arg-type]

    with pytest.raises(AccessDeniedError):
        service.create_app_request(
            _profile(active=False),
            client=_client(),
            gate="bill",
            drive_file_id="1AbcDefGhijk_123456",
            request_key="app-request-0001",
        )

    with pytest.raises(GateError) as error:
        service.create_app_request(
            _profile(),
            client=_client(active=False),
            gate="bill",
            drive_file_id="1AbcDefGhijk_123456",
            request_key="app-request-0001",
        )
    assert error.value.code == "CLIENT_INACTIVE"


@pytest.mark.parametrize(
    ("gate", "drive_file_id", "request_key", "error_code"),
    [
        ("vat", "1AbcDefGhijk_123456", "app-request-0001", "GATE_UNSUPPORTED"),
        ("bill", "https://drive.google.com/file", "app-request-0001", "DRIVE_FILE_ID_INVALID"),
        ("bill", "1AbcDefGhijk_123456", "\nbad-key", "INTAKE_KEY_INVALID"),
    ],
)
def test_intake_service_rejects_unsupported_or_unsafe_request_fields(
    gate: str,
    drive_file_id: str,
    request_key: str,
    error_code: str,
) -> None:
    service = IntakeService(repo=_FakeIntakeRepo())  # type: ignore[arg-type]

    with pytest.raises(GateError) as error:
        service.create_app_request(
            _profile(),
            client=_client(),
            gate=gate,
            drive_file_id=drive_file_id,
            request_key=request_key,
        )
    assert error.value.code == error_code


def test_intake_repository_calls_idempotent_app_rpc() -> None:
    gateway = _FakeGateway(_request().model_dump(mode="json"))
    repo = IntakeRepository(gateway=gateway)  # type: ignore[arg-type]

    result = repo.create_app_request(
        request_key="app-request-0001",
        client_id="00000000-0000-0000-0000-000000000002",
        client_code="ACME01",
        gate="bill",
        drive_file_id="1AbcDefGhijk_123456",
    )

    assert result.id == "00000000-0000-0000-0000-000000000003"
    assert gateway.client.rpc_calls == [
        (
            "create_intake_request",
            {
                "p_channel": "app",
                "p_request_key": "app-request-0001",
                "p_message_id": None,
                "p_sender_email": None,
                    "p_sender_authenticated": False,
                "p_client_id": "00000000-0000-0000-0000-000000000002",
                "p_client_code": "ACME01",
                "p_gate": "bill",
                "p_drive_file_id": "1AbcDefGhijk_123456",
            },
        )
    ]


def test_intake_repository_resolves_email_authorization() -> None:
    gateway = _FakeGateway(
        EmailIntakeAuthorizationDTO(
            request_id="00000000-0000-0000-0000-000000000003",
            authorized=True,
            actor_id="00000000-0000-0000-0000-000000000001",
            client_id="00000000-0000-0000-0000-000000000002",
        ).model_dump(mode="json")
    )
    repo = IntakeRepository(gateway=gateway)  # type: ignore[arg-type]

    authorization = repo.authorize_email_request(
        request_id="00000000-0000-0000-0000-000000000003",
        claim_token="00000000-0000-0000-0000-000000000004",
    )

    assert authorization.authorized is True
    assert authorization.actor_id == "00000000-0000-0000-0000-000000000001"
    assert gateway.client.rpc_calls == [
        (
            "authorize_email_intake",
            {
                "p_request_id": "00000000-0000-0000-0000-000000000003",
                "p_claim_token": "00000000-0000-0000-0000-000000000004",
            },
        )
    ]


def test_intake_service_uses_drive_service_for_app_link_authorization() -> None:
    class _FakeDriveService:
        def resolve_client_file(self, **kwargs: object) -> DriveFileMetadataDTO:
            assert kwargs["drive_link"] == "https://drive.google.com/file/d/file_123/view"
            assert kwargs["client_folder_id"] == "client-folder-123"
            assert kwargs["user_email"] == "staff@example.com"
            return DriveFileMetadataDTO(
                id="file_123",
                name="bill.xlsx",
                mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

    client = _client().model_copy(update={"drive_folder_id": "client-folder-123"})
    service = IntakeService(
        repo=_FakeIntakeRepo(),  # type: ignore[arg-type]
        drive_service=_FakeDriveService(),  # type: ignore[arg-type]
    )

    result = service.resolve_app_drive_file(
        _profile(),
        client=client,
        drive_link="https://drive.google.com/file/d/file_123/view",
    )

    assert result.id == "file_123"
