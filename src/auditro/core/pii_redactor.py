"""PII redactor applied before sending any optional text to OpenRouter."""
from __future__ import annotations

import re

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PAN_RE = re.compile(r"(?<!\d)\d{9}(?!\d)")
_PHONE_RE = re.compile(r"(?:\+?977[-.\s]?)?(?:98|97|01)[-.\s]?\d{7,8}\b")
_AMOUNT_RE = re.compile(
    r"(?:NPR|Rs\.?|रु\.?)\s*\d[\d,]*(?:\.\d{1,2})?|\b\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?\b",
    re.IGNORECASE,
)


def redact_pii(text: str, *, extra_terms: tuple[str, ...] = ()) -> str:
    """Redact emails, 9-digit PANs, Nepal phone numbers, amounts, and known client names."""
    if not text:
        return ""
    cleaned = _EMAIL_RE.sub("[EMAIL]", text)
    cleaned = _PHONE_RE.sub("[PHONE]", cleaned)
    cleaned = _PAN_RE.sub("[PAN]", cleaned)
    cleaned = _AMOUNT_RE.sub("[AMOUNT]", cleaned)
    for term in extra_terms:
        candidate = term.strip()
        if len(candidate) >= 3:
            cleaned = re.sub(re.escape(candidate), "[CLIENT]", cleaned, flags=re.IGNORECASE)
    return cleaned
