"""PySide6 UI tests for M6-T2 WaiversView and ReportsView."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from pytestqt.qtbot import QtBot

from auditro.data.dtos import (
    ReportFilterOptionDTO,
    ReportFilterOptionsDTO,
    ReportSummaryDTO,
    UserProfileDTO,
    WaiverDTO,
)
from auditro.services.approval_service import ApprovalService
from auditro.services.report_service import ReportService
from auditro.ui.views.reports_view import ReportsView
from auditro.ui.views.waivers_view import WaiversView

MATRIX_PATH = Path(__file__).resolve().parents[2] / "rules" / "approval_matrix.yaml"


def test_waivers_view_loads_waivers(qtbot: QtBot) -> None:
    svc = MagicMock(spec=ApprovalService)
    svc.list_waivers.return_value = [
        WaiverDTO(
            id="w1",
            ticket_id="t1",
            ticket_no="GATE-2083-00003",
            client_code="ABC",
            rule_id="BILL-028",
            reason="Annual rate revision approved by partner",
            waived_by_name="Sita Senior",
        )
    ]
    view = WaiversView(svc)
    qtbot.addWidget(view)

    view.refresh()
    qtbot.waitUntil(lambda: view.table.rowCount() == 1, timeout=5000)
    assert view.table.item(0, 2).text() == "BILL-028"  # type: ignore[union-attr]


def test_reports_view_renders_kpis_and_exports_csv(qtbot: QtBot, tmp_path: Path) -> None:
    mgr = UserProfileDTO(id="u-mgr", email="m@a.b", full_name="Hari Manager", role="manager")
    svc = MagicMock(spec=ReportService)
    svc.get_summary.return_value = ReportSummaryDTO(
        total_tasks=10,
        completed_tasks=8,
        overdue_tasks=1,
        idle_tasks=2,
        total_tickets=5,
        first_pass_rate=80.0,
        avg_rounds=1.2,
        average_current_state_days=[("SeniorReview", 2.5)],
        estimated_minutes=240,
        logged_minutes=210.5,
        time_variance_minutes=-29.5,
        top_failed_rules=[("BILL-005", 2)],
        staff_completion=[("Ram", 5, 6), ("Sita", 3, 4)],
    )
    svc.get_filter_options.return_value = ReportFilterOptionsDTO(
        clients=[ReportFilterOptionDTO(id="c1", label="ABC · ABC Ltd")],
        staff=[ReportFilterOptionDTO(id="u1", label="Ram · Junior")],
    )
    svc.export_csv.side_effect = ReportService.export_csv

    view = ReportsView(svc, mgr)
    qtbot.addWidget(view)

    view.refresh()
    qtbot.waitUntil(lambda: view.staff_table.rowCount() == 2, timeout=5000)
    assert "80.00%" in view.kpi_label.text()
    assert view.rules_table.item(0, 0).text() == "BILL-005"  # type: ignore[union-attr]
    assert view.state_table.item(0, 0).text() == "SeniorReview"  # type: ignore[union-attr]
    assert view.client_filter.count() == 2
    assert view.staff_filter.count() == 2

    csv_out = view.export_csv_to_path(tmp_path / "report.csv")
    assert csv_out.is_file()
    assert "80.00" in csv_out.read_text(encoding="utf-8")
