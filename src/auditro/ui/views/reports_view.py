"""PySide6 Manager Reports & KPI view with CSV export."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from auditro.data.dtos import ReportSummaryDTO, UserProfileDTO
from auditro.services.report_service import ReportService
from auditro.ui.workers import run_in_background


class ReportsView(QWidget):
    """Displays staff task completion, gate first-pass rate, and top failed rules."""

    def __init__(
        self,
        report_service: ReportService,
        actor: UserProfileDTO,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.report_service = report_service
        self.actor = actor
        self._summary: ReportSummaryDTO = ReportSummaryDTO()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("Manager Reports & KPIs")
        title.setObjectName("ViewTitle")
        top.addWidget(title)
        top.addStretch(1)

        self.export_btn = QPushButton("Export CSV...")
        self.export_btn.setProperty("secondary", True)
        self.export_btn.clicked.connect(self._browse_export)
        top.addWidget(self.export_btn)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.refresh)
        top.addWidget(self.refresh_btn)
        layout.addLayout(top)

        self.kpi_label = QLabel("Click Refresh to load KPIs.")
        self.kpi_label.setProperty("card", True)
        layout.addWidget(self.kpi_label)

        splitter = QSplitter()
        self.staff_table = QTableWidget(0, 3)
        self.staff_table.setHorizontalHeaderLabels(["Staff", "Completed", "Assigned"])
        self.staff_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.staff_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.staff_table.verticalHeader().setVisible(False)
        splitter.addWidget(self.staff_table)

        self.rules_table = QTableWidget(0, 2)
        self.rules_table.setHorizontalHeaderLabels(["Top Failed Rule", "Count"])
        self.rules_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.rules_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.rules_table.verticalHeader().setVisible(False)
        splitter.addWidget(self.rules_table)
        layout.addWidget(splitter, 1)

    def refresh(self) -> None:
        def _on_ok(res: object) -> None:
            if isinstance(res, ReportSummaryDTO):
                self.apply_summary(res)

        def _on_err(_code: str, msg: str) -> None:
            self.kpi_label.setText(f"Failed to load reports: {msg}")

        run_in_background(
            lambda: self.report_service.get_summary(self.actor),
            on_success=_on_ok,
            on_error=_on_err,
        )

    def apply_summary(self, s: ReportSummaryDTO) -> None:
        """Render a ReportSummaryDTO into the KPI banner and breakdown tables."""
        self._summary = s
        self.kpi_label.setText(
            f"Tasks Done: {s.completed_tasks}/{s.total_tasks} | "
            f"Tickets: {s.total_tickets} | "
            f"First-Pass Rate: {s.first_pass_rate:.2f}% | "
            f"Avg Rounds: {s.avg_rounds:.2f}"
        )
        self.staff_table.setRowCount(len(s.staff_completion))
        for r, (name, done, total) in enumerate(s.staff_completion):
            self.staff_table.setItem(r, 0, QTableWidgetItem(name))
            self.staff_table.setItem(r, 1, QTableWidgetItem(str(done)))
            self.staff_table.setItem(r, 2, QTableWidgetItem(str(total)))

        self.rules_table.setRowCount(len(s.top_failed_rules))
        for r, (rid, count) in enumerate(s.top_failed_rules):
            self.rules_table.setItem(r, 0, QTableWidgetItem(rid))
            self.rules_table.setItem(r, 1, QTableWidgetItem(str(count)))

    def _browse_export(self) -> None:
        out_file, _ = QFileDialog.getSaveFileName(
            self,
            "Export KPI Report CSV",
            "auditro_kpi_report.csv",
            "CSV Files (*.csv)",
        )
        if out_file:
            self.export_csv_to_path(Path(out_file))

    def export_csv_to_path(self, out_path: Path) -> Path:
        """Export current KPI summary to CSV."""
        return self.report_service.export_csv(self._summary, out_path)
