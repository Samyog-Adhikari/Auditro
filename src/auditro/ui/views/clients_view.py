"""PySide6 Clients Master and Service Catalogue view."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from PySide6.QtGui import QDoubleValidator
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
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
    def __init__(
        self,
        client: ClientDTO | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.client = client
        self.setWindowTitle("Edit Client" if client else "New Client")
        form = QFormLayout(self)
        self.code_input = QLineEdit()
        self.name_input = QLineEdit()
        self.pan_input = QLineEdit()
        self.vat_no_input = QLineEdit()
        self.series_input = QLineEdit()
        self.vat_check = QCheckBox("VAT Registered")
        self.pan_required_check = QCheckBox("Require buyer PAN on invoices")
        self.pan_required_check.setChecked(True)
        self.payment_terms = QSpinBox()
        self.payment_terms.setRange(0, 3650)
        self.payment_terms.setSuffix(" days")
        self.risk_combo = QComboBox()
        self.risk_combo.addItems(["low", "medium", "high"])
        self.active_check = QCheckBox("Active client")
        self.active_check.setChecked(True)
        form.addRow("Code *", self.code_input)
        form.addRow("Legal Name *", self.name_input)
        form.addRow("PAN *", self.pan_input)
        form.addRow("VAT Number", self.vat_no_input)
        form.addRow("Invoice Series Regex", self.series_input)
        form.addRow("", self.vat_check)
        form.addRow("", self.pan_required_check)
        form.addRow("Payment Terms", self.payment_terms)
        form.addRow("Risk Level", self.risk_combo)
        form.addRow("", self.active_check)
        if client is not None:
            self.code_input.setText(client.code)
            self.name_input.setText(client.legal_name)
            self.pan_input.setText(client.pan)
            self.vat_no_input.setText(client.vat_no or "")
            self.series_input.setText(client.invoice_series)
            self.vat_check.setChecked(client.vat_registered)
            self.pan_required_check.setChecked(client.pan_required_on_invoice)
            self.payment_terms.setValue(client.payment_terms_days)
            self.risk_combo.setCurrentText(client.risk_level)
            self.active_check.setChecked(client.is_active)
        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        form.addRow(btns)


class _NewServiceDialog(QDialog):
    def __init__(
        self,
        service: ClientServiceDTO | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.setWindowTitle("Edit Client Service" if service else "Add Client Service")
        form = QFormLayout(self)
        self.name_input = QLineEdit()
        self.rate_input = QLineEdit("0.00")
        self.rate_input.setValidator(QDoubleValidator(0.0, 1_000_000_000, 2, self))
        self.vat_check = QCheckBox("VAT Applicable")
        self.vat_check.setChecked(True)
        self.tds_check = QCheckBox("TDS Applicable")
        self.tds_category = QLineEdit()
        self.active_check = QCheckBox("Active service")
        self.active_check.setChecked(True)
        form.addRow("Service Name *", self.name_input)
        form.addRow("Default Rate *", self.rate_input)
        form.addRow("", self.vat_check)
        form.addRow("", self.tds_check)
        form.addRow("TDS Category", self.tds_category)
        form.addRow("", self.active_check)
        if service is not None:
            self.name_input.setText(service.service_name)
            self.rate_input.setText(service.default_rate)
            self.vat_check.setChecked(service.vat_applicable)
            self.tds_check.setChecked(service.tds_applicable)
            self.tds_category.setText(service.tds_category or "")
            self.active_check.setChecked(service.is_active)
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
        self._services: list[ClientServiceDTO] = []
        self._selected_client: ClientDTO | None = None
        self._pending_client_id: str | None = None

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

        self.edit_client_btn = QPushButton("Edit Client")
        self.edit_client_btn.setProperty("secondary", True)
        self.edit_client_btn.setVisible(is_senior)
        self.edit_client_btn.setEnabled(False)
        self.edit_client_btn.clicked.connect(self._edit_client)
        top.addWidget(self.edit_client_btn)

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
        self.srv_label = QLabel("Select a client to view services.")
        service_actions = QHBoxLayout()
        service_actions.addWidget(self.srv_label)
        service_actions.addStretch(1)
        self.add_srv_btn = QPushButton("+ Add Service")
        self.add_srv_btn.setVisible(is_senior)
        self.add_srv_btn.setEnabled(False)
        self.add_srv_btn.clicked.connect(self._add_service)
        service_actions.addWidget(self.add_srv_btn)
        self.edit_srv_btn = QPushButton("Edit Service")
        self.edit_srv_btn.setProperty("secondary", True)
        self.edit_srv_btn.setVisible(is_senior)
        self.edit_srv_btn.setEnabled(False)
        self.edit_srv_btn.clicked.connect(self._edit_service)
        service_actions.addWidget(self.edit_srv_btn)
        right_lay.addLayout(service_actions)

        self.services_table = QTableWidget(0, 5)
        self.services_table.setHorizontalHeaderLabels(
            ["Service Name", "Default Rate", "VAT", "TDS", "Status"]
        )
        self.services_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.services_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.services_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.services_table.verticalHeader().setVisible(False)
        self.services_table.itemSelectionChanged.connect(
            self._on_service_selected
        )
        right_lay.addWidget(self.services_table, 1)
        splitter.addWidget(right)
        splitter.setSizes([520, 480])
        layout.addWidget(splitter, 1)

    def refresh(self) -> None:
        q = self.search_input.text().strip()

        def _on_ok(res: object) -> None:
            if isinstance(res, list):
                self._clients = res
                self.edit_client_btn.setEnabled(False)
                self._selected_client = None
                self._services = []
                self.services_table.setRowCount(0)
                self.add_srv_btn.setEnabled(False)
                self.edit_srv_btn.setEnabled(False)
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
                if self._pending_client_id:
                    target = next(
                        (
                            row
                            for row, client in enumerate(self._clients)
                            if client.id == self._pending_client_id
                        ),
                        None,
                    )
                    self._pending_client_id = None
                    if target is not None:
                        self.clients_table.selectRow(target)

        def _on_err(_code: str, msg: str) -> None:
            self.srv_label.setText(f"Failed to load clients: {msg}")

        run_in_background(
            lambda: self.client_service.list_clients(q=q),
            on_success=_on_ok,
            on_error=_on_err,
        )

    def open_client(self, client_id: str) -> None:
        """Navigate to one RLS-visible client returned by global search."""
        self._pending_client_id = client_id
        self.search_input.clear()
        self.refresh()

    def _on_client_selected(self) -> None:
        rows = self.clients_table.selectionModel().selectedRows()
        if not rows:
            self._selected_client = None
            self.edit_client_btn.setEnabled(False)
            self.add_srv_btn.setEnabled(False)
            self.edit_srv_btn.setEnabled(False)
            return
        idx = rows[0].row()
        if not (0 <= idx < len(self._clients)):
            return
        client = self._clients[idx]
        self._selected_client = client
        self.edit_client_btn.setEnabled(True)
        self.srv_label.setText(f"Service Catalogue — {client.code}")
        self.add_srv_btn.setEnabled(True)

        def _on_ok(res: object) -> None:
            if client.id != getattr(self._selected_client, "id", None):
                return
            if isinstance(res, list):
                self._services = [s for s in res if isinstance(s, ClientServiceDTO)]
                self.services_table.setRowCount(len(self._services))
                for r, s in enumerate(self._services):
                    self.services_table.setItem(r, 0, QTableWidgetItem(s.service_name))
                    self.services_table.setItem(r, 1, QTableWidgetItem(s.default_rate))
                    self.services_table.setItem(
                        r, 2, QTableWidgetItem("Yes" if s.vat_applicable else "No")
                    )
                    self.services_table.setItem(
                        r, 3, QTableWidgetItem("Yes" if s.tds_applicable else "No")
                    )
                    self.services_table.setItem(
                        r, 4, QTableWidgetItem("Active" if s.is_active else "Inactive")
                    )

        def _on_err(_code: str, msg: str) -> None:
            self.srv_label.setText(f"Failed to load services: {msg}")

        run_in_background(
            lambda: self.client_service.list_services(client.id),
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _on_service_selected(self) -> None:
        rows = self.services_table.selectionModel().selectedRows()
        self.edit_srv_btn.setEnabled(bool(rows))

    def _create_client(self) -> None:
        self._edit_client_dialog(None)

    def _edit_client(self) -> None:
        if self._selected_client is not None:
            self._edit_client_dialog(self._selected_client)

    def _edit_client_dialog(self, client: ClientDTO | None) -> None:
        dlg = _NewClientDialog(client, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        def _on_ok(_res: object) -> None:
            self.refresh()

        def _on_err(_code: str, msg: str) -> None:
            QMessageBox.warning(self, "Save Client Failed", msg)

        code = dlg.code_input.text()
        legal_name = dlg.name_input.text()
        pan = dlg.pan_input.text()
        vat_no = dlg.vat_no_input.text()
        vat_registered = dlg.vat_check.isChecked()
        pan_required = dlg.pan_required_check.isChecked()
        invoice_series = dlg.series_input.text()
        payment_terms_days = dlg.payment_terms.value()
        risk_level = dlg.risk_combo.currentText()
        is_active = dlg.active_check.isChecked()
        if client is None:
            def work() -> ClientDTO:
                return self.client_service.create_client(
                    self.actor,
                    code=code,
                    legal_name=legal_name,
                    pan=pan,
                    vat_registered=vat_registered,
                    vat_no=vat_no,
                    pan_required_on_invoice=pan_required,
                    invoice_series=invoice_series,
                    payment_terms_days=payment_terms_days,
                    risk_level=risk_level,
                )
        else:
            def work() -> ClientDTO:
                return self.client_service.update_client(
                    self.actor,
                    client.id,
                    {
                        "code": code,
                        "legal_name": legal_name,
                        "pan": pan,
                        "vat_no": vat_no,
                        "vat_registered": vat_registered,
                        "pan_required_on_invoice": pan_required,
                        "invoice_series": invoice_series,
                        "payment_terms_days": payment_terms_days,
                        "risk_level": risk_level,
                        "is_active": is_active,
                    },
                )

        run_in_background(work, on_success=_on_ok, on_error=_on_err)

    def _add_service(self) -> None:
        if self._selected_client is None:
            return
        dlg = _NewServiceDialog(parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        client = self._selected_client
        self._save_service(dlg, client, None)

    def _edit_service(self) -> None:
        if self._selected_client is None:
            return
        rows = self.services_table.selectionModel().selectedRows()
        if not rows or not (0 <= rows[0].row() < len(self._services)):
            return
        service = self._services[rows[0].row()]
        dlg = _NewServiceDialog(service, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._save_service(dlg, self._selected_client, service)

    def _save_service(
        self,
        dlg: _NewServiceDialog,
        client: ClientDTO,
        service: ClientServiceDTO | None,
    ) -> None:
        if not dlg.name_input.text().strip() or not dlg.rate_input.text().strip():
            QMessageBox.information(self, "Service Details", "Enter a service name and rate.")
            return
        try:
            default_rate = Decimal(dlg.rate_input.text().strip())
        except InvalidOperation:
            QMessageBox.information(self, "Service Rate", "Enter a valid amount.")
            return
        service_name = dlg.name_input.text()
        vat_applicable = dlg.vat_check.isChecked()
        tds_applicable = dlg.tds_check.isChecked()
        tds_category = dlg.tds_category.text().strip() or None
        is_active = dlg.active_check.isChecked()
        service_id = service.id if service else None

        def _on_ok(_res: object) -> None:
            self._on_client_selected()

        def _on_err(_code: str, msg: str) -> None:
            QMessageBox.warning(self, "Save Service Failed", msg)

        run_in_background(
            lambda: self.client_service.upsert_service(
                self.actor,
                client_id=client.id,
                service_name=service_name,
                default_rate=default_rate,
                vat_applicable=vat_applicable,
                tds_applicable=tds_applicable,
                tds_category=tds_category,
                service_id=service_id,
                is_active=is_active,
            ),
            on_success=_on_ok,
            on_error=_on_err,
        )
