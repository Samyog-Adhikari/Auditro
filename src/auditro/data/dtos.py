"""Frozen typed DTOs shared between services and PySide6 UI (TASK.md §3)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

UserRole = Literal["junior", "senior", "manager", "partner", "admin"]
TaskPriority = Literal["low", "medium", "high", "urgent"]
DailyTaskStatus = Literal[
    "Open",
    "Assigned",
    "Claimed",
    "InProgress",
    "WaitingReview",
    "Done",
    "Cancelled",
]


class UserProfileDTO(BaseModel, frozen=True):
    """Authenticated user profile from public.profiles."""

    id: str
    email: str
    full_name: str
    role: UserRole
    can_approve_rules: bool = False
    is_active: bool = True


class ActivityItemDTO(BaseModel, frozen=True):
    """Single immutable audit/activity log record for Admin Activity Monitor."""

    id: str
    at: datetime
    actor_id: str | None = None
    actor_name: str
    action: str
    entity_type: str
    entity_id: str
    client_id: str | None = None
    client_code: str | None = None
    summary: str = ""


class MasterTaskDTO(BaseModel, frozen=True):
    """Master task template definition."""

    id: str
    code: str
    title: str
    description: str = ""
    client_id: str | None = None
    client_code: str | None = None
    gate: str = "general"
    priority: TaskPriority = "medium"
    recurrence: str = "none"
    est_minutes: int = 30
    default_assignee_id: str | None = None
    default_assignee_name: str | None = None
    is_active: bool = True


class DailyTaskDTO(BaseModel, frozen=True):
    """Daily task item visible to all active staff with exclusive ownership info."""

    id: str
    task_code: str
    master_task_id: str | None = None
    task_date_ad: date
    task_date_bs: str
    title: str
    description: str = ""
    client_id: str | None = None
    client_code: str | None = None
    gate: str = "general"
    priority: TaskPriority = "medium"
    status: DailyTaskStatus = "Open"
    assigned_to: str | None = None
    assigned_to_name: str | None = None
    assignment_source: Literal["none", "admin", "self_pick"] = "none"
    due_at: datetime | None = None
    ticket_id: str | None = None
    notes: str | None = None


class ClientDTO(BaseModel, frozen=True):
    """Client master summary."""

    id: str
    code: str
    legal_name: str
    pan: str
    vat_registered: bool = False
    vat_no: str | None = None
    pan_required_on_invoice: bool = True
    invoice_series: str = ""
    payment_terms_days: int = 30
    risk_level: Literal["low", "medium", "high"] = "low"
    is_active: bool = True
    drive_folder_id: str | None = None


class ClientServiceDTO(BaseModel, frozen=True):
    """Client agreed service item (rate stored as formatted 2-decimal Decimal string)."""

    id: str
    client_id: str
    service_name: str
    default_rate: str
    unit: str = "unit"
    vat_applicable: bool = True
    tds_applicable: bool = False
    tds_category: str | None = None
    is_active: bool = True


class FindingDTO(BaseModel, frozen=True):
    """Normalized rule finding returned by pure engine or Supabase."""

    id: str = ""
    rule_id: str
    severity: Literal["blocker", "major", "minor", "info"]
    message: str
    fix_hint: str | None = None
    location: dict[str, object] | None = None
    wiki_ref: str | None = None
    status_vs_previous: Literal["new", "still_open", "resolved"] = "new"
    evidence_confidence: float = 1.0
    references: list[dict[str, object]] = Field(default_factory=list)
