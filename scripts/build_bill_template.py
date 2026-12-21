"""Generate the official templates_xlsx/bill_v1.xlsx template and golden fixtures."""
from __future__ import annotations

from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.workbook.defined_name import DefinedName


def create_bill_workbook(
    out_path: Path,
    *,
    template_version: str = "bill_v1",
    invoice_no: str = "INV-2083-012",
    invoice_date_bs: str = "2083-05-15",
    seller_pan: str = "300000001",
    buyer_name: str = "ABC Trading Pvt. Ltd.",
    buyer_pan: str | None = "601234567",
    invoice_title: str = "Tax Invoice",
    discount: float = 0.0,
    taxable_total: float = 10000.0,
    vat_amount: float | str = 1300.0,
    grand_total: float = 11300.0,
    amount_in_words: str = "Eleven thousand three hundred rupees only",
    payment_terms_days: int = 30,
    lines: list[tuple[str, float, float, float, bool, float]] | None = None,
) -> None:
    """Create a styled bill_v1.xlsx workbook with named ranges."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Bill"

    header_fill = PatternFill("solid", fgColor="1E3A5F")
    header_font = Font(color="FFFFFF", bold=True, size=11)
    label_font = Font(bold=True, size=10)

    ws["A1"] = "AUDITRO #BILL TEMPLATE"
    ws["A1"].font = Font(bold=True, size=14, color="1E3A5F")
    ws["E1"] = "Template Version"
    ws["F1"] = template_version

    fields = [
        ("A3", "Invoice Title", "B3", invoice_title, "invoice_title"),
        ("A4", "Invoice No", "B4", invoice_no, "invoice_no"),
        ("A5", "Invoice Date (BS)", "B5", invoice_date_bs, "invoice_date_bs"),
        ("A6", "Seller PAN", "B6", seller_pan, "seller_pan"),
        ("A7", "Buyer Name", "B7", buyer_name, "buyer_name"),
        ("A8", "Buyer PAN", "B8", buyer_pan or "", "buyer_pan"),
        ("A9", "Payment Terms (Days)", "B9", payment_terms_days, "payment_terms_days"),
        ("D3", "Discount", "E3", discount, "discount"),
        ("D4", "Taxable Total", "E4", taxable_total, "taxable_total"),
        ("D5", "VAT Amount", "E5", vat_amount, "vat_amount"),
        ("D6", "Grand Total", "E6", grand_total, "grand_total"),
        ("D7", "Amount in Words", "E7", amount_in_words, "amount_in_words"),
    ]

    wb.defined_names.add(DefinedName("template_version", attr_text="Bill!$F$1"))
    for lbl_cell, lbl, val_cell, val, name in fields:
        ws[lbl_cell] = lbl
        ws[lbl_cell].font = label_font
        ws[val_cell] = val
        col = val_cell[0]
        row = val_cell[1:]
        wb.defined_names.add(DefinedName(name, attr_text=f"Bill!${col}${row}"))

    headers = ["Description", "Quantity", "Rate", "Amount", "VAT Applicable", "Discount"]
    for col_idx, text in enumerate(headers, start=1):
        cell = ws.cell(row=11, column=col_idx, value=text)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    rows = lines or [
        ("Monthly Accounting Retainer", 1.0, 10000.0, 10000.0, True, 0.0),
    ]
    for offset, row_data in enumerate(rows):
        r = 12 + offset
        for col_idx, val in enumerate(row_data, start=1):
            ws.cell(row=r, column=col_idx, value=val)

    wb.defined_names.add(DefinedName("line_items", attr_text="Bill!$A$12:$F$31"))

    widths = {"A": 34, "B": 26, "C": 14, "D": 18, "E": 38, "F": 16}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w

    wb.save(out_path)


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    create_bill_workbook(root / "templates_xlsx" / "bill_v1.xlsx")

    golden = root / "tests" / "golden" / "bill"
    create_bill_workbook(golden / "pass_standard" / "invoice.xlsx")
    create_bill_workbook(
        golden / "fail_parse_version" / "invoice.xlsx",
        template_version="bill_v0",
    )
    create_bill_workbook(
        golden / "fail_parse_formula_error" / "invoice.xlsx",
        vat_amount="#REF!",
    )
    create_bill_workbook(
        golden / "fail_bill_math_and_pan" / "invoice.xlsx",
        buyer_pan="12345",
        grand_total=12000.0,
        amount_in_words="Twelve thousand rupees only",
    )
    create_bill_workbook(
        golden / "fail_bill_vat_exempt" / "invoice.xlsx",
        lines=[("Statutory Audit Preparation", 1.0, 5000.0, 5000.0, False, 0.0)],
        taxable_total=5000.0,
        vat_amount=650.0,
        grand_total=5650.0,
        amount_in_words="Five thousand six hundred fifty rupees only",
    )
