"""Pure HIST-01..13 history check evaluators (zero DB/UI imports)."""
from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from auditro.pipeline.history_stats import (
    fuzzy_name_score,
    is_in_learning_mode,
    modified_z_score,
    pct_diff_from_median,
)
from auditro.rules.expr import lookup_param
from auditro.rules.models import (
    BillSubmission,
    ClientContext,
    Finding,
    HistoryContext,
    RuleDefinition,
)


def _norm(val: str) -> str:
    return " ".join(val.strip().casefold().split())


def evaluate_history_check(
    rule: RuleDefinition,
    *,
    submission: BillSubmission,
    client: ClientContext,
    history: HistoryContext,
    params: dict[str, Any],
    emit_fn: Callable[..., Finding],
) -> list[Finding]:
    """Evaluate any `history_*` check type against an immutable HistoryContext."""
    ctype = str(rule.check["type"])
    out: list[Finding] = []
    min_samples = int(lookup_param(params, "history.min_samples") or 5)

    if ctype == "history_duplicate":
        fuzzy_thresh = float(lookup_param(params, "history.fuzzy_name_threshold") or 92)
        for rec in history.invoices:
            same_amt = rec.grand_total == submission.header.grand_total
            same_buyer = (
                (rec.buyer_pan and rec.buyer_pan == submission.header.buyer_pan)
                or fuzzy_name_score(rec.buyer_name, submission.header.buyer_name) >= fuzzy_thresh
            )
            if same_amt and same_buyer and rec.invoice_no != submission.header.invoice_no:
                out.append(
                    emit_fn(
                        rule,
                        ctx={
                            "actual": f"{submission.header.grand_total:.2f}",
                            "expected": rec.ticket_no,
                        },
                        location={"field": "header.grand_total"},
                        references=[
                            {
                                "ticket_no": rec.ticket_no,
                                "invoice_no": rec.invoice_no,
                                "date_bs": rec.date_bs,
                            }
                        ],
                    )
                )
                break
        return out

    if ctype == "history_rate_drift":
        drift_pct = Decimal(str(lookup_param(params, "history.rate_drift_pct") or 25))
        for line in submission.lines:
            hist_rates = history.item_rate_history.get(_norm(line.description), [])
            if is_in_learning_mode(len(hist_rates), min_samples=min_samples):
                continue
            pct = pct_diff_from_median(line.rate, hist_rates)
            if pct is not None and pct > drift_pct:
                out.append(
                    emit_fn(
                        rule,
                        ctx={"row": line.row, "actual": f"{line.rate:.2f}"},
                        location={"row": line.row, "field": "rate"},
                    )
                )
        return out

    if ctype == "history_outlier":
        z_max = Decimal(str(lookup_param(params, "history.outlier_z_max") or "3.5"))
        totals = [rec.grand_total for rec in history.invoices]
        if is_in_learning_mode(len(totals), min_samples=min_samples):
            return out
        z = modified_z_score(submission.header.grand_total, totals)
        if z is not None and z > z_max:
            out.append(
                emit_fn(
                    rule,
                    ctx={"actual": f"{submission.header.grand_total:.2f}"},
                    location={"field": "header.grand_total"},
                )
            )
        return out

    if ctype == "history_period_variance":
        if history.prior_period_total is None or history.prior_period_total <= 0:
            return out
        var_limit = Decimal(str(lookup_param(params, "history.period_variance_pct") or 40))
        pct = (
            abs(submission.header.grand_total - history.prior_period_total)
            * Decimal("100")
            / history.prior_period_total
        )
        if pct > var_limit:
            out.append(
                emit_fn(
                    rule,
                    ctx={
                        "actual": f"{submission.header.grand_total:.2f}",
                        "expected": f"{history.prior_period_total:.2f}",
                    },
                    location={"field": "header.grand_total"},
                )
            )
        return out

    if ctype == "history_missing_recurring":
        present = {_norm(line.description) for line in submission.lines}
        for item in history.recurring_missing_items:
            if _norm(item) not in present:
                out.append(
                    emit_fn(
                        rule,
                        ctx={"actual": item},
                        location={"field": "lines"},
                    )
                )
        return out

    if ctype == "history_counterparty":
        key = _norm(submission.header.buyer_name)
        known_pan = history.known_counterparties.get(key)
        if (
            known_pan
            and submission.header.buyer_pan
            and known_pan != submission.header.buyer_pan
        ):
            out.append(
                emit_fn(
                    rule,
                    ctx={
                        "actual": submission.header.buyer_pan,
                        "expected": known_pan,
                    },
                    location={"field": "header.buyer_pan"},
                )
            )
        return out

    if ctype == "history_repeat_error":
        threshold = int(lookup_param(params, "history.repeat_error_count") or 3)
        for rid, count in sorted(history.submitter_rule_failures_30d.items()):
            if count >= threshold:
                out.append(
                    emit_fn(
                        rule,
                        ctx={"actual": f"{rid} ({count}x)"},
                    )
                )
                break
        return out

    if ctype == "history_carry_forward":
        if (
            history.prior_closing_balance is not None
            and submission.header.taxable_total != history.prior_closing_balance
        ):
            out.append(
                emit_fn(
                    rule,
                    ctx={
                        "actual": f"{submission.header.taxable_total:.2f}",
                        "expected": f"{history.prior_closing_balance:.2f}",
                    },
                )
            )
        return out

    _ = client
    return out
