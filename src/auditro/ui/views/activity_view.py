"""Admin/Manager live Activity Monitor view."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from auditro.data.dtos import ActivityItemDTO, UserProfileDTO
from auditro.services.activity_service import ActivityService
from auditro.ui.workers import run_in_background
from auditro.utils.dates_bs import format_bs, format_ktm


class ActivityView(QWidget):
    """Displays immutable staff activity logs with filters and CSV export."""

    def __init__(
        self,
        activity_service: ActivityService,
        actor: UserProfileDTO,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.activity_service = activity_service
        self.actor = actor
        self._items: list[ActivityItemDTO] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Admin Activity Monitor")
        title.setStyleSheet("font-size: 20px; font-weight: 700;")
        header.addWidget(title)
        header.addStretch(1)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setProperty("secondary", True)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)

        self.export_btn = QPushButton("Export CSV")
        self.export_btn.clicked.connect(self._export_csv)
        header.addWidget(self.export_btn)
        layout.addLayout(header)

        # Filters
        filters = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filter by staff, entity ID, or summary...")
        self.search_input.textChanged.connect(self._render_table)

        self.entity_filter = QComboBox()
        self.entity_filter.addItems(
            ["All entities", "daily_task", "master_task", "ticket", "finding", "client", "rule_set"]
        )
        self.entity_filter.currentIndexChanged.connect(self.refresh)

        filters.addWidget(self.search_input, 1)
        filters.addWidget(self.entity_filter)
        layout.addLayout(filters)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color:#64748B; font-size:12px;")
        layout.addWidget(self.status_label)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Time (KTM)", "Date (BS)", "Staff", "Action", "Entity", "Summary"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        if hdr is not None:
            hdr.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            hdr.setStretchLastSection(True)
        layout.addWidget(self.table, 1)

    def set_actor(self, actor: UserProfileDTO) -> None:
        """Update the signed-in actor profile."""
        self.actor = actor

    def set_items(self, items: list[ActivityItemDTO]) -> None:
        """Populate table rows directly (used by async load and tests)."""
        self._items = list(items)
        self._render_table()

    def _render_table(self) -> None:
        needle = self.search_input.text().strip().lower()
        filtered = [
            item
            for item in self._items
            if not needle
            or needle in item.actor_name.lower()
            or needle in item.action.lower()
            or needle in item.entity_id.lower()
            or needle in item.summary.lower()
        ]
        self.table.setRowCount(len(filtered))
        for row_idx, item in enumerate(filtered):
            values = [
                format_ktm(item.at),
                format_bs(item.at),
                item.actor_name,
                item.action,
                f"{item.entity_type}: {item.entity_id}",
                item.summary,
            ]
            for col_idx, val in enumerate(values):
                self.table.setItem(row_idx, col_idx, QTableWidgetItem(val))
        self.status_label.setText(
            f"Showing {len(filtered)} of {len(self._items)} activity event(s)."
        )

    def refresh(self) -> None:
        """Load activity items from Supabase on a background worker."""
        selected = self.entity_filter.currentText()
        entity_type = None if selected == "All entities" else selected
        self.refresh_btn.setDisabled(True)
        self.status_label.setText("Loading activity...")

        def _on_ok(items: list[ActivityItemDTO]) -> None:
            self.refresh_btn.setDisabled(False)
            self.set_items(items)

        def _on_err(code: str, msg: str) -> None:
            self.refresh_btn.setDisabled(False)
            self.status_label.setText(f"Error ({code}): {msg}")

        run_in_background(
            self.activity_service.list_activity,
            self.actor,
            entity_type=entity_type,
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _export_csv(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export Activity Log CSV",
            "auditro_activity_log.csv",
            "CSV Files (*.csv)",
        )
        if not path_str:
            return
        self.activity_service.export_csv(self._items, Path(path_str))
        self.status_label.setText(f"Exported {len(self._items)} rows to {Path(path_str).name}.")
