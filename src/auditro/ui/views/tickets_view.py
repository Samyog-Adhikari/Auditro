"""PySide6 Gate Tickets queue and detail view."""

from __future__ import annotations

from typing import Literal

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from auditro.core.exceptions import GateError
from auditro.data.dtos import (
    ClientDTO,
    TicketDetailDTO,
    TicketSourceContentDTO,
    TicketSummaryDTO,
    UserProfileDTO,
)
from auditro.services.ai_advisor import AdvisoryRequest, AdvisoryResponse, AIAdvisorService
from auditro.services.approval_service import ApprovalService
from auditro.services.client_service import ClientService
from auditro.services.drive_service import DriveService
from auditro.services.ticket_service import TicketService
from auditro.ui.views.verify_view import VerificationItem, VerifyView
from auditro.ui.workers import run_in_background


class TicketsView(QWidget):
    """Displays Quality Gate ticket queue and selected round findings."""

    notification_requested = Signal(str, str, str)
    resubmit_requested = Signal(str, str, str)

    def __init__(
        self,
        ticket_service: TicketService,
        actor: UserProfileDTO,
        client_service: ClientService | None = None,
        approval_service: ApprovalService | None = None,
        ai_advisor: AIAdvisorService | None = None,
        parent: QWidget | None = None,
        *,
        drive_service: DriveService | None = None,
    ) -> None:
        super().__init__(parent)
        self.ticket_service = ticket_service
        self.client_service = client_service
        self.approval_service = approval_service
        self.ai_advisor = ai_advisor or AIAdvisorService()
        self.drive_service = drive_service
        self.actor = actor
        self._tickets: list[TicketSummaryDTO] = []
        self._pending_ticket_id: str | None = None
        self._selected: TicketSummaryDTO | None = None
        self._selected_detail: TicketDetailDTO | None = None
        self._clients: list[ClientDTO] = []
        self._advisory_dialog: QDialog | None = None
        self._verification_dialog: QDialog | None = None
        self._verification_views: list[VerifyView] = []
        self._verification_save_button: QPushButton | None = None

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
            [
                "All",
                "Unrouted",
                "ReadyForApproval",
                "Failed",
                "NeedsVerification",
                "Approved",
                "Returned",
            ]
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
        self.approval_path_label = QLabel("Approval path: —")
        self.approval_path_label.setObjectName("WorkspaceHint")
        self.approval_path_label.setWordWrap(True)
        detail_lay.addWidget(self.approval_path_label)
        self.drive_revision_label = QLabel("Drive source revision: —")
        self.drive_revision_label.setObjectName("WorkspaceHint")
        self.drive_revision_label.setWordWrap(True)
        detail_lay.addWidget(self.drive_revision_label)
        self.ai_status_label = QLabel(
            "AI Advisory is optional and disabled until enabled in Settings."
        )
        self.ai_status_label.setObjectName("WorkspaceHint")
        self.ai_status_label.setWordWrap(True)
        detail_lay.addWidget(self.ai_status_label)

        actions = QHBoxLayout()
        self.ai_advisory_btn = QPushButton("AI Advisory")
        self.ai_advisory_btn.setProperty("secondary", True)
        self.ai_advisory_btn.setEnabled(False)
        self.ai_advisory_btn.clicked.connect(self._request_ai_advice)
        actions.addWidget(self.ai_advisory_btn)

        self.verify_fields_btn = QPushButton("Verify OCR Fields")
        self.verify_fields_btn.setProperty("secondary", True)
        self.verify_fields_btn.setEnabled(False)
        self.verify_fields_btn.clicked.connect(self._open_ocr_verification)
        actions.addWidget(self.verify_fields_btn)
        self.resubmit_btn = QPushButton("Resubmit Corrected File")
        self.resubmit_btn.setProperty("secondary", True)
        self.resubmit_btn.setEnabled(False)
        self.resubmit_btn.clicked.connect(self._request_resubmission)
        actions.addWidget(self.resubmit_btn)

        self.drive_revision_btn = QPushButton("Check Drive Revision")
        self.drive_revision_btn.setProperty("secondary", True)
        self.drive_revision_btn.setEnabled(False)
        self.drive_revision_btn.clicked.connect(self._check_drive_revision)
        actions.addWidget(self.drive_revision_btn)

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
        self.findings_table.setHorizontalHeaderLabels(["Rule ID", "Severity", "Diff", "Message"])
        self.findings_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.findings_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.findings_table.verticalHeader().setVisible(False)
        detail_lay.addWidget(self.findings_table, 1)

        # Unrouted routing bar (shown when ticket.status == 'Unrouted')
        self.route_bar = QHBoxLayout()
        self.route_label = QLabel("Route to client and gate:")
        self.route_gate_combo = QComboBox()
        self.route_gate_combo.addItem("bill")
        self.route_client_combo = QComboBox()
        self.route_client_combo.setMinimumWidth(180)
        self.route_client_combo.addItem("Choose client...", None)
        self.route_btn = QPushButton("Route Ticket")
        self.route_btn.setEnabled(False)
        self.route_btn.clicked.connect(self._route_selected_ticket)
        self.route_bar.addWidget(self.route_label)
        self.route_bar.addWidget(self.route_client_combo)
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
        self._load_route_clients()

    def _load_route_clients(self) -> None:
        if self.client_service is None:
            return

        def _on_ok(clients: list[ClientDTO]) -> None:
            self._clients = clients
            self.route_client_combo.clear()
            self.route_client_combo.addItem("Choose client...", None)
            for client in clients:
                self.route_client_combo.addItem(f"{client.code} · {client.legal_name}", client.id)
            if self._selected is not None and self._selected.status == "Unrouted":
                current = self.route_client_combo.findData(self._selected.client_id)
                if current >= 0:
                    self.route_client_combo.setCurrentIndex(current)
            self.route_btn.setEnabled(
                self._selected is not None and self._selected.status == "Unrouted" and bool(clients)
            )
            self._update_drive_revision_available()

        def _on_error(_code: str, message: str) -> None:
            self.detail_header.setText(f"Could not load route clients: {message}")

        run_in_background(
            self.client_service.list_clients,
            active_only=True,
            on_success=_on_ok,
            on_error=_on_error,
        )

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
        previous = {ticket.id: ticket for ticket in self._tickets}
        for ticket in items:
            old = previous.get(ticket.id)
            if (
                ticket.submitted_by == self.actor.id
                and ticket.status in {"Returned", "ReturnedBySenior"}
                and old is not None
                and old.status not in {"Returned", "ReturnedBySenior"}
            ):
                self.notification_requested.emit(
                    "tickets", ticket.id, f"Ticket returned: {ticket.ticket_no}"
                )
        self._selected = None
        self.route_container.hide()
        self.approve_btn.setEnabled(False)
        self.return_btn.setEnabled(False)
        self.release_btn.setEnabled(False)
        self.detail_header.setText("Select a ticket to inspect findings.")
        self._tickets = items
        self.queue_table.setRowCount(len(items))
        for row, t in enumerate(items):
            self.queue_table.setItem(row, 0, QTableWidgetItem(t.ticket_no))
            self.queue_table.setItem(row, 1, QTableWidgetItem(t.client_code or "-"))
            self.queue_table.setItem(row, 2, QTableWidgetItem(f"#{t.gate}"))
            self.queue_table.setItem(row, 3, QTableWidgetItem(t.status))
            self.queue_table.setItem(row, 4, QTableWidgetItem(str(t.current_round)))
            self.queue_table.setItem(row, 5, QTableWidgetItem(t.submitted_by_name))
        if self._pending_ticket_id:
            target = next(
                (row for row, ticket in enumerate(items) if ticket.id == self._pending_ticket_id),
                None,
            )
            self._pending_ticket_id = None
            if target is not None:
                self.queue_table.selectRow(target)

    def open_ticket(self, ticket_id: str) -> None:
        """Navigate to one RLS-visible ticket returned by global search."""
        self._pending_ticket_id = ticket_id
        if self.status_filter.currentText() != "All":
            self.status_filter.setCurrentText("All")
        else:
            self.refresh()

    def _on_select(self) -> None:
        rows = self.queue_table.selectionModel().selectedRows()
        if not rows:
            self._selected = None
            self._selected_detail = None
            self.ai_advisory_btn.setEnabled(False)
            self.verify_fields_btn.setEnabled(False)
            self.resubmit_btn.setEnabled(False)
            self.approval_path_label.setText("Approval path: —")
            self.approve_btn.setEnabled(False)
            self.return_btn.setEnabled(False)
            self.release_btn.setEnabled(False)
            self.route_container.hide()
            self.route_btn.setEnabled(False)
            self.drive_revision_btn.setEnabled(False)
            self.drive_revision_label.setText("Drive source revision: —")
            return
        idx = rows[0].row()
        if not (0 <= idx < len(self._tickets)):
            return
        ticket = self._tickets[idx]
        self._selected = ticket
        self._selected_detail = None
        self.ai_advisory_btn.setEnabled(False)
        self.verify_fields_btn.setEnabled(False)
        self.approve_btn.setEnabled(False)
        self.approval_path_label.setText("Approval path: Loading ticket details…")
        may_resubmit = ticket.status not in {"Unrouted", "Approved", "Released", "Cancelled"}
        may_resubmit = may_resubmit and bool(ticket.client_id)
        may_resubmit = may_resubmit and (
            ticket.submitted_by == self.actor.id
            or self.actor.role in {"senior", "manager", "partner", "admin"}
        )
        self.resubmit_btn.setEnabled(may_resubmit)
        self.ai_status_label.setText("Loading ticket details...")
        self.detail_header.setText(
            f"{ticket.ticket_no} | {ticket.client_code or '-'} | Status: {ticket.status}"
        )
        self.return_btn.setEnabled(ticket.status == "ReadyForApproval")
        self.release_btn.setEnabled(ticket.status == "Approved")
        self.route_container.setVisible(ticket.status == "Unrouted")
        self.drive_revision_btn.setEnabled(False)
        self.drive_revision_label.setText("Drive source revision: Loading ticket details…")
        client_index = self.route_client_combo.findData(ticket.client_id)
        self.route_client_combo.setCurrentIndex(client_index if client_index >= 0 else 0)
        self.route_btn.setEnabled(ticket.status == "Unrouted" and bool(self._clients))

        def _on_ok(detail: object) -> None:
            if isinstance(detail, TicketDetailDTO):
                self._selected_detail = detail
                self.ai_advisory_btn.setEnabled(bool(detail.findings))
                source = detail.source_document
                if source is not None and source.drive_file_id:
                    pinned_revision = source.drive_revision_id or "not recorded"
                    self.drive_revision_label.setText(
                        f"Drive source revision pinned for round {ticket.current_round}: "
                        f"{pinned_revision}. Check the current file before review."
                    )
                    self._update_drive_revision_available()
                else:
                    self.drive_revision_label.setText("Drive source revision: not applicable.")
                    self.drive_revision_btn.setEnabled(False)
                self.verify_fields_btn.setEnabled(
                    detail.source_document is not None and bool(detail.extracted_fields)
                )
                if detail.approvals:
                    self.approval_path_label.setText(
                        "Approval path: "
                        + " · ".join(
                            f"{step.step_no}. {step.required_role.title()} — "
                            f"{step.status.title()}"
                            + (f" ({step.approved_by_name})" if step.approved_by_name else "")
                            for step in detail.approvals
                        )
                    )
                    next_step = next(
                        (step for step in detail.approvals if step.status == "pending"), None
                    )
                    self.approve_btn.setEnabled(
                        ticket.status == "ReadyForApproval"
                        and next_step is not None
                        and self.actor.role == next_step.required_role
                        and ticket.submitted_by != self.actor.id
                    )
                else:
                    self.approval_path_label.setText(
                        "Approval path: No server approval plan is available for this round."
                    )
                    self.approve_btn.setEnabled(False)
                self.ai_status_label.setText(
                    "AI Advisory (Info — verify manually). Rule results never change."
                    if self.ai_advisor.is_enabled()
                    else "Optional. Enable AI Advisory in Settings before sending a request."
                )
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
            self.ai_status_label.setText("Ticket details could not be loaded.")
            self.detail_header.setText(f"Error loading detail: {msg}")

        run_in_background(
            lambda: self.ticket_service.get_ticket_detail(ticket.id),
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _update_drive_revision_available(self) -> None:
        ticket = self._selected
        detail = self._selected_detail
        document = detail.source_document if detail is not None else None
        client = next(
            (item for item in self._clients if ticket is not None and item.id == ticket.client_id),
            None,
        )
        available = (
            self.drive_service is not None
            and ticket is not None
            and document is not None
            and bool(document.drive_file_id)
            and client is not None
            and bool(client.drive_folder_id)
            and self.actor is not None
            and self.drive_service.is_linked(self.actor.email)
        )
        self.drive_revision_btn.setEnabled(available)

    def _check_drive_revision(self) -> None:
        ticket = self._selected
        detail = self._selected_detail
        drive_service = self.drive_service
        document = detail.source_document if detail is not None else None
        client = next(
            (item for item in self._clients if ticket is not None and item.id == ticket.client_id),
            None,
        )
        if (
            ticket is None
            or document is None
            or not document.drive_file_id
            or client is None
            or not client.drive_folder_id
            or drive_service is None
        ):
            return

        file_id = document.drive_file_id
        self.drive_revision_btn.setEnabled(False)
        self.drive_revision_label.setText("Checking client-folder access and current revision…")

        def _work() -> tuple[bool, str | None, str | None, bool, str]:
            link = f"https://drive.google.com/file/d/{file_id}/view"
            try:
                current = drive_service.resolve_client_file(
                    drive_link=link,
                    client_folder_id=client.drive_folder_id,
                    user_email=self.actor.email,
                )
            except GateError as exc:
                access_result = "denied" if exc.code.startswith("DRIVE_ACCESS") or (
                    exc.code == "DRIVE_WRONG_CLIENT"
                ) else "unavailable"
                audited = self.ticket_service.log_drive_access_event(
                    file_id=file_id,
                    action="revision_check",
                    result=access_result,
                    client_id=client.id,
                    ticket_id=ticket.id,
                )
                return False, document.drive_revision_id, None, audited, exc.message

            changed = (
                not document.drive_revision_id
                or current.revision_id != document.drive_revision_id
                or (
                    document.drive_md5 is not None
                    and current.md5_checksum != document.drive_md5
                )
            )
            audited = self.ticket_service.log_drive_access_event(
                file_id=file_id,
                action="revision_check",
                result="changed" if changed else "allowed",
                client_id=client.id,
                ticket_id=ticket.id,
            )
            return changed, document.drive_revision_id, current.revision_id, audited, ""

        def _on_ok(value: object) -> None:
            if self._selected is None or self._selected.id != ticket.id:
                return
            self._update_drive_revision_available()
            if not isinstance(value, tuple) or len(value) != 5:
                self.drive_revision_label.setText("Drive source revision could not be checked.")
                return
            changed, pinned, current, audited, error = value
            if error:
                self.drive_revision_label.setText(
                    f"Could not confirm the saved Drive source: {error}. "
                    + ("Access attempt logged." if audited else "Audit event could not be synced.")
                )
            elif changed:
                self.drive_revision_label.setText(
                    f"Warning: Drive source changed since round {ticket.current_round} "
                    f"(saved {pinned or 'unknown'}, current {current or 'unknown'}). "
                    "Run the gate again before approving this work. "
                    + ("Change logged." if audited else "Audit event could not be synced.")
                )
            else:
                self.drive_revision_label.setText(
                    f"Drive source matches the saved revision {current}. "
                    + ("Check logged." if audited else "Audit event could not be synced.")
                )

        def _on_error(_code: str, message: str) -> None:
            self._update_drive_revision_available()
            self.drive_revision_label.setText(f"Drive revision check failed: {message}")

        run_in_background(_work, on_success=_on_ok, on_error=_on_error)

    def _request_resubmission(self) -> None:
        ticket = self._selected
        if ticket is None or not ticket.client_id:
            return
        self.resubmit_requested.emit(ticket.id, ticket.client_id, ticket.gate)

    def _open_ocr_verification(self) -> None:
        ticket = self._selected
        detail = self._selected_detail
        if ticket is None or detail is None or not detail.extracted_fields:
            return
        self.verify_fields_btn.setDisabled(True)
        self.ai_status_label.setText("Loading the saved source and OCR evidence...")

        def _on_ok(content: object) -> None:
            if not isinstance(content, TicketSourceContentDTO):
                self.verify_fields_btn.setEnabled(True)
                self.ai_status_label.setText("The saved source evidence was unavailable.")
                return
            self._show_ocr_verification(ticket, detail, content)

        def _on_error(_code: str, message: str) -> None:
            self.verify_fields_btn.setEnabled(True)
            self.ai_status_label.setText(f"Could not open OCR evidence: {message}")

        run_in_background(
            lambda: self.ticket_service.get_ticket_source_content(ticket.id, ticket.current_round),
            on_success=_on_ok,
            on_error=_on_error,
        )

    def _show_ocr_verification(
        self,
        ticket: TicketSummaryDTO,
        detail: TicketDetailDTO,
        content: TicketSourceContentDTO,
    ) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Verify OCR · {ticket.ticket_no}")
        dialog.setMinimumSize(1000, 680)
        layout = QVBoxLayout(dialog)
        hint = QLabel(
            f"Source: {content.document.filename}. "
            "Corrections are rechecked by the deterministic gate."
        )
        hint.setWordWrap(True)
        hint.setProperty("card", True)
        layout.addWidget(hint)

        tabs = QTabWidget()
        pages = {page.page_no: page for page in content.ocr_pages}
        grouped: dict[int, list[VerificationItem]] = {}
        for field in detail.extracted_fields:
            grouped.setdefault(field.page_no, []).append(
                VerificationItem(
                    field=field.field,
                    label=field.field.replace(".", " · "),
                    value_ocr=field.value_ocr or field.value_final,
                    value_final=field.value_final,
                    page_no=field.page_no,
                    bbox=field.bbox,
                    confidence=field.confidence,
                    status=field.status,
                )
            )
        for page_no in sorted(grouped):
            page = pages.get(page_no)
            verify_view = VerifyView(dialog)
            verify_view.submit_btn.hide()
            verify_view.load_page(
                grouped[page_no],
                image_bytes=page.image_bytes if page is not None else None,
            )
            self._verification_views.append(verify_view)
            tabs.addTab(verify_view, f"Page {page_no}")
        layout.addWidget(tabs, 1)

        actions = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        save_button = actions.button(QDialogButtonBox.StandardButton.Save)
        if save_button is not None:
            save_button.setText("Recheck and Save Round")
        actions.accepted.connect(lambda: self._save_ocr_corrections(ticket))
        actions.rejected.connect(dialog.reject)
        layout.addWidget(actions)
        self._verification_dialog = dialog
        self._verification_save_button = save_button
        dialog.finished.connect(self._clear_verification_dialog)
        dialog.open()

    def _save_ocr_corrections(self, ticket: TicketSummaryDTO) -> None:
        client_service = self.client_service
        if client_service is None or self.actor is None:
            self.ai_status_label.setText(
                "Client services are unavailable for rechecking this ticket."
            )
            return
        corrections: dict[str, tuple[str, str]] = {}
        for view in self._verification_views:
            corrections.update(view.collect_corrections())
        if not corrections:
            self.ai_status_label.setText("No extracted fields were available for verification.")
            return
        if self._verification_save_button is not None:
            self._verification_save_button.setDisabled(True)
        actor = self.actor

        def _work() -> TicketSummaryDTO:
            clients = client_service.list_clients(q=ticket.client_code or "")
            client = next((item for item in clients if item.id == ticket.client_id), None)
            if client is None:
                raise GateError("The ticket client is not available in your client scope.")
            services = client_service.list_services(client.id)
            return self.ticket_service.verify_ticket_fields(
                actor,
                ticket,
                client=client,
                services=services,
                corrections=corrections,
            )

        def _on_ok(_ticket: object) -> None:
            if self._verification_dialog is not None:
                self._verification_dialog.accept()
            self.ai_status_label.setText("OCR fields rechecked and saved in a new ticket round.")
            self.refresh()

        def _on_error(_code: str, message: str) -> None:
            if self._verification_save_button is not None:
                self._verification_save_button.setDisabled(False)
            QMessageBox.warning(self, "OCR Verification", message)

        run_in_background(_work, on_success=_on_ok, on_error=_on_error)

    def _clear_verification_dialog(self, _result: int) -> None:
        self._verification_dialog = None
        self._verification_save_button = None
        self._verification_views.clear()

    def _request_ai_advice(self) -> None:
        """Send only redacted rule identifiers and severities to the optional advisor."""
        detail = self._selected_detail
        if detail is None or not detail.findings:
            return
        if not self.ai_advisor.is_enabled():
            self.ai_status_label.setText(
                "AI Advisory is off. Save a personal key and opt in from Settings."
            )
            return

        options = ["Summarize findings", "Draft a correction reply"]
        selected, ok = QInputDialog.getItem(
            self,
            "AI Advisory",
            "Choose an advisory action:",
            options,
            0,
            False,
        )
        if not ok:
            return
        task: Literal["summarize_findings", "draft_reply"] = (
            "summarize_findings" if selected == options[0] else "draft_reply"
        )
        rule_lines = [f"- {finding.rule_id}: {finding.severity}" for finding in detail.findings]
        prompt = "Ticket review findings by rule ID and severity:\n" + "\n".join(rule_lines)
        request = AdvisoryRequest(
            task=task,
            prompt_text=prompt,
            redact_terms=(detail.ticket.client_code or "",),
            model=AIAdvisorService.load_model(),
        )
        self.ai_advisory_btn.setDisabled(True)
        self.ai_status_label.setText("Preparing PII-redacted advisory...")

        def _on_ok(response: object) -> None:
            self.ai_advisory_btn.setEnabled(
                bool(self._selected_detail and self._selected_detail.findings)
            )
            if not isinstance(response, AdvisoryResponse) or not response.ok:
                error = (
                    response.error
                    if isinstance(response, AdvisoryResponse)
                    else "Unexpected response."
                )
                self.ai_status_label.setText(
                    f"AI advisory unavailable: {error} Rule results are unchanged."
                )
                return
            self.ai_status_label.setText(
                "AI Advisory (Info — verify manually). Rule results are unchanged."
            )
            self._show_advisory_dialog(response.text)

        def _on_error(_code: str, message: str) -> None:
            self.ai_advisory_btn.setEnabled(
                bool(self._selected_detail and self._selected_detail.findings)
            )
            self.ai_status_label.setText(
                f"AI advisory unavailable: {message} Rule results are unchanged."
            )

        run_in_background(
            self.ai_advisor.advise,
            request,
            on_success=_on_ok,
            on_error=_on_error,
        )

    def _show_advisory_dialog(self, text: str) -> None:
        """Show copyable plain-text advice in a non-blocking, advisory-labeled dialog."""
        dialog = QDialog(self)
        dialog.setWindowTitle("AI Advisory (Info — verify manually)")
        dialog.setMinimumSize(560, 360)
        layout = QVBoxLayout(dialog)
        label = QLabel(
            "AI-generated guidance. Verify it manually; it does not change the gate result."
        )
        label.setWordWrap(True)
        layout.addWidget(label)
        output = QPlainTextEdit()
        output.setReadOnly(True)
        output.setPlainText(text)
        layout.addWidget(output, 1)
        close_btn = QPushButton("Close")
        close_btn.setProperty("secondary", True)
        close_btn.clicked.connect(dialog.close)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(close_btn)
        layout.addLayout(actions)
        self._advisory_dialog = dialog
        dialog.finished.connect(lambda _result: setattr(self, "_advisory_dialog", None))
        dialog.open()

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
            lambda: self._run_ticket_action(ticket, to_status, comment),
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _run_ticket_action(
        self,
        ticket: TicketSummaryDTO,
        to_status: str,
        comment: str | None,
    ) -> None:
        if self.approval_service is None:
            self.ticket_service.transition_ticket(self.actor, ticket, to_status, comment=comment)
            return
        if to_status == "Approved":
            self.approval_service.approve_ticket(self.actor, ticket)
        elif to_status == "Returned":
            self.approval_service.return_ticket(self.actor, ticket, comment=comment or "")
        elif to_status == "Released":
            self.approval_service.release_ticket(self.actor, ticket)

    def _route_selected_ticket(self) -> None:
        ticket = self._selected
        client_id = self.route_client_combo.currentData()
        if ticket is None or not isinstance(client_id, str):
            QMessageBox.information(self, "Choose a client", "Select the client for this ticket.")
            return

        def _on_ok(_ticket: TicketSummaryDTO) -> None:
            self.detail_header.setText("Ticket routed to the selected client and gate.")
            self.refresh()

        def _on_error(_code: str, message: str) -> None:
            QMessageBox.warning(self, "Route Ticket", message)

        run_in_background(
            self.ticket_service.route_unrouted,
            self.actor,
            ticket,
            client_id=client_id,
            gate=self.route_gate_combo.currentText(),
            on_success=_on_ok,
            on_error=_on_error,
        )
