"""Application configuration loaded from environment variables."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Validated runtime settings for the Quality Review Gate."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gate_env: Literal["dev", "test", "prod"] = "dev"
    secret_key: str = Field(default="dev-insecure-change-me-at-least-32-bytes", min_length=16)

    database_url: str = "sqlite+pysqlite:///:memory:"
    redis_url: str = "redis://127.0.0.1:6379/0"

    imap_host: str = ""
    imap_port: int = Field(default=993, ge=1, le=65535)
    imap_user: str = ""
    imap_password: str = ""
    imap_folder: str = "INBOX"

    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "Quality Gate <gate@localhost>"

    mail_poll_seconds: int = Field(default=30, ge=5)
    allowed_sender_domain: str = ""

    attachment_max_mb: int = Field(default=15, ge=1, le=100)
    file_store_path: Path = Path("./var/working_copies")
    rules_dir: Path = Path("./rules")
    tz: str = "Asia/Kathmandu"

    google_sa_key_file: Path | None = None
    google_workspace_domain: str = ""
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    drive_shared_drive_id: str = ""
    drive_poll_seconds: int = Field(default=30, ge=5)

    ocr_langs: str = "eng+nep"
    ocr_max_pages: int = Field(default=50, ge=1, le=500)
    ocr_page_timeout_s: int = Field(default=120, ge=10, le=600)
    ocr_conf_accept: Decimal = Field(default=Decimal("0.90"), ge=Decimal("0"), le=Decimal("1"))
    ocr_conf_verify: Decimal = Field(default=Decimal("0.70"), ge=Decimal("0"), le=Decimal("1"))

    working_copy_ttl_days: int = Field(default=7, ge=1)
    clamd_host: str = "127.0.0.1"
    clamd_port: int = Field(default=3310, ge=1, le=65535)
    heartbeat_url: str = ""

    @model_validator(mode="after")
    def validate_cross_fields(self) -> Settings:
        """Enforce cross-field invariants and production secret hygiene."""
        if self.ocr_conf_verify > self.ocr_conf_accept:
            raise ValueError("OCR_CONF_VERIFY must not exceed OCR_CONF_ACCEPT.")
        if self.gate_env == "prod":
            if len(self.secret_key) < 32 or self.secret_key.startswith("dev-"):
                raise ValueError("Production SECRET_KEY must be a non-default 32+ char secret.")
            if self.database_url.startswith("sqlite"):
                raise ValueError("Production DATABASE_URL must use PostgreSQL.")
        return self
