"""Secure per-user token & API key storage using Windows Credential Manager (keyring)."""
from __future__ import annotations

import contextlib

import keyring
from keyring.errors import KeyringError

SERVICE_NAME = "AuditroDesktop"
_KEY_ACCESS = "supabase_access_token"
_KEY_REFRESH = "supabase_refresh_token"
_KEY_OPENROUTER = "openrouter_api_key"


class CredentialStore:
    """Stores per-user session tokens and optional OpenRouter key in OS keyring."""

    def __init__(self, service_name: str = SERVICE_NAME) -> None:
        self.service_name = service_name

    def save_session_tokens(self, access_token: str, refresh_token: str) -> None:
        """Persist Supabase JWT tokens securely."""
        try:
            keyring.set_password(self.service_name, _KEY_ACCESS, access_token)
            keyring.set_password(self.service_name, _KEY_REFRESH, refresh_token)
        except KeyringError:
            pass

    def load_session_tokens(self) -> tuple[str | None, str | None]:
        """Return (access_token, refresh_token) if present."""
        try:
            return (
                keyring.get_password(self.service_name, _KEY_ACCESS),
                keyring.get_password(self.service_name, _KEY_REFRESH),
            )
        except KeyringError:
            return (None, None)

    def clear_session_tokens(self) -> None:
        """Delete stored Supabase session tokens on sign-out."""
        for key in (_KEY_ACCESS, _KEY_REFRESH):
            with contextlib.suppress(KeyringError):
                keyring.delete_password(self.service_name, key)

    def save_openrouter_key(self, api_key: str) -> None:
        """Save user's optional OpenRouter free API key."""
        cleaned = api_key.strip()
        if not cleaned:
            self.clear_openrouter_key()
            return
        keyring.set_password(self.service_name, _KEY_OPENROUTER, cleaned)

    def load_openrouter_key(self) -> str | None:
        """Load user's optional OpenRouter key from OS keyring."""
        try:
            return keyring.get_password(self.service_name, _KEY_OPENROUTER)
        except KeyringError:
            return None

    def clear_openrouter_key(self) -> None:
        """Remove stored OpenRouter key."""
        with contextlib.suppress(KeyringError):
            keyring.delete_password(self.service_name, _KEY_OPENROUTER)
