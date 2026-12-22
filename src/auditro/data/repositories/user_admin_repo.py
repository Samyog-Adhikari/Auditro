"""Admin-only staff and client access persistence."""
from __future__ import annotations

from typing import Any

from auditro.core.exceptions import GateError
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import ClientMemberDTO, UserProfileDTO


class UserAdminRepository:
    """Read staff profiles and mutate access through guarded server RPCs."""

    def __init__(self, gateway: SupabaseGateway) -> None:
        self.gateway = gateway

    def list_staff(self) -> list[UserProfileDTO]:
        response = (
            self.gateway.client.table("profiles")
            .select("id,email,full_name,role,can_approve_rules,is_active")
            .order("full_name")
            .execute()
        )
        rows: list[dict[str, Any]] = getattr(response, "data", None) or []
        return [UserProfileDTO.model_validate(row) for row in rows]

    def list_client_members(self, client_id: str) -> list[ClientMemberDTO]:
        response = (
            self.gateway.client.table("client_members")
            .select("client_id,user_id,can_view_files,profiles!inner(id,email,full_name,role,is_active)")
            .eq("client_id", client_id)
            .order("user_id")
            .execute()
        )
        rows: list[dict[str, Any]] = getattr(response, "data", None) or []
        result: list[ClientMemberDTO] = []
        for row in rows:
            profile = row.get("profiles")
            profile_row = profile if isinstance(profile, dict) else {}
            result.append(
                ClientMemberDTO(
                    client_id=str(row["client_id"]),
                    user_id=str(row["user_id"]),
                    can_view_files=bool(row.get("can_view_files", True)),
                    full_name=str(profile_row.get("full_name") or ""),
                    email=str(profile_row.get("email") or ""),
                    role=profile_row.get("role", "junior"),
                    is_active=bool(profile_row.get("is_active", False)),
                )
            )
        return result

    def update_profile(
        self,
        user_id: str,
        *,
        role: str,
        can_approve_rules: bool,
        is_active: bool,
        reason: str,
    ) -> UserProfileDTO:
        response = self.gateway.client.rpc(
            "admin_update_staff_profile",
            {
                "p_user_id": user_id,
                "p_role": role,
                "p_can_approve_rules": can_approve_rules,
                "p_is_active": is_active,
                "p_reason": reason,
            },
        ).execute()
        data: Any = getattr(response, "data", None)
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            raise GateError("Staff profile was not updated.")
        return UserProfileDTO.model_validate(row)

    def set_client_access(self, client_id: str, user_id: str, can_view_files: bool) -> None:
        try:
            self.gateway.client.rpc(
                "admin_set_client_file_access",
                {
                    "p_client_id": client_id,
                    "p_user_id": user_id,
                    "p_can_view_files": can_view_files,
                },
            ).execute()
        except Exception as exc:
            raise GateError("Client file access could not be updated.") from exc

    def invite_staff(self, email: str, full_name: str) -> None:
        try:
            self.gateway.client.functions.invoke(
                "admin-create-staff-invite",
                invoke_options={"body": {"email": email, "full_name": full_name}},
            )
        except Exception as exc:
            raise GateError(
                "Staff invitation failed. Check the company email domain and Edge Function setup.",
                code="STAFF_INVITE_FAILED",
            ) from exc
