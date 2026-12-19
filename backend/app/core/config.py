# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Local application and LLM configuration loaders for Bazaar Lens."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from app.core.security import parse_trusted_origins

DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_LOOPBACK_TRUSTED_ORIGINS = "http://127.0.0.1:3000,http://localhost:3000"
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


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


def resolve_app_root(
    explicit_root: Path | None = None,
    *,
    env: dict[str, str] | os._Environ[str] | None = None,
) -> Path:
    """Resolve repo/application root safely for monorepo and container layouts.

    Priority:
    1. Explicit ``explicit_root`` argument.
    2. ``BL_APP_ROOT`` environment variable.
    3. ``backend/`` package parent (``parents[2]``), stepping up one level ONLY when
       ``pkg_parent.name == 'backend'`` and repo markers exist alongside it.
    """
    if explicit_root is not None:
        return explicit_root.resolve()
    source_env = os.environ if env is None else env
    raw_env_root = source_env.get("BL_APP_ROOT")
    if raw_env_root is not None and raw_env_root.strip():
        return Path(raw_env_root.strip()).resolve()

    pkg_parent = Path(__file__).resolve().parents[2]
    if pkg_parent.name == "backend":
        repo_candidate = pkg_parent.parent
        if any((repo_candidate / marker).exists() for marker in (".git", ".env.example", "data")):
            return repo_candidate
    return pkg_parent


@dataclass(frozen=True)
class Settings:
    sqlite_db_path: Path
    corpus_dir: Path
    app_root: Path = field(default_factory=resolve_app_root)
    environment: Literal["development", "production"] = "development"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    trusted_origins: frozenset[str] = field(
        default_factory=lambda: parse_trusted_origins(DEFAULT_LOOPBACK_TRUSTED_ORIGINS)
    )
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    cookie_domain: str | None = None
    session_ttl_hours: int = 12
    research_rate_limit_max: int = 5
    research_rate_limit_window_seconds: int = 600
    research_max_concurrency: int = 1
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
    root = resolve_app_root(repo_root, env=env)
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


def _parse_bool(raw: str | None, *, default: bool) -> bool:
    if raw is None:
        return default
    low = raw.strip().lower()
    if low in {"1", "true", "yes", "on"}:
        return True
    if low in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Invalid boolean setting value: {raw!r}")


def load_settings(repo_root: Path | None = None) -> Settings:
    root = resolve_app_root(repo_root)
    dotenv_values = parse_dotenv_file(root / ".env")
    env_raw = (_resolve_setting("BL_ENV", dotenv_values) or "development").lower()
    if env_raw not in {"development", "production"}:
        raise ValueError(f"BL_ENV must be 'development' or 'production'; got {env_raw!r}")
    environment: Literal["development", "production"] = env_raw  # type: ignore[assignment]

    db_rel = _resolve_setting("BL_SQLITE_DB_PATH", dotenv_values) or "data/processed/bazaar_lens.sqlite3"
    corpus_rel = _resolve_setting("BL_CORPUS_DIR", dotenv_values) or "data/processed/corpus"
    host = _resolve_setting("BL_API_HOST", dotenv_values) or "127.0.0.1"
    port_raw = _resolve_setting("BL_API_PORT", dotenv_values)
    port = int(port_raw) if port_raw else 8000

    is_loopback = host.strip().lower() in _LOOPBACK_HOSTS
    origins_raw = _resolve_setting("BL_TRUSTED_ORIGINS", dotenv_values)
    if origins_raw is None:
        origins_raw = DEFAULT_LOOPBACK_TRUSTED_ORIGINS
    trusted_origins = parse_trusted_origins(origins_raw)

    cookie_secure_raw = _resolve_setting("BL_COOKIE_SECURE", dotenv_values)
    cookie_secure = _parse_bool(cookie_secure_raw, default=(environment == "production" or not is_loopback))

    samesite_raw = (_resolve_setting("BL_COOKIE_SAMESITE", dotenv_values) or "lax").lower()
    if samesite_raw not in {"lax", "strict", "none"}:
        raise ValueError(
            f"BL_COOKIE_SAMESITE must be 'lax', 'strict', or 'none'; got {samesite_raw!r}"
        )
    if samesite_raw == "none" and not cookie_secure:
        raise ValueError("BL_COOKIE_SAMESITE='none' requires BL_COOKIE_SECURE=true.")
    cookie_samesite: Literal["lax", "strict", "none"] = samesite_raw  # type: ignore[assignment]

    cookie_domain = _resolve_setting("BL_COOKIE_DOMAIN", dotenv_values) or None
    ttl_raw = _resolve_setting("BL_SESSION_TTL_HOURS", dotenv_values)
    session_ttl_hours = int(ttl_raw) if ttl_raw else 12
    if session_ttl_hours < 1 or session_ttl_hours > 168:
        raise ValueError(
            f"BL_SESSION_TTL_HOURS must be between 1 and 168; got {session_ttl_hours}"
        )

    rate_max_raw = _resolve_setting("BL_RESEARCH_RATE_LIMIT_MAX", dotenv_values)
    rate_win_raw = _resolve_setting("BL_RESEARCH_RATE_LIMIT_WINDOW_SECONDS", dotenv_values)
    max_conc_raw = _resolve_setting("BL_RESEARCH_MAX_CONCURRENCY", dotenv_values)
    research_rate_limit_max = int(rate_max_raw) if rate_max_raw else 5
    research_rate_limit_window_seconds = int(rate_win_raw) if rate_win_raw else 600
    research_max_concurrency = int(max_conc_raw) if max_conc_raw else 1
    if research_rate_limit_max < 1:
        raise ValueError("BL_RESEARCH_RATE_LIMIT_MAX must be >= 1.")
    if research_rate_limit_window_seconds < 10:
        raise ValueError("BL_RESEARCH_RATE_LIMIT_WINDOW_SECONDS must be >= 10.")
    if research_max_concurrency < 1:
        raise ValueError("BL_RESEARCH_MAX_CONCURRENCY must be >= 1.")

    return Settings(
        sqlite_db_path=(root / db_rel).resolve(),
        corpus_dir=(root / corpus_rel).resolve(),
        app_root=root,
        environment=environment,
        api_host=host,
        api_port=port,
        trusted_origins=trusted_origins,
        cookie_secure=cookie_secure,
        cookie_samesite=cookie_samesite,
        cookie_domain=cookie_domain,
        session_ttl_hours=session_ttl_hours,
        research_rate_limit_max=research_rate_limit_max,
        research_rate_limit_window_seconds=research_rate_limit_window_seconds,
        research_max_concurrency=research_max_concurrency,
        llm=load_llm_settings(root),
    )
