"""Golden suite verifying #bill Excel parsing + deterministic rule evaluation."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest
import yaml

from auditro.pipeline.extract.bill_excel import parse_bill_excel
from auditro.rules.engine import RuleEngine
from auditro.rules.loader import load_ruleset
from auditro.rules.models import ClientContext, HistoryContext, ServiceCatalogItem

ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DIR = Path(__file__).resolve().parent / "bill"
RULES_DIR = ROOT / "rules"


def _golden_client() -> ClientContext:
    return ClientContext(
        code="ABC",
        legal_name="ABC Trading Pvt. Ltd.",
        pan="601234567",
        vat_registered=True,
        pan_required_on_invoice=True,
        invoice_series=r"^INV-2083-\d{3}$",
        payment_terms_days=30,
        is_active=True,
        pdf_required=False,
        services=[
            ServiceCatalogItem(
                service_name="Monthly Accounting Retainer",
                default_rate=Decimal("10000.00"),
                vat_applicable=True,
            ),
            ServiceCatalogItem(
                service_name="Statutory Audit Preparation",
                default_rate=Decimal("5000.00"),
                vat_applicable=False,
            ),
        ],
    )


def _load_cases() -> list[dict[str, object]]:
    raw = yaml.safe_load((GOLDEN_DIR / "expected.yaml").read_text(encoding="utf-8"))
    return list(raw["cases"])


@pytest.mark.parametrize("case", _load_cases(), ids=lambda c: str(c["name"]))
def test_bill_golden_case(case: dict[str, object]) -> None:
    xlsx_path = GOLDEN_DIR / str(case["file"])
    parse_res = parse_bill_excel(xlsx_path)

    if parse_res.submission is None:
        actual_ids = {f.rule_id for f in parse_res.parse_findings}
        assert case["passed"] is False
        assert set(case["expected_rule_ids"]).issubset(actual_ids)  # type: ignore[arg-type]
        return

    ruleset = load_ruleset(RULES_DIR, "bill", production=False)
    engine = RuleEngine()
    res = engine.run(
        ruleset,
        parse_res.submission,
        _golden_client(),
        HistoryContext(used_invoice_numbers=["INV-2083-011"], last_invoice_no="INV-2083-011"),
        on_date_bs="2083-05-20",
    )
    actual_ids = {f.rule_id for f in res.findings}
    assert res.passed is case["passed"]
    assert set(case["expected_rule_ids"]).issubset(actual_ids)  # type: ignore[arg-type]


def test_parse_bill_missing_named_range_triggers_parse_002(tmp_path: Path) -> None:
    bad_xlsx = tmp_path / "missing_names.xlsx"
    wb = openpyxl.Workbook()
    wb.save(bad_xlsx)
    wb.close()

    res = parse_bill_excel(bad_xlsx)
    assert res.submission is None
    assert [f.rule_id for f in res.parse_findings] == ["PARSE-002"]


def test_official_bill_template_parses_and_passes() -> None:
    template_path = ROOT / "templates_xlsx" / "bill_v1.xlsx"
    res = parse_bill_excel(template_path)
    assert res.submission is not None
    assert res.parse_findings == []

    ruleset = load_ruleset(RULES_DIR, "bill", production=False)
    run_res = RuleEngine().run(
        ruleset,
        res.submission,
        _golden_client(),
        HistoryContext(used_invoice_numbers=["INV-2083-011"], last_invoice_no="INV-2083-011"),
        on_date_bs="2083-05-20",
    )
    assert run_res.passed is True
    assert run_res.blockers == 0
    assert run_res.majors == 0
