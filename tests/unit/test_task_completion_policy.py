"""Tests for evidence-backed Daily Task completion rules."""
from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock

import pytest

from auditro.core.exceptions import GateError
from auditro.data.dtos import DailyTaskDTO, UserProfileDTO
from auditro.services.task_service import TaskService


def _task(*, gate: str = "general") -> DailyTaskDTO:
    return DailyTaskDTO(
        id="task-1",
        task_code="DT-0001",
        task_date_ad=date(2026, 12, 22),
        task_date_bs="2083-09-07",
        title="Complete task",
        gate=gate,
        status="InProgress",
        assigned_to="staff-1",
    )


def _actor() -> UserProfileDTO:
    return UserProfileDTO(
        id="staff-1", email="staff@example.test", full_name="Staff", role="junior"
    )


def test_general_task_requires_note_and_persists_it() -> None:
    repo = MagicMock()
    service = TaskService(repo)
    task = _task()

    with pytest.raises(GateError, match="completion note"):
        service.transition_status(_actor(), task, "Done")

    service.transition_status(_actor(), task, "Done", "Reconciled the bank statement")
    repo.transition_daily_task.assert_called_once_with(
        "task-1", "Done", "Reconciled the bank statement"
    )


def test_gate_task_cannot_be_manually_marked_done() -> None:
    repo = MagicMock()
    service = TaskService(repo)

    with pytest.raises(GateError, match="linked ticket is released"):
        service.transition_status(_actor(), _task(gate="bill"), "Done", "Looks complete")

    repo.transition_daily_task.assert_not_called()
