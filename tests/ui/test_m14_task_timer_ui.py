"""Daily Task time controls call only the matching user's timer service."""
from __future__ import annotations

from datetime import date

from PySide6.QtWidgets import QPushButton
from pytestqt.qtbot import QtBot

from auditro.data.dtos import DailyTaskDTO, TaskTimeEntryDTO, TaskTimeSummaryDTO, UserProfileDTO
from auditro.ui.views.daily_tasks_view import DailyTasksView


def test_daily_task_timer_buttons_follow_active_entry(qtbot: QtBot) -> None:
    actor = UserProfileDTO(
        id="staff-1",
        email="staff@firm.example",
        full_name="Staff",
        role="junior",
    )
    task = DailyTaskDTO(
        id="task-1",
        task_code="DT-1",
        task_date_ad=date(2026, 1, 10),
        task_date_bs="2082-09-26",
        title="Reconcile statement",
        status="InProgress",
        assigned_to="staff-1",
        estimated_minutes=45,
    )

    class _TaskService:
        def list_daily_tasks(self, *_args: object, **_kwargs: object) -> list[DailyTaskDTO]:
            return [task]

    class _TimeService:
        def __init__(self) -> None:
            self.action = ""

        def list_summaries(
            self, _actor: UserProfileDTO, tasks: list[DailyTaskDTO]
        ) -> list[TaskTimeSummaryDTO]:
            assert tasks == [task]
            entry = TaskTimeEntryDTO(
                id="timer-1",
                daily_task_id="task-1",
                user_id="staff-1",
                status="paused",
                elapsed_seconds=1800,
            )
            return [
                TaskTimeSummaryDTO(
                    daily_task_id="task-1", elapsed_seconds=1800, active_entry=entry
                )
            ]

        def resume(self, *_args: object) -> TaskTimeEntryDTO:
            self.action = "resume"
            return TaskTimeEntryDTO(
                id="timer-1",
                daily_task_id="task-1",
                user_id="staff-1",
                status="running",
            )

        def stop(self, *_args: object) -> TaskTimeEntryDTO:
            self.action = "stop"
            return TaskTimeEntryDTO(
                id="timer-1",
                daily_task_id="task-1",
                user_id="staff-1",
                status="stopped",
            )

    timer = _TimeService()
    view = DailyTasksView(
        _TaskService(), actor, task_time_service=timer  # type: ignore[arg-type]
    )
    qtbot.addWidget(view)
    view.set_items([task])
    qtbot.waitUntil(lambda: "30 / 45 min" in view.table.item(0, 6).text(), timeout=3000)
    action_widget = view.table.cellWidget(0, 7)
    assert action_widget is not None
    buttons = action_widget.findChildren(QPushButton)
    labels = {button.text() for button in buttons}
    assert {"Resume Timer", "Stop Timer"}.issubset(labels)


def test_daily_task_view_notifies_when_existing_task_becomes_assigned(qtbot: QtBot) -> None:
    actor = UserProfileDTO(
        id="staff-1",
        email="staff@firm.example",
        full_name="Staff",
        role="junior",
    )
    open_task = DailyTaskDTO(
        id="task-2",
        task_code="DT-2",
        task_date_ad=date(2026, 1, 10),
        task_date_bs="2082-09-26",
        title="Prepare VAT file",
        status="Open",
    )
    assigned_task = open_task.model_copy(
        update={"status": "Assigned", "assigned_to": actor.id, "assignment_source": "admin"}
    )

    class _TaskService:
        pass

    view = DailyTasksView(_TaskService(), actor)  # type: ignore[arg-type]
    qtbot.addWidget(view)
    received: list[tuple[str, str, str]] = []
    view.notification_requested.connect(lambda *values: received.append(values))
    view.set_items([open_task])
    view.set_items([assigned_task])

    assert received == [("daily_tasks", "task-2", "Task assigned: DT-2")]
    view.open_task("task-2")
    assert view.table.selectionModel().selectedRows()[0].row() == 0
