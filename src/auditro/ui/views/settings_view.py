"""PySide6 Settings view: Tesseract check, Drive OAuth, and app environment."""
from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from auditro import __version__
from auditro.core.config import Settings
from auditro.data.dtos import UserProfileDTO
from auditro.services.ai_advisor import FREE_MODELS, AIAdvisorService
from auditro.services.drive_service import DriveService


class SettingsView(QWidget):
    """Desktop application settings (Tesseract, Google Drive OAuth, OpenRouter AI)."""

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
        self.drive_service = drive_service or DriveService()
        self.actor = actor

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

        # 2. Per-User Google Drive OAuth
        drive_box = QGroupBox("Google Drive (Per-User OAuth PKCE)")
        drive_form = QFormLayout(drive_box)
        self.drive_status = QLabel("Checking...")
        self.unlink_drive_btn = QPushButton("Unlink Drive")
        self.unlink_drive_btn.setProperty("secondary", True)
        self.unlink_drive_btn.clicked.connect(self._unlink_drive)
        drive_form.addRow("Account Status", self.drive_status)
        drive_form.addRow("", self.unlink_drive_btn)
        layout.addWidget(drive_box)

        # 3. Optional OpenRouter Free AI
        ai_box = QGroupBox("Optional OpenRouter Free AI (Advisory Only, PII-Redacted)")
        ai_form = QFormLayout(ai_box)
        self.ai_key_input = QLineEdit()
        self.ai_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.ai_key_input.setPlaceholderText("sk-or-v1-... (stored in Windows Credential Manager)")
        if AIAdvisorService.load_api_key():
            self.ai_key_input.setPlaceholderText("Saved in Windows Credential Manager")

        self.ai_model_combo = QComboBox()
        self.ai_model_combo.addItems(list(FREE_MODELS))
        self.ai_status = QLabel("Advisory-only; never changes deterministic rule results.")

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
        layout.addStretch(1)

        self.check_tesseract()
        self.refresh_drive_status()

    def check_tesseract(self) -> bool:
        """Check whether configured or PATH tesseract.exe exists."""
        custom = self.tesseract_input.text().strip()
        found = bool(custom and Path(custom).is_file()) or bool(shutil.which("tesseract"))
        self.tesseract_status.setText(
            "Available (local)" if found else "Not found — install Tesseract 5 for OCR"
        )
        return found

    def refresh_drive_status(self) -> None:
        if not self.actor:
            self.drive_status.setText("Sign in to link Google Drive")
            self.unlink_drive_btn.setEnabled(False)
            return
        linked = self.drive_service.is_linked(self.actor.email)
        self.drive_status.setText(
            f"Linked ({self.actor.email})" if linked else f"Not linked ({self.actor.email})"
        )
        self.unlink_drive_btn.setEnabled(linked)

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
            self.ai_status.setText("OpenRouter API key saved to Credential Manager.")

    def _clear_ai_key(self) -> None:
        AIAdvisorService.clear_api_key()
        self.ai_key_input.clear()
        self.ai_key_input.setPlaceholderText("sk-or-v1-... (stored in Windows Credential Manager)")
        self.ai_status.setText("OpenRouter API key removed.")
