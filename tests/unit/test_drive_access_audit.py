"""Scoped Drive access logging is submitted only through the authenticated RPC."""
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from auditro.core.exceptions import GateError
from auditro.data.repositories.ticket_repo import TicketRepository


def test_ticket_repository_logs_drive_access_without_storing_links() -> None:
    gateway = MagicMock()
    repository = TicketRepository(gateway)

    repository.log_drive_access_event(
        file_id="drive-file-1",
        action="revision_check",
        result="changed",
        client_id="client-1",
        ticket_id="ticket-1",
    )

    gateway.client.rpc.assert_called_once_with(
        "log_drive_access_event",
        {
            "p_file_id": "drive-file-1",
            "p_action": "revision_check",
            "p_result": "changed",
            "p_client_id": "client-1",
            "p_ticket_id": "ticket-1",
        },
    )


def test_ticket_repository_surfaces_audit_rpc_failure_as_safe_error() -> None:
    gateway = MagicMock()
    gateway.client.rpc.return_value.execute.side_effect = RuntimeError("private detail")

    with pytest.raises(GateError, match="Drive access event could not be recorded") as error:
        TicketRepository(gateway).log_drive_access_event(
            file_id="drive-file-1",
            action="check",
            result="allowed",
        )

    assert error.value.code == "DRIVE_AUDIT_FAILED"
    assert "private detail" not in str(error.value)


def test_drive_audit_migration_limits_writes_to_active_staff_rpc() -> None:
    migration = (
        Path(__file__).resolve().parents[2]
        / "supabase"
        / "migrations"
        / "0028_drive_access_audit_rpc.sql"
    )
    sql = migration.read_text(encoding="utf-8").casefold()

    assert "public.is_active_staff()" in sql
    assert "public.has_client_access(t.client_id)" in sql
    assert "security definer" in sql
    assert "revoke all on function public.log_drive_access_event" in sql
    assert "to authenticated" in sql
    assert "impersonated, ticket_id" in sql
    assert "insert into public.drive_access_log" in sql
    assert "insert into public.activity_log" in sql
    assert "p_action not in ('check', 'download', 'upload', 'revision_check')" in sql
    assert "https://" not in sql
