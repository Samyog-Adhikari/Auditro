"""Task timer ownership and lifecycle validation tests."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import DailyTaskDTO, TaskTimeEntryDTO, TaskTimeSummaryDTO, UserProfileDTO
from auditro.services.task_time_service import TaskTimeService


def _actor(identity: str = "staff-1", active: bool = True) -> UserProfileDTO:
    return UserProfileDTO(
        id=identity,
        email=f"{identity}@firm.example",
        full_name="Staff",
        role="junior",
        is_active=active,
    )


def _task(*, assigned_to: str | None = "staff-1", status: str = "InProgress") -> DailyTaskDTO:
    return DailyTaskDTO(
        id="task-1",
        task_code="DT-1",
        task_date_ad=date(2026, 1, 10),
        task_date_bs="2082-09-26",
        title="Reconcile statement",
        assigned_to=assigned_to,
        status=status,  # type: ignore[arg-type]
        estimated_minutes=45,
    )


def _entry(*, identity: str = "staff-1", status: str = "running") -> TaskTimeEntryDTO:
    return TaskTimeEntryDTO(
        id="timer-1",
        daily_task_id="task-1",
        user_id=identity,
        status=status,  # type: ignore[arg-type]
        started_at=datetime(2026, 1, 10, 8),
    )


class _FakeRepository:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def list_summaries(self, task_ids: list[str]) -> list[TaskTimeSummaryDTO]:
        return [TaskTimeSummaryDTO(daily_task_id=task_id) for task_id in task_ids]

    def start(self, task_id: str) -> TaskTimeEntryDTO:
        self.calls.append(("start", task_id))
        return _entry()

    def pause(self, entry_id: str) -> TaskTimeEntryDTO:
        self.calls.append(("pause", entry_id))
        return _entry(status="paused")

    def resume(self, entry_id: str) -> TaskTimeEntryDTO:
        self.calls.append(("resume", entry_id))
        return _entry()

    def stop(self, entry_id: str) -> TaskTimeEntryDTO:
        self.calls.append(("stop", entry_id))
        return _entry(status="stopped")


def test_task_timer_lifecycle_enforces_assignee_and_state() -> None:
    repo = _FakeRepository()
    service = TaskTimeService(repo)  # type: ignore[arg-type]
    actor = _actor()
    task = _task()
    running = service.start(actor, task)
    paused = service.pause(actor, task, running)
    resumed = service.resume(actor, task, paused)
    stopped = service.stop(actor, task, resumed)
    assert [name for name, _identity in repo.calls] == ["start", "pause", "resume", "stop"]
    assert stopped.status == "stopped"

    with pytest.raises(AccessDeniedError):
        service.start(_actor("other"), task)
    with pytest.raises(GateError) as exc_info:
        service.start(actor, _task(status="Done"))
    assert exc_info.value.code == "TIMER_TASK_STATE"


def test_task_timer_rejects_entry_belonging_to_other_user() -> None:
    service = TaskTimeService(_FakeRepository())  # type: ignore[arg-type]
    with pytest.raises(AccessDeniedError):
        service.pause(_actor(), _task(), _entry(identity="other"))
