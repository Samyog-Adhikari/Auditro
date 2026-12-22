"""Admin/Manager live Activity Monitor view."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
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

_KTM_TZ = ZoneInfo("Asia/Kathmandu")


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
        self._visible_items: list[ActivityItemDTO] = []
        self._loading_filter_choices = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Admin Activity Monitor")
        title.setObjectName("ViewTitle")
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

        # Search and categorical filters
        filters = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search staff, action, client, entity, or summary...")
        self.search_input.textChanged.connect(self._render_table)

        self.staff_filter = QComboBox()
        self.staff_filter.setMinimumWidth(120)
        self.staff_filter.addItem("All staff", None)
        self.staff_filter.currentIndexChanged.connect(self._filter_changed)

        self.action_filter = QComboBox()
        self.action_filter.setMinimumWidth(130)
        self.action_filter.addItem("All actions", None)
        self.action_filter.currentIndexChanged.connect(self._filter_changed)

        self.entity_filter = QComboBox()
        self.entity_filter.setMinimumWidth(120)
        self.entity_filter.addItems(
            ["All entities", "daily_task", "master_task", "ticket", "finding", "client", "rule_set"]
        )
        self.entity_filter.currentIndexChanged.connect(self._filter_changed)

        self.client_filter = QComboBox()
        self.client_filter.setMinimumWidth(120)
        self.client_filter.addItem("All clients", None)
        self.client_filter.currentIndexChanged.connect(self._filter_changed)

        filters.addWidget(self.search_input, 1)
        filters.addWidget(self.staff_filter)
        filters.addWidget(self.action_filter)
        filters.addWidget(self.entity_filter)
        filters.addWidget(self.client_filter)
        layout.addLayout(filters)

        date_filters = QHBoxLayout()
        today = datetime.now(_KTM_TZ).date()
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
        date_filters.addWidget(QLabel("From (KTM):"))
        date_filters.addWidget(self.date_from)
        date_filters.addWidget(QLabel("To (KTM):"))
        date_filters.addWidget(self.date_to)
        date_filters.addStretch(1)
        layout.addLayout(date_filters)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color:#64748B; font-size:12px;")
        layout.addWidget(self.status_label)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Time (KTM)", "Date (BS)", "Staff", "Client", "Action", "Entity", "Summary"]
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
        self._update_filter_choices(items)
        self._render_table()

    def _render_table(self) -> None:
        needle = self.search_input.text().strip().lower()
        filtered = [
            item
            for item in self._items
            if not needle
            or needle in item.actor_name.lower()
            or needle in item.action.lower()
            or needle in (item.client_code or "").lower()
            or needle in item.entity_type.lower()
            or needle in item.entity_id.lower()
            or needle in item.summary.lower()
        ]
        self._visible_items = filtered
        self.table.setRowCount(len(filtered))
        for row_idx, item in enumerate(filtered):
            values = [
                format_ktm(item.at),
                format_bs(item.at),
                item.actor_name,
                item.client_code or "—",
                item.action,
                f"{item.entity_type}: {item.entity_id}",
                item.summary,
            ]
            for col_idx, val in enumerate(values):
                self.table.setItem(row_idx, col_idx, QTableWidgetItem(val))
        self.status_label.setText(
            f"Showing {len(filtered)} of up to {len(self._items)} loaded event(s) "
            "for the selected filters."
        )

    def _filter_changed(self, *_args: object) -> None:
        if not self._loading_filter_choices:
            self.refresh()

    def _update_filter_choices(self, items: list[ActivityItemDTO]) -> None:
        """Add observed values to filter menus while preserving the current selections."""
        self._loading_filter_choices = True
        try:
            self._merge_combo_items(
                self.staff_filter,
                ((item.actor_name, item.actor_id) for item in items if item.actor_id),
                "All staff",
            )
            self._merge_combo_items(
                self.action_filter,
                ((item.action, item.action) for item in items if item.action),
                "All actions",
            )
            self._merge_combo_items(
                self.client_filter,
                (
                    (item.client_code, item.client_id)
                    for item in items
                    if item.client_id and item.client_code
                ),
                "All clients",
            )
        finally:
            self._loading_filter_choices = False

    @staticmethod
    def _merge_combo_items(
        combo: QComboBox,
        values: Iterable[tuple[str, str]],
        all_label: str,
    ) -> None:
        current = combo.currentData()
        known = {combo.itemData(index) for index in range(combo.count())}
        for label, value in values:
            if value not in known:
                combo.addItem(str(label), value)
                known.add(value)
        idx = combo.findData(current)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        elif combo.count() and combo.itemText(0) != all_label:
            combo.insertItem(0, all_label, None)

    def refresh(self) -> None:
        """Load activity items from Supabase on a background worker."""
        selected = self.entity_filter.currentText()
        entity_type = None if selected == "All entities" else selected
        start_qdate = self.date_from.date()
        end_qdate = self.date_to.date()
        start_date = date(start_qdate.year(), start_qdate.month(), start_qdate.day())
        end_date = date(end_qdate.year(), end_qdate.month(), end_qdate.day())
        if start_date > end_date:
            self.status_label.setText("Choose a start date on or before the end date.")
            return
        date_from = datetime.combine(start_date, time.min, tzinfo=_KTM_TZ).astimezone(UTC)
        date_to = datetime.combine(
            end_date + timedelta(days=1), time.min, tzinfo=_KTM_TZ
        ).astimezone(UTC) - timedelta(microseconds=1)
        self.refresh_btn.setDisabled(True)
        self.status_label.setText("Loading activity...")

        def _on_ok(items: list[ActivityItemDTO]) -> None:
            self.refresh_btn.setDisabled(False)
            self._items = list(items)
            self._update_filter_choices(items)
            self._render_table()

        def _on_err(code: str, msg: str) -> None:
            self.refresh_btn.setDisabled(False)
            self.status_label.setText(f"Error ({code}): {msg}")

        run_in_background(
            self.activity_service.list_activity,
            self.actor,
            filter_actor_id=self.staff_filter.currentData(),
            action=self.action_filter.currentData(),
            entity_type=entity_type,
            client_id=self.client_filter.currentData(),
            date_from=date_from,
            date_to=date_to,
            limit=1000,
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
        self.activity_service.export_csv(self._visible_items, Path(path_str))
        self.status_label.setText(
            f"Exported {len(self._visible_items)} visible rows to {Path(path_str).name}."
        )
