# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Error hierarchy and secret-redaction helpers for the LLM abstraction layer."""

from __future__ import annotations

import re

_API_KEY_PATTERNS = (
    # Google AI Studio keys start with AIza...
    re.compile(r"AIza[0-9A-Za-z_\-]{12,}"),
    # Query-param or header-style secret leaks if echoed back by upstream errors
    re.compile(r"(?i)(x-goog-api-key|api_key|key|authorization|bearer)\s*[:=]\s*[^\s,;\"']+"),
)


def redact_secrets(text: str, extra_secrets: tuple[str | None, ...] = ()) -> str:
    """Scrub known credential patterns and explicit secret strings from diagnostic text."""
    if not text:
        return text
    cleaned = text
    for secret in extra_secrets:
        if secret and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "***REDACTED***")
    cleaned = _API_KEY_PATTERNS[0].sub("***REDACTED_API_KEY***", cleaned)
    cleaned = _API_KEY_PATTERNS[1].sub(r"\1=***REDACTED***", cleaned)
    return cleaned


class LLMError(RuntimeError):
    """Base error for all LLM configuration, transport, and validation failures."""

    def __init__(self, message: str, *, extra_secrets: tuple[str | None, ...] = ()) -> None:
        super().__init__(redact_secrets(message, extra_secrets=extra_secrets))


class LLMNotConfiguredError(LLMError):
    """Raised when LLM synthesis is requested without a configured provider/model/key."""


class LLMUnsupportedProviderError(LLMError):
    """Raised when an unimplemented or unapproved LLM provider is requested."""


class LLMTransportError(LLMError):
    """Raised on HTTP/network failure, rate limiting, or upstream server error."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
        extra_secrets: tuple[str | None, ...] = (),
    ) -> None:
        self.status_code = status_code
        self.retryable = retryable
        super().__init__(message, extra_secrets=extra_secrets)


class LLMResponseValidationError(LLMError):
    """Raised when an LLM response is empty, oversized, malformed JSON, or schema-invalid."""
