"""Unit tests for M8-T1 AIAdvisorService (PII redaction, 429/timeout, advisory_only)."""
from __future__ import annotations

import json
from unittest.mock import patch

import httpx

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

    with patch.object(AIAdvisorService, "load_api_key", return_value="sk-or-test"):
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


def test_ai_advisor_graceful_fallback_on_missing_key_429_and_timeout() -> None:
    svc = AIAdvisorService()
    req = AdvisoryRequest(prompt_text="Summarize BILL-005")

    with patch.object(AIAdvisorService, "load_api_key", return_value=""):
        res_nokey = svc.advise(req)
    assert res_nokey.ok is False
    assert res_nokey.advisory_only is True

    def _rate_limited(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "rate_limit"})

    with patch.object(AIAdvisorService, "load_api_key", return_value="sk-or-test"):
        res_429 = svc.advise(req, client=httpx.Client(transport=httpx.MockTransport(_rate_limited)))
    assert res_429.ok is False
    assert res_429.advisory_only is True
    assert "429" in (res_429.error or "")

    def _timeout(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with patch.object(AIAdvisorService, "load_api_key", return_value="sk-or-test"):
        res_to = svc.advise(req, client=httpx.Client(transport=httpx.MockTransport(_timeout)))
    assert res_to.ok is False
    assert res_to.advisory_only is True
    assert "timed out" in (res_to.error or "").lower()
