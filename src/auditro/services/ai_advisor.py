"""Optional PII-redacted OpenRouter free AI advisor (strictly advisory-only)."""
from __future__ import annotations

import contextlib
from typing import Literal

import httpx
import keyring
from pydantic import BaseModel

from auditro.core.pii_redactor import redact_pii

OPENROUTER_KEYRING_SERVICE = "auditro_openrouter"
OPENROUTER_KEY_USER = "default_api_key"
DEFAULT_FREE_MODEL = "meta-llama/llama-3.2-3b-instruct:free"
FREE_MODELS: tuple[str, ...] = (
    "meta-llama/llama-3.2-3b-instruct:free",
    "google/gemma-2-9b-it:free",
    "mistralai/mistral-7b-instruct:free",
)


class AdvisoryRequest(BaseModel, frozen=True):
    """Input payload for an advisory-only AI request."""

    task: Literal["summarize_findings", "draft_reply", "suggest_gate"] = "summarize_findings"
    prompt_text: str
    redact_terms: tuple[str, ...] = ()
    model: str = DEFAULT_FREE_MODEL


class AdvisoryResponse(BaseModel, frozen=True):
    """Advisory-only response (never alters rule verdicts)."""

    ok: bool
    advisory_only: Literal[True] = True
    text: str = ""
    model: str = DEFAULT_FREE_MODEL
    error: str | None = None


class AIAdvisorService:
    """Calls OpenRouter :free models with strict PII redaction and graceful fallback."""

    def __init__(
        self,
        *,
        base_url: str = "https://openrouter.ai/api/v1",
        default_model: str = DEFAULT_FREE_MODEL,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.default_model = default_model

    @staticmethod
    def save_api_key(api_key: str) -> None:
        """Persist user's personal OpenRouter key in Windows Credential Manager."""
        cleaned = api_key.strip()
        if cleaned:
            keyring.set_password(OPENROUTER_KEYRING_SERVICE, OPENROUTER_KEY_USER, cleaned)

    @staticmethod
    def load_api_key() -> str:
        """Read user's OpenRouter key from Windows Credential Manager."""
        return keyring.get_password(OPENROUTER_KEYRING_SERVICE, OPENROUTER_KEY_USER) or ""

    @staticmethod
    def clear_api_key() -> None:
        """Delete stored OpenRouter key from Windows Credential Manager."""
        with contextlib.suppress(keyring.errors.PasswordDeleteError):
            keyring.delete_password(OPENROUTER_KEYRING_SERVICE, OPENROUTER_KEY_USER)

    def advise(
        self,
        request: AdvisoryRequest,
        *,
        client: httpx.Client | None = None,
    ) -> AdvisoryResponse:
        """Redact PII, call OpenRouter :free model, and return advisory-only output."""
        model = request.model or self.default_model
        api_key = self.load_api_key()
        if not api_key:
            return AdvisoryResponse(
                ok=False,
                advisory_only=True,
                model=model,
                error="OpenRouter API key not configured in Settings.",
            )

        safe_prompt = redact_pii(request.prompt_text, extra_terms=request.redact_terms)
        system_msg = (
            "You are an advisory assistant for a CA firm Quality Gate. "
            "Provide concise Info-only guidance. Never claim authoritative approval."
        )
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": safe_prompt},
            ],
            "max_tokens": 350,
            "temperature": 0.2,
        }

        http = client or httpx.Client(timeout=15.0)
        try:
            resp = http.post(
                f"{self.base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            if resp.status_code == 429:
                return AdvisoryResponse(
                    ok=False,
                    advisory_only=True,
                    model=model,
                    error="OpenRouter free tier rate-limited (429); try again shortly.",
                )
            if resp.status_code >= 400:
                return AdvisoryResponse(
                    ok=False,
                    advisory_only=True,
                    model=model,
                    error=f"OpenRouter returned HTTP {resp.status_code}.",
                )
            data = resp.json()
            choices = data.get("choices") or []
            content = ""
            if choices and isinstance(choices[0], dict):
                msg = choices[0].get("message") or {}
                content = str(msg.get("content") or "").strip()
            return AdvisoryResponse(
                ok=bool(content),
                advisory_only=True,
                text=content,
                model=model,
                error=None if content else "Empty response from OpenRouter.",
            )
        except httpx.TimeoutException:
            return AdvisoryResponse(
                ok=False,
                advisory_only=True,
                model=model,
                error="OpenRouter request timed out (15s).",
            )
        except httpx.HTTPError as exc:
            return AdvisoryResponse(
                ok=False,
                advisory_only=True,
                model=model,
                error=f"OpenRouter connection error: {exc}",
            )
        finally:
            if client is None:
                http.close()
