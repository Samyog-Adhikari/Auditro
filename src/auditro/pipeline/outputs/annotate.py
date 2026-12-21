"""O4/O5: Annotated copy generator for Excel (.xlsx) and PDF files."""
from __future__ import annotations

import shutil
from pathlib import Path

import openpyxl
from openpyxl.styles import Font, PatternFill
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from auditro.rules.models import Finding


def generate_annotated_copy(
    source_path: Path,
    out_path: Path,
    *,
    ticket_no: str,
    findings: list[Finding],
) -> Path:
    """Create an annotated copy of the source Excel or PDF file with gate findings."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ext = source_path.suffix.casefold()

    if ext == ".xlsx":
        shutil.copy2(source_path, out_path)
        wb = openpyxl.load_workbook(out_path)
        if "Auditro_Findings" in wb.sheetnames:
            del wb["Auditro_Findings"]
        ws = wb.create_sheet("Auditro_Findings")
        ws.append(["Ticket", ticket_no, "Total Findings", len(findings)])
        ws.append(["Rule ID", "Severity", "Location", "Message", "Fix Hint"])
        fill = PatternFill("solid", fgColor="1E3A5F")
        font = Font(color="FFFFFF", bold=True)
        for cell in ws[2]:
            cell.fill = fill
            cell.font = font
        for f in findings:
            ws.append(
                [
                    f.rule_id,
                    f.severity.upper(),
                    str(f.location or ""),
                    f.message,
                    f.fix_hint or "",
                ]
            )
        wb.save(out_path)
        wb.close()
        return out_path

    if ext == ".pdf":
        summary_pdf = out_path.with_name(f".{out_path.stem}_summary.pdf")
        doc = SimpleDocTemplate(str(summary_pdf), pagesize=A4)
        styles = getSampleStyleSheet()
        story: list[object] = [
            Paragraph(f"<b>Auditro Gate Annotations — {ticket_no}</b>", styles["Title"]),
            Spacer(1, 8),
        ]
        if not findings:
            story.append(Paragraph("PASSED: 0 findings.", styles["Normal"]))
        else:
            for f in findings:
                story.append(
                    Paragraph(
                        f"<b>[{f.severity.upper()}] {f.rule_id}</b>: {f.message}",
                        styles["Normal"],
                    )
                )
        doc.build(story)

        writer = PdfWriter()
        for page in PdfReader(str(summary_pdf)).pages:
            writer.add_page(page)
        for page in PdfReader(str(source_path)).pages:
            writer.add_page(page)
        with out_path.open("wb") as fh:
            writer.write(fh)
        summary_pdf.unlink(missing_ok=True)
        return out_path

    shutil.copy2(source_path, out_path)
    return out_path
