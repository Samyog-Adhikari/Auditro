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
        invoice_series: str = "",
        payment_terms_days: int = 30,
    ) -> ClientDTO:
        """Create a new client (senior+ only)."""
        if actor.role not in {"senior", "manager", "partner", "admin"}:
            raise AccessDeniedError("Senior or higher role required to create clients.")
        if not code.strip() or not legal_name.strip() or not pan.strip():
            raise GateError("Client code, legal name, and PAN are required.")
        return self.repo.create_client(
            {
                "code": code.strip().upper(),
                "legal_name": legal_name.strip(),
                "pan": pan.strip(),
                "vat_registered": vat_registered,
                "invoice_series": invoice_series.strip(),
                "payment_terms_days": payment_terms_days,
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
        return self.repo.update_client(client_id, updates)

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
    ) -> ClientServiceDTO:
        """Create or update a client service entry (senior+ only)."""
        if actor.role not in {"senior", "manager", "partner", "admin"}:
            raise AccessDeniedError("Senior or higher role required to edit service catalogue.")
        if not service_name.strip():
            raise GateError("Service name is required.")
        return self.repo.upsert_service(
            {
                "client_id": client_id,
                "service_name": service_name.strip(),
                "default_rate": str(default_rate),
                "vat_applicable": vat_applicable,
                "tds_applicable": tds_applicable,
                "tds_category": tds_category,
            }
        )
