# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Bazaar Lens FastAPI application factory and router wiring (T3)."""

from __future__ import annotations

import logging
import sqlite3

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import __version__
from app.api.deps import LoginRateLimiter, ResearchExecutionGuard
from app.api.routes import auth, companies, documents, research
from app.core.config import Settings, load_settings

logger = logging.getLogger("bazaar_lens.api")

_DEV_DOC_PATHS = frozenset({"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"})


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or load_settings()
    is_prod = resolved_settings.environment == "production"

    application = FastAPI(
        title="Bazaar Lens Prototype API",
        version=__version__,
        description=(
            "Evidence-first document intelligence and factual equity research support "
            "for Indian listed corporations (Proprietary Prototype — All Rights Reserved)."
        ),
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
    )
    application.state.settings = resolved_settings
    application.state.login_rate_limiter = LoginRateLimiter()
    application.state.research_guard = ResearchExecutionGuard(
        max_runs_per_window=resolved_settings.research_rate_limit_max,
        window_seconds=resolved_settings.research_rate_limit_window_seconds,
        max_concurrency=resolved_settings.research_max_concurrency,
    )

    @application.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        if is_prod or request.url.path not in _DEV_DOC_PATHS:
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'none'; frame-ancestors 'none'",
            )
        if is_prod:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response

    application.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(resolved_settings.trusted_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
        max_age=600,
    )

    @application.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        if isinstance(exc.detail, dict) and "error" in exc.detail:
            return JSONResponse(status_code=exc.status_code, content=exc.detail, headers=exc.headers)
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": f"HTTP_{exc.status_code}", "message": str(exc.detail)}},
            headers=exc.headers,
        )

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(p) for p in first.get("loc", ()))
        msg = first.get("msg", "Invalid request payload.")
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": {
                    "code": "REQUEST_VALIDATION_ERROR",
                    "message": f"Invalid field '{loc}': {msg}" if loc else msg,
                }
            },
        )

    @application.exception_handler(sqlite3.Error)
    async def sqlite_exception_handler(_request: Request, exc: sqlite3.Error) -> JSONResponse:
        logger.error("Database error (%s)", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": "DATABASE_ERROR",
                    "message": "A database error occurred while processing the request.",
                }
            },
        )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.error("Unhandled API error (%s)", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": "An unexpected server error occurred.",
                }
            },
        )

    @application.get("/api/v1/health")
    def health_check() -> dict[str, str]:
        return {
            "status": "ok",
            "service": "bazaar-lens-backend",
            "version": __version__,
            "milestone": "T3",
        }

    application.include_router(auth.router, prefix="/api/v1")
    application.include_router(companies.router, prefix="/api/v1")
    application.include_router(research.router, prefix="/api/v1")
    application.include_router(documents.router, prefix="/api/v1")
    return application


app = create_app()
