"""Manager reporting KPI aggregation and scoped CSV export service."""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import (
    ReportFilterOptionDTO,
    ReportFilterOptionsDTO,
    ReportSummaryDTO,
    UserProfileDTO,
)

_KTM = ZoneInfo("Asia/Kathmandu")
_FINAL_TASK_STATUSES = {"Done", "Cancelled"}
_IDLE_TASK_STATUSES = {"Open", "Assigned", "Claimed"}


class ReportService:
    """Computes manager KPIs across the RLS-visible task and ticket scope."""

    def __init__(self, gateway: SupabaseGateway | None) -> None:
        self.gateway = gateway

    @staticmethod
    def _ensure_report_access(actor: UserProfileDTO) -> None:
        if not actor.is_active or actor.role not in {"manager", "partner", "admin"}:
            raise AccessDeniedError("Manager or higher role required to view Reports.")

    def get_filter_options(self, actor: UserProfileDTO) -> ReportFilterOptionsDTO:
        """Load active client and staff choices under the signed-in user's RLS."""
        self._ensure_report_access(actor)
        if self.gateway is None:
            return ReportFilterOptionsDTO()

        staff_res = (
            self.gateway.client.table("profiles")
            .select("id,full_name,role")
            .eq("is_active", True)
            .order("full_name")
            .execute()
        )
        client_res = (
            self.gateway.client.table("clients")
            .select("id,code,legal_name")
            .eq("is_active", True)
            .order("code")
            .execute()
        )
        staff_rows: list[dict[str, Any]] = getattr(staff_res, "data", None) or []
        client_rows: list[dict[str, Any]] = getattr(client_res, "data", None) or []
        return ReportFilterOptionsDTO(
            staff=[
                ReportFilterOptionDTO(
                    id=str(row["id"]),
                    label=f"{row.get('full_name') or 'Staff member'} · "
                    f"{str(row.get('role') or 'staff').title()}",
                )
                for row in staff_rows
                if row.get("id")
            ],
            clients=[
                ReportFilterOptionDTO(
                    id=str(row["id"]),
                    label=f"{row.get('code') or 'Client'} · {row.get('legal_name') or ''}",
                )
                for row in client_rows
                if row.get("id")
            ],
        )

    def get_summary(
        self,
        actor: UserProfileDTO,
        *,
        date_from: date | None = None,
        date_to: date | None = None,
        client_id: str | None = None,
        staff_id: str | None = None,
    ) -> ReportSummaryDTO:
        """Compute KPIs for a date, client, and assigned-staff scope."""
        self._ensure_report_access(actor)
        if date_from is not None and date_to is not None and date_from > date_to:
            raise GateError("Report start date must be on or before its end date.")
        if self.gateway is None:
            return ReportSummaryDTO(
                scope_date_from=date_from,
                scope_date_to=date_to,
                scope_client_id=client_id,
                scope_staff_id=staff_id,
            )

        task_query: Any = self.gateway.client.table("daily_tasks").select(
            "status,assigned_to,started_at,due_at,created_at,updated_at,completed_at,"
            "task_date_ad,client_id,master_tasks(est_minutes),"
            "profiles!daily_tasks_assigned_to_fkey(full_name)"
        )
        if date_from is not None:
            task_query = task_query.gte("task_date_ad", date_from.isoformat())
        if date_to is not None:
            task_query = task_query.lte("task_date_ad", date_to.isoformat())
        if client_id:
            task_query = task_query.eq("client_id", client_id)
        if staff_id:
            task_query = task_query.eq("assigned_to", staff_id)
        task_res = task_query.execute()
        tasks: list[dict[str, Any]] = getattr(task_res, "data", None) or []

        ticket_query: Any = self.gateway.client.table("tickets").select(
            "id,status,current_round,created_at,updated_at"
        )
        if date_from is not None:
            start_utc = datetime.combine(
                date_from, datetime.min.time(), tzinfo=_KTM
            ).astimezone(UTC)
            ticket_query = ticket_query.gte("created_at", start_utc.isoformat())
        if date_to is not None:
            end_utc = datetime.combine(
                date_to + timedelta(days=1), datetime.min.time(), tzinfo=_KTM
            ).astimezone(UTC)
            ticket_query = ticket_query.lt("created_at", end_utc.isoformat())
        if client_id:
            ticket_query = ticket_query.eq("client_id", client_id)
        if staff_id:
            ticket_query = ticket_query.eq("submitter_id", staff_id)
        ticket_res = ticket_query.execute()
        tickets: list[dict[str, Any]] = getattr(ticket_res, "data", None) or []

        ticket_ids = [str(row["id"]) for row in tickets if row.get("id")]
        round_ids: list[str] = []
        status_history: list[dict[str, Any]] = []
        if ticket_ids:
            history_res = (
                self.gateway.client.table("ticket_status_history")
                .select("ticket_id,status,entered_at,round_no")
                .in_("ticket_id", ticket_ids)
                .order("entered_at")
                .execute()
            )
            status_history = getattr(history_res, "data", None) or []
            rounds_res = (
                self.gateway.client.table("rounds")
                .select("id,ticket_id")
                .in_("ticket_id", ticket_ids)
                .execute()
            )
            round_rows: list[dict[str, Any]] = getattr(rounds_res, "data", None) or []
            round_ids = [str(row["id"]) for row in round_rows if row.get("id")]
        findings: list[dict[str, Any]] = []
        if round_ids:
            findings_res = (
                self.gateway.client.table("findings")
                .select("rule_id")
                .in_("round_id", round_ids)
                .execute()
            )
            findings = getattr(findings_res, "data", None) or []

        task_ids = [str(row["id"]) for row in tasks if row.get("id")]
        time_entries: list[dict[str, Any]] = []
        if task_ids:
            time_res = (
                self.gateway.client.table("task_time_entries")
                .select("daily_task_id,elapsed_seconds,status,started_at")
                .in_("daily_task_id", task_ids)
                .execute()
            )
            time_entries = getattr(time_res, "data", None) or []

        return self.summarize_rows(
            tasks=tasks,
            tickets=tickets,
            status_history=status_history,
            findings=findings,
            time_entries=time_entries,
            now=datetime.now(UTC),
            date_from=date_from,
            date_to=date_to,
            client_id=client_id,
            staff_id=staff_id,
        )

    @staticmethod
    def summarize_rows(
        *,
        tasks: list[dict[str, Any]],
        tickets: list[dict[str, Any]],
        status_history: list[dict[str, Any]] | None = None,
        findings: list[dict[str, Any]],
        time_entries: list[dict[str, Any]] | None = None,
        now: datetime | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        client_id: str | None = None,
        staff_id: str | None = None,
    ) -> ReportSummaryDTO:
        """Aggregate loaded rows; idle means not started and still open/assigned."""
        report_now = now or datetime.now(UTC)
        total_tasks = len(tasks)
        completed_tasks = sum(1 for task in tasks if task.get("status") == "Done")
        overdue_tasks = sum(
            1
            for task in tasks
            if task.get("status") not in _FINAL_TASK_STATUSES
            and (due_at := _as_datetime(task.get("due_at"))) is not None
            and due_at < report_now
        )
        idle_tasks = sum(
            1
            for task in tasks
            if task.get("status") in _IDLE_TASK_STATUSES and not task.get("started_at")
        )

        staff_totals: dict[str, list[int]] = {}
        for task in tasks:
            profile = task.get("profiles")
            name = (
                str(profile.get("full_name") or "Unassigned")
                if isinstance(profile, dict)
                else "Unassigned"
            )
            counts = staff_totals.setdefault(name, [0, 0])
            counts[0] += 1
            if task.get("status") == "Done":
                counts[1] += 1
        staff_completion = [
            (name, counts[1], counts[0]) for name, counts in sorted(staff_totals.items())
        ]

        total_tickets = len(tickets)
        first_pass = sum(
            1
            for ticket in tickets
            if ticket.get("current_round") == 1
            and ticket.get("status") in {"ReadyForApproval", "Approved", "Released"}
        )
        first_pass_rate = first_pass * 100.0 / total_tickets if total_tickets else 0.0
        avg_rounds = (
            sum(int(ticket.get("current_round") or 1) for ticket in tickets) / total_tickets
            if total_tickets
            else 1.0
        )
        rule_counts = Counter(
            str(finding.get("rule_id") or "")
            for finding in findings
            if finding.get("rule_id")
        )
        state_ages: dict[str, list[float]] = defaultdict(list)
        for ticket in tickets:
            updated_at = _as_datetime(ticket.get("updated_at"))
            if updated_at is not None:
                age_days = max(0.0, (report_now - updated_at).total_seconds() / 86_400)
                state_ages[str(ticket.get("status") or "Unknown")].append(age_days)
        average_current_state_days = [
            (status, round(sum(ages) / len(ages), 2))
            for status, ages in sorted(state_ages.items())
        ]

        history_by_ticket: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
        for event in status_history or []:
            ticket_id = event.get("ticket_id")
            entered_at = _as_datetime(event.get("entered_at"))
            status = event.get("status")
            if ticket_id and entered_at is not None and status:
                history_by_ticket[str(ticket_id)].append((entered_at, str(status)))
        completed_state_ages: dict[str, list[float]] = defaultdict(list)
        for events in history_by_ticket.values():
            events.sort(key=lambda event: event[0])
            for (start, status), (end, _) in pairwise(events):
                completed_state_ages[status].append(
                    max(0.0, (end - start).total_seconds() / 86_400)
                )
        average_state_duration_days = [
            (status, round(sum(ages) / len(ages), 2))
            for status, ages in sorted(completed_state_ages.items())
        ]

        estimated_minutes = sum(
            _estimated_minutes(task.get("master_tasks"), task.get("estimated_minutes"))
            for task in tasks
        )
        elapsed_by_task: dict[str, int] = defaultdict(int)
        for entry in time_entries or []:
            task_id = entry.get("daily_task_id")
            if task_id:
                elapsed_by_task[str(task_id)] += _elapsed_seconds(entry, report_now)
        logged_minutes = round(sum(elapsed_by_task.values()) / 60, 2)
        time_variance = round(logged_minutes - estimated_minutes, 2)

        return ReportSummaryDTO(
            total_tasks=total_tasks,
            completed_tasks=completed_tasks,
            overdue_tasks=overdue_tasks,
            idle_tasks=idle_tasks,
            total_tickets=total_tickets,
            first_pass_rate=round(first_pass_rate, 2),
            avg_rounds=round(avg_rounds, 2),
            average_current_state_days=average_current_state_days,
            average_state_duration_days=average_state_duration_days,
            estimated_minutes=estimated_minutes,
            logged_minutes=logged_minutes,
            time_variance_minutes=time_variance,
            scope_date_from=date_from,
            scope_date_to=date_to,
            scope_client_id=client_id,
            scope_staff_id=staff_id,
            top_failed_rules=rule_counts.most_common(10),
            staff_completion=staff_completion,
        )

    @staticmethod
    def export_csv(summary: ReportSummaryDTO, out_path: Path) -> Path:
        """Export all values rendered by the current report scope."""
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(["Scope", "Value"])
            writer.writerow(["From (AD)", summary.scope_date_from or "All dates"])
            writer.writerow(["To (AD)", summary.scope_date_to or "All dates"])
            writer.writerow(["Client ID", summary.scope_client_id or "All clients"])
            writer.writerow(["Staff ID", summary.scope_staff_id or "All staff"])
            writer.writerow([])
            writer.writerow(["Metric", "Value"])
            writer.writerow(["Total Daily Tasks", summary.total_tasks])
            writer.writerow(["Completed Daily Tasks", summary.completed_tasks])
            writer.writerow(["Overdue Tasks", summary.overdue_tasks])
            writer.writerow(["Idle Tasks (not started)", summary.idle_tasks])
            writer.writerow(["Total Gate Tickets", summary.total_tickets])
            writer.writerow(["First Pass Rate (%)", f"{summary.first_pass_rate:.2f}"])
            writer.writerow(["Average Rounds", f"{summary.avg_rounds:.2f}"])
            writer.writerow(["Estimated Minutes", summary.estimated_minutes])
            writer.writerow(["Logged Minutes", f"{summary.logged_minutes:.2f}"])
            writer.writerow(
                ["Logged Minus Estimated Minutes", f"{summary.time_variance_minutes:.2f}"]
            )
            writer.writerow([])
            writer.writerow(["Ticket Status", "Average Current State (days)"])
            for status, days in summary.average_current_state_days:
                writer.writerow([status, f"{days:.2f}"])
            writer.writerow([])
            writer.writerow(["Ticket Status", "Average Completed State Duration (days)"])
            for status, days in summary.average_state_duration_days:
                writer.writerow([status, f"{days:.2f}"])
            writer.writerow([])
            writer.writerow(["Staff", "Completed", "Assigned"])
            for name, done, total in summary.staff_completion:
                writer.writerow([name, done, total])
            writer.writerow([])
            writer.writerow(["Top Failed Rule", "Count"])
            for rule_id, count in summary.top_failed_rules:
                writer.writerow([rule_id, count])
        return out_path


def _as_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _estimated_minutes(master_task: object, fallback: object) -> int:
    value = master_task.get("est_minutes") if isinstance(master_task, dict) else fallback
    if isinstance(value, int):
        return max(0, value)
    return 0


def _elapsed_seconds(entry: dict[str, Any], now: datetime) -> int:
    elapsed = max(0, int(entry.get("elapsed_seconds") or 0))
    if entry.get("status") != "running":
        return elapsed
    started_at = _as_datetime(entry.get("started_at"))
    if started_at is None:
        return elapsed
    return elapsed + max(0, int((now - started_at).total_seconds()))
