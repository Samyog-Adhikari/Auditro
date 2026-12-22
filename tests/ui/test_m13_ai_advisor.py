"""M13-T4 tests for explicit AI opt-in and ticket review advisory actions."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from pytestqt.qtbot import QtBot

from auditro.data.dtos import FindingDTO, TicketDetailDTO, TicketSummaryDTO, UserProfileDTO
from auditro.services.ai_advisor import AdvisoryResponse, AIAdvisorService
from auditro.services.ticket_service import TicketService
from auditro.ui.views.settings_view import SettingsView
from auditro.ui.views.tickets_view import TicketsView

ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = ROOT / "rules"


def _actor() -> UserProfileDTO:
    return UserProfileDTO(
        id="user-1",
        email="staff@auditro.example",
        full_name="Staff Member",
        role="senior",
    )


def test_settings_keep_ai_disabled_until_key_is_saved_and_user_opts_in(
    qtbot: QtBot,
) -> None:
    with (
        patch.object(AIAdvisorService, "load_api_key", return_value=""),
        patch.object(AIAdvisorService, "is_enabled", return_value=False),
        patch.object(
            AIAdvisorService, "load_model", return_value="meta-llama/llama-3.2-3b-instruct:free"
        ),
        patch.object(AIAdvisorService, "save_api_key") as save_key,
    ):
        view = SettingsView(MagicMock(), actor=_actor(), drive_service=MagicMock())
        qtbot.addWidget(view)

        assert not view.ai_opt_in_checkbox.isChecked()
        assert not view.ai_opt_in_checkbox.isEnabled()
        view.ai_key_input.setText("sk-or-personal")
        view._save_ai_key()

        save_key.assert_called_once_with("sk-or-personal")
        assert view.ai_opt_in_checkbox.isEnabled()
        assert not view.ai_opt_in_checkbox.isChecked()
        assert "opt-in" in view.ai_status.text().lower()


def test_ticket_advisory_sends_only_rule_ids_and_severities(
    qtbot: QtBot,
) -> None:
    ticket = TicketSummaryDTO(
        id="ticket-1",
        ticket_no="GATE-2083-00012",
        client_id="client-1",
        client_code="ABC",
        gate="bill",
        status="ReadyForApproval",
        current_round=1,
    )
    detail = TicketDetailDTO(
        ticket=ticket,
        findings=[
            FindingDTO(
                rule_id="BILL-019",
                severity="major",
                message="Invoice INV-2083-451 has PAN 601234567.",
                fix_hint="Check the supplied invoice and buyer PAN.",
            )
        ],
    )
    repo = MagicMock()
    repo.list_tickets.return_value = [ticket]
    repo.get_ticket_detail.return_value = detail
    advisor = MagicMock()
    advisor.is_enabled.return_value = True
    advisor.advise.return_value = AdvisoryResponse(
        ok=True,
        text="Review the identity check against the source document.",
    )
    view = TicketsView(
        TicketService(repo=repo, rules_dir=RULES_DIR),
        _actor(),
        ai_advisor=advisor,
    )
    qtbot.addWidget(view)
    shown: list[str] = []
    view._show_advisory_dialog = shown.append  # type: ignore[method-assign]

    view.refresh()
    qtbot.waitUntil(lambda: view.queue_table.rowCount() == 1, timeout=5000)
    view.queue_table.selectRow(0)
    qtbot.waitUntil(lambda: view._selected_detail is detail, timeout=5000)
    assert view.ai_advisory_btn.isEnabled()

    with (
        patch(
            "auditro.ui.views.tickets_view.QInputDialog.getItem",
            return_value=("Summarize findings", True),
        ),
        patch.object(
            AIAdvisorService, "load_model", return_value="meta-llama/llama-3.2-3b-instruct:free"
        ),
    ):
        view.ai_advisory_btn.click()
        qtbot.waitUntil(lambda: bool(shown), timeout=5000)

    request = advisor.advise.call_args.args[0]
    assert request.task == "summarize_findings"
    assert "BILL-019" in request.prompt_text
    assert "INV-2083-451" not in request.prompt_text
    assert "601234567" not in request.prompt_text
    assert shown == ["Review the identity check against the source document."]
    assert "Rule results are unchanged" in view.ai_status_label.text()
