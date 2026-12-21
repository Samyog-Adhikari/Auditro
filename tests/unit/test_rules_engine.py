"""Unit and property tests for pure rule engine, expression evaluator, and words_np."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from auditro.core.exceptions import GateError
from auditro.rules.engine import RuleEngine
from auditro.rules.expr import eval_decimal_expr, lookup_param, resolve_ref
from auditro.rules.loader import load_ruleset
from auditro.rules.models import (
    BillHeader,
    BillLine,
    BillSubmission,
    ClientContext,
    FieldMeta,
    Finding,
    HistoryContext,
    RuleDefinition,
    RuleSet,
    ServiceCatalogItem,
)
from auditro.utils.words_np import amount_to_words, int_to_indian_words, words_match_amount

RULES_DIR = Path(__file__).resolve().parents[2] / "rules"


def _sample_client(**overrides: object) -> ClientContext:
    data: dict[str, object] = {
        "code": "ABC",
        "legal_name": "ABC Trading Pvt. Ltd.",
        "pan": "601234567",
        "vat_registered": True,
        "pan_required_on_invoice": True,
        "invoice_series": r"^INV-2083-\d{3}$",
        "payment_terms_days": 30,
        "is_active": True,
        "pdf_required": False,
        "services": [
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
    }
    data.update(overrides)
    return ClientContext.model_validate(data)


def _sample_submission(
    *,
    field_meta: dict[str, FieldMeta] | None = None,
    **header_overrides: object,
) -> BillSubmission:
    header_data: dict[str, object] = {
        "invoice_no": "INV-2083-012",
        "invoice_date_bs": "2083-05-15",
        "seller_pan": "300000001",
        "buyer_name": "ABC Trading Pvt. Ltd.",
        "buyer_pan": "601234567",
        "title": "Tax Invoice",
        "discount": Decimal("0.00"),
        "taxable_total": Decimal("10000.00"),
        "vat_amount": Decimal("1300.00"),
        "grand_total": Decimal("11300.00"),
        "amount_in_words": "Eleven thousand three hundred rupees only",
    }
    header_data.update(header_overrides)
    return BillSubmission(
        header=BillHeader.model_validate(header_data),
        lines=[
            BillLine(
                row=1,
                description="Monthly Accounting Retainer",
                quantity=Decimal("1"),
                rate=Decimal("10000.00"),
                amount=Decimal("10000.00"),
                vat_applicable=True,
            )
        ],
        field_meta=field_meta or {},
    )


def test_words_np_indian_grouping_and_match() -> None:
    assert int_to_indian_words(0) == "zero"
    assert int_to_indian_words(-5) == "minus five"
    assert int_to_indian_words(125000) == "one lakh twenty five thousand"
    assert int_to_indian_words(20000000) == "two crore"
    assert words_match_amount("NPR One Lakh Twenty Five Thousand Only", Decimal("125000.00"))
    assert words_match_amount("Eleven thousand three hundred and fifty paisa", Decimal("11300.50"))
    assert not words_match_amount("", Decimal("100.00"))
    assert not words_match_amount("Two hundred rupees", Decimal("100.00"))


@given(st.integers(min_value=0, max_value=50_000_000))
def test_words_np_roundtrip_hypothesis(n: int) -> None:
    amt = Decimal(n)
    words = amount_to_words(amt)
    assert words_match_amount(words, amt)


def test_eval_decimal_expr_safe_and_rejects_unsafe() -> None:
    ctx = {"q": Decimal("3"), "r": Decimal("12.345")}
    assert eval_decimal_expr("round(q * r, 2)", ctx) == Decimal("37.04")
    assert eval_decimal_expr("-q + +5", ctx) == Decimal("2")
    with pytest.raises(GateError, match="Division by zero"):
        eval_decimal_expr("q / 0", ctx)
    with pytest.raises(GateError, match="Disallowed AST node"):
        eval_decimal_expr("__import__('os').system('echo hi')", ctx)
    with pytest.raises(GateError, match="Unknown arithmetic field"):
        eval_decimal_expr("missing + 1", ctx)


def test_lookup_and_resolve_ref() -> None:
    sub = _sample_submission()
    client = _sample_client()
    params = {"vat": {"standard_rate": "0.13"}}
    assert lookup_param(params, "vat.standard_rate") == "0.13"
    assert lookup_param(params, "vat.missing") is None
    assert (
        resolve_ref("header.buyer_pan", submission=sub, client=client, params=params)
        == "601234567"
    )
    assert resolve_ref("client.code", submission=sub, client=client, params=params) == "ABC"


def test_load_bill_ruleset_and_production_confirm_guard(tmp_path: Path) -> None:
    ruleset = load_ruleset(RULES_DIR, "bill", production=False)
    assert ruleset.gate == "bill"
    assert len(ruleset.rules) >= 20
    with pytest.raises(GateError, match="CONFIRM"):
        load_ruleset(RULES_DIR, "bill", production=True)

    # Validation error checks on malformed ruleset
    (tmp_path / "params").mkdir()
    (tmp_path / "params" / "p.yaml").write_text("vat_rate: '0.13'\n", encoding="utf-8")
    (tmp_path / "bad").mkdir()
    (tmp_path / "bad" / "ruleset.yaml").write_text(
        """
gate: bad
version: 1.0.0
params: p
rules:
  - id: B-1
    title: Unknown check
    severity: blocker
    check: { type: does_not_exist }
    message: "bad"
    wiki_ref: "w"
""",
        encoding="utf-8",
    )
    with pytest.raises(GateError, match="Unknown check type"):
        load_ruleset(tmp_path, "bad")


def test_load_ruleset_placeholder_and_wikiref_and_duplicate_checks(tmp_path: Path) -> None:
    (tmp_path / "params").mkdir()
    (tmp_path / "params" / "p.yaml").write_text("x: 1\n", encoding="utf-8")
    (tmp_path / "g").mkdir()

    # Missing wiki_ref on blocker
    (tmp_path / "g" / "ruleset.yaml").write_text(
        """
gate: g
version: 1.0.0
params: p
rules:
  - id: G-1
    title: No wiki
    severity: blocker
    check: { type: client_active }
    message: "msg"
""",
        encoding="utf-8",
    )
    with pytest.raises(GateError, match="wiki_ref"):
        load_ruleset(tmp_path, "g")

    # Unknown placeholder
    (tmp_path / "g" / "ruleset.yaml").write_text(
        """
gate: g
version: 1.0.0
params: p
rules:
  - id: G-1
    title: Bad placeholder
    severity: minor
    check: { type: client_active }
    message: "msg {nope}"
""",
        encoding="utf-8",
    )
    with pytest.raises(GateError, match="Unknown placeholder"):
        load_ruleset(tmp_path, "g")

    # Duplicate rule ID
    (tmp_path / "g" / "ruleset.yaml").write_text(
        """
gate: g
version: 1.0.0
params: p
rules:
  - id: G-1
    title: One
    severity: minor
    check: { type: client_active }
    message: "m"
  - id: G-1
    title: Two
    severity: minor
    check: { type: client_active }
    message: "m"
""",
        encoding="utf-8",
    )
    with pytest.raises(GateError, match="Duplicate rule ID"):
        load_ruleset(tmp_path, "g")


def test_rule_engine_passing_bill_submission() -> None:
    ruleset = load_ruleset(RULES_DIR, "bill", production=False)
    engine = RuleEngine()
    result = engine.run(
        ruleset,
        _sample_submission(),
        _sample_client(),
        HistoryContext(used_invoice_numbers=["INV-2083-011"], last_invoice_no="INV-2083-011"),
        on_date_bs="2083-05-20",
    )
    assert result.passed is True
    assert result.blockers == 0
    assert result.majors == 0
    assert result.findings == []


def test_rule_engine_triggers_all_core_bill_failures() -> None:
    ruleset = load_ruleset(RULES_DIR, "bill", production=False)
    engine = RuleEngine()
    client = _sample_client(is_active=False, pdf_required=True)
    sub = BillSubmission(
        header=BillHeader(
            invoice_no="BAD-015",
            invoice_date_bs="2083-02-32",  # invalid BS date
            seller_pan="300000001",
            buyer_name="Wrong Name",
            buyer_pan="12345",  # not 9 digits
            title="Estimate",  # not Tax Invoice
            discount=Decimal("0.00"),
            taxable_total=Decimal("9999.00"),
            vat_amount=Decimal("500.00"),
            grand_total=Decimal("10500.00"),
            amount_in_words="One rupee only",
        ),
        lines=[
            BillLine(
                row=1,
                description="misc",
                quantity=Decimal("-2"),
                rate=Decimal("9000.00"),
                amount=Decimal("10000.00"),
                vat_applicable=True,
            )
        ],
        has_pdf_attachment=False,
    )
    history = HistoryContext(used_invoice_numbers=["BAD-015"], last_invoice_no="INV-2083-011")
    result = engine.run(ruleset, sub, client, history, on_date_bs="2083-05-20")
    rule_ids = {f.rule_id for f in result.findings}
    assert result.passed is False
    expected_ids = {
        "BILL-001",
        "BILL-002",
        "BILL-005",
        "BILL-006",
        "BILL-007",
        "BILL-008",
        "BILL-009",
        "BILL-011",
        "BILL-012",
        "BILL-013",
        "BILL-014",
        "BILL-016",
        "BILL-017",
        "BILL-018",
        "BILL-019",
        "BILL-020",
        "BILL-024",
    }
    assert expected_ids.issubset(rule_ids)


def test_rule_engine_confidence_gating_and_waivers_and_round_diff() -> None:
    ruleset = load_ruleset(RULES_DIR, "bill", production=False)
    engine = RuleEngine()
    sub = _sample_submission(
        buyer_pan=None,
        field_meta={
            "header.buyer_pan": FieldMeta(
                source="ocr",
                page=1,
                bbox=[10, 20, 100, 40],
                confidence=0.45,
                status="unverified",
            )
        },
    )
    res = engine.run(
        ruleset,
        sub,
        _sample_client(),
        HistoryContext(previous_round_rule_ids=["EXT-LOW"]),
        on_date_bs="2083-05-20",
    )
    ext = [f for f in res.findings if f.rule_id == "EXT-LOW"]
    assert len(ext) == 1
    assert ext[0].status_vs_previous == "still_open"

    # Waived HIST-* rule downgrades to info
    hist_ruleset = RuleSet(
        gate="bill",
        version="1.0.0",
        effective_from_bs="2083-04-01",
        params_name="fy_2083_84",
        params={"ocr": {"confidence_verify": 0.70}},
        rules=[
            RuleDefinition(
                id="HIST-01",
                title="Active check",
                severity="major",
                check={"type": "client_active"},
                message="Inactive {actual}",
                wiki_ref="w",
            )
        ],
    )
    waived_res = engine.run(
        hist_ruleset,
        _sample_submission(),
        _sample_client(is_active=False),
        HistoryContext(active_waivers={"HIST-01": "Approved one-time exception"}),
        on_date_bs="2083-05-20",
    )
    assert waived_res.passed is True
    assert waived_res.infos == 1
    assert isinstance(waived_res.findings[0], Finding)
    assert "Previously accepted" in waived_res.findings[0].message
