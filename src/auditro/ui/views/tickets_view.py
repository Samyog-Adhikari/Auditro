"""PySide6 Gate Tickets queue and detail view."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from auditro.data.dtos import TicketDetailDTO, TicketSummaryDTO, UserProfileDTO
from auditro.services.ticket_service import TicketService
from auditro.ui.workers import run_in_background


class TicketsView(QWidget):
    """Displays Quality Gate ticket queue and selected round findings."""

    def __init__(
        self,
        ticket_service: TicketService,
        actor: UserProfileDTO,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.ticket_service = ticket_service
        self.actor = actor
        self._tickets: list[TicketSummaryDTO] = []
        self._selected: TicketSummaryDTO | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("Gate Tickets")
        title.setObjectName("ViewTitle")
        top.addWidget(title)
        top.addStretch(1)

        self.status_filter = QComboBox()
        self.status_filter.addItems(
            ["All", "ReadyForApproval", "Failed", "NeedsVerification", "Approved", "Returned"]
        )
        self.status_filter.currentTextChanged.connect(lambda _: self.refresh())
        top.addWidget(self.status_filter)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setProperty("secondary", True)
        self.refresh_btn.clicked.connect(self.refresh)
        top.addWidget(self.refresh_btn)
        layout.addLayout(top)

        splitter = QSplitter()
        self.queue_table = QTableWidget(0, 6)
        self.queue_table.setHorizontalHeaderLabels(
            ["Ticket No", "Client", "Gate", "Status", "Round", "Submitted By"]
        )
        self.queue_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.queue_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.queue_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.queue_table.verticalHeader().setVisible(False)
        self.queue_table.itemSelectionChanged.connect(self._on_select)
        splitter.addWidget(self.queue_table)

        detail_panel = QWidget()
        detail_lay = QVBoxLayout(detail_panel)
        detail_lay.setContentsMargins(8, 0, 0, 0)

        self.detail_header = QLabel("Select a ticket to inspect findings.")
        self.detail_header.setProperty("card", True)
        detail_lay.addWidget(self.detail_header)

        actions = QHBoxLayout()
        is_senior = actor.role in {"senior", "manager", "partner", "admin"}
        self.approve_btn = QPushButton("Approve")
        self.approve_btn.setVisible(is_senior)
        self.approve_btn.setEnabled(False)
        self.approve_btn.clicked.connect(lambda: self._transition("Approved"))
        actions.addWidget(self.approve_btn)

        self.return_btn = QPushButton("Return")
        self.return_btn.setProperty("secondary", True)
        self.return_btn.setVisible(is_senior)
        self.return_btn.setEnabled(False)
        self.return_btn.clicked.connect(lambda: self._transition("Returned"))
        actions.addWidget(self.return_btn)

        self.release_btn = QPushButton("Release")
        self.release_btn.setProperty("secondary", True)
        self.release_btn.setVisible(is_senior)
        self.release_btn.setEnabled(False)
        self.release_btn.clicked.connect(lambda: self._transition("Released"))
        actions.addWidget(self.release_btn)
        actions.addStretch(1)
        detail_lay.addLayout(actions)

        self.findings_table = QTableWidget(0, 4)
        self.findings_table.setHorizontalHeaderLabels(
            ["Rule ID", "Severity", "Diff", "Message"]
        )
        self.findings_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.findings_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.findings_table.verticalHeader().setVisible(False)
        detail_lay.addWidget(self.findings_table, 1)

        # Unrouted routing bar (shown when ticket.status == 'Unrouted')
        self.route_bar = QHBoxLayout()
        self.route_label = QLabel("Unrouted Ticket — Assign Gate:")
        self.route_gate_combo = QComboBox()
        self.route_gate_combo.addItems(["bill", "vat", "tds", "ledger", "bank", "payroll", "itr"])
        self.route_btn = QPushButton("Route Ticket")
        self.route_btn.clicked.connect(lambda: self._transition("Parsed"))
        self.route_bar.addWidget(self.route_label)
        self.route_bar.addWidget(self.route_gate_combo)
        self.route_bar.addWidget(self.route_btn)
        self.route_bar.addStretch(1)
        self.route_container = QWidget()
        self.route_container.setLayout(self.route_bar)
        self.route_container.hide()
        detail_lay.addWidget(self.route_container)

        # Senior "Edits since OCR" audit table
        self.edits_label = QLabel("Edits Since OCR (Senior Audit)")
        self.edits_label.setVisible(is_senior)
        detail_lay.addWidget(self.edits_label)

        self.edits_table = QTableWidget(0, 4)
        self.edits_table.setHorizontalHeaderLabels(
            ["Field", "OCR Value", "Final Value", "Edited By"]
        )
        self.edits_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.edits_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.edits_table.verticalHeader().setVisible(False)
        self.edits_table.setMaximumHeight(140)
        self.edits_table.setVisible(is_senior)
        detail_lay.addWidget(self.edits_table)

        splitter.addWidget(detail_panel)
        splitter.setSizes([520, 480])
        layout.addWidget(splitter, 1)

    def refresh(self) -> None:
        status = self.status_filter.currentText()
        filter_status = None if status == "All" else status

        def _on_ok(res: object) -> None:
            if isinstance(res, list):
                self._populate_queue(res)

        def _on_err(_code: str, msg: str) -> None:
            self.detail_header.setText(f"Failed to load tickets: {msg}")

        run_in_background(
            lambda: self.ticket_service.list_tickets(status=filter_status),
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _populate_queue(self, items: list[TicketSummaryDTO]) -> None:
        self._tickets = items
        self.queue_table.setRowCount(len(items))
        for row, t in enumerate(items):
            self.queue_table.setItem(row, 0, QTableWidgetItem(t.ticket_no))
            self.queue_table.setItem(row, 1, QTableWidgetItem(t.client_code or "-"))
            self.queue_table.setItem(row, 2, QTableWidgetItem(f"#{t.gate}"))
            self.queue_table.setItem(row, 3, QTableWidgetItem(t.status))
            self.queue_table.setItem(row, 4, QTableWidgetItem(str(t.current_round)))
            self.queue_table.setItem(row, 5, QTableWidgetItem(t.submitted_by_name))

    def _on_select(self) -> None:
        rows = self.queue_table.selectionModel().selectedRows()
        if not rows:
            return
        idx = rows[0].row()
        if not (0 <= idx < len(self._tickets)):
            return
        ticket = self._tickets[idx]
        self._selected = ticket
        self.detail_header.setText(
            f"{ticket.ticket_no} | {ticket.client_code or '-'} | Status: {ticket.status}"
        )
        self.approve_btn.setEnabled(ticket.status == "ReadyForApproval")
        self.return_btn.setEnabled(ticket.status == "ReadyForApproval")
        self.release_btn.setEnabled(ticket.status == "Approved")
        self.route_container.setVisible(ticket.status == "Unrouted")

        def _on_ok(detail: object) -> None:
            if isinstance(detail, TicketDetailDTO):
                self.findings_table.setRowCount(len(detail.findings))
                for r, f in enumerate(detail.findings):
                    self.findings_table.setItem(r, 0, QTableWidgetItem(f.rule_id))
                    self.findings_table.setItem(r, 1, QTableWidgetItem(f.severity.upper()))
                    self.findings_table.setItem(r, 2, QTableWidgetItem(f.status_vs_previous))
                    self.findings_table.setItem(r, 3, QTableWidgetItem(f.message))
                self.edits_table.setRowCount(len(detail.ocr_edits))
                for r, ed in enumerate(detail.ocr_edits):
                    self.edits_table.setItem(r, 0, QTableWidgetItem(str(ed.get("field", ""))))
                    self.edits_table.setItem(r, 1, QTableWidgetItem(str(ed.get("ocr_val", ""))))
                    self.edits_table.setItem(r, 2, QTableWidgetItem(str(ed.get("final_val", ""))))
                    self.edits_table.setItem(r, 3, QTableWidgetItem(str(ed.get("edited_by", ""))))

        def _on_err(_code: str, msg: str) -> None:
            self.detail_header.setText(f"Error loading detail: {msg}")

        run_in_background(
            lambda: self.ticket_service.get_ticket_detail(ticket.id),
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _transition(self, to_status: str) -> None:
        if self._selected is None:
            return
        comment: str | None = None
        if to_status == "Returned":
            text, ok = QInputDialog.getText(self, "Return Ticket", "Return comment (required):")
            if not ok or not text.strip():
                return
            comment = text.strip()
        ticket = self._selected

        def _on_ok(_res: object) -> None:
            self.refresh()

        def _on_err(_code: str, msg: str) -> None:
            QMessageBox.warning(self, "Transition Blocked", msg)

        run_in_background(
            lambda: self.ticket_service.transition_ticket(
                self.actor, ticket, to_status, comment=comment
            ),
            on_success=_on_ok,
            on_error=_on_err,
        )
