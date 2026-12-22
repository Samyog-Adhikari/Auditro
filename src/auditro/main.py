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
from auditro.ui.workers import run_in_background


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

        login_view: LoginView | None = None

        def _on_login(profile: object) -> None:
            nonlocal login_view
            if not isinstance(profile, UserProfileDTO):
                return
            if login_view is not None:
                login_view.close()
            login_view = None
            window.bind_workspace(profile, gateway=gateway)
            window.show()

        def _create_login(*, show: bool = False) -> LoginView:
            nonlocal login_view
            login_view = LoginView(auth_svc, cfg.assets_dir)
            login_view.authenticated.connect(_on_login)
            window._login_view = login_view  # type: ignore[attr-defined]
            if show:
                login_view.show()
            return login_view

        def _sign_out() -> None:
            window.sign_out_btn.setDisabled(True)

            def _on_signed_out(_result: object) -> None:
                window.sign_out_btn.setDisabled(False)
                window.hide()
                _create_login(show=True)

            def _on_sign_out_error(code: str, message: str) -> None:
                window.sign_out_btn.setDisabled(False)
                window.show_error(code, message)

            run_in_background(
                auth_svc.sign_out,
                on_success=_on_signed_out,
                on_error=_on_sign_out_error,
            )

        window.sign_out_requested.connect(_sign_out)
        if restored is not None:
            window.bind_workspace(restored, gateway=gateway)
        else:
            _create_login()
    else:
        local_actor = UserProfileDTO(
            id="local-offline",
            email="local@auditro.desktop",
            full_name="Local User",
            role="junior",
            can_approve_rules=False,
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
