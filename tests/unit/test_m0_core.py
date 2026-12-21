"""Unit and property tests for M0-T1 core primitives and utilities."""
from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import settings as hyp_settings
from hypothesis import strategies as st
from pydantic import ValidationError

from auditro.core.config import Settings
from auditro.core.exceptions import GateError
from auditro.core.logging import configure_logging, redact_sensitive_fields
from auditro.core.pii_redactor import redact_pii
from auditro.utils.dates_bs import ad_to_bs, bs_to_ad, bs_year_from_str, format_ktm, is_valid_bs
from auditro.utils.hashing import sha256_bytes, sha256_file
from auditro.utils.money import format_money, parse_decimal, quantize_money


def test_settings_prod_requires_https_supabase_and_anon_key() -> None:
    with pytest.raises(ValidationError):
        Settings(auditor_env="prod", supabase_url="http://bad.local", supabase_anon_key="k")
    with pytest.raises(ValidationError):
        Settings(auditor_env="prod", supabase_url="https://proj.supabase.co", supabase_anon_key="")
    ok = Settings(
        auditor_env="prod",
        supabase_url="https://proj.supabase.co",
        supabase_anon_key="anon-key",
    )
    assert ok.auditor_env == "prod"


def test_log_redaction_and_file_config(tmp_path: Path) -> None:
    log_path = configure_logging(log_dir=tmp_path)
    assert log_path.parent == tmp_path
    rec = {"event": "task_claim", "pan": "123456789", "api_key": "sk-123", "task_id": "DT-1"}
    sanitized = redact_sensitive_fields(logging.getLogger("test"), "info", rec)
    assert sanitized["pan"] == "[REDACTED]"
    assert sanitized["api_key"] == "[REDACTED]"
    assert sanitized["task_id"] == "DT-1"


def test_pii_redactor_strips_pan_email_phone_amount_and_client_name() -> None:
    raw = (
        "Acme Traders Pvt Ltd (PAN 123456789) billed Rs. 15,600.00; "
        "contact billing@acme.com.np or +977-9841234567."
    )
    redacted = redact_pii(raw, extra_terms=("Acme Traders Pvt Ltd",))
    assert "123456789" not in redacted
    assert "billing@acme.com.np" not in redacted
    assert "9841234567" not in redacted
    assert "15,600.00" not in redacted
    assert "Acme Traders Pvt Ltd" not in redacted
    assert "[PAN]" in redacted
    assert "[EMAIL]" in redacted
    assert "[PHONE]" in redacted
    assert "[AMOUNT]" in redacted
    assert "[CLIENT]" in redacted


@given(
    st.decimals(
        min_value="-1000000000",
        max_value="1000000000",
        places=2,
        allow_nan=False,
        allow_infinity=False,
    )
)
@hyp_settings(max_examples=50)
def test_money_roundtrip_property(amount: Decimal) -> None:
    assert parse_decimal(format_money(amount)) == quantize_money(amount, 2)


def test_money_rejects_float_and_rounds_half_up() -> None:
    with pytest.raises(TypeError):
        parse_decimal(12.34)  # type: ignore[arg-type]
    assert format_money("10.005") == "10.01"


@given(st.dates(min_value=date(1944, 1, 1), max_value=date(2033, 12, 31)))
@hyp_settings(max_examples=50)
def test_ad_bs_roundtrip_property(ad_val: date) -> None:
    bs_str = ad_to_bs(ad_val)
    assert is_valid_bs(bs_str)
    assert bs_to_ad(bs_str) == ad_val


def test_bs_invalid_and_ktm_formatting() -> None:
    assert not is_valid_bs("2083-13-01")
    assert bs_year_from_str("2083-08-05") == 2083
    with pytest.raises(GateError):
        bs_to_ad("invalid")
    dt = datetime(2026, 12, 18, 0, 0, tzinfo=UTC)
    assert format_ktm(dt) == "2026-12-18 05:45"


def test_hashing(tmp_path: Path) -> None:
    p = tmp_path / "doc.bin"
    p.write_bytes(b"auditro")
    assert sha256_file(p) == sha256_bytes(b"auditro")
