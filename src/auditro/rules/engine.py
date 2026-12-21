"""Pure deterministic rule engine runner with confidence-aware evaluation."""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from auditro.rules.checks.history import evaluate_history_check
from auditro.rules.expr import eval_decimal_expr, lookup_param, resolve_ref
from auditro.rules.models import (
    BillSubmission,
    ClientContext,
    ConditionClause,
    Finding,
    HistoryContext,
    RuleDefinition,
    RuleSet,
    RunResult,
    WhenBlock,
)
from auditro.utils.dates_bs import is_valid_bs
from auditro.utils.money import quantize_money
from auditro.utils.words_np import words_match_amount

_SEVERITY_ORDER: dict[str, int] = {"blocker": 0, "major": 1, "minor": 2, "info": 3}


def _norm_text(value: Any) -> str:
    return " ".join(str(value or "").strip().casefold().split())


def _eval_clause(
    clause: ConditionClause,
    *,
    submission: BillSubmission,
    client: ClientContext,
    params: dict[str, Any],
) -> bool:
    actual = resolve_ref(clause.ref, submission=submission, client=client, params=params)
    if clause.is_null is not None:
        return (actual is None) is clause.is_null
    if clause.not_null is not None:
        return (actual is not None) is clause.not_null
    if clause.equals is not None:
        return bool(actual == clause.equals)
    if clause.not_equals is not None:
        return bool(actual != clause.not_equals)
    if clause.gt is not None:
        return actual is not None and bool(actual > clause.gt)
    if clause.gte is not None:
        return actual is not None and bool(actual >= clause.gte)
    if clause.lt is not None:
        return actual is not None and bool(actual < clause.lt)
    if clause.lte is not None:
        return actual is not None and bool(actual <= clause.lte)
    if clause.in_ is not None:
        return actual in clause.in_
    if clause.not_in is not None:
        return actual not in clause.not_in
    return True


def _eval_when(
    when: WhenBlock | None,
    *,
    submission: BillSubmission,
    client: ClientContext,
    params: dict[str, Any],
) -> bool:
    if when is None:
        return True
    if when.all is not None and not all(
        _eval_clause(c, submission=submission, client=client, params=params) for c in when.all
    ):
        return False
    if when.any is not None and not any(
        _eval_clause(c, submission=submission, client=client, params=params) for c in when.any
    ):
        return False
    return not (
        when.not_ is not None
        and _eval_clause(when.not_, submission=submission, client=client, params=params)
    )


def _param_decimal(val: Any, params: dict[str, Any], default: str = "0.01") -> Decimal:
    if isinstance(val, dict) and "param" in val:
        resolved = lookup_param(params, str(val["param"]))
        return Decimal(str(resolved)) if resolved is not None else Decimal(default)
    if val is None:
        return Decimal(default)
    return Decimal(str(val))


def _format_msg(template: str | None, ctx: dict[str, Any]) -> str | None:
    if not template:
        return None
    out = template
    for key, value in ctx.items():
        out = out.replace("{" + key + "}", str(value))
    return out


class RuleEngine:
    """Pure, stateless deterministic engine evaluating RuleSets against submissions."""

    def run(
        self,
        ruleset: RuleSet,
        submission: BillSubmission,
        client: ClientContext,
        history: HistoryContext,
        *,
        on_date_bs: str,
    ) -> RunResult:
        """Evaluate every active rule in `ruleset` and return sorted findings."""
        params = ruleset.params
        verify_threshold = float(lookup_param(params, "ocr.confidence_verify") or 0.70)
        findings: list[Finding] = []

        for rule in ruleset.rules:
            if rule.deprecated:
                continue
            if not _eval_when(rule.when, submission=submission, client=client, params=params):
                continue

            # Confidence-aware gate for Blocker/Major rules using OCR values
            field_ref = rule.check.get("field")
            if (
                isinstance(field_ref, str)
                and rule.severity in {"blocker", "major"}
                and field_ref in submission.field_meta
            ):
                meta = submission.field_meta[field_ref]
                if meta.status == "unverified" and meta.confidence < verify_threshold:
                    findings.append(
                        Finding(
                            rule_id="EXT-LOW",
                            severity="major",
                            message=(
                                f"Field {field_ref} has low OCR confidence "
                                f"({meta.confidence:.2f}); verify before evaluating {rule.id}."
                            ),
                            fix_hint="Confirm or correct the highlighted value on Verification.",
                            location={"field": field_ref, "page": meta.page, "bbox": meta.bbox},
                            wiki_ref="ocr-pipeline#verification",
                            evidence_confidence=meta.confidence,
                        )
                    )
                    continue

            rule_findings = self._eval_rule(
                rule,
                submission=submission,
                client=client,
                history=history,
                params=params,
                on_date_bs=on_date_bs,
            )
            findings.extend(rule_findings)

        # Annotate round diff vs previous round & suppress waived history findings
        prev_open = set(history.previous_round_rule_ids)
        prev_resolved = set(history.previous_resolved_rule_ids)
        annotated: list[Finding] = []
        for f in findings:
            if f.rule_id in history.active_waivers and f.rule_id.startswith("HIST-"):
                reason = history.active_waivers[f.rule_id]
                annotated.append(
                    f.model_copy(
                        update={
                            "severity": "info",
                            "message": f"{f.message} (Previously accepted: {reason})",
                        }
                    )
                )
                continue
            diff_status = "still_open" if f.rule_id in prev_open else "new"
            if f.rule_id in prev_resolved:
                diff_status = "new"
            annotated.append(f.model_copy(update={"status_vs_previous": diff_status}))

        annotated.sort(key=lambda x: (_SEVERITY_ORDER[x.severity], x.rule_id))
        blockers = sum(1 for f in annotated if f.severity == "blocker")
        majors = sum(1 for f in annotated if f.severity == "major")
        minors = sum(1 for f in annotated if f.severity == "minor")
        infos = sum(1 for f in annotated if f.severity == "info")
        fail_set = set(ruleset.fail_on)
        passed = not any(f.severity in fail_set for f in annotated)

        return RunResult(
            gate=ruleset.gate,
            rule_set_version=ruleset.version,
            passed=passed,
            blockers=blockers,
            majors=majors,
            minors=minors,
            infos=infos,
            findings=annotated,
        )

    def _emit(
        self,
        rule: RuleDefinition,
        *,
        ctx: dict[str, Any],
        location: dict[str, Any] | None = None,
        confidence: float = 1.0,
        references: list[dict[str, Any]] | None = None,
    ) -> Finding:
        ctx_full = {"rule_id": rule.id, **ctx}
        msg = _format_msg(rule.message, ctx_full) or rule.title
        hint = _format_msg(rule.fix_hint, ctx_full)
        return Finding(
            rule_id=rule.id,
            severity=rule.severity,
            message=msg,
            fix_hint=hint,
            location=location,
            wiki_ref=rule.wiki_ref,
            evidence_confidence=confidence,
            references=references or [],
        )

    def _eval_rule(
        self,
        rule: RuleDefinition,
        *,
        submission: BillSubmission,
        client: ClientContext,
        history: HistoryContext,
        params: dict[str, Any],
        on_date_bs: str,
    ) -> list[Finding]:
        chk = rule.check
        ctype = str(chk["type"])
        out: list[Finding] = []

        if ctype.startswith("history_"):
            return evaluate_history_check(
                rule,
                submission=submission,
                client=client,
                history=history,
                params=params,
                emit_fn=lambda r, **kw: self._emit(r, **kw),
            )

        if ctype == "client_active":
            if not client.is_active:
                out.append(self._emit(rule, ctx={"actual": client.code}))
            return out

        if ctype == "required_field":
            field = str(chk["field"])
            val = resolve_ref(field, submission=submission, client=client, params=params)
            if val is None or (isinstance(val, str) and not val.strip()):
                out.append(self._emit(rule, ctx={"field": field}, location={"field": field}))
            return out

        if ctype == "regex":
            field = str(chk["field"])
            val = resolve_ref(field, submission=submission, client=client, params=params)
            pattern = (
                str(
                    resolve_ref(
                        chk["pattern_ref"], submission=submission, client=client, params=params
                    )
                )
                if "pattern_ref" in chk
                else str(chk.get("pattern") or "")
            )
            if pattern and (val is None or re.fullmatch(pattern, str(val).strip()) is None):
                out.append(
                    self._emit(
                        rule,
                        ctx={"field": field, "actual": val or "", "expected": pattern},
                        location={"field": field},
                    )
                )
            return out

        if ctype == "equals_ref":
            field = str(chk["field"])
            ref = str(chk["ref"])
            val = resolve_ref(field, submission=submission, client=client, params=params)
            exp = resolve_ref(ref, submission=submission, client=client, params=params)
            ok = _norm_text(val) == _norm_text(exp) if chk.get("normalize", True) else val == exp
            if not ok:
                out.append(
                    self._emit(
                        rule,
                        ctx={"field": field, "actual": val or "", "expected": exp or ""},
                        location={"field": field},
                    )
                )
            return out

        if ctype == "date_bs_valid":
            field = str(chk["field"])
            val = str(resolve_ref(field, submission=submission, client=client, params=params) or "")
            if not is_valid_bs(val):
                out.append(
                    self._emit(rule, ctx={"field": field, "actual": val}, location={"field": field})
                )
            return out

        if ctype == "date_in_window":
            field = str(chk["field"])
            val = str(resolve_ref(field, submission=submission, client=client, params=params) or "")
            start_bs = str(lookup_param(params, "fiscal_year_start_bs") or "")
            end_bs = str(lookup_param(params, "fiscal_year_end_bs") or "")
            if is_valid_bs(val) and (
                (start_bs and val < start_bs) or (end_bs and val > end_bs) or val > on_date_bs
            ):
                out.append(
                    self._emit(
                        rule,
                        ctx={
                            "field": field,
                            "actual": val,
                            "expected": f"{start_bs}..{on_date_bs}",
                        },
                        location={"field": field},
                    )
                )
            return out

        if ctype == "each_row":
            nested = chk["check"]
            for line in submission.lines:
                if nested["type"] == "arithmetic":
                    tol = _param_decimal(nested.get("tolerance"), params)
                    ctx_vals = {
                        "quantity": line.quantity,
                        "rate": line.rate,
                        "amount": line.amount,
                        "discount": line.discount,
                    }
                    expected = quantize_money(eval_decimal_expr(str(nested["expr"]), ctx_vals), 2)
                    actual = quantize_money(getattr(line, str(nested["equals_field"])), 2)
                    if abs(actual - expected) > tol:
                        out.append(
                            self._emit(
                                rule,
                                ctx={
                                    "row": line.row,
                                    "expected": f"{expected:.2f}",
                                    "actual": f"{actual:.2f}",
                                },
                                location={"row": line.row, "field": nested["equals_field"]},
                            )
                        )
            return out

        if ctype == "non_negative":
            for line in submission.lines:
                if line.quantity < 0 or line.rate < 0 or line.amount < 0:
                    out.append(
                        self._emit(
                            rule,
                            ctx={"row": line.row, "actual": f"{line.amount:.2f}"},
                            location={"row": line.row},
                        )
                    )
            return out

        if ctype == "sum_equals":
            tol = _param_decimal(chk.get("tolerance"), params)
            total = sum((line.amount for line in submission.lines), Decimal("0.00"))
            if chk.get("subtract_discount"):
                total -= submission.header.discount
            expected = quantize_money(total, 2)
            actual = quantize_money(
                resolve_ref(
                    str(chk["equals_field"]),
                    submission=submission,
                    client=client,
                    params=params,
                ),
                2,
            )
            if abs(actual - expected) > tol:
                out.append(
                    self._emit(
                        rule,
                        ctx={"expected": f"{expected:.2f}", "actual": f"{actual:.2f}"},
                        location={"field": chk["equals_field"]},
                    )
                )
            return out

        if ctype == "bill_vat_amount":
            tol = _param_decimal(chk.get("tolerance"), params)
            rate = _param_decimal({"param": "vat.standard_rate"}, params, "0.13")
            vat_base = sum(
                (line.amount - line.discount for line in submission.lines if line.vat_applicable),
                Decimal("0.00"),
            )
            expected = quantize_money(vat_base * rate, 2)
            actual = quantize_money(submission.header.vat_amount, 2)
            if abs(actual - expected) > tol:
                out.append(
                    self._emit(
                        rule,
                        ctx={"expected": f"{expected:.2f}", "actual": f"{actual:.2f}"},
                        location={"field": "header.vat_amount"},
                    )
                )
            return out

        if ctype == "vat_zero_when_exempt":
            has_vat_line = any(line.vat_applicable for line in submission.lines)
            if not has_vat_line and submission.header.vat_amount != Decimal("0.00"):
                out.append(
                    self._emit(
                        rule,
                        ctx={"expected": "0.00", "actual": f"{submission.header.vat_amount:.2f}"},
                        location={"field": "header.vat_amount"},
                    )
                )
            return out

        if ctype == "arithmetic":
            tol = _param_decimal(chk.get("tolerance"), params)
            ctx_vals = {
                "taxable_total": submission.header.taxable_total,
                "vat_amount": submission.header.vat_amount,
                "discount": submission.header.discount,
                "grand_total": submission.header.grand_total,
            }
            expected = quantize_money(eval_decimal_expr(str(chk["expr"]), ctx_vals), 2)
            actual = quantize_money(
                resolve_ref(
                    str(chk["equals_field"]),
                    submission=submission,
                    client=client,
                    params=params,
                ),
                2,
            )
            if abs(actual - expected) > tol:
                out.append(
                    self._emit(
                        rule,
                        ctx={"expected": f"{expected:.2f}", "actual": f"{actual:.2f}"},
                        location={"field": chk["equals_field"]},
                    )
                )
            return out

        if ctype == "words_match_amount":
            if not words_match_amount(
                submission.header.amount_in_words,
                submission.header.grand_total,
            ):
                out.append(
                    self._emit(
                        rule,
                        ctx={
                            "actual": submission.header.amount_in_words,
                            "expected": f"{submission.header.grand_total:.2f}",
                        },
                        location={"field": "header.amount_in_words"},
                    )
                )
            return out

        if ctype == "blocklist_terms":
            terms = {_norm_text(t) for t in (lookup_param(params, "vague_terms") or [])}
            min_len = int(lookup_param(params, "min_description_length") or 8)
            for line in submission.lines:
                norm_desc = _norm_text(line.description)
                if norm_desc in terms or len(norm_desc) < min_len:
                    out.append(
                        self._emit(
                            rule,
                            ctx={"row": line.row, "actual": line.description},
                            location={"row": line.row, "field": "description"},
                        )
                    )
            return out

        if ctype == "lookup_in_catalog" and client.services:
            names = {_norm_text(s.service_name) for s in client.services}
            for line in submission.lines:
                if _norm_text(line.description) not in names:
                    out.append(
                        self._emit(
                            rule,
                            ctx={"row": line.row, "actual": line.description},
                            location={"row": line.row, "field": "description"},
                        )
                    )
            return out

        if ctype == "rate_within_agreed" and client.services:
            catalog = {_norm_text(s.service_name): s for s in client.services}
            tol_pct = _param_decimal(chk.get("tolerance_pct"), params, "0")
            for line in submission.lines:
                item = catalog.get(_norm_text(line.description))
                if item and item.default_rate > 0:
                    diff_pct = (
                        abs(line.rate - item.default_rate) * Decimal("100") / item.default_rate
                    )
                    if diff_pct > tol_pct:
                        out.append(
                            self._emit(
                                rule,
                                ctx={
                                    "row": line.row,
                                    "expected": f"{item.default_rate:.2f}",
                                    "actual": f"{line.rate:.2f}",
                                },
                                location={"row": line.row, "field": "rate"},
                            )
                        )
            return out

        if ctype == "vat_line_matches_catalog" and client.services:
            catalog = {_norm_text(s.service_name): s for s in client.services}
            for line in submission.lines:
                item = catalog.get(_norm_text(line.description))
                if item and line.vat_applicable != item.vat_applicable:
                    out.append(
                        self._emit(
                            rule,
                            ctx={
                                "row": line.row,
                                "expected": str(item.vat_applicable),
                                "actual": str(line.vat_applicable),
                            },
                            location={"row": line.row, "field": "vat_applicable"},
                        )
                    )
            return out

        if (
            ctype == "attachment_present"
            and client.pdf_required
            and not submission.has_pdf_attachment
        ):
            out.append(self._emit(rule, ctx={"field": "pdf_attachment"}))
            return out

        if ctype == "pdf_contains" and client.pdf_required and submission.pdf_text:
            if submission.header.invoice_no not in submission.pdf_text:
                out.append(
                    self._emit(
                        rule,
                        ctx={"expected": submission.header.invoice_no, "field": "pdf_text"},
                    )
                )
            return out

        if ctype == "no_duplicates":
            if submission.header.invoice_no in history.used_invoice_numbers:
                out.append(
                    self._emit(
                        rule,
                        ctx={"actual": submission.header.invoice_no},
                        location={"field": "header.invoice_no"},
                    )
                )
            return out

        if ctype == "sequence_next" and history.last_invoice_no:
            last_digits = re.search(r"(\d+)$", history.last_invoice_no)
            cur_digits = re.search(r"(\d+)$", submission.header.invoice_no)
            if last_digits and cur_digits:
                expected_num = int(last_digits.group(1)) + 1
                actual_num = int(cur_digits.group(1))
                if actual_num != expected_num:
                    out.append(
                        self._emit(
                            rule,
                            ctx={
                                "expected_prev": history.last_invoice_no,
                                "expected": str(expected_num).zfill(len(cur_digits.group(1))),
                                "actual": submission.header.invoice_no,
                            },
                            location={"field": "header.invoice_no"},
                        )
                    )
            return out

        return out
