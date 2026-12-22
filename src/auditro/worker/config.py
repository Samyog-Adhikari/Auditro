"""Environment-backed configuration for the separately supervised Gate Worker."""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

import keyring
from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from auditro.core.config import default_app_data_dir

_WORKER_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
KEYRING_SERVICE = "auditro_gate_worker"


class GateWorkerSettings(BaseSettings):
    """Automation-PC settings; privileged secrets never enter the staff executable."""

    model_config = SettingsConfigDict(
        env_prefix="AUDITOR_WORKER_",
        extra="ignore",
        populate_by_name=True,
    )

    supabase_url: str
    supabase_secret_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices(
            "AUDITOR_WORKER_SUPABASE_SECRET_KEY",
            "AUDITOR_WORKER_SUPABASE_SERVICE_ROLE_KEY",
        ),
    )
    google_service_account_file: Path
    worker_id: str = "auditro-gate-worker"
    rules_dir: Path = Field(default_factory=lambda: Path(__file__).resolve().parents[3] / "rules")
    temp_dir: Path = Field(default_factory=lambda: default_app_data_dir() / "worker-tmp")
    poll_interval_seconds: int = Field(default=5, ge=1, le=300)
    lease_seconds: int = Field(default=300, ge=30, le=900)
    max_file_size_bytes: int = Field(default=25 * 1024 * 1024, ge=1, le=100 * 1024 * 1024)
    verification_confidence_threshold: Decimal = Field(default=Decimal("0.70"), ge=0, le=1)

    @model_validator(mode="after")
    def validate_worker_environment(self) -> GateWorkerSettings:
        """Reject missing credentials and unsafe automation identifiers early."""
        if not self.supabase_url.startswith("https://"):
            raise ValueError("AUDITOR_WORKER_SUPABASE_URL must use HTTPS.")
        if not _WORKER_ID.fullmatch(self.worker_id):
            raise ValueError("AUDITOR_WORKER_WORKER_ID contains unsupported characters.")
        if not self.supabase_secret_key.get_secret_value():
            try:
                stored_secret = keyring.get_password(KEYRING_SERVICE, self.worker_id)
            except Exception as exc:
                raise ValueError(
                    "Store the worker Supabase key in Windows Credential Manager or set "
                    "AUDITOR_WORKER_SUPABASE_SECRET_KEY."
                ) from exc
            if not stored_secret:
                raise ValueError(
                    "Store the worker Supabase key in Windows Credential Manager or set "
                    "AUDITOR_WORKER_SUPABASE_SECRET_KEY."
                )
            self.supabase_secret_key = SecretStr(stored_secret)
        if not self.google_service_account_file.is_file():
            raise ValueError(
                "AUDITOR_WORKER_GOOGLE_SERVICE_ACCOUNT_FILE must name an existing file."
            )
        if not self.rules_dir.is_dir():
            raise ValueError("AUDITOR_WORKER_RULES_DIR must name an existing directory.")
        return self
