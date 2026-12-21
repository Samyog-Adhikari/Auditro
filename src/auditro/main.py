"""Desktop entry point for Auditro."""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from auditro.core.config import Settings
from auditro.core.logging import configure_logging
from auditro.ui.app_window import MainWindow
from auditro.ui.theme import build_stylesheet


def build_application(settings: Settings | None = None) -> tuple[QApplication, MainWindow]:
    """Create the QApplication and MainWindow instance."""
    cfg = settings or Settings()
    configure_logging()
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        app = QApplication(sys.argv)
    app.setApplicationName("Auditro")
    app.setStyleSheet(build_stylesheet())
    window = MainWindow(cfg)
    return app, window


def main() -> int:
    """Launch the Auditro Windows desktop application."""
    app, window = build_application()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
