"""Structural guard for the task-linked gate submission migration."""

from __future__ import annotations

from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "0023_link_gate_tickets_to_daily_tasks.sql"
)
WORKER_MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "0024_worker_source_and_ocr_evidence.sql"
)
ADMIN_MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "0025_admin_staff_and_client_access.sql"
)
ADMIN_INVITE_FUNCTION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "functions"
    / "admin-create-staff-invite"
    / "index.ts"
)


def test_gate_task_link_migration_is_atomic_and_blocks_manual_completion() -> None:
    sql = MIGRATION.read_text(encoding="utf-8").casefold()

    assert "submit_task_linked_check_result" in sql
    assert "for update" in sql
    assert "v_task.ticket_id is distinct from p_ticket_id" in sql
    assert "set daily_task_id = p_daily_task_id" in sql
    assert "when v_ticket.status = 'readyforapproval'" in sql
    assert "when new.status = 'released' then 'done'" in sql
    assert "enforce_daily_task_completion_rules" in sql
    assert "gate tasks finish when the linked ticket is released" in sql
    assert "a completion note is required for a general task" in sql


def test_worker_evidence_migration_attaches_source_and_ocr_in_the_intake_transaction() -> None:
    sql = WORKER_MIGRATION.read_text(encoding="utf-8").casefold()

    assert "stage_intake_source_evidence" in sql
    assert "auth.role() <> 'service_role'" in sql
    assert "tr_attach_worker_source_metadata" in sql
    assert "tr_attach_worker_ocr_evidence" in sql
    assert "staged_extracted_fields" in sql
    assert "tr_clear_worker_source_evidence_stage" in sql


def test_admin_access_is_guarded_by_database_and_server_invite_function() -> None:
    sql = ADMIN_MIGRATION.read_text(encoding="utf-8").casefold()
    function = ADMIN_INVITE_FUNCTION.read_text(encoding="utf-8").casefold()

    assert "admin_update_staff_profile" in sql
    assert "only an active admin" in sql
    assert "reassign open tasks with leave handover before deactivation" in sql
    assert "the last active admin cannot be demoted or deactivated" in sql
    assert "admin_set_client_file_access" in sql
    assert "supabase_service_role_key" in function
    assert "auth.admin.inviteuserbyemail" in function
    assert 'deno.env.get("supabase_service_role_key")' in function
