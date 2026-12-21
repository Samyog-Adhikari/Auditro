"""English amount-in-words converter and matcher (Nepal lakh/crore aware)."""
from __future__ import annotations

import re
from decimal import Decimal

from auditro.utils.money import quantize_money

_ONES = (
    "",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)
_TENS = (
    "",
    "",
    "twenty",
    "thirty",
    "forty",
    "fifty",
    "sixty",
    "seventy",
    "eighty",
    "ninety",
)


def _two_digits(n: int) -> str:
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    return f"{_TENS[tens]} {_ONES[ones]}".strip()


def _three_digits(n: int) -> str:
    hundreds, rem = divmod(n, 100)
    parts: list[str] = []
    if hundreds:
        parts.append(f"{_ONES[hundreds]} hundred")
    if rem:
        parts.append(_two_digits(rem))
    return " ".join(parts)


def int_to_indian_words(n: int) -> str:
    """Convert non-negative integer to English words using lakh/crore grouping."""
    if n == 0:
        return "zero"
    if n < 0:
        return f"minus {int_to_indian_words(-n)}"

    parts: list[str] = []
    crore, rem = divmod(n, 10_000_000)
    lakh, rem = divmod(rem, 100_000)
    thousand, rem = divmod(rem, 1_000)

    if crore:
        parts.append(f"{int_to_indian_words(crore)} crore")
    if lakh:
        parts.append(f"{_two_digits(lakh)} lakh")
    if thousand:
        parts.append(f"{_two_digits(thousand)} thousand")
    if rem:
        parts.append(_three_digits(rem))
    return " ".join(parts)


def normalize_words(text: str) -> str:
    """Normalize currency words text for deterministic comparison."""
    cleaned = text.lower()
    cleaned = re.sub(r"[^a-z\s]", " ", cleaned)
    stop = {"npr", "rs", "rupee", "rupees", "only", "and", "paisa", "paise"}
    tokens = [tok for tok in cleaned.split() if tok not in stop]
    return " ".join(tokens)


def amount_to_words(amount: Decimal) -> str:
    """Convert a Decimal rupee amount to normalized lakh/crore words."""
    q = quantize_money(amount, 2)
    sign = "minus " if q < 0 else ""
    q = abs(q)
    rupees = int(q)
    paisa = int((q - Decimal(rupees)) * 100)
    words = f"{sign}{int_to_indian_words(rupees)}"
    if paisa:
        words = f"{words} {int_to_indian_words(paisa)}"
    return normalize_words(words)


def words_match_amount(words_text: str, amount: Decimal) -> bool:
    """Return True if English lakh/crore words match the Decimal amount."""
    if not words_text or not words_text.strip():
        return False
    expected = amount_to_words(amount)
    actual = normalize_words(words_text)
    if actual == expected:
        return True
    # Also tolerate exact rupee integer words when paisa is 00 and "zero paisa" is omitted
    q = quantize_money(amount, 2)
    return bool(q == Decimal(int(q)) and actual == normalize_words(int_to_indian_words(int(q))))
