"""Unit tests for scoped reporting metrics and aggregation semantics."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import UserProfileDTO
from auditro.services.report_service import ReportService


def test_report_aggregates_sla_idle_state_and_task_time() -> None:
    now = datetime(2026, 12, 22, 12, tzinfo=UTC)
    summary = ReportService.summarize_rows(
        tasks=[
            {
                "id": "task-done",
                "status": "Done",
                "profiles": {"full_name": "Ram"},
                "master_tasks": {"est_minutes": 30},
            },
            {
                "id": "task-late",
                "status": "Assigned",
                "assigned_to": "u1",
                "due_at": (now - timedelta(hours=1)).isoformat(),
                "profiles": {"full_name": "Ram"},
                "master_tasks": {"est_minutes": 60},
            },
            {
                "id": "task-started",
                "status": "InProgress",
                "started_at": (now - timedelta(hours=1)).isoformat(),
                "master_tasks": {"est_minutes": 15},
            },
        ],
        tickets=[
            {
                "id": "ticket-1",
                "status": "ReadyForApproval",
                "current_round": 1,
                "updated_at": (now - timedelta(days=2)).isoformat(),
            }
        ],
        status_history=[
            {
                "ticket_id": "ticket-1",
                "status": "Failed",
                "entered_at": (now - timedelta(days=4)).isoformat(),
            },
            {
                "ticket_id": "ticket-1",
                "status": "ReadyForApproval",
                "entered_at": (now - timedelta(days=2)).isoformat(),
            },
        ],
        findings=[{"rule_id": "BILL-005"}],
        time_entries=[
            {"daily_task_id": "task-done", "elapsed_seconds": 3600, "status": "stopped"},
            {
                "daily_task_id": "task-late",
                "elapsed_seconds": 900,
                "status": "running",
                "started_at": (now - timedelta(minutes=10)).isoformat(),
            },
        ],
        now=now,
        date_from=date(2026, 12, 1),
        date_to=date(2026, 12, 22),
        client_id="c1",
        staff_id="u1",
    )

    assert summary.total_tasks == 3
    assert summary.completed_tasks == 1
    assert summary.overdue_tasks == 1
    assert summary.idle_tasks == 1
    assert summary.first_pass_rate == 100.0
    assert summary.average_current_state_days == [("ReadyForApproval", 2.0)]
    assert summary.average_state_duration_days == [("Failed", 2.0)]
    assert summary.estimated_minutes == 105
    assert summary.logged_minutes == 85.0
    assert summary.time_variance_minutes == -20.0
    assert summary.scope_client_id == "c1"
    assert summary.scope_staff_id == "u1"


def test_report_rejects_invalid_scope_and_inactive_staff() -> None:
    manager = UserProfileDTO(id="m1", email="m@example.test", full_name="Manager", role="manager")
    inactive = UserProfileDTO(
        id="m2",
        email="inactive@example.test",
        full_name="Inactive",
        role="manager",
        is_active=False,
    )
    service = ReportService(gateway=None)

    with pytest.raises(GateError, match="start date"):
        service.get_summary(manager, date_from=date(2026, 12, 23), date_to=date(2026, 12, 22))
    with pytest.raises(AccessDeniedError):
        service.get_filter_options(inactive)


def test_report_csv_contains_scope_and_displayed_metrics(tmp_path: Path) -> None:
    output = ReportService.export_csv(
        ReportService.summarize_rows(
            tasks=[{"status": "Open"}],
            tickets=[],
            findings=[],
            date_from=date(2026, 12, 1),
            date_to=date(2026, 12, 22),
            client_id="client-1",
            staff_id="staff-1",
        ),
        tmp_path / "scope.csv",
    )

    content = output.read_text(encoding="utf-8-sig")
    assert "2026-12-01" in content
    assert "client-1" in content
    assert "staff-1" in content
    assert "Overdue Tasks" in content
    assert "Ticket Status" in content


class _Response:
    def __init__(self, data: list[dict[str, Any]]) -> None:
        self.data = data


class _Query:
    def __init__(self, tables: dict[str, list[dict[str, Any]]], table_name: str) -> None:
        self.tables = tables
        self.table_name = table_name
        self.filters: list[tuple[str, str, object]] = []

    def select(self, _columns: str) -> _Query:
        return self

    def eq(self, column: str, value: object) -> _Query:
        self.filters.append(("eq", column, value))
        return self

    def gte(self, column: str, value: object) -> _Query:
        self.filters.append(("gte", column, value))
        return self

    def lte(self, column: str, value: object) -> _Query:
        self.filters.append(("lte", column, value))
        return self

    def lt(self, column: str, value: object) -> _Query:
        self.filters.append(("lt", column, value))
        return self

    def in_(self, column: str, values: list[str]) -> _Query:
        self.filters.append(("in", column, values))
        return self

    def order(self, _column: str) -> _Query:
        return self

    def execute(self) -> _Response:
        rows = self.tables.get(self.table_name, [])
        for operation, column, value in self.filters:
            if operation == "eq":
                rows = [row for row in rows if row.get(column) == value]
            elif operation == "in":
                rows = [row for row in rows if row.get(column) in value]
            elif operation in {"gte", "lte", "lt"}:
                compare = _comparable
                rows = [
                    row
                    for row in rows
                    if row.get(column) is not None
                    and (
                        compare(row[column]) >= compare(value)
                        if operation == "gte"
                        else compare(row[column]) <= compare(value)
                        if operation == "lte"
                        else compare(row[column]) < compare(value)
                    )
                ]
        return _Response(rows)


class _Client:
    def __init__(self, tables: dict[str, list[dict[str, Any]]]) -> None:
        self.tables = tables

    def table(self, name: str) -> _Query:
        return _Query(self.tables, name)


def _comparable(value: object) -> object:
    if isinstance(value, str) and "T" in value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
        except ValueError:
            return value
    return value


def test_report_service_applies_client_staff_and_date_scope() -> None:
    task = {
        "id": "d1",
        "status": "Done",
        "assigned_to": "staff-1",
        "client_id": "client-1",
        "task_date_ad": "2026-12-10",
        "profiles": {"full_name": "Ram"},
        "master_tasks": {"est_minutes": 30},
    }
    ticket = {
        "id": "t1",
        "client_id": "client-1",
        "submitter_id": "staff-1",
        "status": "Approved",
        "current_round": 1,
        "created_at": "2026-12-10T12:00:00+05:45",
        "updated_at": "2026-12-11T12:00:00+05:45",
    }
    gateway = MagicMock()
    gateway.client = _Client(
        {
            "daily_tasks": [task, {**task, "id": "d2", "client_id": "other"}],
            "tickets": [ticket],
            "ticket_status_history": [
                {
                    "ticket_id": "t1",
                    "status": "Failed",
                    "entered_at": "2026-12-10T12:00:00+05:45",
                },
                {
                    "ticket_id": "t1",
                    "status": "ReadyForApproval",
                    "entered_at": "2026-12-11T12:00:00+05:45",
                },
            ],
            "rounds": [{"id": "r1", "ticket_id": "t1"}],
            "findings": [{"round_id": "r1", "rule_id": "BILL-005"}],
            "task_time_entries": [
                {"daily_task_id": "d1", "elapsed_seconds": 1800, "status": "stopped"}
            ],
        }
    )
    actor = UserProfileDTO(id="m1", email="m@example.test", full_name="Manager", role="manager")

    summary = ReportService(gateway).get_summary(
        actor,
        date_from=date(2026, 12, 1),
        date_to=date(2026, 12, 20),
        client_id="client-1",
        staff_id="staff-1",
    )

    assert summary.total_tasks == 1
    assert summary.total_tickets == 1
    assert summary.top_failed_rules == [("BILL-005", 1)]
    assert summary.logged_minutes == 30.0
    assert summary.average_state_duration_days == [("Failed", 1.0)]
