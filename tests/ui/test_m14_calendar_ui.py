"""UI tests for the compliance calendar's truthful status and completion state."""
from __future__ import annotations

from datetime import date

from pytestqt.qtbot import QtBot

from auditro.data.dtos import ComplianceDeadlineDTO, UserProfileDTO
from auditro.ui.views.compliance_calendar_view import ComplianceCalendarView


def test_compliance_calendar_filters_and_marks_deadline_done(qtbot: QtBot) -> None:
    deadline = ComplianceDeadlineDTO(
        id="deadline-1",
        client_id="client-1",
        client_code="ABC",
        client_name="ABC Trading",
        obligation="VAT",
        period_bs="2083-01",
        due_date_bs="2083-02-15",
        due_date_ad=date(2026, 1, 15),
        due_state="due soon",
        source_note="Firm calendar v1",
    )

    class _ComplianceService:
        def __init__(self) -> None:
            self.deadlines = [deadline]

        def list_deadlines(self) -> list[ComplianceDeadlineDTO]:
            return self.deadlines

        def mark_done(
            self, _actor: UserProfileDTO, deadline_id: str, *, reason: str
        ) -> ComplianceDeadlineDTO:
            assert reason == "Checked filing receipt"
            updated = deadline.model_copy(
                update={
                    "status": "done",
                    "due_state": "done",
                    "completion_reason": reason,
                }
            )
            self.deadlines = [updated]
            assert deadline_id == updated.id
            return updated

    class _ClientService:
        def list_clients(self, *, active_only: bool = False) -> list[object]:
            assert active_only
            return []

    actor = UserProfileDTO(
        id="partner-1",
        email="partner@firm.example",
        full_name="Partner",
        role="partner",
    )
    view = ComplianceCalendarView(
        _ComplianceService(), _ClientService(), actor  # type: ignore[arg-type]
    )
    qtbot.addWidget(view)

    qtbot.waitUntil(lambda: view.table.rowCount() == 1, timeout=3000)
    assert view.table.item(0, 4).text() == "Due Soon"
    view.table.selectRow(0)
    assert view.done_btn.isEnabled()
    from unittest.mock import patch

    with patch(
        "auditro.ui.views.compliance_calendar_view.QInputDialog.getText",
        return_value=("Checked filing receipt", True),
    ):
        view.done_btn.click()
    qtbot.waitUntil(lambda: view.table.item(0, 4).text() == "Done", timeout=3000)

    view.state_filter.setCurrentText("Overdue")
    assert view.table.rowCount() == 0
