"""Tests for approved BS deadline entry and calendar status calculations."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import ComplianceDeadlineDTO, UserProfileDTO
from auditro.services.compliance_service import ComplianceService
from auditro.utils.dates_bs import bs_to_ad


def _deadline(identity: str, due_date: date, status: str = "pending") -> ComplianceDeadlineDTO:
    return ComplianceDeadlineDTO(
        id=identity,
        client_id="client-1",
        client_code="ABC",
        client_name="ABC Trading",
        obligation="VAT",
        period_bs="2083-01",
        due_date_bs="2083-01-15",
        due_date_ad=due_date,
        status=status,  # type: ignore[arg-type]
        created_at=datetime(2026, 1, 1),
    )


class _FakeRepository:
    def __init__(self, deadlines: list[ComplianceDeadlineDTO] | None = None) -> None:
        self.deadlines = deadlines or []
        self.created: dict[str, object] | None = None

    def list_deadlines(self) -> list[ComplianceDeadlineDTO]:
        return self.deadlines

    def create_deadline(self, payload: dict[str, object]) -> ComplianceDeadlineDTO:
        self.created = payload
        return _deadline("created", date.fromisoformat(str(payload["due_date_ad"])))

    def mark_done(self, deadline_id: str, reason: str) -> ComplianceDeadlineDTO:
        return _deadline(deadline_id, date(2026, 1, 10), "done").model_copy(
            update={"completion_reason": reason}
        )


def _actor(role: str = "partner", active: bool = True) -> UserProfileDTO:
    return UserProfileDTO(
        id="actor-1",
        email="staff@firm.example",
        full_name="Staff Member",
        role=role,  # type: ignore[arg-type]
        is_active=active,
    )


def test_calendar_marks_done_due_soon_due_and_overdue() -> None:
    today = date(2026, 1, 10)
    repo = _FakeRepository(
        [
            _deadline("done", date(2025, 12, 1), "done"),
            _deadline("soon", date(2026, 1, 15)),
            _deadline("today", today),
            _deadline("late", date(2026, 1, 9)),
        ]
    )

    result = {
        item.id: item.due_state
        for item in ComplianceService(repo).list_deadlines(today_ad=today)  # type: ignore[arg-type]
    }

    assert result == {
        "done": "done",
        "soon": "due soon",
        "today": "due",
        "late": "overdue",
    }


def test_create_deadline_requires_partner_or_admin_and_valid_source() -> None:
    service = ComplianceService(_FakeRepository())  # type: ignore[arg-type]
    values = {
        "client_id": "client-1",
        "obligation": "VAT",
        "period_bs": "2083-01",
        "due_date_bs": "2083-02-15",
        "source_note": "Circular 12/2082",
    }

    with pytest.raises(AccessDeniedError):
        service.create_deadline(_actor("junior"), **values)
    with pytest.raises(GateError) as exc_info:
        service.create_deadline(_actor(), **{**values, "due_date_bs": "2083-13-40"})
    assert exc_info.value.code == "DEADLINE_DATE_INVALID"


def test_create_deadline_converts_bs_date_and_stores_approval_note() -> None:
    repo = _FakeRepository()
    service = ComplianceService(repo)  # type: ignore[arg-type]
    due_date_bs = "2083-02-15"

    result = service.create_deadline(
        _actor(),
        client_id="client-1",
        obligation="TDS",
        period_bs="2083-01",
        due_date_bs=due_date_bs,
        source_note="Partner circular 12/2082",
    )

    assert result.due_date_ad == bs_to_ad(due_date_bs)
    assert repo.created is not None
    assert repo.created["due_date_ad"] == bs_to_ad(due_date_bs).isoformat()
    assert repo.created["source_note"] == "Partner circular 12/2082"


def test_completion_requires_manager_and_audited_reason() -> None:
    service = ComplianceService(_FakeRepository())  # type: ignore[arg-type]
    with pytest.raises(AccessDeniedError):
        service.mark_done(_actor("junior"), "deadline-1", reason="Completed as requested")
    with pytest.raises(GateError) as exc_info:
        service.mark_done(_actor("manager"), "deadline-1", reason="ok")
    assert exc_info.value.code == "DEADLINE_REASON_REQUIRED"
    result = service.mark_done(
        _actor("manager"), "deadline-1", reason="Checked filed VAT return"
    )
    assert result.completion_reason == "Checked filed VAT return"
