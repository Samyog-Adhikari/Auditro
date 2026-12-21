"""Headless PySide6 UI tests for M0-T2 MainWindow, role nav, logo slot, and worker."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from pytestqt.qtbot import QtBot

from auditro.core.config import Settings
from auditro.core.exceptions import GateError
from auditro.main import build_application
from auditro.ui.app_window import MainWindow
from auditro.ui.views.check_file_view import CheckFileView
from auditro.ui.widgets.logo_widget import BrandLogoWidget, resolve_logo_path
from auditro.ui.workers import TaskWorker


def test_main_window_role_visibility_and_logo_slot(qtbot: QtBot, tmp_path: Path) -> None:
    settings = Settings(auditor_env="test", assets_dir=Path("assets"))
    win = MainWindow(settings)
    qtbot.addWidget(win)

    assert resolve_logo_path(Path("assets")) is not None

    win.apply_role_visibility("junior", full_name="Sita Sharma")
    assert not win.nav_buttons["daily_tasks"].isHidden()
    assert win.nav_buttons["master_tasks"].isHidden()
    assert win.nav_buttons["activity"].isHidden()
    assert win.nav_buttons["reports"].isHidden()

    win.apply_role_visibility("admin", full_name="Admin User")
    assert not win.nav_buttons["master_tasks"].isHidden()
    assert not win.nav_buttons["activity"].isHidden()
    assert not win.nav_buttons["reports"].isHidden()

    win.show_error("CLAIM_CONFLICT", "Already claimed by Ram.")
    assert not win.toast_banner.isHidden()
    assert "Already claimed by Ram." in win.toast_label.text()

    # Fallback logo widget renders cleanly even when assets dir is empty
    fallback_logo = BrandLogoWidget(tmp_path, size=32)
    qtbot.addWidget(fallback_logo)
    assert resolve_logo_path(tmp_path) is None


def test_task_worker_emits_finished_and_error(qtbot: QtBot) -> None:
    results: list[Any] = []
    errors: list[tuple[str, str]] = []

    ok_worker = TaskWorker(lambda x: x * 2, 21)
    ok_worker.signals.finished.connect(results.append)
    ok_worker.run()
    assert results == [42]

    def _boom() -> None:
        raise GateError("Simulated failure", code="TEST_FAIL")

    err_worker = TaskWorker(_boom)
    err_worker.signals.error.connect(lambda c, m: errors.append((c, m)))
    err_worker.run()
    assert errors == [("TEST_FAIL", "Simulated failure")]


def test_build_application_binds_real_views_in_offline_mode(qtbot: QtBot) -> None:
    settings = Settings(auditor_env="test", assets_dir=Path("assets"), rules_dir=Path("rules"))
    _app, win = build_application(settings)
    qtbot.addWidget(win)
    idx = win.view_indices["check_file"]
    assert isinstance(win.stack.widget(idx), CheckFileView)
    assert "Offline" in win.connection_label.text()
