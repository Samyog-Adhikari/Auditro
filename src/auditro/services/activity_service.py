"""Admin Activity Monitor service and CSV exporter."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from auditro.core.exceptions import AccessDeniedError
from auditro.data.dtos import ActivityItemDTO, UserProfileDTO
from auditro.data.repositories.activity_repo import ActivityRepository
from auditro.utils.dates_bs import format_bs, format_ktm


class ActivityService:
    """Provides Admin/Manager access to immutable staff activity logs."""

    def __init__(self, repo: ActivityRepository) -> None:
        self.repo = repo

    def list_activity(
        self,
        actor: UserProfileDTO,
        *,
        filter_actor_id: str | None = None,
        action: str | None = None,
        entity_type: str | None = None,
        client_id: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 100,
    ) -> list[ActivityItemDTO]:
        """Return activity items for admin/manager; deny lower roles."""
        if actor.role not in {"admin", "manager"}:
            raise AccessDeniedError("Only Admin or Manager can view the Activity Monitor.")
        return self.repo.list_activity(
            actor_id=filter_actor_id,
            action=action,
            entity_type=entity_type,
            client_id=client_id,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
        )

    def export_csv(self, items: list[ActivityItemDTO], out_path: Path) -> Path:
        """Write activity log items to a UTF-8 CSV file."""
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                [
                    "Time (KTM)",
                    "Date (BS)",
                    "Staff",
                    "Client",
                    "Action",
                    "Entity Type",
                    "Entity ID",
                    "Summary",
                ]
            )
            for item in items:
                writer.writerow(
                    [
                        format_ktm(item.at),
                        format_bs(item.at),
                        item.actor_name,
                        item.client_code or "",
                        item.action,
                        item.entity_type,
                        item.entity_id,
                        item.summary,
                    ]
                )
        return out_path
