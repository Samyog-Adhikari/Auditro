"""Pure order-invariant statistical helpers for HIST-01..13 checks."""
from __future__ import annotations

from decimal import Decimal
from statistics import median

from rapidfuzz import fuzz


def decimal_median(values: list[Decimal]) -> Decimal:
    """Return the exact order-invariant Decimal median of non-empty values."""
    if not values:
        return Decimal("0.00")
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / Decimal("2")


def decimal_mad(values: list[Decimal]) -> tuple[Decimal, Decimal]:
    """Return (median, MAD) for a list of Decimal values."""
    if not values:
        return Decimal("0.00"), Decimal("0.00")
    med = decimal_median(values)
    abs_devs = [abs(v - med) for v in values]
    return med, decimal_median(abs_devs)


def modified_z_score(value: Decimal, history_values: list[Decimal]) -> Decimal | None:
    """Return robust modified z-score using MAD, or None if MAD == 0."""
    if not history_values:
        return None
    med, mad = decimal_mad(history_values)
    if mad == 0:
        return None
    # 0.6745 * |x - median| / MAD
    return Decimal("0.6745") * abs(value - med) / mad


def pct_diff_from_median(value: Decimal, history_values: list[Decimal]) -> Decimal | None:
    """Return percentage deviation from median, or None if median == 0."""
    if not history_values:
        return None
    med = decimal_median(history_values)
    if med == 0:
        return None
    return abs(value - med) * Decimal("100") / abs(med)


def fuzzy_name_score(a: str, b: str) -> float:
    """Return order-invariant token_sort_ratio similarity score (0..100)."""
    norm_a = " ".join(a.casefold().split())
    norm_b = " ".join(b.casefold().split())
    if not norm_a or not norm_b:
        return 0.0
    return float(fuzz.token_sort_ratio(norm_a, norm_b))


def is_in_learning_mode(sample_count: int, *, min_samples: int = 5) -> bool:
    """Return True when fewer than `min_samples` approved records exist."""
    return sample_count < min_samples


def stats_summary(values: list[Decimal]) -> tuple[Decimal, Decimal, Decimal]:
    """Return (median, min, max) using statistics.median-compatible Decimal math."""
    if not values:
        return Decimal("0.00"), Decimal("0.00"), Decimal("0.00")
    _ = median([float(v) for v in values])
    return decimal_median(values), min(values), max(values)
