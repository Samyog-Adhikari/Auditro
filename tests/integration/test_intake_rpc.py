"""Live Supabase checks for M14-T1. Use a dedicated test project, never production."""
from __future__ import annotations

import os
from typing import Any
from uuid import uuid4

import pytest
from postgrest.exceptions import APIError
from supabase import Client, create_client

_REQUIRED_ENV = (
    "AUDITOR_TEST_SUPABASE_URL",
    "AUDITOR_TEST_SUPABASE_ANON_KEY",
    "AUDITOR_TEST_SUPABASE_SERVICE_ROLE_KEY",
    "AUDITOR_TEST_ACCESS_TOKEN",
    "AUDITOR_TEST_CLIENT_ID",
    "AUDITOR_TEST_CLIENT_CODE",
)


def _configured_clients() -> tuple[Client, Client]:
    missing = [name for name in _REQUIRED_ENV if not os.environ.get(name)]
    if missing:
        pytest.skip("Live intake RPC test requires: " + ", ".join(missing))

    url = os.environ["AUDITOR_TEST_SUPABASE_URL"]
    anon_key = os.environ["AUDITOR_TEST_SUPABASE_ANON_KEY"]
    service_key = os.environ["AUDITOR_TEST_SUPABASE_SERVICE_ROLE_KEY"]
    access_token = os.environ["AUDITOR_TEST_ACCESS_TOKEN"]

    staff_client = create_client(url, anon_key)
    staff_client.postgrest.auth(access_token)
    worker_client = create_client(url, service_key)
    return staff_client, worker_client


def _row(response: Any) -> dict[str, Any]:
    data: Any = getattr(response, "data", None)
    row = data[0] if isinstance(data, list) and data else data
    assert isinstance(row, dict)
    return row


def test_intake_is_idempotent_rls_scoped_and_worker_claim_is_atomic() -> None:
    """The user's JWT creates/reads its request; only service role can claim/complete it."""
    staff_client, worker_client = _configured_clients()
    client_id = os.environ["AUDITOR_TEST_CLIENT_ID"]
    client_code = os.environ["AUDITOR_TEST_CLIENT_CODE"].upper()
    request_key = f"app-integration-{uuid4()}"

    params = {
        "p_channel": "app",
        "p_request_key": request_key,
        "p_message_id": None,
        "p_sender_email": None,
        "p_sender_authenticated": False,
        "p_client_id": client_id,
        "p_client_code": client_code,
        "p_gate": "bill",
        "p_drive_file_id": f"auditro-test-{uuid4().hex}",
    }
    first = _row(staff_client.rpc("create_intake_request", params).execute())
    repeated = _row(staff_client.rpc("create_intake_request", params).execute())
    assert repeated["id"] == first["id"]
    assert first["status"] == "queued"

    visible = (
        staff_client.table("intake_requests")
        .select("id,status")
        .eq("id", first["id"])
        .execute()
    )
    assert [row["id"] for row in visible.data] == [first["id"]]

    claim_args = {
        "p_worker_id": "integration-test",
        "p_lease_seconds": 120,
        "p_request_id": first["id"],
    }
    with pytest.raises(APIError):
        staff_client.rpc(
            "claim_intake_request",
            claim_args,
        ).execute()

    claimed = _row(
        worker_client.rpc(
            "claim_intake_request",
            claim_args,
        ).execute()
    )
    assert claimed["id"] == first["id"]
    assert claimed["status"] == "processing"
    assert claimed["attempt_count"] == 1

    completion = {
        "p_request_id": first["id"],
        "p_claim_token": claimed["claim_token"],
        "p_status": "failed",
        "p_safe_error_code": "integration_test",
        "p_reply_text": "The test request was safely rejected.",
        "p_ticket_id": None,
        "p_round_id": None,
        "p_resolved_client_id": None,
        "p_file_metadata": {},
    }
    completed = _row(worker_client.rpc("complete_intake_request", completion).execute())
    retried = _row(worker_client.rpc("complete_intake_request", completion).execute())
    assert completed["status"] == "failed"
    assert completed["safe_error_code"] == "integration_test"
    assert retried["id"] == completed["id"]
    assert retried["status"] == completed["status"]


def test_email_intake_requires_authenticated_known_sender_and_client_access() -> None:
    """An authenticated mailbox sender must match an active profile and client member."""
    staff_client, worker_client = _configured_clients()
    client_id = os.environ["AUDITOR_TEST_CLIENT_ID"]
    client_code = os.environ["AUDITOR_TEST_CLIENT_CODE"].upper()
    current_user = staff_client.auth.get_user(os.environ["AUDITOR_TEST_ACCESS_TOKEN"])
    profile = _row(
        staff_client.table("profiles")
        .select("id,email,google_email")
        .eq("id", str(current_user.user.id))
        .limit(1)
        .execute()
    )
    sender_email = str(profile.get("google_email") or profile["email"]).lower()
    request_id = str(uuid4())
    request_key = f"email-integration-{uuid4()}"

    with pytest.raises(APIError):
        worker_client.rpc(
            "create_intake_request",
            {
                "p_channel": "email",
                "p_request_key": request_key,
                "p_message_id": f"<{request_id}@integration.test>",
                "p_sender_email": sender_email,
                "p_sender_authenticated": False,
                "p_client_id": None,
                "p_client_code": client_code,
                "p_gate": "bill",
                "p_drive_file_id": "integration-file-123",
            },
        ).execute()

    created = _row(
        worker_client.rpc(
            "create_intake_request",
            {
                "p_channel": "email",
                "p_request_key": request_key,
                "p_message_id": f"<{request_id}@integration.test>",
                "p_sender_email": sender_email,
                "p_sender_authenticated": True,
                "p_client_id": None,
                "p_client_code": client_code,
                "p_gate": "bill",
                "p_drive_file_id": "integration-file-123",
            },
        ).execute()
    )
    assert created["channel"] == "email"

    claimed = _row(
        worker_client.rpc(
            "claim_intake_request",
            {
                "p_worker_id": "integration-test",
                "p_lease_seconds": 120,
                "p_request_id": created["id"],
            },
        ).execute()
    )
    authorization = _row(
        worker_client.rpc(
            "authorize_email_intake",
            {"p_request_id": created["id"], "p_claim_token": claimed["claim_token"]},
        ).execute()
    )
    assert authorization["authorized"] is True
    assert authorization["actor_id"] == profile["id"]
    assert authorization["client_id"] == client_id

    pinned = _row(
        worker_client.rpc(
            "pin_intake_file_metadata",
            {
                "p_request_id": created["id"],
                "p_claim_token": claimed["claim_token"],
                "p_file_metadata": {
                    "drive_file_id": "integration-file-123",
                    "revision_id": "revision-1",
                    "md5": "0123456789abcdef0123456789abcdef",
                    "modified_at": "2026-12-22T10:00:00Z",
                    "filename": "test-bill.xlsx",
                    "mime_type": (
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    ),
                    "size_bytes": 4096,
                },
            },
        ).execute()
    )
    assert pinned["file_revision_id"] == "revision-1"
    assert pinned["file_md5"] == "0123456789abcdef0123456789abcdef"

    unknown = _row(
        worker_client.rpc(
            "create_intake_request",
            {
                "p_channel": "email",
                "p_request_key": f"unknown-sender-{uuid4()}",
                "p_message_id": f"<{uuid4()}@integration.test>",
                "p_sender_email": "unknown@not-provisioned.example",
                "p_sender_authenticated": True,
                "p_client_id": None,
                "p_client_code": client_code,
                "p_gate": "bill",
                "p_drive_file_id": "unknown-sender-file-123",
            },
        ).execute()
    )
    unknown_claim = _row(
        worker_client.rpc(
            "claim_intake_request",
            {
                "p_worker_id": "integration-test",
                "p_lease_seconds": 120,
                "p_request_id": unknown["id"],
            },
        ).execute()
    )
    rejected = _row(
        worker_client.rpc(
            "authorize_email_intake",
            {"p_request_id": unknown["id"], "p_claim_token": unknown_claim["claim_token"]},
        ).execute()
    )
    assert rejected["authorized"] is False
    assert rejected["safe_error_code"] == "sender_not_authorized"
    worker_client.rpc(
        "complete_intake_request",
        {
            "p_request_id": unknown["id"],
            "p_claim_token": unknown_claim["claim_token"],
            "p_status": "failed",
            "p_safe_error_code": "sender_not_authorized",
            "p_reply_text": "The sender could not be authorized.",
            "p_ticket_id": None,
            "p_round_id": None,
            "p_resolved_client_id": None,
            "p_file_metadata": {},
        },
    ).execute()
