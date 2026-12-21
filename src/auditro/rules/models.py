"""Pure Pydantic v2 models for the deterministic rule engine (no IO, no UI)."""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

Severity = Literal["blocker", "major", "minor", "info"]
FieldStatus = Literal["template", "accepted", "unverified", "verified", "corrected"]


class FieldMeta(BaseModel, frozen=True):
    """Evidence and confidence metadata attached to any extracted field."""

    source: str = "template"
    page: int | None = None
    cell: str | None = None
    bbox: list[float] | None = None
    raw: str | None = None
    ocr_conf: float = 1.0
    confidence: float = 1.0
    status: FieldStatus = "template"


class BillLine(BaseModel, frozen=True):
    """Normalized line item for #bill submissions."""

    row: int
    description: str
    quantity: Decimal
    rate: Decimal
    amount: Decimal
    vat_applicable: bool = True
    discount: Decimal = Decimal("0.00")


class BillHeader(BaseModel, frozen=True):
    """Normalized header for #bill submissions."""

    invoice_no: str
    invoice_date_bs: str
    seller_pan: str
    buyer_name: str
    buyer_pan: str | None = None
    title: str
    discount: Decimal = Decimal("0.00")
    taxable_total: Decimal
    vat_amount: Decimal
    grand_total: Decimal
    amount_in_words: str = ""
    payment_terms_days: int | None = None


class BillSubmission(BaseModel, frozen=True):
    """Unified typed submission model for Excel and OCR #bill inputs."""

    header: BillHeader
    lines: list[BillLine]
    pdf_text: str | None = None
    has_pdf_attachment: bool = False
    field_meta: dict[str, FieldMeta] = Field(default_factory=dict)


class ServiceCatalogItem(BaseModel, frozen=True):
    """Agreed client service item used by catalog & rate rules."""

    service_name: str
    default_rate: Decimal
    vat_applicable: bool = True
    tds_applicable: bool = False
    tds_category: str | None = None


class ClientContext(BaseModel, frozen=True):
    """Read-only client master snapshot passed into the rule engine."""

    code: str
    legal_name: str
    pan: str
    seller_pan: str | None = None
    vat_registered: bool = False
    pan_required_on_invoice: bool = True
    invoice_series: str = ""
    payment_terms_days: int = 30
    risk_level: Literal["low", "medium", "high"] = "low"
    is_active: bool = True
    pdf_required: bool = False
    services: list[ServiceCatalogItem] = Field(default_factory=list)


class HistoryInvoiceRecord(BaseModel, frozen=True):
    """Historical approved invoice record for pure history checks."""

    ticket_no: str
    invoice_no: str
    date_bs: str
    date_ad: str
    buyer_name: str
    buyer_pan: str | None = None
    grand_total: Decimal
    description_hash: str = ""
    drive_url: str | None = None


class HistoryContext(BaseModel, frozen=True):
    """Read-only history snapshot loaded before the pure rule run."""

    used_invoice_numbers: list[str] = Field(default_factory=list)
    last_invoice_no: str | None = None
    invoices: list[HistoryInvoiceRecord] = Field(default_factory=list)
    item_rate_history: dict[str, list[Decimal]] = Field(default_factory=dict)
    known_counterparties: dict[str, str] = Field(default_factory=dict)  # normalized_name -> pan
    previous_round_rule_ids: list[str] = Field(default_factory=list)
    previous_resolved_rule_ids: list[str] = Field(default_factory=list)
    submitter_rule_failures_30d: dict[str, int] = Field(default_factory=dict)
    active_waivers: dict[str, str] = Field(default_factory=dict)  # rule_id -> reason
    recurring_missing_items: list[str] = Field(default_factory=list)
    prior_period_total: Decimal | None = None
    prior_closing_balance: Decimal | None = None


class ConditionClause(BaseModel, frozen=True):
    """Single declarative condition clause inside `when`."""

    ref: str
    equals: Any = None
    not_equals: Any = None
    gt: Any = None
    gte: Any = None
    lt: Any = None
    lte: Any = None
    in_: list[Any] | None = Field(default=None, alias="in")
    not_in: list[Any] | None = None
    is_null: bool | None = None
    not_null: bool | None = None


class WhenBlock(BaseModel, frozen=True):
    """Boolean combinator block for conditional rule execution."""

    all: list[ConditionClause] | None = None
    any: list[ConditionClause] | None = None
    not_: ConditionClause | None = Field(default=None, alias="not")


class RuleDefinition(BaseModel, frozen=True):
    """Single compiled rule definition loaded from YAML."""

    id: str
    title: str
    severity: Severity
    when: WhenBlock | None = None
    check: dict[str, Any]
    message: str
    fix_hint: str | None = None
    wiki_ref: str | None = None
    tags: list[str] = Field(default_factory=list)
    since: str | None = None
    deprecated: bool = False


def _default_fail_on() -> list[Severity]:
    return ["blocker", "major"]


class RuleSet(BaseModel, frozen=True):
    """Immutable compiled rule set for a gate."""

    gate: str
    version: str
    status: Literal["draft", "approved", "retired"] = "draft"
    effective_from_bs: str
    params_name: str
    params: dict[str, Any]
    fail_on: list[Severity] = Field(default_factory=_default_fail_on)
    rules: list[RuleDefinition]


class Finding(BaseModel, frozen=True):
    """Deterministic finding emitted by the rule engine."""

    rule_id: str
    severity: Severity
    message: str
    fix_hint: str | None = None
    location: dict[str, Any] | None = None
    wiki_ref: str | None = None
    status_vs_previous: Literal["new", "still_open", "resolved"] = "new"
    evidence_confidence: float = 1.0
    references: list[dict[str, Any]] = Field(default_factory=list)


class RunResult(BaseModel, frozen=True):
    """Result of executing a RuleSet against a submission."""

    gate: str
    rule_set_version: str
    passed: bool
    blockers: int
    majors: int
    minors: int
    infos: int
    findings: list[Finding]
