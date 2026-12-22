"""Structural regression checks for the exported M14 n8n workflows."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parents[2]


def _workflow(filename: str) -> dict[str, Any]:
    return json.loads((ROOT / "n8n" / filename).read_text(encoding="utf-8"))


def _named_nodes(workflow: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {node["name"]: node for node in workflow["nodes"]}


def test_mail_intake_uses_authenticated_idempotent_service_rpcs() -> None:
    workflow = _workflow("mail_intake.json")
    nodes = _named_nodes(workflow)
    assert workflow["active"] is False
    assert "Parse and Validate" in nodes
    assert "Authenticated Company Sender?" in nodes
    assert "Create Idempotent Intake" in nodes
    assert "Bind Gmail Thread Metadata" in nodes
    assert "Reply with Safe Correction" in nodes
    assert "Find Correction Marker" in nodes
    assert nodes["Reply with Safe Correction"]["parameters"]["resource"] == "thread"
    assert nodes["Create Idempotent Intake"]["parameters"]["url"].endswith(
        "/rpc/create_intake_request"
    )
    assert nodes["Bind Gmail Thread Metadata"]["parameters"]["url"].endswith(
        "/rpc/bind_intake_mail_metadata"
    )
    code = nodes["Parse and Validate"]["parameters"]["jsCode"]
    assert "Authentication-Results" in code
    assert "AUDITOR_COMPANY_EMAIL_DOMAIN" in code
    assert "rfc_message_id" in code
    assert "drive.google.com" in code
    assert "#(bill)" in code
    assert "correction_already_sent" in nodes["Find Correction Marker"]["parameters"][
        "jsCode"
    ]
    assert workflow["settings"]["saveDataSuccessExecution"] == "none"


def test_threaded_reply_uses_leased_outbox_and_gmail_thread_reply() -> None:
    workflow = _workflow("threaded_reply.json")
    nodes = _named_nodes(workflow)
    assert workflow["active"] is False
    claim = nodes["Claim One Reply"]["parameters"]
    assert claim["url"].endswith("/rpc/claim_intake_reply")
    complete_nodes = [node for node in workflow["nodes"] if node["name"].startswith("Record ")]
    assert len(complete_nodes) == 2
    assert all(
        node["parameters"]["url"].endswith("/rpc/complete_intake_reply")
        for node in complete_nodes
    )
    reply = nodes["Reply in Original Gmail Thread"]
    assert reply["parameters"]["resource"] == "thread"
    assert reply["parameters"]["operation"] == "reply"
    assert "Auditro request reference:" in nodes["Find Existing Delivery Marker"]["parameters"][
        "jsCode"
    ]
    assert workflow["settings"]["saveDataSuccessExecution"] == "none"


def test_drive_gate_workflows_have_no_shell_or_embedded_secret() -> None:
    for filename in ("mail_intake.json", "threaded_reply.json"):
        workflow = _workflow(filename)
        serialized = json.dumps(workflow).lower()
        assert "executecommand" not in serialized
        assert "service_role_key" not in serialized
        assert "eyjhbGci" not in serialized
