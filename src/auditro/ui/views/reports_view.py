"""PySide6 Manager Reports & KPI view with filters and scoped CSV export."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDateEdit,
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

from auditro.data.dtos import (
    ReportFilterOptionsDTO,
    ReportSummaryDTO,
    UserProfileDTO,
)
from auditro.services.report_service import ReportService
from auditro.ui.workers import run_in_background

_KTM = ZoneInfo("Asia/Kathmandu")


class ReportsView(QWidget):
    """Displays scoped staff, SLA, gate quality, and time reporting metrics."""

    def __init__(
        self,
        report_service: ReportService,
        actor: UserProfileDTO,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.report_service = report_service
        self.actor = actor
        self._summary = ReportSummaryDTO()
        self._filters_loaded = False
        self._has_loaded_summary = False
        self._filters_dirty = False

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
        self.export_btn.setDisabled(True)
        self.export_btn.clicked.connect(self._browse_export)
        top.addWidget(self.export_btn)

        self.refresh_btn = QPushButton("Apply filters")
        self.refresh_btn.clicked.connect(self.refresh)
        top.addWidget(self.refresh_btn)
        layout.addLayout(top)

        filters = QHBoxLayout()
        today = datetime.now(_KTM).date()
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDisplayFormat("yyyy-MM-dd")
        start = today - timedelta(days=29)
        self.date_from.setDate(QDate(start.year, start.month, start.day))
        self.date_from.dateChanged.connect(self._filter_changed)
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDisplayFormat("yyyy-MM-dd")
        self.date_to.setDate(QDate(today.year, today.month, today.day))
        self.date_to.dateChanged.connect(self._filter_changed)

        self.client_filter = QComboBox()
        self.client_filter.addItem("All clients", None)
        self.client_filter.currentIndexChanged.connect(self._filter_changed)
        self.staff_filter = QComboBox()
        self.staff_filter.addItem("All staff", None)
        self.staff_filter.currentIndexChanged.connect(self._filter_changed)

        filters.addWidget(QLabel("From (AD)"))
        filters.addWidget(self.date_from)
        filters.addWidget(QLabel("To (AD)"))
        filters.addWidget(self.date_to)
        filters.addWidget(self.client_filter, 1)
        filters.addWidget(self.staff_filter, 1)
        layout.addLayout(filters)

        self.kpi_label = QLabel("Choose a scope and apply filters to load report metrics.")
        self.kpi_label.setProperty("card", True)
        self.kpi_label.setWordWrap(True)
        layout.addWidget(self.kpi_label)

        splitter = QSplitter()
        self.staff_table = self._create_table(["Staff", "Completed", "Assigned"])
        splitter.addWidget(self.staff_table)
        self.rules_table = self._create_table(["Top Failed Rule", "Count"])
        splitter.addWidget(self.rules_table)
        self.state_table = self._create_table(
            ["Ticket Status", "Avg. Completed State (days)", "Avg. Current State (days)"]
        )
        splitter.addWidget(self.state_table)
        layout.addWidget(splitter, 1)

    @staticmethod
    def _create_table(headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().setVisible(False)
        return table

    def set_actor(self, actor: UserProfileDTO) -> None:
        """Update the signed-in actor profile."""
        self.actor = actor
        self._filters_loaded = False
        self._has_loaded_summary = False
        self.export_btn.setDisabled(True)

    def _filter_changed(self, *_args: object) -> None:
        if self._has_loaded_summary:
            self._filters_dirty = True
            self.export_btn.setDisabled(True)
            self.kpi_label.setText("Filters changed. Apply filters to refresh the report.")

    def _apply_filter_options(self, options: ReportFilterOptionsDTO) -> None:
        self.client_filter.clear()
        self.client_filter.addItem("All clients", None)
        for option in options.clients:
            self.client_filter.addItem(option.label, option.id)
        self.staff_filter.clear()
        self.staff_filter.addItem("All staff", None)
        for option in options.staff:
            self.staff_filter.addItem(option.label, option.id)
        self._filters_loaded = True
        self._load_summary()

    def refresh(self) -> None:
        """Load filter choices and then fetch an explicitly scoped summary."""
        if self._filters_loaded:
            self._load_summary()
            return

        self.refresh_btn.setDisabled(True)
        self.kpi_label.setText("Loading report filters...")

        def _on_ok(result: object) -> None:
            self.refresh_btn.setDisabled(False)
            if isinstance(result, ReportFilterOptionsDTO):
                self._apply_filter_options(result)
            else:
                self.kpi_label.setText("Report filter data was unavailable.")

        def _on_error(code: str, message: str) -> None:
            self.refresh_btn.setDisabled(False)
            self.kpi_label.setText(f"Could not load report filters ({code}): {message}")

        run_in_background(
            lambda: self.report_service.get_filter_options(self.actor),
            on_success=_on_ok,
            on_error=_on_error,
        )

    def _load_summary(self) -> None:
        start_qdate = self.date_from.date()
        end_qdate = self.date_to.date()
        start_date = date(start_qdate.year(), start_qdate.month(), start_qdate.day())
        end_date = date(end_qdate.year(), end_qdate.month(), end_qdate.day())
        if start_date > end_date:
            self.kpi_label.setText("Choose a start date on or before the end date.")
            self.export_btn.setDisabled(True)
            return

        self.refresh_btn.setDisabled(True)
        self.export_btn.setDisabled(True)
        self.kpi_label.setText("Loading report metrics...")
        client_id = self.client_filter.currentData()
        staff_id = self.staff_filter.currentData()

        def _on_ok(result: object) -> None:
            self.refresh_btn.setDisabled(False)
            if isinstance(result, ReportSummaryDTO):
                self.apply_summary(result)
            else:
                self.kpi_label.setText("Report data was unavailable.")

        def _on_error(code: str, message: str) -> None:
            self.refresh_btn.setDisabled(False)
            self.kpi_label.setText(f"Could not load reports ({code}): {message}")

        run_in_background(
            lambda: self.report_service.get_summary(
                self.actor,
                date_from=start_date,
                date_to=end_date,
                client_id=client_id if isinstance(client_id, str) else None,
                staff_id=staff_id if isinstance(staff_id, str) else None,
            ),
            on_success=_on_ok,
            on_error=_on_error,
        )

    def apply_summary(self, summary: ReportSummaryDTO) -> None:
        """Render all report metrics and enable an export for the loaded scope."""
        self._summary = summary
        self._has_loaded_summary = True
        self._filters_dirty = False
        self.kpi_label.setText(
            f"Daily Tasks  {summary.completed_tasks}/{summary.total_tasks} completed  ·  "
            f"{summary.overdue_tasks} overdue  ·  {summary.idle_tasks} idle (not started)\n"
            f"Gate Tickets  {summary.total_tickets}  ·  "
            f"{summary.first_pass_rate:.2f}% first-pass  ·  {summary.avg_rounds:.2f} avg rounds\n"
            f"Time  {summary.logged_minutes:.2f} logged min  ·  "
            f"{summary.estimated_minutes} estimated min  ·  "
            f"{summary.time_variance_minutes:+.2f} min variance"
        )
        self._fill_table(
            self.staff_table,
            [(name, str(done), str(total)) for name, done, total in summary.staff_completion],
        )
        self._fill_table(
            self.rules_table,
            [(rule_id, str(count)) for rule_id, count in summary.top_failed_rules],
        )
        completed = dict(summary.average_state_duration_days)
        current = dict(summary.average_current_state_days)
        self._fill_table(
            self.state_table,
            [
                (
                    status,
                    f"{completed[status]:.2f}" if status in completed else "—",
                    f"{current[status]:.2f}" if status in current else "—",
                )
                for status in sorted(set(completed) | set(current))
            ],
        )
        self.export_btn.setDisabled(False)

    @staticmethod
    def _fill_table(table: QTableWidget, rows: list[tuple[str, ...]]) -> None:
        table.setRowCount(len(rows))
        for row_index, values in enumerate(rows):
            for column, value in enumerate(values):
                table.setItem(row_index, column, QTableWidgetItem(value))

    def _browse_export(self) -> None:
        out_file, _ = QFileDialog.getSaveFileName(
            self,
            "Export Scoped KPI Report CSV",
            "auditro_kpi_report.csv",
            "CSV Files (*.csv)",
        )
        if out_file:
            self.export_csv_to_path(Path(out_file))

    def export_csv_to_path(self, out_path: Path) -> Path:
        """Export the same summary currently rendered by the screen."""
        return self.report_service.export_csv(self._summary, out_path)
