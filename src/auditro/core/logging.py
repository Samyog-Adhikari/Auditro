"""Local rotating JSON logging with correlation IDs and strict PII redaction."""
from __future__ import annotations

import logging
from collections.abc import MutableMapping
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import structlog

from auditro.core.config import default_app_data_dir

SENSITIVE_LOG_KEYS: frozenset[str] = frozenset(
    {
        "pan",
        "buyer_pan",
        "seller_pan",
        "buyer_name",
        "legal_name",
        "amount",
        "taxable_total",
        "vat_amount",
        "grand_total",
        "password",
        "secret",
        "api_key",
        "openrouter_api_key",
        "access_token",
        "refresh_token",
        "totp_secret",
        "file_content",
        "raw_text",
        "ocr_text",
    }
)


def redact_sensitive_fields(
    _logger: Any,
    _method_name: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    """Strip PII, amounts, tokens, and secrets from structured log records."""
    for key in list(event_dict.keys()):
        if key.lower() in SENSITIVE_LOG_KEYS:
            event_dict[key] = "[REDACTED]"
    return event_dict


def configure_logging(
    level: int = logging.INFO,
    log_dir: Path | None = None,
) -> Path:
    """Configure structlog JSON output to a rotating file in %LOCALAPPDATA%\\Auditro\\logs."""
    target_dir = log_dir or (default_app_data_dir() / "logs")
    target_dir.mkdir(parents=True, exist_ok=True)
    log_file = target_dir / "auditro.log"

    root = logging.getLogger()
    root.setLevel(level)
    if not any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=2 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setFormatter(logging.Formatter("%(message)s"))
        root.addHandler(file_handler)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            redact_sensitive_fields,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )
    return log_file
