"""PySide6 Login dialog/view for Supabase Auth."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from auditro.data.dtos import UserProfileDTO
from auditro.services.auth_service import AuthService
from auditro.ui.widgets.logo_widget import BrandLogoWidget
from auditro.ui.workers import run_in_background


class LoginView(QWidget):
    """Clean, centered sign-in view with brand logo slot and async auth."""

    authenticated = Signal(object)

    def __init__(
        self,
        auth_service: AuthService,
        assets_dir: Path,
        *,
        on_configure_hint: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.auth_service = auth_service
        self._on_configure_hint = on_configure_hint

        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame()
        card.setProperty("card", True)
        card.setFixedWidth(400)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(28, 28, 28, 28)
        layout.setSpacing(12)

        logo_row = QHBoxLayout()
        logo_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo_row.addWidget(BrandLogoWidget(assets_dir, size=56, parent=card))
        layout.addLayout(logo_row)

        title = QLabel("Auditro")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 22px; font-weight: 700; color: #0F172A;")
        layout.addWidget(title)

        subtitle = QLabel("Sign in with your firm account to access tasks and Quality Gate.")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color: #64748B; font-size: 12px;")
        layout.addWidget(subtitle)

        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(
            "background:#FEE2E2; color:#B91C1C; padding:8px; border-radius:6px; font-size:12px;"
        )
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.email_input = QLineEdit()
        self.email_input.setPlaceholderText("name@firm.com.np")
        self.email_input.setObjectName("login_email")

        self.password_input = QLineEdit()
        self.password_input.setPlaceholderText("Password")
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.setObjectName("login_password")
        self.password_input.returnPressed.connect(self._handle_submit)

        layout.addWidget(QLabel("Email"))
        layout.addWidget(self.email_input)
        layout.addWidget(QLabel("Password"))
        layout.addWidget(self.password_input)

        self.submit_btn = QPushButton("Sign In")
        self.submit_btn.clicked.connect(self._handle_submit)
        layout.addSpacing(4)
        layout.addWidget(self.submit_btn)

        self.status_label = QLabel("")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setStyleSheet("color:#64748B; font-size:11px;")
        layout.addWidget(self.status_label)

        outer.addWidget(card)

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self.submit_btn.setDisabled(busy)
        self.email_input.setDisabled(busy)
        self.password_input.setDisabled(busy)
        self.status_label.setText(message)

    def show_error(self, message: str) -> None:
        """Display an inline authentication error message."""
        self.error_label.setText(message)
        self.error_label.show()

    def _handle_submit(self) -> None:
        email = self.email_input.text().strip()
        password = self.password_input.text()
        if not email or not password:
            self.show_error("Please enter both email and password.")
            return
        self.error_label.hide()
        self._set_busy(True, "Signing in...")

        def _on_ok(profile: UserProfileDTO) -> None:
            self._set_busy(False, "")
            self.password_input.clear()
            self.authenticated.emit(profile)

        def _on_err(_code: str, message: str) -> None:
            self._set_busy(False, "")
            self.show_error(message)

        run_in_background(
            self.auth_service.sign_in,
            email,
            password,
            on_success=_on_ok,
            on_error=_on_err,
        )
