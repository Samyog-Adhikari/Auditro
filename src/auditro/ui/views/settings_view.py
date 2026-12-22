"""PySide6 Settings view: Tesseract check, Drive OAuth, and app environment."""

from __future__ import annotations

import secrets
import shutil
from pathlib import Path

from PySide6.QtCore import QSettings, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from auditro import __version__
from auditro.core.config import Settings
from auditro.core.exceptions import GateError
from auditro.data.dtos import UserProfileDTO
from auditro.services.ai_advisor import FREE_MODELS, AIAdvisorService
from auditro.services.drive_oauth_callback import DriveOAuthCallbackReceiver
from auditro.services.drive_service import DriveService, generate_pkce_pair
from auditro.ui.workers import run_in_background


class SettingsView(QWidget):
    """Desktop application settings (Tesseract, Google Drive OAuth, OpenRouter AI)."""

    scan_watch_folder_changed = Signal(str)
    notifications_changed = Signal(bool)

    def __init__(
        self,
        settings: Settings,
        *,
        drive_service: DriveService | None = None,
        actor: UserProfileDTO | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.drive_service = drive_service or DriveService(
            client_id=settings.google_oauth_client_id,
            redirect_uri=settings.google_oauth_redirect_uri,
        )
        self.actor = actor
        self._user_settings = QSettings("Auditro", "Auditro")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        title = QLabel("Settings & Integrations")
        title.setObjectName("ViewTitle")
        layout.addWidget(title)

        # 1. Local Tesseract 5 OCR
        ocr_box = QGroupBox("Local Tesseract 5 OCR")
        ocr_form = QFormLayout(ocr_box)
        self.tesseract_input = QLineEdit(str(settings.tesseract_path or ""))
        self.tesseract_input.setPlaceholderText(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
        self.tesseract_status = QLabel("Not checked")
        check_btn = QPushButton("Check Tesseract")
        check_btn.setProperty("secondary", True)
        check_btn.clicked.connect(self.check_tesseract)
        row = QHBoxLayout()
        row.addWidget(self.tesseract_input, 1)
        row.addWidget(check_btn)
        ocr_form.addRow("Tesseract Path", row)
        ocr_form.addRow("Status", self.tesseract_status)
        layout.addWidget(ocr_box)

        # 2. Local scanner watch folder
        scan_box = QGroupBox("Scanner Watch Folder")
        scan_form = QFormLayout(scan_box)
        self.scan_watch_folder_input = QLineEdit(
            str(self._user_settings.value("scan/watch_folder", "", type=str))
        )
        self.scan_watch_folder_input.setReadOnly(True)
        scan_btns = QHBoxLayout()
        choose_scan_btn = QPushButton("Choose Folder")
        choose_scan_btn.setProperty("secondary", True)
        choose_scan_btn.clicked.connect(self._choose_scan_watch_folder)
        clear_scan_btn = QPushButton("Clear")
        clear_scan_btn.setProperty("secondary", True)
        clear_scan_btn.clicked.connect(lambda: self._set_scan_watch_folder(""))
        scan_btns.addWidget(self.scan_watch_folder_input, 1)
        scan_btns.addWidget(choose_scan_btn)
        scan_btns.addWidget(clear_scan_btn)
        scan_form.addRow("Watch for new scans", scan_btns)
        scan_form.addRow(
            "Status",
            QLabel(
                "Stable PDF and image files appear in Check File. "
                "Nothing is submitted automatically."
            ),
        )
        layout.addWidget(scan_box)

        # 2. Per-User Google Drive OAuth
        drive_box = QGroupBox("Google Drive (Per-User OAuth PKCE)")
        drive_form = QFormLayout(drive_box)
        self.drive_status = QLabel("Checking...")
        self.link_drive_btn = QPushButton("Link Google Drive")
        self.link_drive_btn.setProperty("secondary", True)
        self.link_drive_btn.clicked.connect(self._link_drive)
        self.unlink_drive_btn = QPushButton("Unlink Drive")
        self.unlink_drive_btn.setProperty("secondary", True)
        self.unlink_drive_btn.clicked.connect(self._unlink_drive)
        drive_form.addRow("Account Status", self.drive_status)
        drive_form.addRow("Google Account", self.link_drive_btn)
        drive_form.addRow("", self.unlink_drive_btn)
        layout.addWidget(drive_box)

        # 3. Optional OpenRouter Free AI
        ai_box = QGroupBox("Optional OpenRouter Free AI (Advisory Only, PII-Redacted)")
        ai_form = QFormLayout(ai_box)
        self.ai_key_input = QLineEdit()
        self.ai_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.ai_key_input.setPlaceholderText("sk-or-v1-... (stored in Windows Credential Manager)")
        has_ai_key = bool(AIAdvisorService.load_api_key())
        if has_ai_key:
            self.ai_key_input.setPlaceholderText("Saved in Windows Credential Manager")

        self.ai_model_combo = QComboBox()
        self.ai_model_combo.addItems(list(FREE_MODELS))
        saved_model = AIAdvisorService.load_model()
        saved_index = self.ai_model_combo.findText(saved_model)
        if saved_index >= 0:
            self.ai_model_combo.setCurrentIndex(saved_index)
        self.ai_opt_in_checkbox = QCheckBox("Enable AI Advisory (Info only)")
        self.ai_opt_in_checkbox.setChecked(AIAdvisorService.is_enabled())
        self.ai_opt_in_checkbox.setEnabled(has_ai_key)
        self.ai_opt_in_checkbox.toggled.connect(self._set_ai_enabled)
        self.ai_model_combo.currentTextChanged.connect(AIAdvisorService.save_model)
        self.ai_status = QLabel()

        ai_btns = QHBoxLayout()
        save_ai_btn = QPushButton("Save Key")
        save_ai_btn.clicked.connect(self._save_ai_key)
        clear_ai_btn = QPushButton("Clear Key")
        clear_ai_btn.setProperty("secondary", True)
        clear_ai_btn.clicked.connect(self._clear_ai_key)
        ai_btns.addWidget(save_ai_btn)
        ai_btns.addWidget(clear_ai_btn)
        ai_btns.addStretch(1)

        ai_form.addRow("API Key", self.ai_key_input)
        ai_form.addRow("Free Model", self.ai_model_combo)
        ai_form.addRow("Opt in", self.ai_opt_in_checkbox)
        ai_form.addRow("", ai_btns)
        ai_form.addRow("Policy", self.ai_status)
        layout.addWidget(ai_box)

        # 4. Environment Info
        env_box = QGroupBox("Application Info")
        env_form = QFormLayout(env_box)
        env_form.addRow("Version", QLabel(f"Auditro v{__version__}"))
        sb_state = (
            "Configured"
            if bool(settings.supabase_url and settings.supabase_anon_key)
            else "Offline / Not Configured"
        )
        env_form.addRow("Supabase", QLabel(sb_state))
        layout.addWidget(env_box)

        self.notifications_checkbox = QCheckBox("Show task and ticket notifications")
        notifications_enabled = self._user_settings.value(
            "notifications/enabled", True, type=bool
        )
        self.notifications_checkbox.setChecked(bool(notifications_enabled))
        self.notifications_checkbox.toggled.connect(self._set_notifications_enabled)
        layout.addWidget(self.notifications_checkbox)
        layout.addStretch(1)

        self.check_tesseract()
        self.refresh_drive_status()
        self._update_ai_status()

    def check_tesseract(self) -> bool:
        """Check whether configured or PATH tesseract.exe exists."""
        custom = self.tesseract_input.text().strip()
        found = bool(custom and Path(custom).is_file()) or bool(shutil.which("tesseract"))
        self.tesseract_status.setText(
            "Available (local)" if found else "Not found — install Tesseract 5 for OCR"
        )
        return found

    @property
    def scan_watch_folder(self) -> str:
        """Current per-user scanner watch folder path."""
        return str(self.scan_watch_folder_input.text()).strip()

    def _choose_scan_watch_folder(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self, "Choose Scanner Watch Folder", self.scan_watch_folder
        )
        if selected:
            self._set_scan_watch_folder(selected)

    def _set_scan_watch_folder(self, folder: str) -> None:
        """Save a user-selected folder and update the active Check File view."""
        normalized = str(Path(folder).expanduser().resolve()) if folder else ""
        self.scan_watch_folder_input.setText(normalized)
        self._user_settings.setValue("scan/watch_folder", normalized)
        self.scan_watch_folder_changed.emit(normalized)

    @property
    def notifications_enabled(self) -> bool:
        """Return the per-user desktop notification preference."""
        return self.notifications_checkbox.isChecked()

    def _set_notifications_enabled(self, enabled: bool) -> None:
        self._user_settings.setValue("notifications/enabled", enabled)
        self.notifications_changed.emit(enabled)

    def refresh_drive_status(self) -> None:
        if not self.actor:
            self.drive_status.setText("Sign in to link Google Drive")
            self.link_drive_btn.setEnabled(False)
            self.unlink_drive_btn.setEnabled(False)
            return
        linked = self.drive_service.is_linked(self.actor.email)
        self.drive_status.setText(
            f"Linked ({self.actor.email})" if linked else f"Not linked ({self.actor.email})"
        )
        self.link_drive_btn.setEnabled(bool(self.drive_service.client_id))
        self.unlink_drive_btn.setEnabled(linked)

    def _link_drive(self) -> None:
        if self.actor is None:
            self.drive_status.setText("Sign in before linking Google Drive.")
            return
        if not self.drive_service.client_id:
            self.drive_status.setText(
                "Set GOOGLE_OAUTH_CLIENT_ID before linking Google Drive."
            )
            return
        state = secrets.token_urlsafe(32)
        verifier, challenge = generate_pkce_pair()
        try:
            callback = DriveOAuthCallbackReceiver(self.drive_service.redirect_uri, state)
            auth_url = self.drive_service.build_auth_url(
                state=state, code_challenge=challenge
            )
        except GateError as exc:
            self.drive_status.setText(exc.message)
            return
        if not QDesktopServices.openUrl(QUrl(auth_url)):
            callback.close()
            self.drive_status.setText("Could not open the Google sign-in page.")
            return

        actor_email = self.actor.email
        self.link_drive_btn.setEnabled(False)
        self.drive_status.setText("Complete Google sign-in in your browser…")

        def _link_account() -> dict[str, object]:
            code = callback.wait_for_code()
            return self.drive_service.exchange_code(
                user_email=actor_email,
                code=code,
                code_verifier=verifier,
            )

        def _on_ok(_tokens: object) -> None:
            if not isValid(self):
                return
            self.refresh_drive_status()
            self.drive_status.setText(f"Linked ({actor_email})")

        def _on_error(_code: str, message: str) -> None:
            if not isValid(self):
                return
            self.refresh_drive_status()
            self.drive_status.setText(f"Google Drive link failed: {message}")

        run_in_background(_link_account, on_success=_on_ok, on_error=_on_error)

    def _unlink_drive(self) -> None:
        if self.actor:
            self.drive_service.unlink(self.actor.email)
            self.refresh_drive_status()

    def _save_ai_key(self) -> None:
        key = self.ai_key_input.text().strip()
        if key:
            AIAdvisorService.save_api_key(key)
            self.ai_key_input.clear()
            self.ai_key_input.setPlaceholderText("Saved in Windows Credential Manager")
            self.ai_opt_in_checkbox.setEnabled(True)
            self.ai_status.setText("Key saved. AI stays off until you enable the opt-in.")

    def _clear_ai_key(self) -> None:
        AIAdvisorService.clear_api_key()
        self.ai_key_input.clear()
        self.ai_key_input.setPlaceholderText("sk-or-v1-... (stored in Windows Credential Manager)")
        self.ai_opt_in_checkbox.blockSignals(True)
        self.ai_opt_in_checkbox.setChecked(False)
        self.ai_opt_in_checkbox.setEnabled(False)
        self.ai_opt_in_checkbox.blockSignals(False)
        self.ai_status.setText("OpenRouter key removed. Advisory requests are disabled.")

    def _set_ai_enabled(self, enabled: bool) -> None:
        """Persist the user's explicit opt-in state in the current OS profile."""
        if not AIAdvisorService.set_enabled(enabled):
            self.ai_opt_in_checkbox.blockSignals(True)
            self.ai_opt_in_checkbox.setChecked(False)
            self.ai_opt_in_checkbox.blockSignals(False)
            self.ai_status.setText("Save a personal API key before enabling AI Advisory.")
            return
        self._update_ai_status()

    def _update_ai_status(self) -> None:
        if AIAdvisorService.is_enabled():
            self.ai_status.setText(
                "Enabled by you. Prompts are PII-redacted; responses are advisory only."
            )
        elif AIAdvisorService.load_api_key():
            self.ai_status.setText("Key saved. AI is off until you enable the opt-in.")
        else:
            self.ai_status.setText("Disabled. Save your key and opt in before any request is sent.")
