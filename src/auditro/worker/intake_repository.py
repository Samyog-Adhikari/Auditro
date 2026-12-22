"""Service-role repository used only by the headless automation-PC Gate Worker."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from supabase import Client

from auditro.core.exceptions import GateError
from auditro.data.dtos import (
    ClaimedIntakeRequestDTO,
    ClientDTO,
    ClientServiceDTO,
    EmailIntakeAuthorizationDTO,
    IntakeRequestDTO,
    UserProfileDTO,
)
from auditro.rules.models import HistoryContext, HistoryInvoiceRecord


class WorkerIntakeRepository:
    """Claims Drive requests and loads only the staff/client context needed for a check."""

    def __init__(self, client: Client) -> None:
        self.client = client

    def claim_next(
        self,
        *,
        worker_id: str,
        lease_seconds: int,
        request_id: str | None = None,
    ) -> ClaimedIntakeRequestDTO | None:
        """Claim one ready request with a bounded database lease."""
        try:
            response = self.client.rpc(
                "claim_intake_request",
                {
                    "p_worker_id": worker_id,
                    "p_lease_seconds": lease_seconds,
                    "p_request_id": request_id,
                },
            ).execute()
        except Exception as exc:
            raise GateError(
                "The worker could not claim an intake request.", code="INTAKE_CLAIM_FAILED"
            ) from exc

        data: Any = getattr(response, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            return None
        return ClaimedIntakeRequestDTO.model_validate(row)

    def authorize_claim(self, request: ClaimedIntakeRequestDTO) -> EmailIntakeAuthorizationDTO:
        """Recheck active staff, client membership, code and claim before Drive access."""
        function = (
            "authorize_email_intake" if request.channel == "email" else "authorize_app_intake"
        )
        try:
            response = self.client.rpc(
                function,
                {"p_request_id": request.id, "p_claim_token": request.claim_token},
            ).execute()
        except Exception as exc:
            raise GateError(
                "The worker could not authorize this request.", code="INTAKE_AUTH_FAILED"
            ) from exc
        return EmailIntakeAuthorizationDTO.model_validate(self._single_row(response, function))

    def get_actor(self, actor_id: str) -> UserProfileDTO:
        """Load the active staff profile after the authorization RPC has passed."""
        try:
            response = (
                self.client.table("profiles")
                .select("id,email,full_name,role,can_approve_rules,is_active")
                .eq("id", actor_id)
                .eq("is_active", True)
                .single()
                .execute()
            )
        except Exception as exc:
            raise GateError(
                "The authorized staff profile is unavailable.", code="ACTOR_NOT_AVAILABLE"
            ) from exc
        row = getattr(response, "data", None)
        if not isinstance(row, dict):
            raise GateError(
                "The authorized staff profile is unavailable.", code="ACTOR_NOT_AVAILABLE"
            )
        return UserProfileDTO.model_validate(row)

    def get_client(self, client_id: str) -> ClientDTO:
        """Load the active client snapshot used by the existing deterministic gate."""
        try:
            response = (
                self.client.table("clients")
                .select("*")
                .eq("id", client_id)
                .eq("is_active", True)
                .single()
                .execute()
            )
        except Exception as exc:
            raise GateError(
                "The authorized client is unavailable.", code="CLIENT_NOT_AVAILABLE"
            ) from exc
        row = getattr(response, "data", None)
        if not isinstance(row, dict):
            raise GateError("The authorized client is unavailable.", code="CLIENT_NOT_AVAILABLE")
        return ClientDTO.model_validate(row)

    def list_client_services(self, client_id: str) -> list[ClientServiceDTO]:
        """Load active client service catalogue items without converting rates through float."""
        try:
            response = (
                self.client.table("client_services")
                .select("*")
                .eq("client_id", client_id)
                .eq("is_active", True)
                .order("service_name")
                .execute()
            )
        except Exception as exc:
            raise GateError(
                "Client service context could not be loaded.", code="CLIENT_SERVICES_FAILED"
            ) from exc
        rows = getattr(response, "data", None) or []
        services: list[ClientServiceDTO] = []
        for raw_row in rows:
            if not isinstance(raw_row, dict):
                continue
            row = dict(raw_row)
            row["default_rate"] = f"{Decimal(str(row.get('default_rate') or '0.00')):.2f}"
            services.append(ClientServiceDTO.model_validate(row))
        return services

    def load_history_context(
        self,
        *,
        client_id: str,
        drive_file_id: str,
    ) -> HistoryContext:
        """Load only approved, current client facts and prior findings for a Drive source."""
        facts = self._list_rows(
            "history_facts",
            "fact_type,key,period_bs,date_bs,date_ad,amount,payload,trust,superseded_by",
            {"client_id": client_id, "gate": "bill", "trust": "high"},
            null_fields=("superseded_by",),
        )
        invoice_records: list[HistoryInvoiceRecord] = []
        used_invoice_numbers: list[str] = []
        item_rates: dict[str, list[Decimal]] = {}
        for row in facts:
            payload_value = row.get("payload")
            payload: dict[str, Any] = payload_value if isinstance(payload_value, dict) else {}
            fact_type = str(row.get("fact_type") or "").casefold()
            if fact_type in {"invoice", "bill_invoice", "invoice_register"}:
                invoice_no = str(payload.get("invoice_no") or row.get("key") or "")
                if invoice_no:
                    used_invoice_numbers.append(invoice_no)
                grand_total = payload.get("grand_total", row.get("amount"))
                if invoice_no and grand_total is not None:
                    invoice_records.append(
                        HistoryInvoiceRecord(
                            ticket_no=str(payload.get("ticket_no") or "History"),
                            invoice_no=invoice_no,
                            date_bs=str(payload.get("date_bs") or row.get("date_bs") or ""),
                            date_ad=str(payload.get("date_ad") or row.get("date_ad") or ""),
                            buyer_name=str(payload.get("buyer_name") or ""),
                            buyer_pan=(
                                str(payload["buyer_pan"]) if payload.get("buyer_pan") else None
                            ),
                            grand_total=Decimal(str(grand_total)),
                            description_hash=str(payload.get("description_hash") or ""),
                            drive_url=(
                                str(payload["drive_url"]) if payload.get("drive_url") else None
                            ),
                        )
                    )
            elif fact_type in {"item_rate", "bill_item_rate", "invoice_item_rate"}:
                key = " ".join(str(row.get("key") or "").casefold().split())
                amount = row.get("amount")
                if key and amount is not None:
                    item_rates.setdefault(key, []).append(Decimal(str(amount)))

        invoice_records.sort(key=lambda item: (item.date_ad, item.ticket_no, item.invoice_no))
        counterparties = self._list_rows(
            "counterparties",
            "normalized_name,pan",
            {"client_id": client_id, "verified": True},
        )
        known_counterparties = {
            str(row["normalized_name"]): str(row["pan"])
            for row in counterparties
            if row.get("normalized_name") and row.get("pan")
        }
        exceptions = self._list_rows(
            "exceptions",
            "rule_id,reason,expires_at",
            {"client_id": client_id, "gate": "bill", "status": "active"},
        )
        now = datetime.now(UTC)
        active_waivers: dict[str, str] = {}
        for row in exceptions:
            expiry = row.get("expires_at")
            if expiry:
                parsed_expiry = datetime.fromisoformat(str(expiry).replace("Z", "+00:00"))
                if parsed_expiry <= now:
                    continue
            if row.get("rule_id"):
                active_waivers[str(row["rule_id"])] = str(row.get("reason") or "")

        previous_round_rule_ids = self._previous_round_rules(
            client_id=client_id,
            drive_file_id=drive_file_id,
        )
        return HistoryContext(
            used_invoice_numbers=sorted(set(used_invoice_numbers)),
            last_invoice_no=(invoice_records[-1].invoice_no if invoice_records else None),
            invoices=invoice_records,
            item_rate_history=item_rates,
            known_counterparties=known_counterparties,
            previous_round_rule_ids=previous_round_rule_ids,
            active_waivers=active_waivers,
        )

    def pin_file_metadata(
        self,
        *,
        request_id: str,
        claim_token: str,
        metadata: dict[str, object],
    ) -> IntakeRequestDTO:
        """Store Drive revision metadata while this worker holds the active lease."""
        try:
            response = self.client.rpc(
                "pin_intake_file_metadata",
                {
                    "p_request_id": request_id,
                    "p_claim_token": claim_token,
                    "p_file_metadata": metadata,
                },
            ).execute()
        except Exception as exc:
            raise GateError(
                "Drive revision metadata could not be pinned.",
                code="INTAKE_METADATA_PIN_FAILED",
            ) from exc
        return IntakeRequestDTO.model_validate(
            self._single_row(response, "pin_intake_file_metadata")
        )

    def complete_failure(
        self,
        request: ClaimedIntakeRequestDTO,
        *,
        safe_error_code: str,
        reply_text: str,
    ) -> None:
        """Finish an expected permanent request error with a safe code and reply only."""
        try:
            self.client.rpc(
                "complete_intake_request",
                {
                    "p_request_id": request.id,
                    "p_claim_token": request.claim_token,
                    "p_status": "failed",
                    "p_safe_error_code": safe_error_code,
                    "p_reply_text": reply_text,
                    "p_ticket_id": None,
                    "p_round_id": None,
                    "p_resolved_client_id": None,
                    "p_file_metadata": {},
                },
            ).execute()
        except Exception as exc:
            raise GateError(
                "The request failure could not be saved.", code="INTAKE_COMPLETE_FAILED"
            ) from exc

    def release_for_retry(
        self,
        request: ClaimedIntakeRequestDTO,
        *,
        retry_after_seconds: int,
        safe_error_code: str,
    ) -> None:
        """Release a transient failure into the database-backed retry schedule."""
        self.client.rpc(
            "release_intake_request",
            {
                "p_request_id": request.id,
                "p_claim_token": request.claim_token,
                "p_retry_after_seconds": retry_after_seconds,
                "p_safe_error_code": safe_error_code,
            },
        ).execute()

    def _previous_round_rules(self, *, client_id: str, drive_file_id: str) -> list[str]:
        """Return rule IDs from the latest existing round for the same client Drive file."""
        docs = self._list_rows(
            "documents",
            "round_id,drive_file_id",
            {"drive_file_id": drive_file_id},
        )
        for document in docs:
            round_id = document.get("round_id")
            if not round_id:
                continue
            rounds = self._list_rows("rounds", "id,ticket_id,round_no", {"id": str(round_id)})
            if not rounds:
                continue
            ticket_id = rounds[0].get("ticket_id")
            if not ticket_id:
                continue
            tickets = self._list_rows("tickets", "id,client_id,gate,status", {"id": str(ticket_id)})
            if not tickets or tickets[0].get("client_id") != client_id:
                continue
            if tickets[0].get("gate") != "bill" or tickets[0].get("status") in {
                "Approved",
                "Released",
            }:
                continue
            findings = self._list_rows("findings", "rule_id", {"round_id": str(round_id)})
            return [str(finding["rule_id"]) for finding in findings if finding.get("rule_id")]
        return []

    def _list_rows(
        self,
        table: str,
        columns: str,
        filters: dict[str, object],
        *,
        null_fields: tuple[str, ...] = (),
    ) -> list[dict[str, Any]]:
        """Run a bounded service-role query and normalize a PostgREST row list."""
        query: Any = self.client.table(table).select(columns)
        for field, value in filters.items():
            query = query.eq(field, value)
        for field in null_fields:
            query = query.is_(field, "null")
        try:
            response = query.limit(1000).execute()
        except Exception as exc:
            raise GateError("Worker data lookup failed.", code="WORKER_DATA_LOOKUP_FAILED") from exc
        data: Any = getattr(response, "data", None) or []
        return [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []

    @staticmethod
    def _single_row(response: Any, operation: str) -> dict[str, Any]:
        """Extract one PostgREST RPC row and fail without echoing response contents."""
        data: Any = getattr(response, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError(f"Unexpected {operation} response.", code="WORKER_RPC_RESPONSE_INVALID")
        return row
