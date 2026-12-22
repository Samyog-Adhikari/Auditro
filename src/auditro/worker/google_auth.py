"""Google Workspace service-account access tokens for the automation-PC worker."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import jwt

from auditro.core.exceptions import AccessDeniedError, GateError

DRIVE_READ_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"  # nosec B105


class GoogleServiceAccountTokenProvider:
    """Sign and exchange short-lived Google OAuth JWT assertions from a protected key file."""

    def __init__(
        self,
        credentials_file: Path,
        *,
        client: httpx.Client | None = None,
        clock: Any = time.time,
    ) -> None:
        self.credentials_file = credentials_file
        self._client = client or httpx.Client(timeout=15.0)
        self._owns_client = client is None
        self._clock = clock
        self._lock = threading.Lock()
        self._cached_token: str | None = None
        self._expires_at = 0.0
        try:
            credentials = json.loads(credentials_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise GateError(
                "Google worker credentials could not be loaded.", code="WORKER_GOOGLE_CONFIG"
            ) from exc
        if not isinstance(credentials, dict) or credentials.get("type") != "service_account":
            raise GateError(
                "A Google service account credentials file is required.",
                code="WORKER_GOOGLE_CONFIG",
            )
        token_uri = credentials.get("token_uri")
        if token_uri != GOOGLE_TOKEN_URL:
            raise GateError(
                "The Google token endpoint in worker credentials is not trusted.",
                code="WORKER_GOOGLE_CONFIG",
            )
        client_email = credentials.get("client_email")
        private_key = credentials.get("private_key")
        if not isinstance(client_email, str) or not isinstance(private_key, str):
            raise GateError(
                "Google service account credentials are incomplete.",
                code="WORKER_GOOGLE_CONFIG",
            )
        self._client_email = client_email
        self._private_key = private_key

    def get_access_token(self) -> str:
        """Return a cached or newly exchanged service-account Drive access token."""
        with self._lock:
            now = float(self._clock())
            if self._cached_token is not None and now < self._expires_at - 60:
                return self._cached_token
            claims = {
                "iss": self._client_email,
                "scope": DRIVE_READ_SCOPE,
                "aud": GOOGLE_TOKEN_URL,
                "iat": int(now),
                "exp": int(now) + 3600,
            }
            try:
                assertion = jwt.encode(claims, self._private_key, algorithm="RS256")
                response = self._client.post(
                    GOOGLE_TOKEN_URL,
                    data={
                        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                        "assertion": assertion,
                    },
                )
            except (jwt.PyJWTError, httpx.HTTPError) as exc:
                raise AccessDeniedError(
                    "Google worker authorization failed.", code="WORKER_GOOGLE_AUTH"
                ) from exc
            if response.status_code >= 400:
                raise AccessDeniedError(
                    "Google worker authorization failed.", code="WORKER_GOOGLE_AUTH"
                )
            try:
                payload: Any = response.json()
            except (json.JSONDecodeError, ValueError) as exc:
                raise GateError(
                    "Google returned an invalid worker token response.",
                    code="WORKER_GOOGLE_AUTH",
                ) from exc
            token = payload.get("access_token") if isinstance(payload, dict) else None
            expires_in = payload.get("expires_in", 3600) if isinstance(payload, dict) else 0
            if not isinstance(token, str) or not token or not isinstance(expires_in, int):
                raise GateError(
                    "Google returned an invalid worker token response.",
                    code="WORKER_GOOGLE_AUTH",
                )
            self._cached_token = token
            self._expires_at = now + max(0, expires_in)
            return token

    def close(self) -> None:
        """Close an HTTP client owned by this provider."""
        if self._owns_client:
            self._client.close()
