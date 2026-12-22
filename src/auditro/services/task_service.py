"""Business orchestration for Master Task List, Daily Task Board, and exclusive claiming."""
from __future__ import annotations

from datetime import date
from typing import Any

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.core.task_state_machine import TaskTransitionContext, validate_task_transition
from auditro.data.dtos import DailyTaskDTO, MasterTaskDTO, TaskCommentDTO, UserProfileDTO
from auditro.data.repositories.task_repo import TaskRepository
from auditro.utils.dates_bs import ad_to_bs

MASTER_TASK_GATES = frozenset(
    {"general", "bill", "vat", "tds", "ledger", "bank", "payroll", "itr", "mail"}
)
TASK_PRIORITIES = frozenset({"low", "medium", "high", "urgent"})
TASK_RECURRENCES = frozenset(
    {"none", "daily", "weekly", "monthly", "quarterly", "annual"}
)


class TaskService:
    """Manages Master Tasks, Daily Task generation, exclusive self-pick, and assignment."""

    def __init__(self, repo: TaskRepository) -> None:
        self.repo = repo

    def list_staff(self) -> list[UserProfileDTO]:
        """Return active staff list for assignment dialogs."""
        return self.repo.list_staff_directory()

    def list_handover_candidates(
        self, actor: UserProfileDTO, staff_id: str
    ) -> list[DailyTaskDTO]:
        """Preview all active assignments before an Admin handover."""
        self._ensure_handover_admin(actor)
        if not staff_id.strip():
            raise GateError("Select the staff member whose work is being handed over.")
        return self.repo.list_handover_candidates(staff_id)

    def handover_tasks(
        self,
        actor: UserProfileDTO,
        staff_id: str,
        replacements: dict[str, str],
        reason: str,
    ) -> list[DailyTaskDTO]:
        """Apply an all-or-nothing handover for every open assignment."""
        self._ensure_handover_admin(actor)
        if not staff_id.strip() or not replacements:
            raise GateError("A staff member and all replacement owners are required.")
        if len(reason.strip()) < 8:
            raise GateError("Add a clear reason for the leave handover.")
        if any(
            not task_id.strip() or not user_id.strip() or user_id == staff_id
            for task_id, user_id in replacements.items()
        ):
            raise GateError("Choose a different active replacement for every task.")
        return self.repo.handover_tasks(staff_id, replacements, reason.strip())

    @staticmethod
    def _ensure_handover_admin(actor: UserProfileDTO) -> None:
        if not actor.is_active or actor.role != "admin":
            raise AccessDeniedError("Only an active Admin can perform leave handover.")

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
        due_rule: dict[str, object] | None = None,
        est_minutes: int = 30,
        default_assignee_id: str | None = None,
    ) -> MasterTaskDTO:
        """Create a master task (admin/manager only)."""
        if actor.role not in {"admin", "manager"}:
            raise AccessDeniedError("Only Admin or Manager can create Master Tasks.")
        normalized_due_rule = self._normalize_due_rule(recurrence, due_rule)
        self._validate_master_task_fields(
            {
                "title": title,
                "gate": gate,
                "priority": priority,
                "recurrence": recurrence,
                "due_rule": normalized_due_rule,
                "est_minutes": est_minutes,
            }
        )
        payload: dict[str, Any] = {
            "title": title.strip(),
            "description": description.strip(),
            "client_id": client_id or None,
            "gate": gate,
            "priority": priority,
            "recurrence": recurrence,
            "due_rule": normalized_due_rule,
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
        allowed = {
            "title",
            "description",
            "client_id",
            "gate",
            "priority",
            "recurrence",
            "due_rule",
            "est_minutes",
            "default_assignee_id",
            "is_active",
        }
        unknown = set(updates) - allowed
        if unknown:
            raise GateError(f"Unsupported Master Task fields: {', '.join(sorted(unknown))}.")
        if not updates:
            raise GateError("Choose at least one Master Task field to update.")
        payload = dict(updates)
        if "due_rule" in payload and "recurrence" not in payload:
            raise GateError("Update recurrence and its schedule together.")
        if "recurrence" in payload:
            recurrence = payload["recurrence"]
            if not isinstance(recurrence, str):
                raise GateError("Task recurrence must be a valid recurrence option.")
            due_rule = payload.get("due_rule")
            if due_rule is not None and not isinstance(due_rule, dict):
                raise GateError("Task schedule must be an object.")
            payload["due_rule"] = self._normalize_due_rule(recurrence, due_rule)
        self._validate_master_task_fields(payload)
        if isinstance(payload.get("title"), str):
            payload["title"] = payload["title"].strip()
        if isinstance(payload.get("description"), str):
            payload["description"] = payload["description"].strip()
        return self.repo.update_master_task(task_id, payload)

    @staticmethod
    def _normalize_due_rule(
        recurrence: str, due_rule: dict[str, object] | None
    ) -> dict[str, object]:
        """Fill the documented schedule defaults for a recurrence type."""
        defaults: dict[str, dict[str, object]] = {
            "none": {},
            "daily": {},
            "weekly": {"iso_weekday": 1},
            "monthly": {"day_of_month": 1},
            "quarterly": {"month_of_quarter": 1, "day_of_month": 1},
            "annual": {"month": 1, "day_of_month": 1},
        }
        if recurrence not in defaults:
            return dict(due_rule or {})
        normalized = {**defaults[recurrence], **(due_rule or {})}
        allowed = {
            "none": set(),
            "daily": set(),
            "weekly": {"iso_weekday"},
            "monthly": {"day_of_month"},
            "quarterly": {"month_of_quarter", "day_of_month"},
            "annual": {"month", "day_of_month"},
        }[recurrence]
        if set(normalized) - allowed or not allowed.issubset(normalized):
            raise GateError(f"Schedule fields do not match {recurrence} recurrence.")
        for key, minimum, maximum in (
            ("iso_weekday", 1, 7),
            ("day_of_month", 1, 31),
            ("month_of_quarter", 1, 3),
            ("month", 1, 12),
        ):
            if key not in normalized:
                continue
            value = normalized[key]
            if not isinstance(value, int) or not minimum <= value <= maximum:
                raise GateError(f"{key.replace('_', ' ').title()} must be {minimum}-{maximum}.")
        return normalized

    @staticmethod
    def _validate_master_task_fields(values: dict[str, Any]) -> None:
        """Validate editable Master Task values before writing to Supabase."""
        title = values.get("title")
        if title is not None and (not isinstance(title, str) or not title.strip()):
            raise GateError("Task title is required.")
        gate = values.get("gate")
        if gate is not None and gate not in MASTER_TASK_GATES:
            raise GateError(f"Unsupported Master Task gate: {gate}.")
        priority = values.get("priority")
        if priority is not None and priority not in TASK_PRIORITIES:
            raise GateError(f"Unsupported task priority: {priority}.")
        recurrence = values.get("recurrence")
        if recurrence is not None and recurrence not in TASK_RECURRENCES:
            raise GateError(f"Unsupported task recurrence: {recurrence}.")
        est_minutes = values.get("est_minutes")
        if est_minutes is not None and (
            not isinstance(est_minutes, int) or not 5 <= est_minutes <= 480
        ):
            raise GateError("Estimated effort must be between 5 and 480 minutes.")

    def generate_daily_tasks(self, actor: UserProfileDTO, date_ad: date) -> int:
        """Generate today's daily tasks from active master tasks (idempotent)."""
        if actor.role not in {"admin", "manager"}:
            raise AccessDeniedError("Only Admin or Manager can generate Daily Tasks.")
        return self.repo.generate_daily_tasks(date_ad, ad_to_bs(date_ad))

    def create_daily_task_from_master(
        self, actor: UserProfileDTO, master_task_id: str, date_ad: date
    ) -> DailyTaskDTO:
        """Add a non-recurring Master Task to a selected day's open work pool."""
        if actor.role not in {"admin", "manager"}:
            raise AccessDeniedError("Only Admin or Manager can add one-off Daily Tasks.")
        return self.repo.create_daily_task_from_master(
            master_task_id, date_ad, ad_to_bs(date_ad)
        )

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
        normalized_note = note.strip()
        if to_status == "Done" and task.gate != "general":
            raise GateError("Gate tasks are completed when their linked ticket is released.")
        if to_status == "Done" and not normalized_note:
            raise GateError("Add a completion note before marking this task done.")
        is_admin = actor.role in {"admin", "manager"}
        is_assignee = task.assigned_to == actor.id
        if not is_admin and not is_assignee:
            raise AccessDeniedError("Only the assignee or Admin/Manager can update this task.")
        validate_task_transition(
            task.status,
            to_status,
            TaskTransitionContext(
                reason=normalized_note,
                is_admin_or_manager=is_admin,
                is_assignee=is_assignee,
            ),
        )
        return self.repo.transition_daily_task(task.id, to_status, normalized_note)

    def list_task_comments(
        self, actor: UserProfileDTO, task: DailyTaskDTO
    ) -> list[TaskCommentDTO]:
        """List comments for the task assignee or a manager, with RLS as the backstop."""
        self._ensure_task_comment_access(actor, task)
        return self.repo.list_task_comments(task.id)

    def add_task_comment(
        self, actor: UserProfileDTO, task: DailyTaskDTO, body: str
    ) -> TaskCommentDTO:
        """Append one non-empty, size-bounded comment to a Daily Task."""
        self._ensure_task_comment_access(actor, task)
        if not isinstance(body, str):
            raise GateError("Task comment must be text.")
        normalized = body.strip()
        if not normalized:
            raise GateError("Enter a comment before posting.")
        if len(normalized) > 2000:
            raise GateError("Task comments must be 2000 characters or fewer.")
        if "\x00" in normalized:
            raise GateError("Task comments cannot contain a null character.")
        return self.repo.add_task_comment(task.id, normalized)

    @staticmethod
    def _ensure_task_comment_access(actor: UserProfileDTO, task: DailyTaskDTO) -> None:
        """Allow active assignees and Admin/Manager roles to read or add comments."""
        if not actor.is_active:
            raise AccessDeniedError("Inactive users cannot access task comments.")
        if actor.role not in {"admin", "manager"} and task.assigned_to != actor.id:
            raise AccessDeniedError("Only the task assignee or a manager can access comments.")
