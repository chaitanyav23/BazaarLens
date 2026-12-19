# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Provider-independent LLMProtocol definition."""

from __future__ import annotations

from typing import Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

from app.llm.models import LLMRequest, LLMResponse

T = TypeVar("T", bound=BaseModel)


@runtime_checkable
class LLMProvider(Protocol):
    """Minimal protocol implemented by configured LLM adapters."""

    @property
    def provider_name(self) -> str: ...

    @property
    def model_id(self) -> str: ...

    def generate_structured(
        self,
        request: LLMRequest,
        response_model: type[T],
    ) -> LLMResponse[T]:
        """Execute a structured JSON generation request and validate into response_model."""
        ...
