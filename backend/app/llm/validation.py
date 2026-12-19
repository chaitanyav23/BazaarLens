# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Strict JSON parsing and Pydantic schema validation shared across adapters."""

from __future__ import annotations

import json
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.llm.errors import LLMResponseValidationError

T = TypeVar("T", bound=BaseModel)

_CODE_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*\r?\n(.*?)\r?\n\s*```\s*$", re.DOTALL | re.IGNORECASE)


def strip_optional_json_fence(raw_text: str) -> str:
    """Strip a single outer Markdown JSON fence if an upstream model adds one."""
    stripped = raw_text.strip()
    match = _CODE_FENCE_RE.match(stripped)
    if match:
        return match.group(1).strip()
    return stripped


def parse_and_validate_json(
    raw_text: str,
    response_model: type[T],
    *,
    max_response_bytes: int = 131_072,
    extra_secrets: tuple[str | None, ...] = (),
) -> T:
    """Parse raw model output as JSON and strictly validate against ``response_model``."""
    if not raw_text or not raw_text.strip():
        raise LLMResponseValidationError(
            "LLM returned empty response text.",
            extra_secrets=extra_secrets,
        )
    encoded_len = len(raw_text.encode("utf-8", errors="replace"))
    if encoded_len > max_response_bytes:
        raise LLMResponseValidationError(
            f"LLM response exceeded max_response_bytes ({encoded_len} > {max_response_bytes}).",
            extra_secrets=extra_secrets,
        )

    cleaned = strip_optional_json_fence(raw_text)
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise LLMResponseValidationError(
            f"LLM response was not valid JSON: {exc.msg} (line {exc.lineno}, col {exc.colno}).",
            extra_secrets=extra_secrets,
        ) from exc

    if not isinstance(payload, dict):
        raise LLMResponseValidationError(
            f"LLM structured response must be a JSON object, got {type(payload).__name__}.",
            extra_secrets=extra_secrets,
        )

    try:
        return response_model.model_validate(payload)
    except ValidationError as exc:
        first_err = exc.errors()[0] if exc.errors() else {"msg": str(exc)}
        loc = ".".join(str(part) for part in first_err.get("loc", ()))
        msg = first_err.get("msg", "validation failed")
        raise LLMResponseValidationError(
            f"LLM JSON failed schema validation at '{loc or '<root>'}': {msg}.",
            extra_secrets=extra_secrets,
        ) from exc
