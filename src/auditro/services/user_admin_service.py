"""Authorization and validation for Admin staff and client access controls."""
from __future__ import annotations

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import ClientMemberDTO, UserProfileDTO
from auditro.data.repositories.user_admin_repo import UserAdminRepository


class UserAdminService:
    """Manage existing staff, company invitations, and client file access."""

    def __init__(self, repo: UserAdminRepository) -> None:
        self.repo = repo

    def _require_admin(self, actor: UserProfileDTO) -> None:
        if not actor.is_active or actor.role != "admin":
            raise AccessDeniedError("Only an active Admin can manage staff and client access.")

    def list_staff(self, actor: UserProfileDTO) -> list[UserProfileDTO]:
        self._require_admin(actor)
        return self.repo.list_staff()

    def list_client_members(
        self, actor: UserProfileDTO, client_id: str
    ) -> list[ClientMemberDTO]:
        self._require_admin(actor)
        return self.repo.list_client_members(client_id)

    def invite_staff(self, actor: UserProfileDTO, email: str, full_name: str) -> None:
        self._require_admin(actor)
        normalized_email = email.strip().casefold()
        normalized_name = " ".join(full_name.split())
        if "@" not in normalized_email or len(normalized_name) < 2:
            raise GateError("Enter a valid company email and staff name.")
        if len(normalized_name) > 100:
            raise GateError("Staff names must be 100 characters or fewer.")
        self.repo.invite_staff(normalized_email, normalized_name)

    def update_profile(
        self,
        actor: UserProfileDTO,
        user_id: str,
        *,
        role: str,
        can_approve_rules: bool,
        is_active: bool,
        reason: str,
    ) -> UserProfileDTO:
        self._require_admin(actor)
        if role not in {"junior", "senior", "manager", "partner", "admin"}:
            raise GateError("Choose a supported staff role.")
        if can_approve_rules and role not in {"senior", "manager", "partner", "admin"}:
            raise GateError("Only senior and Admin roles can approve rule versions.")
        if user_id == actor.id and not is_active:
            raise GateError("Ask another Admin to deactivate your account.")
        if len(reason.strip()) < 8:
            raise GateError("Add a clear reason for this staff access change.")
        return self.repo.update_profile(
            user_id,
            role=role,
            can_approve_rules=can_approve_rules,
            is_active=is_active,
            reason=reason.strip(),
        )

    def set_client_access(
        self,
        actor: UserProfileDTO,
        client_id: str,
        user_id: str,
        *,
        can_view_files: bool,
    ) -> None:
        self._require_admin(actor)
        self.repo.set_client_access(client_id, user_id, can_view_files)
