"""Per-user Google Drive OAuth PKCE + Drive v3 REST client (keyring-backed)."""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import re
import secrets
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

import httpx
import keyring

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import DriveFileMetadataDTO

DRIVE_SCOPES = (
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive.file",
)
KEYRING_SERVICE = "auditro_google_drive"
AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"  # nosec B105
DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DRIVE_FOLDER_MIME = "application/vnd.google-apps.folder"
DRIVE_SHORTCUT_MIME = "application/vnd.google-apps.shortcut"
SUPPORTED_BILL_MIME_EXTENSIONS: dict[str, frozenset[str]] = {
    XLSX_MIME: frozenset({".xlsx"}),
    DOCX_MIME: frozenset({".docx"}),
    "application/pdf": frozenset({".pdf"}),
    "image/png": frozenset({".png"}),
    "image/jpeg": frozenset({".jpg", ".jpeg"}),
    "image/tiff": frozenset({".tif", ".tiff"}),
    "image/bmp": frozenset({".bmp"}),
    "image/webp": frozenset({".webp"}),
}
FILE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,200}$")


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

    @staticmethod
    def parse_file_id(drive_link: str) -> str:
        """Extract a file ID from a supported canonical Google Drive/Docs HTTPS link."""
        try:
            parsed = urlsplit(drive_link.strip())
            host = parsed.hostname
            port = parsed.port
        except ValueError as exc:
            raise GateError(
                "Enter a valid Google Drive file link.", code="DRIVE_LINK_INVALID"
            ) from exc

        if (
            parsed.scheme.casefold() != "https"
            or host not in {"drive.google.com", "docs.google.com"}
            or parsed.username is not None
            or parsed.password is not None
            or port is not None
        ):
            raise GateError("Only Google Drive file links are accepted.", code="DRIVE_LINK_INVALID")

        parts = [unquote(part) for part in parsed.path.split("/") if part]
        file_id = ""
        if host == "drive.google.com":
            if len(parts) >= 3 and parts[0] == "file" and parts[1] == "d":
                file_id = parts[2]
            elif parts == ["open"]:
                file_id = parse_qs(parsed.query).get("id", [""])[0]
        elif host == "docs.google.com" and len(parts) >= 3 and parts[0] in {
            "document",
            "spreadsheets",
            "presentation",
            "forms",
        } and parts[1] == "d":
            file_id = parts[2]

        if not FILE_ID_PATTERN.fullmatch(file_id):
            raise GateError(
                "The Google Drive link does not point to a file.", code="DRIVE_LINK_INVALID"
            )
        return file_id

    def get_file_metadata(
        self,
        *,
        file_id: str,
        user_email: str | None = None,
        access_token: str | None = None,
        client: httpx.Client | None = None,
    ) -> DriveFileMetadataDTO:
        """Read safe metadata using one user's OAuth token or an automation worker token."""
        if not FILE_ID_PATTERN.fullmatch(file_id):
            raise GateError("The Drive file ID is invalid.", code="DRIVE_LINK_INVALID")
        token = self._resolve_access_token(user_email=user_email, access_token=access_token)
        http = client or httpx.Client(timeout=20.0)
        try:
            resp = http.get(
                f"{DRIVE_FILES_URL}/{file_id}",
                params={
                    "supportsAllDrives": "true",
                    "fields": (
                        "id,name,mimeType,parents,driveId,headRevisionId,md5Checksum,modifiedTime,size,"
                        "capabilities(canDownload)"
                    ),
                },
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code == 401:
                raise AccessDeniedError("Drive authorization expired; re-link the account.")
            if resp.status_code in {403, 404}:
                raise AccessDeniedError(
                    "The Drive file is unavailable to this account.", code="DRIVE_ACCESS_DENIED"
                )
            if resp.status_code >= 400:
                raise GateError("Drive metadata lookup failed.", code="DRIVE_ERROR")
            return self._parse_metadata(resp.json())
        finally:
            if client is None:
                http.close()

    def resolve_client_file(
        self,
        *,
        drive_link: str,
        client_folder_id: str | None,
        user_email: str | None = None,
        access_token: str | None = None,
        client: httpx.Client | None = None,
        max_size_bytes: int = 25 * 1024 * 1024,
    ) -> DriveFileMetadataDTO:
        """Resolve a supported bill file and prove its parent chain reaches the client folder."""
        if not client_folder_id:
            raise GateError(
                "The selected client has no configured Drive folder.",
                code="DRIVE_FOLDER_NOT_CONFIGURED",
            )
        file_id = self.parse_file_id(drive_link)
        metadata = self.get_file_metadata(
            file_id=file_id,
            user_email=user_email,
            access_token=access_token,
            client=client,
        )
        if not self._has_client_folder_ancestor(
            metadata,
            client_folder_id=client_folder_id,
            user_email=user_email,
            access_token=access_token,
            client=client,
        ):
            raise AccessDeniedError(
                "The Drive file is outside the selected client's folder.",
                code="DRIVE_WRONG_CLIENT",
            )
        if metadata.mime_type in {DRIVE_FOLDER_MIME, DRIVE_SHORTCUT_MIME}:
            raise GateError(
                "A Drive folder or shortcut cannot be checked.", code="DRIVE_UNSUPPORTED_FILE"
            )
        allowed_extensions = SUPPORTED_BILL_MIME_EXTENSIONS.get(metadata.mime_type)
        if (
            allowed_extensions is None
            or Path(metadata.name).suffix.casefold() not in allowed_extensions
        ):
            raise GateError(
                "This Drive file format is not supported by the #bill gate.",
                code="DRIVE_UNSUPPORTED_FILE",
            )
        if not metadata.can_download:
            raise AccessDeniedError(
                "This Drive file cannot be downloaded by the signed-in account.",
                code="DRIVE_DOWNLOAD_NOT_ALLOWED",
            )
        if (
            metadata.size_bytes is None
            or metadata.size_bytes <= 0
            or metadata.size_bytes > max_size_bytes
        ):
            raise GateError("The Drive file size is unsupported.", code="DRIVE_FILE_SIZE_INVALID")
        if not metadata.revision_id or not metadata.md5_checksum:
            raise GateError(
                "Drive did not provide a pinnable revision and checksum for this file.",
                code="DRIVE_REVISION_UNAVAILABLE",
            )
        return metadata

    def download_file(
        self,
        *,
        user_email: str | None = None,
        file_id: str,
        dest_path: Path,
        access_token: str | None = None,
        revision_id: str | None = None,
        client: httpx.Client | None = None,
    ) -> Path:
        """Download a Drive file by ID using the user's OAuth access token."""
        token = self._resolve_access_token(user_email=user_email, access_token=access_token)
        if not FILE_ID_PATTERN.fullmatch(file_id):
            raise GateError("The Drive file ID is invalid.", code="DRIVE_LINK_INVALID")
        if revision_id is not None and not FILE_ID_PATTERN.fullmatch(revision_id):
            raise GateError("The Drive revision ID is invalid.", code="DRIVE_REVISION_INVALID")
        url = (
            f"{DRIVE_FILES_URL}/{file_id}/revisions/{revision_id}"
            if revision_id
            else f"{DRIVE_FILES_URL}/{file_id}"
        )
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        http = client or httpx.Client(timeout=30.0)
        try:
            resp = http.get(
                url,
                params={"alt": "media", "supportsAllDrives": "true"},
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

    def download_resolved_file(
        self,
        metadata: DriveFileMetadataDTO,
        *,
        dest_path: Path,
        user_email: str | None = None,
        access_token: str | None = None,
        client: httpx.Client | None = None,
        max_size_bytes: int = 25 * 1024 * 1024,
    ) -> Path:
        """Download a resolved revision and verify its pinned MD5 and size."""
        if not metadata.revision_id or not metadata.md5_checksum:
            raise GateError(
                "Drive file revision metadata is incomplete.", code="DRIVE_REVISION_UNAVAILABLE"
            )
        downloaded = self.download_file(
            user_email=user_email,
            access_token=access_token,
            file_id=metadata.id,
            dest_path=dest_path,
            revision_id=metadata.revision_id,
            client=client,
        )
        if downloaded.stat().st_size > max_size_bytes:
            downloaded.unlink(missing_ok=True)
            raise GateError(
                "The downloaded Drive file is too large.", code="DRIVE_FILE_SIZE_INVALID"
            )
        digest = hashlib.md5(usedforsecurity=False)
        with downloaded.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest().casefold() != metadata.md5_checksum.casefold():
            downloaded.unlink(missing_ok=True)
            raise GateError(
                "The downloaded file does not match the pinned Drive revision.",
                code="DRIVE_REVISION_MISMATCH",
            )
        return downloaded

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
            drive_file_id = data.get("id")
            if not isinstance(drive_file_id, str) or not FILE_ID_PATTERN.fullmatch(drive_file_id):
                raise GateError("Drive returned an invalid uploaded file ID.", code="DRIVE_ERROR")
            return drive_file_id
        finally:
            if client is None:
                http.close()

    def get_or_create_gate_output_folder(
        self,
        *,
        user_email: str,
        parent_folder_id: str,
        client: httpx.Client | None = None,
    ) -> str:
        """Find or create the private `GateOutput` child folder under one client folder."""
        if not FILE_ID_PATTERN.fullmatch(parent_folder_id):
            raise GateError("The client Drive folder ID is invalid.", code="DRIVE_FOLDER_INVALID")
        token = self._require_access_token(user_email)
        http = client or httpx.Client(timeout=20.0)
        headers = {"Authorization": f"Bearer {token}"}
        query = (
            f"'{parent_folder_id}' in parents and name = 'GateOutput' and "
            f"mimeType = '{DRIVE_FOLDER_MIME}' and trashed = false"
        )
        try:
            response = http.get(
                DRIVE_FILES_URL,
                params={
                    "q": query,
                    "spaces": "drive",
                    "supportsAllDrives": "true",
                    "includeItemsFromAllDrives": "true",
                    "fields": "files(id,name,mimeType,parents)",
                },
                headers=headers,
            )
            if response.status_code == 401:
                raise AccessDeniedError("Drive authorization expired; please re-link the account.")
            if response.status_code in {403, 404}:
                raise AccessDeniedError("The client Drive folder is unavailable.")
            if response.status_code >= 400:
                raise GateError(
                    f"GateOutput folder lookup failed ({response.status_code}).",
                    code="DRIVE_ERROR",
                )
            data: dict[str, Any] = response.json()
            rows = data.get("files")
            if isinstance(rows, list):
                for row in rows:
                    if (
                        isinstance(row, dict)
                        and row.get("name") == "GateOutput"
                        and row.get("mimeType") == DRIVE_FOLDER_MIME
                        and parent_folder_id in (row.get("parents") or [])
                        and isinstance(row.get("id"), str)
                    ):
                        return str(row["id"])

            created = http.post(
                DRIVE_FILES_URL,
                params={"supportsAllDrives": "true", "fields": "id"},
                headers=headers,
                json={
                    "name": "GateOutput",
                    "mimeType": DRIVE_FOLDER_MIME,
                    "parents": [parent_folder_id],
                },
            )
            if created.status_code == 401:
                raise AccessDeniedError("Drive authorization expired; please re-link the account.")
            if created.status_code in {403, 404}:
                raise AccessDeniedError("Auditro cannot create a folder in this client Drive.")
            if created.status_code >= 400:
                raise GateError(
                    f"GateOutput folder creation failed ({created.status_code}).",
                    code="DRIVE_ERROR",
                )
            folder_id = created.json().get("id")
            if not isinstance(folder_id, str) or not FILE_ID_PATTERN.fullmatch(folder_id):
                raise GateError(
                    "Drive returned an invalid GateOutput folder ID.", code="DRIVE_ERROR"
                )
            return folder_id
        finally:
            if client is None:
                http.close()

    def _require_access_token(self, user_email: str) -> str:
        tok = self._load_token(user_email)
        if not tok or not tok.get("access_token"):
            raise AccessDeniedError("Google Drive is not linked for this user.")
        return str(tok["access_token"])

    def _resolve_access_token(
        self,
        *,
        user_email: str | None,
        access_token: str | None,
    ) -> str:
        """Require one token source so desktop and worker callers share Drive logic."""
        if bool(user_email) == bool(access_token):
            raise GateError(
                "Provide exactly one Drive authorization source.", code="DRIVE_AUTH_INVALID"
            )
        if access_token:
            return access_token
        if user_email:
            return self._require_access_token(user_email)
        raise AccessDeniedError("Google Drive is not linked for this user.")

    def _has_client_folder_ancestor(
        self,
        metadata: DriveFileMetadataDTO,
        *,
        client_folder_id: str,
        user_email: str | None,
        access_token: str | None,
        client: httpx.Client | None,
    ) -> bool:
        """Walk at most 16 Drive parent levels, failing closed on inaccessible ancestors."""
        client_folder = self.get_file_metadata(
            file_id=client_folder_id,
            user_email=user_email,
            access_token=access_token,
            client=client,
        )
        if client_folder.mime_type != DRIVE_FOLDER_MIME:
            return False
        if (
            not metadata.drive_id
            or not client_folder.drive_id
            or client_folder.drive_id != metadata.drive_id
        ):
            return False
        pending = list(metadata.parents)
        visited: set[str] = set()
        for _ in range(16):
            if client_folder_id in pending:
                return True
            next_level: list[str] = []
            for parent_id in pending:
                if parent_id in visited:
                    continue
                visited.add(parent_id)
                parent = self.get_file_metadata(
                    file_id=parent_id,
                    user_email=user_email,
                    access_token=access_token,
                    client=client,
                )
                next_level.extend(parent.parents)
            pending = next_level
            if not pending:
                return False
        return False

    @staticmethod
    def _parse_metadata(data: object) -> DriveFileMetadataDTO:
        """Normalize Google Drive v3 field names and reject malformed responses."""
        if not isinstance(data, dict):
            raise GateError("Drive returned invalid file metadata.", code="DRIVE_METADATA_INVALID")
        parents_value = data.get("parents", [])
        parents = [value for value in parents_value if isinstance(value, str)] if isinstance(
            parents_value, list
        ) else []
        capabilities = data.get("capabilities")
        size_value = data.get("size")
        size_bytes: int | None = None
        if isinstance(size_value, (str, int)) and str(size_value).isdigit():
            size_bytes = int(size_value)
        metadata = DriveFileMetadataDTO(
            id=str(data.get("id") or ""),
            name=str(data.get("name") or ""),
            mime_type=str(data.get("mimeType") or ""),
            parents=parents,
            drive_id=(str(data["driveId"]) if data.get("driveId") else None),
            revision_id=(str(data["headRevisionId"]) if data.get("headRevisionId") else None),
            md5_checksum=(str(data["md5Checksum"]) if data.get("md5Checksum") else None),
            modified_time=data.get("modifiedTime"),
            size_bytes=size_bytes,
            can_download=(
                bool(capabilities.get("canDownload")) if isinstance(capabilities, dict) else False
            ),
        )
        if not metadata.id or not metadata.name or not metadata.mime_type:
            raise GateError(
                "Drive returned incomplete file metadata.", code="DRIVE_METADATA_INVALID"
            )
        return metadata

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
