# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Typed data contracts and enums for BL-05.2 hardened FTS5 evidence retrieval."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.section_classification import BundledSectionRole, DocumentType


class HitRole(StrEnum):
    PRIMARY_HIT = "PRIMARY_HIT"
    CONTEXTUAL_NEIGHBOUR = "CONTEXTUAL_NEIGHBOUR"
    UNRELATED_OR_DIFFERENT_PARTITION = "UNRELATED_OR_DIFFERENT_PARTITION"


class DisclosureReportingScope(StrEnum):
    CONSOLIDATED = "CONSOLIDATED"
    STANDALONE = "STANDALONE"
    BOTH = "BOTH"
    GROUP_NARRATIVE = "GROUP_NARRATIVE"


class BasisMatchStatus(StrEnum):
    MATCHES_RUN_BASIS = "MATCHES_RUN_BASIS"
    CROSS_SCOPE_CONTEXT_ONLY = "CROSS_SCOPE_CONTEXT_ONLY"
    BASIS_UNSPECIFIED = "BASIS_UNSPECIFIED"


class EvidenceGapType(StrEnum):
    NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS = "NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS"
    EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE = "EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE"
    DOCUMENT_QUARANTINED_SCANNED = "DOCUMENT_QUARANTINED_SCANNED"
    METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS = "METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS"
    ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS = "ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS"


class QueryStatus(StrEnum):
    VALID = "VALID"
    EMPTY = "EMPTY"
    MALFORMED_REJECTED = "MALFORMED_REJECTED"
    NO_SEARCHABLE_TOKENS = "NO_SEARCHABLE_TOKENS"


class ParsedFTSQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raw_query: str
    status: QueryStatus
    fts5_match_expr: str | None = None
    tokens: list[str] = Field(default_factory=list)
    phrases: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error_reason: str | None = None


class DuplicateSourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    span_id: str
    span_rowid: int
    document_id: str
    original_filename: str
    document_type: str
    reporting_period: str
    published_at: str
    page_number: int
    section_role: str
    section_heading: str | None = None
    disclosure_reporting_scope: DisclosureReportingScope
    bm25_score: float


class SuppressedSpanDiagnostic(BaseModel):
    model_config = ConfigDict(extra="forbid")

    span_id: str
    span_rowid: int
    document_id: str
    page_number: int
    section_role: str
    section_heading: str | None = None
    suppression_rule_id: str
    suppression_reason: str
    bm25_score: float
    quote_preview: str


class ContextNeighbour(BaseModel):
    model_config = ConfigDict(extra="forbid")

    span_id: str
    span_rowid: int
    company_id: str
    document_id: str
    page_number: int
    section_role: str
    section_heading: str | None = None
    span_kind: str
    verbatim_quote: str
    bbox_json: str | None = None
    hit_role: HitRole = HitRole.CONTEXTUAL_NEIGHBOUR
    is_primary_hit: bool = False
    partition_rank: int
    partition_rank_delta: int
    is_immediately_adjacent_in_partition: bool
    rowid_gap: int
    bbox_vertical_gap_pts: float | None = None
    layout_caution: str | None = None
    disclosure_reporting_scope: DisclosureReportingScope
    basis_match_status: BasisMatchStatus
    can_substantiate_financial_figures: bool = False


class RetrievalHit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    span_id: str
    span_rowid: int
    company_id: str
    document_id: str
    source_organisation: str
    source_url: str
    original_filename: str
    document_type: str
    document_version: str
    published_at: str
    reporting_period: str
    financial_year: str
    page_number: int
    section_role: str
    section_heading: str | None = None
    span_kind: str
    verbatim_quote: str
    bbox_json: str | None = None
    extraction_method: str
    hit_role: HitRole = HitRole.PRIMARY_HIT
    is_primary_hit: bool = True
    bm25_score: float
    disclosure_reporting_scope: DisclosureReportingScope
    basis_match_status: BasisMatchStatus
    can_substantiate_financial_figures: bool
    partition_rank: int
    partition_size: int
    duplicate_sources: list[DuplicateSourceRef] = Field(default_factory=list)
    context_neighbours: list[ContextNeighbour] = Field(default_factory=list)


class DocumentCoverageEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    original_filename: str
    document_type: str
    reporting_period: str
    financial_year: str
    reporting_basis_scope: str
    published_at: str
    page_count: int
    ingestion_status: str
    indexed_span_count: int
    status_notes: str | None = None


class CorpusCoverage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: str
    total_registered_documents: int
    extracted_documents_count: int
    quarantined_documents_count: int
    total_indexed_spans: int
    covered_reporting_periods: list[str]
    covered_document_types: list[str]
    extracted_document_ids: list[str]
    quarantined_document_ids: list[str]
    documents: list[DocumentCoverageEntry]
    coverage_limitation_notice: str


class RetrievalAudit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bm25_weights: dict[str, float]
    raw_fts_candidates_matched: int
    cross_scope_statutory_excluded_count: int
    boilerplate_suppressed_count: int
    duplicates_collapsed_count: int
    total_eligible_hits_after_dedup: int
    returned_hits_count: int
    exclude_boilerplate: bool
    deduplicate_exact_quotes: bool
    context_window: int
    context_window_disclaimer: str
    suppressed_diagnostics: list[SuppressedSpanDiagnostic] = Field(default_factory=list)


class RetrievalSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: str
    query: str
    reporting_basis: str | None = None
    include_cross_scope_context: bool = True
    document_ids: list[str] | None = None
    document_types: list[str] | None = None
    reporting_periods: list[str] | None = None
    page_numbers: list[int] | None = None
    section_roles: list[str] | None = None
    exclude_boilerplate: bool = True
    include_suppression_diagnostics: bool = False
    deduplicate_exact_quotes: bool = True
    context_window: int = Field(default=1, ge=0, le=2)
    include_archived_documents: bool = False
    limit: int = Field(default=10, ge=1, le=50)
    offset: int = Field(default=0, ge=0)

    @field_validator("company_id")
    @classmethod
    def _validate_company_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("company_id must not be empty")
        return stripped

    @field_validator("reporting_basis")
    @classmethod
    def _validate_reporting_basis(cls, value: str | None) -> str | None:
        if value is not None and value not in {"CONSOLIDATED", "STANDALONE"}:
            raise ValueError("reporting_basis must be 'CONSOLIDATED' or 'STANDALONE'")
        return value

    @field_validator("document_types")
    @classmethod
    def _validate_document_types(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        allowed = {member.value for member in DocumentType}
        invalid = [v for v in values if v not in allowed]
        if invalid:
            raise ValueError(f"Unsupported document_types: {invalid}")
        return values

    @field_validator("section_roles")
    @classmethod
    def _validate_section_roles(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        allowed = {member.value for member in BundledSectionRole}
        invalid = [v for v in values if v not in allowed]
        if invalid:
            raise ValueError(f"Unsupported section_roles: {invalid}")
        return values

    @field_validator("page_numbers")
    @classmethod
    def _validate_page_numbers(cls, values: list[int] | None) -> list[int] | None:
        if values is None:
            return None
        for p in values:
            if isinstance(p, bool) or p < 1:
                raise ValueError(f"Invalid page number {p!r}; all page numbers must be >= 1")
        return values


class RetrievalSearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: str
    parsed_query: ParsedFTSQuery
    hits: list[RetrievalHit] = Field(default_factory=list)
    evidence_gap_type: EvidenceGapType | None = None
    evidence_gap_explanation: str | None = None
    retrieval_audit: RetrievalAudit
    corpus_coverage: CorpusCoverage
