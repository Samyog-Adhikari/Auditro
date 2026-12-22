"""Supabase client wrapper (anon key + per-user JWT only)."""
from __future__ import annotations

from typing import Any

from supabase import Client as SupabaseSDKClient
from supabase import create_client

from auditro.core.config import Settings
from auditro.core.exceptions import AuthError


class SupabaseGateway:
    """Thin wrapper managing the public-key Supabase client for the desktop app."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client: SupabaseSDKClient | None = None

    @property
    def is_configured(self) -> bool:
        """Return True when SUPABASE_URL and SUPABASE_ANON_KEY are populated."""
        url = self.settings.supabase_url.strip()
        key = self.settings.supabase_anon_key.strip()
        return bool(url.startswith("https://") and key and "your-project" not in url)

    @property
    def client(self) -> SupabaseSDKClient:
        """Return the initialized Supabase client or raise AuthError if unconfigured."""
        if not self.is_configured:
            raise AuthError(
                "Supabase is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY in .env."
            )
        if self._client is None:
            self._client = create_client(
                self.settings.supabase_url.strip(),
                self.settings.supabase_anon_key.strip(),
            )
        return self._client

    def set_session(self, access_token: str, refresh_token: str) -> Any:
        """Apply stored JWT tokens to the Supabase client."""
        return self.client.auth.set_session(access_token, refresh_token)

    def access_token(self) -> str | None:
        """Return the active user JWT for a separate async Realtime connection."""
        try:
            session = self.client.auth.get_session()
        except Exception:
            return None
        token = getattr(session, "access_token", None)
        return str(token) if token else None
