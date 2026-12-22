"""Optional PII-redacted OpenRouter free AI advisor (strictly advisory-only)."""

from __future__ import annotations

import contextlib
from typing import Literal

import httpx
import keyring
from pydantic import BaseModel, Field

from auditro.core.pii_redactor import redact_pii

OPENROUTER_KEYRING_SERVICE = "auditro_openrouter"
OPENROUTER_KEY_USER = "default_api_key"
OPENROUTER_ENABLED_USER = "advisory_enabled"
OPENROUTER_MODEL_USER = "advisory_model"
DEFAULT_FREE_MODEL = "meta-llama/llama-3.2-3b-instruct:free"
FREE_MODELS: tuple[str, ...] = (
    "meta-llama/llama-3.2-3b-instruct:free",
    "google/gemma-2-9b-it:free",
    "mistralai/mistral-7b-instruct:free",
)


class AdvisoryRequest(BaseModel, frozen=True):
    """Input payload for an advisory-only AI request."""

    task: Literal["summarize_findings", "draft_reply", "suggest_gate"] = "summarize_findings"
    prompt_text: str = Field(min_length=1, max_length=8000)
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
        else:
            AIAdvisorService.clear_api_key()

    @staticmethod
    def load_api_key() -> str:
        """Read user's OpenRouter key from Windows Credential Manager."""
        return keyring.get_password(OPENROUTER_KEYRING_SERVICE, OPENROUTER_KEY_USER) or ""

    @staticmethod
    def clear_api_key() -> None:
        """Delete stored OpenRouter key from Windows Credential Manager."""
        with contextlib.suppress(keyring.errors.PasswordDeleteError):
            keyring.delete_password(OPENROUTER_KEYRING_SERVICE, OPENROUTER_KEY_USER)
        AIAdvisorService.set_enabled(False)

    @staticmethod
    def is_enabled() -> bool:
        """Return true only when the user explicitly opted in and has a saved key."""
        opted_in = (
            keyring.get_password(OPENROUTER_KEYRING_SERVICE, OPENROUTER_ENABLED_USER) == "true"
        )
        return opted_in and bool(AIAdvisorService.load_api_key())

    @staticmethod
    def set_enabled(enabled: bool) -> bool:
        """Persist explicit advisory consent; refuse enablement without a personal key."""
        allowed = bool(enabled and AIAdvisorService.load_api_key())
        keyring.set_password(
            OPENROUTER_KEYRING_SERVICE,
            OPENROUTER_ENABLED_USER,
            "true" if allowed else "false",
        )
        return not enabled or allowed

    @staticmethod
    def load_model() -> str:
        """Return the saved allow-listed model or the local default."""
        saved = keyring.get_password(OPENROUTER_KEYRING_SERVICE, OPENROUTER_MODEL_USER)
        return saved if saved in FREE_MODELS else DEFAULT_FREE_MODEL

    @staticmethod
    def save_model(model: str) -> None:
        """Store a supported advisory model choice in the current Windows profile."""
        if model not in FREE_MODELS:
            raise ValueError("Choose one of the supported OpenRouter free models.")
        keyring.set_password(OPENROUTER_KEYRING_SERVICE, OPENROUTER_MODEL_USER, model)

    def advise(
        self,
        request: AdvisoryRequest,
        *,
        client: httpx.Client | None = None,
    ) -> AdvisoryResponse:
        """Redact PII, call OpenRouter :free model, and return advisory-only output."""
        model = request.model or self.default_model
        if not self.is_enabled():
            return AdvisoryResponse(
                ok=False,
                advisory_only=True,
                model=model,
                error="AI Advisory is disabled in Settings.",
            )
        api_key = self.load_api_key()
        if not api_key:
            return AdvisoryResponse(
                ok=False,
                advisory_only=True,
                model=model,
                error="OpenRouter API key not configured in Settings.",
            )

        safe_prompt = redact_pii(request.prompt_text, extra_terms=request.redact_terms)
        task_instructions = {
            "summarize_findings": "Summarize the listed rule IDs and severities in plain language.",
            "draft_reply": (
                "Draft a concise staff-to-client correction request based only on the listed "
                "rule IDs and severities."
            ),
            "suggest_gate": (
                "Suggest a possible gate from the redacted information and state uncertainty."
            ),
        }
        system_msg = (
            "You are an advisory assistant for an accounting firm's Quality Gate. "
            "Provide concise Info-only guidance. Never claim authoritative approval, "
            "change a rule result, or calculate tax or money. "
            f"Task: {task_instructions[request.task]}"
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
