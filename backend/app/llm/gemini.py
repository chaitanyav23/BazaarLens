# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Google AI Studio Gemini REST adapter implementing LLMProvider."""

from __future__ import annotations

import json
import time
from typing import Any, Callable, TypeVar

import httpx
from pydantic import BaseModel

from app.llm.errors import (
    LLMResponseValidationError,
    LLMTransportError,
    LLMUnsupportedProviderError,
    redact_secrets,
)
from app.llm.models import LLMConfig, LLMRequest, LLMResponse
from app.llm.protocol import LLMProvider
from app.llm.validation import parse_and_validate_json

T = TypeVar("T", bound=BaseModel)

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_BLOCKING_FINISH_REASONS = frozenset(
    {"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "MAX_TOKENS"}
)


class GeminiRESTProvider:
    """Thin HTTP REST adapter for Gemini ``generateContent`` via Google AI Studio."""

    def __init__(
        self,
        config: LLMConfig,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        if config.provider != "gemini":
            raise LLMUnsupportedProviderError(
                f"GeminiRESTProvider cannot serve provider={config.provider!r}."
            )
        self._config = config
        self._transport = transport
        self._sleep = sleep_fn

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_id(self) -> str:
        return self._config.model_id

    def _endpoint_url(self) -> str:
        base = self._config.base_url.rstrip("/")
        model = self._config.model_id.removeprefix("models/")
        return f"{base}/models/{model}:generateContent"

    def _build_payload(self, request: LLMRequest) -> dict[str, Any]:
        max_tokens = request.max_output_tokens or self._config.max_output_tokens
        return {
            "systemInstruction": {
                "parts": [{"text": request.system_instruction}],
            },
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": request.user_prompt}],
                }
            ],
            "generationConfig": {
                "temperature": request.temperature,
                "maxOutputTokens": max_tokens,
                "responseMimeType": "application/json",
                "responseSchema": request.response_schema,
            },
        }

    def generate_structured(
        self,
        request: LLMRequest,
        response_model: type[T],
    ) -> LLMResponse[T]:
        url = self._endpoint_url()
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._config.api_key,
        }
        payload = self._build_payload(request)
        secrets = (self._config.api_key,)
        start = time.perf_counter()

        last_error: LLMTransportError | None = None
        response: httpx.Response | None = None
        max_attempts = 1 + self._config.max_retries

        with httpx.Client(
            timeout=httpx.Timeout(self._config.timeout_seconds),
            transport=self._transport,
        ) as client:
            for attempt in range(max_attempts):
                try:
                    response = client.post(url, headers=headers, json=payload)
                except httpx.TimeoutException as exc:
                    last_error = LLMTransportError(
                        f"Gemini API request timed out after {self._config.timeout_seconds}s: {exc}",
                        retryable=True,
                        extra_secrets=secrets,
                    )
                except httpx.HTTPError as exc:
                    last_error = LLMTransportError(
                        f"Gemini API network error: {exc}",
                        retryable=True,
                        extra_secrets=secrets,
                    )
                else:
                    if response.status_code == 200:
                        last_error = None
                        break
                    retryable = response.status_code in _RETRYABLE_STATUS_CODES
                    detail = _extract_http_error_summary(response, extra_secrets=secrets)
                    last_error = LLMTransportError(
                        f"Gemini API returned HTTP {response.status_code}: {detail}",
                        status_code=response.status_code,
                        retryable=retryable,
                        extra_secrets=secrets,
                    )
                    if not retryable:
                        raise last_error

                if attempt + 1 < max_attempts:
                    self._sleep(min(2.0 * (2**attempt), 8.0))

        if last_error is not None or response is None:
            raise last_error or LLMTransportError("Gemini API request failed with no response.")

        raw_body = response.content
        if len(raw_body) > self._config.max_response_bytes:
            raise LLMResponseValidationError(
                f"Gemini HTTP response body exceeded max_response_bytes "
                f"({len(raw_body)} > {self._config.max_response_bytes}).",
                extra_secrets=secrets,
            )

        try:
            envelope = response.json()
        except (json.JSONDecodeError, ValueError) as exc:
            raise LLMResponseValidationError(
                f"Gemini HTTP response envelope was not valid JSON: {exc}",
                extra_secrets=secrets,
            ) from exc

        raw_text, finish_reason, input_tokens, output_tokens = _extract_candidate_payload(
            envelope,
            extra_secrets=secrets,
        )
        parsed = parse_and_validate_json(
            raw_text,
            response_model,
            max_response_bytes=self._config.max_response_bytes,
            extra_secrets=secrets,
        )
        latency_ms = max(0, int(round((time.perf_counter() - start) * 1000)))
        return LLMResponse(
            provider=self.provider_name,
            model_id=self.model_id,
            parsed=parsed,
            raw_text_excerpt=LLMResponse.build_excerpt(raw_text),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            finish_reason=finish_reason,
        )


def _extract_http_error_summary(
    response: httpx.Response,
    *,
    extra_secrets: tuple[str | None, ...] = (),
) -> str:
    try:
        body = response.json()
        if isinstance(body, dict) and isinstance(body.get("error"), dict):
            msg = str(body["error"].get("message") or response.reason_phrase or "upstream error")
            return redact_secrets(msg[:300], extra_secrets=extra_secrets)
    except Exception:
        pass
    text = (response.text or response.reason_phrase or "upstream error")[:300]
    return redact_secrets(text, extra_secrets=extra_secrets)


def _extract_candidate_payload(
    envelope: Any,
    *,
    extra_secrets: tuple[str | None, ...] = (),
) -> tuple[str, str | None, int | None, int | None]:
    if not isinstance(envelope, dict):
        raise LLMResponseValidationError(
            "Gemini response envelope must be a JSON object.",
            extra_secrets=extra_secrets,
        )
    prompt_feedback = envelope.get("promptFeedback")
    if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
        raise LLMResponseValidationError(
            f"Gemini blocked prompt with blockReason={prompt_feedback['blockReason']!r}.",
            extra_secrets=extra_secrets,
        )

    candidates = envelope.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise LLMResponseValidationError(
            "Gemini response contained no candidates.",
            extra_secrets=extra_secrets,
        )

    first = candidates[0] if isinstance(candidates[0], dict) else {}
    finish_reason = first.get("finishReason")
    if isinstance(finish_reason, str) and finish_reason in _BLOCKING_FINISH_REASONS:
        raise LLMResponseValidationError(
            f"Gemini candidate stopped with finishReason={finish_reason!r}.",
            extra_secrets=extra_secrets,
        )

    content = first.get("content") if isinstance(first.get("content"), dict) else {}
    parts = content.get("parts") if isinstance(content.get("parts"), list) else []
    text_chunks = [str(p["text"]) for p in parts if isinstance(p, dict) and "text" in p]
    raw_text = "\n".join(text_chunks).strip()
    if not raw_text:
        raise LLMResponseValidationError(
            f"Gemini candidate contained empty text (finishReason={finish_reason!r}).",
            extra_secrets=extra_secrets,
        )

    usage = envelope.get("usageMetadata")
    input_tokens: int | None = None
    output_tokens: int | None = None
    if isinstance(usage, dict):
        if isinstance(usage.get("promptTokenCount"), int):
            input_tokens = usage["promptTokenCount"]
        if isinstance(usage.get("candidatesTokenCount"), int):
            output_tokens = usage["candidatesTokenCount"]

    return raw_text, finish_reason, input_tokens, output_tokens


def create_llm_provider(
    config: LLMConfig,
    *,
    transport: httpx.BaseTransport | None = None,
) -> LLMProvider:
    """Instantiate the configured LLM provider adapter (v0.1 supports Gemini only)."""
    if config.provider == "gemini":
        return GeminiRESTProvider(config, transport=transport)
    raise LLMUnsupportedProviderError(
        f"Unsupported LLM provider {config.provider!r}. Only 'gemini' is implemented in v0.1."
    )
