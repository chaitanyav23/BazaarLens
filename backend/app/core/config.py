# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Local application and LLM configuration loaders for Bazaar Lens."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


@dataclass(frozen=True)
class LLMSettings:
    """Configuration for the optional configured LLM provider.

    ``api_key`` is masked in ``__repr__`` so accidental logging never leaks credentials.
    """

    provider: str | None = None
    model_id: str | None = None
    api_key: str | None = field(default=None, repr=False)
    base_url: str = DEFAULT_GEMINI_BASE_URL
    timeout_seconds: float = 30.0
    max_retries: int = 2
    max_output_tokens: int = 2048
    max_response_bytes: int = 131_072

    def __repr__(self) -> str:
        key_state = "***REDACTED***" if self.api_key else None
        return (
            f"LLMSettings(provider={self.provider!r}, model_id={self.model_id!r}, "
            f"api_key={key_state!r}, base_url={self.base_url!r}, "
            f"timeout_seconds={self.timeout_seconds!r}, max_retries={self.max_retries!r}, "
            f"max_output_tokens={self.max_output_tokens!r}, max_response_bytes={self.max_response_bytes!r})"
        )

    @property
    def is_configured(self) -> bool:
        return bool(self.provider and self.model_id and self.api_key)


@dataclass(frozen=True)
class Settings:
    sqlite_db_path: Path
    corpus_dir: Path
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    llm: LLMSettings = field(default_factory=LLMSettings)


def parse_dotenv_file(dotenv_path: Path) -> dict[str, str]:
    """Parse key=value pairs from a local .env file without modifying os.environ."""
    if not dotenv_path.is_file():
        return {}
    parsed: dict[str, str] = {}
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        parsed[key] = value
    return parsed


def _resolve_setting(
    name: str,
    dotenv_values: dict[str, str],
    env: dict[str, str] | os._Environ[str] | None = None,
) -> str | None:
    source_env = os.environ if env is None else env
    raw = source_env.get(name)
    if raw is not None and raw.strip():
        return raw.strip()
    dotenv_raw = dotenv_values.get(name)
    if dotenv_raw is not None and dotenv_raw.strip():
        return dotenv_raw.strip()
    return None


def load_llm_settings(
    repo_root: Path | None = None,
    *,
    env: dict[str, str] | os._Environ[str] | None = None,
    dotenv_path: Path | None = None,
) -> LLMSettings:
    """Load LLM configuration from process environment with optional .env fallback."""
    root = repo_root or Path(__file__).resolve().parents[3]
    resolved_dotenv = dotenv_path if dotenv_path is not None else (root / ".env")
    dotenv_values = parse_dotenv_file(resolved_dotenv)

    provider = _resolve_setting("BL_LLM_PROVIDER", dotenv_values, env)
    model_id = _resolve_setting("BL_LLM_MODEL_ID", dotenv_values, env)
    api_key = _resolve_setting("BL_LLM_API_KEY", dotenv_values, env)
    if not api_key:
        api_key = _resolve_setting("GEMINI_API_KEY", dotenv_values, env)

    base_url = _resolve_setting("BL_LLM_BASE_URL", dotenv_values, env) or DEFAULT_GEMINI_BASE_URL
    timeout_raw = _resolve_setting("BL_LLM_TIMEOUT_SECONDS", dotenv_values, env)
    retries_raw = _resolve_setting("BL_LLM_MAX_RETRIES", dotenv_values, env)
    tokens_raw = _resolve_setting("BL_LLM_MAX_OUTPUT_TOKENS", dotenv_values, env)
    bytes_raw = _resolve_setting("BL_LLM_MAX_RESPONSE_BYTES", dotenv_values, env)

    return LLMSettings(
        provider=provider.lower() if provider else None,
        model_id=model_id,
        api_key=api_key,
        base_url=base_url.rstrip("/"),
        timeout_seconds=float(timeout_raw) if timeout_raw else 30.0,
        max_retries=max(0, int(retries_raw)) if retries_raw else 2,
        max_output_tokens=max(1, int(tokens_raw)) if tokens_raw else 2048,
        max_response_bytes=max(1024, int(bytes_raw)) if bytes_raw else 131_072,
    )


def load_settings(repo_root: Path | None = None) -> Settings:
    root = repo_root or Path(__file__).resolve().parents[3]
    dotenv_values = parse_dotenv_file(root / ".env")
    db_rel = _resolve_setting("BL_SQLITE_DB_PATH", dotenv_values) or "data/processed/bazaar_lens.sqlite3"
    corpus_rel = _resolve_setting("BL_CORPUS_DIR", dotenv_values) or "data/processed/corpus"
    host = _resolve_setting("BL_API_HOST", dotenv_values) or "127.0.0.1"
    port_raw = _resolve_setting("BL_API_PORT", dotenv_values)
    port = int(port_raw) if port_raw else 8000
    return Settings(
        sqlite_db_path=(root / db_rel).resolve(),
        corpus_dir=(root / corpus_rel).resolve(),
        api_host=host,
        api_port=port,
        llm=load_llm_settings(root),
    )
