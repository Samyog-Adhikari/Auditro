"""Unit tests for M8-T1 AIAdvisorService (PII redaction, 429/timeout, advisory_only)."""

from __future__ import annotations

import json
from unittest.mock import patch

import httpx
import pytest

from auditro.core.pii_redactor import redact_pii
from auditro.services.ai_advisor import AdvisoryRequest, AIAdvisorService


def test_ai_advisor_redacts_pii_before_outbound_request() -> None:
    captured_bodies: list[dict[str, object]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured_bodies.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Fix buyer PAN and VAT amount."}}]},
        )

    svc = AIAdvisorService()
    req = AdvisoryRequest(
        task="summarize_findings",
        prompt_text=(
            "Client ABC Trading Pvt Ltd (PAN 601234567, email ram@firm.com, "
            "phone 9841234567) failed for NPR 11,300.00."
        ),
        redact_terms=("ABC Trading Pvt Ltd",),
    )

    with (
        patch.object(AIAdvisorService, "load_api_key", return_value="sk-or-test"),
        patch.object(AIAdvisorService, "is_enabled", return_value=True),
    ):
        client = httpx.Client(transport=httpx.MockTransport(_handler))
        res = svc.advise(req, client=client)

    assert res.ok is True
    assert res.advisory_only is True
    assert "Fix buyer PAN" in res.text

    sent_str = json.dumps(captured_bodies[0])
    assert "601234567" not in sent_str
    assert "ram@firm.com" not in sent_str
    assert "9841234567" not in sent_str
    assert "11,300.00" not in sent_str
    assert "ABC Trading Pvt Ltd" not in sent_str
    assert "[PAN]" in sent_str
    assert "[EMAIL]" in sent_str


def test_redactor_removes_bank_account_and_invoice_identifiers() -> None:
    redacted = redact_pii("Account No: 123456789012; invoice INV-2083-451 total NPR 2,300")

    assert "123456789012" not in redacted
    assert "INV-2083-451" not in redacted
    assert "[BANK_ACCOUNT]" in redacted
    assert "[INVOICE]" in redacted


def test_ai_advisor_graceful_fallback_on_missing_key_429_and_timeout() -> None:
    svc = AIAdvisorService()
    req = AdvisoryRequest(prompt_text="Summarize BILL-005")

    with patch.object(AIAdvisorService, "is_enabled", return_value=False):
        res_nokey = svc.advise(req)
    assert res_nokey.ok is False
    assert res_nokey.advisory_only is True
    assert "disabled" in (res_nokey.error or "").lower()

    def _rate_limited(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "rate_limit"})

    with (
        patch.object(AIAdvisorService, "load_api_key", return_value="sk-or-test"),
        patch.object(AIAdvisorService, "is_enabled", return_value=True),
    ):
        res_429 = svc.advise(req, client=httpx.Client(transport=httpx.MockTransport(_rate_limited)))
    assert res_429.ok is False
    assert res_429.advisory_only is True
    assert "429" in (res_429.error or "")

    def _timeout(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with (
        patch.object(AIAdvisorService, "load_api_key", return_value="sk-or-test"),
        patch.object(AIAdvisorService, "is_enabled", return_value=True),
    ):
        res_to = svc.advise(req, client=httpx.Client(transport=httpx.MockTransport(_timeout)))
    assert res_to.ok is False
    assert res_to.advisory_only is True
    assert "timed out" in (res_to.error or "").lower()


def test_advisor_requires_key_and_persists_explicit_opt_in_and_model() -> None:
    values: dict[str, str] = {}

    def _get(_service: str, user: str) -> str | None:
        return values.get(user)

    def _set(_service: str, user: str, value: str) -> None:
        values[user] = value

    with (
        patch("auditro.services.ai_advisor.keyring.get_password", side_effect=_get),
        patch("auditro.services.ai_advisor.keyring.set_password", side_effect=_set),
    ):
        assert AIAdvisorService.is_enabled() is False
        assert AIAdvisorService.set_enabled(True) is False
        AIAdvisorService.save_api_key("  sk-or-test  ")
        assert AIAdvisorService.set_enabled(True) is True
        assert AIAdvisorService.is_enabled() is True

        chosen_model = "google/gemma-2-9b-it:free"
        AIAdvisorService.save_model(chosen_model)
        assert AIAdvisorService.load_model() == chosen_model

        AIAdvisorService.set_enabled(False)
        assert AIAdvisorService.is_enabled() is False


def test_advisor_rejects_oversized_prompts_and_unknown_models() -> None:
    from pydantic import ValidationError

    from auditro.services.ai_advisor import AdvisoryRequest

    with pytest.raises(ValidationError):
        AdvisoryRequest(prompt_text="x" * 8001)
    with pytest.raises(ValueError, match="supported OpenRouter"):
        AIAdvisorService.save_model("untrusted/model")
