"""Business orchestration for local Gate checking, O2-O6 outputs, and ticket submission."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.core.state_machine import TicketTransitionContext, validate_ticket_transition
from auditro.data.dtos import (
    CheckFileResultDTO,
    ClientDTO,
    ClientServiceDTO,
    FindingDTO,
    IntakeTicketResultDTO,
    TicketDetailDTO,
    TicketSummaryDTO,
    UserProfileDTO,
)
from auditro.data.repositories.ticket_repo import TicketRepository
from auditro.pipeline.extract.bill_excel import parse_bill_excel
from auditro.pipeline.outputs.annotate import generate_annotated_copy
from auditro.pipeline.outputs.certificate import generate_approval_certificate
from auditro.pipeline.outputs.data_workbook import generate_clean_workbook
from auditro.pipeline.outputs.findings_report import generate_findings_pdf
from auditro.pipeline.safety import validate_file_safety
from auditro.rules.engine import RuleEngine
from auditro.rules.loader import load_ruleset
from auditro.rules.models import (
    BillSubmission,
    ClientContext,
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
    ) -> None:
        self.repo = repo
        self.rules_dir = rules_dir
        self.production = production
        self.engine = RuleEngine()

    def check_local_file(
        self,
        file_path: Path,
        *,
        client: ClientDTO,
        services: list[ClientServiceDTO] | None = None,
        gate: str = "bill",
        history: HistoryContext | None = None,
    ) -> CheckFileResultDTO:
        """Validate safety, parse, and run deterministic rules on a local file."""
        validate_file_safety(file_path)
        file_hash = sha256_file(file_path)
        if gate != "bill":
            raise GateError(f"Gate #{gate} is not enabled yet (MVP supports #bill).")

        ext = file_path.suffix.casefold()
        if ext != ".xlsx":
            raise GateError(
                f"Local non-OCR checker supports .xlsx templates; got {ext!r}.",
                code="OCR_REQUIRED",
            )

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
            parse_res.submission,
            client_ctx,
            history or HistoryContext(),
            on_date_bs=today_bs,
        )
        return CheckFileResultDTO(
            file_path=str(file_path),
            file_sha256=file_hash,
            gate=gate,
            client_code=client.code,
            rule_set_version=run_res.rule_set_version,
            passed=run_res.passed,
            blockers=run_res.blockers,
            majors=run_res.majors,
            minors=run_res.minors,
            infos=run_res.infos,
            findings=[FindingDTO.model_validate(f.model_dump()) for f in run_res.findings],
            submission_data=parse_res.submission.model_dump(mode="json"),
        )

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
        return outputs

    def submit_local_check(
        self,
        actor: UserProfileDTO,
        *,
        client_id: str,
        result: CheckFileResultDTO,
    ) -> TicketSummaryDTO:
        """Persist a local check result as a Supabase ticket + round 1."""
        if self.repo is None:
            raise GateError("Supabase repository is not configured.")
        _today_ad, today_bs = ktm_today_ad_and_bs()
        return self.repo.create_ticket_with_round(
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
                    "rule_id": f.rule_id,
                    "severity": f.severity,
                    "message": f.message,
                    "fix_hint": f.fix_hint,
                    "location": f.location,
                    "wiki_ref": f.wiki_ref,
                    "status_vs_previous": f.status_vs_previous,
                    "evidence_confidence": f.evidence_confidence,
                    "references": f.references,
                }
                for f in result.findings
            ],
            submission_data=result.submission_data,
        )

    def submit_intake_check(
        self,
        actor: UserProfileDTO,
        *,
        request_id: str,
        claim_token: str,
        result: CheckFileResultDTO,
        needs_verification: bool,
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
        if gate not in {"bill", "vat", "tds", "ledger", "bank", "payroll", "itr", "mail"}:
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
