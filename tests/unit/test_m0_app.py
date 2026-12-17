"""Unit tests for M0-T1 app factory, settings validation, health, and errors."""
from __future__ import annotations

import json
import logging
from decimal import Decimal

import pytest
from flask import Flask
from pydantic import ValidationError

from gate import create_app
from gate.api.errors import GateError, InvalidTransition
from gate.config import Settings
from gate.logging import redact_sensitive_fields


def test_settings_rejects_prod_default_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(gate_env="prod", database_url="postgresql+psycopg://u:p@localhost/gate")


def test_settings_rejects_verify_above_accept() -> None:
    with pytest.raises(ValidationError):
        Settings(ocr_conf_accept=Decimal("0.70"), ocr_conf_verify=Decimal("0.90"))


def test_health_and_correlation_header() -> None:
    app = create_app(Settings(gate_env="test", database_url="sqlite+pysqlite:///:memory:"))
    client = app.test_client()

    resp = client.get("/api/v1/health", headers={"X-Correlation-ID": "req-test-123"})
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok"}
    assert resp.headers["X-Correlation-ID"] == "req-test-123"


def test_ready_reports_db_and_redis_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    app = create_app(Settings(gate_env="test", database_url="sqlite+pysqlite:///:memory:"))
    client = app.test_client()

    monkeypatch.setattr("gate.api.health.check_redis", lambda _url: True)
    resp_ok = client.get("/api/v1/ready")
    assert resp_ok.status_code == 200
    assert resp_ok.get_json() == {"status": "ready", "checks": {"db": True, "redis": True}}

    monkeypatch.setattr("gate.api.health.check_redis", lambda _url: False)
    resp_fail = client.get("/api/v1/ready")
    assert resp_fail.status_code == 503
    assert resp_fail.get_json() == {"status": "not_ready", "checks": {"db": True, "redis": False}}


def test_error_envelope_shape() -> None:
    app: Flask = create_app(Settings(gate_env="test", database_url="sqlite+pysqlite:///:memory:"))

    @app.get("/api/v1/_test-error")
    def _boom() -> None:
        raise InvalidTransition("Ticket is already approved.")

    @app.get("/api/v1/_test-generic")
    def _generic() -> None:
        raise GateError("Bad input", code="BAD_INPUT", status_code=400)

    client = app.test_client()
    resp = client.get("/api/v1/_test-error", headers={"X-Correlation-ID": "req-err-1"})
    assert resp.status_code == 409
    data = resp.get_json()
    assert data == {
        "error": {
            "code": "TICKET_STATE_INVALID",
            "message": "Ticket is already approved.",
            "correlation_id": "req-err-1",
        }
    }

    resp2 = client.get("/api/v1/_test-generic")
    assert resp2.status_code == 400
    body2 = json.loads(resp2.data.decode("utf-8"))
    assert body2["error"]["code"] == "BAD_INPUT"


def test_log_redaction_strips_pii_and_amounts() -> None:
    record = {
        "event": "check_run",
        "ticket_id": "QG-2083-0001",
        "pan": "123456789",
        "grand_total": "5000.00",
    }
    sanitized = redact_sensitive_fields(logging.getLogger("test"), "info", record)
    assert sanitized["ticket_id"] == "QG-2083-0001"
    assert sanitized["pan"] == "[REDACTED]"
    assert sanitized["grand_total"] == "[REDACTED]"
