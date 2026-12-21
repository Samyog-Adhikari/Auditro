"""Unit tests for M2-T1 task state machine and TaskService exclusive claiming."""
from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from auditro.core.exceptions import AccessDeniedError, InvalidTransition, TaskAlreadyClaimedError
from auditro.core.task_state_machine import (
    ALLOWED_TASK_TRANSITIONS,
    DAILY_TASK_STATUSES,
    TaskTransitionContext,
    validate_task_transition,
)
from auditro.data.dtos import DailyTaskDTO, MasterTaskDTO, UserProfileDTO
from auditro.services.task_service import TaskService


class _FakeTaskRepo:
    def __init__(self) -> None:
        self.tasks: dict[str, DailyTaskDTO] = {
            "t1": DailyTaskDTO(
                id="t1",
                task_code="DT-20830906-0001",
                task_date_ad=date(2026, 12, 21),
                task_date_bs="2083-09-06",
                title="Sales Bill Check",
                gate="bill",
                status="Open",
            ),
            "t2": DailyTaskDTO(
                id="t2",
                task_code="DT-20830906-0002",
                task_date_ad=date(2026, 12, 21),
                task_date_bs="2083-09-06",
                title="VAT Register Check",
                gate="vat",
                status="Claimed",
                assigned_to="u2",
                assigned_to_name="Ram",
                assignment_source="self_pick",
            ),
        }

    def list_staff_directory(self) -> list[UserProfileDTO]:
        return []

    def list_master_tasks(self, *, active_only: bool = False) -> list[MasterTaskDTO]:
        del active_only
        return []

    def create_master_task(self, payload: dict[str, Any]) -> MasterTaskDTO:
        return MasterTaskDTO(id="m1", code="MT-0001", title=str(payload["title"]))

    def update_master_task(self, task_id: str, payload: dict[str, Any]) -> MasterTaskDTO:
        return MasterTaskDTO(id=task_id, code="MT-0001", title=str(payload.get("title", "Updated")))

    def generate_daily_tasks(self, date_ad: date, date_bs: str) -> int:
        del date_ad, date_bs
        return 2

    def list_daily_tasks(self, date_ad: date) -> list[DailyTaskDTO]:
        del date_ad
        return list(self.tasks.values())

    def claim_task(self, task_id: str) -> DailyTaskDTO:
        task = self.tasks[task_id]
        if task.assigned_to is not None:
            raise TaskAlreadyClaimedError(f"Already claimed by {task.assigned_to_name}")
        claimed = task.model_copy(
            update={"assigned_to": "u1", "assigned_to_name": "Sita", "status": "Claimed"}
        )
        self.tasks[task_id] = claimed
        return claimed

    def assign_task(self, task_id: str, assignee_id: str, reason: str = "") -> DailyTaskDTO:
        del reason
        updated = self.tasks[task_id].model_copy(
            update={"assigned_to": assignee_id, "status": "Assigned", "assignment_source": "admin"}
        )
        self.tasks[task_id] = updated
        return updated

    def release_task(self, task_id: str, reason: str) -> DailyTaskDTO:
        del reason
        updated = self.tasks[task_id].model_copy(
            update={"assigned_to": None, "status": "Open", "assignment_source": "none"}
        )
        self.tasks[task_id] = updated
        return updated

    def transition_daily_task(self, task_id: str, to_status: str, note: str = "") -> DailyTaskDTO:
        del note
        updated = self.tasks[task_id].model_copy(update={"status": to_status})
        self.tasks[task_id] = updated
        return updated


def test_task_state_machine_allowed_and_disallowed() -> None:
    for src, dst in ALLOWED_TASK_TRANSITIONS:
        validate_task_transition(src, dst, TaskTransitionContext(reason="ok"))
    for src in DAILY_TASK_STATUSES:
        for dst in DAILY_TASK_STATUSES:
            if (src, dst) not in ALLOWED_TASK_TRANSITIONS:
                with pytest.raises(InvalidTransition):
                    validate_task_transition(src, dst, TaskTransitionContext(reason="ok"))


def test_exclusive_claim_visibility_and_admin_controls() -> None:
    repo = _FakeTaskRepo()
    svc = TaskService(repo=repo)  # type: ignore[arg-type]
    sita = UserProfileDTO(id="u1", email="sita@firm.com.np", full_name="Sita", role="junior")
    ram = UserProfileDTO(id="u2", email="ram@firm.com.np", full_name="Ram", role="junior")
    admin = UserProfileDTO(id="u3", email="admin@firm.com.np", full_name="Admin", role="admin")

    # Both staff see all tasks including ownership
    assert len(svc.list_daily_tasks(date(2026, 12, 21), actor=sita, scope="all")) == 2
    assert len(svc.list_daily_tasks(date(2026, 12, 21), actor=sita, scope="open")) == 1
    assert len(svc.list_daily_tasks(date(2026, 12, 21), actor=sita, scope="others")) == 1

    # Sita claims t1; second claim raises TaskAlreadyClaimedError
    claimed = svc.claim_task(sita, "t1")
    assert claimed.assigned_to_name == "Sita"
    with pytest.raises(TaskAlreadyClaimedError):
        svc.claim_task(ram, "t1")

    # Junior cannot create master task or assign
    with pytest.raises(AccessDeniedError):
        svc.create_master_task(sita, title="Unauthorized")
    with pytest.raises(AccessDeniedError):
        svc.assign_task(sita, "t1", "u2")

    # Admin can generate and release with reason
    assert svc.generate_daily_tasks(admin, date(2026, 12, 21)) == 2
    with pytest.raises(InvalidTransition):
        svc.release_task(admin, claimed, "")
    released = svc.release_task(admin, claimed, "Rebalancing workload")
    assert released.status == "Open"
    assert released.assigned_to is None
