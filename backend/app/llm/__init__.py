# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Provider-independent LLM abstraction and Gemini REST adapter."""

from app.llm.errors import (
    LLMError,
    LLMNotConfiguredError,
    LLMResponseValidationError,
    LLMTransportError,
    LLMUnsupportedProviderError,
    redact_secrets,
)
from app.llm.gemini import GeminiRESTProvider, create_llm_provider
from app.llm.models import LLMConfig, LLMRequest, LLMResponse
from app.llm.protocol import LLMProvider
from app.llm.validation import parse_and_validate_json

__all__ = [
    "GeminiRESTProvider",
    "LLMConfig",
    "LLMError",
    "LLMNotConfiguredError",
    "LLMProvider",
    "LLMRequest",
    "LLMResponse",
    "LLMResponseValidationError",
    "LLMTransportError",
    "LLMUnsupportedProviderError",
    "create_llm_provider",
    "parse_and_validate_json",
    "redact_secrets",
]
