"""Live Supabase checks for M14 intake/worker. Use a dedicated test project only."""

from __future__ import annotations

import hashlib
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
        staff_client.table("intake_requests").select("id,status").eq("id", first["id"]).execute()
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


def test_worker_submission_is_idempotent_and_corrected_revision_opens_same_ticket() -> None:
    """The worker RPC creates one ticket, replays safely, then adds a corrected round."""
    staff_client, worker_client = _configured_clients()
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
    drive_file_id = f"auditro-worker-test-{uuid4().hex}"

    def _claim_revision(revision_no: int) -> dict[str, Any]:
        request_id = str(uuid4())
        created = _row(
            worker_client.rpc(
                "create_intake_request",
                {
                    "p_channel": "email",
                    "p_request_key": f"worker-result-{request_id}",
                    "p_message_id": f"<{request_id}@integration.test>",
                    "p_sender_email": sender_email,
                    "p_sender_authenticated": True,
                    "p_client_id": None,
                    "p_client_code": client_code,
                    "p_gate": "bill",
                    "p_drive_file_id": drive_file_id,
                },
            ).execute()
        )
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
        authorized = _row(
            worker_client.rpc(
                "authorize_email_intake",
                {"p_request_id": created["id"], "p_claim_token": claimed["claim_token"]},
            ).execute()
        )
        assert authorized["authorized"] is True
        worker_client.rpc(
            "pin_intake_file_metadata",
            {
                "p_request_id": created["id"],
                "p_claim_token": claimed["claim_token"],
                "p_file_metadata": {
                    "drive_file_id": drive_file_id,
                    "revision_id": f"revision-{revision_no}",
                    "md5": f"{revision_no:032x}",
                    "modified_at": f"2026-12-22T10:0{revision_no}:00Z",
                    "filename": "test-bill.xlsx",
                    "mime_type": (
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    ),
                    "size_bytes": 4096,
                },
            },
        ).execute()
        return {"request_id": created["id"], "claim_token": claimed["claim_token"]}

    first_claim = _claim_revision(1)
    first_params = {
        "p_request_id": first_claim["request_id"],
        "p_claim_token": first_claim["claim_token"],
        "p_date_bs": "2083-09-06",
        "p_rule_set_version": "integration-test",
        "p_passed": True,
        "p_needs_verification": False,
        "p_blockers": 0,
        "p_majors": 0,
        "p_minors": 0,
        "p_infos": 0,
        "p_findings": [],
        "p_submission_data": {"integration_test": True},
        "p_source_sha256": hashlib.sha256(b"revision one").hexdigest(),
    }
    first = _row(worker_client.rpc("submit_intake_check_result", first_params).execute())
    replay = _row(worker_client.rpc("submit_intake_check_result", first_params).execute())
    assert first["ticket"]["status"] == "ReadyForApproval"
    assert first["round_no"] == 1
    assert replay["ticket"]["id"] == first["ticket"]["id"]
    assert replay["round_id"] == first["round_id"]
    assert replay["replayed"] is True

    second_claim = _claim_revision(2)
    second = _row(
        worker_client.rpc(
            "submit_intake_check_result",
            {
                "p_request_id": second_claim["request_id"],
                "p_claim_token": second_claim["claim_token"],
                "p_date_bs": "2083-09-06",
                "p_rule_set_version": "integration-test",
                "p_passed": True,
                "p_needs_verification": True,
                "p_blockers": 0,
                "p_majors": 0,
                "p_minors": 0,
                "p_infos": 0,
                "p_findings": [
                    {
                        "rule_id": "INT-TEST-001",
                        "severity": "info",
                        "message": "Low confidence evidence needs verification.",
                        "evidence_confidence": 0.4,
                    }
                ],
                "p_submission_data": {"integration_test": True, "revision": 2},
                "p_source_sha256": hashlib.sha256(b"revision two").hexdigest(),
            },
        ).execute()
    )
    assert second["ticket"]["id"] == first["ticket"]["id"]
    assert second["ticket"]["status"] == "NeedsVerification"
    assert second["ticket"]["current_round"] == 2
    assert second["round_no"] == 2


def test_gmail_reply_outbox_claim_and_completion_are_idempotent() -> None:
    """The mail outbox binds one Gmail thread and records a reply only once."""
    _, worker_client = _configured_clients()
    request_id = str(uuid4())
    gmail_thread_id = f"thread-{uuid4().hex}"
    gmail_message_id = f"message-{uuid4().hex}"
    rfc_message_id = f"<{request_id}@integration.test>"
    created = _row(
        worker_client.rpc(
            "create_intake_request",
            {
                "p_channel": "email",
                "p_request_key": f"gmail-outbox-{request_id}",
                "p_message_id": rfc_message_id,
                "p_sender_email": f"outbox-{request_id}@example.test",
                "p_sender_authenticated": True,
                "p_client_id": None,
                "p_client_code": os.environ["AUDITOR_TEST_CLIENT_CODE"].upper(),
                "p_gate": "bill",
                "p_drive_file_id": f"outbox-file-{uuid4().hex}",
            },
        ).execute()
    )
    claimed_intake = _row(
        worker_client.rpc(
            "claim_intake_request",
            {
                "p_worker_id": "integration-test",
                "p_lease_seconds": 120,
                "p_request_id": created["id"],
            },
        ).execute()
    )
    worker_client.rpc(
        "complete_intake_request",
        {
            "p_request_id": created["id"],
            "p_claim_token": claimed_intake["claim_token"],
            "p_status": "failed",
            "p_safe_error_code": "integration_test",
            "p_reply_text": "The test request was safely rejected.",
            "p_ticket_id": None,
            "p_round_id": None,
            "p_resolved_client_id": None,
            "p_file_metadata": {},
        },
    ).execute()

    bound = _row(
        worker_client.rpc(
            "bind_intake_mail_metadata",
            {
                "p_request_id": created["id"],
                "p_message_id": rfc_message_id,
                "p_gmail_thread_id": gmail_thread_id,
                "p_gmail_message_id": gmail_message_id,
            },
        ).execute()
    )
    assert bound["gmail_thread_id"] == gmail_thread_id
    bound_again = _row(
        worker_client.rpc(
            "bind_intake_mail_metadata",
            {
                "p_request_id": created["id"],
                "p_message_id": rfc_message_id,
                "p_gmail_thread_id": gmail_thread_id,
                "p_gmail_message_id": gmail_message_id,
            },
        ).execute()
    )
    assert bound_again["gmail_thread_id"] == gmail_thread_id
    with pytest.raises(APIError):
        worker_client.rpc(
            "bind_intake_mail_metadata",
            {
                "p_request_id": created["id"],
                "p_message_id": rfc_message_id,
                "p_gmail_thread_id": f"changed-{gmail_thread_id}",
                "p_gmail_message_id": gmail_message_id,
            },
        ).execute()

    reply_claim = _row(
        worker_client.rpc(
            "claim_intake_reply",
            {"p_worker_id": "integration-reply", "p_lease_seconds": 120},
        ).execute()
    )
    assert reply_claim["claimed"] is True
    assert reply_claim["request_id"] == created["id"]
    assert reply_claim["gmail_message_id"] == gmail_message_id
    unavailable = _row(
        worker_client.rpc(
            "claim_intake_reply",
            {"p_worker_id": "integration-reply-2", "p_lease_seconds": 120},
        ).execute()
    )
    assert unavailable["claimed"] is False

    completion_args = {
        "p_request_id": created["id"],
        "p_claim_token": reply_claim["claim_token"],
        "p_reply_message_id": f"reply-{uuid4().hex}",
    }
    completed = _row(worker_client.rpc("complete_intake_reply", completion_args).execute())
    replayed = _row(worker_client.rpc("complete_intake_reply", completion_args).execute())
    assert completed["sent"] is True
    assert completed["replayed"] is False
    assert replayed["replayed"] is True
