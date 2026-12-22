"""Business rules for manually configured BS client compliance deadlines."""
from __future__ import annotations

import re
from datetime import date
from typing import Literal

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import ComplianceDeadlineDTO, UserProfileDTO
from auditro.data.repositories.compliance_repo import ComplianceRepository
from auditro.utils.dates_bs import bs_to_ad, is_valid_bs, ktm_today_ad_and_bs

_PERIOD_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_OBLIGATIONS = {"VAT", "TDS", "Payroll"}


class ComplianceService:
    """Use only firm-entered dates; never infer tax schedules or holidays."""

    def __init__(self, repo: ComplianceRepository) -> None:
        self.repo = repo

    def list_deadlines(self, *, today_ad: date | None = None) -> list[ComplianceDeadlineDTO]:
        """List visible deadlines with a computed calendar state."""
        today = today_ad or ktm_today_ad_and_bs()[0]
        result: list[ComplianceDeadlineDTO] = []
        for item in self.repo.list_deadlines():
            if item.status == "done":
                due_state: Literal["done", "due soon", "due", "overdue", "waived"] = "done"
            elif item.status == "waived":
                due_state = "waived"
            else:
                days_left = (item.due_date_ad - today).days
                if days_left < 0:
                    due_state = "overdue"
                elif days_left <= 7:
                    due_state = "due" if days_left == 0 else "due soon"
                else:
                    due_state = "due"
            result.append(item.model_copy(update={"due_state": due_state}))
        return result

    def create_deadline(
        self,
        actor: UserProfileDTO,
        *,
        client_id: str,
        obligation: str,
        period_bs: str,
        due_date_bs: str,
        source_note: str,
        owner_id: str | None = None,
    ) -> ComplianceDeadlineDTO:
        """Create one explicit obligation after partner/admin confirms its source."""
        if not actor.is_active or actor.role not in {"admin", "partner"}:
            raise AccessDeniedError("Only an active Admin or Partner can configure deadlines.")
        if not client_id.strip():
            raise GateError("Select a client for the deadline.", code="DEADLINE_CLIENT_REQUIRED")
        if obligation not in _OBLIGATIONS:
            raise GateError("Choose VAT, TDS, or Payroll.", code="DEADLINE_KIND_INVALID")
        if not _PERIOD_PATTERN.fullmatch(period_bs.strip()):
            raise GateError(
                "Enter the period as BS YYYY-MM.", code="DEADLINE_PERIOD_INVALID"
            )
        if not is_valid_bs(due_date_bs):
            raise GateError("Enter a real BS due date.", code="DEADLINE_DATE_INVALID")
        if len(source_note.strip()) < 8:
            raise GateError(
                "Add the firm-approved source for this date.", code="DEADLINE_SOURCE_REQUIRED"
            )
        due_date_ad = bs_to_ad(due_date_bs.strip())
        return self.repo.create_deadline(
            {
                "client_id": client_id,
                "obligation": obligation,
                "period_bs": period_bs.strip(),
                "due_date_bs": due_date_bs.strip(),
                "due_date_ad": due_date_ad.isoformat(),
                "owner_id": owner_id,
                "source_note": source_note.strip(),
            }
        )

    def mark_done(
        self, actor: UserProfileDTO, deadline_id: str, *, reason: str
    ) -> ComplianceDeadlineDTO:
        if not actor.is_active or actor.role not in {"admin", "manager", "partner"}:
            raise AccessDeniedError("An active manager or higher is required to close a deadline.")
        if not deadline_id.strip():
            raise GateError("Select a deadline first.", code="DEADLINE_ID_REQUIRED")
        if len(reason.strip()) < 8:
            raise GateError(
                "Add the completion or manager override reason.",
                code="DEADLINE_REASON_REQUIRED",
            )
        return self.repo.mark_done(deadline_id, reason.strip())
