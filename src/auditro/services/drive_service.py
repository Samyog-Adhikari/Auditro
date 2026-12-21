"""Per-user Google Drive OAuth PKCE + Drive v3 REST client (keyring-backed)."""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import secrets
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
import keyring

from auditro.core.exceptions import AccessDeniedError, GateError

DRIVE_SCOPES = (
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive.file",
)
KEYRING_SERVICE = "auditro_google_drive"
AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"  # nosec B105
DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"


def generate_pkce_pair() -> tuple[str, str]:
    """Generate (code_verifier, S256_code_challenge) for OAuth 2.0 PKCE."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


class DriveService:
    """Manages per-user Google Drive OAuth tokens and file fetch/upload (no share links)."""

    def __init__(
        self,
        *,
        client_id: str = "",
        redirect_uri: str = "http://127.0.0.1:53682/callback",
    ) -> None:
        self.client_id = client_id
        self.redirect_uri = redirect_uri

    def is_linked(self, user_email: str) -> bool:
        """Return True if a Drive OAuth token exists in keyring for `user_email`."""
        return self._load_token(user_email) is not None

    def build_auth_url(self, *, state: str, code_challenge: str) -> str:
        """Build Google OAuth 2.0 PKCE authorization URL."""
        if not self.client_id:
            raise GateError("Google Drive OAuth client_id is not configured.", code="DRIVE_CONFIG")
        params = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": " ".join(DRIVE_SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{AUTH_ENDPOINT}?{urlencode(params)}"

    def exchange_code(
        self,
        *,
        user_email: str,
        code: str,
        code_verifier: str,
        client: httpx.Client | None = None,
    ) -> dict[str, Any]:
        """Exchange authorization code for OAuth tokens and store in keyring."""
        if not self.client_id:
            raise GateError("Google Drive OAuth client_id is not configured.", code="DRIVE_CONFIG")
        payload = {
            "client_id": self.client_id,
            "code": code,
            "code_verifier": code_verifier,
            "redirect_uri": self.redirect_uri,
            "grant_type": "authorization_code",
        }
        http = client or httpx.Client(timeout=15.0)
        try:
            resp = http.post(TOKEN_ENDPOINT, data=payload)
            if resp.status_code >= 400:
                raise AccessDeniedError(f"Drive OAuth exchange failed ({resp.status_code}).")
            token_data: dict[str, Any] = resp.json()
            self._save_token(user_email, token_data)
            return token_data
        finally:
            if client is None:
                http.close()

    def unlink(self, user_email: str) -> None:
        """Remove stored Drive OAuth token from Windows Credential Manager."""
        with contextlib.suppress(keyring.errors.PasswordDeleteError):
            keyring.delete_password(KEYRING_SERVICE, user_email)

    def download_file(
        self,
        *,
        user_email: str,
        file_id: str,
        dest_path: Path,
        client: httpx.Client | None = None,
    ) -> Path:
        """Download a Drive file by ID using the user's OAuth access token."""
        token = self._require_access_token(user_email)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        http = client or httpx.Client(timeout=30.0)
        try:
            resp = http.get(
                f"{DRIVE_FILES_URL}/{file_id}",
                params={"alt": "media"},
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code == 401:
                raise AccessDeniedError("Drive OAuth token expired; please re-link Drive.")
            if resp.status_code >= 400:
                raise GateError(f"Drive download failed ({resp.status_code}).", code="DRIVE_ERROR")
            dest_path.write_bytes(resp.content)
            return dest_path
        finally:
            if client is None:
                http.close()

    def upload_output(
        self,
        *,
        user_email: str,
        local_path: Path,
        folder_id: str,
        client: httpx.Client | None = None,
    ) -> str:
        """Upload an O2-O6 output file to the client's GateOutput folder (no share links)."""
        if not local_path.is_file():
            raise GateError(f"Output file not found: {local_path}", code="FILE_NOT_FOUND")
        token = self._require_access_token(user_email)
        meta = json.dumps({"name": local_path.name, "parents": [folder_id]}).encode("utf-8")
        files = {
            "metadata": ("metadata.json", meta, "application/json"),
            "file": (local_path.name, local_path.read_bytes(), "application/octet-stream"),
        }
        http = client or httpx.Client(timeout=30.0)
        try:
            resp = http.post(
                DRIVE_UPLOAD_URL,
                params={"uploadType": "multipart"},
                headers={"Authorization": f"Bearer {token}"},
                files=files,
            )
            if resp.status_code == 401:
                raise AccessDeniedError("Drive OAuth token expired; please re-link Drive.")
            if resp.status_code >= 400:
                raise GateError(f"Drive upload failed ({resp.status_code}).", code="DRIVE_ERROR")
            data: dict[str, Any] = resp.json()
            return str(data.get("id") or "")
        finally:
            if client is None:
                http.close()

    def _require_access_token(self, user_email: str) -> str:
        tok = self._load_token(user_email)
        if not tok or not tok.get("access_token"):
            raise AccessDeniedError("Google Drive is not linked for this user.")
        return str(tok["access_token"])

    @staticmethod
    def _save_token(user_email: str, token_data: dict[str, Any]) -> None:
        keyring.set_password(KEYRING_SERVICE, user_email, json.dumps(token_data))

    @staticmethod
    def _load_token(user_email: str) -> dict[str, Any] | None:
        raw = keyring.get_password(KEYRING_SERVICE, user_email)
        if not raw:
            return None
        try:
            loaded = json.loads(raw)
            return loaded if isinstance(loaded, dict) else None
        except json.JSONDecodeError:
            return None
