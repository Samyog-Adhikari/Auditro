"""PySide6 Waivers & History Audit view."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from auditro.data.dtos import WaiverDTO
from auditro.services.approval_service import ApprovalService
from auditro.ui.workers import run_in_background


class WaiversView(QWidget):
    """Displays active and historical finding waivers."""

    def __init__(
        self,
        approval_service: ApprovalService,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.approval_service = approval_service

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("Waivers & History Exceptions")
        title.setObjectName("ViewTitle")
        top.addWidget(title)
        top.addStretch(1)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setProperty("secondary", True)
        self.refresh_btn.clicked.connect(self.refresh)
        top.addWidget(self.refresh_btn)
        layout.addLayout(top)

        self.status_label = QLabel("Showing waived history/minor/major exceptions.")
        self.status_label.setProperty("card", True)
        layout.addWidget(self.status_label)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Ticket No", "Client", "Rule ID", "Reason", "Waived By", "Expires"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)

    def refresh(self) -> None:
        def _on_ok(res: object) -> None:
            if isinstance(res, list):
                self.table.setRowCount(len(res))
                for r, w in enumerate(res):
                    if isinstance(w, WaiverDTO):
                        self.table.setItem(r, 0, QTableWidgetItem(w.ticket_no or w.ticket_id))
                        self.table.setItem(r, 1, QTableWidgetItem(w.client_code or "-"))
                        self.table.setItem(r, 2, QTableWidgetItem(w.rule_id))
                        self.table.setItem(r, 3, QTableWidgetItem(w.reason))
                        self.table.setItem(r, 4, QTableWidgetItem(w.waived_by_name or "-"))
                        exp = w.expires_at.isoformat() if w.expires_at else "Never"
                        self.table.setItem(r, 5, QTableWidgetItem(exp))

        def _on_err(_code: str, msg: str) -> None:
            self.status_label.setText(f"Failed to load waivers: {msg}")

        run_in_background(
            self.approval_service.list_waivers,
            on_success=_on_ok,
            on_error=_on_err,
        )
