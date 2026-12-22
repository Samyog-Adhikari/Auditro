"""Admin leave handover validation before atomic repository RPC execution."""
from __future__ import annotations

from datetime import date

import pytest

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import DailyTaskDTO, UserProfileDTO
from auditro.services.task_service import TaskService


def _actor(role: str = "admin", active: bool = True) -> UserProfileDTO:
    return UserProfileDTO(
        id="admin-1",
        email="admin@firm.example",
        full_name="Admin",
        role=role,  # type: ignore[arg-type]
        is_active=active,
    )


def _task(identity: str) -> DailyTaskDTO:
    return DailyTaskDTO(
        id=identity,
        task_code=f"DT-{identity}",
        task_date_ad=date(2026, 1, 10),
        task_date_bs="2082-09-26",
        title="Close month",
        assigned_to="staff-absent",
        status="InProgress",
    )


class _FakeRepository:
    def __init__(self) -> None:
        self.candidates = [_task("task-1"), _task("task-2")]
        self.handover: tuple[str, dict[str, str], str] | None = None

    def list_handover_candidates(self, staff_id: str) -> list[DailyTaskDTO]:
        assert staff_id == "staff-absent"
        return self.candidates

    def handover_tasks(
        self, staff_id: str, replacements: dict[str, str], reason: str
    ) -> list[DailyTaskDTO]:
        self.handover = (staff_id, replacements, reason)
        return self.candidates


def test_admin_previews_and_sends_complete_replacement_map() -> None:
    repo = _FakeRepository()
    service = TaskService(repo)  # type: ignore[arg-type]
    tasks = service.list_handover_candidates(_actor(), "staff-absent")
    assert [task.id for task in tasks] == ["task-1", "task-2"]
    mapping = {task.id: "replacement-1" for task in tasks}
    result = service.handover_tasks(
        _actor(), "staff-absent", mapping, "Cover approved annual leave"
    )
    assert len(result) == 2
    assert repo.handover == (
        "staff-absent",
        mapping,
        "Cover approved annual leave",
    )


def test_handover_rejects_non_admin_missing_owner_and_short_reason() -> None:
    service = TaskService(_FakeRepository())  # type: ignore[arg-type]
    with pytest.raises(AccessDeniedError):
        service.list_handover_candidates(_actor("manager"), "staff-absent")
    with pytest.raises(AccessDeniedError):
        service.list_handover_candidates(_actor(active=False), "staff-absent")
    with pytest.raises(GateError):
        service.handover_tasks(
            _actor(), "staff-absent", {"task-1": "staff-absent"}, "Cover leave"
        )
    with pytest.raises(GateError):
        service.handover_tasks(_actor(), "staff-absent", {"task-1": "replacement"}, "short")
