"""Approved history context is parsed from the client-scoped database RPC."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock

from auditro.data.repositories.ticket_repo import TicketRepository


def test_ticket_repository_loads_typed_approved_bill_history() -> None:
    gateway = MagicMock()
    gateway.client.rpc.return_value.execute.return_value.data = {
        "invoices": [
            {
                "ticket_no": "QG-2083-0001",
                "invoice_no": "INV-1",
                "date_bs": "2083-05-12",
                "date_ad": "2026-08-28",
                "buyer_name": "Example Buyer",
                "buyer_pan": "601234567",
                "grand_total": "1250.00",
            }
        ],
        "item_rates": [{"key": "monthly review", "amount": "250.00"}],
        "known_counterparties": {"example buyer": "601234567"},
        "active_waivers": {"HIST-04": "One period exception"},
    }

    history = TicketRepository(gateway).load_bill_history_context(client_id="client-1")

    gateway.client.rpc.assert_called_once_with(
        "get_bill_history_context", {"p_client_id": "client-1"}
    )
    assert history.used_invoice_numbers == ["INV-1"]
    assert history.last_invoice_no == "INV-1"
    assert history.invoices[0].grand_total == Decimal("1250.00")
    assert history.invoices[0].buyer_pan == "601234567"
    assert history.item_rate_history == {"monthly review": [Decimal("250.00")]}
    assert history.known_counterparties == {"example buyer": "601234567"}
    assert history.active_waivers == {"HIST-04": "One period exception"}


def test_history_migration_backfills_through_idempotent_release_writer() -> None:
    migration = (
        Path(__file__).resolve().parents[2]
        / "supabase"
        / "migrations"
        / "0026_approved_bill_history_context.sql"
    )
    sql = migration.read_text(encoding="utf-8").casefold()

    assert "record_released_bill_history" in sql
    assert "where id = p_ticket_id and gate = 'bill' and status = 'released'" in sql
    assert "for update" in sql
    assert "perform public.record_released_bill_history(v_ticket_id)" in sql
    assert "get_bill_history_context" in sql
    assert "public.has_client_access(p_client_id)" in sql
    assert "update public.tickets set status = status" not in sql

\n