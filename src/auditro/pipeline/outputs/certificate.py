"""O6: Approval Certificate PDF generator via ReportLab."""
from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def generate_approval_certificate(
    out_path: Path,
    *,
    ticket_no: str,
    client_code: str,
    gate: str,
    approver_name: str,
    approved_at_ktm: str,
    file_sha256: str,
    rule_set_version: str,
) -> Path:
    """Write O6 Approval Certificate PDF for an Approved ticket."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(out_path), pagesize=A4, title=f"Approval Certificate - {ticket_no}")
    styles = getSampleStyleSheet()

    badge = Table([["APPROVED — AUDITRO QUALITY REVIEW GATE"]], colWidths=[460])
    badge.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#166534")),
                ("TEXTCOLOR", (0, 0), (-1, -1), colors.white),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("FONTSIZE", (0, 0), (-1, -1), 13),
                ("TOPPADDING", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )

    details = Table(
        [
            ["Ticket No", ticket_no],
            ["Client Code", client_code],
            ["Gate", f"#{gate}"],
            ["Rule Set Version", rule_set_version],
            ["Approved By", approver_name],
            ["Approved At (KTM)", approved_at_ktm],
            ["Document SHA-256", file_sha256],
        ],
        colWidths=[150, 310],
    )
    details.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )

    story: list[object] = [
        Paragraph("<b>Auditro Quality Gate — Approval Certificate</b>", styles["Title"]),
        Spacer(1, 12),
        badge,
        Spacer(1, 16),
        details,
    ]
    doc.build(story)
    return out_path
