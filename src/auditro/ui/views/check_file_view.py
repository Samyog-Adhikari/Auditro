"""PySide6 Local Gate Checker view with drag-and-drop, findings table, and O2-O6 export."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from auditro.data.dtos import CheckFileResultDTO, ClientDTO, ClientServiceDTO, UserProfileDTO
from auditro.services.client_service import ClientService
from auditro.services.ticket_service import TicketService
from auditro.ui.workers import run_in_background


class _DropZone(QFrame):
    """Drag-and-drop file target frame."""

    def __init__(self, on_file: object, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_file = on_file
        self.setAcceptDrops(True)
        self.setProperty("card", True)
        self.setObjectName("DropZone")
        self.setMinimumHeight(100)
        lay = QHBoxLayout(self)
        self.label = QLabel(
            "Drop a source document here\nExcel, PDF, image or Word document · or choose Browse"
        )
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.label)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        urls = event.mimeData().urls()
        if urls:
            path = Path(urls[0].toLocalFile())
            if callable(self._on_file):
                self._on_file(path)


class CheckFileView(QWidget):
    """Drag-and-drop Gate file checker with instant findings and O2-O6 export."""

    def __init__(
        self,
        ticket_service: TicketService,
        client_service: ClientService | None = None,
        actor: UserProfileDTO | None = None,
        *,
        initial_clients: list[ClientDTO] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.ticket_service = ticket_service
        self.client_service = client_service
        self.actor = actor
        self._clients: list[ClientDTO] = list(initial_clients or [])
        self._selected_path: Path | None = None
        self._last_result: CheckFileResultDTO | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("Check File (Quality Review Gate)")
        title.setObjectName("ViewTitle")
        top.addWidget(title)
        top.addStretch(1)
        layout.addLayout(top)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Client:"))
        self.client_combo = QComboBox()
        self.client_combo.setMinimumWidth(220)
        controls.addWidget(self.client_combo)

        controls.addWidget(QLabel("Gate:"))
        self.gate_combo = QComboBox()
        self.gate_combo.addItems(["bill"])
        controls.addWidget(self.gate_combo)

        self.browse_btn = QPushButton("Browse...")
        self.browse_btn.setProperty("secondary", True)
        self.browse_btn.clicked.connect(self._browse_file)
        controls.addWidget(self.browse_btn)

        self.run_btn = QPushButton("Run Gate Check")
        self.run_btn.clicked.connect(self._run_selected)
        controls.addWidget(self.run_btn)

        self.export_btn = QPushButton("Export O2-O6...")
        self.export_btn.setProperty("secondary", True)
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self._export_outputs)
        controls.addWidget(self.export_btn)

        self.submit_btn = QPushButton("Submit Ticket")
        self.submit_btn.setEnabled(False)
        self.submit_btn.clicked.connect(self._submit_ticket)
        controls.addWidget(self.submit_btn)
        controls.addStretch(1)
        layout.addLayout(controls)

        self.drop_zone = _DropZone(self.set_selected_file, self)
        layout.addWidget(self.drop_zone)

        self.summary_label = QLabel("No file checked yet.")
        self.summary_label.setProperty("card", True)
        self.summary_label.setText("Drop a file or browse to start a local check.")
        layout.addWidget(self.summary_label)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Rule ID", "Severity", "Location", "Message", "Fix Hint"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)

        self._populate_clients(self._clients)
        if not self._clients and self.client_service is not None:
            self.summary_label.setText("Loading active client profiles...")
            self.refresh_clients()

    def _populate_clients(self, clients: list[ClientDTO]) -> None:
        self._clients = clients
        self.client_combo.clear()
        for c in clients:
            self.client_combo.addItem(f"{c.code} — {c.legal_name}", c)
        if not clients:
            message = (
                "No active clients found"
                if self.client_service is not None
                else "Connect to workspace to load clients"
            )
            self.client_combo.addItem(message)
        self.client_combo.setEnabled(bool(clients))
        self.run_btn.setEnabled(bool(clients))
        if not clients and self.client_service is None:
            self.summary_label.setText(
                "Connect to the firm workspace to load a client profile and run a check."
            )

    def refresh_clients(self) -> None:
        if self.client_service is None:
            return
        svc = self.client_service

        def _on_ok(res: object) -> None:
            if isinstance(res, list):
                self._populate_clients(res)

        def _on_err(_code: str, msg: str) -> None:
            self.summary_label.setText(f"Could not load clients: {msg}")

        run_in_background(
            lambda: svc.list_clients(active_only=True),
            on_success=_on_ok,
            on_error=_on_err,
        )

    def set_selected_file(self, path: Path) -> None:
        self._selected_path = path
        self.drop_zone.label.setText(f"Selected: {path.name}")

    def _browse_file(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Select Submission File",
            "",
            "Excel & Documents (*.xlsx *.pdf *.png *.jpg *.jpeg *.docx)",
        )
        if selected:
            self.set_selected_file(Path(selected))

    def _run_selected(self) -> None:
        if self._selected_path is None:
            QMessageBox.warning(self, "No File", "Please select or drop a file first.")
            return
        self.run_check_for_path(self._selected_path)

    def run_check_for_path(self, path: Path) -> None:
        """Run local gate checks for `path` against the selected client."""
        client = self.client_combo.currentData()
        if not isinstance(client, ClientDTO):
            QMessageBox.warning(self, "No Client", "Please select a client first.")
            return
        self.set_selected_file(path)
        gate = self.gate_combo.currentText() or "bill"
        self.run_btn.setEnabled(False)
        self.summary_label.setText("Running deterministic Gate checks...")

        def _work() -> CheckFileResultDTO:
            services: list[ClientServiceDTO] = []
            if self.client_service is not None:
                services = self.client_service.list_services(client.id)
            return self.ticket_service.check_local_file(
                path,
                client=client,
                services=services,
                gate=gate,
            )

        def _on_ok(res: object) -> None:
            self.run_btn.setEnabled(True)
            if isinstance(res, CheckFileResultDTO):
                self._apply_result(res)

        def _on_err(_code: str, msg: str) -> None:
            self.run_btn.setEnabled(True)
            self.summary_label.setText(f"Check error: {msg}")
            QMessageBox.warning(self, "Check Failed", msg)

        run_in_background(_work, on_success=_on_ok, on_error=_on_err)

    def _apply_result(self, res: CheckFileResultDTO) -> None:
        self._last_result = res
        status = "PASSED" if res.passed else "FAILED"
        self.summary_label.setText(
            f"{status} | Gate #{res.gate} | Client {res.client_code} | "
            f"Blockers: {res.blockers} | Majors: {res.majors} | "
            f"Minors: {res.minors} | Infos: {res.infos}"
        )
        self.table.setRowCount(len(res.findings))
        for row, f in enumerate(res.findings):
            self.table.setItem(row, 0, QTableWidgetItem(f.rule_id))
            self.table.setItem(row, 1, QTableWidgetItem(f.severity.upper()))
            self.table.setItem(row, 2, QTableWidgetItem(str(f.location or "")))
            self.table.setItem(row, 3, QTableWidgetItem(f.message))
            self.table.setItem(row, 4, QTableWidgetItem(f.fix_hint or ""))
        self.export_btn.setEnabled(True)
        self.submit_btn.setEnabled(
            self.ticket_service.repo is not None and self.actor is not None
        )

    def _export_outputs(self) -> None:
        if self._last_result is None:
            return
        folder = QFileDialog.getExistingDirectory(self, "Select Export Folder")
        if not folder:
            return
        self.export_outputs_to_dir(Path(folder))

    def export_outputs_to_dir(self, out_dir: Path) -> dict[str, Path]:
        """Export O2-O6 files for the last check result into `out_dir`."""
        if self._last_result is None:
            return {}
        approver = self.actor.full_name if self.actor else "Local Check"
        outputs = self.ticket_service.export_outputs(
            self._last_result,
            out_dir,
            approver_name=approver,
        )
        self.summary_label.setText(
            f"Exported {', '.join(sorted(outputs.keys()))} to {out_dir}"
        )
        return outputs

    def _submit_ticket(self) -> None:
        if self._last_result is None or self.actor is None:
            return
        client = self.client_combo.currentData()
        if not isinstance(client, ClientDTO):
            return
        res = self._last_result
        actor = self.actor

        def _on_ok(ticket: object) -> None:
            self.summary_label.setText(f"Submitted ticket: {getattr(ticket, 'ticket_no', '')}")

        def _on_err(_code: str, msg: str) -> None:
            QMessageBox.warning(self, "Submit Failed", msg)

        run_in_background(
            lambda: self.ticket_service.submit_local_check(
                actor,
                client_id=client.id,
                result=res,
            ),
            on_success=_on_ok,
            on_error=_on_err,
        )
