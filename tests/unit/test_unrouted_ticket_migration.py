"""Unrouted ticket submission retains evidence and may remain linked to a gate task."""
from __future__ import annotations

from pathlib import Path


def test_unrouted_migration_persists_source_and_sets_routing_state() -> None:
    migration = (
        Path(__file__).resolve().parents[2]
        / "supabase"
        / "migrations"
        / "0027_submit_unrouted_source_checks.sql"
    )
    sql = migration.read_text(encoding="utf-8").casefold()

    assert "submit_unrouted_check_result_with_source" in sql
    assert "public.submit_check_result_with_source" in sql
    assert "public.submit_task_linked_check_result" in sql
    assert "set status = 'unrouted'" in sql
    assert "p_passed or p_needs_verification" in sql
    assert "to authenticated" in sql

\n