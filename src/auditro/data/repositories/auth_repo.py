"""Repository for Supabase Auth and public.profiles lookups."""
from __future__ import annotations

import contextlib
from typing import Any

from auditro.core.exceptions import AccessDeniedError, AuthError
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import UserProfileDTO


class AuthRepository:
    """Handles Supabase Auth sign-in/out and profile validation."""

    def __init__(self, gateway: SupabaseGateway) -> None:
        self.gateway = gateway

    def sign_in_with_password(self, email: str, password: str) -> tuple[UserProfileDTO, str, str]:
        """Sign in with email/password and return (profile, access_token, refresh_token)."""
        try:
            resp = self.gateway.client.auth.sign_in_with_password(
                {"email": email.strip().lower(), "password": password}
            )
        except Exception as exc:
            raise AuthError(f"Sign-in failed: {exc}") from exc

        session = getattr(resp, "session", None)
        user = getattr(resp, "user", None)
        if session is None or user is None:
            raise AuthError("Invalid email or password.")

        profile = self.fetch_profile(str(user.id))
        return profile, str(session.access_token), str(session.refresh_token)

    def restore_session(
        self,
        access_token: str,
        refresh_token: str,
    ) -> tuple[UserProfileDTO, str, str]:
        """Restore and refresh a saved session."""
        try:
            resp = self.gateway.set_session(access_token, refresh_token)
        except Exception as exc:
            raise AuthError(f"Session expired: {exc}") from exc

        session = getattr(resp, "session", None)
        user = getattr(resp, "user", None)
        if session is None or user is None:
            raise AuthError("Saved session is no longer valid.")

        profile = self.fetch_profile(str(user.id))
        return profile, str(session.access_token), str(session.refresh_token)

    def fetch_profile(self, user_id: str) -> UserProfileDTO:
        """Load public.profiles row and reject inactive staff."""
        res = (
            self.gateway.client.table("profiles")
            .select("id,email,full_name,role,can_approve_rules,is_active")
            .eq("id", user_id)
            .single()
            .execute()
        )
        data: dict[str, Any] | None = getattr(res, "data", None)
        if not data:
            raise AccessDeniedError("User profile is not provisioned in Auditro.")
        profile = UserProfileDTO.model_validate(data)
        if not profile.is_active:
            raise AccessDeniedError("Your account has been deactivated by an administrator.")
        return profile

    def sign_out(self) -> None:
        """Sign out the current Supabase Auth session."""
        with contextlib.suppress(Exception):
            self.gateway.client.auth.sign_out()
