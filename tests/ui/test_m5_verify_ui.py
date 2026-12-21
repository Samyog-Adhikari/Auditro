"""PySide6 UI tests for M5-T2 OCR Verification Overlay and Unrouted/Edits panels."""
from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import MagicMock

from PIL import Image
from pytestqt.qtbot import QtBot

from auditro.data.dtos import TicketDetailDTO, TicketSummaryDTO, UserProfileDTO
from auditro.services.ticket_service import TicketService
from auditro.ui.views.tickets_view import TicketsView
from auditro.ui.views.verify_view import VerificationItem, VerifyView, confidence_color

RULES_DIR = Path(__file__).resolve().parents[2] / "rules"


def _sample_png() -> bytes:
    img = Image.new("RGB", (400, 300), color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_verify_view_renders_bboxes_and_submits_edits(qtbot: QtBot) -> None:
    assert confidence_color(0.95).name().upper() == "#16A34A"
    assert confidence_color(0.80).name().upper() == "#D97706"
    assert confidence_color(0.50).name().upper() == "#DC2626"

    view = VerifyView()
    qtbot.addWidget(view)

    items = [
        VerificationItem(
            field="header.invoice_no",
            label="Invoice No",
            value_ocr="INV-2083-012",
            value_final="INV-2083-012",
            bbox=[20, 20, 140, 45],
            confidence=0.95,
            status="accepted",
        ),
        VerificationItem(
            field="header.buyer_pan",
            label="Buyer PAN",
            value_ocr="60123456?",
            value_final="60123456?",
            bbox=[20, 60, 140, 85],
            confidence=0.55,
            status="unverified",
        ),
    ]
    view.load_page(items, image_bytes=_sample_png())
    assert view.table.rowCount() == 2
    assert len(view._rect_items) == 2

    view.table.selectRow(1)
    assert view._rect_items["header.buyer_pan"].pen().widthF() == 4.0

    view.table.item(1, 3).setText("601234567")  # type: ignore[union-attr]
    view.submit_btn.click()
    assert view.last_submitted_corrections["header.buyer_pan"] == ("60123456?", "601234567")

    view.save_profile_btn.click()
    assert set(view.last_saved_profile.keys()) == {"header.invoice_no", "header.buyer_pan"}


def test_tickets_view_shows_unrouted_bar_and_senior_edits_since_ocr(qtbot: QtBot) -> None:
    repo = MagicMock()
    ticket = TicketSummaryDTO(
        id="t-unrouted",
        ticket_no="GATE-2083-00009",
        client_id=None,
        client_code=None,
        gate="bill",
        status="Unrouted",
        current_round=1,
        submitted_by="u1",
        submitted_by_name="Ram",
    )
    repo.list_tickets.return_value = [ticket]
    repo.get_ticket_detail.return_value = TicketDetailDTO(
        ticket=ticket,
        ocr_edits=[
            {
                "field": "header.buyer_pan",
                "ocr_val": "60123456?",
                "final_val": "601234567",
                "edited_by": "Ram",
            }
        ],
    )
    actor = UserProfileDTO(
        id="u-sr",
        email="sr@auditro.local",
        full_name="Sita Senior",
        role="senior",
    )
    view = TicketsView(TicketService(repo=repo, rules_dir=RULES_DIR), actor)
    qtbot.addWidget(view)

    view.refresh()
    qtbot.waitUntil(lambda: view.queue_table.rowCount() == 1, timeout=5000)
    view.queue_table.selectRow(0)
    qtbot.waitUntil(lambda: view.edits_table.rowCount() == 1, timeout=5000)
    assert not view.route_container.isHidden()
    assert view.edits_table.item(0, 2).text() == "601234567"  # type: ignore[union-attr]
