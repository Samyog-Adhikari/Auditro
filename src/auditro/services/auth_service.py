"""Authentication orchestration service."""
from __future__ import annotations

from auditro.data.auth_store import CredentialStore
from auditro.data.dtos import UserProfileDTO
from auditro.data.repositories.auth_repo import AuthRepository


class AuthService:
    """Coordinates Supabase login, keyring persistence, and current session state."""

    def __init__(self, repo: AuthRepository, store: CredentialStore) -> None:
        self.repo = repo
        self.store = store
        self.current_user: UserProfileDTO | None = None

    def sign_in(self, email: str, password: str) -> UserProfileDTO:
        """Sign in with email and password and persist tokens in Windows keyring."""
        profile, access_token, refresh_token = self.repo.sign_in_with_password(email, password)
        self.store.save_session_tokens(access_token, refresh_token)
        self.current_user = profile
        return profile

    def restore_session(self) -> UserProfileDTO | None:
        """Attempt to restore a previously saved session from keyring."""
        access_token, refresh_token = self.store.load_session_tokens()
        if not access_token or not refresh_token:
            return None
        try:
            profile, new_access, new_refresh = self.repo.restore_session(
                access_token,
                refresh_token,
            )
        except Exception:
            self.store.clear_session_tokens()
            self.current_user = None
            return None
        self.store.save_session_tokens(new_access, new_refresh)
        self.current_user = profile
        return profile

    def sign_out(self) -> None:
        """Clear keyring tokens and sign out of Supabase."""
        self.repo.sign_out()
        self.store.clear_session_tokens()
        self.current_user = None
