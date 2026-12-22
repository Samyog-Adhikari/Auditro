"""Supabase repository for Master Tasks, Daily Tasks, and atomic claim/assign RPCs."""
from __future__ import annotations

from datetime import date
from typing import Any

from auditro.core.exceptions import GateError, TaskAlreadyClaimedError
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import DailyTaskDTO, MasterTaskDTO, TaskCommentDTO, UserProfileDTO


class TaskRepository:
    """Reads Master/Daily tasks and executes atomic RPC mutations in Supabase."""

    def __init__(self, gateway: SupabaseGateway) -> None:
        self.gateway = gateway

    def list_staff_directory(self) -> list[UserProfileDTO]:
        """Return active staff profiles for assignee dropdowns."""
        res = (
            self.gateway.client.table("profiles")
            .select("id,email,full_name,role,can_approve_rules,is_active")
            .eq("is_active", True)
            .order("full_name")
            .execute()
        )
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        return [UserProfileDTO.model_validate(r) for r in rows]

    def list_master_tasks(self, *, active_only: bool = False) -> list[MasterTaskDTO]:
        """Fetch master task templates."""
        query: Any = (
            self.gateway.client.table("master_tasks")
            .select("*, clients(code), profiles!master_tasks_default_assignee_id_fkey(full_name)")
            .order("code")
        )
        if active_only:
            query = query.eq("is_active", True)
        res = query.execute()
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        return [self._parse_master_row(r) for r in rows]

    def create_master_task(self, payload: dict[str, Any]) -> MasterTaskDTO:
        """Insert a new master task template."""
        res = self.gateway.client.table("master_tasks").insert(payload).execute()
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        if not rows:
            raise GateError("Failed to create master task.")
        return self._parse_master_row(rows[0])

    def update_master_task(self, task_id: str, payload: dict[str, Any]) -> MasterTaskDTO:
        """Update an existing master task template."""
        res = (
            self.gateway.client.table("master_tasks")
            .update(payload)
            .eq("id", task_id)
            .execute()
        )
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        if not rows:
            raise GateError("Master task not found.")
        return self._parse_master_row(rows[0])

    def generate_daily_tasks(self, date_ad: date, date_bs: str) -> int:
        """Call generate_daily_tasks RPC (idempotent)."""
        res = self.gateway.client.rpc(
            "generate_daily_tasks",
            {"p_date_ad": date_ad.isoformat(), "p_date_bs": date_bs},
        ).execute()
        data = getattr(res, "data", 0)
        return int(data or 0)

    def create_daily_task_from_master(
        self, master_task_id: str, date_ad: date, date_bs: str
    ) -> DailyTaskDTO:
        """Create or return the date-specific task for a non-recurring template."""
        res = self.gateway.client.rpc(
            "create_daily_task_from_master",
            {
                "p_master_task_id": master_task_id,
                "p_date_ad": date_ad.isoformat(),
                "p_date_bs": date_bs,
            },
        ).execute()
        data: Any = getattr(res, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected create_daily_task_from_master response.")
        return self._parse_daily_row(row)

    def list_daily_tasks(self, date_ad: date) -> list[DailyTaskDTO]:
        """Fetch all daily tasks for a date with owner and client names visible to all staff."""
        res = (
            self.gateway.client.table("daily_tasks")
            .select(
                "*, clients(code), profiles!daily_tasks_assigned_to_fkey(full_name), "
                "master_tasks(est_minutes)"
            )
            .eq("task_date_ad", date_ad.isoformat())
            .order("task_code")
            .execute()
        )
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        return [self._parse_daily_row(r) for r in rows]

    def list_handover_candidates(self, staff_id: str) -> list[DailyTaskDTO]:
        """List all assigned non-final work for one staff member across dates."""
        response = (
            self.gateway.client.table("daily_tasks")
            .select(
                "*, clients(code), profiles!daily_tasks_assigned_to_fkey(full_name), "
                "master_tasks(est_minutes)"
            )
            .eq("assigned_to", staff_id)
            .in_("status", ["Assigned", "Claimed", "InProgress", "WaitingReview"])
            .order("task_date_ad")
            .order("task_code")
            .limit(1000)
            .execute()
        )
        rows: list[dict[str, Any]] = getattr(response, "data", None) or []
        return [self._parse_daily_row(row) for row in rows]

    def handover_tasks(
        self,
        staff_id: str,
        replacements: dict[str, str],
        reason: str,
    ) -> list[DailyTaskDTO]:
        """Reassign every eligible row through one row-locking RPC."""
        response = self.gateway.client.rpc(
            "handover_staff_daily_tasks",
            {
                "p_staff_id": staff_id,
                "p_replacements": replacements,
                "p_reason": reason,
            },
        ).execute()
        data: Any = getattr(response, "data", None)
        if not isinstance(data, list):
            raise GateError("Unexpected leave handover response.")
        return [self._parse_daily_row(row) for row in data if isinstance(row, dict)]

    def claim_task(self, task_id: str) -> DailyTaskDTO:
        """Atomically claim an Open daily task via claim_task RPC."""
        try:
            res = self.gateway.client.rpc("claim_task", {"p_task_id": task_id}).execute()
        except Exception as exc:
            msg = str(exc)
            if "TASK_ALREADY_CLAIMED" in msg:
                detail = msg.split("TASK_ALREADY_CLAIMED:", 1)[-1].strip()
                raise TaskAlreadyClaimedError(detail) from exc
            raise GateError(f"Could not claim task: {msg}") from exc
        data: Any = getattr(res, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected claim_task response.")
        return self._parse_daily_row(row)

    def assign_task(self, task_id: str, assignee_id: str, reason: str = "") -> DailyTaskDTO:
        """Assign or reassign a daily task via assign_task RPC."""
        res = self.gateway.client.rpc(
            "assign_task",
            {"p_task_id": task_id, "p_assignee": assignee_id, "p_reason": reason},
        ).execute()
        data: Any = getattr(res, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected assign_task response.")
        return self._parse_daily_row(row)

    def release_task(self, task_id: str, reason: str) -> DailyTaskDTO:
        """Release a claimed/assigned task back to Open via release_task RPC."""
        res = self.gateway.client.rpc(
            "release_task",
            {"p_task_id": task_id, "p_reason": reason},
        ).execute()
        data: Any = getattr(res, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected release_task response.")
        return self._parse_daily_row(row)

    def transition_daily_task(self, task_id: str, to_status: str, note: str = "") -> DailyTaskDTO:
        """Transition daily task status via transition_daily_task RPC."""
        res = self.gateway.client.rpc(
            "transition_daily_task",
            {"p_task_id": task_id, "p_to_status": to_status, "p_note": note},
        ).execute()
        data: Any = getattr(res, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected transition_daily_task response.")
        return self._parse_daily_row(row)

    def list_task_comments(self, task_id: str) -> list[TaskCommentDTO]:
        """Read comments allowed by the task_comments RLS policy."""
        response = (
            self.gateway.client.table("task_comments")
            .select("*, profiles!task_comments_author_id_fkey(full_name)")
            .eq("daily_task_id", task_id)
            .order("created_at")
            .execute()
        )
        rows: list[dict[str, Any]] = getattr(response, "data", None) or []
        return [self._parse_comment(row) for row in rows]

    def add_task_comment(self, task_id: str, body: str) -> TaskCommentDTO:
        """Append a comment through the server-validated comment RPC."""
        response = self.gateway.client.rpc(
            "add_task_comment",
            {"p_daily_task_id": task_id, "p_body": body},
        ).execute()
        data: Any = getattr(response, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected add_task_comment response.")
        return self._parse_comment(row)

    @staticmethod
    def _parse_master_row(row: dict[str, Any]) -> MasterTaskDTO:
        client_rel = row.get("clients")
        profile_rel = row.get("profiles")
        raw_due_rule: object = row.get("due_rule")
        due_rule = raw_due_rule if isinstance(raw_due_rule, dict) else {}
        return MasterTaskDTO(
            id=str(row["id"]),
            code=str(row["code"]),
            title=str(row["title"]),
            description=str(row.get("description") or ""),
            client_id=str(row["client_id"]) if row.get("client_id") else None,
            client_code=str(client_rel["code"]) if isinstance(client_rel, dict) else None,
            gate=str(row.get("gate") or "general"),
            priority=row.get("priority", "medium"),
            recurrence=str(row.get("recurrence") or "none"),
            due_rule=due_rule,
            est_minutes=int(row.get("est_minutes") or 30),
            default_assignee_id=(
                str(row["default_assignee_id"]) if row.get("default_assignee_id") else None
            ),
            default_assignee_name=(
                str(profile_rel["full_name"]) if isinstance(profile_rel, dict) else None
            ),
            is_active=bool(row.get("is_active", True)),
        )

    @staticmethod
    def _parse_daily_row(row: dict[str, Any]) -> DailyTaskDTO:
        client_rel = row.get("clients")
        profile_rel = row.get("profiles")
        master_rel = row.get("master_tasks")
        raw_date = row["task_date_ad"]
        parsed_date = date.fromisoformat(raw_date) if isinstance(raw_date, str) else raw_date
        return DailyTaskDTO(
            id=str(row["id"]),
            task_code=str(row["task_code"]),
            master_task_id=str(row["master_task_id"]) if row.get("master_task_id") else None,
            task_date_ad=parsed_date,
            task_date_bs=str(row.get("task_date_bs") or ""),
            title=str(row["title"]),
            description=str(row.get("description") or ""),
            client_id=str(row["client_id"]) if row.get("client_id") else None,
            client_code=str(client_rel["code"]) if isinstance(client_rel, dict) else None,
            gate=str(row.get("gate") or "general"),
            priority=row.get("priority", "medium"),
            status=row.get("status", "Open"),
            assigned_to=str(row["assigned_to"]) if row.get("assigned_to") else None,
            assigned_to_name=(
                str(profile_rel["full_name"]) if isinstance(profile_rel, dict) else None
            ),
            assignment_source=row.get("assignment_source", "none"),
            due_at=row.get("due_at"),
            ticket_id=str(row["ticket_id"]) if row.get("ticket_id") else None,
            notes=row.get("notes"),
            estimated_minutes=(
                int(master_rel.get("est_minutes") or 30) if isinstance(master_rel, dict) else 30
            ),
        )

    @staticmethod
    def _parse_comment(row: dict[str, Any]) -> TaskCommentDTO:
        """Normalize a comment row and its optional author relation."""
        profile_rel = row.get("profiles")
        author_name = row.get("author_name")
        if not author_name and isinstance(profile_rel, dict):
            author_name = profile_rel.get("full_name")
        return TaskCommentDTO(
            id=str(row["id"]),
            daily_task_id=str(row["daily_task_id"]),
            author_id=str(row["author_id"]),
            author_name=str(author_name or "Staff member"),
            body=str(row["body"]),
            created_at=row["created_at"],
        )
