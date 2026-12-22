"""Debounced Ctrl+K command palette for RLS-scoped workspace search."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from auditro.data.dtos import SearchResultDTO
from auditro.services.search_service import SearchService
from auditro.ui.workers import run_in_background


class GlobalSearchDialog(QDialog):
    """Find clients, tickets, invoices, and PAN matches without logging the query."""

    def __init__(self, service: SearchService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self._generation = 0
        self._results: list[SearchResultDTO] = []
        self.setWindowTitle("Search Auditro")
        self.setMinimumWidth(620)
        self.setMinimumHeight(420)

        layout = QVBoxLayout(self)
        self.query_input = QLineEdit()
        self.query_input.setPlaceholderText("Client, ticket number, invoice number, or PAN")
        self.query_input.setClearButtonEnabled(True)
        self.query_input.textChanged.connect(self._schedule_search)
        layout.addWidget(self.query_input)
        self.status_label = QLabel("Type at least two characters to search authorized records.")
        self.status_label.setObjectName("WorkspaceHint")
        layout.addWidget(self.status_label)
        self.results_list = QListWidget()
        self.results_list.itemSelectionChanged.connect(self._selection_changed)
        self.results_list.itemDoubleClicked.connect(lambda _item: self.accept())
        layout.addWidget(self.results_list, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Close
        )
        self.open_button = buttons.button(QDialogButtonBox.StandardButton.Open)
        self.open_button.setEnabled(False)
        self.open_button.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(220)
        self._debounce.timeout.connect(self._run_search)

    @property
    def selected_result(self) -> SearchResultDTO | None:
        row = self.results_list.currentRow()
        return self._results[row] if 0 <= row < len(self._results) else None

    def _schedule_search(self, _text: str) -> None:
        self._generation += 1
        self.results_list.clear()
        self._results.clear()
        self.open_button.setEnabled(False)
        if len(self.query_input.text().strip()) < 2:
            self.status_label.setText("Type at least two characters to search authorized records.")
            self._debounce.stop()
            return
        self.status_label.setText("Searching…")
        self._debounce.start()

    def _run_search(self) -> None:
        query = self.query_input.text().strip()
        generation = self._generation

        def _on_ok(value: object) -> None:
            if generation != self._generation or not isinstance(value, list):
                return
            self._results = [item for item in value if isinstance(item, SearchResultDTO)]
            self.results_list.clear()
            for item in self._results:
                label = f"{item.title}\n{item.subtitle}"
                row = QListWidgetItem(label)
                row.setData(Qt.ItemDataRole.UserRole, item.target_id)
                row.setData(Qt.ItemDataRole.UserRole + 1, item.target_view)
                row.setToolTip(f"Open {item.kind}: {item.title}")
                self.results_list.addItem(row)
            self.status_label.setText(
                f"{len(self._results)} result(s)"
                if self._results
                else "No matching authorized records."
            )
            if self._results:
                self.results_list.setCurrentRow(0)

        def _on_error(_code: str, _message: str) -> None:
            if generation == self._generation:
                self.status_label.setText("Search is unavailable. Try again in a moment.")

        run_in_background(
            lambda: self.service.search(query), on_success=_on_ok, on_error=_on_error
        )

    def _selection_changed(self) -> None:
        self.open_button.setEnabled(self.selected_result is not None)
