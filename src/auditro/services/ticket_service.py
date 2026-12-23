"""Business orchestration for local Gate checking, O2-O6 outputs, and ticket submission."""

from __future__ import annotations

import re
import tempfile
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.core.state_machine import TicketTransitionContext, validate_ticket_transition
from auditro.data.dtos import (
    CheckFileResultDTO,
    ClientDTO,
    ClientServiceDTO,
    DriveFileMetadataDTO,
    FindingDTO,
    IntakeTicketResultDTO,
    OcrPageDTO,
    OcrWordDTO,
    TicketDetailDTO,
    TicketSourceContentDTO,
    TicketSummaryDTO,
    UserProfileDTO,
)
from auditro.data.repositories.ticket_repo import TicketRepository
from auditro.pipeline.extract.bill_excel import parse_bill_excel
from auditro.pipeline.extract.bill_ocr import extract_bill_from_ocr
from auditro.pipeline.normalize import normalize_document
from auditro.pipeline.ocr_engine import LocalOcrEngine
from auditro.pipeline.outputs.annotate import generate_annotated_copy
from auditro.pipeline.outputs.certificate import generate_approval_certificate
from auditro.pipeline.outputs.data_workbook import generate_clean_workbook
from auditro.pipeline.outputs.findings_report import generate_findings_pdf
from auditro.pipeline.outputs.searchable_pdf import generate_searchable_pdf
from auditro.pipeline.safety import validate_file_safety
from auditro.rules.engine import RuleEngine
from auditro.rules.loader import load_ruleset
from auditro.rules.models import (
    BillHeader,
    BillSubmission,
    ClientContext,
    FieldMeta,
    Finding,
    HistoryContext,
    ServiceCatalogItem,
)
from auditro.utils.dates_bs import ad_to_bs, format_ktm, ktm_today_ad_and_bs
from auditro.utils.hashing import sha256_file


class TicketService:
    """Runs local Quality Gate checks, exports O2-O6 outputs, and persists tickets."""

    def __init__(
        self,
        repo: TicketRepository | None,
        *,
        rules_dir: Path,
        production: bool = False,
        ocr_langs: str = "eng+nep",
        tesseract_path: str | None = None,
        ocr_max_pages: int = 50,
        ocr_page_timeout_s: int = 120,
        ocr_engine: LocalOcrEngine | None = None,
    ) -> None:
        self.repo = repo
        self.rules_dir = rules_dir
        self.production = production
        self.ocr_max_pages = ocr_max_pages
        self.ocr_page_timeout_s = ocr_page_timeout_s
        self.ocr_engine = ocr_engine or LocalOcrEngine(
            tesseract_path=tesseract_path,
            langs=ocr_langs,
        )
        self.engine = RuleEngine()

    def check_local_file(
        self,
        file_path: Path,
        *,
        client: ClientDTO,
        services: list[ClientServiceDTO] | None = None,
        gate: str = "bill",
        history: HistoryContext | None = None,
        verified_fields: dict[str, str] | None = None,
    ) -> CheckFileResultDTO:
        """Validate safety, parse, and run deterministic rules on a local file."""
        validate_file_safety(file_path)
        file_hash = sha256_file(file_path)
        if gate != "bill":
            raise GateError(f"Gate #{gate} is not enabled yet (MVP supports #bill).")

        ext = file_path.suffix.casefold()
        extraction_findings: list[FindingDTO] = []
        ocr_evidence: list[OcrPageDTO] = []
        needs_verification = False
        page_count = 1
        if ext == ".xlsx":
            parse_res = parse_bill_excel(file_path)
            if parse_res.submission is None:
                dtos = [FindingDTO.model_validate(f.model_dump()) for f in parse_res.parse_findings]
                return CheckFileResultDTO(
                    file_path=str(file_path),
                    file_sha256=file_hash,
                    gate=gate,
                    client_code=client.code,
                    rule_set_version="1.0.0",
                    passed=False,
                    blockers=sum(1 for f in dtos if f.severity == "blocker"),
                    majors=sum(1 for f in dtos if f.severity == "major"),
                    minors=sum(1 for f in dtos if f.severity == "minor"),
                    infos=sum(1 for f in dtos if f.severity == "info"),
                    findings=dtos,
                    submission_data=None,
                )
            submission = parse_res.submission
        else:
            normalized_pages = normalize_document(
                file_path,
                max_pages=self.ocr_max_pages,
            )
            page_count = len(normalized_pages)
            native_text = "\n".join(page.native_text for page in normalized_pages)
            ocr_results = []
            for page in normalized_pages:
                if page.image_bytes is None or len(page.native_text.strip()) >= 24:
                    continue
                ocr_page = self.ocr_engine.recognize_page(
                    page.image_bytes,
                    page_no=page.page_no,
                    timeout_s=self.ocr_page_timeout_s,
                )
                ocr_results.append(ocr_page)
                ocr_evidence.append(
                    OcrPageDTO(
                        page_no=page.page_no,
                        width=page.width,
                        height=page.height,
                        native_text=page.native_text,
                        ocr_text=ocr_page.text,
                        mean_confidence=ocr_page.mean_confidence,
                        words=[
                            OcrWordDTO(
                                text=word.text,
                                bbox=word.bbox,
                                confidence=word.confidence,
                                page_no=word.page_no,
                            )
                            for word in ocr_page.words
                        ],
                        image_bytes=page.image_bytes,
                    )
                )
            classification_text = "\n".join(
                [native_text, *(page.text for page in ocr_results)]
            )
            if not _looks_like_bill(classification_text):
                finding = FindingDTO(
                    rule_id="DOC-UNROUTED",
                    severity="major",
                    message=(
                        "This document could not be confidently classified as a #bill submission. "
                        "Review it in Unrouted before choosing a gate and client."
                    ),
                    fix_hint=(
                        "Confirm the document type and route it to the correct client and gate."
                    ),
                    wiki_ref="ocr-pipeline#document-classification",
                )
                return CheckFileResultDTO(
                    file_path=str(file_path),
                    file_sha256=file_hash,
                    gate=gate,
                    client_code=client.code,
                    rule_set_version="1.0.0",
                    passed=False,
                    blockers=0,
                    majors=1,
                    minors=0,
                    infos=0,
                    findings=[finding],
                    unrouted=True,
                    ocr_pages=ocr_evidence,
                    page_count=page_count,
                )
            ocr_result = extract_bill_from_ocr(
                ocr_results,
                native_text=native_text,
            )
            submission = ocr_result.submission
            needs_verification = ocr_result.needs_verification
            extraction_findings = [
                FindingDTO.model_validate(finding.model_dump())
                for finding in ocr_result.extract_findings
            ]

        if verified_fields:
            submission, verified_keys = _apply_verified_fields(submission, verified_fields)
            extraction_findings = [
                finding
                for finding in extraction_findings
                if not (
                    isinstance(finding.location, dict)
                    and finding.location.get("field") in verified_keys
                )
            ]
            needs_verification = any(
                metadata.status == "unverified" for metadata in submission.field_meta.values()
            )

        ruleset = load_ruleset(self.rules_dir, gate, production=self.production)
        client_ctx = ClientContext(
            code=client.code,
            legal_name=client.legal_name,
            pan=client.pan,
            vat_registered=client.vat_registered,
            pan_required_on_invoice=client.pan_required_on_invoice,
            invoice_series=client.invoice_series,
            payment_terms_days=client.payment_terms_days,
            risk_level=client.risk_level,
            is_active=client.is_active,
            services=[
                ServiceCatalogItem(
                    service_name=s.service_name,
                    default_rate=Decimal(s.default_rate),
                    vat_applicable=s.vat_applicable,
                    tds_applicable=s.tds_applicable,
                    tds_category=s.tds_category,
                )
                for s in (services or [])
            ],
        )
        today_bs = ad_to_bs(datetime.now(UTC).date())
        run_res = self.engine.run(
            ruleset,
            submission,
            client_ctx,
            history or HistoryContext(),
            on_date_bs=today_bs,
        )
        findings = [
            *[FindingDTO.model_validate(f.model_dump()) for f in run_res.findings],
            *extraction_findings,
        ]
        return CheckFileResultDTO(
            file_path=str(file_path),
            file_sha256=file_hash,
            gate=gate,
            client_code=client.code,
            rule_set_version=run_res.rule_set_version,
            passed=run_res.passed and not needs_verification,
            blockers=sum(1 for f in findings if f.severity == "blocker"),
            majors=sum(1 for f in findings if f.severity == "major"),
            minors=sum(1 for f in findings if f.severity == "minor"),
            infos=sum(1 for f in findings if f.severity == "info"),
            findings=findings,
            submission_data=submission.model_dump(mode="json"),
            needs_verification=needs_verification,
            ocr_pages=ocr_evidence,
            page_count=page_count,
        )

    def load_history_context(self, *, client_id: str) -> HistoryContext:
        """Load approved bill history when connected; local mode has no persisted history."""
        if self.repo is None:
            return HistoryContext()
        return self.repo.load_bill_history_context(client_id=client_id)

    def export_outputs(
        self,
        result: CheckFileResultDTO,
        out_dir: Path,
        *,
        ticket_no: str = "LOCAL-PREVIEW",
        approver_name: str = "Local Check",
    ) -> dict[str, Path]:
        """Generate O2, O3, O4 (and O6 when passed) outputs to `out_dir`."""
        out_dir.mkdir(parents=True, exist_ok=True)
        now_ktm = format_ktm(datetime.now(UTC))
        findings = [Finding.model_validate(f.model_dump()) for f in result.findings]
        outputs: dict[str, Path] = {}

        outputs["O2"] = generate_findings_pdf(
            out_dir / f"{ticket_no}_O2_findings.pdf",
            ticket_no=ticket_no,
            client_code=result.client_code,
            gate=result.gate,
            passed=result.passed,
            findings=findings,
            generated_at_ktm=now_ktm,
        )
        if result.submission_data is not None:
            submission = BillSubmission.model_validate(result.submission_data)
            outputs["O3"] = generate_clean_workbook(
                out_dir / f"{ticket_no}_O3_clean_data.xlsx",
                ticket_no=ticket_no,
                client_code=result.client_code,
                submission=submission,
            )

        src = Path(result.file_path)
        if src.is_file():
            outputs["O4"] = generate_annotated_copy(
                src,
                out_dir / f"{ticket_no}_O4_annotated{src.suffix}",
                ticket_no=ticket_no,
                findings=findings,
            )

        if result.passed:
            outputs["O6"] = generate_approval_certificate(
                out_dir / f"{ticket_no}_O6_certificate.pdf",
                ticket_no=ticket_no,
                client_code=result.client_code,
                gate=result.gate,
                approver_name=approver_name,
                approved_at_ktm=now_ktm,
                file_sha256=result.file_sha256,
                rule_set_version=result.rule_set_version,
            )
        if result.ocr_pages:
            outputs["O5"] = generate_searchable_pdf(
                src,
                out_dir / f"{ticket_no}_O5_searchable.pdf",
                ocr_pages=result.ocr_pages,
            )
        return outputs

    def submit_local_check(
        self,
        actor: UserProfileDTO,
        *,
        client_id: str,
        result: CheckFileResultDTO,
        drive_metadata: DriveFileMetadataDTO | None = None,
        daily_task_id: str | None = None,
        ticket_id: str | None = None,
    ) -> TicketSummaryDTO:
        """Persist a local check, optionally linking it to its Daily Task round."""
        if self.repo is None:
            raise GateError("Supabase repository is not configured.")
        if ticket_id is not None and daily_task_id is None:
            raise GateError("A ticket round can only be submitted with its linked Daily Task.")
        return self._submit_ticket_round(
            actor,
            client_id=client_id,
            result=result,
            source_path=Path(result.file_path),
            drive_metadata=drive_metadata,
            ticket_id=ticket_id,
            daily_task_id=daily_task_id,
        )

    def _submit_ticket_round(
        self,
        actor: UserProfileDTO,
        *,
        client_id: str,
        result: CheckFileResultDTO,
        source_path: Path,
        drive_metadata: DriveFileMetadataDTO | None = None,
        ticket_id: str | None = None,
        daily_task_id: str | None = None,
    ) -> TicketSummaryDTO:
        if self.repo is None:
            raise GateError("Supabase repository is not configured.")
        _today_ad, today_bs = ktm_today_ad_and_bs()
        return self.repo.create_ticket_with_evidence(
            client_id=client_id,
            gate=result.gate,
            submitted_by=actor.id,
            task_date_bs=today_bs,
            rule_set_version=result.rule_set_version,
            passed=result.passed,
            blockers=result.blockers,
            majors=result.majors,
            minors=result.minors,
            infos=result.infos,
            findings=[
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
            submission_data=result.submission_data,
            source_path=source_path,
            page_count=result.page_count,
            ocr_pages=result.ocr_pages,
            needs_verification=result.needs_verification,
            unrouted=result.unrouted,
            drive_metadata=drive_metadata,
            ticket_id=ticket_id,
            daily_task_id=daily_task_id,
        )

    def resubmit_ticket_check(
        self,
        actor: UserProfileDTO,
        ticket_id: str,
        *,
        client_id: str,
        result: CheckFileResultDTO,
        drive_metadata: DriveFileMetadataDTO | None = None,
    ) -> TicketSummaryDTO:
        """Append a corrected source check as the next round on the same ticket."""
        if self.repo is None:
            raise GateError("Supabase repository is not configured.")
        ticket = self.repo.get_ticket_detail(ticket_id).ticket
        if not actor.is_active:
            raise AccessDeniedError("Inactive users cannot resubmit a ticket.")
        if ticket.client_id != client_id or result.gate != ticket.gate:
            raise GateError("Resubmitted file must use the ticket's client and gate.")
        if ticket.status in {"Approved", "Released", "Cancelled"}:
            raise GateError("Finalized tickets cannot receive another round.")
        if actor.id != ticket.submitted_by and actor.role not in {
            "senior", "manager", "partner", "admin"
        }:
            raise AccessDeniedError("Only the submitter or an authorized reviewer can resubmit.")
        previous = self.repo.get_ticket_detail(ticket.id, round_no=ticket.current_round)
        result = _with_round_diff(previous.findings, result)
        return self._submit_ticket_round(
            actor,
            client_id=client_id,
            result=result,
            source_path=Path(result.file_path),
            drive_metadata=drive_metadata,
            ticket_id=ticket.id,
        )

    def get_ticket_source_content(
        self, ticket_id: str, round_no: int | None = None
    ) -> TicketSourceContentDTO:
        """Load a ticket's source and OCR page images for authorized field review."""
        if self.repo is None:
            raise GateError("Supabase repository is not configured.")
        return self.repo.get_ticket_source_content(ticket_id, round_no)

    def verify_ticket_fields(
        self,
        actor: UserProfileDTO,
        ticket: TicketSummaryDTO,
        *,
        client: ClientDTO,
        services: list[ClientServiceDTO],
        corrections: dict[str, tuple[str, str]],
    ) -> TicketSummaryDTO:
        """Re-run the deterministic gate with verified fields and append a new round."""
        if not actor.is_active:
            raise AccessDeniedError("Inactive users cannot verify ticket fields.")
        if ticket.client_id != client.id:
            raise GateError("The selected client does not match this ticket.")
        if not corrections:
            raise GateError("No OCR fields were submitted for verification.")
        if actor.id != ticket.submitted_by and actor.role not in {
            "senior", "manager", "partner", "admin"
        }:
            raise AccessDeniedError("Only the submitter or a reviewer can verify these fields.")
        if ticket.status in {"Approved", "Released", "Cancelled"}:
            raise GateError("Finalized tickets cannot be verified or resubmitted.")
        if self.repo is None:
            raise GateError("Supabase repository is not configured.")

        detail = self.repo.get_ticket_detail(ticket.id, round_no=ticket.current_round)
        source = self.repo.get_ticket_source_content(ticket.id, ticket.current_round)
        suffix = Path(source.document.filename).suffix or ".pdf"
        with tempfile.TemporaryDirectory(prefix="auditro-ticket-review-") as temp_dir:
            source_path = Path(temp_dir) / f"source{suffix}"
            source_path.write_bytes(source.source_bytes)
            result = self.check_local_file(
                source_path,
                client=client,
                services=services,
                gate=ticket.gate,
                verified_fields={field: final for field, (_ocr, final) in corrections.items()},
            )
            result = _with_round_diff(detail.findings, result)
            drive_metadata = None
            if source.document.drive_file_id:
                drive_metadata = DriveFileMetadataDTO(
                    id=source.document.drive_file_id,
                    name=source.document.filename,
                    mime_type=source.document.mime,
                    revision_id=source.document.drive_revision_id,
                    md5_checksum=source.document.drive_md5,
                    size_bytes=source.document.size_bytes,
                )
            return self._submit_ticket_round(
                actor,
                client_id=client.id,
                result=result,
                source_path=source_path,
                drive_metadata=drive_metadata,
                ticket_id=ticket.id,
            )

    def submit_intake_check(
        self,
        actor: UserProfileDTO,
        *,
        request_id: str,
        claim_token: str,
        result: CheckFileResultDTO,
        needs_verification: bool,
        source_path: Path,
        client_id: str,
        drive_metadata: DriveFileMetadataDTO,
    ) -> IntakeTicketResultDTO:
        """Persist a worker result through the request-bound server-only RPC."""
        if self.repo is None:
            raise GateError("Supabase repository is not configured.")
        if not actor.is_active:
            raise AccessDeniedError("Inactive users cannot submit a Drive gate result.")
        if not request_id.strip() or not claim_token.strip():
            raise GateError(
                "A valid claimed intake request is required.", code="INTAKE_CLAIM_INVALID"
            )
        if result.gate != "bill":
            raise GateError(
                "Only the #bill Drive gate is enabled in this task.", code="GATE_UNSUPPORTED"
            )
        _today_ad, today_bs = ktm_today_ad_and_bs()
        return self.repo.submit_intake_check(
            request_id=request_id,
            claim_token=claim_token,
            task_date_bs=today_bs,
            result=result,
            needs_verification=needs_verification,
            source_path=source_path,
            client_id=client_id,
            submitted_by=actor.id,
            drive_metadata=drive_metadata,
        )

    def list_tickets(
        self,
        *,
        status: str | None = None,
        gate: str | None = None,
    ) -> list[TicketSummaryDTO]:
        """List tickets from Supabase."""
        if self.repo is None:
            return []
        return self.repo.list_tickets(status=status, gate=gate)

    def log_drive_access_event(
        self,
        *,
        file_id: str,
        action: str,
        result: str,
        client_id: str | None = None,
        ticket_id: str | None = None,
    ) -> bool:
        """Record Drive telemetry when the authenticated Supabase session is available."""
        if self.repo is None:
            return False
        try:
            self.repo.log_drive_access_event(
                file_id=file_id,
                action=action,
                result=result,
                client_id=client_id,
                ticket_id=ticket_id,
            )
        except GateError:
            return False
        return True

    def get_ticket_detail(self, ticket_id: str, round_no: int | None = None) -> TicketDetailDTO:
        """Fetch full ticket detail."""
        if self.repo is None:
            raise GateError("Supabase repository is not configured.")
        return self.repo.get_ticket_detail(ticket_id, round_no=round_no)

    def route_unrouted(
        self,
        actor: UserProfileDTO,
        ticket: TicketSummaryDTO,
        *,
        client_id: str,
        gate: str,
    ) -> TicketSummaryDTO:
        """Set the destination client and gate before moving an unrouted ticket to Parsed."""
        if self.repo is None:
            raise GateError("Supabase repository is not configured.")
        if not actor.is_active:
            raise AccessDeniedError("Inactive users cannot route tickets.")
        if gate != "bill":
            raise GateError(f"Unsupported ticket gate: {gate}.")
        ctx = TicketTransitionContext(
            actor_role=actor.role,
            actor_id=actor.id,
            submitter_id=ticket.submitted_by or "",
            has_routed_gate_and_client=bool(client_id and gate),
        )
        validate_ticket_transition(ticket.status, "Parsed", ctx)
        return self.repo.route_unrouted(ticket.id, client_id, gate)

    def transition_ticket(
        self,
        actor: UserProfileDTO,
        ticket: TicketSummaryDTO,
        to_status: str,
        *,
        comment: str | None = None,
    ) -> None:
        """Validate ticket transition locally and execute atomic RPC."""
        if self.repo is None:
            raise GateError("Supabase repository is not configured.")
        ctx = TicketTransitionContext(
            actor_role=actor.role,
            actor_id=actor.id,
            submitter_id=ticket.submitted_by or "",
            comment=comment,
        )
        validate_ticket_transition(ticket.status, to_status, ctx)
        self.repo.transition_ticket(ticket.id, to_status, comment)


def _apply_verified_fields(
    submission: BillSubmission,
    corrections: dict[str, str],
) -> tuple[BillSubmission, set[str]]:
    """Apply reviewed header values and record local verification metadata."""
    header_data: dict[str, object] = submission.header.model_dump()
    metadata_data = {
        field: metadata.model_dump() for field, metadata in submission.field_meta.items()
    }
    verified_keys: set[str] = set()
    for field_key, final_value in corrections.items():
        if not field_key.startswith("header."):
            raise GateError(f"Cannot verify unsupported extracted field: {field_key}.")
        header_field = field_key.removeprefix("header.")
        if header_field not in BillHeader.model_fields:
            raise GateError(f"Cannot verify unsupported extracted field: {field_key}.")
        clean_value = final_value.strip()
        if header_field in {"taxable_total", "vat_amount", "grand_total", "discount"}:
            clean_value = clean_value.replace(",", "")
        value: object = clean_value
        if header_field == "buyer_pan" and not clean_value:
            value = None
        header_data[header_field] = value
        existing = metadata_data.get(field_key)
        prior_raw = existing.get("raw") if isinstance(existing, dict) else None
        metadata_data[field_key] = FieldMeta(
            source="manual_verification",
            page=existing.get("page") if isinstance(existing, dict) else None,
            bbox=existing.get("bbox") if isinstance(existing, dict) else None,
            raw=prior_raw,
            ocr_conf=existing.get("ocr_conf", 0.0) if isinstance(existing, dict) else 0.0,
            confidence=1.0,
            status=("verified" if prior_raw == clean_value else "corrected"),
        ).model_dump()
        verified_keys.add(field_key)

    try:
        header = BillHeader.model_validate(header_data)
        metadata = {
            field: FieldMeta.model_validate(value)
            for field, value in metadata_data.items()
            if isinstance(value, dict)
        }
    except ValueError as exc:
        raise GateError(
            "One or more verified bill fields do not match the supported value format.",
            code="OCR_VERIFICATION_INVALID",
        ) from exc
    return submission.model_copy(update={"header": header, "field_meta": metadata}), verified_keys


def _with_round_diff(
    previous_findings: list[FindingDTO], result: CheckFileResultDTO
) -> CheckFileResultDTO:
    """Mark finding rows against the immediately previous ticket round."""
    prior_by_rule = {finding.rule_id: finding for finding in previous_findings}
    current_ids = {finding.rule_id for finding in result.findings}
    findings = [
        finding.model_copy(
            update={
                "status_vs_previous": (
                    "still_open" if finding.rule_id in prior_by_rule else "new"
                )
            }
        )
        for finding in result.findings
    ]
    findings.extend(
        prior.model_copy(update={"status_vs_previous": "resolved"})
        for rule_id, prior in prior_by_rule.items()
        if rule_id not in current_ids
    )
    return result.model_copy(update={"findings": findings})


def _looks_like_bill(text: str) -> bool:
    """Require a bill identifier label before treating a document as a #bill."""
    return bool(
        re.search(
            r"\b(?:tax\s+invoice|invoice\s*(?:no|number|#)|bill\s*(?:no|number|#))\b",
            text,
            flags=re.IGNORECASE,
        )
    )
