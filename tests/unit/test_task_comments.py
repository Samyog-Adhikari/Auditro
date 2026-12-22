"""Task comment access and append validation tests."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import DailyTaskDTO, TaskCommentDTO, UserProfileDTO
from auditro.services.task_service import TaskService


class _FakeCommentRepo:
    def __init__(self) -> None:
        self.added: list[tuple[str, str]] = []
        self.comment = TaskCommentDTO(
            id="comment-1",
            daily_task_id="task-1",
            author_id="user-1",
            author_name="Sita",
            body="Reviewed the payment voucher.",
            created_at=datetime(2026, 12, 22, 6, 0, tzinfo=UTC),
        )

    def list_task_comments(self, task_id: str) -> list[TaskCommentDTO]:
        assert task_id == "task-1"
        return [self.comment]

    def add_task_comment(self, task_id: str, body: str) -> TaskCommentDTO:
        self.added.append((task_id, body))
        return self.comment.model_copy(update={"body": body})


@pytest.fixture
def task() -> DailyTaskDTO:
    return DailyTaskDTO(
        id="task-1",
        task_code="DT-20830907-0001",
        task_date_ad=date(2026, 12, 22),
        task_date_bs="2083-09-07",
        title="Review payment voucher",
        assigned_to="user-1",
    )


def test_assignee_can_read_and_append_a_normalized_comment(task: DailyTaskDTO) -> None:
    repo = _FakeCommentRepo()
    service = TaskService(repo=repo)  # type: ignore[arg-type]
    assignee = UserProfileDTO(
        id="user-1", email="sita@firm.example", full_name="Sita", role="junior"
    )

    assert service.list_task_comments(assignee, task)[0].author_name == "Sita"
    created = service.add_task_comment(assignee, task, "  Please verify the bank line.  ")

    assert created.body == "Please verify the bank line."
    assert repo.added == [("task-1", "Please verify the bank line.")]


def test_manager_can_comment_on_an_unassigned_task(task: DailyTaskDTO) -> None:
    repo = _FakeCommentRepo()
    service = TaskService(repo=repo)  # type: ignore[arg-type]
    unassigned = task.model_copy(update={"assigned_to": None})
    manager = UserProfileDTO(
        id="manager-1", email="manager@firm.example", full_name="Manager", role="manager"
    )

    service.add_task_comment(manager, unassigned, "Assign this to the payroll team.")
    assert repo.added == [("task-1", "Assign this to the payroll team.")]


def test_other_staff_and_inactive_staff_cannot_access_task_comments(
    task: DailyTaskDTO,
) -> None:
    service = TaskService(repo=_FakeCommentRepo())  # type: ignore[arg-type]
    other = UserProfileDTO(
        id="user-2", email="ram@firm.example", full_name="Ram", role="junior"
    )
    inactive = UserProfileDTO(
        id="user-1",
        email="sita@firm.example",
        full_name="Sita",
        role="junior",
        is_active=False,
    )

    with pytest.raises(AccessDeniedError):
        service.list_task_comments(other, task)
    with pytest.raises(AccessDeniedError):
        service.add_task_comment(other, task, "Trying to post to another person's task.")
    with pytest.raises(AccessDeniedError):
        service.list_task_comments(inactive, task)


def test_comment_body_is_required_and_limited_to_2000_characters(task: DailyTaskDTO) -> None:
    service = TaskService(repo=_FakeCommentRepo())  # type: ignore[arg-type]
    assignee = UserProfileDTO(
        id="user-1", email="sita@firm.example", full_name="Sita", role="junior"
    )

    with pytest.raises(GateError, match="Enter a comment"):
        service.add_task_comment(assignee, task, "   ")
    with pytest.raises(GateError, match="2000 characters"):
        service.add_task_comment(assignee, task, "x" * 2001)
