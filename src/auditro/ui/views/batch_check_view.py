"""Batch bill checking with isolated file errors and duplicate review."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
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
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from auditro.core.exceptions import GateError
from auditro.data.dtos import ClientDTO, UserProfileDTO
from auditro.services.batch_check_service import BatchCheckService, BatchFileResult
from auditro.services.client_service import ClientService
from auditro.services.ticket_service import TicketService
from auditro.ui.workers import run_in_background

_SUPPORTED_SUFFIXES = frozenset(
    {".xlsx", ".pdf", ".docx", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
)


class _BatchDropZone(QFrame):
    """Drop supported bills and folders into a batch selection."""

    def __init__(
        self, on_paths: Callable[[list[Path]], None], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._on_paths = on_paths
        self.setAcceptDrops(True)
        self.setProperty("card", True)
        self.setObjectName("BatchDropZone")
        self.setMinimumHeight(75)
        layout = QVBoxLayout(self)
        self.label = QLabel("Drop up to 50 bill files or one folder here")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.label)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        paths: list[Path] = []
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            if path.is_dir():
                paths.extend(_files_in_folder(path))
            elif _is_supported(path):
                paths.append(path)
        self._on_paths(paths)
        event.acceptProposedAction()


class _BatchSignals(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)


class _BatchWorker(QRunnable):
    """Run one batch operation away from the GUI thread and report progress."""

    def __init__(self, operation: Callable[[Callable[[int, int, str], None]], Any]) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.operation = operation
        self.signals = _BatchSignals()

    def run(self) -> None:
        try:
            result = self.operation(self.signals.progress.emit)
        except GateError as exc:
            self.signals.failed.emit(exc.message)
        except Exception as exc:
            self.signals.failed.emit(str(exc) or type(exc).__name__)
        else:
            self.signals.finished.emit(result)


class BatchCheckView(QWidget):
    """Run up to 50 shared #bill checks with a visible per-file result table."""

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
        self.batch_service = BatchCheckService(ticket_service)
        self.client_service = client_service
        self.actor = actor
        self._clients = list(initial_clients or [])
        self._paths: list[Path] = []
        self._rows: list[BatchFileResult] = []
        self._workers: list[_BatchWorker] = []
        self._submitted_paths: set[str] = set()
        self._submission_notes: dict[str, str] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        title = QLabel("Batch Bill Check")
        title.setObjectName("ViewTitle")
        layout.addWidget(title)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Client:"))
        self.client_combo = QComboBox()
        self.client_combo.setMinimumWidth(230)
        self.client_combo.currentIndexChanged.connect(self._client_changed)
        controls.addWidget(self.client_combo)

        self.files_btn = QPushButton("Add Files…")
        self.files_btn.setProperty("secondary", True)
        self.files_btn.clicked.connect(self._choose_files)
        controls.addWidget(self.files_btn)
        self.folder_btn = QPushButton("Add Folder…")
        self.folder_btn.setProperty("secondary", True)
        self.folder_btn.clicked.connect(self._choose_folder)
        controls.addWidget(self.folder_btn)
        self.check_btn = QPushButton("Run Batch Check")
        self.check_btn.clicked.connect(self._run_batch)
        self.check_btn.setEnabled(False)
        controls.addWidget(self.check_btn)
        self.submit_btn = QPushButton("Submit Eligible Tickets")
        self.submit_btn.setProperty("secondary", True)
        self.submit_btn.clicked.connect(self._submit_eligible)
        self.submit_btn.setEnabled(False)
        controls.addWidget(self.submit_btn)
        controls.addStretch(1)
        layout.addLayout(controls)

        self.drop_zone = _BatchDropZone(self.add_paths, self)
        layout.addWidget(self.drop_zone)
        self.selection_label = QLabel("No files selected. A batch can contain at most 50 files.")
        self.selection_label.setProperty("muted", True)
        layout.addWidget(self.selection_label)
        self.progress_label = QLabel("Ready")
        self.progress_label.setProperty("card", True)
        layout.addWidget(self.progress_label)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["File", "Status", "Invoice", "Duplicates", "Blockers", "Majors"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self._show_selected_details)
        layout.addWidget(self.table, 1)

        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(145)
        self.details.setPlaceholderText("Select a file row to review findings or its error.")
        layout.addWidget(self.details)

        self._populate_clients(self._clients)
        if not self._clients and self.client_service is not None:
            self.refresh_clients()

    def _populate_clients(self, clients: list[ClientDTO]) -> None:
        self._clients = clients
        self.client_combo.blockSignals(True)
        self.client_combo.clear()
        for client in clients:
            self.client_combo.addItem(f"{client.code} — {client.legal_name}", client)
        if not clients:
            message = (
                "No active clients found"
                if self.client_service is not None
                else "Connect to workspace to load clients"
            )
            self.client_combo.addItem(message)
        self.client_combo.blockSignals(False)
        self.client_combo.setEnabled(bool(clients))
        self._update_controls()

    def refresh_clients(self) -> None:
        if self.client_service is None:
            return
        client_service = self.client_service

        def _on_ok(value: object) -> None:
            if isinstance(value, list):
                self._populate_clients(value)

        def _on_error(_code: str, message: str) -> None:
            self.progress_label.setText(f"Could not load clients: {message}")

        run_in_background(
            lambda: client_service.list_clients(active_only=True),
            on_success=_on_ok,
            on_error=_on_error,
        )

    def add_paths(self, paths: list[Path]) -> None:
        """Add valid paths once and cap the current selection at 50."""
        unique = {str(path.resolve()).casefold(): path for path in self._paths}
        for path in paths:
            if _is_supported(path) and path.is_file():
                unique.setdefault(str(path.resolve()).casefold(), path)
        self._paths = list(unique.values())[:50]
        self._rows.clear()
        self._render_rows()
        extra_count = max(0, len(unique) - 50)
        message = f"{len(self._paths)} file(s) selected."
        if extra_count:
            message += f" {extra_count} additional file(s) were not added; the limit is 50."
        self.selection_label.setText(message)
        self.progress_label.setText("Selection changed. Run the batch check again.")
        self._update_controls()

    def _choose_files(self) -> None:
        selected, _filter = QFileDialog.getOpenFileNames(
            self,
            "Select bills for batch check",
            "",
            "Supported bills (*.xlsx *.pdf *.docx *.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp)",
        )
        if selected:
            self.add_paths([Path(value) for value in selected])

    def _choose_folder(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, "Select bill folder")
        if selected:
            self.add_paths(_files_in_folder(Path(selected)))

    def _run_batch(self) -> None:
        client = self.client_combo.currentData()
        if not isinstance(client, ClientDTO) or not self._paths:
            return
        paths = list(self._paths)
        self._rows.clear()
        self._render_rows()
        self._set_busy(True)
        self.submit_btn.setEnabled(False)
        self.progress_label.setText(f"Checking 0 of {len(paths)} files…")

        def _operation(progress: Callable[[int, int, str], None]) -> list[BatchFileResult]:
            services = (
                self.client_service.list_services(client.id)
                if self.client_service is not None
                else []
            )
            return self.batch_service.check_files(
                paths,
                client=client,
                services=services,
                on_progress=progress,
            )

        worker = _BatchWorker(_operation)
        self._keep_worker(worker)
        worker.signals.progress.connect(self._on_progress)
        worker.signals.finished.connect(self._on_batch_finished)
        worker.signals.failed.connect(self._on_batch_failed)
        QThreadPool.globalInstance().start(worker)

    def _submit_eligible(self) -> None:
        client = self.client_combo.currentData()
        if not isinstance(client, ClientDTO) or self.actor is None:
            return
        eligible = [
            row
            for row in self._rows
            if row.result is not None
            and row.duplicate_of is None
            and not row.result.unrouted
            and not row.result.needs_verification
            and str(row.file_path.resolve()).casefold() not in self._submitted_paths
        ]
        if not eligible:
            return
        choice = QMessageBox.question(
            self,
            "Submit eligible batch tickets",
            f"Submit {len(eligible)} unique file(s) for senior review?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        self._set_busy(True)
        actor = self.actor

        def _operation(
            progress: Callable[[int, int, str], None],
        ) -> list[tuple[str, str]]:
            submitted: list[tuple[str, str]] = []
            total = len(eligible)
            for index, row in enumerate(eligible, start=1):
                if row.result is None:
                    continue
                try:
                    ticket = self.ticket_service.submit_local_check(
                        actor, client_id=client.id, result=row.result
                    )
                    submission_note = ticket.ticket_no or ticket.id
                except GateError as exc:
                    submission_note = f"Not submitted ({exc.code})"
                except Exception:
                    submission_note = "Submission response unknown; refresh tickets before retry."
                submitted.append((str(row.file_path.resolve()).casefold(), submission_note))
                progress(index, total, row.file_path.name)
            return submitted

        worker = _BatchWorker(_operation)
        self._keep_worker(worker)
        worker.signals.progress.connect(self._on_progress)
        worker.signals.finished.connect(self._on_submit_finished)
        worker.signals.failed.connect(self._on_batch_failed)
        QThreadPool.globalInstance().start(worker)

    def _on_progress(self, current: int, total: int, filename: str) -> None:
        self.progress_label.setText(f"Processing {current} of {total}: {filename}")

    def _on_batch_finished(self, value: object) -> None:
        self._set_busy(False)
        if not isinstance(value, list) or not all(
            isinstance(row, BatchFileResult) for row in value
        ):
            self._on_batch_failed("Batch service returned an invalid result.")
            return
        self._rows = value
        self._render_rows()
        eligible = sum(
            1
            for row in self._rows
            if row.result is not None
            and row.duplicate_of is None
            and not row.result.unrouted
            and not row.result.needs_verification
        )
        self.progress_label.setText(
            f"Checked {len(self._rows)} file(s). {eligible} unique file(s) are eligible to submit."
        )
        self.submit_btn.setEnabled(
            eligible > 0 and self.ticket_service.repo is not None and self.actor is not None
        )

    def _on_submit_finished(self, value: object) -> None:
        self._set_busy(False)
        submissions = value if isinstance(value, list) else []
        if all(isinstance(item, tuple) and len(item) == 2 for item in submissions):
            for item in submissions:
                file_key = str(item[0])
                self._submitted_paths.add(file_key)
                self._submission_notes[file_key] = str(item[1])
        self.progress_label.setText(
            f"Batch submission finished. {len(submissions)} file(s) were attempted."
        )
        self._render_rows()
        self._update_controls()

    def _on_batch_failed(self, message: str) -> None:
        self._set_busy(False)
        self.progress_label.setText(f"Batch error: {message}")
        QMessageBox.warning(self, "Batch Check", message)

    def _render_rows(self) -> None:
        self.table.setRowCount(len(self._rows))
        for index, row in enumerate(self._rows):
            result = row.result
            if row.error:
                status = "ERROR"
            elif str(row.file_path.resolve()).casefold() in self._submitted_paths:
                note = self._submission_notes.get(str(row.file_path.resolve()).casefold(), "")
                status = (
                    "SUBMIT ISSUE"
                    if note.startswith("Not submitted") or "unknown" in note.casefold()
                    else "SUBMITTED"
                )
            elif row.duplicate_of is not None:
                status = "DUPLICATE"
            elif result is None:
                status = "ERROR"
            elif result.unrouted:
                status = "UNROUTED"
            elif result.needs_verification:
                status = "VERIFY"
            else:
                status = "PASS" if result.passed else "FAIL"
            duplicate_text = (
                f"Duplicate of {row.duplicate_of.name} ({row.duplicate_reason})"
                if row.duplicate_of is not None
                else f"{len(row.duplicate_paths)} duplicate(s) in batch"
                if row.duplicate_paths
                else "—"
            )
            submission_data = result.submission_data if result else None
            header = submission_data.get("header", {}) if submission_data else {}
            invoice = header.get("invoice_no", "") if isinstance(header, dict) else ""
            cells = [
                row.file_path.name,
                status,
                str(invoice or ""),
                duplicate_text,
                str(result.blockers if result else 0),
                str(result.majors if result else 0),
            ]
            for column, value in enumerate(cells):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, index)
                self.table.setItem(index, column, item)

    def _show_selected_details(self) -> None:
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            self.details.clear()
            return
        index = selected[0].row()
        if not (0 <= index < len(self._rows)):
            return
        row = self._rows[index]
        submitted_note = self._submission_notes.get(str(row.file_path.resolve()).casefold())
        if submitted_note:
            self.details.setPlainText(submitted_note)
        elif row.error:
            self.details.setPlainText(row.error)
        elif row.duplicate_of is not None:
            self.details.setPlainText(
                f"Duplicate of {row.duplicate_of.name} ({row.duplicate_reason}); "
                "excluded from submission."
            )
        elif row.result is not None:
            lines = [
                f"{finding.rule_id} · {finding.severity.upper()}: {finding.message}"
                for finding in row.result.findings
            ]
            if row.duplicate_paths:
                duplicate_lines = [
                    f"Duplicate source: {path.name} ({reason})"
                    for path, reason in zip(row.duplicate_paths, row.duplicate_reasons, strict=True)
                ]
                lines.extend(duplicate_lines)
            self.details.setPlainText("\n".join(lines) or "No findings for this bill.")

    def _client_changed(self, _index: int) -> None:
        self._rows.clear()
        self._submitted_paths.clear()
        self._submission_notes.clear()
        self._render_rows()
        self.progress_label.setText("Client changed. Run the batch check again.")
        self._update_controls()

    def _update_controls(self) -> None:
        self.check_btn.setEnabled(
            bool(self._paths) and isinstance(self.client_combo.currentData(), ClientDTO)
        )
        eligible = any(
            row.result is not None
            and row.duplicate_of is None
            and not row.result.unrouted
            and not row.result.needs_verification
            and str(row.file_path.resolve()).casefold() not in self._submitted_paths
            for row in self._rows
        )
        self.submit_btn.setEnabled(
            eligible and self.ticket_service.repo is not None and self.actor is not None
        )

    def _keep_worker(self, worker: _BatchWorker) -> None:
        self._workers.append(worker)

    def _set_busy(self, busy: bool) -> None:
        self.client_combo.setEnabled(not busy)
        self.files_btn.setEnabled(not busy)
        self.folder_btn.setEnabled(not busy)
        self.drop_zone.setEnabled(not busy)
        self.check_btn.setEnabled(
            not busy
            and bool(self._paths)
            and isinstance(self.client_combo.currentData(), ClientDTO)
        )


def _is_supported(path: Path) -> bool:
    return path.suffix.casefold() in _SUPPORTED_SUFFIXES


def _files_in_folder(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(
        (path for path in folder.iterdir() if path.is_file() and _is_supported(path)),
        key=lambda path: path.name.casefold(),
    )
