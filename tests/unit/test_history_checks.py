"""Unit, hypothesis order-invariance, and golden tests for M6-T1 history/approvals/reports."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import TicketSummaryDTO, UserProfileDTO
from auditro.pipeline.history_stats import (
    decimal_mad,
    decimal_median,
    fuzzy_name_score,
    is_in_learning_mode,
    modified_z_score,
)
from auditro.rules.engine import RuleEngine
from auditro.rules.loader import load_ruleset
from auditro.rules.models import (
    BillHeader,
    BillLine,
    BillSubmission,
    ClientContext,
    HistoryContext,
    HistoryInvoiceRecord,
)
from auditro.services.approval_service import ApprovalService
from auditro.services.report_service import ReportService

ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = ROOT / "rules"
MATRIX_PATH = RULES_DIR / "approval_matrix.yaml"


@given(st.lists(st.integers(min_value=1, max_value=100_000), min_size=1, max_size=30))
def test_median_and_mad_are_order_invariant(vals: list[int]) -> None:
    d_vals = [Decimal(v) for v in vals]
    rev_vals = list(reversed(d_vals))
    assert decimal_median(d_vals) == decimal_median(rev_vals)
    assert decimal_mad(d_vals) == decimal_mad(rev_vals)


def test_history_stats_learning_mode_and_fuzzy_score() -> None:
    assert is_in_learning_mode(4, min_samples=5) is True
    assert is_in_learning_mode(5, min_samples=5) is False
    assert fuzzy_name_score("ABC Trading Pvt Ltd", "ABC Trading Pvt. Ltd.") >= 92.0
    z = modified_z_score(
        Decimal("50000"),
        [Decimal("100"), Decimal("105"), Decimal("98"), Decimal("102"), Decimal("101")],
    )
    assert z is not None and z > Decimal("3.5")


def test_bill_027_to_035_history_rules_trigger_accurately() -> None:
    ruleset = load_ruleset(RULES_DIR, "bill", production=False)
    client = ClientContext(
        code="ABC",
        legal_name="ABC Trading Pvt. Ltd.",
        pan="601234567",
        vat_registered=True,
        invoice_series=r"^INV-2083-\d{3}$",
    )
    sub = BillSubmission(
        header=BillHeader(
            invoice_no="INV-2083-012",
            invoice_date_bs="2083-05-15",
            seller_pan="300000001",
            buyer_name="ABC Trading Pvt. Ltd.",
            buyer_pan="601234567",
            title="Tax Invoice",
            taxable_total=Decimal("50000.00"),
            vat_amount=Decimal("6500.00"),
            grand_total=Decimal("56500.00"),
            amount_in_words="Fifty six thousand five hundred rupees only",
        ),
        lines=[
            BillLine(
                row=1,
                description="Monthly Accounting Retainer",
                quantity=Decimal("1"),
                rate=Decimal("50000.00"),
                amount=Decimal("50000.00"),
                vat_applicable=True,
            )
        ],
    )
    invoices = [
        HistoryInvoiceRecord(
            ticket_no=f"GATE-2083-0000{i}",
            invoice_no=f"INV-2083-00{i}",
            date_bs="2083-05-01",
            date_ad="2026-08-17",
            buyer_name="ABC Trading Pvt. Ltd.",
            buyer_pan="601234567",
            grand_total=Decimal("56500.00") if i == 1 else Decimal(str(10000 + i * 10)),
        )
        for i in range(1, 7)
    ]
    history = HistoryContext(
        used_invoice_numbers=["INV-2083-011"],
        last_invoice_no="INV-2083-011",
        invoices=invoices,
        item_rate_history={"monthly accounting retainer": [Decimal("10000")] * 5},
        known_counterparties={"abc trading pvt. ltd.": "609999999"},
        recurring_missing_items=["Quarterly Compliance Review"],
        prior_period_total=Decimal("10000.00"),
        submitter_rule_failures_30d={"BILL-005": 4},
    )
    res = RuleEngine().run(ruleset, sub, client, history, on_date_bs="2083-05-20")
    ids = {f.rule_id for f in res.findings}
    expected = {
        "BILL-027",
        "BILL-028",
        "BILL-029",
        "BILL-030",
        "BILL-031",
        "BILL-032",
        "BILL-035",
    }
    assert expected.issubset(ids)


def test_approval_matrix_and_waiver_guards() -> None:
    svc = ApprovalService(gateway=None, matrix_path=MATRIX_PATH)
    assert svc.required_steps(
        gate="bill", grand_total=Decimal("10000"), risk_level="low"
    ) == ["senior"]
    assert svc.required_steps(gate="bill", grand_total=Decimal("600000"), risk_level="low") == [
        "senior",
        "partner",
    ]
    assert svc.required_steps(gate="vat") == ["senior", "manager"]

    junior = UserProfileDTO(id="u1", email="j@a.b", full_name="Ram", role="junior")
    senior = UserProfileDTO(id="u2", email="s@a.b", full_name="Sita", role="senior")
    ticket = TicketSummaryDTO(
        id="t1",
        ticket_no="GATE-1",
        status="ReadyForApproval",
        submitted_by="u1",
    )

    with pytest.raises(AccessDeniedError):
        svc.waive_finding(junior, finding_id="f1", rule_id="BILL-028", reason="ok")
    with pytest.raises(GateError, match="non-waivable"):
        svc.waive_finding(senior, finding_id="f1", rule_id="BILL-012", reason="bad")
    with pytest.raises(GateError, match="not configured"):
        svc.approve_ticket(senior, ticket, comment="looks good")


def test_report_service_summary_and_csv(tmp_path: Path) -> None:
    mgr = UserProfileDTO(id="u3", email="m@a.b", full_name="Mgr", role="manager")
    junior = UserProfileDTO(id="u1", email="j@a.b", full_name="Ram", role="junior")
    svc = ReportService(gateway=None)
    with pytest.raises(AccessDeniedError):
        svc.get_summary(junior)

    summary = svc.summarize_rows(
        tasks=[
            {"status": "Done", "profiles": {"full_name": "Ram"}},
            {"status": "InProgress", "profiles": {"full_name": "Ram"}},
        ],
        tickets=[
            {"status": "Approved", "current_round": 1},
            {"status": "Failed", "current_round": 2},
        ],
        findings=[{"rule_id": "BILL-005"}, {"rule_id": "BILL-005"}, {"rule_id": "BILL-019"}],
    )
    assert summary.total_tasks == 2
    assert summary.completed_tasks == 1
    assert summary.first_pass_rate == 50.0
    assert summary.top_failed_rules[0] == ("BILL-005", 2)

    csv_path = svc.export_csv(summary, tmp_path / "kpi.csv")
    assert csv_path.is_file()
    assert "First Pass Rate (%)" in csv_path.read_text(encoding="utf-8")
    _ = mgr
