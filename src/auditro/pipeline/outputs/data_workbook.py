"""O3: Clean Verified Data Workbook (.xlsx) generator."""
from __future__ import annotations

from pathlib import Path

import openpyxl
from openpyxl.styles import Font, PatternFill

from auditro.rules.models import BillSubmission


def generate_clean_workbook(
    out_path: Path,
    *,
    ticket_no: str,
    client_code: str,
    submission: BillSubmission,
) -> Path:
    """Write O3 Clean Verified Data Workbook (.xlsx) from a normalized BillSubmission."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws_hdr = wb.active
    if ws_hdr is None:
        raise RuntimeError("Workbook missing active worksheet.")
    ws_hdr.title = "Header"

    hdr_fill = PatternFill("solid", fgColor="1E3A5F")
    hdr_font = Font(color="FFFFFF", bold=True)

    ws_hdr.append(["Field", "Value"])
    for cell in ws_hdr[1]:
        cell.fill = hdr_fill
        cell.font = hdr_font

    h = submission.header
    pairs = [
        ("ticket_no", ticket_no),
        ("client_code", client_code),
        ("invoice_no", h.invoice_no),
        ("invoice_date_bs", h.invoice_date_bs),
        ("seller_pan", h.seller_pan),
        ("buyer_name", h.buyer_name),
        ("buyer_pan", h.buyer_pan or ""),
        ("title", h.title),
        ("discount", f"{h.discount:.2f}"),
        ("taxable_total", f"{h.taxable_total:.2f}"),
        ("vat_amount", f"{h.vat_amount:.2f}"),
        ("grand_total", f"{h.grand_total:.2f}"),
        ("amount_in_words", h.amount_in_words),
    ]
    for k, v in pairs:
        ws_hdr.append([k, v])

    ws_lines = wb.create_sheet("Lines")
    ws_lines.append(
        ["Row", "Description", "Quantity", "Rate", "Amount", "VAT Applicable", "Discount"]
    )
    for cell in ws_lines[1]:
        cell.fill = hdr_fill
        cell.font = hdr_font

    for line in submission.lines:
        ws_lines.append(
            [
                line.row,
                line.description,
                f"{line.quantity:.2f}",
                f"{line.rate:.2f}",
                f"{line.amount:.2f}",
                "YES" if line.vat_applicable else "NO",
                f"{line.discount:.2f}",
            ]
        )

    wb.save(out_path)
    wb.close()
    return out_path
