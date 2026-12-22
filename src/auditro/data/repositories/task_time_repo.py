"""Authenticated repository for server-owned task timer RPCs."""
from __future__ import annotations

from typing import Any

from auditro.core.exceptions import GateError
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import TaskTimeEntryDTO, TaskTimeSummaryDTO


class TaskTimeRepository:
    def __init__(self, gateway: SupabaseGateway) -> None:
        self.gateway = gateway

    def list_summaries(self, task_ids: list[str]) -> list[TaskTimeSummaryDTO]:
        if not task_ids:
            return []
        response = self.gateway.client.table("task_time_entries").select(
            "id,daily_task_id,user_id,status,started_at,stopped_at,elapsed_seconds,created_at"
        ).in_("daily_task_id", task_ids).order("created_at").limit(5000).execute()
        rows: list[dict[str, Any]] = getattr(response, "data", None) or []
        active_response = self.gateway.client.table("task_time_entries").select(
            "id,daily_task_id,user_id,status,started_at,stopped_at,elapsed_seconds,created_at"
        ).in_("status", ["running", "paused"]).limit(500).execute()
        active_rows: list[dict[str, Any]] = getattr(active_response, "data", None) or []
        existing_ids = {str(row.get("id")) for row in rows}
        rows.extend(row for row in active_rows if str(row.get("id")) not in existing_ids)
        grouped: dict[str, list[TaskTimeEntryDTO]] = {}
        for row in rows:
            entry = TaskTimeEntryDTO.model_validate(row)
            grouped.setdefault(entry.daily_task_id, []).append(entry)
        return [
            TaskTimeSummaryDTO(
                daily_task_id=task_id,
                elapsed_seconds=sum(entry.elapsed_seconds for entry in grouped.get(task_id, [])),
                active_entry=next(
                    (
                        entry
                        for entry in reversed(grouped.get(task_id, []))
                        if entry.status in {"running", "paused"}
                    ),
                    None,
                ),
            )
            for task_id in task_ids
        ]

    def start(self, task_id: str) -> TaskTimeEntryDTO:
        return self._rpc("start_daily_task_timer", {"p_daily_task_id": task_id})

    def pause(self, entry_id: str) -> TaskTimeEntryDTO:
        return self._rpc("pause_daily_task_timer", {"p_entry_id": entry_id})

    def resume(self, entry_id: str) -> TaskTimeEntryDTO:
        return self._rpc("resume_daily_task_timer", {"p_entry_id": entry_id})

    def stop(self, entry_id: str) -> TaskTimeEntryDTO:
        return self._rpc("stop_daily_task_timer", {"p_entry_id": entry_id})

    def _rpc(self, name: str, params: dict[str, object]) -> TaskTimeEntryDTO:
        response = self.gateway.client.rpc(name, params).execute()
        data: Any = getattr(response, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected task timer response.")
        return TaskTimeEntryDTO.model_validate(row)
