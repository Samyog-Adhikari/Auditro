"""PySide6 Master Task List management view (Admin / Manager CRUD, Senior read)."""
from __future__ import annotations

from typing import TypedDict, cast

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from auditro.data.dtos import ClientDTO, MasterTaskDTO, UserProfileDTO
from auditro.services.client_service import ClientService
from auditro.services.task_service import TaskService
from auditro.ui.workers import run_in_background


class _MasterTaskFormValues(TypedDict):
    title: str
    description: str
    client_id: str | None
    gate: str
    priority: str
    recurrence: str
    due_rule: dict[str, object]
    default_assignee_id: str | None
    est_minutes: int


class _MasterTaskDialog(QDialog):
    """Create or edit a recurring Master Task template."""

    def __init__(
        self,
        clients: list[ClientDTO],
        staff: list[UserProfileDTO],
        task: MasterTaskDTO | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.task = task
        self.setWindowTitle("Edit Master Task" if task else "New Master Task")
        self.setMinimumWidth(470)
        layout = QFormLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)

        self.title_input = QLineEdit(task.title if task else "")
        self.title_input.setPlaceholderText("e.g. Monthly sales bill review")
        self.desc_input = QTextEdit()
        self.desc_input.setPlainText(task.description if task else "")
        self.desc_input.setMaximumHeight(82)

        self.client_combo = QComboBox()
        self.client_combo.addItem("Firm-wide task", None)
        for client in clients:
            self.client_combo.addItem(f"{client.code} — {client.legal_name}", client.id)

        self.gate_combo = QComboBox()
        self.gate_combo.addItems(
            ["general", "bill", "vat", "tds", "ledger", "bank", "payroll", "itr", "mail"]
        )
        self.priority_combo = QComboBox()
        self.priority_combo.addItems(["low", "medium", "high", "urgent"])
        self.recurrence_combo = QComboBox()
        self.recurrence_combo.addItems(
            ["daily", "weekly", "monthly", "quarterly", "annual", "none"]
        )
        self.recurrence_combo.currentTextChanged.connect(self._update_schedule_visibility)

        self.schedule_widget = QWidget()
        self.schedule_form = QFormLayout(self.schedule_widget)
        self.schedule_form.setContentsMargins(0, 0, 0, 0)
        self.schedule_form.setSpacing(7)
        self.weekday_combo = QComboBox()
        for day_no, day_name in enumerate(
            ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
            start=1,
        ):
            self.weekday_combo.addItem(day_name, day_no)
        self.month_day_spin = QSpinBox()
        self.month_day_spin.setRange(1, 31)
        self.quarter_month_combo = QComboBox()
        self.quarter_day_spin = QSpinBox()
        self.quarter_day_spin.setRange(1, 31)
        for month_no, label in enumerate(("First", "Second", "Third"), start=1):
            self.quarter_month_combo.addItem(label, month_no)
        self.annual_month_combo = QComboBox()
        for month_no, label in enumerate(
            (
                "January", "February", "March", "April", "May", "June",
                "July", "August", "September", "October", "November", "December",
            ),
            start=1,
        ):
            self.annual_month_combo.addItem(label, month_no)
        self.annual_day_spin = QSpinBox()
        self.annual_day_spin.setRange(1, 31)
        self.schedule_form.addRow("Due weekday", self.weekday_combo)
        self.schedule_form.addRow("Day of month", self.month_day_spin)
        self.schedule_form.addRow("Month of quarter", self.quarter_month_combo)
        self.schedule_form.addRow("Quarter day", self.quarter_day_spin)
        self.schedule_form.addRow("Annual month", self.annual_month_combo)
        self.schedule_form.addRow("Annual day", self.annual_day_spin)

        self.assignee_combo = QComboBox()
        self.assignee_combo.addItem("No default assignee", None)
        for member in staff:
            self.assignee_combo.addItem(f"{member.full_name} · {member.role.title()}", member.id)

        self.est_spin = QSpinBox()
        self.est_spin.setRange(5, 480)
        self.est_spin.setSuffix(" min")

        if task is not None:
            self.gate_combo.setCurrentText(task.gate)
            self.priority_combo.setCurrentText(task.priority)
            self.recurrence_combo.setCurrentText(task.recurrence)
            self.est_spin.setValue(task.est_minutes)
            client_index = self.client_combo.findData(task.client_id)
            assignee_index = self.assignee_combo.findData(task.default_assignee_id)
            if client_index >= 0:
                self.client_combo.setCurrentIndex(client_index)
            if assignee_index >= 0:
                self.assignee_combo.setCurrentIndex(assignee_index)
            due_rule = task.due_rule
            weekday_index = self.weekday_combo.findData(due_rule.get("iso_weekday"))
            quarter_index = self.quarter_month_combo.findData(due_rule.get("month_of_quarter"))
            annual_month_index = self.annual_month_combo.findData(due_rule.get("month"))
            if weekday_index >= 0:
                self.weekday_combo.setCurrentIndex(weekday_index)
            if quarter_index >= 0:
                self.quarter_month_combo.setCurrentIndex(quarter_index)
            if annual_month_index >= 0:
                self.annual_month_combo.setCurrentIndex(annual_month_index)
            month_day = due_rule.get("day_of_month")
            if isinstance(month_day, int):
                self.month_day_spin.setValue(month_day)
                self.quarter_day_spin.setValue(month_day)
                self.annual_day_spin.setValue(month_day)

        layout.addRow("Task title *", self.title_input)
        layout.addRow("Description", self.desc_input)
        layout.addRow("Client", self.client_combo)
        layout.addRow("Gate", self.gate_combo)
        layout.addRow("Priority", self.priority_combo)
        layout.addRow("Recurrence", self.recurrence_combo)
        layout.addRow("Schedule", self.schedule_widget)
        layout.addRow("Default assignee", self.assignee_combo)
        layout.addRow("Estimated effort", self.est_spin)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)
        self._update_schedule_visibility()

    def _update_schedule_visibility(self) -> None:
        recurrence = self.recurrence_combo.currentText()
        for widget, visible in (
            (self.weekday_combo, recurrence == "weekly"),
            (self.month_day_spin, recurrence == "monthly"),
            (self.quarter_month_combo, recurrence == "quarterly"),
            (self.quarter_day_spin, recurrence == "quarterly"),
            (self.annual_month_combo, recurrence == "annual"),
            (self.annual_day_spin, recurrence == "annual"),
        ):
            widget.setVisible(visible)
            label = self.schedule_form.labelForField(widget)
            if label is not None:
                label.setVisible(visible)
        self.schedule_widget.setVisible(recurrence in {"weekly", "monthly", "quarterly", "annual"})

    def values(self) -> _MasterTaskFormValues:
        """Return the validated fields shared by create and update operations."""
        recurrence = self.recurrence_combo.currentText()
        due_rule: dict[str, object] = {}
        if recurrence == "weekly":
            due_rule = {"iso_weekday": self.weekday_combo.currentData()}
        elif recurrence == "monthly":
            due_rule = {"day_of_month": self.month_day_spin.value()}
        elif recurrence == "quarterly":
            due_rule = {
                "month_of_quarter": self.quarter_month_combo.currentData(),
                "day_of_month": self.quarter_day_spin.value(),
            }
        elif recurrence == "annual":
            due_rule = {
                "month": self.annual_month_combo.currentData(),
                "day_of_month": self.annual_day_spin.value(),
            }
        return {
            "title": self.title_input.text().strip(),
            "description": self.desc_input.toPlainText().strip(),
            "client_id": cast(str | None, self.client_combo.currentData()),
            "gate": self.gate_combo.currentText(),
            "priority": self.priority_combo.currentText(),
            "recurrence": recurrence,
            "due_rule": due_rule,
            "default_assignee_id": cast(str | None, self.assignee_combo.currentData()),
            "est_minutes": self.est_spin.value(),
        }


class MasterTasksView(QWidget):
    """Display and manage the complete firm Master Task catalogue."""

    def __init__(
        self,
        task_service: TaskService,
        actor: UserProfileDTO,
        client_service: ClientService | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.task_service = task_service
        self.client_service = client_service
        self.actor = actor
        self._items: list[MasterTaskDTO] = []
        self._clients: list[ClientDTO] = []
        self._staff: list[UserProfileDTO] = []
        self._references_loaded = False
        self._loading_references = False
        self._pending_task: MasterTaskDTO | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(13)

        header = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        title = QLabel("Master Task List")
        title.setObjectName("ViewTitle")
        subtitle = QLabel("The firm's complete work catalogue and recurring task templates.")
        subtitle.setObjectName("WorkspaceHint")
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header.addLayout(title_col)
        header.addStretch(1)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setProperty("secondary", True)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)

        self.add_btn = QPushButton("New Master Task")
        self.add_btn.clicked.connect(self._open_create_dialog)
        header.addWidget(self.add_btn)
        layout.addLayout(header)

        self.status_label = QLabel("Refresh to load the firm task catalogue.")
        self.status_label.setObjectName("WorkspaceHint")
        layout.addWidget(self.status_label)

        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(
            [
                "Code",
                "Master task",
                "Client",
                "Gate",
                "Priority",
                "Recurrence",
                "Default assignee",
                "Status",
                "Actions",
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setDefaultSectionSize(47)
        self.table.verticalHeader().setVisible(False)
        header_view = self.table.horizontalHeader()
        if header_view is not None:
            header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            for column in range(2, 8):
                header_view.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
            header_view.setSectionResizeMode(8, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(8, 190)
        layout.addWidget(self.table, 1)

        self.apply_permissions()

    def apply_permissions(self) -> None:
        """Show template mutations only to managers and administrators."""
        self._can_edit = self.actor.role in {"admin", "manager"}
        self.add_btn.setVisible(self._can_edit)

    def set_items(self, items: list[MasterTaskDTO]) -> None:
        """Populate the task catalogue from a service response."""
        self._items = list(items)
        self.table.setRowCount(len(self._items))
        for row, task in enumerate(self._items):
            values = [
                task.code,
                task.title,
                task.client_code or "Firm-wide",
                f"#{task.gate}",
                task.priority.title(),
                task.recurrence.title(),
                task.default_assignee_name or "Not set",
                "Active" if task.is_active else "Paused",
            ]
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))

            status_item = self.table.item(row, 7)
            if status_item is not None:
                status_item.setForeground(QColor("#28815A" if task.is_active else "#718096"))

            if self._can_edit:
                action_wrap = QWidget()
                action_layout = QHBoxLayout(action_wrap)
                action_layout.setContentsMargins(3, 0, 3, 0)
                action_layout.setSpacing(5)
                edit_btn = QPushButton("Edit")
                edit_btn.setProperty("secondary", True)
                edit_btn.clicked.connect(lambda _checked=False, item=task: self._edit_task(item))
                toggle_label = "Pause" if task.is_active else "Activate"
                toggle_btn = QPushButton(toggle_label)
                toggle_btn.setProperty("secondary", True)
                toggle_btn.clicked.connect(
                    lambda _checked=False, item=task: self._toggle_active(item)
                )
                action_layout.addWidget(edit_btn)
                action_layout.addWidget(toggle_btn)
                self.table.setCellWidget(row, 8, action_wrap)

        active = sum(1 for task in self._items if task.is_active)
        self.status_label.setText(
            f"{len(self._items)} master task(s) · {active} active · "
            "Paused templates stay in the catalogue and can be reactivated."
        )

    def refresh(self) -> None:
        """Load all master templates from Supabase on a background worker."""
        self.refresh_btn.setDisabled(True)
        self.status_label.setText("Loading the firm task catalogue…")

        def _on_ok(items: list[MasterTaskDTO]) -> None:
            self.refresh_btn.setDisabled(False)
            self.set_items(items)

        def _on_err(code: str, message: str) -> None:
            self.refresh_btn.setDisabled(False)
            self.status_label.setText(f"Could not load tasks ({code}): {message}")

        run_in_background(
            self.task_service.list_master_tasks,
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _load_references(self) -> None:
        if self._references_loaded or self._loading_references:
            return
        self._loading_references = True
        self.add_btn.setDisabled(True)
        self.status_label.setText("Loading client and staff choices…")

        def _work() -> tuple[list[ClientDTO], list[UserProfileDTO]]:
            clients = (
                self.client_service.list_clients(active_only=True)
                if self.client_service is not None
                else []
            )
            staff = self.task_service.list_staff()
            return clients, staff

        def _on_ok(result: object) -> None:
            self._loading_references = False
            self.add_btn.setDisabled(False)
            if isinstance(result, tuple) and len(result) == 2:
                clients, staff = result
                self._clients = clients
                self._staff = staff
                self._references_loaded = True
                self.status_label.setText("Client and staff choices are ready.")
                pending_task = self._pending_task
                self._pending_task = None
                self._open_dialog_when_ready(pending_task)

        def _on_error(code: str, message: str) -> None:
            self._loading_references = False
            self.add_btn.setDisabled(False)
            self._pending_task = None
            self.status_label.setText(f"Could not load task options ({code}): {message}")
            QMessageBox.warning(self, "Master Task Options", message)

        run_in_background(_work, on_success=_on_ok, on_error=_on_error)

    def _open_create_dialog(self) -> None:
        self._open_dialog_when_ready(None)

    def _edit_task(self, task: MasterTaskDTO) -> None:
        self._open_dialog_when_ready(task)

    def _open_dialog_when_ready(self, task: MasterTaskDTO | None) -> None:
        if not self._references_loaded:
            self._pending_task = task
            self._load_references()
            return
        dialog = _MasterTaskDialog(self._clients, self._staff, task, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        if not values["title"]:
            QMessageBox.warning(self, "Task title required", "Enter a title for this Master Task.")
            return

        def _on_saved(_result: object) -> None:
            self.status_label.setText("Master Task saved.")
            self.refresh()

        def _on_error(code: str, message: str) -> None:
            self.status_label.setText(f"Could not save Master Task ({code}): {message}")
            QMessageBox.warning(self, "Save Master Task", message)

        if task is None:
            run_in_background(
                lambda: self.task_service.create_master_task(self.actor, **values),
                on_success=_on_saved,
                on_error=_on_error,
            )
        else:
            run_in_background(
                lambda: self.task_service.update_master_task(
                    self.actor, task.id, dict(values)
                ),
                on_success=_on_saved,
                on_error=_on_error,
            )

    def _toggle_active(self, task: MasterTaskDTO) -> None:
        action = "reactivate" if not task.is_active else "pause"
        answer = QMessageBox.question(
            self,
            f"{action.title()} Master Task",
            f"{action.title()} {task.code} · {task.title}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        def _on_saved(_result: object) -> None:
            self.refresh()

        def _on_error(code: str, message: str) -> None:
            QMessageBox.warning(self, "Update Master Task", f"{code}: {message}")

        run_in_background(
            lambda: self.task_service.update_master_task(
                self.actor,
                task.id,
                {"is_active": not task.is_active},
            ),
            on_success=_on_saved,
            on_error=_on_error,
        )
