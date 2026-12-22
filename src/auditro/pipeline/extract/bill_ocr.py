"""3-tier OCR + native text extractor for #bill submissions."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from auditro.pipeline.extract.anchors import find_value_near_anchor
from auditro.pipeline.extract.confidence import (
    build_extraction_findings,
    classify_field_confidence,
)
from auditro.pipeline.extract.patterns import (
    extract_bs_date,
    extract_invoice_no,
    extract_money,
    extract_pan,
)
from auditro.pipeline.extract.profiles import LayoutProfile, extract_from_profile
from auditro.pipeline.ocr_engine import OcrPageResult
from auditro.rules.models import (
    BillHeader,
    BillLine,
    BillSubmission,
    FieldMeta,
    FieldStatus,
    Finding,
)
from auditro.utils.money import quantize_money


@dataclass(frozen=True)
class BillOcrResult:
    """Extracted #bill submission plus extraction-level findings."""

    submission: BillSubmission
    extract_findings: list[Finding]
    needs_verification: bool


def extract_bill_from_ocr(
    pages: list[OcrPageResult],
    *,
    native_text: str = "",
    profile: LayoutProfile | None = None,
    default_buyer_name: str = "",
    default_seller_pan: str = "",
    default_title: str = "",
) -> BillOcrResult:
    """Extract a BillSubmission using LayoutProfile -> Anchor Proximity -> Regex + Math Retry."""
    all_words = [w for p in pages for w in p.words]
    full_text = "\n".join(
        part for part in [native_text, *(p.text for p in pages)] if part.strip()
    )
    page_no = pages[0].page_no if pages else 1

    profile_hits = extract_from_profile(all_words, profile) if profile else {}
    field_meta: dict[str, FieldMeta] = {}

    def _pick(
        field_key: str,
        anchors: tuple[str, ...],
        regex_fn: object,
        *,
        is_native_high: bool = False,
        allow_fulltext_fallback: bool = True,
    ) -> str | None:
        if field_key in profile_hits:
            raw_val, bbox, conf = profile_hits[field_key]
            parsed = regex_fn(raw_val) if callable(regex_fn) else raw_val
            final_conf, status = classify_field_confidence(
                ocr_conf=conf,
                pattern_matched=parsed is not None,
            )
            field_meta[field_key] = FieldMeta(
                source="ocr_profile",
                page=page_no,
                bbox=bbox,
                raw=raw_val,
                ocr_conf=conf,
                confidence=final_conf,
                status=status,
            )
            return None if parsed is None else str(parsed)

        anchor_hit = find_value_near_anchor(all_words, anchors)
        if anchor_hit is not None:
            parsed = regex_fn(anchor_hit.value) if callable(regex_fn) else anchor_hit.value
            final_conf, status = classify_field_confidence(
                ocr_conf=anchor_hit.ocr_conf,
                pattern_matched=parsed is not None,
            )
            field_meta[field_key] = FieldMeta(
                source="ocr_anchor",
                page=anchor_hit.page_no,
                bbox=anchor_hit.bbox,
                raw=anchor_hit.value,
                ocr_conf=anchor_hit.ocr_conf,
                confidence=final_conf,
                status=status,
            )
            if parsed is not None:
                return str(parsed)

        fallback = (
            regex_fn(full_text)
            if allow_fulltext_fallback and callable(regex_fn)
            else None
        )
        base_conf = 0.95 if is_native_high else (pages[0].mean_confidence if pages else 0.5)
        if fallback is not None and field_key == "header.buyer_pan":
            base_conf = min(base_conf, 0.85)
        final_conf, status = classify_field_confidence(
            ocr_conf=base_conf,
            pattern_matched=fallback is not None,
        )
        field_meta[field_key] = FieldMeta(
            source="native_text" if is_native_high else "ocr_regex",
            page=page_no,
            bbox=None,
            raw=None if fallback is None else str(fallback),
            ocr_conf=base_conf,
            confidence=final_conf,
            status=status,
        )
        return None if fallback is None else str(fallback)

    is_native = bool(native_text.strip()) and not all_words
    inv_no = _pick(
        "header.invoice_no",
        ("Invoice No", "Bill No", "Inv No"),
        lambda s: extract_invoice_no(s) or s.strip(),
        is_native_high=is_native,
    ) or extract_invoice_no(full_text) or ""
    inv_date = _pick(
        "header.invoice_date_bs",
        ("Date", "Invoice Date", "BS Date"),
        extract_bs_date,
        is_native_high=is_native,
    ) or ""
    buyer_pan = _pick(
        "header.buyer_pan",
        ("Buyer PAN", "Customer PAN", "Client PAN"),
        extract_pan,
        is_native_high=is_native,
    )
    seller_pan = _pick(
        "header.seller_pan",
        ("Seller PAN", "Supplier PAN", "Seller Tax ID"),
        extract_pan,
        is_native_high=is_native,
        allow_fulltext_fallback=False,
    ) or default_seller_pan
    taxable_str = _pick(
        "header.taxable_total",
        ("Taxable", "Taxable Total", "Sub Total"),
        extract_money,
        is_native_high=is_native,
        allow_fulltext_fallback=False,
    )
    vat_str = _pick(
        "header.vat_amount",
        ("VAT", "VAT 13%", "VAT Amount"),
        extract_money,
        is_native_high=is_native,
        allow_fulltext_fallback=False,
    )
    grand_str = _pick(
        "header.grand_total",
        ("Grand Total", "Total", "Net Total"),
        extract_money,
        is_native_high=is_native,
        allow_fulltext_fallback=False,
    )

    if default_buyer_name:
        buyer_name = default_buyer_name
        field_meta["header.buyer_name"] = FieldMeta(
            source="provided_client_context",
            raw=default_buyer_name,
            ocr_conf=1.0,
            confidence=1.0,
            status="accepted",
        )
    else:
        buyer_name = ""
        field_meta["header.buyer_name"] = FieldMeta(
            source="manual_verification",
            raw=None,
            ocr_conf=0.0,
            confidence=0.0,
            status="unverified",
        )

    title = default_title
    if not title:
        if "tax invoice" in full_text.casefold():
            title = "Tax Invoice"
            title_conf = min(0.95, max((page.mean_confidence for page in pages), default=0.95))
            title_status: FieldStatus = "accepted" if title_conf >= 0.90 else "unverified"
            field_meta["header.title"] = FieldMeta(
                source="native_text" if not all_words else "ocr_text",
                page=page_no,
                raw=title,
                ocr_conf=title_conf,
                confidence=title_conf,
                status=title_status,
            )
        else:
            field_meta["header.title"] = FieldMeta(
                source="manual_verification",
                raw=None,
                ocr_conf=0.0,
                confidence=0.0,
                status="unverified",
            )

    taxable = quantize_money(Decimal(taxable_str or "0.00"), 2)
    vat_amt = quantize_money(Decimal(vat_str or "0.00"), 2)
    grand = quantize_money(Decimal(grand_str or "0.00"), 2)

    # Arithmetic retry: if two of {taxable, vat, grand} exist and third is 0, infer missing
    if taxable > 0 and vat_amt == 0 and grand > taxable:
        vat_amt = quantize_money(grand - taxable, 2)
    elif taxable == 0 and vat_amt >= 0 and grand > vat_amt:
        taxable = quantize_money(grand - vat_amt, 2)
    elif grand == 0 and taxable > 0:
        grand = quantize_money(taxable + vat_amt, 2)

    lines = [
        BillLine(
            row=1,
            description="Extracted Invoice Services",
            quantity=Decimal("1"),
            rate=taxable,
            amount=taxable,
            vat_applicable=vat_amt > 0,
        )
    ]

    submission = BillSubmission(
        header=BillHeader(
            invoice_no=inv_no,
            invoice_date_bs=inv_date,
            seller_pan=seller_pan,
            buyer_name=buyer_name,
            buyer_pan=buyer_pan,
            title=title,
            taxable_total=taxable,
            vat_amount=vat_amt,
            grand_total=grand,
            amount_in_words="",
        ),
        lines=lines,
        pdf_text=full_text or None,
        has_pdf_attachment=bool(native_text),
        field_meta=field_meta,
    )
    ext_findings = build_extraction_findings(field_meta)
    needs_ver = any(m.status == "unverified" for m in field_meta.values())
    return BillOcrResult(
        submission=submission,
        extract_findings=ext_findings,
        needs_verification=needs_ver,
    )
