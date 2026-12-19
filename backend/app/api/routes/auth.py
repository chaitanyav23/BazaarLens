# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Authentication, session lifecycle, and CSRF-rotation REST endpoints."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, Request, Response, status

from app.api.deps import (
    CSRF_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    LoginRateLimiter,
    api_error,
    get_app_settings,
    get_db_conn,
    get_login_rate_limiter,
    require_authenticated_session,
    require_csrf_protection,
    require_trusted_origin,
)
from app.api.schemas import (
    AuthUser,
    CsrfRotateResponse,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    MeResponse,
)
from app.core.config import Settings
from app.core.security import verify_password
from app.db.auth_repository import (
    create_session,
    get_user_for_login,
    revoke_session,
    rotate_session_csrf_token,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_auth_cookies(
    response: Response,
    settings: Settings,
    *,
    raw_session: str,
    raw_csrf: str,
) -> None:
    max_age = settings.session_ttl_hours * 3600
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_session,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        domain=settings.cookie_domain,
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=raw_csrf,
        max_age=max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        domain=settings.cookie_domain,
        path="/",
    )


def _set_csrf_cookie(response: Response, settings: Settings, *, raw_csrf: str) -> None:
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=raw_csrf,
        max_age=settings.session_ttl_hours * 3600,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        domain=settings.cookie_domain,
        path="/",
    )


def _set_no_store_headers(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


def _clear_auth_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        domain=settings.cookie_domain,
        secure=settings.cookie_secure,
        httponly=True,
        samesite=settings.cookie_samesite,
    )
    response.delete_cookie(
        key=CSRF_COOKIE_NAME,
        path="/",
        domain=settings.cookie_domain,
        secure=settings.cookie_secure,
        httponly=False,
        samesite=settings.cookie_samesite,
    )


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    _origin: str = Depends(require_trusted_origin),
    settings: Settings = Depends(get_app_settings),
    conn: sqlite3.Connection = Depends(get_db_conn),
    limiter: LoginRateLimiter = Depends(get_login_rate_limiter),
) -> LoginResponse:
    client_ip = request.client.host if request.client else "unknown"
    if not limiter.check_and_record(client_ip=client_ip, username=payload.username):
        raise api_error(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "LOGIN_RATE_LIMITED",
            "Too many login attempts. Please wait a few minutes and try again.",
        )

    user = get_user_for_login(conn, payload.username)
    if (
        user is None
        or not bool(user["is_active"])
        or not verify_password(payload.password, user["password_hash"])
    ):
        raise api_error(
            status.HTTP_401_UNAUTHORIZED,
            "INVALID_CREDENTIALS",
            "Invalid username or password.",
        )

    limiter.reset_key(client_ip=client_ip, username=payload.username)
    session_meta, raw_session, raw_csrf = create_session(
        conn,
        user_id=user["user_id"],
        ttl_hours=settings.session_ttl_hours,
        user_agent=request.headers.get("user-agent"),
        client_ip=client_ip,
    )
    _set_auth_cookies(response, settings, raw_session=raw_session, raw_csrf=raw_csrf)
    _set_no_store_headers(response)
    return LoginResponse(
        user=AuthUser(
            user_id=user["user_id"],
            username=user["username"],
            display_name=user["display_name"],
            role=user["role"],
        ),
        csrf_token=raw_csrf,
        expires_at=session_meta["expires_at"],
    )


@router.post("/logout", response_model=LogoutResponse)
def logout(
    response: Response,
    settings: Settings = Depends(get_app_settings),
    conn: sqlite3.Connection = Depends(get_db_conn),
    session: dict[str, Any] = Depends(require_csrf_protection),
) -> LogoutResponse:
    revoke_session(conn, session_id=session["session_id"])
    _clear_auth_cookies(response, settings)
    _set_no_store_headers(response)
    return LogoutResponse()


@router.get("/me", response_model=MeResponse)
def me(
    response: Response,
    session: dict[str, Any] = Depends(require_authenticated_session),
) -> MeResponse:
    _set_no_store_headers(response)
    return MeResponse(
        user=AuthUser(
            user_id=session["user_id"],
            username=session["username"],
            display_name=session["display_name"],
            role=session["role"],
        ),
        session_id=session["session_id"],
        expires_at=session["expires_at"],
    )


@router.post("/csrf/rotate", response_model=CsrfRotateResponse)
def rotate_csrf(
    response: Response,
    _origin: str = Depends(require_trusted_origin),
    settings: Settings = Depends(get_app_settings),
    conn: sqlite3.Connection = Depends(get_db_conn),
    session: dict[str, Any] = Depends(require_authenticated_session),
) -> CsrfRotateResponse:
    raw_csrf = rotate_session_csrf_token(conn, session_id=session["session_id"])
    _set_csrf_cookie(response, settings, raw_csrf=raw_csrf)
    _set_no_store_headers(response)
    return CsrfRotateResponse(csrf_token=raw_csrf)
