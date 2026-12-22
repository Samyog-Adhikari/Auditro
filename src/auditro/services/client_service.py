"""Business orchestration for client master and service catalogue."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import ClientDTO, ClientServiceDTO, UserProfileDTO
from auditro.data.repositories.client_repo import ClientRepository


class ClientService:
    """Manages clients and their agreed service catalogues."""

    def __init__(self, repo: ClientRepository) -> None:
        self.repo = repo

    def list_clients(self, *, active_only: bool = False, q: str = "") -> list[ClientDTO]:
        """List clients visible to the user."""
        return self.repo.list_clients(active_only=active_only, q=q)

    def create_client(
        self,
        actor: UserProfileDTO,
        *,
        code: str,
        legal_name: str,
        pan: str,
        vat_registered: bool = False,
        vat_no: str = "",
        pan_required_on_invoice: bool = True,
        invoice_series: str = "",
        payment_terms_days: int = 30,
        risk_level: str = "low",
    ) -> ClientDTO:
        """Create a new client (senior+ only)."""
        if actor.role not in {"senior", "manager", "partner", "admin"}:
            raise AccessDeniedError("Senior or higher role required to create clients.")
        if not code.strip() or not legal_name.strip() or not pan.strip():
            raise GateError("Client code, legal name, and PAN are required.")
        if payment_terms_days < 0:
            raise GateError("Payment terms cannot be negative.")
        if risk_level not in {"low", "medium", "high"}:
            raise GateError("Client risk level must be low, medium, or high.")
        return self.repo.create_client(
            {
                "code": code.strip().upper(),
                "legal_name": legal_name.strip(),
                "pan": pan.strip(),
                "vat_registered": vat_registered,
                "vat_no": vat_no.strip() or None,
                "pan_required_on_invoice": pan_required_on_invoice,
                "invoice_series": invoice_series.strip(),
                "payment_terms_days": payment_terms_days,
                "risk_level": risk_level,
            }
        )

    def update_client(
        self,
        actor: UserProfileDTO,
        client_id: str,
        updates: dict[str, Any],
    ) -> ClientDTO:
        """Update client fields (senior+ only)."""
        if actor.role not in {"senior", "manager", "partner", "admin"}:
            raise AccessDeniedError("Senior or higher role required to edit clients.")
        allowed_fields = {
            "code",
            "legal_name",
            "pan",
            "vat_no",
            "pan_required_on_invoice",
            "vat_registered",
            "invoice_series",
            "payment_terms_days",
            "risk_level",
            "is_active",
        }
        clean_updates = {key: value for key, value in updates.items() if key in allowed_fields}
        if not clean_updates:
            raise GateError("No supported client changes were provided.")
        for required in ("code", "legal_name", "pan"):
            if required in clean_updates and not str(clean_updates[required]).strip():
                raise GateError(f"Client {required.replace('_', ' ')} is required.")
        if "payment_terms_days" in clean_updates:
            days = clean_updates["payment_terms_days"]
            if not isinstance(days, int) or days < 0:
                raise GateError("Payment terms must be a non-negative whole number.")
        if "risk_level" in clean_updates and clean_updates["risk_level"] not in {
            "low",
            "medium",
            "high",
        }:
            raise GateError("Client risk level must be low, medium, or high.")
        for text_field in ("code", "legal_name", "pan", "vat_no", "invoice_series"):
            if text_field in clean_updates and isinstance(clean_updates[text_field], str):
                clean_updates[text_field] = clean_updates[text_field].strip()
        if clean_updates.get("vat_no") == "":
            clean_updates["vat_no"] = None
        if "code" in clean_updates:
            clean_updates["code"] = str(clean_updates["code"]).upper()
        return self.repo.update_client(client_id, clean_updates)

    def list_services(self, client_id: str) -> list[ClientServiceDTO]:
        """List service catalogue entries for a client."""
        return self.repo.list_services(client_id)

    def upsert_service(
        self,
        actor: UserProfileDTO,
        *,
        client_id: str,
        service_name: str,
        default_rate: Decimal,
        vat_applicable: bool = True,
        tds_applicable: bool = False,
        tds_category: str | None = None,
        service_id: str | None = None,
        is_active: bool = True,
    ) -> ClientServiceDTO:
        """Create or update a client service entry (senior+ only)."""
        if actor.role not in {"senior", "manager", "partner", "admin"}:
            raise AccessDeniedError("Senior or higher role required to edit service catalogue.")
        if not service_name.strip():
            raise GateError("Service name is required.")
        if default_rate < 0:
            raise GateError("Default rate cannot be negative.")
        return self.repo.upsert_service(
            {
                **({"id": service_id} if service_id else {}),
                "client_id": client_id,
                "service_name": service_name.strip(),
                "default_rate": str(default_rate),
                "vat_applicable": vat_applicable,
                "tds_applicable": tds_applicable,
                "tds_category": tds_category,
                "is_active": is_active,
            }
        )
