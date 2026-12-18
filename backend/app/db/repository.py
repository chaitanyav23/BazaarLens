# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Minimal repository helpers for BL-02.1 persistence and SQL-filtered FTS5 retrieval."""

from __future__ import annotations

import sqlite3
from typing import Any

from app.core.section_classification import (
    BundledSectionRole,
    validate_section_classification,
)
from app.core.units import RawMonetaryUnit, normalise_monetary_value


def insert_company(
    conn: sqlite3.Connection,
    *,
    company_id: str,
    legal_name: str,
    isin: str,
    nse_symbol: str | None,
    bse_scrip_code: str | None,
    sector: str,
    fy_end_month: int = 3,
    default_reporting_basis: str = "CONSOLIDATED",
    created_at: str,
) -> None:
    conn.execute(
        """
        INSERT INTO companies (
            company_id, legal_name, isin, nse_symbol, bse_scrip_code,
            sector, fy_end_month, default_reporting_basis, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            company_id,
            legal_name,
            isin,
            nse_symbol,
            bse_scrip_code,
            sector,
            fy_end_month,
            default_reporting_basis,
            created_at,
        ),
    )


def insert_source_document(
    conn: sqlite3.Connection,
    *,
    document_id: str,
    company_id: str,
    source_organisation: str,
    source_url: str,
    original_filename: str,
    document_type: str,
    published_at: str,
    retrieved_at: str,
    financial_year: str,
    reporting_period: str,
    reporting_basis_scope: str,
    sha256_hash: str,
    storage_rel_path: str,
    page_count: int,
    ingestion_status: str = "INGESTED",
    document_version: str = "v1",
    status_notes: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO source_documents (
            document_id, company_id, source_organisation, source_url,
            original_filename, document_type, published_at, retrieved_at,
            financial_year, reporting_period, reporting_basis_scope,
            document_version, sha256_hash, storage_rel_path, page_count,
            ingestion_status, status_notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            document_id,
            company_id,
            source_organisation,
            source_url,
            original_filename,
            document_type,
            published_at,
            retrieved_at,
            financial_year,
            reporting_period,
            reporting_basis_scope,
            document_version,
            sha256_hash,
            storage_rel_path,
            page_count,
            ingestion_status,
            status_notes,
        ),
    )


def insert_classified_evidence_span(
    conn: sqlite3.Connection,
    *,
    span_id: str,
    company_id: str,
    document_id: str,
    page_number: int,
    span_kind: str,
    verbatim_quote: str,
    extraction_method: str,
    created_at: str,
    section_role: BundledSectionRole | str | None = BundledSectionRole.UNCLASSIFIED,
    section_heading: str | None = None,
    bbox_json: str | None = None,
    table_row_idx: int | None = None,
    table_col_idx: int | None = None,
) -> None:
    """Insert an evidence span with dedicated section_role and clean human section_heading."""
    doc_row = conn.execute(
        "SELECT document_id, company_id, document_type FROM source_documents WHERE document_id = ?",
        (document_id,),
    ).fetchone()

    if doc_row is None:
        # Delegate missing parent document directly to SQLite FK enforcement
        role_value = (
            BundledSectionRole.UNCLASSIFIED.value
            if section_role is None
            else str(section_role)
        )
        clean_heading = section_heading.strip() if section_heading else None
    else:
        if doc_row["company_id"] != company_id:
            raise ValueError(
                f"Span company_id {company_id!r} mismatches parent document company_id {doc_row['company_id']!r}."
            )
        classified = validate_section_classification(
            parent_document_id=doc_row["document_id"],
            span_document_id=document_id,
            parent_document_type=doc_row["document_type"],
            section_role=section_role,
            span_kind=span_kind,
            page_number=page_number,
            section_heading=section_heading,
        )
        role_value = classified.section_role.value
        clean_heading = classified.section_heading

    conn.execute(
        """
        INSERT INTO evidence_spans (
            span_id, company_id, document_id, page_number, span_kind,
            section_role, section_heading, bbox_json, table_row_idx, table_col_idx,
            verbatim_quote, extraction_method, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            span_id,
            company_id,
            document_id,
            page_number,
            span_kind,
            role_value,
            clean_heading,
            bbox_json,
            table_row_idx,
            table_col_idx,
            verbatim_quote,
            extraction_method,
            created_at,
        ),
    )


def insert_financial_fact_with_unit_normalisation(
    conn: sqlite3.Connection,
    *,
    fact_id: str,
    company_id: str,
    document_id: str,
    evidence_span_id: str,
    metric_code: str,
    source_metric_label: str,
    accounting_standard: str,
    reporting_basis: str,
    financial_year: str,
    reporting_period: str,
    period_type: str,
    period_end: str,
    raw_value_text: str,
    raw_unit: RawMonetaryUnit | str,
    extraction_method: str,
    validation_status: str,
    created_at: str,
    currency: str = "INR",
    validation_notes: str | None = None,
) -> None:
    """Normalise monetary unit deterministically to INR while preserving raw text, unit, and accounting standard."""
    norm = normalise_monetary_value(
        raw_value_text=raw_value_text,
        raw_unit=raw_unit,
        currency=currency,
    )
    conn.execute(
        """
        INSERT INTO financial_facts (
            fact_id, company_id, document_id, evidence_span_id,
            metric_code, source_metric_label, accounting_standard, reporting_basis,
            financial_year, reporting_period, period_type, period_end,
            raw_value_text, currency, raw_unit, scale_multiplier,
            canonical_value_inr, display_value_crores,
            extraction_method, validation_status, validation_notes, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            fact_id,
            company_id,
            document_id,
            evidence_span_id,
            metric_code,
            source_metric_label,
            accounting_standard,
            reporting_basis,
            financial_year,
            reporting_period,
            period_type,
            period_end,
            norm.raw_value_text,
            norm.currency,
            norm.raw_unit.value,
            norm.scale_multiplier,
            norm.canonical_value_inr,
            norm.display_value_crores,
            extraction_method,
            validation_status,
            validation_notes,
            created_at,
        ),
    )


def upsert_calculated_metric_with_inputs(
    conn: sqlite3.Connection,
    *,
    calc_id: str,
    company_id: str,
    reporting_basis: str,
    accounting_basis: str,
    calc_metric_code: str,
    formula_version: str,
    metric_definition_note: str,
    reporting_period: str,
    comparison_period: str | None,
    formula_expression: str,
    computation_status: str,
    output_value: str | None,
    output_unit: str,
    computed_at: str,
    inputs: list[tuple[str, str]],
) -> None:
    """Persist a deterministic calculated metric and its leaf fact inputs cleanly.

    Idempotency targets the full metric identity key:
    (company_id, reporting_basis, accounting_basis, calc_metric_code,
     formula_version, reporting_period, COALESCE(comparison_period, '')).
    """
    existing = conn.execute(
        """
        SELECT calc_id FROM calculated_metrics
        WHERE company_id = ?
          AND reporting_basis = ?
          AND accounting_basis = ?
          AND calc_metric_code = ?
          AND formula_version = ?
          AND reporting_period = ?
          AND COALESCE(comparison_period, '') = COALESCE(?, '')
        """,
        (
            company_id,
            reporting_basis,
            accounting_basis,
            calc_metric_code,
            formula_version,
            reporting_period,
            comparison_period,
        ),
    ).fetchone()

    if existing is not None:
        old_calc_id = str(existing["calc_id"])
        conn.execute(
            "DELETE FROM calculated_metric_inputs WHERE calc_id = ?",
            (old_calc_id,),
        )
        conn.execute(
            "DELETE FROM calculated_metrics WHERE calc_id = ?",
            (old_calc_id,),
        )

    conn.execute(
        """
        INSERT INTO calculated_metrics (
            calc_id, company_id, reporting_basis, accounting_basis,
            calc_metric_code, formula_version, metric_definition_note,
            reporting_period, comparison_period, formula_expression,
            computation_status, output_value, output_unit, computed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            calc_id,
            company_id,
            reporting_basis,
            accounting_basis,
            calc_metric_code,
            formula_version,
            metric_definition_note,
            reporting_period,
            comparison_period,
            formula_expression,
            computation_status,
            output_value,
            output_unit,
            computed_at,
        ),
    )

    for input_role, fact_id in inputs:
        conn.execute(
            """
            INSERT INTO calculated_metric_inputs (
                calc_id, input_role, fact_id, company_id, reporting_basis
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (calc_id, input_role, fact_id, company_id, reporting_basis),
        )


def search_evidence_spans_fts(
    conn: sqlite3.Connection,
    *,
    company_id: str,
    fts_query: str,
    section_role: BundledSectionRole | str | None = None,
    limit: int = 10,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Query `evidence_spans_fts` with BM25 ranking; section_role is filtered inside SQL prior to LIMIT/OFFSET."""
    params: list[Any] = [fts_query, company_id]
    role_clause = ""
    if section_role is not None:
        role_enum = BundledSectionRole(section_role)
        role_clause = "AND es.section_role = ?"
        params.append(role_enum.value)

    params.extend([limit, offset])

    rows = conn.execute(
        f"""
        SELECT
            es.span_id,
            es.company_id,
            es.document_id,
            sd.document_type,
            sd.source_url,
            sd.sha256_hash,
            es.page_number,
            es.span_kind,
            es.section_role,
            es.section_heading,
            es.verbatim_quote,
            bm25(evidence_spans_fts) AS bm25_score
        FROM evidence_spans_fts
        JOIN evidence_spans AS es ON es.span_rowid = evidence_spans_fts.rowid
        JOIN source_documents AS sd ON sd.document_id = es.document_id
        WHERE evidence_spans_fts MATCH ?
          AND es.company_id = ?
          {role_clause}
        ORDER BY bm25(evidence_spans_fts) ASC
        LIMIT ? OFFSET ?
        """,
        params,
    ).fetchall()

    return [dict(row) for row in rows]
