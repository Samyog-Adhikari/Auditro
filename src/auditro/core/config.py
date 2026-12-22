"""Application configuration loaded from environment or .env (public keys only)."""
from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def default_app_data_dir() -> Path:
    """Return per-user writable data directory (%LOCALAPPDATA%\\Auditro on Windows)."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "Auditro"
    return Path.home() / ".local" / "share" / "Auditro"


class Settings(BaseSettings):
    """Validated runtime settings for the Auditro Windows desktop app."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    auditor_env: Literal["dev", "test", "prod"] = "dev"
    supabase_url: str = ""
    supabase_anon_key: str = ""
    app_tz: str = "Asia/Kathmandu"

    rules_dir: Path = Path("./rules")
    templates_dir: Path = Path("./templates_xlsx")
    assets_dir: Path = Path("./assets")
    tesseract_path: Path | None = None
    google_oauth_client_id: str = ""
    google_oauth_redirect_uri: str = "http://127.0.0.1:53682/callback"

    ocr_langs: str = "eng+nep"
    ocr_max_pages: int = Field(default=50, ge=1, le=500)
    ocr_page_timeout_s: int = Field(default=120, ge=10, le=600)
    ocr_conf_accept: Decimal = Field(default=Decimal("0.90"), ge=Decimal("0"), le=Decimal("1"))
    ocr_conf_verify: Decimal = Field(default=Decimal("0.70"), ge=Decimal("0"), le=Decimal("1"))
    attachment_max_mb: int = Field(default=25, ge=1, le=100)

    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_default_model: str = "meta-llama/llama-3.2-3b-instruct:free"
    github_releases_url: str = ""

    @model_validator(mode="after")
    def validate_cross_fields(self) -> Settings:
        """Enforce confidence ordering and Supabase config presence in production."""
        if self.ocr_conf_verify > self.ocr_conf_accept:
            raise ValueError("OCR_CONF_VERIFY must not exceed OCR_CONF_ACCEPT.")
        if self.auditor_env == "prod":
            if not self.supabase_url.startswith("https://"):
                raise ValueError("Production SUPABASE_URL must be an HTTPS URL.")
            if not self.supabase_anon_key:
                raise ValueError("Production SUPABASE_ANON_KEY is required.")
        return self
