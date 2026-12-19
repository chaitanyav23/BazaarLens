# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Unit tests for T1: LLMProvider protocol, configuration, secret redaction, and GeminiRESTProvider."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from app.core.config import load_llm_settings
from app.llm import (
    GeminiRESTProvider,
    LLMConfig,
    LLMNotConfiguredError,
    LLMProvider,
    LLMRequest,
    LLMResponseValidationError,
    LLMTransportError,
    LLMUnsupportedProviderError,
    create_llm_provider,
    redact_secrets,
)
from app.research.schemas import GEMINI_RESEARCH_BRIEF_RESPONSE_SCHEMA, DraftResearchBrief


class _SampleOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str
    score: int


_SAMPLE_SCHEMA = {
    "type": "OBJECT",
    "required": ["summary", "score"],
    "properties": {
        "summary": {"type": "STRING"},
        "score": {"type": "INTEGER"},
    },
}


def _make_config(*, max_retries: int = 2, max_response_bytes: int = 131_072) -> LLMConfig:
    return LLMConfig(
        provider="gemini",
        model_id="gemini-2.5-flash",
        api_key="AIzaSyFakeSecretValueForUnitTests999999",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        timeout_seconds=5.0,
        max_retries=max_retries,
        max_output_tokens=1024,
        max_response_bytes=max_response_bytes,
    )


def _make_request() -> LLMRequest:
    return LLMRequest(
        system_instruction="Be accurate.",
        user_prompt="Summarize revenue.",
        response_schema=_SAMPLE_SCHEMA,
        temperature=0.0,
    )


def test_config_loads_from_env_and_redacts_secrets(tmp_path: Path) -> None:
    dotenv_file = tmp_path / ".env"
    dotenv_file.write_text(
        "BL_LLM_PROVIDER=gemini\n"
        "BL_LLM_MODEL_ID=gemini-2.5-flash\n"
        'GEMINI_API_KEY="AIzaSyDotenvSecretKey1234567890"\n',
        encoding="utf-8",
    )

    cfg = LLMConfig.from_env(tmp_path, env={}, dotenv_path=dotenv_file)
    assert cfg.provider == "gemini"
    assert cfg.model_id == "gemini-2.5-flash"
    assert cfg.api_key == "AIzaSyDotenvSecretKey1234567890"
    assert "AIzaSyDotenvSecretKey1234567890" not in repr(cfg)
    assert "***REDACTED***" in repr(cfg)

    settings = load_llm_settings(tmp_path, env={}, dotenv_path=dotenv_file)
    assert settings.is_configured is True
    assert "AIzaSyDotenvSecretKey1234567890" not in repr(settings)


def test_missing_config_raises_honest_not_configured_error(tmp_path: Path) -> None:
    with pytest.raises(LLMNotConfiguredError, match="BL_LLM_API_KEY"):
        LLMConfig.from_env(
            tmp_path,
            env={"BL_LLM_PROVIDER": "gemini", "BL_LLM_MODEL_ID": "gemini-2.5-flash"},
            dotenv_path=tmp_path / "missing.env",
        )


def test_unsupported_provider_raises() -> None:
    cfg = LLMConfig(
        provider="ollama",
        model_id="qwen2.5vl:3b",
        api_key="not-applicable",
    )
    with pytest.raises(LLMUnsupportedProviderError, match="Only 'gemini' is implemented"):
        create_llm_provider(cfg)


def test_redact_secrets_scrubs_google_keys_and_explicit_tokens() -> None:
    raw = "Failed calling endpoint with key=AIzaSySuperSecretKeyABCDEFGH12345 and token my-custom-secret"
    scrubbed = redact_secrets(raw, extra_secrets=("my-custom-secret",))
    assert "AIzaSySuperSecretKeyABCDEFGH12345" not in scrubbed
    assert "my-custom-secret" not in scrubbed


def test_gemini_research_schema_has_no_defs_or_refs() -> None:
    serialized = json.dumps(GEMINI_RESEARCH_BRIEF_RESPONSE_SCHEMA)
    assert "$defs" not in serialized
    assert '"$ref"' not in serialized


def test_gemini_rest_provider_success_and_header_auth() -> None:
    captured_headers: dict[str, str] = {}
    captured_url: str = ""
    captured_payload: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_headers, captured_url, captured_payload
        captured_url = str(request.url)
        captured_headers = dict(request.headers)
        captured_payload = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [{"text": json.dumps({"summary": "Revenue rose", "score": 1})}]
                        },
                    }
                ],
                "usageMetadata": {"promptTokenCount": 42, "candidatesTokenCount": 11},
            },
        )

    cfg = _make_config()
    provider = create_llm_provider(cfg, transport=httpx.MockTransport(handler))
    assert isinstance(provider, LLMProvider)

    resp = provider.generate_structured(_make_request(), _SampleOutput)
    assert resp.provider == "gemini"
    assert resp.model_id == "gemini-2.5-flash"
    assert resp.parsed == _SampleOutput(summary="Revenue rose", score=1)
    assert resp.input_tokens == 42
    assert resp.output_tokens == 11
    assert "AIzaSy" not in captured_url
    assert captured_headers.get("x-goog-api-key") == cfg.api_key
    assert captured_payload["generationConfig"]["responseMimeType"] == "application/json"  # type: ignore[index]


def test_gemini_strips_optional_code_fence_and_rejects_bad_json_or_schema() -> None:
    def fenced_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {"parts": [{"text": '```json\n{"summary": "Ok", "score": 2}\n```'}]},
                    }
                ]
            },
        )

    provider = GeminiRESTProvider(_make_config(), transport=httpx.MockTransport(fenced_handler))
    assert provider.generate_structured(_make_request(), _SampleOutput).parsed.score == 2

    def malformed_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "{not json"}]}}]},
        )

    bad_provider = GeminiRESTProvider(_make_config(), transport=httpx.MockTransport(malformed_handler))
    with pytest.raises(LLMResponseValidationError, match="not valid JSON"):
        bad_provider.generate_structured(_make_request(), _SampleOutput)

    def wrong_schema_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"summary": "Missing score"}'}]}}]},
        )

    schema_provider = GeminiRESTProvider(_make_config(), transport=httpx.MockTransport(wrong_schema_handler))
    with pytest.raises(LLMResponseValidationError, match="failed schema validation"):
        schema_provider.generate_structured(_make_request(), _SampleOutput)


def test_gemini_rejects_oversized_response_and_safety_blocks() -> None:
    huge_payload = json.dumps({"summary": "A" * 5000, "score": 1})

    def huge_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": huge_payload}]}}]},
        )

    provider = GeminiRESTProvider(
        _make_config(max_response_bytes=1024),
        transport=httpx.MockTransport(huge_handler),
    )
    with pytest.raises(LLMResponseValidationError, match="exceeded max_response_bytes"):
        provider.generate_structured(_make_request(), _SampleOutput)

    def blocked_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]},
        )

    blocked_provider = GeminiRESTProvider(_make_config(), transport=httpx.MockTransport(blocked_handler))
    with pytest.raises(LLMResponseValidationError, match="finishReason='SAFETY'"):
        blocked_provider.generate_structured(_make_request(), _SampleOutput)

    def max_tokens_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": '{"summary": "cut'}] }}]},
        )

    trunc_provider = GeminiRESTProvider(_make_config(), transport=httpx.MockTransport(max_tokens_handler))
    with pytest.raises(LLMResponseValidationError, match="finishReason='MAX_TOKENS'"):
        trunc_provider.generate_structured(_make_request(), _SampleOutput)


def test_gemini_retries_on_429_and_timeout_and_fails_fast_on_401() -> None:
    attempts = 0
    sleep_calls: list[float] = []

    def retry_then_ok(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ReadTimeout("timed out")
        if attempts == 2:
            return httpx.Response(429, json={"error": {"message": "Rate limited"}})
        return httpx.Response(
            200,
            json={"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"summary": "Recovered", "score": 9}'}]}}]},
        )

    provider = GeminiRESTProvider(
        _make_config(max_retries=2),
        transport=httpx.MockTransport(retry_then_ok),
        sleep_fn=sleep_calls.append,
    )
    resp = provider.generate_structured(_make_request(), _SampleOutput)
    assert resp.parsed.score == 9
    assert attempts == 3
    assert len(sleep_calls) == 2

    unauthorized_attempts = 0

    def fail_401(_: httpx.Request) -> httpx.Response:
        nonlocal unauthorized_attempts
        unauthorized_attempts += 1
        return httpx.Response(
            401,
            json={"error": {"message": "Invalid key AIzaSyFakeSecretValueForUnitTests999999"}},
        )

    unauth_provider = GeminiRESTProvider(
        _make_config(max_retries=2),
        transport=httpx.MockTransport(fail_401),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(LLMTransportError) as exc_info:
        unauth_provider.generate_structured(_make_request(), _SampleOutput)
    assert unauthorized_attempts == 1
    assert exc_info.value.status_code == 401
    assert "AIzaSyFakeSecretValueForUnitTests999999" not in str(exc_info.value)


def test_draft_research_brief_round_trip() -> None:
    payload = {
        "synthesis_notes": "Grounded in Q2 FY27 consolidated facts.",
        "claims": [
            {
                "brief_section": "FINANCIAL_SNAPSHOT",
                "epistemic_class": "VERIFIED_FACT",
                "fact_attribution_kind": "STATUTORY_FINANCIAL_FACT",
                "narrative_verdict": None,
                "verdict_provenance": None,
                "claim_text": "Q2 FY27 consolidated revenue was INR 49,244 crore.",
                "referenced_numbers": [
                    {
                        "anchor_id": "fct_1",
                        "label": "Revenue",
                        "value_text": "49,244",
                        "unit": "INR_CRORES",
                        "reporting_period": "FY2027-Q2",
                    }
                ],
                "evidence_links": [
                    {"anchor_kind": "FACT", "anchor_id": "fct_1", "support_role": "REPORTED_FACT"}
                ],
            }
        ],
    }
    parsed = DraftResearchBrief.model_validate(payload)
    assert len(parsed.claims) == 1
