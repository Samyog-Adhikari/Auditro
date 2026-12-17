"""Structured JSON logging with correlation IDs and PII redaction."""
from __future__ import annotations

import logging
from collections.abc import MutableMapping
from typing import Any

import structlog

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
        "password_hash",
        "secret",
        "secret_key",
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
    """Strip PII, amounts, and secrets from structured log records."""
    for key in list(event_dict.keys()):
        if key.lower() in SENSITIVE_LOG_KEYS:
            event_dict[key] = "[REDACTED]"
    return event_dict


def configure_logging(level: int = logging.INFO) -> None:
    """Configure structlog to emit JSON records with contextvars."""
    logging.basicConfig(format="%(message)s", level=level)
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
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )
