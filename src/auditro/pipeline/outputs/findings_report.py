"""O2: Findings Report PDF generator via ReportLab."""
from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from auditro.rules.models import Finding


def generate_findings_pdf(
    out_path: Path,
    *,
    ticket_no: str,
    client_code: str,
    gate: str,
    passed: bool,
    findings: list[Finding],
    generated_at_ktm: str,
) -> Path:
    """Write an O2 Findings Report PDF and return its path."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(out_path), pagesize=A4, title=f"Auditro Findings - {ticket_no}")
    styles = getSampleStyleSheet()
    story: list[object] = []

    status_label = "PASSED" if passed else "FAILED"
    story.append(
        Paragraph(
            f"<b>Auditro Quality Gate — Findings Report ({ticket_no})</b>",
            styles["Title"],
        )
    )
    story.append(Spacer(1, 8))
    story.append(
        Paragraph(
            f"Client: <b>{client_code}</b> | Gate: <b>#{gate}</b> | "
            f"Status: <b>{status_label}</b> | Generated (KTM): {generated_at_ktm}",
            styles["Normal"],
        )
    )
    story.append(Spacer(1, 12))

    if not findings:
        story.append(Paragraph("No findings. All deterministic checks passed.", styles["Normal"]))
    else:
        rows: list[list[object]] = [["Rule ID", "Severity", "Message", "Fix Hint"]]
        for f in findings:
            rows.append(
                [
                    Paragraph(f.rule_id, styles["BodyText"]),
                    Paragraph(f.severity.upper(), styles["BodyText"]),
                    Paragraph(f.message, styles["BodyText"]),
                    Paragraph(f.fix_hint or "-", styles["BodyText"]),
                ]
            )
        table = Table(rows, colWidths=[65, 65, 200, 170], repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A5F")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                ]
            )
        )
        story.append(table)

    doc.build(story)
    return out_path
