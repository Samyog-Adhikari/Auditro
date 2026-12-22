"""BS compliance deadline calendar backed only by firm-configured dates."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from auditro.data.dtos import ClientDTO, ComplianceDeadlineDTO, UserProfileDTO
from auditro.services.client_service import ClientService
from auditro.services.compliance_service import ComplianceService
from auditro.ui.workers import run_in_background


class _DeadlineDialog(QDialog):
    """Collect one approved client obligation without deriving a due date."""

    def __init__(self, clients: list[ClientDTO], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Firm-Approved Deadline")
        form = QFormLayout(self)
        self.client_combo = QComboBox()
        for client in clients:
            self.client_combo.addItem(f"{client.code} — {client.legal_name}", client.id)
        self.obligation_combo = QComboBox()
        self.obligation_combo.addItems(["VAT", "TDS", "Payroll"])
        self.period_input = QLineEdit()
        self.period_input.setPlaceholderText("2083-01")
        self.due_date_input = QLineEdit()
        self.due_date_input.setPlaceholderText("2083-02-25")
        self.source_input = QLineEdit()
        self.source_input.setPlaceholderText("Circular / firm policy reference")
        form.addRow("Client", self.client_combo)
        form.addRow("Obligation", self.obligation_combo)
        form.addRow("Period (BS)", self.period_input)
        form.addRow("Due date (BS)", self.due_date_input)
        form.addRow("Approved source", self.source_input)
        form.addRow(
            QLabel("Dates are entered by the firm; Auditro does not calculate tax deadlines.")
        )
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class ComplianceCalendarView(QWidget):
    """Show client due dates in BS and let authorized staff mark work complete."""

    def __init__(
        self,
        service: ComplianceService,
        client_service: ClientService,
        actor: UserProfileDTO,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.client_service = client_service
        self.actor = actor
        self._deadlines: list[ComplianceDeadlineDTO] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        top = QHBoxLayout()
        title = QLabel("Compliance Deadline Calendar")
        title.setObjectName("ViewTitle")
        top.addWidget(title)
        top.addStretch(1)
        self.state_filter = QComboBox()
        self.state_filter.addItems(["All statuses", "Due soon", "Due", "Overdue", "Done"])
        self.state_filter.currentIndexChanged.connect(self._render_deadlines)
        top.addWidget(self.state_filter)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setProperty("secondary", True)
        self.refresh_btn.clicked.connect(self.refresh)
        top.addWidget(self.refresh_btn)
        self.add_btn = QPushButton("Add Approved Deadline")
        self.add_btn.setVisible(actor.role in {"admin", "partner"})
        self.add_btn.clicked.connect(self._load_clients_for_dialog)
        top.addWidget(self.add_btn)
        self.done_btn = QPushButton("Mark Done")
        self.done_btn.setProperty("secondary", True)
        self.done_btn.setEnabled(False)
        self.done_btn.clicked.connect(self._mark_done)
        top.addWidget(self.done_btn)
        layout.addLayout(top)

        self.help_label = QLabel(
            "VAT, TDS, and payroll dates appear only after an Admin or Partner "
            "enters an approved date."
        )
        self.help_label.setProperty("card", True)
        layout.addWidget(self.help_label)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            [
                "Client",
                "Obligation",
                "Period (BS)",
                "Due (BS)",
                "Status",
                "Owner",
                "Approved source",
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self.table, 1)
        self.refresh()

    def refresh(self) -> None:
        self.refresh_btn.setEnabled(False)

        def _on_ok(value: object) -> None:
            self.refresh_btn.setEnabled(True)
            if isinstance(value, list):
                self._deadlines = value
                self._render_deadlines()

        def _on_error(_code: str, message: str) -> None:
            self.refresh_btn.setEnabled(True)
            self.help_label.setText(f"Could not load compliance deadlines: {message}")

        run_in_background(self.service.list_deadlines, on_success=_on_ok, on_error=_on_error)

    def _render_deadlines(self) -> None:
        selected_state = self.state_filter.currentText().casefold()
        values = [
            deadline
            for deadline in self._deadlines
            if selected_state == "all statuses"
            or deadline.due_state == selected_state
        ]
        self.table.setRowCount(len(values))
        for row, deadline in enumerate(values):
            cells = (
                f"{deadline.client_code} — {deadline.client_name}",
                deadline.obligation,
                deadline.period_bs,
                deadline.due_date_bs,
                deadline.due_state.title(),
                deadline.owner_name or "Unassigned",
                deadline.source_note,
            )
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(256, deadline.id)
                self.table.setItem(row, column, item)
        self._on_selection_changed()

    def _selected_deadline(self) -> ComplianceDeadlineDTO | None:
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            return None
        row = selected[0].row()
        if not 0 <= row < self.table.rowCount():
            return None
        cell = self.table.item(row, 0)
        identity = cell.data(256) if cell is not None else None
        return next((item for item in self._deadlines if item.id == identity), None)

    def _on_selection_changed(self) -> None:
        item = self._selected_deadline()
        self.done_btn.setEnabled(item is not None and item.status == "pending")

    def _load_clients_for_dialog(self) -> None:
        self.add_btn.setEnabled(False)

        def _on_ok(value: object) -> None:
            self.add_btn.setEnabled(True)
            if not isinstance(value, list) or not value:
                QMessageBox.information(self, "No Clients", "No active clients are available.")
                return
            self._open_deadline_dialog(value)

        def _on_error(_code: str, message: str) -> None:
            self.add_btn.setEnabled(True)
            QMessageBox.warning(self, "Clients Unavailable", message)

        run_in_background(
            lambda: self.client_service.list_clients(active_only=True),
            on_success=_on_ok,
            on_error=_on_error,
        )

    def _open_deadline_dialog(self, clients: list[ClientDTO]) -> None:
        dialog = _DeadlineDialog(clients, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        client_id = str(dialog.client_combo.currentData() or "")
        obligation = dialog.obligation_combo.currentText()
        period_bs = dialog.period_input.text().strip()
        due_date_bs = dialog.due_date_input.text().strip()
        source_note = dialog.source_input.text().strip()
        self.add_btn.setEnabled(False)

        def _on_ok(_value: object) -> None:
            self.add_btn.setEnabled(True)
            self.refresh()

        def _on_error(_code: str, message: str) -> None:
            self.add_btn.setEnabled(True)
            QMessageBox.warning(self, "Deadline Not Saved", message)

        run_in_background(
            lambda: self.service.create_deadline(
                self.actor,
                client_id=client_id,
                obligation=obligation,
                period_bs=period_bs,
                due_date_bs=due_date_bs,
                source_note=source_note,
            ),
            on_success=_on_ok,
            on_error=_on_error,
        )

    def _mark_done(self) -> None:
        selected = self._selected_deadline()
        if selected is None:
            return
        reason, accepted = QInputDialog.getText(
            self,
            "Complete Compliance Deadline",
            "Completion evidence or manager override reason:",
        )
        if not accepted:
            return
        if len(reason.strip()) < 8:
            QMessageBox.warning(
                self,
                "Reason Required",
                "Enter at least eight characters describing the completion or override.",
            )
            return
        self.done_btn.setEnabled(False)

        def _on_ok(_value: object) -> None:
            self.refresh()

        def _on_error(_code: str, message: str) -> None:
            self._on_selection_changed()
            QMessageBox.warning(self, "Deadline Not Updated", message)

        run_in_background(
            lambda: self.service.mark_done(self.actor, selected.id, reason=reason),
            on_success=_on_ok,
            on_error=_on_error,
        )
