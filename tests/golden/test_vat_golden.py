"""Golden tests for M10-T1 #vat Gate ruleset (zero changes to RuleEngine)."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from auditro.rules.engine import RuleEngine
from auditro.rules.loader import load_ruleset
from auditro.rules.models import (
    BillHeader,
    BillLine,
    BillSubmission,
    ClientContext,
    HistoryContext,
)

RULES_DIR = Path(__file__).resolve().parents[2] / "rules"


def test_vat_ruleset_loads_and_evaluates() -> None:
    ruleset = load_ruleset(RULES_DIR, "vat", production=False)
    assert ruleset.gate == "vat"
    assert len(ruleset.rules) == 6

    client = ClientContext(
        code="ABC",
        legal_name="ABC Trading Pvt. Ltd.",
        pan="601234567",
        vat_registered=True,
    )
    passing_sub = BillSubmission(
        header=BillHeader(
            invoice_no="VAT-2083-05",
            invoice_date_bs="2083-05-15",
            seller_pan="300000001",
            buyer_name="ABC Trading Pvt. Ltd.",
            buyer_pan="601234567",
            title="Tax Invoice",
            taxable_total=Decimal("100000.00"),
            vat_amount=Decimal("13000.00"),
            grand_total=Decimal("113000.00"),
        ),
        lines=[
            BillLine(
                row=1,
                description="Standard Rated Sales",
                quantity=Decimal("1"),
                rate=Decimal("100000.00"),
                amount=Decimal("100000.00"),
                vat_applicable=True,
            )
        ],
    )
    res_ok = RuleEngine().run(
        ruleset, passing_sub, client, HistoryContext(), on_date_bs="2083-05-20"
    )
    assert res_ok.passed is True
    assert res_ok.findings == []

    bad_sub = passing_sub.model_copy(
        update={
            "header": passing_sub.header.model_copy(
                update={"vat_amount": Decimal("1000.00")}
            )
        }
    )
    res_fail = RuleEngine().run(
        ruleset, bad_sub, client, HistoryContext(), on_date_bs="2083-05-20"
    )
    assert res_fail.passed is False
    assert {f.rule_id for f in res_fail.findings} == {"VAT-004", "VAT-006"}
