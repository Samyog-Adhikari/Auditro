"""Validation and reminder draft tests for pending client documents."""

from __future__ import annotations

from datetime import date

import pytest

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import DocumentRequestDTO, UserProfileDTO
from auditro.services.document_request_service import DocumentRequestService
from auditro.utils.dates_bs import bs_to_ad


class _FakeRepository:
    def __init__(self) -> None:
        self.payload: dict[str, object] | None = None
        self.transitioned: tuple[str, str, str] | None = None

    def list_requests(self) -> list[DocumentRequestDTO]:
        return []

    def create_request(self, payload: dict[str, object]) -> DocumentRequestDTO:
        self.payload = payload
        return DocumentRequestDTO(
            id="request-1",
            client_id=str(payload["client_id"]),
            document_kind=str(payload["document_kind"]),
            period_bs=str(payload.get("period_bs") or ""),
            due_date_bs=str(payload.get("due_date_bs") or "") or None,
            due_date_ad=(
                date.fromisoformat(str(payload["due_date_ad"]))
                if payload.get("due_date_ad")
                else None
            ),
            reminder_draft=str(payload["reminder_draft"]),
        )

    def transition(self, request_id: str, status: str, reason: str) -> DocumentRequestDTO:
        self.transitioned = (request_id, status, reason)
        return DocumentRequestDTO(
            id=request_id,
            client_id="client-1",
            document_kind="Bank statement",
            status=status,  # type: ignore[arg-type]
        )


def _actor(*, active: bool = True) -> UserProfileDTO:
    return UserProfileDTO(
        id="staff-1",
        email="staff@firm.example",
        full_name="Staff Member",
        role="junior",
        is_active=active,
    )


def test_create_request_builds_bs_dated_reminder_without_sending() -> None:
    repo = _FakeRepository()
    service = DocumentRequestService(repo)  # type: ignore[arg-type]
    result = service.create_request(
        _actor(),
        client_id="client-1",
        client_name="ABC Trading",
        client_code="ABC",
        document_kind="  Bank   statement ",
        period_bs="2083-01",
        due_date_bs="2083-02-15",
    )

    assert result.document_kind == "Bank statement"
    assert result.due_date_ad == bs_to_ad("2083-02-15")
    assert "ABC Trading" in result.reminder_draft
    assert "Bank statement for period 2083-01 BS by 2083-02-15 BS" in result.reminder_draft
    assert repo.payload is not None
    assert repo.payload["owner_id"] == "staff-1"


def test_invalid_date_and_inactive_staff_are_rejected() -> None:
    service = DocumentRequestService(_FakeRepository())  # type: ignore[arg-type]
    values = {
        "client_id": "client-1",
        "client_name": "ABC Trading",
        "client_code": "ABC",
        "document_kind": "Bank statement",
        "due_date_bs": "2083-02-32",
    }
    with pytest.raises(GateError) as exc_info:
        service.create_request(_actor(), **values)
    assert exc_info.value.code == "DOC_REQUEST_DATE_INVALID"
    with pytest.raises(AccessDeniedError):
        service.create_request(_actor(active=False), **{**values, "due_date_bs": ""})


def test_waive_requires_reason_and_transition_stays_explicit() -> None:
    repo = _FakeRepository()
    service = DocumentRequestService(repo)  # type: ignore[arg-type]
    with pytest.raises(GateError) as exc_info:
        service.transition(_actor(), "request-1", "waived")
    assert exc_info.value.code == "DOC_REQUEST_REASON_REQUIRED"

    result = service.transition(
        _actor(), "request-1", "waived", reason="Client confirmed this is not applicable"
    )
    assert result.status == "waived"
    assert repo.transitioned == (
        "request-1",
        "waived",
        "Client confirmed this is not applicable",
    )
