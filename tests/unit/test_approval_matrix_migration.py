"""Keep the deployed approval rules aligned with the documented YAML matrix."""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_server_approval_matrix_matches_yaml_source() -> None:
    yaml_config = yaml.safe_load(
        (ROOT / "rules" / "approval_matrix.yaml").read_text(encoding="utf-8")
    )
    sql = (
        ROOT / "supabase" / "migrations" / "0020_server_enforced_approval_matrix.sql"
    ).read_text(encoding="utf-8")
    match = re.search(
        r"'1\.0\.0',\s*'(\{[\s\S]*?\})'::JSONB,\s*TRUE",
        sql,
    )
    assert match is not None
    assert json.loads(match.group(1)) == yaml_config


def test_server_approval_rpc_enforces_order_and_distinct_approvers() -> None:
    sql = (
        ROOT / "supabase" / "migrations" / "0020_server_enforced_approval_matrix.sql"
    ).read_text(encoding="utf-8")
    assert "ORDER BY step_no" in sql
    assert "v_role IS DISTINCT FROM v_step.required_role" in sql
    assert "v_ticket.submitter_id = auth.uid()" in sql
    assert "One person cannot approve more than one step" in sql
    assert "IF v_pending = 0 THEN" in sql
