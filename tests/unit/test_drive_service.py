"""Unit tests for DriveService (PKCE, keyring, download/upload) and n8n workflow JSONs."""
from __future__ import annotations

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
