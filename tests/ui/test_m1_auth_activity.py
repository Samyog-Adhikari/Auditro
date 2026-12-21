"""Headless PySide6 tests for M1-T3 LoginView and Admin ActivityView."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from pytestqt.qtbot import QtBot

from auditro.data.dtos import ActivityItemDTO, UserProfileDTO
from auditro.services.activity_service import ActivityService
from auditro.services.auth_service import AuthService
from auditro.ui.views.activity_view import ActivityView
from auditro.ui.views.login_view import LoginView


class _DummyStore:
    def save_session_tokens(self, _a: str, _r: str) -> None:
        pass

    def load_session_tokens(self) -> tuple[str | None, str | None]:
        return None, None

    def clear_session_tokens(self) -> None:
        pass


class _DummyAuthRepo:
    def sign_in_with_password(self, email: str, password: str) -> tuple[UserProfileDTO, str, str]:
        del password
        return UserProfileDTO(id="u1", email=email, full_name="Admin", role="admin"), "a", "r"

    def restore_session(self, _a: str, _r: str) -> tuple[UserProfileDTO, str, str]:
        raise RuntimeError("unused")

    def sign_out(self) -> None:
        pass


class _DummyActivityRepo:
    def list_activity(self, **_kw: object) -> list[ActivityItemDTO]:
        return []


def test_login_view_validation_and_error_display(qtbot: QtBot) -> None:
    svc = AuthService(repo=_DummyAuthRepo(), store=_DummyStore())  # type: ignore[arg-type]
    view = LoginView(svc, Path("assets"))
    qtbot.addWidget(view)

    view.submit_btn.click()
    assert not view.error_label.isHidden()
    assert "both email and password" in view.error_label.text()


def test_activity_view_renders_and_filters(qtbot: QtBot) -> None:
    admin = UserProfileDTO(id="u1", email="ad@firm.com.np", full_name="Admin", role="admin")
    svc = ActivityService(repo=_DummyActivityRepo())  # type: ignore[arg-type]
    view = ActivityView(svc, admin)
    qtbot.addWidget(view)

    view.set_items(
        [
            ActivityItemDTO(
                id="1",
                at=datetime(2026, 12, 21, 9, 0, tzinfo=UTC),
                actor_name="Sita",
                action="task.claimed",
                entity_type="daily_task",
                entity_id="DT-0001",
                summary="Self-picked daily bill check",
            ),
            ActivityItemDTO(
                id="2",
                at=datetime(2026, 12, 21, 10, 0, tzinfo=UTC),
                actor_name="Ram",
                action="ticket.approved",
                entity_type="ticket",
                entity_id="QG-2083-0001",
                summary="Approved bill",
            ),
        ]
    )
    assert view.table.rowCount() == 2

    view.search_input.setText("sita")
    assert view.table.rowCount() == 1
    assert view.table.item(0, 2).text() == "Sita"  # type: ignore[union-attr]
