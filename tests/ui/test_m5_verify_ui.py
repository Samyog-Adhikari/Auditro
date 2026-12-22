"""PySide6 UI tests for M5-T2 OCR Verification Overlay and Unrouted/Edits panels."""
from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import MagicMock

from PIL import Image
from pytestqt.qtbot import QtBot

from auditro.data.dtos import (
    ClientDTO,
    ExtractedFieldDTO,
    OcrPageDTO,
    TicketDetailDTO,
    TicketSourceContentDTO,
    TicketSourceDocumentDTO,
    TicketSummaryDTO,
    UserProfileDTO,
)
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


def test_ticket_review_rechecks_saved_ocr_corrections(qtbot: QtBot) -> None:
    actor = UserProfileDTO(
        id="u-junior",
        email="junior@auditro.local",
        full_name="Ram Junior",
        role="junior",
    )
    ticket = TicketSummaryDTO(
        id="t-ocr",
        ticket_no="GATE-2083-00010",
        client_id="c1",
        client_code="ABC",
        gate="bill",
        status="NeedsVerification",
        current_round=1,
        submitted_by=actor.id,
    )
    repo = MagicMock()
    repo.list_tickets.return_value = [ticket]
    repo.get_ticket_detail.return_value = TicketDetailDTO(
        ticket=ticket,
        source_document=TicketSourceDocumentDTO(
            id="doc-1",
            round_id="round-1",
            filename="bill.png",
            mime="image/png",
            size_bytes=100,
            sha256="a" * 64,
            storage_path="",
            capture_type="scan",
        ),
        extracted_fields=[
            ExtractedFieldDTO(
                field="header.invoice_no",
                value_ocr="INV-I",
                value_final="INV-I",
                bbox=[1, 2, 30, 12],
                confidence=0.55,
                status="unverified",
            )
        ],
    )
    service = TicketService(repo=repo, rules_dir=RULES_DIR)
    repo.get_ticket_source_content.return_value = TicketSourceContentDTO(
        document=repo.get_ticket_detail.return_value.source_document,
        source_bytes=b"source bytes",
        ocr_pages=[
            OcrPageDTO(
                page_no=1,
                width=40,
                height=40,
                image_bytes=_sample_png(),
            )
        ],
    )
    service.verify_ticket_fields = MagicMock(return_value=ticket)  # type: ignore[method-assign]
    client_repo = MagicMock()
    client = ClientDTO(
        id="c1",
        code="ABC",
        legal_name="ABC Client",
        pan="123456789",
    )
    client_repo.list_clients.return_value = [client]
    client_repo.list_services.return_value = []
    from auditro.services.client_service import ClientService

    view = TicketsView(service, actor, client_service=ClientService(client_repo))
    qtbot.addWidget(view)
    view.refresh()
    qtbot.waitUntil(lambda: view.queue_table.rowCount() == 1, timeout=5000)
    view.queue_table.selectRow(0)
    qtbot.waitUntil(lambda: view.verify_fields_btn.isEnabled(), timeout=5000)
    view.verify_fields_btn.click()
    qtbot.waitUntil(lambda: view._verification_dialog is not None, timeout=5000)
    assert len(view._verification_views) == 1
    verification = view._verification_views[0]
    verification.table.item(0, 3).setText("INV-1")  # type: ignore[union-attr]
    assert view._verification_save_button is not None
    view._verification_save_button.click()
    qtbot.waitUntil(lambda: service.verify_ticket_fields.called, timeout=5000)
    service.verify_ticket_fields.assert_called_once()
