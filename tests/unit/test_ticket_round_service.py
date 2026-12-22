"""Tests for ticket OCR correction resubmission and round finding diffs."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from auditro.core.exceptions import GateError
from auditro.data.dtos import (
    CheckFileResultDTO,
    ClientDTO,
    FindingDTO,
    TicketDetailDTO,
    TicketSourceContentDTO,
    TicketSourceDocumentDTO,
    TicketSummaryDTO,
    UserProfileDTO,
)
from auditro.data.repositories.ticket_repo import TicketRepository
from auditro.services.ticket_service import TicketService

RULES_DIR = Path(__file__).resolve().parents[2] / "rules"


def test_ocr_correction_is_rechecked_as_next_round_with_diff() -> None:
    actor = UserProfileDTO(
        id="staff-1", email="staff@example.test", full_name="Staff", role="junior"
    )
    ticket = TicketSummaryDTO(
        id="ticket-1",
        ticket_no="QG-2083-0001",
        client_id="client-1",
        client_code="ABC",
        status="NeedsVerification",
        current_round=1,
        submitted_by=actor.id,
    )
    document = TicketSourceDocumentDTO(
        id="document-1",
        round_id="round-1",
        filename="bill.png",
        mime="image/png",
        size_bytes=100,
        sha256="a" * 64,
        storage_path="client-1/staff-1/source.png",
    )
    repo = MagicMock(spec=TicketRepository)
    repo.get_ticket_detail.return_value = TicketDetailDTO(
        ticket=ticket,
        findings=[
            FindingDTO(
                rule_id="BILL-001",
                severity="major",
                message="Prior issue fixed by verified field.",
            )
        ],
    )
    repo.get_ticket_source_content.return_value = TicketSourceContentDTO(
        document=document,
        source_bytes=b"source contents",
    )
    repo.create_ticket_with_evidence.return_value = ticket.model_copy(
        update={"current_round": 2, "status": "ReadyForApproval"}
    )
    service = TicketService(repo, rules_dir=RULES_DIR)
    checked = CheckFileResultDTO(
        file_path="unused-by-mock.png",
        file_sha256="b" * 64,
        gate="bill",
        client_code="ABC",
        rule_set_version="1.0.0",
        passed=True,
        blockers=0,
        majors=0,
        minors=0,
        infos=0,
        findings=[
            FindingDTO(rule_id="BILL-002", severity="minor", message="New note.")
        ],
        submission_data={"header": {}, "field_meta": {}},
    )
    service.check_local_file = MagicMock(return_value=checked)  # type: ignore[method-assign]
    client = ClientDTO(
        id="client-1", code="ABC", legal_name="ABC Client", pan="123456789"
    )

    result = service.verify_ticket_fields(
        actor,
        ticket,
        client=client,
        services=[],
        corrections={"header.invoice_no": ("INV-I", "INV-1")},
    )

    assert result.current_round == 2
    service.check_local_file.assert_called_once()
    call_kwargs = repo.create_ticket_with_evidence.call_args.kwargs
    assert call_kwargs["ticket_id"] == ticket.id
    assert [finding["status_vs_previous"] for finding in call_kwargs["findings"]] == [
        "new",
        "resolved",
    ]


def test_final_ticket_cannot_accept_another_round() -> None:
    actor = UserProfileDTO(
        id="staff-1", email="staff@example.test", full_name="Staff", role="junior"
    )
    ticket = TicketSummaryDTO(
        id="ticket-1",
        ticket_no="QG-2083-0001",
        client_id="client-1",
        status="Approved",
        submitted_by=actor.id,
    )
    repo = MagicMock(spec=TicketRepository)
    repo.get_ticket_detail.return_value = TicketDetailDTO(ticket=ticket)
    service = TicketService(repo, rules_dir=RULES_DIR)
    checked = CheckFileResultDTO(
        file_path="bill.xlsx",
        file_sha256="a" * 64,
        gate="bill",
        client_code="ABC",
        rule_set_version="1.0.0",
        passed=True,
        blockers=0,
        majors=0,
        minors=0,
        infos=0,
    )
    client = ClientDTO(id="client-1", code="ABC", legal_name="ABC", pan="123456789")

    with pytest.raises(GateError, match="Finalized"):
        service.resubmit_ticket_check(
            actor,
            ticket.id,
            client_id=client.id,
            result=checked,
        )
