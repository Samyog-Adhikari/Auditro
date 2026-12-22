"""Unit tests for the automation-PC Google token source and Gate Worker orchestration."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from auditro.core.exceptions import GateError
from auditro.data.dtos import (
    CheckFileResultDTO,
    ClaimedIntakeRequestDTO,
    ClientDTO,
    DriveFileMetadataDTO,
    EmailIntakeAuthorizationDTO,
    FindingDTO,
    IntakeRequestDTO,
    IntakeTicketResultDTO,
    TicketSummaryDTO,
    UserProfileDTO,
)
from auditro.rules.models import HistoryContext
from auditro.worker.config import GateWorkerSettings
from auditro.worker.gate_worker import GateWorker
from auditro.worker.google_auth import (
    DRIVE_READ_SCOPE,
    GOOGLE_TOKEN_URL,
    GoogleServiceAccountTokenProvider,
)


class _TokenProvider:
    def get_access_token(self) -> str:
        return "worker-access-token"

    def close(self) -> None:
        return None


class _DriveService:
    def __init__(self, *, md5: str) -> None:
        self.md5 = md5
        self.downloaded_path: Path | None = None

    def resolve_client_file(self, **_kwargs: object) -> DriveFileMetadataDTO:
        return DriveFileMetadataDTO(
            id="drive-file-123",
            name="bill.xlsx",
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            parents=["inbox-folder"],
            drive_id="shared-drive-123",
            revision_id="drive-revision-1",
            md5_checksum=self.md5,
            modified_time=datetime(2026, 12, 22, 9, 0, tzinfo=UTC),
            size_bytes=4,
            can_download=True,
        )

    def download_file(self, *, dest_path: Path, **_kwargs: object) -> Path:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(b"bill")
        self.downloaded_path = dest_path
        return dest_path


class _PdfDriveService(_DriveService):
    def resolve_client_file(self, **_kwargs: object) -> DriveFileMetadataDTO:
        return DriveFileMetadataDTO(
            id="drive-file-123",
            name="invoice.pdf",
            mime_type="application/pdf",
            parents=["inbox-folder"],
            drive_id="shared-drive-123",
            revision_id="drive-revision-1",
            md5_checksum=self.md5,
            modified_time=datetime(2026, 12, 22, 9, 0, tzinfo=UTC),
            size_bytes=4,
            can_download=True,
        )


class _Repository:
    def __init__(self, request: ClaimedIntakeRequestDTO, *, authorized: bool = True) -> None:
        self.request = request
        self.authorized = authorized
        self.failure: tuple[str, str] | None = None
        self.retry: tuple[str, int] | None = None
        self.pinned: dict[str, object] | None = None
        self.authorize_calls = 0

    def claim_next(self, **_kwargs: object) -> ClaimedIntakeRequestDTO:
        return self.request

    def authorize_claim(self, _request: ClaimedIntakeRequestDTO) -> EmailIntakeAuthorizationDTO:
        self.authorize_calls += 1
        return EmailIntakeAuthorizationDTO(
            request_id=self.request.id,
            authorized=self.authorized,
            actor_id="00000000-0000-0000-0000-000000000001" if self.authorized else None,
            client_id="00000000-0000-0000-0000-000000000002" if self.authorized else None,
            safe_error_code=None if self.authorized else "sender_not_authorized",
        )

    def get_actor(self, _actor_id: str) -> UserProfileDTO:
        return UserProfileDTO(
            id="00000000-0000-0000-0000-000000000001",
            email="staff@example.com",
            full_name="Test Staff",
            role="junior",
        )

    def get_client(self, _client_id: str) -> ClientDTO:
        return ClientDTO(
            id="00000000-0000-0000-0000-000000000002",
            code="ACME01",
            legal_name="Acme Limited",
            pan="123456789",
            drive_folder_id="client-folder-123",
        )

    def list_client_services(self, _client_id: str) -> list[object]:
        return []

    def load_history_context(self, **_kwargs: object) -> HistoryContext:
        return HistoryContext(used_invoice_numbers=["INV-1"])

    def pin_file_metadata(self, **kwargs: object) -> IntakeRequestDTO:
        self.pinned = kwargs["metadata"]  # type: ignore[assignment]
        return IntakeRequestDTO(
            id=self.request.id,
            channel=self.request.channel,
            request_key=self.request.request_key,
            client_id=self.request.client_id,
            client_code=self.request.client_code,
            gate=self.request.gate,
            drive_file_id=self.request.drive_file_id,
            file_revision_id="drive-revision-1",
            file_md5=self.request.file_md5,
            file_name="bill.xlsx",
            file_mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            file_size_bytes=4,
            status="processing",
        )

    def complete_failure(
        self,
        _request: ClaimedIntakeRequestDTO,
        *,
        safe_error_code: str,
        reply_text: str,
    ) -> None:
        self.failure = (safe_error_code, reply_text)

    def release_for_retry(
        self,
        _request: ClaimedIntakeRequestDTO,
        *,
        retry_after_seconds: int,
        safe_error_code: str,
    ) -> None:
        self.retry = (safe_error_code, retry_after_seconds)


class _TicketService:
    def __init__(self) -> None:
        self.checked_path: Path | None = None
        self.submitted: tuple[str, bool] | None = None

    def check_local_file(self, file_path: Path, **kwargs: object) -> CheckFileResultDTO:
        self.checked_path = file_path
        assert kwargs["gate"] == "bill"
        assert isinstance(kwargs["history"], HistoryContext)
        assert kwargs["history"].used_invoice_numbers == ["INV-1"]
        return CheckFileResultDTO(
            file_path=str(file_path),
            file_sha256=hashlib.sha256(b"bill").hexdigest(),
            gate="bill",
            client_code="ACME01",
            rule_set_version="1.0.0",
            passed=False,
            blockers=1,
            majors=0,
            minors=0,
            infos=0,
            findings=[
                FindingDTO(
                    rule_id="OCR-LOW-CONFIDENCE",
                    severity="blocker",
                    message="Field needs verification.",
                    evidence_confidence=0.4,
                )
            ],
        )

    def submit_intake_check(
        self,
        _actor: UserProfileDTO,
        *,
        request_id: str,
        claim_token: str,
        result: CheckFileResultDTO,
        needs_verification: bool,
        source_path: Path,
        client_id: str,
        drive_metadata: DriveFileMetadataDTO,
    ) -> IntakeTicketResultDTO:
        assert request_id == "00000000-0000-0000-0000-000000000003"
        assert claim_token == "00000000-0000-0000-0000-000000000004"
        assert result.gate == "bill"
        assert source_path.is_file()
        assert client_id == "00000000-0000-0000-0000-000000000002"
        assert drive_metadata.id == "drive-file-123"
        self.submitted = (claim_token, needs_verification)
        ticket = TicketSummaryDTO(
            id="00000000-0000-0000-0000-000000000005",
            ticket_no="QG-2083-0001",
            client_id="00000000-0000-0000-0000-000000000002",
            client_code="ACME01",
            gate="bill",
            status="NeedsVerification",
            current_round=1,
        )
        return IntakeTicketResultDTO(
            ticket=ticket,
            round_id="00000000-0000-0000-0000-000000000006",
            round_no=1,
            needs_verification=needs_verification,
            reply_text="Needs verification.",
        )


def _request() -> ClaimedIntakeRequestDTO:
    return ClaimedIntakeRequestDTO(
        id="00000000-0000-0000-0000-000000000003",
        channel="email",
        request_key="email-test-0001",
        message_id="<mail-1@example.com>",
        actor_id=None,
        sender_email="staff@example.com",
        client_id=None,
        client_code="ACME01",
        gate="bill",
        drive_file_id="drive-file-123",
        status="processing",
        attempt_count=1,
        claim_token="00000000-0000-0000-0000-000000000004",
        lease_until=datetime.now(UTC) + timedelta(minutes=5),
    )


def _settings(tmp_path: Path, credential_path: Path) -> GateWorkerSettings:
    return GateWorkerSettings(
        supabase_url="https://test-project.supabase.co",
        supabase_secret_key="test-only-secret",
        google_service_account_file=credential_path,
        rules_dir=Path(__file__).resolve().parents[2] / "rules",
        temp_dir=tmp_path / "worker-temp",
    )


def test_worker_settings_load_service_key_from_windows_credential_store(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The worker can avoid placing its Supabase key in process environment values."""
    from auditro.worker import config

    monkeypatch.delenv("AUDITOR_WORKER_SUPABASE_SECRET_KEY", raising=False)
    monkeypatch.delenv("AUDITOR_WORKER_SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.setattr(config.keyring, "get_password", lambda service, account: "stored-key")
    credential_path = tmp_path / "service-account.json"
    credential_path.write_text("{}", encoding="utf-8")

    settings = GateWorkerSettings(
        supabase_url="https://test-project.supabase.co",
        google_service_account_file=credential_path,
    )

    assert settings.supabase_secret_key.get_secret_value() == "stored-key"


def test_gate_worker_downloads_pinned_file_checks_and_hands_off_verification(
    tmp_path: Path,
) -> None:
    credential_path = tmp_path / "service-account.json"
    credential_path.write_text("{}", encoding="utf-8")
    request = _request()
    repository = _Repository(request)
    content_md5 = hashlib.md5(b"bill", usedforsecurity=False).hexdigest()
    drive = _DriveService(md5=content_md5)
    ticket_service = _TicketService()
    worker = GateWorker(
        settings=_settings(tmp_path, credential_path),
        repository=repository,  # type: ignore[arg-type]
        drive_service=drive,  # type: ignore[arg-type]
        token_provider=_TokenProvider(),  # type: ignore[arg-type]
        ticket_service=ticket_service,  # type: ignore[arg-type]
    )

    assert worker.run_once() is True
    assert repository.authorize_calls == 1
    assert repository.pinned is not None
    assert ticket_service.submitted == (request.claim_token, True)
    assert drive.downloaded_path is not None
    assert drive.downloaded_path.is_file() is False
    assert repository.failure is None
    assert repository.retry is None


def test_gate_worker_preserves_pdf_suffix_for_shared_ticket_service(tmp_path: Path) -> None:
    credential_path = tmp_path / "service-account.json"
    credential_path.write_text("{}", encoding="utf-8")
    repository = _Repository(_request())
    drive = _PdfDriveService(md5=hashlib.md5(b"bill", usedforsecurity=False).hexdigest())
    ticket_service = _TicketService()
    worker = GateWorker(
        settings=_settings(tmp_path, credential_path),
        repository=repository,  # type: ignore[arg-type]
        drive_service=drive,  # type: ignore[arg-type]
        token_provider=_TokenProvider(),  # type: ignore[arg-type]
        ticket_service=ticket_service,  # type: ignore[arg-type]
    )

    assert worker.run_once() is True
    assert ticket_service.checked_path is not None
    assert ticket_service.checked_path.suffix == ".pdf"


def test_gate_worker_rejects_unknown_sender_without_downloading(tmp_path: Path) -> None:
    credential_path = tmp_path / "service-account.json"
    credential_path.write_text("{}", encoding="utf-8")
    repository = _Repository(_request(), authorized=False)
    drive = _DriveService(md5=hashlib.md5(b"bill", usedforsecurity=False).hexdigest())
    worker = GateWorker(
        settings=_settings(tmp_path, credential_path),
        repository=repository,  # type: ignore[arg-type]
        drive_service=drive,  # type: ignore[arg-type]
        token_provider=_TokenProvider(),  # type: ignore[arg-type]
        ticket_service=_TicketService(),  # type: ignore[arg-type]
    )

    assert worker.run_once() is True
    assert repository.failure is not None
    assert repository.failure[0] == "sender_not_authorized"
    assert drive.downloaded_path is None


def test_gate_worker_releases_transient_google_network_failure_for_retry(
    tmp_path: Path,
) -> None:
    credential_path = tmp_path / "service-account.json"
    credential_path.write_text("{}", encoding="utf-8")
    repository = _Repository(_request())

    class _FailingTokenProvider:
        def get_access_token(self) -> str:
            raise httpx.ConnectError("network unavailable")

        def close(self) -> None:
            return None

    worker = GateWorker(
        settings=_settings(tmp_path, credential_path),
        repository=repository,  # type: ignore[arg-type]
        drive_service=_DriveService(md5="0" * 32),  # type: ignore[arg-type]
        token_provider=_FailingTokenProvider(),  # type: ignore[arg-type]
        ticket_service=_TicketService(),  # type: ignore[arg-type]
    )

    assert worker.run_once() is True
    assert repository.retry == ("drive_network_error", 15)
    assert repository.failure is None


def test_gate_worker_keeps_polling_after_claim_service_failure(tmp_path: Path) -> None:
    """A temporary claim outage does not escape and stop the supervised poll loop."""
    credential_path = tmp_path / "service-account.json"
    credential_path.write_text("{}", encoding="utf-8")

    class _UnavailableRepository:
        def claim_next(self, **_kwargs: object) -> None:
            raise GateError("Database unavailable.", code="INTAKE_CLAIM_FAILED")

    worker = GateWorker(
        settings=_settings(tmp_path, credential_path),
        repository=_UnavailableRepository(),  # type: ignore[arg-type]
        drive_service=_DriveService(md5="0" * 32),  # type: ignore[arg-type]
        token_provider=_TokenProvider(),  # type: ignore[arg-type]
        ticket_service=_TicketService(),  # type: ignore[arg-type]
    )

    assert worker.run_once() is False


def test_gate_worker_retries_when_saving_a_permanent_failure_is_unavailable(
    tmp_path: Path,
) -> None:
    """A failed safe-reply write releases its lease instead of losing the request."""
    credential_path = tmp_path / "service-account.json"
    credential_path.write_text("{}", encoding="utf-8")

    class _UnavailableFailureRepository(_Repository):
        def complete_failure(
            self,
            _request: ClaimedIntakeRequestDTO,
            *,
            safe_error_code: str,
            reply_text: str,
        ) -> None:
            del safe_error_code, reply_text
            raise GateError("Failure write unavailable.", code="INTAKE_COMPLETE_FAILED")

    repository = _UnavailableFailureRepository(_request(), authorized=False)
    worker = GateWorker(
        settings=_settings(tmp_path, credential_path),
        repository=repository,  # type: ignore[arg-type]
        drive_service=_DriveService(md5="0" * 32),  # type: ignore[arg-type]
        token_provider=_TokenProvider(),  # type: ignore[arg-type]
        ticket_service=_TicketService(),  # type: ignore[arg-type]
    )

    assert worker.run_once() is True
    assert repository.retry == ("intake_complete_failed", 15)


def test_google_service_account_token_provider_signs_and_caches_tokens(
    tmp_path: Path,
) -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem_key = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    credentials_path = tmp_path / "service-account.json"
    credentials_path.write_text(
        json.dumps(
            {
                "type": "service_account",
                "client_email": "auditro-worker@example.iam.gserviceaccount.com",
                "private_key": pem_key,
                "token_uri": GOOGLE_TOKEN_URL,
            }
        ),
        encoding="utf-8",
    )
    now = int(time.time())
    calls: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        form = parse_qs(request.content.decode("ascii"))
        assertion = form["assertion"][0]
        claims = jwt.decode(
            assertion,
            private_key.public_key(),
            algorithms=["RS256"],
            audience=GOOGLE_TOKEN_URL,
        )
        assert claims["scope"] == DRIVE_READ_SCOPE
        return httpx.Response(200, json={"access_token": "drive-token", "expires_in": 3600})

    http = httpx.Client(transport=httpx.MockTransport(_handler))
    provider = GoogleServiceAccountTokenProvider(credentials_path, client=http, clock=lambda: now)

    assert provider.get_access_token() == "drive-token"
    assert provider.get_access_token() == "drive-token"
    assert len(calls) == 1
    assert calls[0].url == GOOGLE_TOKEN_URL
    provider.close()
    http.close()
