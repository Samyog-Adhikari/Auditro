"""Nepali Bikram Sambat (BS) and Asia/Kathmandu date utilities."""
from __future__ import annotations

import re
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import nepali_datetime

from auditro.core.exceptions import GateError

KTM_TZ = ZoneInfo("Asia/Kathmandu")
_BS_PATTERN = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def parse_bs_date(value: str) -> nepali_datetime.date:
    """Parse a YYYY-MM-DD Bikram Sambat string into nepali_datetime.date."""
    match = _BS_PATTERN.match(value.strip())
    if not match:
        raise GateError(f"Invalid BS date format: {value!r}", code="INVALID_BS_DATE")
    year, month, day = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    try:
        return nepali_datetime.date(year, month, day)
    except ValueError as exc:
        raise GateError(f"Non-existent BS date: {value!r}", code="INVALID_BS_DATE") from exc


def is_valid_bs(value: str) -> bool:
    """Return True if value is a real YYYY-MM-DD BS calendar date."""
    try:
        parse_bs_date(value)
        return True
    except GateError:
        return False


def bs_to_ad(value: str) -> date:
    """Convert a BS YYYY-MM-DD date string to an AD datetime.date."""
    bs_dt = parse_bs_date(value)
    ad_dt: date = bs_dt.to_datetime_date()
    return ad_dt


def ad_to_bs(ad_date: date) -> str:
    """Convert an AD date to a YYYY-MM-DD BS string."""
    bs_dt = nepali_datetime.date.from_datetime_date(ad_date)
    return f"{bs_dt.year:04d}-{bs_dt.month:02d}-{bs_dt.day:02d}"


def bs_year_from_str(value: str) -> int:
    """Return the integer BS year from a valid BS date string."""
    return int(parse_bs_date(value).year)


def utc_now() -> datetime:
    """Return current timezone-aware UTC datetime."""
    return datetime.now(UTC)


def ktm_today_ad_and_bs() -> tuple[date, str]:
    """Return today's (AD date, YYYY-MM-DD BS) in Asia/Kathmandu."""
    ad_today = utc_now().astimezone(KTM_TZ).date()
    return ad_today, ad_to_bs(ad_today)


def format_ktm(dt: datetime | str | None) -> str:
    """Format a UTC datetime or ISO-8601 string in Asia/Kathmandu for display."""
    if dt is None or dt == "":
        return ""
    parsed = datetime.fromisoformat(dt) if isinstance(dt, str) else dt
    aware = parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
    return aware.astimezone(KTM_TZ).strftime("%Y-%m-%d %H:%M")


def format_bs(value: date | datetime | str | None) -> str:
    """Format a date, datetime, ISO timestamp, or BS string as YYYY-MM-DD BS."""
    if value is None or value == "":
        return ""
    if isinstance(value, str):
        if "T" in value or len(value) > 10:
            parsed = datetime.fromisoformat(value)
            aware = parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
            return ad_to_bs(aware.astimezone(KTM_TZ).date())
        bs = parse_bs_date(value)
        return f"{bs.year:04d}-{bs.month:02d}-{bs.day:02d}"
    if isinstance(value, datetime):
        aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
        return ad_to_bs(aware.astimezone(KTM_TZ).date())
    return ad_to_bs(value)
