"""Named-range Excel parser for the official #bill template (bill_v1.xlsx)."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.workbook.workbook import Workbook

from auditro.rules.models import BillHeader, BillLine, BillSubmission, FieldMeta, Finding
from auditro.utils.money import quantize_money

TEMPLATE_VERSION = "bill_v1"
_EXCEL_ERRORS: frozenset[str] = frozenset(
    {"#REF!", "#DIV/0!", "#N/A", "#VALUE!", "#NAME?", "#NUM!", "#NULL!"}
)
_REQUIRED_NAMES: tuple[str, ...] = (
    "template_version",
    "invoice_no",
    "invoice_date_bs",
    "seller_pan",
    "buyer_name",
    "buyer_pan",
    "invoice_title",
    "discount",
    "taxable_total",
    "vat_amount",
    "grand_total",
    "amount_in_words",
    "line_items",
)


@dataclass(frozen=True)
class BillExcelParseResult:
    """Result of parsing a #bill Excel workbook."""

    submission: BillSubmission | None
    parse_findings: list[Finding]


def _is_excel_error(val: Any) -> bool:
    return isinstance(val, str) and val.strip().upper() in _EXCEL_ERRORS


def _to_decimal(val: Any, default: str = "0.00") -> Decimal:
    if val is None or (isinstance(val, str) and not val.strip()):
        return Decimal(default)
    try:
        return quantize_money(Decimal(str(val).strip().replace(",", "")), 2)
    except InvalidOperation:
        return Decimal(default)


def _to_bool(val: Any, default: bool = True) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return default
    text = str(val).strip().casefold()
    if text in {"1", "true", "yes", "y"}:
        return True
    if text in {"0", "false", "no", "n"}:
        return False
    return default


def _read_single_named_cell(wb: Workbook, name: str) -> tuple[Any, str | None]:
    defn = wb.defined_names.get(name)
    if defn is None:
        return None, None
    dests = list(defn.destinations)
    if not dests:
        return None, None
    sheet_name, coord = dests[0]
    ws = wb[sheet_name]
    clean_coord = coord.replace("$", "")
    cell = ws[clean_coord]
    return cell.value, f"{sheet_name}!{clean_coord}"


def _read_named_table(wb: Workbook, name: str) -> list[tuple[int, list[Any]]]:
    defn = wb.defined_names.get(name)
    if defn is None:
        return []
    dests = list(defn.destinations)
    if not dests:
        return []
    sheet_name, coord_range = dests[0]
    ws = wb[sheet_name]
    rows_out: list[tuple[int, list[Any]]] = []
    for row_cells in ws[coord_range]:
        vals = [c.value for c in row_cells]
        if all(v is None or (isinstance(v, str) and not v.strip()) for v in vals):
            continue
        excel_row_num = int(row_cells[0].row or 0)
        rows_out.append((excel_row_num, vals))
    return rows_out


def parse_bill_excel(path: Path) -> BillExcelParseResult:
    """Parse an official #bill Excel workbook into a BillSubmission + PARSE findings."""
    findings: list[Finding] = []
    wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
    try:
        # PARSE-003: scan sheets for Excel formula errors
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=False):
                for cell in row:
                    if _is_excel_error(cell.value):
                        findings.append(
                            Finding(
                                rule_id="PARSE-003",
                                severity="blocker",
                                message=(
                                    f"Formula error {cell.value!r} found at "
                                    f"{ws.title}!{cell.coordinate}."
                                ),
                                fix_hint="Fix the broken Excel formula before submitting.",
                                location={"cell": f"{ws.title}!{cell.coordinate}"},
                                wiki_ref="billing-standard#excel-errors",
                            )
                        )

        # PARSE-002: verify required named ranges exist
        missing_names = [n for n in _REQUIRED_NAMES if wb.defined_names.get(n) is None]
        if missing_names:
            findings.append(
                Finding(
                    rule_id="PARSE-002",
                    severity="blocker",
                    message=f"Missing required template named ranges: {', '.join(missing_names)}.",
                    fix_hint="Use the official bill_v1.xlsx template without deleting named cells.",
                    wiki_ref="billing-standard#template",
                )
            )
            return BillExcelParseResult(submission=None, parse_findings=findings)

        # PARSE-001: template version check
        version_val, version_coord = _read_single_named_cell(wb, "template_version")
        if str(version_val or "").strip() != TEMPLATE_VERSION:
            findings.append(
                Finding(
                    rule_id="PARSE-001",
                    severity="blocker",
                    message=(
                        f"Unsupported template version {version_val!r}; "
                        f"expected {TEMPLATE_VERSION!r}."
                    ),
                    fix_hint=f"Download and use the official {TEMPLATE_VERSION}.xlsx template.",
                    location={"cell": version_coord},
                    wiki_ref="billing-standard#template-version",
                )
            )
            return BillExcelParseResult(submission=None, parse_findings=findings)

        if findings:
            return BillExcelParseResult(submission=None, parse_findings=findings)

        field_meta: dict[str, FieldMeta] = {}

        def _val(name: str, field_key: str) -> Any:
            v, coord = _read_single_named_cell(wb, name)
            field_meta[field_key] = FieldMeta(
                source="template",
                cell=coord,
                raw=None if v is None else str(v),
                ocr_conf=1.0,
                confidence=1.0,
                status="template",
            )
            return v

        inv_no = str(_val("invoice_no", "header.invoice_no") or "").strip()
        inv_date = str(_val("invoice_date_bs", "header.invoice_date_bs") or "").strip()
        seller_pan = str(_val("seller_pan", "header.seller_pan") or "").strip()
        buyer_name = str(_val("buyer_name", "header.buyer_name") or "").strip()
        raw_buyer_pan = _val("buyer_pan", "header.buyer_pan")
        buyer_pan = str(raw_buyer_pan).strip() if raw_buyer_pan not in (None, "") else None
        title = str(_val("invoice_title", "header.title") or "").strip()
        discount = _to_decimal(_val("discount", "header.discount"))
        taxable_total = _to_decimal(_val("taxable_total", "header.taxable_total"))
        vat_amount = _to_decimal(_val("vat_amount", "header.vat_amount"))
        grand_total = _to_decimal(_val("grand_total", "header.grand_total"))
        amount_in_words = str(_val("amount_in_words", "header.amount_in_words") or "").strip()

        raw_terms, _ = _read_single_named_cell(wb, "payment_terms_days")
        payment_terms: int | None = None
        if raw_terms not in (None, ""):
            try:
                payment_terms = int(str(raw_terms).strip())
            except ValueError:
                payment_terms = None

        lines: list[BillLine] = []
        for idx, (_excel_row, row_vals) in enumerate(_read_named_table(wb, "line_items"), start=1):
            desc = str(row_vals[0] or "").strip() if len(row_vals) > 0 else ""
            qty = _to_decimal(row_vals[1] if len(row_vals) > 1 else None, "0")
            rate = _to_decimal(row_vals[2] if len(row_vals) > 2 else None, "0.00")
            amt = _to_decimal(row_vals[3] if len(row_vals) > 3 else None, "0.00")
            vat_app = _to_bool(row_vals[4] if len(row_vals) > 4 else True, default=True)
            line_disc = _to_decimal(row_vals[5] if len(row_vals) > 5 else None, "0.00")
            lines.append(
                BillLine(
                    row=idx,
                    description=desc,
                    quantity=qty,
                    rate=rate,
                    amount=amt,
                    vat_applicable=vat_app,
                    discount=line_disc,
                )
            )

        submission = BillSubmission(
            header=BillHeader(
                invoice_no=inv_no,
                invoice_date_bs=inv_date,
                seller_pan=seller_pan,
                buyer_name=buyer_name,
                buyer_pan=buyer_pan,
                title=title,
                discount=discount,
                taxable_total=taxable_total,
                vat_amount=vat_amount,
                grand_total=grand_total,
                amount_in_words=amount_in_words,
                payment_terms_days=payment_terms,
            ),
            lines=lines,
            field_meta=field_meta,
        )
        return BillExcelParseResult(submission=submission, parse_findings=findings)
    finally:
        wb.close()
