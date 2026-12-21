"""Desktop entry point for Auditro."""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from auditro.core.config import Settings
from auditro.core.logging import configure_logging
from auditro.data.auth_store import CredentialStore
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import UserProfileDTO
from auditro.data.repositories.auth_repo import AuthRepository
from auditro.services.auth_service import AuthService
from auditro.ui.app_window import MainWindow
from auditro.ui.theme import build_stylesheet
from auditro.ui.views.login_view import LoginView


def build_application(settings: Settings | None = None) -> tuple[QApplication, MainWindow]:
    """Create the QApplication and MainWindow, wiring Supabase or local offline mode."""
    cfg = settings or Settings()
    configure_logging()
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        app = QApplication(sys.argv)
    app.setApplicationName("Auditro")
    app.setStyleSheet(build_stylesheet())

    window = MainWindow(cfg)
    if cfg.supabase_url and cfg.supabase_anon_key:
        gateway = SupabaseGateway(cfg)
        auth_svc = AuthService(AuthRepository(gateway), CredentialStore())
        restored = auth_svc.restore_session()
        if restored is not None:
            window.bind_workspace(restored, gateway=gateway)
        else:
            login = LoginView(auth_svc, cfg.assets_dir)

            def _on_login(profile: object) -> None:
                if isinstance(profile, UserProfileDTO):
                    login.close()
                    window.bind_workspace(profile, gateway=gateway)
                    window.show()

            login.authenticated.connect(_on_login)
            window._login_view = login  # type: ignore[attr-defined]
    else:
        local_actor = UserProfileDTO(
            id="local-offline",
            email="local@auditro.desktop",
            full_name="Local User",
            role="admin",
            can_approve_rules=True,
        )
        window.bind_workspace(local_actor, gateway=None)

    return app, window


def main() -> int:
    """Launch the Auditro Windows desktop application."""
    app, window = build_application()
    login_view = getattr(window, "_login_view", None)
    if login_view is not None:
        login_view.show()
    else:
        window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
