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
    due_rule: dict[str, object] = Field(default_factory=dict)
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


class TaskCommentDTO(BaseModel, frozen=True):
    """Append-only comment on a Daily Task."""

    id: str
    daily_task_id: str
    author_id: str
    author_name: str = "Staff member"
    body: str
    created_at: datetime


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


TicketStatus = Literal[
    "Submitted",
    "Received",
    "Parsed",
    "NeedsVerification",
    "Unrouted",
    "Failed",
    "ReadyForApproval",
    "Approved",
    "Returned",
    "Released",
    "Rejected",
    "Ingesting",
    "Unreadable",
    "Extracting",
    "AutoChecking",
    "GatePassed",
    "SeniorReview",
    "ReturnedBySenior",
    "AwaitingFinalApproval",
    "Cancelled",
    "Error",
]

IntakeChannel = Literal["app", "email"]
IntakeRequestStatus = Literal[
    "queued",
    "processing",
    "needs_verification",
    "ready_for_review",
    "failed",
]


class IntakeRequestDTO(BaseModel, frozen=True):
    """Safe status/details for a Drive file submitted to the shared gate pipeline."""

    id: str
    channel: IntakeChannel
    request_key: str
    message_id: str | None = None
    actor_id: str | None = None
    sender_email: str | None = None
    client_id: str | None = None
    client_code: str
    gate: str
    drive_file_id: str
    file_revision_id: str | None = None
    file_md5: str | None = None
    file_modified_at: datetime | None = None
    file_name: str | None = None
    file_mime_type: str | None = None
    file_size_bytes: int | None = None
    file_sha256: str | None = None
    status: IntakeRequestStatus = "queued"
    attempt_count: int = 0
    max_attempts: int = 5
    safe_error_code: str | None = None
    reply_text: str | None = None
    ticket_id: str | None = None
    round_id: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None


class ClaimedIntakeRequestDTO(IntakeRequestDTO, frozen=True):
    """Intake request with the worker-only claim lease token."""

    claim_token: str
    lease_until: datetime


class EmailIntakeAuthorizationDTO(BaseModel, frozen=True):
    """Server-side identity and client authorization result for an email request."""

    request_id: str
    authorized: bool
    actor_id: str | None = None
    client_id: str | None = None
    safe_error_code: str | None = None


class DriveFileMetadataDTO(BaseModel, frozen=True):
    """Metadata pinned from a Drive file after its parent chain is authorized."""

    id: str
    name: str
    mime_type: str
    parents: list[str] = Field(default_factory=list)
    drive_id: str | None = None
    revision_id: str | None = None
    md5_checksum: str | None = None
    modified_time: datetime | None = None
    size_bytes: int | None = None
    can_download: bool = False


class TicketSummaryDTO(BaseModel, frozen=True):
    """Ticket queue row summary."""

    id: str
    ticket_no: str
    client_id: str | None = None
    client_code: str | None = None
    gate: str = "bill"
    status: TicketStatus = "Submitted"
    current_round: int = 1
    submitted_by: str | None = None
    submitted_by_name: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None


class IntakeTicketResultDTO(BaseModel, frozen=True):
    """Ticket and reply envelope returned by the worker persistence RPC."""

    ticket: TicketSummaryDTO
    round_id: str
    round_no: int
    needs_verification: bool = False
    reply_text: str
    replayed: bool = False


class RoundDTO(BaseModel, frozen=True):
    """Single submission/check round of a ticket."""

    id: str
    ticket_id: str
    round_no: int
    rule_set_version: str = "1.0.0"
    passed: bool = False
    blockers: int = 0
    majors: int = 0
    minors: int = 0
    infos: int = 0
    created_at: datetime | None = None


class TicketDetailDTO(BaseModel, frozen=True):
    """Full ticket view payload."""

    ticket: TicketSummaryDTO
    rounds: list[RoundDTO] = Field(default_factory=list)
    findings: list[FindingDTO] = Field(default_factory=list)
    outputs: list[dict[str, object]] = Field(default_factory=list)
    approvals: list[dict[str, object]] = Field(default_factory=list)
    ocr_edits: list[dict[str, object]] = Field(default_factory=list)


class RuleSetSummaryDTO(BaseModel, frozen=True):
    """Rule set metadata row."""

    id: str = ""
    gate: str
    version: str
    status: Literal["draft", "approved", "retired"] = "draft"
    effective_from_bs: str = ""
    rule_count: int = 0


class CheckFileResultDTO(BaseModel, frozen=True):
    """Local gate check result returned by TicketService.check_local_file."""

    file_path: str
    file_sha256: str
    gate: str
    client_code: str
    rule_set_version: str
    passed: bool
    blockers: int
    majors: int
    minors: int
    infos: int
    findings: list[FindingDTO] = Field(default_factory=list)
    submission_data: dict[str, object] | None = None


class WaiverDTO(BaseModel, frozen=True):
    """Exception / waiver record for an eligible finding."""

    id: str
    ticket_id: str
    ticket_no: str = ""
    client_code: str = ""
    rule_id: str
    reason: str
    waived_by_name: str = ""
    expires_at: datetime | None = None
    created_at: datetime | None = None


class ReportSummaryDTO(BaseModel, frozen=True):
    """Manager KPI summary across tasks and Quality Gate tickets."""

    total_tasks: int = 0
    completed_tasks: int = 0
    total_tickets: int = 0
    first_pass_rate: float = 0.0
    avg_rounds: float = 1.0
    top_failed_rules: list[tuple[str, int]] = Field(default_factory=list)
    staff_completion: list[tuple[str, int, int]] = Field(default_factory=list)
