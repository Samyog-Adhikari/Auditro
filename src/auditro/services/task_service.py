"""Business orchestration for Master Task List, Daily Task Board, and exclusive claiming."""
from __future__ import annotations

from datetime import date
from typing import Any

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.core.task_state_machine import TaskTransitionContext, validate_task_transition
from auditro.data.dtos import DailyTaskDTO, MasterTaskDTO, UserProfileDTO
from auditro.data.repositories.task_repo import TaskRepository
from auditro.utils.dates_bs import ad_to_bs


class TaskService:
    """Manages Master Tasks, Daily Task generation, exclusive self-pick, and assignment."""

    def __init__(self, repo: TaskRepository) -> None:
        self.repo = repo

    def list_staff(self) -> list[UserProfileDTO]:
        """Return active staff list for assignment dialogs."""
        return self.repo.list_staff_directory()

    def list_master_tasks(self, *, active_only: bool = False) -> list[MasterTaskDTO]:
        """List master tasks."""
        return self.repo.list_master_tasks(active_only=active_only)

    def create_master_task(
        self,
        actor: UserProfileDTO,
        *,
        title: str,
        description: str = "",
        client_id: str | None = None,
        gate: str = "general",
        priority: str = "medium",
        recurrence: str = "daily",
        est_minutes: int = 30,
        default_assignee_id: str | None = None,
    ) -> MasterTaskDTO:
        """Create a master task (admin/manager only)."""
        if actor.role not in {"admin", "manager"}:
            raise AccessDeniedError("Only Admin or Manager can create Master Tasks.")
        if not title.strip():
            raise GateError("Task title is required.")
        payload: dict[str, Any] = {
            "title": title.strip(),
            "description": description.strip(),
            "client_id": client_id or None,
            "gate": gate,
            "priority": priority,
            "recurrence": recurrence,
            "est_minutes": est_minutes,
            "default_assignee_id": default_assignee_id or None,
            "created_by": actor.id,
        }
        return self.repo.create_master_task(payload)

    def update_master_task(
        self,
        actor: UserProfileDTO,
        task_id: str,
        updates: dict[str, Any],
    ) -> MasterTaskDTO:
        """Update a master task (admin/manager only)."""
        if actor.role not in {"admin", "manager"}:
            raise AccessDeniedError("Only Admin or Manager can edit Master Tasks.")
        return self.repo.update_master_task(task_id, updates)

    def generate_daily_tasks(self, actor: UserProfileDTO, date_ad: date) -> int:
        """Generate today's daily tasks from active master tasks (idempotent)."""
        if actor.role not in {"admin", "manager"}:
            raise AccessDeniedError("Only Admin or Manager can generate Daily Tasks.")
        return self.repo.generate_daily_tasks(date_ad, ad_to_bs(date_ad))

    def list_daily_tasks(
        self,
        date_ad: date,
        *,
        actor: UserProfileDTO,
        scope: str = "all",
    ) -> list[DailyTaskDTO]:
        """Return daily tasks visible to all active staff, optionally filtered by tab scope."""
        tasks = self.repo.list_daily_tasks(date_ad)
        if scope == "open":
            return [t for t in tasks if t.status == "Open" and t.assigned_to is None]
        if scope == "mine":
            return [t for t in tasks if t.assigned_to == actor.id and t.status != "Done"]
        if scope == "others":
            return [
                t
                for t in tasks
                if t.assigned_to is not None and t.assigned_to != actor.id and t.status != "Done"
            ]
        if scope == "done":
            return [t for t in tasks if t.status == "Done"]
        return tasks

    def claim_task(self, actor: UserProfileDTO, task_id: str) -> DailyTaskDTO:
        """Atomically self-pick an open task; raises TaskAlreadyClaimedError if taken."""
        if not actor.is_active:
            raise AccessDeniedError("Inactive users cannot claim tasks.")
        return self.repo.claim_task(task_id)

    def assign_task(
        self,
        actor: UserProfileDTO,
        task_id: str,
        assignee_id: str,
        reason: str = "",
    ) -> DailyTaskDTO:
        """Assign or reassign a task (admin/manager only)."""
        if actor.role not in {"admin", "manager"}:
            raise AccessDeniedError("Only Admin or Manager can assign tasks.")
        return self.repo.assign_task(task_id, assignee_id, reason)

    def release_task(self, actor: UserProfileDTO, task: DailyTaskDTO, reason: str) -> DailyTaskDTO:
        """Release a claimed/assigned task back to the Open pool (requires reason)."""
        is_admin = actor.role in {"admin", "manager"}
        is_assignee = task.assigned_to == actor.id
        if not is_admin and not is_assignee:
            raise AccessDeniedError("Only the assignee or Admin/Manager can release this task.")
        validate_task_transition(
            task.status,
            "Open",
            TaskTransitionContext(
                reason=reason,
                is_admin_or_manager=is_admin,
                is_assignee=is_assignee,
            ),
        )
        return self.repo.release_task(task.id, reason.strip())

    def transition_status(
        self,
        actor: UserProfileDTO,
        task: DailyTaskDTO,
        to_status: str,
        note: str = "",
    ) -> DailyTaskDTO:
        """Validate transition edge and update daily task status."""
        is_admin = actor.role in {"admin", "manager"}
        is_assignee = task.assigned_to == actor.id
        if not is_admin and not is_assignee:
            raise AccessDeniedError("Only the assignee or Admin/Manager can update this task.")
        validate_task_transition(
            task.status,
            to_status,
            TaskTransitionContext(
                reason=note,
                is_admin_or_manager=is_admin,
                is_assignee=is_assignee,
            ),
        )
        return self.repo.transition_daily_task(task.id, to_status, note)
