"""Deterministic keyword document classifier with Unrouted fallback."""
from __future__ import annotations

from dataclasses import dataclass

_GATE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "bill": ("tax invoice", "invoice no", "buyer pan", "seller pan", "taxable", "grand total"),
    "vat": ("vat return", "tax period", "sales register", "purchase register", "credit claimed"),
    "tds": ("tds", "withholding", "etds", "deductee", "section 88", "section 87"),
    "bank": ("bank statement", "opening balance", "closing balance", "debit", "credit", "cheque"),
    "payroll": ("payroll", "salary sheet", "ssf", "provident fund", "net pay", "basic salary"),
    "ledger": ("trial balance", "general ledger", "journal voucher", "debit total", "credit total"),
    "itr": ("income tax return", "d-01", "d-02", "d-03", "assessable income"),
}


@dataclass(frozen=True)
class ClassificationResult:
    """Result of classifying a document into a Gate or Unrouted."""

    gate: str
    confidence: float
    matched_keywords: list[str]


def classify_document(text: str, *, min_hits: int = 2) -> ClassificationResult:
    """Classify document text into a Gate, or 'Unrouted' if ambiguous/low-signal."""
    norm = " ".join(text.casefold().split())
    if not norm:
        return ClassificationResult(gate="Unrouted", confidence=0.0, matched_keywords=[])

    scores: list[tuple[str, int, list[str]]] = []
    for gate, keywords in _GATE_KEYWORDS.items():
        hits = [kw for kw in keywords if kw in norm]
        if hits:
            scores.append((gate, len(hits), hits))

    if not scores:
        return ClassificationResult(gate="Unrouted", confidence=0.0, matched_keywords=[])

    scores.sort(key=lambda item: item[1], reverse=True)
    top_gate, top_count, top_hits = scores[0]
    second_count = scores[1][1] if len(scores) > 1 else 0

    if top_count < min_hits or (second_count > 0 and top_count == second_count):
        return ClassificationResult(
            gate="Unrouted",
            confidence=min(0.49, top_count / 6.0),
            matched_keywords=top_hits,
        )

    confidence = min(1.0, top_count / 4.0)
    return ClassificationResult(gate=top_gate, confidence=confidence, matched_keywords=top_hits)
