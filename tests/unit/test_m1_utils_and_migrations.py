"""Property and migration tests for M1-T1 core utilities and schema."""
from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from hypothesis import given
from hypothesis import settings as hyp_settings
from hypothesis import strategies as st
from sqlalchemy import create_engine, inspect

from gate.api.errors import GateError
from gate.utils.dates_bs import ad_to_bs, bs_to_ad, bs_year_from_str, format_ktm, is_valid_bs
from gate.utils.hashing import sha256_bytes, sha256_file
from gate.utils.money import format_money, parse_decimal, quantize_money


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
    formatted = format_money(amount)
    assert parse_decimal(formatted) == quantize_money(amount, 2)


def test_money_rejects_float() -> None:
    with pytest.raises(TypeError):
        parse_decimal(12.34)  # type: ignore[arg-type]


def test_money_half_up_rounding() -> None:
    assert format_money("10.005") == "10.01"
    assert format_money("1,560.004") == "1560.00"


@given(st.dates(min_value=date(1944, 1, 1), max_value=date(2033, 12, 31)))
@hyp_settings(max_examples=50)
def test_ad_bs_roundtrip_property(ad_val: date) -> None:
    bs_str = ad_to_bs(ad_val)
    assert is_valid_bs(bs_str)
    assert bs_to_ad(bs_str) == ad_val


def test_bs_invalid_date_and_ktm_formatting() -> None:
    assert not is_valid_bs("2083-13-01")
    assert bs_year_from_str("2083-08-05") == 2083
    with pytest.raises(GateError):
        bs_to_ad("bad-date")
    dt = datetime(2026, 12, 18, 0, 0, tzinfo=UTC)
    assert format_ktm(dt) == "2026-12-18 05:45"


def test_hashing_helpers(tmp_path: Path) -> None:
    sample = b"quality-review-gate"
    target = tmp_path / "sample.bin"
    target.write_bytes(sample)
    assert sha256_file(target) == sha256_bytes(sample)


def test_alembic_upgrade_and_downgrade_roundtrip(tmp_path: Path) -> None:
    db_path = tmp_path / "mig_test.sqlite3"
    db_url = f"sqlite+pysqlite:///{db_path}"
    repo_root = Path(__file__).resolve().parents[2]
    cfg = Config(str(repo_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "head")
    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    for expected in (
        "users",
        "clients",
        "client_services",
        "tickets",
        "ticket_sequences",
        "rounds",
        "submissions",
        "attachments",
        "findings",
        "approvals",
        "rule_sets",
        "mail_messages",
        "documents",
        "ocr_pages",
        "extracted_fields",
        "drive_sync_state",
        "drive_access_log",
        "history_facts",
        "counterparties",
        "exceptions",
        "outputs",
        "layout_profiles",
        "audit_log",
    ):
        assert expected in tables

    command.downgrade(cfg, "base")
    engine2 = create_engine(db_url)
    assert inspect(engine2).get_table_names() == ["alembic_version"]
    engine2.dispose()
