"""Live Supabase checks for RLS-scoped, append-only Daily Task comments."""

from __future__ import annotations

import os
from datetime import date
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


def _configured_clients() -> tuple[Client, Client, Client]:
    missing = [name for name in _REQUIRED_ENV if not os.environ.get(name)]
    if missing:
        pytest.skip("Task comment RPC test requires: " + ", ".join(missing))

    url = os.environ["AUDITOR_TEST_SUPABASE_URL"]
    anon_key = os.environ["AUDITOR_TEST_SUPABASE_ANON_KEY"]
    service_key = os.environ["AUDITOR_TEST_SUPABASE_SERVICE_ROLE_KEY"]
    access_token = os.environ["AUDITOR_TEST_ACCESS_TOKEN"]

    staff = create_client(url, anon_key)
    staff.postgrest.auth(access_token)
    worker = create_client(url, service_key)
    anonymous = create_client(url, anon_key)
    return staff, worker, anonymous


def _row(response: Any) -> dict[str, Any]:
    data: Any = getattr(response, "data", None)
    row = data[0] if isinstance(data, list) and data else data
    assert isinstance(row, dict)
    return row


def test_task_comment_rpc_scopes_reads_and_disallows_edits() -> None:
    """The assigned staff member can append/read; anonymous and direct edits fail."""
    staff, worker, anonymous = _configured_clients()
    access_token = os.environ["AUDITOR_TEST_ACCESS_TOKEN"]
    current_user = staff.auth.get_user(access_token)
    actor_id = str(current_user.user.id)
    task_code = f"M14-T11-{uuid4().hex[:16]}"
    task = _row(
        worker.table("daily_tasks")
        .insert(
            {
                "task_code": task_code,
                "task_date_ad": date.today().isoformat(),
                "task_date_bs": "2083-09-07",
                "title": "M14 task comment integration fixture",
                "assigned_to": actor_id,
                "assigned_by": actor_id,
                "assignment_source": "admin",
                "created_by": actor_id,
            }
        )
        .execute()
    )

    comment = _row(
        staff.rpc(
            "add_task_comment",
            {
                "p_daily_task_id": task["id"],
                "p_body": "  Integration test comment.  ",
            },
        ).execute()
    )
    assert comment["daily_task_id"] == task["id"]
    assert comment["author_id"] == actor_id
    assert comment["body"] == "Integration test comment."

    visible = (
        staff.table("task_comments")
        .select("id,daily_task_id,author_id,body")
        .eq("daily_task_id", task["id"])
        .execute()
    )
    assert [row["id"] for row in visible.data] == [comment["id"]]

    with pytest.raises(APIError):
        anonymous.rpc(
            "add_task_comment",
            {"p_daily_task_id": task["id"], "p_body": "Anonymous comment"},
        ).execute()
    with pytest.raises(APIError):
        staff.table("task_comments").update({"body": "Edited comment"}).eq(
            "id", comment["id"]
        ).execute()
    with pytest.raises(APIError):
        staff.table("task_comments").delete().eq("id", comment["id"]).execute()

    worker.table("daily_tasks").delete().eq("id", task["id"]).execute()
