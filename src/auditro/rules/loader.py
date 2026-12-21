"""YAML rule loader with strict schema, placeholder, and CONFIRM validation."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from auditro.core.exceptions import GateError
from auditro.rules.models import RuleDefinition, RuleSet

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_.]+)\}")
_ALLOWED_PLACEHOLDERS: frozenset[str] = frozenset(
    {
        "field",
        "cell",
        "row",
        "expected",
        "expected_prev",
        "actual",
        "rule_id",
        "param.vat.standard_rate",
        "value",
    }
)

KNOWN_CHECK_TYPES: frozenset[str] = frozenset(
    {
        "required_field",
        "regex",
        "one_of",
        "equals_ref",
        "compare",
        "arithmetic",
        "sum_equals",
        "each_row",
        "date_bs_valid",
        "date_in_window",
        "sequence_next",
        "no_duplicates",
        "lookup_in_catalog",
        "rate_within_agreed",
        "words_match_amount",
        "blocklist_terms",
        "min_length",
        "attachment_present",
        "pdf_contains",
        "confidence_at_least",
        "custom",
        "history_next_number",
        "history_duplicate",
        "history_rate_drift",
        "history_outlier",
        "history_period_variance",
        "history_missing_recurring",
        "history_counterparty",
        "history_carry_forward",
        "history_repeat_error",
        "non_negative",
        "vat_zero_when_exempt",
        "vat_line_matches_catalog",
        "bill_vat_amount",
        "client_active",
    }
)


def _load_yaml_safe(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise GateError(f"YAML file not found: {path}", code="RULE_FILE_MISSING")
    raw_text = path.read_text(encoding="utf-8")
    loaded = yaml.safe_load(raw_text)
    if not isinstance(loaded, dict):
        raise GateError(f"Invalid YAML root in {path}: expected mapping.", code="RULE_INVALID")
    return loaded


def _validate_placeholders(text: str | None, rule_id: str) -> None:
    if not text:
        return
    for match in _PLACEHOLDER_RE.findall(text):
        if match not in _ALLOWED_PLACEHOLDERS and not match.startswith("param."):
            raise GateError(
                f"Unknown placeholder '{{{match}}}' in rule {rule_id}.",
                code="RULE_PLACEHOLDER_INVALID",
            )


def _check_type_valid(check_obj: dict[str, Any], rule_id: str) -> None:
    check_type = check_obj.get("type")
    if check_type not in KNOWN_CHECK_TYPES:
        raise GateError(
            f"Unknown check type {check_type!r} in rule {rule_id}.",
            code="RULE_CHECK_UNKNOWN",
        )
    if check_type == "each_row":
        nested = check_obj.get("check")
        if not isinstance(nested, dict):
            raise GateError(
                f"each_row in {rule_id} requires nested check dict.",
                code="RULE_INVALID",
            )
        _check_type_valid(nested, rule_id)


def _contains_confirm_marker(raw_text: str) -> bool:
    return "CONFIRM" in raw_text


def load_ruleset(
    rules_dir: Path,
    gate: str,
    *,
    production: bool = False,
) -> RuleSet:
    """Load, validate, and compile a gate's YAML RuleSet with its parameter file."""
    ruleset_path = rules_dir / gate / "ruleset.yaml"
    data = _load_yaml_safe(ruleset_path)

    params_name = str(data.get("params") or "").strip()
    if not params_name:
        raise GateError(f"RuleSet {gate!r} missing 'params' reference.", code="RULE_INVALID")

    params_path = rules_dir / "params" / f"{params_name}.yaml"
    params_raw = params_path.read_text(encoding="utf-8") if params_path.is_file() else ""
    params = _load_yaml_safe(params_path)
    if production and _contains_confirm_marker(params_raw):
        raise GateError(
            f"Parameter file {params_path.name} still contains CONFIRM markers in prod mode.",
            code="RULE_PARAMS_UNCONFIRMED",
        )

    raw_rules = data.get("rules")
    if not isinstance(raw_rules, list):
        raise GateError(f"RuleSet {gate!r} must contain a 'rules' list.", code="RULE_INVALID")

    seen_ids: set[str] = set()
    compiled_rules: list[RuleDefinition] = []
    for entry in raw_rules:
        rule = RuleDefinition.model_validate(entry)
        if rule.id in seen_ids:
            raise GateError(f"Duplicate rule ID {rule.id!r} in {gate!r}.", code="RULE_DUPLICATE_ID")
        seen_ids.add(rule.id)

        _check_type_valid(rule.check, rule.id)
        _validate_placeholders(rule.message, rule.id)
        _validate_placeholders(rule.fix_hint, rule.id)

        if rule.severity in {"blocker", "major"} and not rule.deprecated and not rule.wiki_ref:
            raise GateError(
                f"Blocker/Major rule {rule.id} must declare a wiki_ref.",
                code="RULE_WIKI_REF_MISSING",
            )
        compiled_rules.append(rule)

    pass_policy = data.get("pass_policy") or {}
    fail_on = pass_policy.get("fail_on") or ["blocker", "major"]
    return RuleSet(
        gate=str(data.get("gate") or gate),
        version=str(data.get("version") or "0.0.0"),
        status=data.get("status", "draft"),
        effective_from_bs=str(data.get("effective_from_bs") or ""),
        params_name=params_name,
        params=params,
        fail_on=list(fail_on),
        rules=compiled_rules,
    )
