# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Provider-independent configuration, request, and response schemas for LLM calls."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import DEFAULT_GEMINI_BASE_URL, load_llm_settings
from app.llm.errors import LLMNotConfiguredError, redact_secrets

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class LLMConfig:
    """Validated runtime configuration for an LLM provider adapter."""

    provider: str
    model_id: str
    api_key: str = field(repr=False)
    base_url: str = DEFAULT_GEMINI_BASE_URL
    timeout_seconds: float = 30.0
    max_retries: int = 2
    max_output_tokens: int = 2048
    max_response_bytes: int = 131_072

    def __repr__(self) -> str:
        return (
            f"LLMConfig(provider={self.provider!r}, model_id={self.model_id!r}, "
            f"api_key='***REDACTED***', base_url={self.base_url!r}, "
            f"timeout_seconds={self.timeout_seconds!r}, max_retries={self.max_retries!r}, "
            f"max_output_tokens={self.max_output_tokens!r}, "
            f"max_response_bytes={self.max_response_bytes!r})"
        )

    @classmethod
    def from_env(
        cls,
        repo_root: Path | None = None,
        *,
        env: dict[str, str] | None = None,
        dotenv_path: Path | None = None,
    ) -> LLMConfig:
        """Build an ``LLMConfig`` from environment/.env, failing honestly if incomplete."""
        settings = load_llm_settings(repo_root, env=env, dotenv_path=dotenv_path)
        missing: list[str] = []
        if not settings.provider:
            missing.append("BL_LLM_PROVIDER")
        if not settings.model_id:
            missing.append("BL_LLM_MODEL_ID")
        if not settings.api_key:
            missing.append("BL_LLM_API_KEY (or GEMINI_API_KEY)")
        if missing:
            raise LLMNotConfiguredError(
                "LLM provider is not configured. Missing required setting(s): "
                + ", ".join(missing)
            )
        assert settings.provider is not None
        assert settings.model_id is not None
        assert settings.api_key is not None
        return cls(
            provider=settings.provider,
            model_id=settings.model_id,
            api_key=settings.api_key,
            base_url=settings.base_url,
            timeout_seconds=settings.timeout_seconds,
            max_retries=settings.max_retries,
            max_output_tokens=settings.max_output_tokens,
            max_response_bytes=settings.max_response_bytes,
        )


class LLMRequest(BaseModel):
    """Provider-independent structured generation request."""

    model_config = ConfigDict(extra="forbid")

    system_instruction: str = Field(min_length=1)
    user_prompt: str = Field(min_length=1)
    response_schema: dict[str, Any] = Field(
        description="Inline OpenAPI-compatible JSON schema without $defs/$ref."
    )
    temperature: float = Field(default=0.0, ge=0.0, le=1.0)
    max_output_tokens: int | None = Field(default=None, ge=1)


@dataclass(frozen=True)
class LLMResponse(Generic[T]):
    """Validated structured response envelope with bounded, secret-redacted raw text."""

    provider: str
    model_id: str
    parsed: T
    raw_text_excerpt: str = field(repr=False)
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int = 0
    finish_reason: str | None = None

    @staticmethod
    def build_excerpt(raw_text: str, *, max_chars: int = 2048) -> str:
        """Keep a bounded, secret-scrubbed excerpt for audit/debugging only."""
        redacted = redact_secrets(raw_text)
        if len(redacted) <= max_chars:
            return redacted
        return redacted[:max_chars] + "...[TRUNCATED]"
