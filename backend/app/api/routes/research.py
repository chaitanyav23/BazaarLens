# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Research workflow execution and history REST endpoints wrapping frozen T2 service."""

from __future__ import annotations

import sqlite3
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import (
    ResearchExecutionGuard,
    api_error,
    get_app_settings,
    get_db_conn,
    get_llm_provider_override,
    get_research_guard,
    require_authenticated_session,
    require_csrf_protection,
    require_roles,
)
from app.core.config import Settings
from app.api.queries import (
    get_company,
    hydrate_research_run_detail,
    list_research_runs_with_counts,
)
from app.api.schemas import (
    CreateResearchRunRequest,
    ResearchRunDetailResponse,
    ResearchRunsListResponse,
    ResearchRunSummaryItem,
)
from app.llm.protocol import LLMProvider
from app.research.schemas import ResearchRunRequest
from app.research.service import run_research_workflow

router = APIRouter(prefix="/research", tags=["research"])


@router.post("/runs", response_model=ResearchRunDetailResponse)
def create_research_run(
    payload: CreateResearchRunRequest,
    settings: Settings = Depends(get_app_settings),
    conn: sqlite3.Connection = Depends(get_db_conn),
    session: dict[str, Any] = Depends(require_csrf_protection),
    _role_ok: dict[str, Any] = Depends(require_roles("ADMIN", "ANALYST")),
    research_guard: ResearchExecutionGuard = Depends(get_research_guard),
    provider_override: LLMProvider | None = Depends(get_llm_provider_override),
) -> ResearchRunDetailResponse:
    """Execute bounded T2 research workflow synchronously in FastAPI's worker threadpool."""
    if get_company(conn, payload.company_id) is None:
        raise api_error(
            status.HTTP_404_NOT_FOUND,
            "COMPANY_NOT_FOUND",
            f"Company {payload.company_id!r} not found.",
        )

    service_req = ResearchRunRequest(
        company_id=payload.company_id,
        query_text=payload.query_text.strip(),
        reporting_basis=payload.reporting_basis,
        focus_period=payload.focus_period.strip() if payload.focus_period else None,
        execution_mode=payload.execution_mode,
        initiated_by_user_id=session["user_id"],
    )
    if payload.execution_mode == "LLM_SYNTHESIS":
        with research_guard.llm_execution_slot(user_id=session["user_id"]):
            result = run_research_workflow(
                conn,
                service_req,
                provider=provider_override,
                repo_root=settings.app_root,
            )
    else:
        result = run_research_workflow(
            conn,
            service_req,
            provider=provider_override,
            repo_root=settings.app_root,
        )
    hydrated = hydrate_research_run_detail(conn, run_id=result.run_id, company_id=payload.company_id)
    if hydrated is None:
        raise api_error(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "RUN_HYDRATION_FAILED",
            "Research run persisted but could not be hydrated.",
        )
    return ResearchRunDetailResponse(**hydrated)


@router.get("/runs", response_model=ResearchRunsListResponse)
def get_research_runs(
    company_id: str = Query(min_length=1, max_length=128),
    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"] | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    _session: dict[str, Any] = Depends(require_authenticated_session),
    conn: sqlite3.Connection = Depends(get_db_conn),
) -> ResearchRunsListResponse:
    if get_company(conn, company_id) is None:
        raise api_error(
            status.HTTP_404_NOT_FOUND,
            "COMPANY_NOT_FOUND",
            f"Company {company_id!r} not found.",
        )
    runs = list_research_runs_with_counts(
        conn,
        company_id=company_id,
        reporting_basis=reporting_basis,
        limit=limit,
        offset=offset,
    )
    return ResearchRunsListResponse(
        company_id=company_id,
        runs=[ResearchRunSummaryItem(**r) for r in runs],
    )


@router.get("/runs/{run_id}", response_model=ResearchRunDetailResponse)
def get_research_run_by_id(
    run_id: str,
    _session: dict[str, Any] = Depends(require_authenticated_session),
    conn: sqlite3.Connection = Depends(get_db_conn),
) -> ResearchRunDetailResponse:
    hydrated = hydrate_research_run_detail(conn, run_id=run_id)
    if hydrated is None:
        raise api_error(
            status.HTTP_404_NOT_FOUND,
            "RESEARCH_RUN_NOT_FOUND",
            f"Research run {run_id!r} not found.",
        )
    return ResearchRunDetailResponse(**hydrated)
