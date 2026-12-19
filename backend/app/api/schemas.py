# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Typed Pydantic request/response schemas for the T3 FastAPI REST API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=128)
    password: str = Field(min_length=1, max_length=512)


class AuthUser(BaseModel):
    user_id: str
    username: str
    display_name: str
    role: Literal["ADMIN", "ANALYST", "VIEWER"]


class LoginResponse(BaseModel):
    user: AuthUser
    csrf_token: str
    expires_at: str


class MeResponse(BaseModel):
    user: AuthUser
    session_id: str
    expires_at: str


class CsrfRotateResponse(BaseModel):
    csrf_token: str


class LogoutResponse(BaseModel):
    status: Literal["logged_out"] = "logged_out"


class CompanySummary(BaseModel):
    company_id: str
    legal_name: str
    nse_symbol: str | None = None
    bse_scrip_code: str | None = None
    isin: str | None = None
    sector: str | None = None
    fy_end_month: int
    default_reporting_basis: Literal["CONSOLIDATED", "STANDALONE"]
    available_periods: list[str] = Field(default_factory=list)
    extracted_documents_count: int = 0
    quarantined_documents_count: int = 0


class CompaniesListResponse(BaseModel):
    companies: list[CompanySummary]


class SourceDocumentSummary(BaseModel):
    document_id: str
    company_id: str
    source_organisation: str
    source_url: str
    original_filename: str
    document_type: str
    published_at: str
    financial_year: str
    reporting_period: str
    reporting_basis_scope: str
    document_version: str
    page_count: int
    ingestion_status: str
    lifecycle_status: str


class DocumentsListResponse(BaseModel):
    company_id: str
    documents: list[SourceDocumentSummary]


class CreateResearchRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: str = Field(min_length=1, max_length=128)
    query_text: str = Field(min_length=3, max_length=1000)
    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"] = "CONSOLIDATED"
    focus_period: str | None = Field(default=None, max_length=32)
    execution_mode: Literal["LLM_SYNTHESIS", "DETERMINISTIC_ONLY"] = "LLM_SYNTHESIS"


class PdfReference(BaseModel):
    document_id: str
    original_filename: str
    page_number: int
    page_count: int
    section_role: str | None = None
    section_heading: str | None = None
    verbatim_quote: str | None = None
    bbox: list[float] | None = None
    label: str
    source_organisation: str | None = None
    source_url: str | None = None
    published_at: str | None = None
    document_lifecycle_status: str = "ACTIVE"
    pdf_url: str
    page_render_url: str


class CalculationInputDetail(BaseModel):
    input_role: str
    fact_id: str
    metric_code: str
    reporting_period: str
    accounting_standard: str
    display_value_crores: str
    document_id: str
    original_filename: str
    page_number: int


class CalculationDetail(BaseModel):
    calc_id: str
    calc_metric_code: str
    formula_lineage_id: str | None = None
    formula_version: str
    calc_revision: int
    lifecycle_status: str
    accounting_basis: str
    reporting_period: str
    comparison_period: str | None = None
    formula_expression: str
    metric_definition_note: str
    computation_status: str
    output_value: str | None = None
    output_unit: str
    inputs: list[CalculationInputDetail] = Field(default_factory=list)


class FactDetail(BaseModel):
    fact_id: str
    metric_code: str
    source_metric_label: str
    reporting_period: str
    accounting_standard: str
    reporting_basis: str
    raw_value_text: str
    raw_unit: str
    display_value_crores: str
    validation_status: str


class HydratedEvidenceLink(BaseModel):
    link_id: str
    anchor_type: Literal["FINANCIAL_FACT", "CALCULATED_METRIC", "EVIDENCE_SPAN"]
    support_role: str
    basis_match_status: str
    span_id: str | None = None
    fact_id: str | None = None
    calc_id: str | None = None
    fact_detail: FactDetail | None = None
    calculation_detail: CalculationDetail | None = None
    pdf_references: list[PdfReference] = Field(default_factory=list)


class HydratedReferencedNumber(BaseModel):
    anchor_id: str
    label: str
    value_text: str
    unit: str
    reporting_period: str


class HydratedClaim(BaseModel):
    claim_id: str
    brief_section: str
    display_order: int
    epistemic_class: str
    fact_attribution_kind: str | None = None
    narrative_verdict: str | None = None
    verdict_provenance: str | None = None
    claim_text: str
    deterministic_check_status: str
    semantic_review_status: str
    referenced_numbers: list[HydratedReferencedNumber] = Field(default_factory=list)
    evidence_gap_type: str | None = None
    verification_notes: str | None = None
    evidence_links: list[HydratedEvidenceLink] = Field(default_factory=list)


class ClaimCounts(BaseModel):
    total: int
    passed: int
    downgraded: int
    rejected_policy: int


class RunCorpusCoverage(BaseModel):
    total_registered_documents: int
    extracted_documents_count: int
    quarantined_documents_count: int
    covered_reporting_periods: list[str] = Field(default_factory=list)


class ResearchRunDetailResponse(BaseModel):
    run_id: str
    company_id: str
    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"]
    focus_period: str
    query_text: str
    execution_mode: str
    prompt_version: str
    selected_doc_ids: list[str]
    llm_provider: str
    llm_model_id: str
    run_status: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None
    error_summary: str | None = None
    created_at: str
    counts: ClaimCounts
    corpus_coverage: RunCorpusCoverage
    claims: list[HydratedClaim] = Field(default_factory=list)


class ResearchRunSummaryItem(BaseModel):
    run_id: str
    company_id: str
    reporting_basis: str
    focus_period: str
    query_text: str
    execution_mode: str
    prompt_version: str
    llm_provider: str
    llm_model_id: str
    run_status: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None
    error_summary: str | None = None
    created_at: str
    claims_count: int = 0


class ResearchRunsListResponse(BaseModel):
    company_id: str
    runs: list[ResearchRunSummaryItem]


class FinancialsPayloadResponse(BaseModel):
    company_id: str
    reporting_basis: str
    data: dict[str, Any]
