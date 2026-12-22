"""Document request lifecycle and non-sending client reminder drafts."""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import DocumentRequestDTO, UserProfileDTO
from auditro.data.repositories.document_request_repo import DocumentRequestRepository
from auditro.utils.dates_bs import bs_to_ad, is_valid_bs, ktm_today_ad_and_bs

_PERIOD_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
DocumentRequestStatus = Literal["waiting", "received", "waived", "cancelled"]


class DocumentRequestService:
    """Validate client document requests and keep reminder sending user-controlled."""

    def __init__(self, repo: DocumentRequestRepository) -> None:
        self.repo = repo

    def list_requests(self) -> list[DocumentRequestDTO]:
        return self.repo.list_requests()

    def create_request(
        self,
        actor: UserProfileDTO,
        *,
        client_id: str,
        client_name: str,
        client_code: str,
        document_kind: str,
        period_bs: str = "",
        due_date_bs: str = "",
        owner_id: str | None = None,
        daily_task_id: str | None = None,
        ticket_id: str | None = None,
    ) -> DocumentRequestDTO:
        if not actor.is_active:
            raise AccessDeniedError("Inactive staff cannot request client documents.")
        kind = " ".join(document_kind.split())
        if not client_id.strip() or not kind or len(kind) > 100:
            raise GateError(
                "Select a client and enter a document type.", code="DOC_REQUEST_INVALID"
            )
        period = period_bs.strip()
        if period and not _PERIOD_PATTERN.fullmatch(period):
            raise GateError("Enter the period as BS YYYY-MM.", code="DOC_REQUEST_PERIOD_INVALID")
        due_date_ad: date | None = None
        due_text = due_date_bs.strip()
        if due_text:
            if not is_valid_bs(due_text):
                raise GateError("Enter a real BS due date.", code="DOC_REQUEST_DATE_INVALID")
            due_date_ad = bs_to_ad(due_text)
        draft = self._build_reminder_draft(
            client_name=client_name,
            client_code=client_code,
            document_kind=kind,
            period_bs=period,
            due_date_bs=due_text,
        )
        request_date_bs = ktm_today_ad_and_bs()[1]
        return self.repo.create_request(
            {
                "client_id": client_id,
                "document_kind": kind,
                "period_bs": period or None,
                "due_date_bs": due_text or None,
                "due_date_ad": due_date_ad.isoformat() if due_date_ad else None,
                "owner_id": owner_id or actor.id,
                "reminder_draft": draft,
                "daily_task_id": daily_task_id,
                "ticket_id": ticket_id,
                "request_date_bs": request_date_bs,
            }
        )

    def transition(
        self,
        actor: UserProfileDTO,
        request_id: str,
        status: DocumentRequestStatus,
        *,
        reason: str = "",
    ) -> DocumentRequestDTO:
        if not actor.is_active:
            raise AccessDeniedError("Inactive staff cannot update document requests.")
        if status not in {"received", "waived", "cancelled"}:
            raise GateError(
                "Choose Received, Waived, or Cancelled.", code="DOC_REQUEST_STATUS_INVALID"
            )
        if not request_id.strip():
            raise GateError("Select a document request first.", code="DOC_REQUEST_ID_REQUIRED")
        if status in {"waived", "cancelled"} and len(reason.strip()) < 8:
            raise GateError(
                "Add a reason for this document request change.",
                code="DOC_REQUEST_REASON_REQUIRED",
            )
        return self.repo.transition(request_id, status, reason.strip())

    @staticmethod
    def _build_reminder_draft(
        *,
        client_name: str,
        client_code: str,
        document_kind: str,
        period_bs: str,
        due_date_bs: str,
    ) -> str:
        period = f" for period {period_bs} BS" if period_bs else ""
        deadline = f" by {due_date_bs} BS" if due_date_bs else ""
        safe_name = " ".join(client_name.split()) or client_code
        return (
            f"Hello {safe_name},\n\n"
            f"Please share the {document_kind}{period}{deadline} so our team can continue "
            "the accounting work. You can reply to this message with the document or let us "
            "know if you need help.\n\nThank you,\nAuditro Accounts Team"
        )
