"""PySide6 Daily Task Board with exclusive self-picking and shared owner visibility."""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import QDate, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDateEdit,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from auditro.data.dtos import DailyTaskDTO, UserProfileDTO
from auditro.services.task_service import TaskService
from auditro.ui.workers import run_in_background
from auditro.utils.dates_bs import ad_to_bs, ktm_today_ad_and_bs

SCOPE_TABS: tuple[tuple[str, str], ...] = (
    ("all", "All Today"),
    ("open", "Open Pool"),
    ("mine", "My Tasks"),
    ("others", "Picked / Assigned"),
    ("done", "Done"),
)


class DailyTasksView(QWidget):
    """Shared Daily Task Board where everyone sees ownership and picks Open tasks atomically."""

    open_in_checker = Signal(object)

    def __init__(
        self,
        task_service: TaskService,
        actor: UserProfileDTO,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.task_service = task_service
        self.actor = actor
        self._all_items: list[DailyTaskDTO] = []
        self._scope = "all"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Daily Task Board")
        title.setStyleSheet("font-size: 20px; font-weight: 700;")
        header.addWidget(title)

        ad_today, bs_today = ktm_today_ad_and_bs()
        self.date_edit = QDateEdit(QDate(ad_today.year, ad_today.month, ad_today.day))
        self.date_edit.setCalendarPopup(True)
        self.date_edit.dateChanged.connect(self._on_date_changed)
        self.bs_badge = QLabel(f"BS {bs_today}")
        self.bs_badge.setStyleSheet("color:#64748B; font-weight:600;")
        header.addSpacing(12)
        header.addWidget(self.date_edit)
        header.addWidget(self.bs_badge)
        header.addStretch(1)

        self.generate_btn = QPushButton("Generate Today's Tasks")
        self.generate_btn.clicked.connect(self._generate_today)
        header.addWidget(self.generate_btn)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setProperty("secondary", True)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)
        layout.addLayout(header)

        # Scope tabs
        tabs_row = QHBoxLayout()
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tab_buttons: dict[str, QPushButton] = {}
        for key, label in SCOPE_TABS:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setProperty("secondary", True)
            btn.clicked.connect(lambda _checked=False, s=key: self.set_scope(s))
            self.tab_group.addButton(btn)
            self.tab_buttons[key] = btn
            tabs_row.addWidget(btn)
        self.tab_buttons["all"].setChecked(True)
        tabs_row.addStretch(1)
        layout.addLayout(tabs_row)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color:#64748B; font-size:12px;")
        layout.addWidget(self.status_label)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Code", "Task", "Client", "Gate", "Priority", "Owner (Shared Visibility)", "Action"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        if hdr is not None:
            hdr.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            hdr.setStretchLastSection(True)
        layout.addWidget(self.table, 1)

        self.apply_permissions()

    def apply_permissions(self) -> None:
        """Show Admin/Manager task generation button."""
        self.generate_btn.setVisible(self.actor.role in {"admin", "manager"})

    def selected_date(self) -> date:
        """Return currently selected AD date."""
        qd = self.date_edit.date()
        return date(qd.year(), qd.month(), qd.day())

    def set_scope(self, scope: str) -> None:
        """Switch active tab filter."""
        self._scope = scope
        if scope in self.tab_buttons:
            self.tab_buttons[scope].setChecked(True)
        self._render_table()

    def set_items(self, items: list[DailyTaskDTO]) -> None:
        """Populate daily tasks directly (used by async refresh and tests)."""
        self._all_items = list(items)
        self._render_table()

    def _filtered_items(self) -> list[DailyTaskDTO]:
        if self._scope == "open":
            return [t for t in self._all_items if t.status == "Open" and t.assigned_to is None]
        if self._scope == "mine":
            return [
                t
                for t in self._all_items
                if t.assigned_to == self.actor.id and t.status != "Done"
            ]
        if self._scope == "others":
            return [
                t
                for t in self._all_items
                if (
                    t.assigned_to is not None
                    and t.assigned_to != self.actor.id
                    and t.status != "Done"
                )
            ]
        if self._scope == "done":
            return [t for t in self._all_items if t.status == "Done"]
        return self._all_items

    @staticmethod
    def _owner_text(task: DailyTaskDTO) -> str:
        if task.assigned_to is None:
            return "Open (Unassigned)"
        name = task.assigned_to_name or "Staff"
        if task.assignment_source == "self_pick":
            return f"Picked by: {name} ({task.status})"
        if task.assignment_source == "admin":
            return f"Assigned to: {name} ({task.status})"
        return f"{name} ({task.status})"

    def _render_table(self) -> None:
        items = self._filtered_items()
        self.table.setRowCount(len(items))
        for r, task in enumerate(items):
            vals = [
                task.task_code,
                task.title,
                task.client_code or "Firm",
                f"#{task.gate}",
                task.priority.title(),
                self._owner_text(task),
            ]
            for c, val in enumerate(vals):
                self.table.setItem(r, c, QTableWidgetItem(val))

            action_wrap = QWidget()
            action_layout = QHBoxLayout(action_wrap)
            action_layout.setContentsMargins(4, 2, 4, 2)
            action_layout.setSpacing(4)

            if task.status == "Open" and task.assigned_to is None:
                pick_btn = QPushButton("Pick Task")
                pick_btn.clicked.connect(lambda _c=False, tid=task.id: self._claim_task(tid))
                action_layout.addWidget(pick_btn)
            elif task.assigned_to == self.actor.id and task.status in {"Claimed", "Assigned"}:
                start_btn = QPushButton("Start")
                start_btn.clicked.connect(
                    lambda _c=False, t=task: self._transition(t, "InProgress")
                )
                action_layout.addWidget(start_btn)
            elif task.assigned_to == self.actor.id and task.status == "InProgress":
                done_btn = QPushButton("Mark Done")
                done_btn.clicked.connect(lambda _c=False, t=task: self._transition(t, "Done"))
                action_layout.addWidget(done_btn)

            if task.gate != "general":
                check_btn = QPushButton("Check")
                check_btn.setProperty("secondary", True)
                check_btn.clicked.connect(lambda _c=False, t=task: self.open_in_checker.emit(t))
                action_layout.addWidget(check_btn)

            if (
                task.assigned_to is not None
                and task.status not in {"Done", "Cancelled"}
                and (task.assigned_to == self.actor.id or self.actor.role in {"admin", "manager"})
            ):
                rel_btn = QPushButton("Release")
                rel_btn.setProperty("secondary", True)
                rel_btn.clicked.connect(lambda _c=False, t=task: self._release_task(t))
                action_layout.addWidget(rel_btn)

            action_layout.addStretch(1)
            self.table.setCellWidget(r, 6, action_wrap)

        self.status_label.setText(f"Showing {len(items)} of {len(self._all_items)} task(s).")

    def _on_date_changed(self) -> None:
        self.bs_badge.setText(f"BS {ad_to_bs(self.selected_date())}")
        self.refresh()

    def refresh(self) -> None:
        """Reload daily tasks from Supabase."""
        self.refresh_btn.setDisabled(True)

        def _on_ok(items: list[DailyTaskDTO]) -> None:
            self.refresh_btn.setDisabled(False)
            self.set_items(items)

        def _on_err(code: str, msg: str) -> None:
            self.refresh_btn.setDisabled(False)
            self.status_label.setText(f"Error ({code}): {msg}")

        run_in_background(
            self.task_service.list_daily_tasks,
            self.selected_date(),
            actor=self.actor,
            scope="all",
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _show_warning(self, code: str, msg: str) -> None:
        QMessageBox.warning(self, code, msg)

    def _generate_today(self) -> None:
        def _on_ok(count: int) -> None:
            self.status_label.setText(f"Generated {count} new task(s).")
            self.refresh()

        run_in_background(
            self.task_service.generate_daily_tasks,
            self.actor,
            self.selected_date(),
            on_success=_on_ok,
            on_error=self._show_warning,
        )

    def _claim_task(self, task_id: str) -> None:
        def _on_err(code: str, msg: str) -> None:
            QMessageBox.information(self, code, msg)
            self.refresh()

        run_in_background(
            self.task_service.claim_task,
            self.actor,
            task_id,
            on_success=lambda _t: self.refresh(),
            on_error=_on_err,
        )

    def _transition(self, task: DailyTaskDTO, to_status: str) -> None:
        run_in_background(
            self.task_service.transition_status,
            self.actor,
            task,
            to_status,
            on_success=lambda _t: self.refresh(),
            on_error=self._show_warning,
        )

    def _release_task(self, task: DailyTaskDTO) -> None:
        reason, ok = QInputDialog.getText(
            self,
            "Release Task",
            f"Reason for releasing {task.task_code} back to Open pool:",
        )
        if not ok or not reason.strip():
            return
        run_in_background(
            self.task_service.release_task,
            self.actor,
            task,
            reason.strip(),
            on_success=lambda _t: self.refresh(),
            on_error=self._show_warning,
        )
