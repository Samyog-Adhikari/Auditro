"""Exact Decimal money parsing, rounding, and serialization helpers."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from gate.exceptions import GateError

TWO_PLACES = Decimal("0.01")


def parse_decimal(value: Decimal | int | str) -> Decimal:
    """Parse a numeric string or integer into Decimal; reject floats."""
    if isinstance(value, float):
        raise TypeError("float is forbidden for money values; pass str, int, or Decimal.")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise GateError("Non-finite Decimal is not allowed.", code="INVALID_MONEY")
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return Decimal(value)
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if not cleaned:
            raise GateError("Empty money string.", code="INVALID_MONEY")
        try:
            parsed = Decimal(cleaned)
        except InvalidOperation as exc:
            raise GateError(f"Invalid money value: {value!r}", code="INVALID_MONEY") from exc
        if not parsed.is_finite():
            raise GateError("Non-finite Decimal is not allowed.", code="INVALID_MONEY")
        return parsed
    raise TypeError(f"Unsupported money type: {type(value).__name__}")


def quantize_money(value: Decimal | int | str, places: int = 2) -> Decimal:
    """Round money using half-up to the requested decimal places."""
    dec = parse_decimal(value)
    step = Decimal("1").scaleb(-places)
    return dec.quantize(step, rounding=ROUND_HALF_UP)


def format_money(value: Decimal | int | str) -> str:
    """Format a money value as a fixed 2-decimal string."""
    return f"{quantize_money(value, 2):.2f}"
