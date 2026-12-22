"""Tests for private source upload and atomic ticket evidence submission."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from auditro.data.dtos import (
    CheckFileResultDTO,
    DriveFileMetadataDTO,
    FindingDTO,
    OcrPageDTO,
    OcrWordDTO,
)
from auditro.data.repositories.ticket_repo import TicketRepository


class _Response:
    def __init__(self, data: object) -> None:
        self.data = data


class _StorageBucket:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.removed: list[str] = []

    def upload(self, path: str, data: bytes, _options: dict[str, str]) -> None:
        self.objects[path] = data

    def remove(self, paths: list[str]) -> None:
        self.removed.extend(paths)
        for path in paths:
            self.objects.pop(path, None)


class _Storage:
    def __init__(self) -> None:
        self.bucket = _StorageBucket()
        self.name = ""

    def from_(self, name: str) -> _StorageBucket:
        self.name = name
        return self.bucket


class _Client:
    def __init__(self) -> None:
        self.storage = _Storage()
        self.rpc_name = ""
        self.rpc_params: dict[str, Any] = {}
        self.response: object = _Response(
            {
                "id": "ticket-1",
                "ticket_no": "QG-2083-0001",
                "client_id": "client-1",
                "gate": "bill",
                "status": "NeedsVerification",
                "current_round": 1,
                "submitter_id": "staff-1",
            }
        )

    def rpc(self, name: str, params: dict[str, Any]) -> _Client:
        self.rpc_name = name
        self.rpc_params = params
        return self

    def execute(self) -> object:
        return self.response


def test_ticket_source_and_ocr_pages_are_uploaded_and_linked_atomically(tmp_path: Path) -> None:
    source_path = tmp_path / "bill.pdf"
    source_path.write_bytes(b"test source contents")
    client = _Client()
    gateway = MagicMock()
    gateway.client = client
    repo = TicketRepository(gateway)

    ticket = repo.create_ticket_with_evidence(
        client_id="client-1",
        gate="bill",
        submitted_by="staff-1",
        task_date_bs="2083-09-07",
        rule_set_version="1.0.0",
        passed=False,
        blockers=0,
        majors=1,
        minors=0,
        infos=0,
        findings=[{"rule_id": "BILL-005", "severity": "major", "message": "Review"}],
        submission_data={
            "header": {"invoice_no": "INV-1"},
            "field_meta": {
                "header.invoice_no": {
                    "raw": "INV-I",
                    "source": "tesseract5",
                    "page": 1,
                    "bbox": [1, 2, 30, 12],
                    "ocr_conf": 0.58,
                    "confidence": 0.58,
                    "status": "unverified",
                }
            },
        },
        source_path=source_path,
        page_count=1,
        ocr_pages=[
            OcrPageDTO(
                page_no=1,
                width=640,
                height=800,
                ocr_text="Invoice INV-I",
                mean_confidence=0.58,
                words=[
                    OcrWordDTO(text="INV-I", bbox=[1, 2, 30, 12], confidence=0.58, page_no=1)
                ],
                image_bytes=b"page image",
            )
        ],
    )

    assert ticket.id == "ticket-1"
    assert client.storage.name == "auditro-source-documents"
    assert client.rpc_name == "submit_check_result_with_source"
    assert len(client.storage.bucket.objects) == 2
    assert client.rpc_params["p_source_document"]["filename"] == "bill.pdf"
    assert client.rpc_params["p_source_document"]["sha256"]
    assert client.rpc_params["p_ocr_pages"][0]["width"] == 640
    assert client.rpc_params["p_ocr_pages"][0]["image_path"] in client.storage.bucket.objects
    field = client.rpc_params["p_extracted_fields"][0]
    assert field["field"] == "header.invoice_no"
    assert field["value_ocr"] == "INV-I"
    assert field["value_final"] == "INV-1"


def test_unrouted_ticket_submission_keeps_source_and_uses_routing_rpc(tmp_path: Path) -> None:
    source_path = tmp_path / "unclear.pdf"
    source_path.write_bytes(b"unclear source contents")
    client = _Client()
    client.response = _Response(
        {
            "id": "ticket-unrouted",
            "ticket_no": "QG-2083-0002",
            "client_id": "client-1",
            "gate": "bill",
            "status": "Unrouted",
            "current_round": 1,
            "submitter_id": "staff-1",
        }
    )
    gateway = MagicMock()
    gateway.client = client
    repo = TicketRepository(gateway)

    saved = repo.create_ticket_with_evidence(
        client_id="client-1",
        gate="bill",
        submitted_by="staff-1",
        task_date_bs="2083-09-07",
        rule_set_version="1.0.0",
        passed=False,
        blockers=0,
        majors=1,
        minors=0,
        infos=0,
        findings=[{"rule_id": "DOC-UNROUTED", "severity": "major", "message": "Review"}],
        submission_data={"header": {}, "lines": []},
        source_path=source_path,
        page_count=1,
        ocr_pages=[],
        unrouted=True,
    )

    assert saved.status == "Unrouted"
    assert client.rpc_name == "submit_unrouted_check_result_with_source"
    assert client.rpc_params["p_daily_task_id"] is None
    assert client.rpc_params["p_source_document"]["storage_path"] in client.storage.bucket.objects


def test_failed_ticket_rpc_removes_orphan_source_upload(tmp_path: Path) -> None:
    source_path = tmp_path / "bill.xlsx"
    source_path.write_bytes(b"source")
    client = _Client()

    class _FailedClient(_Client):
        def execute(self) -> object:
            raise RuntimeError("rpc failed")

    client = _FailedClient()
    gateway = MagicMock()
    gateway.client = client
    repo = TicketRepository(gateway)

    try:
        repo.create_ticket_with_evidence(
            client_id="client-1",
            gate="bill",
            submitted_by="staff-1",
            task_date_bs="2083-09-07",
            rule_set_version="1.0.0",
            passed=True,
            blockers=0,
            majors=0,
            minors=0,
            infos=0,
            findings=[],
            submission_data={"header": {}, "lines": [], "field_meta": {}},
            source_path=source_path,
            page_count=1,
            ocr_pages=[],
        )
    except Exception as exc:  # The public boundary converts storage/RPC failures.
        assert getattr(exc, "code", None) == "SOURCE_SUBMIT_FAILED"
    else:
        raise AssertionError("Expected the ticket RPC failure to propagate as GateError")
    assert client.storage.bucket.objects == {}
    assert len(client.storage.bucket.removed) == 1


def test_gate_task_submission_uses_task_linking_rpc_and_preserves_round_id(tmp_path: Path) -> None:
    source_path = tmp_path / "bill.xlsx"
    source_path.write_bytes(b"source")
    client = _Client()
    gateway = MagicMock()
    gateway.client = client
    repo = TicketRepository(gateway)

    repo.create_ticket_with_evidence(
        client_id="client-1",
        gate="bill",
        submitted_by="staff-1",
        task_date_bs="2083-09-07",
        rule_set_version="1.0.0",
        passed=False,
        blockers=0,
        majors=1,
        minors=0,
        infos=0,
        findings=[],
        submission_data={"header": {}, "field_meta": {}},
        source_path=source_path,
        page_count=1,
        ocr_pages=[],
        daily_task_id="task-1",
        ticket_id="ticket-previous-round",
    )

    assert client.rpc_name == "submit_task_linked_check_result"
    assert client.rpc_params["p_daily_task_id"] == "task-1"
    assert client.rpc_params["p_ticket_id"] == "ticket-previous-round"


def test_worker_intake_stages_private_source_and_ocr_evidence(tmp_path: Path) -> None:
    class _EvidenceClient(_Client):
        def __init__(self) -> None:
            super().__init__()
            self.rpc_names: list[str] = []
            self.rpc_calls: list[dict[str, Any]] = []

        def rpc(self, name: str, params: dict[str, Any]) -> _EvidenceClient:
            self.rpc_name = name
            self.rpc_params = params
            self.rpc_names.append(name)
            self.rpc_calls.append(params)
            return self

        def execute(self) -> object:
            if self.rpc_name == "stage_intake_source_evidence":
                return _Response(True)
            return _Response(
                {
                    "ticket": {
                        "id": "ticket-1",
                        "ticket_no": "QG-2083-0001",
                        "client_id": "client-1",
                        "client_code": "ABC",
                        "gate": "bill",
                        "status": "NeedsVerification",
                        "current_round": 1,
                        "submitted_by": "staff-1",
                    },
                    "round_id": "round-1",
                    "round_no": 1,
                    "needs_verification": True,
                    "reply_text": "Needs verification.",
                    "replayed": False,
                }
            )

    source_path = tmp_path / "invoice.pdf"
    source_path.write_bytes(b"worker pdf bytes")
    client = _EvidenceClient()
    gateway = MagicMock()
    gateway.client = client
    repo = TicketRepository(gateway)
    result = CheckFileResultDTO(
        file_path=str(source_path),
        file_sha256=hashlib.sha256(source_path.read_bytes()).hexdigest(),
        gate="bill",
        client_code="ABC",
        rule_set_version="1.0.0",
        passed=False,
        blockers=0,
        majors=1,
        minors=0,
        infos=0,
        findings=[FindingDTO(rule_id="BILL-006", severity="major", message="Review")],
        submission_data={
            "header": {"invoice_no": "INV-I"},
            "field_meta": {
                "header.invoice_no": {
                    "raw": "INV-I",
                    "source": "tesseract5",
                    "page": 1,
                    "bbox": [1, 2, 30, 12],
                    "ocr_conf": 0.6,
                    "confidence": 0.6,
                    "status": "unverified",
                }
            },
        },
        ocr_pages=[
            OcrPageDTO(
                page_no=1,
                width=640,
                height=800,
                ocr_text="Invoice INV-I",
                mean_confidence=0.6,
                words=[OcrWordDTO(text="INV-I", bbox=[1, 2, 30, 12], confidence=0.6)],
                image_bytes=b"ocr page bytes",
            )
        ],
    )

    saved = repo.submit_intake_check(
        request_id="request-1",
        claim_token="claim-1",
        task_date_bs="2083-09-07",
        result=result,
        needs_verification=True,
        source_path=source_path,
        client_id="client-1",
        submitted_by="staff-1",
        drive_metadata=DriveFileMetadataDTO(
            id="drive-1",
            name="invoice.pdf",
            mime_type="application/pdf",
            revision_id="revision-1",
            md5_checksum="drive-md5",
            size_bytes=source_path.stat().st_size,
        ),
    )

    assert saved.round_no == 1
    assert client.rpc_names == ["stage_intake_source_evidence", "submit_intake_check_result"]
    staged = client.rpc_calls[0]
    assert staged["p_source_document"]["drive_file_id"] == "drive-1"
    assert staged["p_source_document"]["storage_path"] in client.storage.bucket.objects
    page_path = staged["p_ocr_pages"][0]["image_path"]
    assert page_path in client.storage.bucket.objects
    assert staged["p_extracted_fields"][0]["field"] == "header.invoice_no"
