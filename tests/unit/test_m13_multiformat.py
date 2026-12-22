"""M13-T1 coverage for native PDFs, OCR input, evidence metadata, and O5 output."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from PIL import Image
from reportlab.pdfgen import canvas

from auditro.data.dtos import ClientDTO
from auditro.pipeline.ocr_engine import OcrPageResult, OcrWord
from auditro.services.ticket_service import TicketService
from auditro.ui.views.check_file_view import _find_stable_scan_files

ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = ROOT / "rules"


class _FakeOcrEngine:
    def recognize_page(
        self, image_bytes: bytes, *, page_no: int = 1, timeout_s: int = 120
    ) -> OcrPageResult:
        assert image_bytes
        assert timeout_s == 120
        words = [
            OcrWord("Tax", [30, 20, 60, 40], 0.96, page_no),
            OcrWord("Invoice", [65, 20, 120, 40], 0.96, page_no),
            OcrWord("No", [125, 20, 145, 40], 0.96, page_no),
            OcrWord("INV-2083-099", [150, 20, 270, 40], 0.96, page_no),
            OcrWord("Date", [30, 60, 70, 80], 0.96, page_no),
            OcrWord("2083-05-15", [80, 60, 170, 80], 0.96, page_no),
            OcrWord("Buyer", [30, 100, 80, 120], 0.96, page_no),
            OcrWord("PAN", [85, 100, 120, 120], 0.96, page_no),
            OcrWord("601234567", [130, 100, 220, 120], 0.96, page_no),
            OcrWord("Taxable", [30, 140, 90, 160], 0.96, page_no),
            OcrWord("10000", [100, 140, 155, 160], 0.96, page_no),
            OcrWord("VAT", [30, 180, 60, 200], 0.96, page_no),
            OcrWord("1300", [70, 180, 120, 200], 0.96, page_no),
            OcrWord("Grand", [30, 220, 80, 240], 0.96, page_no),
            OcrWord("Total", [85, 220, 130, 240], 0.96, page_no),
            OcrWord("11300", [140, 220, 195, 240], 0.96, page_no),
            OcrWord("नेपाली", [30, 260, 95, 280], 0.96, page_no),
        ]
        return OcrPageResult(
            page_no=page_no,
            text=" ".join(word.text for word in words),
            words=words,
            mean_confidence=0.96,
        )


def _client() -> ClientDTO:
    return ClientDTO(
        id="client-1",
        code="ABC",
        legal_name="ABC Trading Pvt. Ltd.",
        pan="601234567",
        vat_registered=True,
        invoice_series=r"^INV-2083-\d{3}$",
    )


def test_ticket_service_checks_native_text_pdf_without_ocr(tmp_path: Path) -> None:
    source = tmp_path / "native.pdf"
    pdf = canvas.Canvas(str(source))
    pdf.drawString(40, 750, "Tax Invoice No: INV-2083-099")
    pdf.drawString(40, 720, "Date: 2083-05-15")
    pdf.drawString(40, 690, "Buyer PAN: 601234567")
    pdf.drawString(40, 660, "Taxable: 10000.00 VAT: 1300.00 Grand Total: 11300.00")
    pdf.save()

    service = TicketService(repo=None, rules_dir=RULES_DIR, ocr_engine=_FakeOcrEngine())  # type: ignore[arg-type]
    result = service.check_local_file(source, client=_client())

    assert result.submission_data is not None
    assert result.submission_data["header"]["invoice_no"] == "INV-2083-099"  # type: ignore[index]
    assert result.ocr_pages == []
    assert result.needs_verification is True

    verified = service.check_local_file(
        source,
        client=_client(),
        verified_fields={
            "header.buyer_name": "ABC Trading Pvt. Ltd.",
            "header.buyer_pan": "601234567",
            "header.seller_pan": "987654321",
            "header.taxable_total": "10000.00",
            "header.vat_amount": "1300.00",
            "header.grand_total": "11300.00",
        },
    )
    assert verified.needs_verification is False
    assert verified.submission_data is not None
    assert verified.submission_data["header"]["buyer_name"] == "ABC Trading Pvt. Ltd."
    assert verified.submission_data["field_meta"]["header.buyer_name"]["status"] == "corrected"


def test_ticket_service_ocr_image_exports_searchable_o5(tmp_path: Path) -> None:
    source = tmp_path / "scan.png"
    Image.new("RGB", (600, 400), "white").save(source)
    service = TicketService(repo=None, rules_dir=RULES_DIR, ocr_engine=_FakeOcrEngine())  # type: ignore[arg-type]

    result = service.check_local_file(source, client=_client())
    assert result.needs_verification is True
    assert len(result.ocr_pages) == 1
    assert result.ocr_pages[0].words[0].page_no == 1

    outputs = service.export_outputs(result, tmp_path / "outputs", ticket_no="LOCAL-TEST")
    assert outputs["O5"].is_file()
    import pymupdf

    with pymupdf.open(str(outputs["O5"])) as searchable:
        assert "INV-2083-099" in searchable[0].get_text()
        assert "नेपाली" in searchable[0].get_text()
        invoice_word = next(
            word for word in searchable[0].get_text("words") if word[4] == "INV-2083-099"
        )
        assert invoice_word[1] < searchable[0].rect.height / 2


def test_ticket_service_routes_ambiguous_native_pdf_to_unrouted(tmp_path: Path) -> None:
    source = tmp_path / "unrelated.pdf"
    pdf = canvas.Canvas(str(source))
    pdf.drawString(40, 750, "Purchase order for monthly office supplies")
    pdf.drawString(40, 720, "Please deliver the listed goods next week")
    pdf.save()

    service = TicketService(
        repo=None, rules_dir=RULES_DIR, ocr_engine=_FakeOcrEngine()  # type: ignore[arg-type]
    )
    result = service.check_local_file(source, client=_client())

    assert result.unrouted is True
    assert result.passed is False
    assert result.submission_data is None
    assert result.findings[0].rule_id == "DOC-UNROUTED"


def test_ticket_service_reads_docx_bill_text_without_ocr(tmp_path: Path) -> None:
    source = tmp_path / "invoice.docx"
    document = Document()
    document.add_paragraph("Tax Invoice No: INV-2083-099")
    document.add_paragraph("Date: 2083-05-15")
    document.save(source)

    service = TicketService(
        repo=None, rules_dir=RULES_DIR, ocr_engine=_FakeOcrEngine()  # type: ignore[arg-type]
    )
    result = service.check_local_file(source, client=_client())

    assert result.unrouted is False
    assert result.submission_data is not None
    assert result.submission_data["header"]["invoice_no"] == "INV-2083-099"  # type: ignore[index]
    assert result.ocr_pages == []


def test_ticket_service_runs_ocr_on_scanned_pdf_pages(tmp_path: Path) -> None:
    image_path = tmp_path / "scan.png"
    Image.new("RGB", (600, 400), "white").save(image_path)
    source = tmp_path / "scan.pdf"
    pdf = canvas.Canvas(str(source))
    pdf.drawImage(str(image_path), 40, 300, width=500, height=330)
    pdf.save()
    service = TicketService(
        repo=None, rules_dir=RULES_DIR, ocr_engine=_FakeOcrEngine()  # type: ignore[arg-type]
    )

    result = service.check_local_file(source, client=_client())

    assert result.unrouted is False
    assert len(result.ocr_pages) == 1
    assert result.ocr_pages[0].page_no == 1
    assert result.submission_data is not None
    assert result.submission_data["header"]["invoice_no"] == "INV-2083-099"  # type: ignore[index]


def test_watch_folder_returns_only_new_stable_supported_scans(tmp_path: Path) -> None:
    existing = tmp_path / "already-reviewed.png"
    new_scan = tmp_path / "new-scan.png"
    copied_scan = tmp_path / "new-scan-copy.png"
    Image.new("RGB", (40, 30), "white").save(existing)
    Image.new("RGB", (40, 30), "white").save(new_scan)
    copied_scan.write_bytes(new_scan.read_bytes())
    known_paths = {str(existing.resolve()).casefold()}

    found = _find_stable_scan_files(tmp_path, known_paths)

    assert {path for path, _digest in found} == {new_scan, copied_scan}
    assert found[0][1] == found[1][1]

\n