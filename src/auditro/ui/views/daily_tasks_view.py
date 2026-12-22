"""PySide6 Daily Task Board with exclusive self-picking and shared owner visibility."""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDateEdit,
    QFrame,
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

from auditro.data.dtos import DailyTaskDTO, MasterTaskDTO, UserProfileDTO
from auditro.services.task_service import TaskService
from auditro.ui.views.task_comments_dialog import TaskCommentsDialog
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
        self._staff: list[UserProfileDTO] | None = None
        self._scope = "all"
        self._metric_values: dict[str, QLabel] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(13)

        header = QHBoxLayout()
        header.setSpacing(9)
        title = QLabel("Daily Task Board")
        title.setObjectName("ViewTitle")
        header.addWidget(title)

        ad_today, bs_today = ktm_today_ad_and_bs()
        self.date_edit = QDateEdit(QDate(ad_today.year, ad_today.month, ad_today.day))
        self.date_edit.setDisplayFormat("dd MMM yyyy")
        self.date_edit.setMinimumWidth(122)
        self.date_edit.setCalendarPopup(True)
        self.date_edit.dateChanged.connect(self._on_date_changed)
        self.bs_badge = QLabel(f"BS {bs_today}")
        self.bs_badge.setObjectName("DateBadge")
        header.addSpacing(12)
        header.addWidget(self.date_edit)
        header.addWidget(self.bs_badge)
        header.addStretch(1)

        self.generate_btn = QPushButton("Generate Today's Tasks")
        self.generate_btn.clicked.connect(self._generate_today)
        header.addWidget(self.generate_btn)

        self.add_one_off_btn = QPushButton("Add One-off Task")
        self.add_one_off_btn.setProperty("secondary", True)
        self.add_one_off_btn.clicked.connect(self._add_one_off_task)
        header.addWidget(self.add_one_off_btn)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setProperty("secondary", True)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)
        layout.addLayout(header)

        metrics = QHBoxLayout()
        metrics.setContentsMargins(0, 0, 0, 0)
        metrics.setSpacing(10)
        for key, label in (
            ("total", "TASKS FOR THIS DAY"),
            ("open", "OPEN FOR PICKUP"),
            ("active", "IN PROGRESS"),
            ("done", "COMPLETED"),
        ):
            card = QFrame()
            card.setObjectName("TaskMetricCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(14, 11, 14, 11)
            card_layout.setSpacing(2)
            value = QLabel("0")
            value.setObjectName("TaskMetricValue")
            caption = QLabel(label)
            caption.setObjectName("TaskMetricLabel")
            card_layout.addWidget(value)
            card_layout.addWidget(caption)
            metrics.addWidget(card, 1)
            self._metric_values[key] = value
        layout.addLayout(metrics)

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
        self.status_label.setObjectName("WorkspaceHint")
        layout.addWidget(self.status_label)

        self.empty_state = QFrame()
        self.empty_state.setProperty("card", True)
        empty_layout = QVBoxLayout(self.empty_state)
        empty_layout.setContentsMargins(20, 23, 20, 23)
        empty_layout.setSpacing(6)
        empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_title = QLabel("No tasks for this day yet")
        self.empty_title.setObjectName("EmptyStateTitle")
        self.empty_hint = QLabel("Choose another date or generate the daily task list.")
        self.empty_hint.setObjectName("EmptyStateHint")
        empty_layout.addWidget(self.empty_title, alignment=Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_hint, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty_state, 1)
        self.empty_state.hide()

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Code", "Task", "Client", "Gate", "Priority", "Owner (Shared Visibility)", "Action"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        if hdr is not None:
            hdr.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            hdr.setStretchLastSection(True)
        layout.addWidget(self.table, 1)

        self.apply_permissions()

    def apply_permissions(self) -> None:
        """Show manager-only actions to Admin and Manager roles."""
        can_manage = self.actor.role in {"admin", "manager"}
        self.generate_btn.setVisible(can_manage)
        self.add_one_off_btn.setVisible(can_manage)
        self._can_manage = can_manage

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
        self._metric_values["total"].setText(str(len(self._all_items)))
        self._metric_values["open"].setText(
            str(
                sum(
                    1
                    for task in self._all_items
                    if task.status == "Open" and not task.assigned_to
                )
            )
        )
        self._metric_values["active"].setText(
            str(sum(1 for task in self._all_items if task.status == "InProgress"))
        )
        self._metric_values["done"].setText(
            str(sum(1 for task in self._all_items if task.status == "Done"))
        )
        self.table.setRowCount(len(items))
        self.table.setVisible(bool(items))
        self.empty_state.setVisible(not items)
        if not items:
            titles = {
                "all": "No tasks for this day yet",
                "open": "The open pool is clear",
                "mine": "No tasks assigned to you",
                "others": "No tasks picked by teammates",
                "done": "No completed tasks yet",
            }
            self.empty_title.setText(titles.get(self._scope, "No tasks found"))
            self.empty_hint.setText(
                "Choose another date or generate the daily task list."
                if self._scope == "all"
                else "Try another task filter or choose a different date."
            )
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

            priority_item = self.table.item(r, 4)
            if priority_item is not None:
                priority_colors = {
                    "urgent": "#BF3F4C",
                    "high": "#B96424",
                    "medium": "#9A741B",
                    "low": "#718096",
                }
                priority_item.setForeground(
                    QColor(priority_colors.get(task.priority.lower(), "#52637B"))
                )
                priority_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            owner_item = self.table.item(r, 5)
            if owner_item is not None:
                owner_color = "#28815A" if task.assigned_to is None else "#52637B"
                owner_item.setForeground(QColor(owner_color))

            action_wrap = QWidget()
            action_layout = QHBoxLayout(action_wrap)
            action_layout.setContentsMargins(4, 0, 4, 0)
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

            if self._can_manage and task.status not in {"Done", "Cancelled"}:
                assign_label = "Reassign" if task.assigned_to is not None else "Assign"
                assign_btn = QPushButton(assign_label)
                assign_btn.setProperty("secondary", True)
                assign_btn.clicked.connect(lambda _c=False, t=task: self._assign_task(t))
                action_layout.addWidget(assign_btn)

            if task.gate != "general":
                check_btn = QPushButton("Check")
                check_btn.setProperty("secondary", True)
                check_btn.clicked.connect(lambda _c=False, t=task: self.open_in_checker.emit(t))
                action_layout.addWidget(check_btn)

            if task.assigned_to == self.actor.id or self.actor.role in {"admin", "manager"}:
                comments_btn = QPushButton("Comments")
                comments_btn.setProperty("secondary", True)
                comments_btn.clicked.connect(lambda _c=False, t=task: self._open_comments(t))
                action_layout.addWidget(comments_btn)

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

        self.status_label.setText(
            f"Showing {len(items)} of {len(self._all_items)} task(s) · "
            "Shared ownership updates with the team."
        )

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

    def _add_one_off_task(self) -> None:
        """Let a manager add a non-recurring catalogue item to the selected date."""
        run_in_background(
            self.task_service.list_master_tasks,
            active_only=True,
            on_success=self._show_one_off_task_picker,
            on_error=self._show_warning,
        )

    def _show_one_off_task_picker(self, templates: list[MasterTaskDTO]) -> None:
        one_off_tasks = [task for task in templates if task.recurrence == "none"]
        if not one_off_tasks:
            QMessageBox.information(
                self,
                "No one-off Master Tasks",
                "Add an active Master Task with recurrence set to None before scheduling it here.",
            )
            return

        labels = [
            f"{task.code} · {task.title} · {task.client_code or 'Firm-wide'}"
            for task in one_off_tasks
        ]
        selected, accepted = QInputDialog.getItem(
            self,
            "Add One-off Task",
            f"Choose catalogue work for {self.selected_date().isoformat()}:",
            labels,
            0,
            False,
        )
        if not accepted:
            return
        master_task = one_off_tasks[labels.index(selected)]

        run_in_background(
            self.task_service.create_daily_task_from_master,
            self.actor,
            master_task.id,
            self.selected_date(),
            on_success=lambda task: self._on_one_off_task_added(task),
            on_error=self._show_warning,
        )

    def _on_one_off_task_added(self, task: DailyTaskDTO) -> None:
        self.status_label.setText(f"{task.task_code} is on the selected day's task board.")
        self.refresh()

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

    def _open_comments(self, task: DailyTaskDTO) -> None:
        """Open append-only comments for an assigned task or manager-visible task."""
        dialog = TaskCommentsDialog(self.task_service, self.actor, task, self)
        dialog.exec()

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

    def _assign_task(self, task: DailyTaskDTO) -> None:
        """Load active staff, then let a manager assign or reassign this dated task."""
        if self._staff is not None:
            self._show_assignment_dialog(task, self._staff)
            return

        run_in_background(
            self.task_service.list_staff,
            on_success=lambda staff: self._cache_staff_and_assign(task, staff),
            on_error=self._show_warning,
        )

    def _cache_staff_and_assign(
        self, task: DailyTaskDTO, staff: list[UserProfileDTO]
    ) -> None:
        self._staff = staff
        self._show_assignment_dialog(task, staff)

    def _show_assignment_dialog(
        self, task: DailyTaskDTO, staff: list[UserProfileDTO]
    ) -> None:
        if not staff:
            QMessageBox.information(self, "No active staff", "There are no active staff to assign.")
            return

        base_labels = [f"{member.full_name} · {member.role.title()}" for member in staff]
        labels = [
            f"{label} · {member.email}" if base_labels.count(label) > 1 else label
            for label, member in zip(base_labels, staff, strict=True)
        ]
        current_index = next(
            (index for index, member in enumerate(staff) if member.id == task.assigned_to),
            0,
        )
        selected, accepted = QInputDialog.getItem(
            self,
            "Assign Daily Task",
            f"Choose an assignee for {task.task_code} · {task.title}:",
            labels,
            current_index,
            False,
        )
        if not accepted:
            return

        assignee = staff[labels.index(selected)]
        if assignee.id == task.assigned_to:
            return

        reason = ""
        if task.assigned_to is not None:
            reason, accepted = QInputDialog.getText(
                self,
                "Reassignment reason",
                f"Why is {task.task_code} moving to {assignee.full_name}?",
            )
            if not accepted:
                return
            if not reason.strip():
                QMessageBox.warning(
                    self,
                    "Reason required",
                    "Enter a reason before changing the task owner.",
                )
                return

        run_in_background(
            self.task_service.assign_task,
            self.actor,
            task.id,
            assignee.id,
            reason.strip(),
            on_success=lambda _task: self.refresh(),
            on_error=self._show_warning,
        )
