"""Unit tests for DriveService (PKCE, keyring, download/upload) and n8n workflow JSONs."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.services.drive_service import DriveService, generate_pkce_pair

N8N_DIR = Path(__file__).resolve().parents[2] / "n8n"


def test_pkce_pair_and_auth_url() -> None:
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) >= 43
    assert "=" not in challenge

    svc = DriveService(client_id="google-client-123")
    url = svc.build_auth_url(state="st1", code_challenge=challenge)
    assert "code_challenge_method=S256" in url
    assert "drive.readonly" in url

    with pytest.raises(GateError, match="client_id"):
        DriveService(client_id="").build_auth_url(state="s", code_challenge="c")


def test_drive_oauth_download_upload_and_unlink(tmp_path: Path) -> None:
    store: dict[str, str] = {}

    def _set(svc: str, user: str, val: str) -> None:
        store[f"{svc}:{user}"] = val

    def _get(svc: str, user: str) -> str | None:
        return store.get(f"{svc}:{user}")

    def _del(svc: str, user: str) -> None:
        store.pop(f"{svc}:{user}", None)

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "tok-abc", "refresh_token": "ref-1"})
        if request.method == "GET":
            return httpx.Response(200, content=b"PDF-BYTES")
        if request.method == "POST":
            return httpx.Response(200, json={"id": "drive-file-99"})
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)
    client = httpx.Client(transport=transport)
    svc = DriveService(client_id="cid-1")

    with (
        patch("auditro.services.drive_service.keyring.set_password", side_effect=_set),
        patch("auditro.services.drive_service.keyring.get_password", side_effect=_get),
        patch("auditro.services.drive_service.keyring.delete_password", side_effect=_del),
    ):
        assert svc.is_linked("ram@firm.com") is False
        svc.exchange_code(
            user_email="ram@firm.com",
            code="auth-code",
            code_verifier="verifier",
            client=client,
        )
        assert svc.is_linked("ram@firm.com") is True

        dl = svc.download_file(
            user_email="ram@firm.com",
            file_id="f1",
            dest_path=tmp_path / "dl.pdf",
            client=client,
        )
        assert dl.read_bytes() == b"PDF-BYTES"

        uploaded_id = svc.upload_output(
            user_email="ram@firm.com",
            local_path=dl,
            folder_id="folder-1",
            client=client,
        )
        assert uploaded_id == "drive-file-99"

        svc.unlink("ram@firm.com")
        assert svc.is_linked("ram@firm.com") is False
        with pytest.raises(AccessDeniedError):
            svc.download_file(
                user_email="ram@firm.com",
                file_id="f1",
                dest_path=tmp_path / "dl2.pdf",
                client=client,
            )


def test_gate_output_folder_reuses_only_child_folder_of_selected_client() -> None:
    requested: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url.params.get("q") or ""))
        return httpx.Response(
            200,
            json={
                "files": [
                    {
                        "id": "other-client-output",
                        "name": "GateOutput",
                        "mimeType": "application/vnd.google-apps.folder",
                        "parents": ["other-client-folder"],
                    },
                    {
                        "id": "client-output",
                        "name": "GateOutput",
                        "mimeType": "application/vnd.google-apps.folder",
                        "parents": ["client-folder"],
                    },
                ]
            },
        )

    svc = DriveService(client_id="cid-1")
    with (
        patch.object(svc, "_require_access_token", return_value="token"),
        httpx.Client(transport=httpx.MockTransport(_handler)) as http,
    ):
        folder_id = svc.get_or_create_gate_output_folder(
            user_email="staff@firm.example",
            parent_folder_id="client-folder",
            client=http,
        )

    assert folder_id == "client-output"
    assert requested and "'client-folder' in parents" in requested[0]


def test_gate_output_folder_creates_private_child_when_missing() -> None:
    created: list[dict[str, object]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"files": []})
        created.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "new-output-folder"})

    svc = DriveService(client_id="cid-1")
    with (
        patch.object(svc, "_require_access_token", return_value="token"),
        httpx.Client(transport=httpx.MockTransport(_handler)) as http,
    ):
        folder_id = svc.get_or_create_gate_output_folder(
            user_email="staff@firm.example",
            parent_folder_id="client-folder",
            client=http,
        )

    assert folder_id == "new-output-folder"
    assert created == [
        {
            "name": "GateOutput",
            "mimeType": "application/vnd.google-apps.folder",
            "parents": ["client-folder"],
        }
    ]


@pytest.mark.parametrize(
    ("link", "expected_file_id"),
    [
        ("https://drive.google.com/file/d/file_123-ABC/view", "file_123-ABC"),
        ("https://drive.google.com/open?id=file_123-ABC", "file_123-ABC"),
        ("https://docs.google.com/spreadsheets/d/file_123-ABC/edit#gid=0", "file_123-ABC"),
    ],
)
def test_parse_drive_file_links(link: str, expected_file_id: str) -> None:
    assert DriveService.parse_file_id(link) == expected_file_id


@pytest.mark.parametrize(
    "link",
    [
        "http://drive.google.com/file/d/file_123-ABC/view",
        "https://drive.google.com/drive/folders/folder_123",
        "https://drive.google.com.evil.example/file/d/file_123-ABC/view",
        "https://example.com/?url=https://drive.google.com/file/d/file_123-ABC",
        "https://docs.google.com/document/d/invalid%2Fid/edit",
    ],
)
def test_parse_drive_file_links_rejects_untrusted_or_non_file_urls(link: str) -> None:
    with pytest.raises(GateError) as error:
        DriveService.parse_file_id(link)
    assert error.value.code == "DRIVE_LINK_INVALID"


def test_resolve_drive_file_checks_metadata_and_client_parent_chain() -> None:
    responses = {
        "/drive/v3/files/file_123-ABC": {
            "id": "file_123-ABC",
            "name": "bill.xlsx",
            "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "parents": ["folder_child"],
            "driveId": "shared_drive_1",
            "headRevisionId": "revision_3",
            "md5Checksum": "0123456789abcdef0123456789abcdef",
            "modifiedTime": "2026-12-21T10:00:00Z",
            "size": "4096",
            "capabilities": {"canDownload": True},
        },
        "/drive/v3/files/folder_child": {
            "id": "folder_child",
            "name": "Inbox",
            "mimeType": "application/vnd.google-apps.folder",
            "parents": ["client_folder"],
            "driveId": "shared_drive_1",
            "capabilities": {"canDownload": False},
        },
        "/drive/v3/files/client_folder": {
            "id": "client_folder",
            "name": "Acme",
            "mimeType": "application/vnd.google-apps.folder",
            "parents": ["shared_drive_root"],
            "driveId": "shared_drive_1",
            "capabilities": {"canDownload": False},
        },
    }
    requests: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        data = responses.get(request.url.path)
        return httpx.Response(200, json=data) if data else httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(_handler))
    metadata = DriveService().resolve_client_file(
        drive_link="https://drive.google.com/file/d/file_123-ABC/view",
        client_folder_id="client_folder",
        access_token="worker-token",
        client=client,
    )

    assert metadata.id == "file_123-ABC"
    assert metadata.revision_id == "revision_3"
    assert metadata.md5_checksum == "0123456789abcdef0123456789abcdef"
    assert metadata.size_bytes == 4096
    assert len(requests) == 3
    assert requests[0].headers["Authorization"] == "Bearer worker-token"
    client.close()


def test_resolve_drive_file_rejects_wrong_client_and_unsupported_mime() -> None:
    wrong_client = {
        "id": "file_123-ABC",
        "name": "bill.xlsx",
        "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "parents": ["other_folder"],
        "capabilities": {"canDownload": True},
        "size": "100",
    }

    def _wrong_folder(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/file_123-ABC"):
            return httpx.Response(200, json=wrong_client)
        return httpx.Response(
            200,
            json=(
                {
                    "id": "other_folder",
                    "name": "Other client",
                    "mimeType": "application/vnd.google-apps.folder",
                    "parents": [],
                    "driveId": "shared_drive_1",
                    "capabilities": {"canDownload": False},
                }
                if request.url.path.endswith("/other_folder")
                else {
                    "id": "client_folder",
                    "name": "Client",
                    "mimeType": "application/vnd.google-apps.folder",
                    "parents": [],
                    "driveId": "shared_drive_1",
                    "capabilities": {"canDownload": False},
                }
            ),
        )

    wrong_client_http = httpx.Client(transport=httpx.MockTransport(_wrong_folder))
    with pytest.raises(AccessDeniedError) as wrong_error:
        DriveService().resolve_client_file(
            drive_link="https://drive.google.com/file/d/file_123-ABC/view",
            client_folder_id="client_folder",
            access_token="worker-token",
            client=wrong_client_http,
        )
    assert wrong_error.value.code == "DRIVE_WRONG_CLIENT"
    wrong_client_http.close()

    unsupported = dict(wrong_client)
    unsupported["mimeType"] = "application/pdf"
    unsupported["parents"] = ["client_folder"]
    unsupported["driveId"] = "shared_drive_1"

    def _unsupported_file(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/client_folder"):
            return httpx.Response(
                200,
                json={
                    "id": "client_folder",
                    "name": "Client",
                    "mimeType": "application/vnd.google-apps.folder",
                    "parents": [],
                    "driveId": "shared_drive_1",
                    "capabilities": {"canDownload": False},
                },
            )
        return httpx.Response(200, json=unsupported)

    unsupported_http = httpx.Client(transport=httpx.MockTransport(_unsupported_file))
    with pytest.raises(GateError) as unsupported_error:
        DriveService().resolve_client_file(
            drive_link="https://drive.google.com/file/d/file_123-ABC/view",
            client_folder_id="client_folder",
            access_token="worker-token",
            client=unsupported_http,
        )
    assert unsupported_error.value.code == "DRIVE_UNSUPPORTED_FILE"
    unsupported_http.close()


def test_download_file_uses_pinned_drive_revision(tmp_path: Path) -> None:
    calls: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=b"XLSX-BYTES")

    client = httpx.Client(transport=httpx.MockTransport(_handler))
    path = DriveService().download_file(
        access_token="worker-token",
        file_id="file_123-ABC",
        revision_id="revision_3",
        dest_path=tmp_path / "bill.xlsx",
        client=client,
    )
    assert path.read_bytes() == b"XLSX-BYTES"
    assert calls[0].url.path.endswith("/files/file_123-ABC/revisions/revision_3")
    client.close()


def test_resolve_and_download_supported_pdf_with_pinned_checksum(tmp_path: Path) -> None:
    payload = b"%PDF-1.7\nDrive file content"
    checksum = hashlib.md5(payload, usedforsecurity=False).hexdigest()
    responses = {
        "/drive/v3/files/pdf-file": {
            "id": "pdf-file",
            "name": "invoice.pdf",
            "mimeType": "application/pdf",
            "parents": ["client-folder"],
            "driveId": "shared-drive",
            "headRevisionId": "revision-8",
            "md5Checksum": checksum,
            "size": str(len(payload)),
            "capabilities": {"canDownload": True},
        },
        "/drive/v3/files/client-folder": {
            "id": "client-folder",
            "name": "ABC",
            "mimeType": "application/vnd.google-apps.folder",
            "parents": [],
            "driveId": "shared-drive",
            "capabilities": {"canDownload": False},
        },
    }
    requests: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/revisions/revision-8"):
            return httpx.Response(200, content=payload)
        data = responses.get(request.url.path)
        return httpx.Response(200, json=data) if data else httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(_handler))
    drive = DriveService()
    metadata = drive.resolve_client_file(
        drive_link="https://drive.google.com/file/d/pdf-file/view",
        client_folder_id="client-folder",
        access_token="worker-token",
        client=http,
    )
    local_path = drive.download_resolved_file(
        metadata,
        dest_path=tmp_path / "invoice.pdf",
        access_token="worker-token",
        client=http,
    )

    assert metadata.revision_id == "revision-8"
    assert local_path.read_bytes() == payload
    assert requests[-1].url.path.endswith("/revisions/revision-8")
    http.close()


def test_download_resolved_file_removes_checksum_mismatch(tmp_path: Path) -> None:
    metadata = DriveService._parse_metadata(
        {
            "id": "pdf-file",
            "name": "invoice.pdf",
            "mimeType": "application/pdf",
            "headRevisionId": "revision-8",
            "md5Checksum": "0" * 32,
            "size": "10",
            "capabilities": {"canDownload": True},
        }
    )
    http = httpx.Client(
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, content=b"different"))
    )
    target = tmp_path / "invoice.pdf"

    with pytest.raises(GateError) as error:
        DriveService().download_resolved_file(
            metadata,
            dest_path=target,
            access_token="worker-token",
            client=http,
        )

    assert error.value.code == "DRIVE_REVISION_MISMATCH"
    assert not target.exists()
    http.close()


def test_n8n_workflows_valid_json_structure() -> None:
    expected = {
        "mail_intake.json",
        "drive_intake.json",
        "daily_task_generator.json",
        "sla_reminders.json",
        "threaded_reply.json",
    }
    actual = {p.name for p in N8N_DIR.glob("*.json")}
    assert expected == actual
    for path in N8N_DIR.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(data.get("name"), str)
        assert isinstance(data.get("nodes"), list) and len(data["nodes"]) >= 2
        assert isinstance(data.get("connections"), dict)
