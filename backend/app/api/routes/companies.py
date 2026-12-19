# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Read-only company, source-document, and deterministic-financial REST endpoints."""

from __future__ import annotations

import sqlite3
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import api_error, get_db_conn, require_authenticated_session
from app.api.queries import get_company, list_companies, list_source_documents
from app.api.schemas import (
    CompaniesListResponse,
    CompanySummary,
    DocumentsListResponse,
    FinancialsPayloadResponse,
    SourceDocumentSummary,
)
from app.retrieval.financial_models import DefinitionSelectionMode, FinancialRetrievalRequest
from app.retrieval.financial_retriever import retrieve_financial_evidence

router = APIRouter(prefix="/companies", tags=["companies"])


@router.get("", response_model=CompaniesListResponse)
def get_companies(
    _session: dict[str, Any] = Depends(require_authenticated_session),
    conn: sqlite3.Connection = Depends(get_db_conn),
) -> CompaniesListResponse:
    rows = list_companies(conn)
    return CompaniesListResponse(companies=[CompanySummary(**r) for r in rows])


@router.get("/{company_id}/documents", response_model=DocumentsListResponse)
def get_company_documents(
    company_id: str,
    _session: dict[str, Any] = Depends(require_authenticated_session),
    conn: sqlite3.Connection = Depends(get_db_conn),
) -> DocumentsListResponse:
    if get_company(conn, company_id) is None:
        raise api_error(status.HTTP_404_NOT_FOUND, "COMPANY_NOT_FOUND", f"Company {company_id!r} not found.")
    docs = list_source_documents(conn, company_id)
    return DocumentsListResponse(
        company_id=company_id,
        documents=[SourceDocumentSummary(**d) for d in docs],
    )


@router.get("/{company_id}/financials", response_model=FinancialsPayloadResponse)
def get_company_financials(
    company_id: str,
    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"] = Query(default="CONSOLIDATED"),
    reporting_period: str | None = Query(default=None, max_length=32),
    _session: dict[str, Any] = Depends(require_authenticated_session),
    conn: sqlite3.Connection = Depends(get_db_conn),
) -> FinancialsPayloadResponse:
    if get_company(conn, company_id) is None:
        raise api_error(status.HTTP_404_NOT_FOUND, "COMPANY_NOT_FOUND", f"Company {company_id!r} not found.")
    req = FinancialRetrievalRequest(
        company_id=company_id,
        reporting_basis=reporting_basis,
        reporting_periods=[reporting_period] if reporting_period else None,
        definition_selection_mode=DefinitionSelectionMode.ALL_ACTIVE,
        include_abstained_metrics=True,
        include_fact_abstentions=True,
        include_confirming_facts=True,
    )
    resp = retrieve_financial_evidence(conn, req)
    return FinancialsPayloadResponse(
        company_id=company_id,
        reporting_basis=reporting_basis,
        data=resp.model_dump(mode="json"),
    )
