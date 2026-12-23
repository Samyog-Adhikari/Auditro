"""Supabase repository for Quality Review Gate tickets, rounds, and findings."""

from __future__ import annotations

import mimetypes
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import uuid4

from auditro.core.exceptions import GateError
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import (
    CheckFileResultDTO,
    DriveFileMetadataDTO,
    ExtractedFieldDTO,
    FindingDTO,
    IntakeTicketResultDTO,
    OcrPageDTO,
    RoundDTO,
    TicketApprovalStepDTO,
    TicketDetailDTO,
    TicketSourceContentDTO,
    TicketSourceDocumentDTO,
    TicketSummaryDTO,
)
from auditro.rules.models import HistoryContext, HistoryInvoiceRecord

SOURCE_BUCKET = "auditro-source-documents"
SOURCE_MAX_BYTES = 50 * 1024 * 1024


class TicketRepository:
    """Reads and mutates tickets via Supabase tables and atomic RPCs."""

    def __init__(self, gateway: SupabaseGateway) -> None:
        self.gateway = gateway

    def list_tickets(
        self,
        *,
        status: str | None = None,
        gate: str | None = None,
    ) -> list[TicketSummaryDTO]:
        """List tickets scoped by RLS."""
        query: Any = (
            self.gateway.client.table("tickets")
            .select("*, clients(code), profiles!tickets_submitter_id_fkey(full_name)")
            .order("created_at", desc=True)
        )
        if status:
            query = query.eq("status", status)
        if gate:
            query = query.eq("gate", gate)
        res = query.execute()
        rows: list[dict[str, Any]] = getattr(res, "data", None) or []
        return [self._parse_ticket(r) for r in rows]

    def load_bill_history_context(self, *, client_id: str) -> HistoryContext:
        """Load approved, current bill history through the client-scoped RPC."""
        try:
            response = self.gateway.client.rpc(
                "get_bill_history_context", {"p_client_id": client_id}
            ).execute()
        except Exception as exc:
            raise GateError(
                "Approved bill history could not be loaded.", code="BILL_HISTORY_FAILED"
            ) from exc
        payload: Any = getattr(response, "data", None)
        if isinstance(payload, list):
            payload = payload[0] if payload else {}
        if not isinstance(payload, dict):
            payload = {}

        invoices: list[HistoryInvoiceRecord] = []
        used_invoice_numbers: list[str] = []
        for row in payload.get("invoices", []):
            if not isinstance(row, dict):
                continue
            invoice_no = str(row.get("invoice_no") or "").strip()
            if not invoice_no:
                continue
            grand_total = _decimal_or_none(row.get("grand_total"))
            if grand_total is None:
                continue
            used_invoice_numbers.append(invoice_no)
            invoices.append(
                HistoryInvoiceRecord(
                    ticket_no=str(row.get("ticket_no") or "History"),
                    invoice_no=invoice_no,
                    date_bs=str(row.get("date_bs") or ""),
                    date_ad=str(row.get("date_ad") or ""),
                    buyer_name=str(row.get("buyer_name") or ""),
                    buyer_pan=str(row["buyer_pan"]) if row.get("buyer_pan") else None,
                    grand_total=grand_total,
                )
            )
        invoices.sort(key=lambda invoice: (invoice.date_ad, invoice.ticket_no, invoice.invoice_no))

        item_rates: dict[str, list[Decimal]] = {}
        for row in payload.get("item_rates", []):
            if not isinstance(row, dict):
                continue
            key = " ".join(str(row.get("key") or "").casefold().split())
            amount = row.get("amount")
            if not key or amount is None:
                continue
            parsed_amount = _decimal_or_none(amount)
            if parsed_amount is None:
                continue
            item_rates.setdefault(key, []).append(parsed_amount)
        raw_waivers = payload.get("active_waivers", {})
        waivers = (
            {str(rule_id): str(reason) for rule_id, reason in raw_waivers.items()}
            if isinstance(raw_waivers, dict)
            else {}
        )
        raw_counterparties = payload.get("known_counterparties", {})
        counterparties = (
            {str(name): str(pan) for name, pan in raw_counterparties.items() if name and pan}
            if isinstance(raw_counterparties, dict)
            else {}
        )
        return HistoryContext(
            used_invoice_numbers=sorted(set(used_invoice_numbers)),
            last_invoice_no=(invoices[-1].invoice_no if invoices else None),
            invoices=invoices,
            item_rate_history=item_rates,
            known_counterparties=counterparties,
            active_waivers=waivers,
        )
    def get_ticket_detail(self, ticket_id: str, round_no: int | None = None) -> TicketDetailDTO:
        """Fetch ticket summary, rounds, findings, outputs, and approvals."""
        t_res = (
            self.gateway.client.table("tickets")
            .select("*, clients(code), profiles!tickets_submitter_id_fkey(full_name)")
            .eq("id", ticket_id)
            .single()
            .execute()
        )
        t_row: dict[str, Any] = getattr(t_res, "data", None) or {}
        if not t_row:
            raise GateError("Ticket not found.")
        ticket = self._parse_ticket(t_row)

        r_res = (
            self.gateway.client.table("rounds")
            .select("*")
            .eq("ticket_id", ticket_id)
            .order("round_no")
            .execute()
        )
        r_rows: list[dict[str, Any]] = getattr(r_res, "data", None) or []
        rounds = [
            RoundDTO.model_validate({**row, "passed": row.get("result") == "passed"})
            for row in r_rows
        ]

        target_round = round_no or ticket.current_round
        selected_round = next((item for item in rounds if item.round_no == target_round), None)
        findings: list[FindingDTO] = []
        approval_steps: list[TicketApprovalStepDTO] = []
        source_document: TicketSourceDocumentDTO | None = None
        extracted_fields: list[ExtractedFieldDTO] = []
        submission_data: dict[str, object] | None = None
        if selected_round is not None:
            approval_res = (
                self.gateway.client.table("ticket_approval_steps")
                .select("*, profiles!ticket_approval_steps_approved_by_fkey(full_name)")
                .eq("ticket_id", ticket_id)
                .eq("round_no", selected_round.round_no)
                .order("step_no")
                .execute()
            )
            approval_rows: list[dict[str, Any]] = getattr(approval_res, "data", None) or []
            for row in approval_rows:
                profile = row.get("profiles")
                profile_row = profile if isinstance(profile, dict) else {}
                approved_by = row.get("approved_by")
                approval_steps.append(
                    TicketApprovalStepDTO(
                        step_no=int(row.get("step_no") or 0),
                        required_role=str(row.get("required_role") or ""),
                        status=str(row.get("status") or "pending"),
                        approved_by=str(approved_by) if approved_by else None,
                        approved_by_name=str(profile_row.get("full_name") or ""),
                        approved_at=row.get("approved_at"),
                        comment=row.get("comment"),
                    )
                )
            f_res = (
                self.gateway.client.table("findings")
                .select("*")
                .eq("round_id", selected_round.id)
                .execute()
            )
            f_rows: list[dict[str, Any]] = getattr(f_res, "data", None) or []
            findings = [FindingDTO.model_validate(f) for f in f_rows]

            document_res = (
                self.gateway.client.table("documents")
                .select("*")
                .eq("round_id", selected_round.id)
                .order("created_at", desc=True)
                .limit(1)
                .execute()
            )
            document_rows: list[dict[str, Any]] = getattr(document_res, "data", None) or []
            if document_rows:
                document_row = document_rows[0]
                source_document = _parse_source_document(document_row)
                fields_res = (
                    self.gateway.client.table("extracted_fields")
                    .select("*")
                    .eq("round_id", selected_round.id)
                    .order("created_at")
                    .execute()
                )
                field_rows: list[dict[str, Any]] = getattr(fields_res, "data", None) or []
                extracted_fields = [
                    ExtractedFieldDTO.model_validate(
                        {
                            **row,
                            "value_ocr": str(row.get("value_ocr") or ""),
                            "value_final": str(row.get("value_final") or ""),
                            "page_no": int(row.get("page_no") or 1),
                            "confidence": float(row.get("confidence") or 0),
                            "bbox": row.get("bbox") if isinstance(row.get("bbox"), list) else None,
                        }
                    )
                    for row in field_rows
                ]

            submission_res = (
                self.gateway.client.table("submissions")
                .select("data")
                .eq("round_id", selected_round.id)
                .limit(1)
                .execute()
            )
            submission_rows: list[dict[str, Any]] = getattr(submission_res, "data", None) or []
            if submission_rows and isinstance(submission_rows[0].get("data"), dict):
                submission_data = submission_rows[0]["data"]

        ocr_edits: list[dict[str, object]] = [
            {
                "field": field.field,
                "ocr_val": field.value_ocr,
                "final_val": field.value_final,
                "edited_by": field.verified_by or "",
            }
            for field in extracted_fields
            if field.status in {"verified", "corrected"}
        ]
        return TicketDetailDTO(
            ticket=ticket,
            rounds=rounds,
            findings=findings,
            approvals=approval_steps,
            ocr_edits=ocr_edits,
            source_document=source_document,
            extracted_fields=extracted_fields,
            submission_data=submission_data,
        )

    def get_ticket_source_content(
        self, ticket_id: str, round_no: int | None = None
    ) -> TicketSourceContentDTO:
        """Download an RLS-visible private source file and its OCR page images."""
        detail = self.get_ticket_detail(ticket_id, round_no=round_no)
        document = detail.source_document
        if document is None:
            raise GateError("This ticket round has no saved source document.")
        storage: Any = self.gateway.client.storage.from_(SOURCE_BUCKET)
        try:
            source_bytes = storage.download(document.storage_path)
            page_res = (
                self.gateway.client.table("ocr_pages")
                .select("page_no,width,height,mean_conf,text,words,image_path")
                .eq("document_id", document.id)
                .order("page_no")
                .execute()
            )
            page_rows: list[dict[str, Any]] = getattr(page_res, "data", None) or []
            ocr_pages: list[OcrPageDTO] = []
            for row in page_rows:
                image_path = row.get("image_path")
                image_bytes = storage.download(str(image_path)) if image_path else None
                words = row.get("words")
                ocr_pages.append(
                    OcrPageDTO(
                        page_no=int(row.get("page_no") or 1),
                        width=int(row.get("width") or 0),
                        height=int(row.get("height") or 0),
                        ocr_text=str(row.get("text") or ""),
                        mean_confidence=float(row.get("mean_conf") or 0),
                        words=words if isinstance(words, list) else [],
                        image_bytes=image_bytes if isinstance(image_bytes, bytes) else None,
                    )
                )
        except Exception as exc:
            raise GateError(
                "The saved source could not be opened. Check your client access and storage setup.",
                code="SOURCE_DOWNLOAD_FAILED",
            ) from exc
        if not isinstance(source_bytes, bytes):
            raise GateError(
                "The saved source file could not be read.", code="SOURCE_DOWNLOAD_FAILED"
            )
        return TicketSourceContentDTO(
            document=document,
            source_bytes=source_bytes,
            ocr_pages=ocr_pages,
        )

    def create_ticket_with_round(
        self,
        *,
        client_id: str,
        gate: str,
        submitted_by: str,
        task_date_bs: str,
        rule_set_version: str,
        passed: bool,
        blockers: int,
        majors: int,
        minors: int,
        infos: int,
        findings: list[dict[str, Any]],
        submission_data: dict[str, object] | None,
    ) -> TicketSummaryDTO:
        """Atomically create the ticket, round, submission, findings, and audit event."""
        res = self.gateway.client.rpc(
            "submit_check_result",
            {
                "p_client_id": client_id,
                "p_submitted_by": submitted_by,
                "p_gate": gate,
                "p_date_bs": task_date_bs,
                "p_rule_set_version": rule_set_version,
                "p_passed": passed,
                "p_blockers": blockers,
                "p_majors": majors,
                "p_minors": minors,
                "p_infos": infos,
                "p_findings": findings,
                "p_submission_data": submission_data,
            },
        ).execute()
        data: Any = getattr(res, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected submit_check_result response.")
        return self._parse_ticket(row)

    def create_ticket_with_evidence(
        self,
        *,
        client_id: str,
        gate: str,
        submitted_by: str,
        task_date_bs: str,
        rule_set_version: str,
        passed: bool,
        blockers: int,
        majors: int,
        minors: int,
        infos: int,
        findings: list[dict[str, Any]],
        submission_data: dict[str, object] | None,
        source_path: Path,
        page_count: int,
        ocr_pages: list[OcrPageDTO],
        needs_verification: bool = False,
        unrouted: bool = False,
        drive_metadata: DriveFileMetadataDTO | None = None,
        ticket_id: str | None = None,
        daily_task_id: str | None = None,
    ) -> TicketSummaryDTO:
        """Upload private source evidence then atomically link it to a new ticket."""
        try:
            source_stat = source_path.stat()
            if source_stat.st_size <= 0 or source_stat.st_size > SOURCE_MAX_BYTES:
                raise GateError("Source files must be between 1 byte and 50 MB.")
            source_bytes = source_path.read_bytes()
        except OSError as exc:
            raise GateError("The checked source file is no longer available.") from exc

        suffix = source_path.suffix.casefold()
        mime = mimetypes.guess_type(source_path.name)[0] or "application/octet-stream"
        storage: Any = self.gateway.client.storage.from_(SOURCE_BUCKET)
        base_path = f"{client_id}/{submitted_by}/{uuid4().hex}{suffix}"
        uploaded_paths: list[str] = []
        try:
            storage.upload(
                base_path,
                source_bytes,
                {"content-type": mime, "upsert": "false"},
            )
            uploaded_paths.append(base_path)
            page_payload: list[dict[str, object]] = []
            for page in ocr_pages:
                image_path: str | None = None
                if page.image_bytes:
                    image_path = f"{client_id}/{submitted_by}/{uuid4().hex}.page{page.page_no}.bin"
                    storage.upload(
                        image_path,
                        page.image_bytes,
                        {"content-type": "application/octet-stream", "upsert": "false"},
                    )
                    uploaded_paths.append(image_path)
                page_payload.append(
                    {
                        "page_no": page.page_no,
                        "width": page.width,
                        "height": page.height,
                        "mean_conf": page.mean_confidence,
                        "text": page.ocr_text or page.native_text,
                        "words": [word.model_dump(mode="json") for word in page.words],
                        "image_path": image_path,
                    }
                )

            rpc_params: dict[str, object] = {
                    "p_client_id": client_id,
                    "p_submitted_by": submitted_by,
                    "p_gate": gate,
                    "p_date_bs": task_date_bs,
                    "p_rule_set_version": rule_set_version,
                    "p_passed": passed,
                    "p_needs_verification": needs_verification,
                    "p_blockers": blockers,
                    "p_majors": majors,
                    "p_minors": minors,
                    "p_infos": infos,
                    "p_findings": findings,
                    "p_submission_data": submission_data,
                    "p_source_document": {
                        "storage_path": base_path,
                        "filename": drive_metadata.name if drive_metadata else source_path.name,
                        "mime": mime,
                        "size_bytes": len(source_bytes),
                        "sha256": _sha256(source_bytes),
                        "pages": max(1, page_count),
                        "capture_type": _capture_type(suffix),
                        "drive_file_id": drive_metadata.id if drive_metadata else None,
                        "drive_revision_id": drive_metadata.revision_id if drive_metadata else None,
                        "drive_md5": drive_metadata.md5_checksum if drive_metadata else None,
                    },
                    "p_ocr_pages": page_payload,
                    "p_extracted_fields": _field_payload(submission_data),
                }
            rpc_params["p_ticket_id"] = ticket_id
            rpc_name = (
                "submit_unrouted_check_result_with_source"
                if unrouted
                else "submit_task_linked_check_result"
                if daily_task_id is not None
                else "submit_check_result_with_source"
            )
            if unrouted or daily_task_id is not None:
                rpc_params["p_daily_task_id"] = daily_task_id
            response = self.gateway.client.rpc(rpc_name, rpc_params).execute()
        except GateError:
            _remove_uploaded(storage, uploaded_paths)
            raise
        except Exception as exc:
            _remove_uploaded(storage, uploaded_paths)
            raise GateError(
                "Could not store the source document with this ticket.",
                code="SOURCE_SUBMIT_FAILED",
            ) from exc
        data: Any = getattr(response, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            _remove_uploaded(storage, uploaded_paths)
            raise GateError("Unexpected source ticket submission response.")
        return self._parse_ticket(row)

    def submit_intake_check(
        self,
        *,
        request_id: str,
        claim_token: str,
        task_date_bs: str,
        result: CheckFileResultDTO,
        needs_verification: bool,
        source_path: Path,
        client_id: str,
        submitted_by: str,
        drive_metadata: DriveFileMetadataDTO,
    ) -> IntakeTicketResultDTO:
        """Upload worker evidence and persist it in the request-bound ticket transaction."""
        try:
            source_stat = source_path.stat()
            if source_stat.st_size <= 0 or source_stat.st_size > SOURCE_MAX_BYTES:
                raise GateError("Source files must be between 1 byte and 50 MB.")
            source_bytes = source_path.read_bytes()
        except OSError as exc:
            raise GateError("The checked Drive source is no longer available.") from exc
        source_sha256 = _sha256(source_bytes)
        if result.file_sha256 != source_sha256:
            raise GateError("The downloaded Drive source changed after it was checked.")

        suffix = source_path.suffix.casefold()
        mime = mimetypes.guess_type(source_path.name)[0] or "application/octet-stream"
        storage: Any = self.gateway.client.storage.from_(SOURCE_BUCKET)
        source_object = f"{client_id}/{submitted_by}/{uuid4().hex}{suffix}"
        uploaded_paths = [source_object]
        page_payload: list[dict[str, object]] = []
        try:
            storage.upload(
                source_object,
                source_bytes,
                {"content-type": mime, "upsert": "false"},
            )
            for page in result.ocr_pages:
                image_path: str | None = None
                if page.image_bytes:
                    image_path = (
                        f"{client_id}/{submitted_by}/{uuid4().hex}.page{page.page_no}.bin"
                    )
                    storage.upload(
                        image_path,
                        page.image_bytes,
                        {"content-type": "application/octet-stream", "upsert": "false"},
                    )
                    uploaded_paths.append(image_path)
                page_payload.append(
                    {
                        "page_no": page.page_no,
                        "width": page.width,
                        "height": page.height,
                        "mean_conf": page.mean_confidence,
                        "text": page.ocr_text or page.native_text,
                        "words": [word.model_dump(mode="json") for word in page.words],
                        "image_path": image_path,
                    }
                )
            source_document = {
                "storage_path": source_object,
                "filename": drive_metadata.name,
                "mime": mime,
                "size_bytes": len(source_bytes),
                "sha256": source_sha256,
                "pages": max(1, result.page_count),
                "capture_type": _capture_type(suffix),
                "drive_file_id": drive_metadata.id,
                "drive_revision_id": drive_metadata.revision_id,
                "drive_md5": drive_metadata.md5_checksum,
            }
            self.gateway.client.rpc(
                "stage_intake_source_evidence",
                {
                    "p_request_id": request_id,
                    "p_claim_token": claim_token,
                    "p_source_document": source_document,
                    "p_ocr_pages": page_payload,
                    "p_extracted_fields": _field_payload(result.submission_data),
                },
            ).execute()
            response = self.gateway.client.rpc(
                "submit_intake_check_result",
                {
                    "p_request_id": request_id,
                    "p_claim_token": claim_token,
                    "p_date_bs": task_date_bs,
                    "p_rule_set_version": result.rule_set_version,
                    "p_passed": result.passed,
                    "p_needs_verification": needs_verification,
                    "p_blockers": result.blockers,
                    "p_majors": result.majors,
                    "p_minors": result.minors,
                    "p_infos": result.infos,
                    "p_findings": [
                        {
                            "rule_id": finding.rule_id,
                            "severity": finding.severity,
                            "message": finding.message,
                            "fix_hint": finding.fix_hint,
                            "location": finding.location,
                            "wiki_ref": finding.wiki_ref,
                            "status_vs_previous": finding.status_vs_previous,
                            "evidence_confidence": finding.evidence_confidence,
                            "references": finding.references,
                        }
                        for finding in result.findings
                    ],
                    "p_submission_data": result.submission_data,
                    "p_source_sha256": result.file_sha256,
                },
            ).execute()
        except Exception as exc:
            if not _source_object_is_linked(self.gateway.client, source_object):
                _remove_uploaded(storage, uploaded_paths)
            raise GateError(
                "Could not save the Drive gate check result.", code="INTAKE_SUBMIT_FAILED"
            ) from exc

        data: Any = getattr(response, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected submit_intake_check_result response.")
        ticket_row = row.get("ticket")
        if not isinstance(ticket_row, dict):
            if not _source_object_is_linked(self.gateway.client, source_object):
                _remove_uploaded(storage, uploaded_paths)
            raise GateError("Drive gate result did not include a ticket.")
        saved = IntakeTicketResultDTO(
            ticket=self._parse_ticket(ticket_row),
            round_id=str(row.get("round_id") or ""),
            round_no=int(row.get("round_no") or 0),
            needs_verification=bool(row.get("needs_verification", False)),
            reply_text=str(row.get("reply_text") or ""),
            replayed=bool(row.get("replayed", False)),
        )
        if saved.replayed:
            _remove_uploaded(storage, uploaded_paths)
        return saved

    def route_unrouted(self, ticket_id: str, client_id: str, gate: str) -> TicketSummaryDTO:
        """Route an Unrouted ticket through the access-checked Supabase RPC."""
        res = self.gateway.client.rpc(
            "route_unrouted_ticket",
            {"p_ticket_id": ticket_id, "p_client_id": client_id, "p_gate": gate},
        ).execute()
        data: Any = getattr(res, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Unexpected route_unrouted_ticket response.")
        return self._parse_ticket(row)

    def log_drive_access_event(
        self,
        *,
        file_id: str,
        action: str,
        result: str,
        client_id: str | None = None,
        ticket_id: str | None = None,
    ) -> None:
        """Append a safe Drive access event through the authenticated audit RPC."""
        try:
            self.gateway.client.rpc(
                "log_drive_access_event",
                {
                    "p_file_id": file_id,
                    "p_action": action,
                    "p_result": result,
                    "p_client_id": client_id,
                    "p_ticket_id": ticket_id,
                },
            ).execute()
        except Exception as exc:
            raise GateError(
                "The Drive access event could not be recorded.", code="DRIVE_AUDIT_FAILED"
            ) from exc

    def transition_ticket(self, ticket_id: str, to_status: str, comment: str | None = None) -> None:
        """Execute atomic transition_ticket RPC."""
        self.gateway.client.rpc(
            "transition_ticket",
            {"p_ticket_id": ticket_id, "p_to_status": to_status, "p_reason": comment or ""},
        ).execute()

    @staticmethod
    def _parse_ticket(row: dict[str, Any]) -> TicketSummaryDTO:
        client_rel = row.get("clients")
        prof_rel = row.get("profiles")
        return TicketSummaryDTO(
            id=str(row["id"]),
            ticket_no=str(row["ticket_no"]),
            client_id=row.get("client_id"),
            client_code=(
                client_rel.get("code") if isinstance(client_rel, dict) else row.get("client_code")
            ),
            gate=str(row.get("gate") or "bill"),
            status=row.get("status", "Submitted"),
            current_round=int(row.get("current_round") or 1),
            submitted_by=row.get("submitter_id", row.get("submitted_by")),
            submitted_by_name=(
                str(prof_rel.get("full_name") or "") if isinstance(prof_rel, dict) else ""
            ),
            created_at=row.get("created_at"),
            updated_at=row.get("updated_at"),
        )


def _parse_source_document(row: dict[str, Any]) -> TicketSourceDocumentDTO:
    return TicketSourceDocumentDTO(
        id=str(row["id"]),
        round_id=str(row["round_id"]),
        filename=str(row.get("filename") or "source document"),
        mime=str(row.get("mime") or "application/octet-stream"),
        size_bytes=int(row.get("size_bytes") or 0),
        sha256=str(row.get("sha256") or ""),
        pages=int(row.get("pages") or 1),
        capture_type=str(row.get("capture_type") or "other"),
        storage_path=str(row.get("storage_path") or ""),
        drive_file_id=row.get("drive_file_id"),
        drive_revision_id=row.get("drive_revision_id"),
        drive_md5=row.get("drive_md5"),
    )


def _field_payload(submission_data: dict[str, object] | None) -> list[dict[str, object]]:
    if submission_data is None:
        return []
    metadata = submission_data.get("field_meta")
    if not isinstance(metadata, dict):
        return []
    fields: list[dict[str, object]] = []
    for field_name, raw_meta in metadata.items():
        if not isinstance(field_name, str) or not isinstance(raw_meta, dict):
            continue
        value = _nested_value(submission_data, field_name)
        page = raw_meta.get("page")
        bbox = raw_meta.get("bbox")
        raw_value = raw_meta.get("raw")
        fields.append(
            {
                "field": field_name,
                "value_raw": _string_value(raw_value),
                "value_ocr": _string_value(raw_value),
                "value_final": _string_value(value),
                "page_no": page if isinstance(page, int) and page > 0 else 1,
                "bbox": bbox if isinstance(bbox, list) else None,
                "method": str(raw_meta.get("source") or "template"),
                "ocr_conf": float(raw_meta.get("ocr_conf") or 0),
                "confidence": float(raw_meta.get("confidence") or 0),
                "status": str(raw_meta.get("status") or "unverified"),
            }
        )
    return fields


def _nested_value(data: dict[str, object], path: str) -> object:
    value: object = data
    for segment in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(segment)
    return value


def _string_value(value: object) -> str:
    if value is None:
        return ""
    return str(value)


def _sha256(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def _capture_type(suffix: str) -> str:
    return {
        ".pdf": "native_pdf",
        ".xlsx": "excel",
        ".docx": "docx",
        ".png": "scan",
        ".jpg": "photo",
        ".jpeg": "photo",
        ".tif": "scan",
        ".tiff": "scan",
        ".bmp": "photo",
        ".webp": "photo",
    }.get(suffix, "other")


def _remove_uploaded(storage: Any, paths: list[str]) -> None:
    if not paths:
        return
    try:
        storage.remove(paths)
    except Exception:
        return


def _source_object_is_linked(client: Any, storage_path: str) -> bool:
    """Keep evidence after an ambiguous network error if its DB row committed."""
    try:
        response = (
            client.table("documents")
            .select("id")
            .eq("storage_path", storage_path)
            .limit(1)
            .execute()
        )
        rows: Any = getattr(response, "data", None)
        return isinstance(rows, list) and bool(rows)
    except Exception:
        # Keeping a private object is safer than deleting a file a committed row may use.
        return True


def _decimal_or_none(value: object) -> Decimal | None:
    """Parse a finite monetary fact without letting malformed database values abort a check."""
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None
