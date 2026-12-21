"""PySide6 Master Task List management view (Admin / Manager CRUD, Senior read)."""
from __future__ import annotations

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

from auditro.data.dtos import MasterTaskDTO, UserProfileDTO
from auditro.services.task_service import TaskService
from auditro.ui.workers import run_in_background


class _MasterTaskDialog(QDialog):
    """Modal dialog for creating a Master Task template."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Master Task")
        self.setMinimumWidth(420)
        layout = QFormLayout(self)

        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("e.g. Monthly Sales Bill Quality Check")
        self.desc_input = QTextEdit()
        self.desc_input.setMaximumHeight(80)
        self.gate_combo = QComboBox()
        self.gate_combo.addItems(
            ["general", "bill", "vat", "tds", "ledger", "bank", "payroll", "itr", "mail"]
        )
        self.priority_combo = QComboBox()
        self.priority_combo.addItems(["low", "medium", "high", "urgent"])
        self.priority_combo.setCurrentText("medium")
        self.recurrence_combo = QComboBox()
        self.recurrence_combo.addItems(
            ["daily", "weekly", "monthly", "quarterly", "annual", "none"]
        )
        self.est_spin = QSpinBox()
        self.est_spin.setRange(5, 480)
        self.est_spin.setValue(30)

        layout.addRow("Title *", self.title_input)
        layout.addRow("Description", self.desc_input)
        layout.addRow("Gate", self.gate_combo)
        layout.addRow("Priority", self.priority_combo)
        layout.addRow("Recurrence", self.recurrence_combo)
        layout.addRow("Est. Minutes", self.est_spin)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)


class MasterTasksView(QWidget):
    """Displays and manages the Admin Master Task List."""

    def __init__(
        self,
        task_service: TaskService,
        actor: UserProfileDTO,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.task_service = task_service
        self.actor = actor
        self._items: list[MasterTaskDTO] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Master Task List")
        title.setStyleSheet("font-size: 20px; font-weight: 700;")
        header.addWidget(title)
        header.addStretch(1)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setProperty("secondary", True)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)

        self.add_btn = QPushButton("+ New Master Task")
        self.add_btn.clicked.connect(self._open_create_dialog)
        header.addWidget(self.add_btn)
        layout.addLayout(header)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color:#64748B; font-size:12px;")
        layout.addWidget(self.status_label)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Code", "Title", "Client", "Gate", "Priority", "Recurrence", "Status"]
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
        """Show mutation buttons only to Admin/Manager."""
        can_edit = self.actor.role in {"admin", "manager"}
        self.add_btn.setVisible(can_edit)

    def set_items(self, items: list[MasterTaskDTO]) -> None:
        """Populate master tasks table."""
        self._items = list(items)
        self.table.setRowCount(len(self._items))
        for r, item in enumerate(self._items):
            vals = [
                item.code,
                item.title,
                item.client_code or "Firm",
                f"#{item.gate}",
                item.priority.title(),
                item.recurrence.title(),
                "Active" if item.is_active else "Paused",
            ]
            for c, val in enumerate(vals):
                self.table.setItem(r, c, QTableWidgetItem(val))
        self.status_label.setText(f"{len(self._items)} master task(s).")

    def refresh(self) -> None:
        """Load master tasks from Supabase on background thread."""
        self.refresh_btn.setDisabled(True)

        def _on_ok(items: list[MasterTaskDTO]) -> None:
            self.refresh_btn.setDisabled(False)
            self.set_items(items)

        def _on_err(code: str, msg: str) -> None:
            self.refresh_btn.setDisabled(False)
            self.status_label.setText(f"Error ({code}): {msg}")

        run_in_background(
            self.task_service.list_master_tasks,
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _open_create_dialog(self) -> None:
        dlg = _MasterTaskDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        title = dlg.title_input.text().strip()
        if not title:
            QMessageBox.warning(self, "Validation", "Task title is required.")
            return

        def _on_err(code: str, msg: str) -> None:
            QMessageBox.warning(self, code, msg)

        run_in_background(
            self.task_service.create_master_task,
            self.actor,
            title=title,
            description=dlg.desc_input.toPlainText().strip(),
            gate=dlg.gate_combo.currentText(),
            priority=dlg.priority_combo.currentText(),
            recurrence=dlg.recurrence_combo.currentText(),
            est_minutes=dlg.est_spin.value(),
            on_success=lambda _m: self.refresh(),
            on_error=_on_err,
        )
