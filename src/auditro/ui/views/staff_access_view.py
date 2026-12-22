"""Admin screen for staff profiles and client file access."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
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

from auditro.data.dtos import ClientDTO, ClientMemberDTO, UserProfileDTO
from auditro.services.client_service import ClientService
from auditro.services.user_admin_service import UserAdminService
from auditro.ui.workers import run_in_background


class _InviteStaffDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Invite Staff")
        form = QFormLayout(self)
        self.name_input = QLineEdit()
        self.email_input = QLineEdit()
        self.email_input.setPlaceholderText("name@company.example")
        form.addRow("Full name", self.name_input)
        form.addRow("Company email", self.email_input)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class _StaffProfileDialog(QDialog):
    def __init__(self, staff: UserProfileDTO, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Staff Access — {staff.full_name}")
        form = QFormLayout(self)
        self.role_combo = QComboBox()
        self.role_combo.addItems(["junior", "senior", "manager", "partner", "admin"])
        self.role_combo.setCurrentText(staff.role)
        self.active_check = QCheckBox("Account active")
        self.active_check.setChecked(staff.is_active)
        self.rule_approver_check = QCheckBox("Can approve rule versions")
        self.rule_approver_check.setChecked(staff.can_approve_rules)
        self.reason_input = QLineEdit()
        self.reason_input.setPlaceholderText("Required audit reason")
        form.addRow("Role", self.role_combo)
        form.addRow("Account", self.active_check)
        form.addRow("Rules", self.rule_approver_check)
        form.addRow("Reason", self.reason_input)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class StaffAccessView(QWidget):
    """Manage company staff profiles and access to client source files."""

    def __init__(
        self,
        service: UserAdminService,
        client_service: ClientService,
        actor: UserProfileDTO,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.client_service = client_service
        self.actor = actor
        self._staff: list[UserProfileDTO] = []
        self._clients: list[ClientDTO] = []
        self._members: list[ClientMemberDTO] = []
        self._selected_staff: UserProfileDTO | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        header = QHBoxLayout()
        title = QLabel("Staff & Client Access")
        title.setObjectName("ViewTitle")
        header.addWidget(title)
        header.addStretch(1)
        self.invite_btn = QPushButton("Invite Staff")
        self.invite_btn.clicked.connect(self._invite_staff)
        header.addWidget(self.invite_btn)
        self.edit_btn = QPushButton("Edit Staff Access")
        self.edit_btn.setProperty("secondary", True)
        self.edit_btn.setEnabled(False)
        self.edit_btn.clicked.connect(self._edit_staff)
        header.addWidget(self.edit_btn)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setProperty("secondary", True)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)
        layout.addLayout(header)

        self.status_label = QLabel(
            "Invites are limited to the configured company email domain."
        )
        self.status_label.setObjectName("WorkspaceHint")
        layout.addWidget(self.status_label)

        splitter = QSplitter()
        self.staff_table = QTableWidget(0, 5)
        self.staff_table.setHorizontalHeaderLabels(
            ["Staff member", "Company email", "Role", "Account", "Rule approval"]
        )
        self.staff_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.staff_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.staff_table.itemSelectionChanged.connect(self._on_staff_selected)
        splitter.addWidget(self.staff_table)

        access_panel = QWidget()
        access_layout = QVBoxLayout(access_panel)
        access_layout.setContentsMargins(8, 0, 0, 0)
        access_layout.addWidget(QLabel("Client file access"))
        self.client_combo = QComboBox()
        self.client_combo.currentIndexChanged.connect(self._refresh_members)
        access_layout.addWidget(self.client_combo)
        self.access_table = QTableWidget(0, 3)
        self.access_table.setHorizontalHeaderLabels(["Staff member", "Role", "Access"])
        self.access_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.access_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        access_layout.addWidget(self.access_table, 1)
        self.access_btn = QPushButton("Grant File Access")
        self.access_btn.setProperty("secondary", True)
        self.access_btn.setEnabled(False)
        self.access_btn.clicked.connect(self._toggle_client_access)
        access_layout.addWidget(self.access_btn)
        splitter.addWidget(access_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)
        self.refresh()

    def refresh(self) -> None:
        self.refresh_btn.setEnabled(False)

        def _staff_loaded(value: object) -> None:
            self.refresh_btn.setEnabled(True)
            if isinstance(value, list):
                self.set_staff(value)
            run_in_background(
                lambda: self.client_service.list_clients(active_only=True),
                on_success=self._set_clients,
                on_error=self._show_error,
            )

        run_in_background(
            self.service.list_staff,
            self.actor,
            on_success=_staff_loaded,
            on_error=lambda code, message: self._refresh_failed(code, message),
        )

    def set_staff(self, staff: list[UserProfileDTO]) -> None:
        self._staff = list(staff)
        self.staff_table.setRowCount(len(staff))
        for row, member in enumerate(staff):
            values = (
                member.full_name,
                member.email,
                member.role.title(),
                "Active" if member.is_active else "Inactive",
                "Enabled" if member.can_approve_rules else "No",
            )
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, member.id)
                self.staff_table.setItem(row, column, item)
        self.staff_table.resizeColumnsToContents()

    def _set_clients(self, value: object) -> None:
        if not isinstance(value, list):
            return
        previous_id = getattr(self.client_combo.currentData(), "id", None)
        self._clients = value
        self.client_combo.clear()
        for client in self._clients:
            self.client_combo.addItem(f"{client.code} — {client.legal_name}", client)
        if previous_id is not None:
            for index, client in enumerate(self._clients):
                if client.id == previous_id:
                    self.client_combo.setCurrentIndex(index)
                    break
        self._refresh_members()

    def _on_staff_selected(self) -> None:
        row = self.staff_table.currentRow()
        self._selected_staff = self._staff[row] if 0 <= row < len(self._staff) else None
        self.edit_btn.setEnabled(self._selected_staff is not None)
        self.access_btn.setEnabled(self._selected_staff is not None)
        self._render_members()

    def _refresh_members(self, _index: int = -1) -> None:
        client = self.client_combo.currentData()
        if not isinstance(client, ClientDTO):
            self._members = []
            self._render_members()
            return
        run_in_background(
            self.service.list_client_members,
            self.actor,
            client.id,
            on_success=lambda value: self._set_members(value),
            on_error=self._show_error,
        )

    def _set_members(self, value: object) -> None:
        if isinstance(value, list):
            self._members = value
            self._render_members()

    def _render_members(self) -> None:
        client = self.client_combo.currentData()
        selected_id = self._selected_staff.id if self._selected_staff else None
        self.access_table.setRowCount(len(self._members))
        for row, member in enumerate(self._members):
            for column, text in enumerate(
                (
                    member.full_name,
                    member.role.title(),
                    "Granted" if member.can_view_files else "No",
                )
            ):
                item = QTableWidgetItem(text)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, member.user_id)
                self.access_table.setItem(row, column, item)
            if member.user_id == selected_id:
                self.access_table.selectRow(row)
        if isinstance(client, ClientDTO) and selected_id is not None:
            granted = any(
                member.user_id == selected_id and member.can_view_files for member in self._members
            )
            self.access_btn.setText("Revoke File Access" if granted else "Grant File Access")
        self.access_table.resizeColumnsToContents()

    def _invite_staff(self) -> None:
        dialog = _InviteStaffDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.invite_btn.setEnabled(False)

        def _success(_value: object) -> None:
            self.invite_btn.setEnabled(True)
            self.status_label.setText(
                "Invitation sent with junior access. Review and set the role."
            )
            self.refresh()

        run_in_background(
            self.service.invite_staff,
            self.actor,
            dialog.email_input.text(),
            dialog.name_input.text(),
            on_success=_success,
            on_error=lambda code, message: self._operation_failed(self.invite_btn, code, message),
        )

    def _edit_staff(self) -> None:
        staff = self._selected_staff
        if staff is None:
            return
        dialog = _StaffProfileDialog(staff, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.edit_btn.setEnabled(False)
        run_in_background(
            self.service.update_profile,
            self.actor,
            staff.id,
            role=dialog.role_combo.currentText(),
            can_approve_rules=dialog.rule_approver_check.isChecked(),
            is_active=dialog.active_check.isChecked(),
            reason=dialog.reason_input.text(),
            on_success=lambda _profile: self._update_succeeded("Staff access updated."),
            on_error=lambda code, message: self._operation_failed(self.edit_btn, code, message),
        )

    def _toggle_client_access(self) -> None:
        staff = self._selected_staff
        client = self.client_combo.currentData()
        if staff is None or not isinstance(client, ClientDTO):
            return
        currently_granted = any(
            member.user_id == staff.id and member.can_view_files for member in self._members
        )
        self.access_btn.setEnabled(False)
        run_in_background(
            self.service.set_client_access,
            self.actor,
            client.id,
            staff.id,
            can_view_files=not currently_granted,
            on_success=lambda _result: self._update_succeeded("Client file access updated."),
            on_error=lambda code, message: self._operation_failed(
                self.access_btn, code, message
            ),
        )

    def _update_succeeded(self, message: str) -> None:
        self.status_label.setText(message)
        self.edit_btn.setEnabled(self._selected_staff is not None)
        self.access_btn.setEnabled(self._selected_staff is not None)
        self.refresh()

    def _operation_failed(self, button: QPushButton, code: str, message: str) -> None:
        button.setEnabled(True)
        self._show_error(code, message)

    def _refresh_failed(self, code: str, message: str) -> None:
        self.refresh_btn.setEnabled(True)
        self._show_error(code, message)

    def _show_error(self, code: str, message: str) -> None:
        self.status_label.setText(f"{code}: {message}")
        QMessageBox.warning(self, code, message)
