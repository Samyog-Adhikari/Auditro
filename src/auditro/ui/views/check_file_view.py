"""PySide6 Local Gate Checker view with drag-and-drop, findings table, and O2-O6 export."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from auditro.core.exceptions import GateError
from auditro.data.dtos import (
    CheckFileResultDTO,
    ClientDTO,
    ClientServiceDTO,
    DailyTaskDTO,
    UserProfileDTO,
)
from auditro.pipeline.normalize import normalize_document
from auditro.pipeline.safety import validate_file_safety
from auditro.services.client_service import ClientService
from auditro.services.drive_gate_service import DriveGateCheckResult, DriveGateService
from auditro.services.drive_service import DriveService
from auditro.services.ticket_service import TicketService
from auditro.ui.views.verify_view import VerificationItem, VerifyView
from auditro.ui.workers import run_in_background
from auditro.utils.hashing import sha256_file

_WATCHED_SUFFIXES = frozenset(
    {".xlsx", ".pdf", ".docx", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
)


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
        drive_service: DriveService | None = None,
        initial_clients: list[ClientDTO] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.ticket_service = ticket_service
        self.client_service = client_service
        self.drive_service = drive_service
        self.actor = actor
        self._clients: list[ClientDTO] = list(initial_clients or [])
        self._selected_path: Path | None = None
        self._last_result: CheckFileResultDTO | None = None
        self._last_exported_outputs: dict[str, Path] = {}
        self._uploaded_output_ids: list[str] = []
        self._uploaded_output_names: set[str] = set()
        self._drive_result: DriveGateCheckResult | None = None
        self._resubmission_ticket_id: str | None = None
        self._resubmission_client_id: str | None = None
        self._daily_task_id: str | None = None
        self._daily_task_client_id: str | None = None
        self._daily_task_ticket_id: str | None = None
        self._check_generation = 0
        self._watch_folder: Path | None = None
        self._watch_seen_paths: set[str] = set()
        self._watch_seen_hashes: set[str] = set()
        self._watch_queue: list[Path] = []
        self._watch_worker_running = False
        self._watch_rescan_requested = False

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
        self.client_combo.currentIndexChanged.connect(self._invalidate_client_check)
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

        self.verify_btn = QPushButton("Verify Extracted Fields")
        self.verify_btn.setProperty("secondary", True)
        self.verify_btn.setEnabled(False)
        self.verify_btn.clicked.connect(self._verify_extracted_fields)
        controls.addWidget(self.verify_btn)

        self.watch_next_btn = QPushButton("Load Watched Scan")
        self.watch_next_btn.setProperty("secondary", True)
        self.watch_next_btn.setEnabled(False)
        self.watch_next_btn.clicked.connect(self._load_next_watched_scan)
        controls.addWidget(self.watch_next_btn)

        self.export_btn = QPushButton("Export O2-O6...")
        self.export_btn.setProperty("secondary", True)
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self._export_outputs)
        controls.addWidget(self.export_btn)

        self.upload_outputs_btn = QPushButton("Upload GateOutput")
        self.upload_outputs_btn.setProperty("secondary", True)
        self.upload_outputs_btn.setEnabled(False)
        self.upload_outputs_btn.clicked.connect(self._upload_outputs_to_drive)
        controls.addWidget(self.upload_outputs_btn)

        self.submit_btn = QPushButton("Submit Ticket")
        self.submit_btn.setEnabled(False)
        self.submit_btn.clicked.connect(self._submit_ticket)
        controls.addWidget(self.submit_btn)
        controls.addStretch(1)
        layout.addLayout(controls)

        drive_row = QHBoxLayout()
        drive_row.addWidget(QLabel("Google Drive link:"))
        self.drive_link_input = QLineEdit()
        self.drive_link_input.setPlaceholderText(
            "Paste a file link from the selected client's Drive folder"
        )
        self.drive_link_input.setClearButtonEnabled(True)
        drive_row.addWidget(self.drive_link_input, 1)
        self.drive_check_btn = QPushButton("Check Drive Link")
        self.drive_check_btn.setProperty("secondary", True)
        self.drive_check_btn.setEnabled(self.drive_service is not None)
        self.drive_check_btn.clicked.connect(self._check_drive_link)
        drive_row.addWidget(self.drive_check_btn)
        layout.addLayout(drive_row)

        self.drop_zone = _DropZone(self.set_selected_file, self)
        layout.addWidget(self.drop_zone)

        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._schedule_watch_scan)
        self._watch_debounce = QTimer(self)
        self._watch_debounce.setSingleShot(True)
        self._watch_debounce.setInterval(900)
        self._watch_debounce.timeout.connect(self._scan_watch_folder)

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
        target_client_id = self._daily_task_client_id or self._resubmission_client_id
        if target_client_id is not None:
            target = self._client_index(target_client_id)
            if target >= 0:
                blocker = QSignalBlocker(self.client_combo)
                self.client_combo.setCurrentIndex(target)
                del blocker
        if not clients:
            message = (
                "No active clients found"
                if self.client_service is not None
                else "Connect to workspace to load clients"
            )
            self.client_combo.addItem(message)
        self.client_combo.setEnabled(bool(clients))
        expected_client_missing = (
            target_client_id is not None and self._client_index(target_client_id) < 0
        )
        self.run_btn.setEnabled(bool(clients) and not expected_client_missing)
        if expected_client_missing:
            self.summary_label.setText(
                "The task's client is not available to this signed-in account."
            )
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

    def set_selected_file(self, path: Path, *, preserve_drive_source: bool = False) -> None:
        if not preserve_drive_source:
            self._clear_drive_result()
        self._check_generation += 1
        self._selected_path = path
        self._last_result = None
        self._clear_exported_outputs()
        self.verify_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        self.submit_btn.setEnabled(False)
        self.drop_zone.label.setText(f"Selected: {path.name}")

    def prepare_resubmission(self, ticket_id: str, client_id: str, gate: str) -> None:
        """Prepare Check File to append its result as a round on an existing ticket."""
        self._daily_task_id = None
        self._daily_task_client_id = None
        self._daily_task_ticket_id = None
        self._clear_exported_outputs()
        self._resubmission_ticket_id = ticket_id
        self._resubmission_client_id = client_id
        self._clear_drive_result()
        client_index = self._client_index(client_id)
        if client_index >= 0:
            blocker = QSignalBlocker(self.client_combo)
            self.client_combo.setCurrentIndex(client_index)
            del blocker
        self.run_btn.setEnabled(client_index >= 0)
        gate_index = self.gate_combo.findText(gate)
        if gate_index >= 0:
            self.gate_combo.setCurrentIndex(gate_index)
        self._selected_path = None
        self._last_result = None
        self.verify_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        self.submit_btn.setText("Submit New Round")
        self.submit_btn.setEnabled(False)
        self.drop_zone.label.setText("Choose the corrected file for the next ticket round.")
        self.summary_label.setText("The next successful check will be added to this ticket.")

    def prepare_daily_task(self, task: DailyTaskDTO) -> None:
        """Prepare a task-linked gate submission using its assigned client and gate."""
        if task.gate == "general" or task.client_id is None:
            raise GateError("Only a client gate task can open the Gate checker.")
        self._resubmission_ticket_id = None
        self._resubmission_client_id = None
        self._daily_task_id = task.id
        self._daily_task_client_id = task.client_id
        self._daily_task_ticket_id = task.ticket_id
        self._clear_exported_outputs()
        self._clear_drive_result()
        client_index = self._client_index(task.client_id)
        if client_index >= 0:
            blocker = QSignalBlocker(self.client_combo)
            self.client_combo.setCurrentIndex(client_index)
            del blocker
        self.run_btn.setEnabled(client_index >= 0)
        gate_index = self.gate_combo.findText(task.gate)
        if gate_index >= 0:
            self.gate_combo.setCurrentIndex(gate_index)
        self._selected_path = None
        self._last_result = None
        self.verify_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        self.submit_btn.setText("Submit Task Check")
        self.submit_btn.setEnabled(False)
        self.drop_zone.label.setText("Choose the source file for this assigned gate task.")
        self.summary_label.setText(
            f"Checking {task.task_code} · {task.client_code or 'Client'} · #{task.gate}. "
            "The task will update with the ticket review."
        )

    def _client_index(self, client_id: str) -> int:
        for index in range(self.client_combo.count()):
            item = self.client_combo.itemData(index)
            if isinstance(item, ClientDTO) and item.id == client_id:
                return index
        return -1

    def _clear_drive_result(self) -> None:
        if self._drive_result is not None:
            self._drive_result.temporary_directory.cleanup()
            self._drive_result = None

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        """Remove any temporary Drive download when this Check File view closes."""
        self._clear_drive_result()
        super().closeEvent(event)

    def _check_drive_link(self) -> None:
        link = self.drive_link_input.text().strip()
        client = self.client_combo.currentData()
        actor = self.actor
        if not link:
            QMessageBox.warning(
                self, "Drive Link Required", "Paste a Google Drive file link first."
            )
            return
        if not isinstance(client, ClientDTO) or actor is None:
            QMessageBox.warning(self, "Client Required", "Select a client and sign in first.")
            return
        if self.drive_service is None:
            self.summary_label.setText("Google Drive is not configured in Settings.")
            return
        drive_service = self.drive_service

        self._clear_drive_result()
        self._check_generation += 1
        generation = self._check_generation
        self._last_result = None
        self._selected_path = None
        self.verify_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        self.submit_btn.setEnabled(False)
        self.drive_check_btn.setEnabled(False)
        self.summary_label.setText("Authorizing the client folder and checking the Drive revision…")

        def _work() -> DriveGateCheckResult:
            services = (
                self.client_service.list_services(client.id)
                if self.client_service is not None
                else []
            )
            return DriveGateService(drive_service, self.ticket_service).check_link(
                link,
                client=client,
                user_email=actor.email,
                services=services,
            )

        def _on_ok(value: object) -> None:
            self.drive_check_btn.setEnabled(True)
            if not isinstance(value, DriveGateCheckResult):
                return
            current_client = self.client_combo.currentData()
            if (
                generation != self._check_generation
                or not isinstance(current_client, ClientDTO)
                or current_client.id != client.id
            ):
                value.temporary_directory.cleanup()
                return
            self._drive_result = value
            self._selected_path = value.source_path
            self.drop_zone.label.setText(f"Drive source: {value.metadata.name}")
            self._apply_result(value.result)
            revision = value.metadata.revision_id or "not provided"
            audit_note = (
                "Drive access logged."
                if value.audit_recorded
                else "Drive audit event could not be synced."
            )
            self.summary_label.setText(
                f"{self.summary_label.text()} | Drive revision: {revision} | "
                f"Source and OCR evidence will be stored with the ticket. {audit_note}"
            )

        def _on_error(_code: str, message: str) -> None:
            self.drive_check_btn.setEnabled(True)
            if generation != self._check_generation:
                return
            self.summary_label.setText(f"Drive link check failed: {message}")
            QMessageBox.warning(self, "Drive Link Check Failed", message)

        run_in_background(_work, on_success=_on_ok, on_error=_on_error)

    def set_watch_folder(self, folder: str) -> None:
        """Watch a user-selected scanner folder for new stable files."""
        for existing in self._watcher.directories():
            self._watcher.removePath(existing)
        self._watch_folder = None
        self._watch_seen_paths.clear()
        self._watch_seen_hashes.clear()
        self._watch_queue.clear()
        self._update_watch_button()
        if not folder:
            self.summary_label.setText("Scanner watch folder is off.")
            return

        target = Path(folder).expanduser()
        if not target.is_dir():
            self.summary_label.setText("Scanner watch folder is unavailable.")
            return
        self._watch_folder = target.resolve()
        try:
            self._watch_seen_paths = {
                str(path.resolve()).casefold()
                for path in self._watch_folder.iterdir()
                if path.is_file()
            }
        except OSError as exc:
            self._watch_folder = None
            self.summary_label.setText(f"Could not open scanner watch folder: {exc}")
            return
        if not self._watcher.addPath(str(self._watch_folder)):
            self._watch_folder = None
            self.summary_label.setText("Windows could not watch this scanner folder.")
            return
        self.summary_label.setText(f"Watching scanner folder: {self._watch_folder}")

    def _schedule_watch_scan(self, _path: str) -> None:
        if self._watch_folder is not None:
            self._watch_debounce.start()

    def _scan_watch_folder(self) -> None:
        if self._watch_worker_running:
            self._watch_rescan_requested = True
            return
        if self._watch_folder is None:
            return
        folder = self._watch_folder
        known_paths = set(self._watch_seen_paths)
        self._watch_worker_running = True

        def _on_ok(value: object) -> None:
            self._watch_worker_running = False
            if isinstance(value, list):
                duplicate_found = False
                for item in value:
                    if not isinstance(item, tuple) or len(item) != 2:
                        continue
                    path, file_hash = item
                    if isinstance(path, Path) and isinstance(file_hash, str):
                        key = str(path.resolve()).casefold()
                        if key not in self._watch_seen_paths:
                            self._watch_seen_paths.add(key)
                            if file_hash in self._watch_seen_hashes:
                                duplicate_found = True
                            else:
                                self._watch_seen_hashes.add(file_hash)
                                self._watch_queue.append(path)
                if duplicate_found:
                    self.summary_label.setText(
                        "Ignored a scanner event with a file hash already seen."
                    )
            self._update_watch_button()
            if self._watch_queue and self._selected_path is None:
                self._load_next_watched_scan()
            if self._watch_rescan_requested:
                self._watch_rescan_requested = False
                self._watch_debounce.start()

        def _on_error(_code: str, _message: str) -> None:
            self._watch_worker_running = False
            self._watch_debounce.start()

        run_in_background(
            lambda: _find_stable_scan_files(folder, known_paths),
            on_success=_on_ok,
            on_error=_on_error,
        )

    def _load_next_watched_scan(self) -> None:
        if not self._watch_queue:
            self._update_watch_button()
            return
        path = self._watch_queue.pop(0)
        preserve_drive_source = (
            self._drive_result is not None and self._drive_result.source_path == path
        )
        self.set_selected_file(path, preserve_drive_source=preserve_drive_source)
        self._update_watch_button()
        remaining = len(self._watch_queue)
        if remaining:
            self.summary_label.setText(
                f"New scan selected: {path.name}. {remaining} additional scan(s) are queued."
            )
        else:
            self.summary_label.setText(
                f"New scan selected: {path.name}. Run the Gate check to continue."
            )

    def _update_watch_button(self) -> None:
        count = len(self._watch_queue)
        self.watch_next_btn.setEnabled(count > 0)
        self.watch_next_btn.setText(
            f"Load Watched Scan ({count})" if count else "Load Watched Scan"
        )

    def _browse_file(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Select Submission File",
            "",
            "Supported Documents (*.xlsx *.pdf *.docx *.png *.jpg *.jpeg *.tif *.tiff "
            "*.bmp *.webp)",
        )
        if selected:
            self.set_selected_file(Path(selected))

    def _run_selected(self) -> None:
        if self._selected_path is None:
            QMessageBox.warning(self, "No File", "Please select or drop a file first.")
            return
        self.run_check_for_path(self._selected_path)

    def run_check_for_path(
        self, path: Path, *, verified_fields: dict[str, str] | None = None
    ) -> None:
        """Run local gate checks for `path` against the selected client."""
        client = self.client_combo.currentData()
        if not isinstance(client, ClientDTO):
            QMessageBox.warning(self, "No Client", "Please select a client first.")
            return
        preserve_drive_source = (
            self._drive_result is not None and self._drive_result.source_path == path
        )
        self.set_selected_file(path, preserve_drive_source=preserve_drive_source)
        gate = self.gate_combo.currentText() or "bill"
        self.run_btn.setEnabled(False)
        self.summary_label.setText("Running deterministic Gate checks...")

        def _work() -> CheckFileResultDTO:
            services: list[ClientServiceDTO] = []
            if self.client_service is not None:
                services = self.client_service.list_services(client.id)
            history = self.ticket_service.load_history_context(client_id=client.id)
            return self.ticket_service.check_local_file(
                path,
                client=client,
                services=services,
                gate=gate,
                history=history,
                verified_fields=verified_fields,
            )

        def _on_ok(res: object) -> None:
            self.run_btn.setEnabled(True)
            if isinstance(res, CheckFileResultDTO):
                current_client = self.client_combo.currentData()
                if (
                    self._selected_path == Path(res.file_path)
                    and isinstance(current_client, ClientDTO)
                    and current_client.code == res.client_code
                ):
                    self._apply_result(res)
                else:
                    self.summary_label.setText(
                        "Discarded an outdated result. Run the Gate check again."
                    )

        def _on_err(_code: str, msg: str) -> None:
            self.run_btn.setEnabled(True)
            self.summary_label.setText(f"Check error: {msg}")
            QMessageBox.warning(self, "Check Failed", msg)

        run_in_background(_work, on_success=_on_ok, on_error=_on_err)

    def _apply_result(self, res: CheckFileResultDTO) -> None:
        self._last_result = res
        status = "PASSED" if res.passed else "FAILED"
        if res.needs_verification:
            status = "NEEDS VERIFICATION"
        elif res.unrouted:
            status = "UNROUTED"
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
        self.verify_btn.setEnabled(res.needs_verification and self._selected_path is not None)
        self.submit_btn.setText("Submit for Routing" if res.unrouted else "Submit Ticket")
        self.submit_btn.setEnabled(
            self.ticket_service.repo is not None
            and self.actor is not None
            and not res.needs_verification
        )

    def _verify_extracted_fields(self) -> None:
        if self._last_result is None or self._selected_path is None:
            return
        result = self._last_result
        source_path = self._selected_path
        self.verify_btn.setEnabled(False)
        self.summary_label.setText("Preparing source pages for field verification...")

        def _on_ok(value: object) -> None:
            if not isinstance(value, list):
                return
            self._open_verification_dialog(result, source_path, value)

        def _on_error(_code: str, message: str) -> None:
            self.verify_btn.setEnabled(True)
            self.summary_label.setText(f"Could not prepare verification pages: {message}")
            QMessageBox.warning(self, "Verification Unavailable", message)

        run_in_background(
            lambda: normalize_document(source_path), on_success=_on_ok, on_error=_on_error
        )

    def _open_verification_dialog(
        self, result: CheckFileResultDTO, source_path: Path, pages: list[object]
    ) -> None:
        if result.submission_data is None:
            self.verify_btn.setEnabled(True)
            return
        header = result.submission_data.get("header", {})
        metadata = result.submission_data.get("field_meta", {})
        if not isinstance(header, dict) or not isinstance(metadata, dict):
            self.verify_btn.setEnabled(True)
            return

        items_by_page: dict[int, list[VerificationItem]] = {}
        for field_key, entry in metadata.items():
            if not isinstance(entry, dict) or entry.get("status") != "unverified":
                continue
            field_name = str(field_key)
            header_field = field_name.removeprefix("header.")
            page_no = int(entry.get("page") or 1)
            final_value = str(header.get(header_field) or "")
            raw_value = str(entry.get("raw") if entry.get("raw") is not None else final_value)
            items_by_page.setdefault(page_no, []).append(
                VerificationItem(
                    field=field_name,
                    label=header_field.replace("_", " ").title(),
                    value_ocr=raw_value,
                    value_final=final_value,
                    page_no=page_no,
                    bbox=entry.get("bbox") if isinstance(entry.get("bbox"), list) else None,
                    confidence=float(entry.get("confidence") or 0.0),
                    status="unverified",
                )
            )

        dialog = QDialog(self)
        dialog.setWindowTitle("Verify extracted bill fields")
        dialog.resize(1050, 700)
        layout = QVBoxLayout(dialog)
        tabs = QTabWidget(dialog)
        page_lookup = {int(getattr(page, "page_no", 1)): page for page in pages}
        views: list[VerifyView] = []
        for page_no, items in sorted(items_by_page.items()):
            verify_view = VerifyView(tabs)
            verify_view.save_profile_btn.hide()
            verify_view.submit_btn.hide()
            page = page_lookup.get(page_no)
            image_bytes = getattr(page, "image_bytes", None)
            verify_view.load_page(items, image_bytes=image_bytes)
            tabs.addTab(verify_view, f"Page {page_no}")
            views.append(verify_view)
        layout.addWidget(tabs)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Apply
        )
        apply_button = buttons.button(QDialogButtonBox.StandardButton.Apply)
        apply_button.setText("Apply and recheck")
        apply_button.clicked.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        if dialog.exec() == QDialog.DialogCode.Accepted:
            corrections: dict[str, str] = {}
            for verify_view in views:
                page_corrections = verify_view.collect_corrections()
                corrections.update(
                    {field: final for field, (_original, final) in page_corrections.items()}
                )
            self.run_check_for_path(source_path, verified_fields=corrections)
        else:
            self.verify_btn.setEnabled(True)

    def _invalidate_client_check(self, _index: int) -> None:
        """Discard a prior result when the user changes the client context."""
        selected_client = self.client_combo.currentData()
        if (
            self._resubmission_client_id is not None
            and getattr(selected_client, "id", None) != self._resubmission_client_id
        ):
            self._resubmission_ticket_id = None
            self._resubmission_client_id = None
            self.submit_btn.setText("Submit Ticket")
        if (
            self._daily_task_id is not None
            and getattr(selected_client, "id", None) != self._daily_task_client_id
        ):
            self._daily_task_id = None
            self._daily_task_client_id = None
            self._daily_task_ticket_id = None
            self.submit_btn.setText("Submit Ticket")
            self.run_btn.setEnabled(isinstance(selected_client, ClientDTO))
        self._check_generation += 1
        if self._drive_result is not None:
            self._clear_drive_result()
            self._selected_path = None
            self.drop_zone.label.setText("Drop a file or paste a Drive link to begin.")
        self._clear_exported_outputs()
        if self._last_result is None:
            return
        self._last_result = None
        self.verify_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        self.submit_btn.setEnabled(False)
        self.summary_label.setText("Client changed. Run the Gate check again.")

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
        self._last_exported_outputs = outputs
        self._uploaded_output_ids.clear()
        self._uploaded_output_names.clear()
        drive_available = (
            self.drive_service is not None
            and self.actor is not None
            and self.drive_service.is_linked(self.actor.email)
            and bool(getattr(self.client_combo.currentData(), "drive_folder_id", None))
        )
        self.upload_outputs_btn.setEnabled(drive_available and bool(outputs))
        self.summary_label.setText(
            f"Exported {', '.join(sorted(outputs.keys()))} to {out_dir}"
        )
        return outputs

    def _clear_exported_outputs(self) -> None:
        self._last_exported_outputs.clear()
        self._uploaded_output_ids.clear()
        self._uploaded_output_names.clear()
        self.upload_outputs_btn.setEnabled(False)

    def _upload_outputs_to_drive(self) -> None:
        if not self._last_exported_outputs or self.drive_service is None or self.actor is None:
            return
        client = self.client_combo.currentData()
        if not isinstance(client, ClientDTO) or not client.drive_folder_id:
            QMessageBox.warning(
                self,
                "Drive Output Folder Required",
                "Configure the selected client's Drive folder before uploading outputs.",
            )
            return
        outputs = dict(self._last_exported_outputs)
        drive_service = self.drive_service
        user_email = self.actor.email
        client_id = client.id
        uploaded_names = set(self._uploaded_output_names)
        self.upload_outputs_btn.setEnabled(False)
        self.summary_label.setText("Preparing the client's private GateOutput folder…")

        def _work() -> tuple[list[tuple[str, str, bool]], str | None]:
            try:
                folder_id = drive_service.get_or_create_gate_output_folder(
                    user_email=user_email,
                    parent_folder_id=client.drive_folder_id or "",
                )
            except GateError as exc:
                return [], exc.message
            except Exception as exc:
                return [], f"Could not prepare GateOutput ({type(exc).__name__})."
            uploaded: list[tuple[str, str, bool]] = []
            for output_name, path in sorted(outputs.items()):
                if output_name in uploaded_names:
                    continue
                try:
                    drive_file_id = drive_service.upload_output(
                        user_email=user_email,
                        local_path=path,
                        folder_id=folder_id,
                    )
                except GateError as exc:
                    return uploaded, f"{output_name}: {exc.message}"
                except Exception as exc:
                    return uploaded, f"{output_name}: upload request failed ({type(exc).__name__})."
                uploaded.append(
                    (
                        output_name,
                        drive_file_id,
                        self.ticket_service.log_drive_access_event(
                            file_id=drive_file_id,
                            action="upload",
                            result="uploaded",
                            client_id=client_id,
                        ),
                    )
                )
            return uploaded, None

        def _on_ok(value: object) -> None:
            current = self.client_combo.currentData()
            if (
                not isinstance(current, ClientDTO)
                or current.id != client_id
                or self._last_exported_outputs != outputs
            ):
                return
            if isinstance(value, tuple) and len(value) == 2:
                uploaded, error = value
                if not isinstance(uploaded, list):
                    uploaded = []
                for item in uploaded:
                    if not isinstance(item, tuple) or len(item) != 3:
                        continue
                    name, file_id, _audited = item
                    self._uploaded_output_names.add(str(name))
                    self._uploaded_output_ids.append(str(file_id))
                labels = [
                    str(item[0])
                    for item in uploaded
                    if isinstance(item, tuple) and len(item) == 3
                ]
                audit_complete = all(
                    bool(item[2])
                    for item in uploaded
                    if isinstance(item, tuple) and len(item) == 3
                )
                audit_note = "Drive uploads were logged." if audit_complete else (
                    "Some upload audit events could not be synced."
                )
                remaining = set(outputs) - self._uploaded_output_names
                if error:
                    self.summary_label.setText(
                        f"Uploaded {', '.join(labels) or 'no files'}. {error}. "
                        "Completed files will be skipped on retry."
                    )
                    self.upload_outputs_btn.setEnabled(bool(remaining))
                else:
                    self.summary_label.setText(
                        f"Uploaded {', '.join(labels)} to the client's private GateOutput folder. "
                        f"{audit_note}"
                    )
                    self.upload_outputs_btn.setEnabled(False)

        def _on_error(_code: str, message: str) -> None:
            if self._last_exported_outputs != outputs:
                return
            self.upload_outputs_btn.setEnabled(bool(self._last_exported_outputs))
            self.summary_label.setText(f"GateOutput upload failed: {message}")
            QMessageBox.warning(self, "GateOutput Upload Failed", message)

        run_in_background(_work, on_success=_on_ok, on_error=_on_error)

    def _submit_ticket(self) -> None:
        if self._last_result is None or self.actor is None:
            return
        client = self.client_combo.currentData()
        if not isinstance(client, ClientDTO):
            return
        res = self._last_result
        actor = self.actor
        drive_metadata = self._drive_result.metadata if self._drive_result else None
        resubmission_ticket_id = self._resubmission_ticket_id
        daily_task_id = self._daily_task_id
        daily_task_ticket_id = self._daily_task_ticket_id

        def _on_ok(ticket: object) -> None:
            self.summary_label.setText(f"Submitted ticket: {getattr(ticket, 'ticket_no', '')}")
            self._resubmission_ticket_id = None
            self._resubmission_client_id = None
            self._daily_task_id = None
            self._daily_task_client_id = None
            self._daily_task_ticket_id = None
            self.submit_btn.setText("Submit Ticket")

        def _on_err(_code: str, msg: str) -> None:
            QMessageBox.warning(self, "Submit Failed", msg)

        def submit_action() -> object:
            if resubmission_ticket_id is not None:
                return self.ticket_service.resubmit_ticket_check(
                    actor,
                    resubmission_ticket_id,
                    client_id=client.id,
                    result=res,
                    drive_metadata=drive_metadata,
                )
            return self.ticket_service.submit_local_check(
                actor,
                client_id=client.id,
                result=res,
                drive_metadata=drive_metadata,
                daily_task_id=daily_task_id,
                ticket_id=daily_task_ticket_id,
            )

        run_in_background(
            submit_action,
            on_success=_on_ok,
            on_error=_on_err,
        )


def _find_stable_scan_files(
    folder: Path,
    known_paths: set[str],
) -> list[tuple[Path, str]]:
    """Find new, stable, supported scans and run file safety checks off the UI thread."""
    if not folder.is_dir():
        return []
    try:
        candidates = sorted(folder.iterdir(), key=lambda path: path.name.casefold())
    except OSError:
        return []
    initial: dict[Path, tuple[int, int]] = {}
    for candidate in candidates:
        if not candidate.is_file() or candidate.suffix.casefold() not in _WATCHED_SUFFIXES:
            continue
        try:
            resolved_key = str(candidate.resolve()).casefold()
            if resolved_key in known_paths:
                continue
            current = candidate.stat()
            if current.st_size <= 0:
                continue
            initial[candidate] = (current.st_size, current.st_mtime_ns)
        except OSError:
            continue
    if not initial:
        return []

    time.sleep(0.5)
    middle: dict[Path, tuple[int, int]] = {}
    for candidate in initial:
        try:
            current = candidate.stat()
            middle[candidate] = (current.st_size, current.st_mtime_ns)
        except OSError:
            continue
    time.sleep(0.5)
    found: list[tuple[Path, str]] = []
    for candidate, initial_snapshot in initial.items():
        try:
            if middle.get(candidate) != initial_snapshot:
                continue
            current = candidate.stat()
            if (current.st_size, current.st_mtime_ns) != initial_snapshot:
                continue
            validate_file_safety(candidate)
            digest = sha256_file(candidate)
            found.append((candidate, digest))
        except (GateError, OSError):
            continue
    return found
