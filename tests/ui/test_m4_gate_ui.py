"""PySide6 UI tests for M4 Gate views (CheckFile, Tickets, Clients, Rules)."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from pytestqt.qtbot import QtBot

from auditro.data.dtos import (
    ClientDTO,
    ClientServiceDTO,
    FindingDTO,
    RoundDTO,
    TicketDetailDTO,
    TicketSummaryDTO,
    UserProfileDTO,
)
from auditro.services.client_service import ClientService
from auditro.services.rule_service import RuleService
from auditro.services.ticket_service import TicketService
from auditro.ui.views.check_file_view import CheckFileView
from auditro.ui.views.clients_view import ClientsView
from auditro.ui.views.rules_view import RulesView
from auditro.ui.views.tickets_view import TicketsView

ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = ROOT / "rules"
TEMPLATE_XLSX = ROOT / "templates_xlsx" / "bill_v1.xlsx"


def _actor(role: str = "senior", can_approve: bool = True) -> UserProfileDTO:
    return UserProfileDTO(
        id="u-senior",
        email="senior@auditro.local",
        full_name="Sita Senior",
        role=role,  # type: ignore[arg-type]
        can_approve_rules=can_approve,
    )


def _client() -> ClientDTO:
    return ClientDTO(
        id="c1",
        code="ABC",
        legal_name="ABC Trading Pvt. Ltd.",
        pan="601234567",
        vat_registered=True,
        pan_required_on_invoice=True,
        invoice_series=r"^INV-2083-\d{3}$",
    )


def test_check_file_view_runs_check_and_exports_outputs(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    ticket_svc = TicketService(repo=None, rules_dir=RULES_DIR, production=False)
    view = CheckFileView(
        ticket_svc,
        actor=_actor(),
        initial_clients=[_client()],
    )
    qtbot.addWidget(view)

    view.run_check_for_path(TEMPLATE_XLSX)
    qtbot.waitUntil(lambda: view.export_btn.isEnabled(), timeout=5000)
    assert "PASSED" in view.summary_label.text()
    assert view.table.rowCount() == 0

    exported = view.export_outputs_to_dir(tmp_path)
    assert set(exported.keys()) == {"O2", "O3", "O4", "O6"}
    assert all(p.is_file() for p in exported.values())


def test_tickets_view_loads_queue_and_detail(qtbot: QtBot) -> None:
    repo = MagicMock()
    ticket = TicketSummaryDTO(
        id="t1",
        ticket_no="GATE-2083-00001",
        client_id="c1",
        client_code="ABC",
        gate="bill",
        status="ReadyForApproval",
        current_round=1,
        submitted_by="u-junior",
        submitted_by_name="Ram Junior",
    )
    repo.list_tickets.return_value = [ticket]
    repo.get_ticket_detail.return_value = TicketDetailDTO(
        ticket=ticket,
        rounds=[RoundDTO(id="r1", ticket_id="t1", round_no=1, passed=True)],
        findings=[
            FindingDTO(
                rule_id="BILL-019",
                severity="minor",
                message="Minor note",
                status_vs_previous="new",
            )
        ],
    )
    svc = TicketService(repo=repo, rules_dir=RULES_DIR)
    view = TicketsView(svc, _actor("senior"))
    qtbot.addWidget(view)

    view.refresh()
    qtbot.waitUntil(lambda: view.queue_table.rowCount() == 1, timeout=5000)
    assert view.queue_table.item(0, 0).text() == "GATE-2083-00001"  # type: ignore[union-attr]

    view.queue_table.selectRow(0)
    qtbot.waitUntil(lambda: view.findings_table.rowCount() == 1, timeout=5000)
    assert view.approve_btn.isEnabled()


def test_clients_view_loads_clients_and_services(qtbot: QtBot) -> None:
    repo = MagicMock()
    repo.list_clients.return_value = [_client()]
    repo.list_services.return_value = [
        ClientServiceDTO(
            id="s1",
            client_id="c1",
            service_name="Monthly Accounting Retainer",
            default_rate="10000.00",
        )
    ]
    c_svc = ClientService(repo)
    view = ClientsView(c_svc, _actor("senior"))
    qtbot.addWidget(view)

    view.refresh()
    qtbot.waitUntil(lambda: view.clients_table.rowCount() == 1, timeout=5000)
    view.clients_table.selectRow(0)
    qtbot.waitUntil(lambda: view.services_table.rowCount() == 1, timeout=5000)
    assert view.services_table.item(0, 0).text() == "Monthly Accounting Retainer"  # type: ignore[union-attr]


def test_rules_view_lists_rulesets_and_runs_dry_run(qtbot: QtBot) -> None:
    r_svc = RuleService(repo=None, rules_dir=RULES_DIR)
    view = RulesView(r_svc, _actor("junior", can_approve=False))
    qtbot.addWidget(view)

    qtbot.waitUntil(lambda: view.table.rowCount() == 1, timeout=5000)
    assert view.approve_btn.isHidden()

    view.run_dry_run(TEMPLATE_XLSX, _client())
    qtbot.waitUntil(lambda: "Dry Run PASSED" in view.status_label.text(), timeout=5000)
