"""220-document synthetic OCR classification and field extraction benchmark."""
from __future__ import annotations

import time
from decimal import Decimal

from auditro.pipeline.classify import classify_document
from auditro.pipeline.extract.bill_ocr import extract_bill_from_ocr
from auditro.pipeline.ocr_engine import OcrPageResult, OcrWord


def run_benchmark(n_docs: int = 220) -> tuple[int, int, float]:
    """Run synthetic OCR extraction + classification benchmark over `n_docs` documents."""
    passed = 0
    t0 = time.perf_counter()
    for i in range(n_docs):
        inv_no = f"INV-2083-{i + 1:03d}"
        pan = f"60{1000000 + i:07d}"
        taxable = Decimal("10000.00") + Decimal(i * 100)
        vat = (taxable * Decimal("0.13")).quantize(Decimal("0.01"))
        grand = taxable + vat

        words = [
            OcrWord("Tax", [10, 10, 40, 25], 0.96),
            OcrWord("Invoice", [45, 10, 110, 25], 0.96),
            OcrWord("Invoice", [10, 40, 60, 55], 0.95),
            OcrWord("No", [65, 40, 85, 55], 0.95),
            OcrWord(inv_no, [100, 40, 200, 55], 0.95),
            OcrWord("Date", [10, 70, 45, 85], 0.94),
            OcrWord("2083-05-15", [80, 70, 160, 85], 0.94),
            OcrWord("Buyer", [10, 100, 50, 115], 0.93),
            OcrWord("PAN", [55, 100, 85, 115], 0.93),
            OcrWord(pan, [100, 100, 190, 115], 0.95),
            OcrWord("Taxable", [10, 130, 70, 145], 0.95),
            OcrWord(str(taxable), [100, 130, 180, 145], 0.94),
            OcrWord("VAT", [10, 160, 40, 175], 0.95),
            OcrWord(str(vat), [100, 160, 180, 175], 0.94),
            OcrWord("Grand", [10, 190, 55, 205], 0.95),
            OcrWord("Total", [60, 190, 100, 205], 0.95),
            OcrWord(str(grand), [110, 190, 200, 205], 0.95),
        ]
        page = OcrPageResult(
            page_no=1,
            text=" ".join(w.text for w in words) + " seller pan",
            words=words,
            mean_confidence=0.95,
        )
        cls = classify_document(page.text)
        res = extract_bill_from_ocr([page])
        ok = (
            cls.gate == "bill"
            and res.submission.header.invoice_no == inv_no
            and res.submission.header.buyer_pan == pan
            and res.submission.header.grand_total == grand
        )
        if ok:
            passed += 1
    elapsed = time.perf_counter() - t0
    return passed, n_docs, elapsed


if __name__ == "__main__":
    ok_count, total, secs = run_benchmark(220)
    print(f"OCR benchmark: {ok_count}/{total} passed in {secs:.3f}s")
    if ok_count != total:
        raise SystemExit(1)
