"""Pending client document tracker with safe reminder drafts and explicit state changes."""

from __future__ import annotations

from PySide6.QtGui import QGuiApplication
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

from auditro.data.dtos import ClientDTO, DocumentRequestDTO, UserProfileDTO
from auditro.services.client_service import ClientService
from auditro.services.document_request_service import DocumentRequestService
from auditro.ui.workers import run_in_background


class _DocumentRequestDialog(QDialog):
    def __init__(self, clients: list[ClientDTO], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Request a Client Document")
        form = QFormLayout(self)
        self.client_combo = QComboBox()
        for client in clients:
            self.client_combo.addItem(f"{client.code} — {client.legal_name}", client)
        self.kind_input = QLineEdit()
        self.kind_input.setPlaceholderText("Bank statement, sales register, ...")
        self.period_input = QLineEdit()
        self.period_input.setPlaceholderText("2083-01 (optional)")
        self.due_date_input = QLineEdit()
        self.due_date_input.setPlaceholderText("2083-02-25 (optional)")
        form.addRow("Client", self.client_combo)
        form.addRow("Document needed", self.kind_input)
        form.addRow("Period (BS)", self.period_input)
        form.addRow("Due date (BS)", self.due_date_input)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class DocumentRequestsView(QWidget):
    """List requested client documents, draft reminders, and record receipt or closure."""

    def __init__(
        self,
        service: DocumentRequestService,
        client_service: ClientService,
        actor: UserProfileDTO,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.client_service = client_service
        self.actor = actor
        self._requests: list[DocumentRequestDTO] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        top = QHBoxLayout()
        title = QLabel("Pending Client Documents")
        title.setObjectName("ViewTitle")
        top.addWidget(title)
        top.addStretch(1)
        self.status_filter = QComboBox()
        self.status_filter.addItems(["Waiting", "Received", "Waived", "Cancelled", "All"])
        self.status_filter.currentIndexChanged.connect(self._render_requests)
        top.addWidget(self.status_filter)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setProperty("secondary", True)
        self.refresh_btn.clicked.connect(self.refresh)
        top.addWidget(self.refresh_btn)
        self.new_btn = QPushButton("New Request")
        self.new_btn.clicked.connect(self._load_clients)
        top.addWidget(self.new_btn)
        self.draft_btn = QPushButton("Copy Reminder Draft")
        self.draft_btn.setProperty("secondary", True)
        self.draft_btn.setEnabled(False)
        self.draft_btn.clicked.connect(self._copy_draft)
        top.addWidget(self.draft_btn)
        self.receive_btn = QPushButton("Mark Received")
        self.receive_btn.setEnabled(False)
        self.receive_btn.clicked.connect(lambda: self._transition("received"))
        top.addWidget(self.receive_btn)
        self.close_request_btn = QPushButton("Waive / Cancel")
        self.close_request_btn.setProperty("secondary", True)
        self.close_request_btn.setEnabled(False)
        self.close_request_btn.clicked.connect(self._choose_close_state)
        top.addWidget(self.close_request_btn)
        layout.addLayout(top)

        self.status_label = QLabel(
            "Reminder drafts stay in Auditro until staff copy them into the "
            "configured company mail workflow."
        )
        self.status_label.setProperty("card", True)
        layout.addWidget(self.status_label)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Client", "Document", "Period (BS)", "Due (BS)", "Owner", "Status", "Created"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(self.table, 1)
        self.refresh()

    def refresh(self) -> None:
        self.refresh_btn.setEnabled(False)

        def _on_ok(value: object) -> None:
            self.refresh_btn.setEnabled(True)
            if isinstance(value, list):
                self._requests = value
                self._render_requests()

        def _on_error(_code: str, message: str) -> None:
            self.refresh_btn.setEnabled(True)
            self.status_label.setText(f"Could not load requests: {message}")

        run_in_background(self.service.list_requests, on_success=_on_ok, on_error=_on_error)

    def _render_requests(self) -> None:
        selected_status = self.status_filter.currentText().casefold()
        values = [
            request
            for request in self._requests
            if selected_status == "all" or request.status == selected_status
        ]
        self.table.setRowCount(len(values))
        for row, request in enumerate(values):
            cells = (
                f"{request.client_code} — {request.client_name}",
                request.document_kind,
                request.period_bs or "—",
                request.due_date_bs or "—",
                request.owner_name or "Unassigned",
                request.status.title(),
                request.created_at.strftime("%Y-%m-%d") if request.created_at else "",
            )
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(256, request.id)
                self.table.setItem(row, column, item)
        self._selection_changed()

    def _selected_request(self) -> DocumentRequestDTO | None:
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            return None
        item = self.table.item(selected[0].row(), 0)
        identity = item.data(256) if item is not None else None
        return next((request for request in self._requests if request.id == identity), None)

    def _selection_changed(self) -> None:
        selected = self._selected_request()
        is_waiting = selected is not None and selected.status == "waiting"
        self.draft_btn.setEnabled(is_waiting)
        self.receive_btn.setEnabled(is_waiting)
        self.close_request_btn.setEnabled(is_waiting)

    def _copy_draft(self) -> None:
        selected = self._selected_request()
        if selected is None or not selected.reminder_draft:
            return
        QGuiApplication.clipboard().setText(selected.reminder_draft)
        self.status_label.setText("Reminder draft copied. Sending remains a separate staff action.")

    def _load_clients(self) -> None:
        self.new_btn.setEnabled(False)

        def _on_ok(value: object) -> None:
            self.new_btn.setEnabled(True)
            if isinstance(value, list) and value:
                self._open_request_dialog(value)
            else:
                QMessageBox.information(self, "No Clients", "No active clients are available.")

        def _on_error(_code: str, message: str) -> None:
            self.new_btn.setEnabled(True)
            QMessageBox.warning(self, "Clients Unavailable", message)

        run_in_background(
            lambda: self.client_service.list_clients(active_only=True),
            on_success=_on_ok,
            on_error=_on_error,
        )

    def _open_request_dialog(self, clients: list[ClientDTO]) -> None:
        dialog = _DocumentRequestDialog(clients, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        client = dialog.client_combo.currentData()
        if not isinstance(client, ClientDTO):
            return
        document_kind = dialog.kind_input.text().strip()
        period_bs = dialog.period_input.text().strip()
        due_date_bs = dialog.due_date_input.text().strip()
        self.new_btn.setEnabled(False)

        def _on_ok(_value: object) -> None:
            self.new_btn.setEnabled(True)
            self.refresh()

        def _on_error(_code: str, message: str) -> None:
            self.new_btn.setEnabled(True)
            QMessageBox.warning(self, "Request Not Saved", message)

        run_in_background(
            lambda: self.service.create_request(
                self.actor,
                client_id=client.id,
                client_name=client.legal_name,
                client_code=client.code,
                document_kind=document_kind,
                period_bs=period_bs,
                due_date_bs=due_date_bs,
            ),
            on_success=_on_ok,
            on_error=_on_error,
        )

    def _choose_close_state(self) -> None:
        state, accepted = QInputDialog.getItem(
            self,
            "Close Document Request",
            "Choose the request outcome:",
            ["waived", "cancelled"],
            0,
            False,
        )
        if accepted:
            self._transition(state)

    def _transition(self, status: str) -> None:
        selected = self._selected_request()
        if selected is None:
            return
        reason = ""
        if status in {"waived", "cancelled"}:
            reason, accepted = QInputDialog.getText(self, "Close Request", f"Reason for {status}:")
            if not accepted:
                return
        self.receive_btn.setEnabled(False)
        self.close_request_btn.setEnabled(False)

        def _on_ok(_value: object) -> None:
            self.refresh()

        def _on_error(_code: str, message: str) -> None:
            self._selection_changed()
            QMessageBox.warning(self, "Request Not Updated", message)

        run_in_background(
            lambda: self.service.transition(
                self.actor,
                selected.id,
                status,  # type: ignore[arg-type]
                reason=reason,
            ),
            on_success=_on_ok,
            on_error=_on_error,
        )
