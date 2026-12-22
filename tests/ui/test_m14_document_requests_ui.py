"""UI smoke for reminder drafts and the pending-document lifecycle."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtGui import QGuiApplication
from pytestqt.qtbot import QtBot

from auditro.data.dtos import DocumentRequestDTO, UserProfileDTO
from auditro.ui.views.document_requests_view import DocumentRequestsView


def test_document_request_view_copies_draft_and_marks_received(qtbot: QtBot) -> None:
    request = DocumentRequestDTO(
        id="request-1",
        client_id="client-1",
        client_code="ABC",
        client_name="ABC Trading",
        document_kind="Bank statement",
        period_bs="2083-01",
        due_date_bs="2083-02-15",
        owner_name="Sita Staff",
        reminder_draft="Please share the bank statement.",
        created_at=datetime(2026, 1, 10),
    )

    class _Service:
        def __init__(self) -> None:
            self.requests = [request]

        def list_requests(self) -> list[DocumentRequestDTO]:
            return self.requests

        def transition(
            self,
            _actor: UserProfileDTO,
            request_id: str,
            status: str,
            *,
            reason: str = "",
        ) -> DocumentRequestDTO:
            assert request_id == "request-1"
            assert status == "received"
            assert reason == ""
            updated = request.model_copy(update={"status": "received"})
            self.requests = [updated]
            return updated

    class _ClientService:
        def list_clients(self, *, active_only: bool = False) -> list[object]:
            assert active_only
            return []

    actor = UserProfileDTO(
        id="staff-1",
        email="staff@firm.example",
        full_name="Staff Member",
        role="junior",
    )
    view = DocumentRequestsView(
        _Service(),
        _ClientService(),
        actor,  # type: ignore[arg-type]
    )
    qtbot.addWidget(view)
    qtbot.waitUntil(lambda: view.table.rowCount() == 1, timeout=3000)
    view.table.selectRow(0)
    assert view.draft_btn.isEnabled()
    view.draft_btn.click()
    assert QGuiApplication.clipboard().text() == request.reminder_draft

    view.status_filter.setCurrentText("All")
    view.receive_btn.click()
    qtbot.waitUntil(lambda: view.table.item(0, 5).text() == "Received", timeout=3000)
