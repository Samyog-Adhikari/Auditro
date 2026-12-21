"""Golden tests verifying M10-T2..T7 gates (#tds, #ledger, #bank, #payroll, #itr, #mail)."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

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


@pytest.mark.parametrize("gate", ["tds", "ledger", "bank", "payroll", "itr", "mail"])
def test_additional_gates_load_and_pass_valid_submission(gate: str) -> None:
    ruleset = load_ruleset(RULES_DIR, gate, production=False)
    assert ruleset.gate == gate
    assert len(ruleset.rules) >= 2

    client = ClientContext(
        code="ABC",
        legal_name="ABC Trading Pvt. Ltd.",
        pan="601234567",
        vat_registered=True,
    )
    sub = BillSubmission(
        header=BillHeader(
            invoice_no=f"{gate.upper()}-2083-001",
            invoice_date_bs="2083-05-15",
            seller_pan="300000001",
            buyer_name="ABC Trading Pvt. Ltd.",
            buyer_pan="601234567",
            title="Tax Invoice",
            taxable_total=Decimal("10000.00"),
            vat_amount=Decimal("1300.00"),
            grand_total=Decimal("11300.00"),
        ),
        lines=[
            BillLine(
                row=1,
                description="Standard Gate Entry",
                quantity=Decimal("1"),
                rate=Decimal("10000.00"),
                amount=Decimal("10000.00"),
                vat_applicable=True,
            )
        ],
    )
    res = RuleEngine().run(ruleset, sub, client, HistoryContext(), on_date_bs="2083-05-20")
    assert res.passed is True
    assert res.findings == []
