# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""FastAPI dependencies for SQLite connections, auth sessions, CSRF protection, and rate limiting."""

from __future__ import annotations

import math
import sqlite3
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from typing import Any, Callable, Generator, Iterator

from fastapi import Depends, HTTPException, Request, status

from app.core.config import Settings
from app.core.security import (
    CSRFOriginError,
    validate_csrf_origin,
    verify_csrf_double_submit,
)
from app.db.auth_repository import get_active_session_by_token
from app.db.connection import open_connection
from app.llm.protocol import LLMProvider

SESSION_COOKIE_NAME = "bl_session"
CSRF_COOKIE_NAME = "bl_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"


class LoginRateLimiter:
    """In-memory sliding-window rate limiter keyed by (client_ip, username)."""

    def __init__(self, *, max_attempts: int = 10, window_seconds: int = 300) -> None:
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds
        self._events: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check_and_record(self, *, client_ip: str, username: str) -> bool:
        now = time.monotonic()
        cutoff = now - self._window_seconds
        key = (client_ip.strip() or "unknown", username.strip().lower() or "unknown")
        with self._lock:
            bucket = self._events[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self._max_attempts:
                return False
            bucket.append(now)
            return True

    def reset_key(self, *, client_ip: str, username: str) -> None:
        key = (client_ip.strip() or "unknown", username.strip().lower() or "unknown")
        with self._lock:
            self._events.pop(key, None)


class ResearchExecutionGuard:
    """In-memory per-user sliding-window limiter + concurrency semaphore for LLM runs.

    Designed for initial single-instance, single-worker SQLite deployment only.
    Edge/WAF rate limiting is additionally required for public exposure.
    """

    def __init__(
        self,
        *,
        max_runs_per_window: int = 5,
        window_seconds: int = 600,
        max_concurrency: int = 1,
    ) -> None:
        self._max_runs_per_window = max_runs_per_window
        self._window_seconds = window_seconds
        self._max_concurrency = max_concurrency
        self._semaphore = threading.BoundedSemaphore(max_concurrency)
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    @contextmanager
    def llm_execution_slot(self, *, user_id: str) -> Iterator[None]:
        """Acquire concurrency capacity and consume one user rate-limit slot safely."""
        acquired = self._semaphore.acquire(blocking=False)
        if not acquired:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "error": {
                        "code": "RESEARCH_CONCURRENCY_LIMIT",
                        "message": "Another research synthesis request is currently running. Please retry shortly.",
                    }
                },
                headers={"Retry-After": "15"},
            )
        try:
            now = time.monotonic()
            cutoff = now - self._window_seconds
            key = user_id.strip() or "unknown"
            with self._lock:
                bucket = self._events[key]
                while bucket and bucket[0] < cutoff:
                    bucket.popleft()
                if len(bucket) >= self._max_runs_per_window:
                    retry_after = max(1, math.ceil(self._window_seconds - (now - bucket[0])))
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail={
                            "error": {
                                "code": "RESEARCH_RATE_LIMITED",
                                "message": (
                                    f"LLM research limit reached ({self._max_runs_per_window} runs "
                                    f"per {self._window_seconds // 60} minutes). Please wait before retrying."
                                ),
                            }
                        },
                        headers={"Retry-After": str(retry_after)},
                    )
                bucket.append(now)
            yield
        finally:
            self._semaphore.release()


def get_research_guard(request: Request) -> ResearchExecutionGuard:
    return request.app.state.research_guard


def api_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": code, "message": message}},
    )


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_login_rate_limiter(request: Request) -> LoginRateLimiter:
    return request.app.state.login_rate_limiter


def get_llm_provider_override() -> LLMProvider | None:
    """Dependency returning optional LLMProvider override (tests override via dependency_overrides)."""
    return None


def get_db_conn(
    settings: Settings = Depends(get_app_settings),
) -> Generator[sqlite3.Connection, None, None]:
    conn = open_connection(settings.sqlite_db_path)
    try:
        yield conn
    finally:
        conn.close()


def require_trusted_origin(
    request: Request,
    settings: Settings = Depends(get_app_settings),
) -> str:
    try:
        return validate_csrf_origin(
            origin_header=request.headers.get("origin"),
            referer_header=request.headers.get("referer"),
            trusted_origins=settings.trusted_origins,
        )
    except CSRFOriginError as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, "CSRF_ORIGIN_REJECTED", str(exc)) from exc


def require_authenticated_session(
    request: Request,
    conn: sqlite3.Connection = Depends(get_db_conn),
) -> dict[str, Any]:
    raw_token = request.cookies.get(SESSION_COOKIE_NAME)
    if not raw_token:
        raise api_error(
            status.HTTP_401_UNAUTHORIZED,
            "AUTH_REQUIRED",
            "Authentication required. Please sign in.",
        )
    session = get_active_session_by_token(conn, raw_token, touch=True)
    if session is None:
        raise api_error(
            status.HTTP_401_UNAUTHORIZED,
            "SESSION_INVALID",
            "Session is invalid, expired, or revoked. Please sign in again.",
        )
    return session


def require_csrf_protection(
    request: Request,
    _origin: str = Depends(require_trusted_origin),
    session: dict[str, Any] = Depends(require_authenticated_session),
) -> dict[str, Any]:
    presented_header = request.headers.get(CSRF_HEADER_NAME)
    presented_cookie = request.cookies.get(CSRF_COOKIE_NAME)
    if not verify_csrf_double_submit(
        stored_csrf_token_sha256=session["csrf_token_sha256"],
        presented_csrf_header=presented_header,
        presented_csrf_cookie=presented_cookie,
    ):
        raise api_error(
            status.HTTP_403_FORBIDDEN,
            "CSRF_TOKEN_INVALID",
            "Missing or invalid X-CSRF-Token header.",
        )
    return session


def require_roles(*allowed_roles: str) -> Callable[..., dict[str, Any]]:
    allowed = frozenset(r.upper() for r in allowed_roles)

    def _checker(session: dict[str, Any] = Depends(require_authenticated_session)) -> dict[str, Any]:
        if str(session["role"]).upper() not in allowed:
            raise api_error(
                status.HTTP_403_FORBIDDEN,
                "INSUFFICIENT_ROLE",
                f"This operation requires one of roles: {sorted(allowed)}.",
            )
        return session

    return _checker
