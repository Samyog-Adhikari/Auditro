"""Manager reporting KPI aggregation and CSV export service."""
from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path
from typing import Any

from auditro.core.exceptions import AccessDeniedError
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import ReportSummaryDTO, UserProfileDTO


class ReportService:
    """Computes Manager KPIs across Daily Tasks and Quality Gate tickets."""

    def __init__(self, gateway: SupabaseGateway | None) -> None:
        self.gateway = gateway

    def get_summary(self, actor: UserProfileDTO) -> ReportSummaryDTO:
        """Compute KPI summary (manager/partner/admin only)."""
        if actor.role not in {"manager", "partner", "admin"}:
            raise AccessDeniedError("Manager or higher role required to view Reports.")
        if self.gateway is None:
            return ReportSummaryDTO()

        tasks_res = self.gateway.client.table("daily_tasks").select(
            "status,assigned_to,profiles!daily_tasks_assigned_to_fkey(full_name)"
        ).execute()
        tasks: list[dict[str, Any]] = getattr(tasks_res, "data", None) or []

        tickets_res = self.gateway.client.table("tickets").select("status,current_round").execute()
        tickets: list[dict[str, Any]] = getattr(tickets_res, "data", None) or []

        findings_res = self.gateway.client.table("findings").select("rule_id").execute()
        findings: list[dict[str, Any]] = getattr(findings_res, "data", None) or []

        return self.summarize_rows(tasks=tasks, tickets=tickets, findings=findings)

    @staticmethod
    def summarize_rows(
        *,
        tasks: list[dict[str, Any]],
        tickets: list[dict[str, Any]],
        findings: list[dict[str, Any]],
    ) -> ReportSummaryDTO:
        """Pure aggregation helper over task, ticket, and finding row dicts."""
        total_tasks = len(tasks)
        completed_tasks = sum(1 for t in tasks if t.get("status") == "Done")

        staff_totals: dict[str, list[int]] = {}
        for t in tasks:
            prof = t.get("profiles")
            name = (
                str(prof.get("full_name") or "Unassigned")
                if isinstance(prof, dict)
                else "Unassigned"
            )
            counts = staff_totals.setdefault(name, [0, 0])
            counts[0] += 1
            if t.get("status") == "Done":
                counts[1] += 1
        staff_completion = [
            (name, pair[1], pair[0]) for name, pair in sorted(staff_totals.items())
        ]

        total_tickets = len(tickets)
        first_pass = sum(
            1
            for tk in tickets
            if tk.get("current_round") == 1
            and tk.get("status") in {"ReadyForApproval", "Approved", "Released"}
        )
        first_pass_rate = (first_pass * 100.0 / total_tickets) if total_tickets else 0.0
        avg_rounds = (
            sum(int(tk.get("current_round") or 1) for tk in tickets) / total_tickets
            if total_tickets
            else 1.0
        )

        rule_counts = Counter(str(f.get("rule_id") or "") for f in findings if f.get("rule_id"))
        top_failed = rule_counts.most_common(10)

        return ReportSummaryDTO(
            total_tasks=total_tasks,
            completed_tasks=completed_tasks,
            total_tickets=total_tickets,
            first_pass_rate=round(first_pass_rate, 2),
            avg_rounds=round(avg_rounds, 2),
            top_failed_rules=top_failed,
            staff_completion=staff_completion,
        )

    @staticmethod
    def export_csv(summary: ReportSummaryDTO, out_path: Path) -> Path:
        """Export KPI summary and staff breakdown to CSV."""
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["Metric", "Value"])
            writer.writerow(["Total Daily Tasks", summary.total_tasks])
            writer.writerow(["Completed Daily Tasks", summary.completed_tasks])
            writer.writerow(["Total Gate Tickets", summary.total_tickets])
            writer.writerow(["First Pass Rate (%)", f"{summary.first_pass_rate:.2f}"])
            writer.writerow(["Average Rounds", f"{summary.avg_rounds:.2f}"])
            writer.writerow([])
            writer.writerow(["Staff", "Completed", "Assigned"])
            for name, done, total in summary.staff_completion:
                writer.writerow([name, done, total])
            writer.writerow([])
            writer.writerow(["Top Failed Rule", "Count"])
            for rid, cnt in summary.top_failed_rules:
                writer.writerow([rid, cnt])
        return out_path
