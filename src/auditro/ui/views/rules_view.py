"""PySide6 Rules & Dry Run view."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from auditro.data.dtos import CheckFileResultDTO, ClientDTO, RuleSetSummaryDTO, UserProfileDTO
from auditro.services.rule_service import RuleService
from auditro.ui.workers import run_in_background


class RulesView(QWidget):
    """Displays RuleSet versions, dry-run tester, and Rule Approver activation."""

    def __init__(
        self,
        rule_service: RuleService,
        actor: UserProfileDTO,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.rule_service = rule_service
        self.actor = actor
        self._items: list[RuleSetSummaryDTO] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("Rules & Dry Run")
        title.setObjectName("ViewTitle")
        top.addWidget(title)
        top.addStretch(1)

        self.dry_run_btn = QPushButton("Dry Run File...")
        self.dry_run_btn.setProperty("secondary", True)
        self.dry_run_btn.clicked.connect(self._browse_dry_run)
        top.addWidget(self.dry_run_btn)

        self.approve_btn = QPushButton("Approve Selected Version")
        self.approve_btn.setVisible(actor.can_approve_rules or actor.role == "admin")
        self.approve_btn.clicked.connect(self._approve_selected)
        top.addWidget(self.approve_btn)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setProperty("secondary", True)
        self.refresh_btn.clicked.connect(self.refresh)
        top.addWidget(self.refresh_btn)
        layout.addLayout(top)

        self.status_label = QLabel("Ready.")
        self.status_label.setProperty("card", True)
        layout.addWidget(self.status_label)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Gate", "Version", "Status", "Effective From (BS)", "Rule Count"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)

        self.refresh()

    def refresh(self) -> None:
        def _on_ok(res: object) -> None:
            if not isValid(self):
                return
            if isinstance(res, list):
                self._items = res
                self.table.setRowCount(len(res))
                for r, item in enumerate(res):
                    if isinstance(item, RuleSetSummaryDTO):
                        self.table.setItem(r, 0, QTableWidgetItem(f"#{item.gate}"))
                        self.table.setItem(r, 1, QTableWidgetItem(item.version))
                        self.table.setItem(r, 2, QTableWidgetItem(item.status))
                        self.table.setItem(r, 3, QTableWidgetItem(item.effective_from_bs))
                        self.table.setItem(r, 4, QTableWidgetItem(str(item.rule_count)))

        def _on_err(_code: str, msg: str) -> None:
            if not isValid(self):
                return
            self.status_label.setText(f"Failed to load rulesets: {msg}")

        run_in_background(
            self.rule_service.list_rule_sets,
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _browse_dry_run(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Select Excel File for Dry Run",
            "",
            "Excel Files (*.xlsx)",
        )
        if selected:
            sample_client = ClientDTO(
                id="dry-run",
                code="ABC",
                legal_name="ABC Trading Pvt. Ltd.",
                pan="601234567",
                vat_registered=True,
                invoice_series=r"^INV-2083-\d{3}$",
            )
            self.run_dry_run(Path(selected), sample_client)

    def run_dry_run(self, file_path: Path, client: ClientDTO) -> None:
        """Run a rule dry-run against `file_path` and display summary."""
        self.status_label.setText(f"Running dry run on {file_path.name}...")

        def _on_ok(res: object) -> None:
            if not isValid(self):
                return
            if isinstance(res, CheckFileResultDTO):
                verdict = "PASSED" if res.passed else "FAILED"
                self.status_label.setText(
                    f"Dry Run {verdict}: {len(res.findings)} findings "
                    f"(B:{res.blockers}, M:{res.majors}, m:{res.minors})"
                )

        def _on_err(_code: str, msg: str) -> None:
            if not isValid(self):
                return
            QMessageBox.warning(self, "Dry Run Failed", msg)

        run_in_background(
            lambda: self.rule_service.dry_run(file_path, gate="bill", client=client),
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _approve_selected(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        idx = rows[0].row()
        if not (0 <= idx < len(self._items)):
            return
        item = self._items[idx]
        eff, ok = QInputDialog.getText(
            self,
            "Approve Rule Version",
            "Effective From (BS YYYY-MM-DD):",
            text=item.effective_from_bs or "2083-04-01",
        )
        if not ok or not eff.strip():
            return

        def _on_ok(_res: object) -> None:
            if isValid(self):
                self.refresh()

        def _on_err(_code: str, msg: str) -> None:
            if isValid(self):
                QMessageBox.warning(self, "Approval Failed", msg)

        run_in_background(
            lambda: self.rule_service.approve_version(
                self.actor,
                gate=item.gate,
                version=item.version,
                effective_from_bs=eff.strip(),
            ),
            on_success=_on_ok,
            on_error=_on_err,
        )
