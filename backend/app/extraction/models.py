# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Structured data models for BL-03 extraction results, warnings, and unresolved cases."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.section_classification import BundledSectionRole
from app.core.units import RawMonetaryUnit
from app.ingestion.triage import DocumentTriageReport


@dataclass(frozen=True)
class RoutedStatementPage:
    page_number: int
    statement_title: str
    accounting_standard: str  # 'IFRS_INR' or 'IND_AS'
    reporting_basis: str      # 'CONSOLIDATED' or 'STANDALONE'
    section_role: BundledSectionRole = BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT


@dataclass(frozen=True)
class RoutedCommentaryPage:
    page_number: int
    section_role: BundledSectionRole
    section_heading: str


@dataclass(frozen=True)
class PageRoutingResult:
    statement_pages: tuple[RoutedStatementPage, ...]
    commentary_pages: tuple[RoutedCommentaryPage, ...]
    skipped_scanned_candidate_pages: tuple[int, ...] = ()


@dataclass(frozen=True)
class PeriodColumnSpec:
    col_index: int
    x_center: float
    x_min: float
    x_max: float
    raw_column_heading: str
    financial_year: str | None
    reporting_period: str | None
    period_type: str | None    # 'Q', 'FY', or 'H' (skipped from financial_facts in v0.1)
    period_end: str | None     # ISO-8601 date e.g. '2026-09-30'
    in_v01_scope: bool


@dataclass(frozen=True)
class ExtractedFactRecord:
    fact_id: str
    span_id: str
    document_id: str
    page_number: int
    accounting_standard: str
    reporting_basis: str
    metric_code: str
    source_metric_label: str
    raw_column_heading: str
    financial_year: str
    reporting_period: str
    period_type: str
    period_end: str
    raw_value_text: str
    raw_unit: RawMonetaryUnit
    currency: str
    verbatim_row_quote: str
    bbox: tuple[float, float, float, float] | None
    table_row_idx: int
    table_col_idx: int
    extraction_method: str
    validation_status: str
    validation_notes: str | None = None
    pymupdf_value: str | None = None
    pdfplumber_value: str | None = None


@dataclass(frozen=True)
class ExtractedCommentarySpan:
    span_id: str
    document_id: str
    page_number: int
    span_kind: str
    section_role: BundledSectionRole
    section_heading: str
    verbatim_quote: str
    bbox: tuple[float, float, float, float] | None
    extraction_method: str


@dataclass(frozen=True)
class ExtractionWarning:
    doc_id: str
    page_number: int | None
    code: str
    message: str


@dataclass(frozen=True)
class UnresolvedExtractionCase:
    doc_id: str
    page_number: int
    row_label: str
    column_heading: str
    reason: str
    pymupdf_value: str | None = None
    pdfplumber_value: str | None = None


@dataclass
class DocumentExtractionReport:
    doc_id: str
    was_duplicate: bool
    ingestion_status: str
    triage: DocumentTriageReport
    routed_statement_pages: list[RoutedStatementPage] = field(default_factory=list)
    routed_commentary_pages: list[RoutedCommentaryPage] = field(default_factory=list)
    extracted_facts: list[ExtractedFactRecord] = field(default_factory=list)
    extracted_commentary_spans: list[ExtractedCommentarySpan] = field(default_factory=list)
    persisted_span_count: int = 0
    persisted_fact_count: int = 0
    warnings: list[ExtractionWarning] = field(default_factory=list)
    unresolved_cases: list[UnresolvedExtractionCase] = field(default_factory=list)


@dataclass
class InfosysCorpusExtractionReport:
    documents_processed: int
    documents_quarantined: int
    documents_skipped_duplicate: int
    total_persisted_spans: int
    total_persisted_facts: int
    document_reports: list[DocumentExtractionReport] = field(default_factory=list)
