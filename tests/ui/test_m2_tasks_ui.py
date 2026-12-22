"""Headless PySide6 tests for M2-T2 MasterTasksView and DailyTasksView."""
from __future__ import annotations

from datetime import date

from PySide6.QtWidgets import QPushButton
from pytestqt.qtbot import QtBot

from auditro.data.dtos import DailyTaskDTO, MasterTaskDTO, UserProfileDTO
from auditro.services.task_service import TaskService
from auditro.ui.views.daily_tasks_view import DailyTasksView
from auditro.ui.views.master_tasks_view import MasterTasksView


class _StubRepo:
    pass


def test_daily_tasks_shared_owner_visibility_and_tabs(qtbot: QtBot) -> None:
    sita = UserProfileDTO(id="u1", email="sita@firm.com.np", full_name="Sita", role="junior")
    svc = TaskService(repo=_StubRepo())  # type: ignore[arg-type]
    view = DailyTasksView(svc, sita)
    qtbot.addWidget(view)

    assert view.generate_btn.isHidden()

    items = [
        DailyTaskDTO(
            id="t1",
            task_code="DT-0001",
            task_date_ad=date(2026, 12, 21),
            task_date_bs="2083-09-06",
            title="Open Bill Task",
            gate="bill",
            status="Open",
        ),
        DailyTaskDTO(
            id="t2",
            task_code="DT-0002",
            task_date_ad=date(2026, 12, 21),
            task_date_bs="2083-09-06",
            title="Ram VAT Task",
            gate="vat",
            status="Claimed",
            assigned_to="u2",
            assigned_to_name="Ram",
            assignment_source="self_pick",
        ),
        DailyTaskDTO(
            id="t3",
            task_code="DT-0003",
            task_date_ad=date(2026, 12, 21),
            task_date_bs="2083-09-06",
            title="Sita TDS Task",
            gate="tds",
            status="Assigned",
            assigned_to="u1",
            assigned_to_name="Sita",
            assignment_source="admin",
        ),
        DailyTaskDTO(
            id="t4",
            task_code="DT-0004",
            task_date_ad=date(2026, 12, 21),
            task_date_bs="2083-09-06",
            title="Sita in progress bill",
            gate="bill",
            status="InProgress",
            assigned_to="u1",
            assigned_to_name="Sita",
            assignment_source="admin",
        ),
    ]
    view.set_items(items)
    assert view.table.rowCount() == 4
    assert "Open (Unassigned)" in view.table.item(0, 5).text()  # type: ignore[union-attr]
    assert "Picked by: Ram" in view.table.item(1, 5).text()  # type: ignore[union-attr]
    assert "Assigned to: Sita" in view.table.item(2, 5).text()  # type: ignore[union-attr]

    view.set_scope("open")
    assert view.table.rowCount() == 1
    view.set_scope("others")
    assert view.table.rowCount() == 1
    view.set_scope("mine")
    assert view.table.rowCount() == 2
    view.set_scope("all")
    own_gate_actions = view.table.cellWidget(3, 7).findChildren(QPushButton)  # type: ignore[union-attr]
    other_gate_actions = view.table.cellWidget(1, 7).findChildren(QPushButton)  # type: ignore[union-attr]
    assert any(button.text() == "Check" for button in own_gate_actions)
    assert all(button.text() != "Check" for button in other_gate_actions)


def test_daily_task_comments_button_is_scoped_to_assignee_and_manager(qtbot: QtBot) -> None:
    sita = UserProfileDTO(id="u1", email="sita@firm.com.np", full_name="Sita", role="junior")
    admin = UserProfileDTO(id="u3", email="admin@firm.com.np", full_name="Admin", role="admin")
    tasks = [
        DailyTaskDTO(
            id="mine",
            task_code="DT-0004",
            task_date_ad=date(2026, 12, 21),
            task_date_bs="2083-09-06",
            title="Assigned to Sita",
            status="Claimed",
            assigned_to="u1",
        ),
        DailyTaskDTO(
            id="theirs",
            task_code="DT-0005",
            task_date_ad=date(2026, 12, 21),
            task_date_bs="2083-09-06",
            title="Assigned to Ram",
            status="Claimed",
            assigned_to="u2",
        ),
        DailyTaskDTO(
            id="open",
            task_code="DT-0006",
            task_date_ad=date(2026, 12, 21),
            task_date_bs="2083-09-06",
            title="Open team task",
            status="Open",
        ),
    ]
    service = TaskService(repo=_StubRepo())  # type: ignore[arg-type]
    staff_view = DailyTasksView(service, sita)
    qtbot.addWidget(staff_view)
    staff_view.set_items(tasks)
    mine_buttons = staff_view.table.cellWidget(0, 7).findChildren(QPushButton)  # type: ignore[union-attr]
    theirs_buttons = staff_view.table.cellWidget(1, 7).findChildren(QPushButton)  # type: ignore[union-attr]
    open_buttons = staff_view.table.cellWidget(2, 7).findChildren(QPushButton)  # type: ignore[union-attr]
    assert any(button.text() == "Comments" for button in mine_buttons)
    assert all(button.text() != "Comments" for button in theirs_buttons)
    assert all(button.text() != "Comments" for button in open_buttons)

    manager_view = DailyTasksView(service, admin)
    qtbot.addWidget(manager_view)
    manager_view.set_items(tasks)
    manager_buttons = manager_view.table.cellWidget(2, 7).findChildren(QPushButton)  # type: ignore[union-attr]
    assert any(button.text() == "Comments" for button in manager_buttons)


def test_master_tasks_permissions_and_rendering(qtbot: QtBot) -> None:
    admin = UserProfileDTO(id="u3", email="admin@firm.com.np", full_name="Admin", role="admin")
    svc = TaskService(repo=_StubRepo())  # type: ignore[arg-type]
    view = MasterTasksView(svc, admin)
    qtbot.addWidget(view)

    assert not view.add_btn.isHidden()
    view.set_items(
        [
            MasterTaskDTO(
                id="m1",
                code="MT-0001",
                title="Daily Bill Review",
                client_code="ACME",
                gate="bill",
                priority="high",
                recurrence="daily",
            )
        ]
    )
    assert view.table.rowCount() == 1
    assert view.table.item(0, 0).text() == "MT-0001"  # type: ignore[union-attr]
