"""PySide6 Clients Master and Service Catalogue view."""
from __future__ import annotations

from decimal import Decimal

from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from auditro.data.dtos import ClientDTO, ClientServiceDTO, UserProfileDTO
from auditro.services.client_service import ClientService
from auditro.ui.workers import run_in_background


class _NewClientDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Client")
        form = QFormLayout(self)
        self.code_input = QLineEdit()
        self.name_input = QLineEdit()
        self.pan_input = QLineEdit()
        self.series_input = QLineEdit()
        self.vat_check = QCheckBox("VAT Registered")
        form.addRow("Code *", self.code_input)
        form.addRow("Legal Name *", self.name_input)
        form.addRow("PAN *", self.pan_input)
        form.addRow("Invoice Series Regex", self.series_input)
        form.addRow("", self.vat_check)
        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        form.addRow(btns)


class _NewServiceDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Client Service")
        form = QFormLayout(self)
        self.name_input = QLineEdit()
        self.rate_input = QLineEdit("0.00")
        self.vat_check = QCheckBox("VAT Applicable")
        self.vat_check.setChecked(True)
        form.addRow("Service Name *", self.name_input)
        form.addRow("Default Rate *", self.rate_input)
        form.addRow("", self.vat_check)
        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        form.addRow(btns)


class ClientsView(QWidget):
    """Displays Client Master and inline Service Catalogue."""

    def __init__(
        self,
        client_service: ClientService,
        actor: UserProfileDTO,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.client_service = client_service
        self.actor = actor
        self._clients: list[ClientDTO] = []
        self._selected_client: ClientDTO | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("Clients & Service Catalogue")
        title.setObjectName("ViewTitle")
        top.addWidget(title)
        top.addStretch(1)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filter by code, name, or PAN...")
        self.search_input.textChanged.connect(lambda _: self.refresh())
        top.addWidget(self.search_input)

        is_senior = actor.role in {"senior", "manager", "partner", "admin"}
        self.new_client_btn = QPushButton("+ New Client")
        self.new_client_btn.setVisible(is_senior)
        self.new_client_btn.clicked.connect(self._create_client)
        top.addWidget(self.new_client_btn)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setProperty("secondary", True)
        self.refresh_btn.clicked.connect(self.refresh)
        top.addWidget(self.refresh_btn)
        layout.addLayout(top)

        splitter = QSplitter()
        self.clients_table = QTableWidget(0, 5)
        self.clients_table.setHorizontalHeaderLabels(
            ["Code", "Legal Name", "PAN", "VAT", "Active"]
        )
        self.clients_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.clients_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.clients_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.clients_table.verticalHeader().setVisible(False)
        self.clients_table.itemSelectionChanged.connect(self._on_client_selected)
        splitter.addWidget(self.clients_table)

        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(8, 0, 0, 0)
        srv_top = QHBoxLayout()
        self.srv_label = QLabel("Select a client to view services.")
        srv_top.addWidget(self.srv_label)
        srv_top.addStretch(1)
        self.add_srv_btn = QPushButton("+ Add Service")
        self.add_srv_btn.setVisible(is_senior)
        self.add_srv_btn.setEnabled(False)
        self.add_srv_btn.clicked.connect(self._add_service)
        srv_top.addWidget(self.add_srv_btn)
        right_lay.addLayout(srv_top)

        self.services_table = QTableWidget(0, 4)
        self.services_table.setHorizontalHeaderLabels(
            ["Service Name", "Default Rate", "VAT", "TDS"]
        )
        self.services_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.services_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.services_table.verticalHeader().setVisible(False)
        right_lay.addWidget(self.services_table, 1)
        splitter.addWidget(right)
        splitter.setSizes([520, 480])
        layout.addWidget(splitter, 1)

    def refresh(self) -> None:
        q = self.search_input.text().strip()

        def _on_ok(res: object) -> None:
            if isinstance(res, list):
                self._clients = res
                self.clients_table.setRowCount(len(res))
                for row, c in enumerate(res):
                    self.clients_table.setItem(row, 0, QTableWidgetItem(c.code))
                    self.clients_table.setItem(row, 1, QTableWidgetItem(c.legal_name))
                    self.clients_table.setItem(row, 2, QTableWidgetItem(c.pan))
                    self.clients_table.setItem(
                        row, 3, QTableWidgetItem("Yes" if c.vat_registered else "No")
                    )
                    self.clients_table.setItem(
                        row, 4, QTableWidgetItem("Active" if c.is_active else "Inactive")
                    )

        def _on_err(_code: str, msg: str) -> None:
            self.srv_label.setText(f"Failed to load clients: {msg}")

        run_in_background(
            lambda: self.client_service.list_clients(q=q),
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _on_client_selected(self) -> None:
        rows = self.clients_table.selectionModel().selectedRows()
        if not rows:
            return
        idx = rows[0].row()
        if not (0 <= idx < len(self._clients)):
            return
        client = self._clients[idx]
        self._selected_client = client
        self.srv_label.setText(f"Service Catalogue — {client.code}")
        self.add_srv_btn.setEnabled(True)

        def _on_ok(res: object) -> None:
            if isinstance(res, list):
                self.services_table.setRowCount(len(res))
                for r, s in enumerate(res):
                    if isinstance(s, ClientServiceDTO):
                        self.services_table.setItem(r, 0, QTableWidgetItem(s.service_name))
                        self.services_table.setItem(r, 1, QTableWidgetItem(s.default_rate))
                        self.services_table.setItem(
                            r, 2, QTableWidgetItem("Yes" if s.vat_applicable else "No")
                        )
                        self.services_table.setItem(
                            r, 3, QTableWidgetItem("Yes" if s.tds_applicable else "No")
                        )

        def _on_err(_code: str, msg: str) -> None:
            self.srv_label.setText(f"Failed to load services: {msg}")

        run_in_background(
            lambda: self.client_service.list_services(client.id),
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _create_client(self) -> None:
        dlg = _NewClientDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        def _on_ok(_res: object) -> None:
            self.refresh()

        def _on_err(_code: str, msg: str) -> None:
            QMessageBox.warning(self, "Create Client Failed", msg)

        run_in_background(
            lambda: self.client_service.create_client(
                self.actor,
                code=dlg.code_input.text(),
                legal_name=dlg.name_input.text(),
                pan=dlg.pan_input.text(),
                vat_registered=dlg.vat_check.isChecked(),
                invoice_series=dlg.series_input.text(),
            ),
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _add_service(self) -> None:
        if self._selected_client is None:
            return
        dlg = _NewServiceDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        client = self._selected_client

        def _on_ok(_res: object) -> None:
            self._on_client_selected()

        def _on_err(_code: str, msg: str) -> None:
            QMessageBox.warning(self, "Save Service Failed", msg)

        run_in_background(
            lambda: self.client_service.upsert_service(
                self.actor,
                client_id=client.id,
                service_name=dlg.name_input.text(),
                default_rate=Decimal(dlg.rate_input.text().strip() or "0.00"),
                vat_applicable=dlg.vat_check.isChecked(),
            ),
            on_success=_on_ok,
            on_error=_on_err,
        )
