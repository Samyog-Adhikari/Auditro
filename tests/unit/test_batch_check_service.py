"""Batch bill checking and within-batch duplicate handling."""

from pathlib import Path

import pytest
from reportlab.pdfgen import canvas

from auditro.core.exceptions import GateError
from auditro.data.dtos import CheckFileResultDTO, ClientDTO
from auditro.rules.models import HistoryContext
from auditro.services.batch_check_service import BatchCheckService
from auditro.services.ticket_service import TicketService

ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = ROOT / "rules"


def _client() -> ClientDTO:
    return ClientDTO(
        id="client-1",
        code="ABC",
        legal_name="ABC Trading Pvt. Ltd.",
        pan="601234567",
        vat_registered=True,
        invoice_series=r"^INV-2083-\d{3}$",
    )


def _invoice(path: Path, marker: str) -> Path:
    pdf = canvas.Canvas(str(path))
    pdf.drawString(40, 750, "Tax Invoice No: INV-2083-099")
    pdf.drawString(40, 720, f"Copy marker: {marker}")
    pdf.save()
    return path


def test_batch_continues_after_bad_file_and_marks_invoice_duplicates(tmp_path: Path) -> None:
    first = _invoice(tmp_path / "first.pdf", "first")
    duplicate = _invoice(tmp_path / "duplicate.pdf", "second")
    same_hash = tmp_path / "same-hash.pdf"
    same_hash.write_bytes(first.read_bytes())
    invalid = tmp_path / "bad.pdf"
    invalid.write_bytes(b"not a PDF")
    progress: list[tuple[int, int, str]] = []
    service = BatchCheckService(TicketService(repo=None, rules_dir=RULES_DIR))

    rows = service.check_files(
        [first, duplicate, same_hash, invalid],
        client=_client(),
        on_progress=lambda current, total, name: progress.append((current, total, name)),
    )

    assert len(rows) == 4
    assert rows[0].result is not None
    assert rows[0].duplicate_paths == (duplicate, same_hash)
    assert rows[0].duplicate_reasons == (
        "same client/invoice number",
        "same file hash",
    )
    assert rows[1].duplicate_of == first
    assert rows[1].duplicate_reason == "same client/invoice number"
    assert rows[2].duplicate_of == first
    assert rows[2].duplicate_reason == "same file hash"
    assert rows[3].result is None
    assert rows[3].error is not None and "SEC-002" in rows[3].error
    assert [entry[0] for entry in progress] == [1, 2, 3, 4]
    assert all(entry[1] == 4 for entry in progress)


def test_batch_enforces_fifty_file_limit_before_checking() -> None:
    service = BatchCheckService(TicketService(repo=None, rules_dir=RULES_DIR))
    paths = [Path(f"{index}.pdf") for index in range(51)]

    with pytest.raises(GateError) as error:
        service.check_files(paths, client=_client())

    assert error.value.code == "BATCH_LIMIT_EXCEEDED"


def test_batch_uses_one_same_client_history_snapshot_for_all_files(tmp_path: Path) -> None:
    class _TicketService(TicketService):
        def __init__(self) -> None:
            super().__init__(repo=None, rules_dir=RULES_DIR)
            self.loaded_clients: list[str] = []
            self.seen_history: list[HistoryContext] = []

        def load_history_context(self, *, client_id: str) -> HistoryContext:
            self.loaded_clients.append(client_id)
            return HistoryContext(used_invoice_numbers=["INV-HISTORY"])

        def check_local_file(self, file_path: Path, **kwargs: object) -> CheckFileResultDTO:
            history = kwargs["history"]
            assert isinstance(history, HistoryContext)
            self.seen_history.append(history)
            return CheckFileResultDTO(
                file_path=str(file_path),
                file_sha256=file_path.name * 8,
                gate="bill",
                client_code="ABC",
                rule_set_version="bill-v1",
                passed=True,
                blockers=0,
                majors=0,
                minors=0,
                infos=0,
            )

    service = _TicketService()
    paths = [tmp_path / "one.xlsx", tmp_path / "two.xlsx"]
    for path in paths:
        path.write_bytes(b"source")

    rows = BatchCheckService(service).check_files(paths, client=_client())

    assert len(rows) == 2
    assert service.loaded_clients == ["client-1"]
    assert len(service.seen_history) == 2
    assert service.seen_history[0] is service.seen_history[1]
    assert service.seen_history[0].used_invoice_numbers == ["INV-HISTORY"]
