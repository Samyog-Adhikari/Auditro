"""Task timer authorization and estimated-time comparison."""
from __future__ import annotations

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import (
    DailyTaskDTO,
    TaskTimeEntryDTO,
    TaskTimeSummaryDTO,
    UserProfileDTO,
)
from auditro.data.repositories.task_time_repo import TaskTimeRepository


class TaskTimeService:
    def __init__(self, repo: TaskTimeRepository) -> None:
        self.repo = repo

    def list_summaries(
        self, actor: UserProfileDTO, tasks: list[DailyTaskDTO]
    ) -> list[TaskTimeSummaryDTO]:
        if not actor.is_active:
            raise AccessDeniedError("Inactive staff cannot view task timers.")
        return self.repo.list_summaries([task.id for task in tasks])

    def start(self, actor: UserProfileDTO, task: DailyTaskDTO) -> TaskTimeEntryDTO:
        if not actor.is_active or task.assigned_to != actor.id:
            raise AccessDeniedError("Only the active task assignee can start a timer.")
        if task.status not in {"Claimed", "Assigned", "InProgress"}:
            raise GateError(
                "Claim or start the task before tracking time.", code="TIMER_TASK_STATE"
            )
        return self.repo.start(task.id)

    def pause(
        self, actor: UserProfileDTO, task: DailyTaskDTO, entry: TaskTimeEntryDTO
    ) -> TaskTimeEntryDTO:
        self._authorize_entry(actor, task, entry)
        if entry.status != "running":
            raise GateError("Only a running timer can be paused.", code="TIMER_STATE_INVALID")
        return self.repo.pause(entry.id)

    def resume(
        self, actor: UserProfileDTO, task: DailyTaskDTO, entry: TaskTimeEntryDTO
    ) -> TaskTimeEntryDTO:
        self._authorize_entry(actor, task, entry)
        if entry.status != "paused":
            raise GateError("Only a paused timer can be resumed.", code="TIMER_STATE_INVALID")
        return self.repo.resume(entry.id)

    def stop(
        self, actor: UserProfileDTO, task: DailyTaskDTO, entry: TaskTimeEntryDTO
    ) -> TaskTimeEntryDTO:
        self._authorize_entry(actor, task, entry)
        if entry.status not in {"running", "paused"}:
            raise GateError("Only an active timer can be stopped.", code="TIMER_STATE_INVALID")
        return self.repo.stop(entry.id)

    @staticmethod
    def _authorize_entry(
        actor: UserProfileDTO, task: DailyTaskDTO, entry: TaskTimeEntryDTO
    ) -> None:
        if not actor.is_active or actor.id != entry.user_id or task.id != entry.daily_task_id:
            raise AccessDeniedError("This task timer belongs to another staff member or task.")
