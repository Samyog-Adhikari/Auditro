"""Regex and Decimal pattern helpers for OCR field extraction."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from auditro.pipeline.ocr_engine import normalize_devanagari_digits
from auditro.utils.money import quantize_money

PAN_RE = re.compile(r"\b(\d{9})\b")
BS_DATE_RE = re.compile(r"\b(20\d{2}[-/]\d{2}[-/]\d{2})\b")
MONEY_RE = re.compile(r"(?:Rs\.?|NPR)?\s*([0-9][0-9,]*(?:\.\d{1,2})?)", re.IGNORECASE)
INVOICE_NO_RE = re.compile(
    r"(?:invoice\s*(?:no|number|#)\s*[:\-]?\s*)([A-Z0-9\-/]{3,32})",
    re.IGNORECASE,
)


def extract_pan(text: str) -> str | None:
    """Extract first 9-digit PAN after Devanagari digit normalization."""
    norm = normalize_devanagari_digits(text)
    m = PAN_RE.search(norm)
    return m.group(1) if m else None


def extract_bs_date(text: str) -> str | None:
    """Extract BS date normalized to YYYY-MM-DD."""
    norm = normalize_devanagari_digits(text)
    m = BS_DATE_RE.search(norm)
    return m.group(1).replace("/", "-") if m else None


def extract_money(text: str) -> Decimal | None:
    """Extract Decimal amount from OCR text."""
    norm = normalize_devanagari_digits(text)
    m = MONEY_RE.search(norm)
    if not m:
        return None
    raw = m.group(1).replace(",", "")
    try:
        return quantize_money(Decimal(raw), 2)
    except InvalidOperation:
        return None


def extract_invoice_no(text: str) -> str | None:
    """Extract invoice number following an invoice label."""
    norm = normalize_devanagari_digits(text)
    m = INVOICE_NO_RE.search(norm)
    return m.group(1).strip() if m else None
