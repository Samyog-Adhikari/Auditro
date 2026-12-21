"""Unit tests for M5-T1 local OCR preprocessing, engine, classifier, and 3-tier extractor."""
from __future__ import annotations

import io
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytesseract
import pytest
from docx import Document as DocxDocument
from PIL import Image, ImageDraw
from reportlab.pdfgen import canvas

from auditro.core.exceptions import GateError
from auditro.pipeline.classify import classify_document
from auditro.pipeline.extract.bill_ocr import extract_bill_from_ocr
from auditro.pipeline.extract.confidence import classify_field_confidence
from auditro.pipeline.extract.profiles import LayoutProfile
from auditro.pipeline.normalize import normalize_document
from auditro.pipeline.ocr_engine import (
    LocalOcrEngine,
    OcrPageResult,
    OcrWord,
    normalize_devanagari_digits,
)
from auditro.pipeline.ocr_preprocess import preprocess_for_ocr


def _make_png_bytes(width: int = 400, height: int = 200) -> bytes:
    img = Image.new("RGB", (width, height), color="white")
    draw = ImageDraw.Draw(img)
    draw.text((20, 20), "TAX INVOICE", fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_normalize_pdf_docx_and_image(tmp_path: Path) -> None:
    img_path = tmp_path / "scan.png"
    img_path.write_bytes(_make_png_bytes())
    img_pages = normalize_document(img_path)
    assert len(img_pages) == 1
    assert img_pages[0].width == 400

    docx_path = tmp_path / "bill.docx"
    doc = DocxDocument()
    doc.add_paragraph("Tax Invoice INV-2083-001")
    doc.save(str(docx_path))
    docx_pages = normalize_document(docx_path)
    assert len(docx_pages) == 1
    assert "INV-2083-001" in docx_pages[0].native_text

    pdf_path = tmp_path / "native.pdf"
    c = canvas.Canvas(str(pdf_path))
    c.drawString(50, 750, "Tax Invoice No: INV-2083-002")
    c.save()
    pdf_pages = normalize_document(pdf_path)
    assert len(pdf_pages) == 1
    assert "INV-2083-002" in pdf_pages[0].native_text
    assert pdf_pages[0].image_bytes is not None


def test_preprocess_and_devanagari_normalization() -> None:
    assert normalize_devanagari_digits("प्यान ६०१२३४५६७") == "प्यान 601234567"
    thresh = preprocess_for_ocr(_make_png_bytes(300, 150))
    # Width < 1200 triggers 2x upscale
    assert thresh.shape == (300, 600)


def test_local_ocr_engine_cache_and_missing_binary() -> None:
    fake_data = {
        "text": ["", "Invoice", "६०१२३४५६७"],
        "conf": ["-1", "95", "88"],
        "left": [0, 10, 80],
        "top": [0, 20, 20],
        "width": [0, 50, 70],
        "height": [0, 15, 15],
    }
    engine = LocalOcrEngine()
    png = _make_png_bytes()

    with patch("auditro.pipeline.ocr_engine.pytesseract.image_to_data", return_value=fake_data):
        res1 = engine.recognize_page(png, page_no=1)
        assert res1.from_cache is False
        assert res1.words[1].text == "601234567"
        res2 = engine.recognize_page(png, page_no=1)
        assert res2.from_cache is True

    with patch(
        "auditro.pipeline.ocr_engine.pytesseract.image_to_data",
        side_effect=pytesseract.TesseractNotFoundError(),
    ), pytest.raises(GateError, match="Tesseract 5 binary"):
        LocalOcrEngine().recognize_page(_make_png_bytes(420, 210))


def test_classify_document_and_unrouted_fallback() -> None:
    bill_cls = classify_document("Tax Invoice No: INV-1 Buyer PAN: 601234567 Grand Total: 11300")
    assert bill_cls.gate == "bill"
    assert bill_cls.confidence >= 0.75

    unrouted = classify_document("Random memo without any gate keywords")
    assert unrouted.gate == "Unrouted"

    empty_cls = classify_document("   ")
    assert empty_cls.gate == "Unrouted"


def test_bill_ocr_three_tier_extraction_and_confidence_thresholds() -> None:
    conf_hi, status_hi = classify_field_confidence(ocr_conf=0.95, pattern_matched=True)
    assert conf_hi >= 0.90 and status_hi == "accepted"
    conf_lo, status_lo = classify_field_confidence(ocr_conf=0.60, pattern_matched=True)
    assert conf_lo < 0.70 and status_lo == "unverified"

    words = [
        OcrWord("Invoice", [10, 40, 60, 55], 0.95),
        OcrWord("No", [65, 40, 85, 55], 0.95),
        OcrWord("INV-2083-099", [100, 40, 200, 55], 0.95),
        OcrWord("Date", [10, 70, 45, 85], 0.94),
        OcrWord("2083-05-15", [80, 70, 160, 85], 0.94),
        OcrWord("Buyer", [10, 100, 50, 115], 0.60),
        OcrWord("PAN", [55, 100, 85, 115], 0.60),
        OcrWord("601234567", [100, 100, 190, 115], 0.60),  # low conf -> EXT-003
        OcrWord("Taxable", [10, 130, 70, 145], 0.95),
        OcrWord("10000.00", [100, 130, 180, 145], 0.95),
        OcrWord("Grand", [10, 190, 55, 205], 0.95),
        OcrWord("Total", [60, 190, 100, 205], 0.95),
        OcrWord("11300.00", [110, 190, 200, 205], 0.95),  # VAT inferred via arithmetic retry
    ]
    profile = LayoutProfile(
        client_code="ABC",
        gate="bill",
        field_boxes={"header.invoice_no": [95, 35, 205, 60]},
    )
    page = OcrPageResult(
        page_no=1,
        text=" ".join(w.text for w in words),
        words=words,
        mean_confidence=0.90,
    )
    res = extract_bill_from_ocr([page], profile=profile, default_buyer_name="ABC Trading")
    assert res.submission.header.invoice_no == "INV-2083-099"
    assert res.submission.field_meta["header.invoice_no"].source == "ocr_profile"
    assert res.submission.header.vat_amount == Decimal("1300.00")
    assert res.needs_verification is True
    assert any(f.rule_id == "EXT-003" for f in res.extract_findings)
