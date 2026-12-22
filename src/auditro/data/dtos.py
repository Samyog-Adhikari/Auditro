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


class ClientMemberDTO(BaseModel, frozen=True):
    """Staff member's client file access as shown in Admin controls."""

    client_id: str
    user_id: str
    can_view_files: bool = True
    full_name: str = ""
    email: str = ""
    role: UserRole = "junior"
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
    estimated_minutes: int = 30


class TaskCommentDTO(BaseModel, frozen=True):
    """Append-only comment on a Daily Task."""

    id: str
    daily_task_id: str
    author_id: str
    author_name: str = "Staff member"
    body: str
    created_at: datetime


class TaskTimeEntryDTO(BaseModel, frozen=True):
    """One server-timestamped task timer session."""

    id: str
    daily_task_id: str
    user_id: str
    status: Literal["running", "paused", "stopped"]
    started_at: datetime | None = None
    stopped_at: datetime | None = None
    elapsed_seconds: int = 0
    created_at: datetime | None = None


class TaskTimeSummaryDTO(BaseModel, frozen=True):
    """Logged time and current session state for a Daily Task."""

    daily_task_id: str
    elapsed_seconds: int = 0
    active_entry: TaskTimeEntryDTO | None = None


class ComplianceDeadlineDTO(BaseModel, frozen=True):
    """One manually configured client obligation and its current due state."""

    id: str
    client_id: str
    client_code: str = ""
    client_name: str = ""
    obligation: Literal["VAT", "TDS", "Payroll"]
    period_bs: str
    due_date_bs: str
    due_date_ad: date
    status: Literal["pending", "done", "waived"] = "pending"
    due_state: Literal["done", "due soon", "due", "overdue", "waived"] = "due"
    owner_id: str | None = None
    owner_name: str = ""
    source_note: str = ""
    completion_reason: str = ""
    daily_task_id: str | None = None
    ticket_id: str | None = None
    created_at: datetime | None = None


class DocumentRequestDTO(BaseModel, frozen=True):
    """One requested client document and its lifecycle state."""

    id: str
    client_id: str
    client_code: str = ""
    client_name: str = ""
    document_kind: str
    period_bs: str = ""
    due_date_bs: str | None = None
    due_date_ad: date | None = None
    owner_id: str | None = None
    owner_name: str = ""
    status: Literal["waiting", "received", "waived", "cancelled"] = "waiting"
    reminder_draft: str = ""
    daily_task_id: str | None = None
    ticket_id: str | None = None
    created_at: datetime | None = None


class SearchResultDTO(BaseModel, frozen=True):
    """One RLS-scoped global search result and its destination screen."""

    kind: Literal["client", "ticket", "invoice", "PAN"]
    title: str
    subtitle: str
    target_view: Literal["clients", "tickets"]
    target_id: str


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


class TicketApprovalStepDTO(BaseModel, frozen=True):
    """One persisted approval requirement for a ticket round."""

    step_no: int
    required_role: str
    status: str = "pending"
    approved_by: str | None = None
    approved_by_name: str = ""
    approved_at: datetime | None = None
    comment: str | None = None


class TicketDetailDTO(BaseModel, frozen=True):
    """Full ticket view payload."""

    ticket: TicketSummaryDTO
    rounds: list[RoundDTO] = Field(default_factory=list)
    findings: list[FindingDTO] = Field(default_factory=list)
    outputs: list[dict[str, object]] = Field(default_factory=list)
    approvals: list[TicketApprovalStepDTO] = Field(default_factory=list)
    ocr_edits: list[dict[str, object]] = Field(default_factory=list)
    source_document: TicketSourceDocumentDTO | None = None
    extracted_fields: list[ExtractedFieldDTO] = Field(default_factory=list)
    submission_data: dict[str, object] | None = None


class RuleSetSummaryDTO(BaseModel, frozen=True):
    """Rule set metadata row."""

    id: str = ""
    gate: str
    version: str
    status: Literal["draft", "approved", "retired"] = "draft"
    effective_from_bs: str = ""
    rule_count: int = 0


class OcrWordDTO(BaseModel, frozen=True):
    """OCR word with source-page coordinates and confidence."""

    text: str
    bbox: list[float]
    confidence: float
    page_no: int = 1


class OcrPageDTO(BaseModel, frozen=True):
    """OCR evidence for one normalized source page."""

    page_no: int
    width: int
    height: int
    native_text: str = ""
    ocr_text: str = ""
    mean_confidence: float = 0.0
    words: list[OcrWordDTO] = Field(default_factory=list)
    image_bytes: bytes | None = Field(default=None, exclude=True, repr=False)


class ExtractedFieldDTO(BaseModel, frozen=True):
    """Stored OCR/template field and its verification state."""

    id: str = ""
    field: str
    value_ocr: str = ""
    value_final: str = ""
    page_no: int = 1
    bbox: list[float] | None = None
    confidence: float = 1.0
    status: str = "unverified"
    method: str = "template"
    verified_by: str | None = None
    verified_at: datetime | None = None


class TicketSourceDocumentDTO(BaseModel, frozen=True):
    """Private source-file metadata linked to a ticket round."""

    id: str
    round_id: str
    filename: str
    mime: str
    size_bytes: int
    sha256: str
    pages: int = 1
    capture_type: str = "other"
    storage_path: str = Field(exclude=True, repr=False)
    drive_file_id: str | None = None
    drive_revision_id: str | None = None
    drive_md5: str | None = None


class TicketSourceContentDTO(BaseModel, frozen=True):
    """Private source bytes and OCR page imagery loaded on reviewer request."""

    document: TicketSourceDocumentDTO
    source_bytes: bytes = Field(exclude=True, repr=False)
    ocr_pages: list[OcrPageDTO] = Field(default_factory=list)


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
    needs_verification: bool = False
    unrouted: bool = False
    ocr_pages: list[OcrPageDTO] = Field(default_factory=list)
    page_count: int = 1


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
    overdue_tasks: int = 0
    idle_tasks: int = 0
    total_tickets: int = 0
    first_pass_rate: float = 0.0
    avg_rounds: float = 1.0
    average_current_state_days: list[tuple[str, float]] = Field(default_factory=list)
    average_state_duration_days: list[tuple[str, float]] = Field(default_factory=list)
    estimated_minutes: int = 0
    logged_minutes: float = 0.0
    time_variance_minutes: float = 0.0
    scope_date_from: date | None = None
    scope_date_to: date | None = None
    scope_client_id: str | None = None
    scope_staff_id: str | None = None
    top_failed_rules: list[tuple[str, int]] = Field(default_factory=list)
    staff_completion: list[tuple[str, int, int]] = Field(default_factory=list)


class ReportFilterOptionDTO(BaseModel, frozen=True):
    """Safe, typed choice for a report client or staff filter."""

    id: str
    label: str


class ReportFilterOptionsDTO(BaseModel, frozen=True):
    """RLS-visible choices for report scope controls."""

    clients: list[ReportFilterOptionDTO] = Field(default_factory=list)
    staff: list[ReportFilterOptionDTO] = Field(default_factory=list)
