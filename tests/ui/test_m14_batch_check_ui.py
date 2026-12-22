"""Batch results remain visible per file, including duplicates and local errors."""
from __future__ import annotations

from pathlib import Path

from pytestqt.qtbot import QtBot

from auditro.data.dtos import CheckFileResultDTO, ClientDTO
from auditro.services.batch_check_service import BatchFileResult
from auditro.services.ticket_service import TicketService
from auditro.ui.views.batch_check_view import BatchCheckView

ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = ROOT / "rules"


def test_batch_table_shows_pass_duplicate_and_error_rows(qtbot: QtBot, tmp_path: Path) -> None:
    client = ClientDTO(id="client-1", code="ABC", legal_name="ABC Trading", pan="601234567")
    service = TicketService(repo=None, rules_dir=RULES_DIR)
    view = BatchCheckView(service, initial_clients=[client])
    qtbot.addWidget(view)
    first = tmp_path / "first.xlsx"
    duplicate = tmp_path / "duplicate.xlsx"
    invalid = tmp_path / "invalid.xlsx"
    result = CheckFileResultDTO(
        file_path=str(first),
        file_sha256="a" * 64,
        gate="bill",
        client_code="ABC",
        rule_set_version="1.0.0",
        passed=True,
        blockers=0,
        majors=0,
        minors=0,
        infos=0,
        submission_data={"header": {"invoice_no": "INV-1"}},
    )

    view._on_batch_finished(
        [
            BatchFileResult(file_path=first, result=result, duplicate_paths=(duplicate,)),
            BatchFileResult(
                file_path=duplicate,
                result=result.model_copy(update={"file_path": str(duplicate)}),
                duplicate_of=first,
                duplicate_reason="same client/invoice number",
            ),
            BatchFileResult(file_path=invalid, error="SEC-002: Unsafe source"),
        ]
    )

    assert view.table.rowCount() == 3
    assert [view.table.item(row, 1).text() for row in range(3)] == [
        "PASS",
        "DUPLICATE",
        "ERROR",
    ]
    assert "1 unique file(s) are eligible" in view.progress_label.text()
