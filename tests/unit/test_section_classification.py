# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""BL-02.1 tests for dedicated section_role, clean section_heading, and single-document provenance."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core.section_classification import (
    BundledSectionRole,
    DocumentType,
    SectionClassificationError,
    SpanKind,
    validate_section_classification,
)
from app.db.connection import init_schema, open_connection
from app.db.repository import (
    insert_classified_evidence_span,
    insert_company,
    insert_source_document,
    search_evidence_spans_fts,
)
from app.main import health_check


def test_bundled_infosys_sections_preserve_single_document_and_clean_headings(
    tmp_path: Path,
) -> None:
    conn = open_connection(tmp_path / "bundled_sections.sqlite3")
    init_schema(conn)

    insert_company(
        conn,
        company_id="comp_infy",
        legal_name="Infosys Limited",
        isin="INE009A01021",
        nse_symbol="INFY",
        bse_scrip_code="500209",
        sector="Information Technology",
        created_at="2026-12-17T15:30:00Z",
    )

    parent_doc_id = "INFY-Q2-FY27-OUTCOME"
    parent_sha = "65e459d2b8bc4ed1e754d15250e209f68db29d06e0b98593c7a023d29b6ef151"
    insert_source_document(
        conn,
        document_id=parent_doc_id,
        company_id="comp_infy",
        source_organisation="NSE",
        source_url="https://nsearchives.nseindia.com/corporate/Infosys_23102026160704_BM_Outcome_Oct232026_1.pdf",
        original_filename="Infosys_23102026160704_BM_Outcome_Oct232026_1.pdf",
        document_type="QUARTERLY_FINANCIAL_RESULTS",
        published_at="2026-10-23",
        retrieved_at="2026-12-17T14:53:08Z",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        reporting_basis_scope="BOTH",
        sha256_hash=parent_sha,
        storage_rel_path="data/processed/corpus/infosys/Infosys_23102026160704_BM_Outcome_Oct232026_1.pdf",
        page_count=195,
        ingestion_status="EXTRACTED",
    )

    insert_classified_evidence_span(
        conn,
        span_id="span_infy_factsheet_p5",
        company_id="comp_infy",
        document_id=parent_doc_id,
        page_number=5,
        span_kind="TABLE_ROW",
        section_role=BundledSectionRole.BUNDLED_FACT_SHEET,
        section_heading="Fact Sheet — Consolidated Financial Data",
        verbatim_quote="Operating margin (%) Q2 FY27 21.0%",
        extraction_method="pymupdf-text-v1",
        created_at="2026-12-17T15:35:00Z",
    )
    insert_classified_evidence_span(
        conn,
        span_id="span_infy_press_p26",
        company_id="comp_infy",
        document_id=parent_doc_id,
        page_number=26,
        span_kind="COMMENTARY_BLOCK",
        section_role=BundledSectionRole.BUNDLED_PRESS_RELEASE,
        section_heading="IFRS – INR Press Release",
        verbatim_quote="Our strong large deal TCV of $5.2 billion and margin resilience reflect client trust.",
        extraction_method="pymupdf-text-v1",
        created_at="2026-12-17T15:35:00Z",
    )
    insert_classified_evidence_span(
        conn,
        span_id="span_infy_indas_p162",
        company_id="comp_infy",
        document_id=parent_doc_id,
        page_number=162,
        span_kind="TABLE_ROW",
        section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
        section_heading="Condensed Consolidated Statement of Profit and Loss",
        verbatim_quote="Revenue from operations 2.16 49,244 44,490",
        extraction_method="pdfplumber-text-v1",
        created_at="2026-12-17T15:35:00Z",
    )

    # Exactly ONE source_documents row exists; headings contain zero embedded [ROLE] prefixes
    assert conn.execute("SELECT COUNT(*) FROM source_documents").fetchone()[0] == 1

    raw_row = conn.execute(
        "SELECT section_role, section_heading FROM evidence_spans WHERE span_id = 'span_infy_press_p26'"
    ).fetchone()
    assert raw_row["section_role"] == "BUNDLED_PRESS_RELEASE"
    assert raw_row["section_heading"] == "IFRS – INR Press Release"
    assert not raw_row["section_heading"].startswith("[")

    press_hits = search_evidence_spans_fts(
        conn,
        company_id="comp_infy",
        fts_query="margin",
        section_role=BundledSectionRole.BUNDLED_PRESS_RELEASE,
    )
    assert len(press_hits) == 1
    assert press_hits[0]["span_id"] == "span_infy_press_p26"
    assert press_hits[0]["document_id"] == parent_doc_id
    assert press_hits[0]["sha256_hash"] == parent_sha
    assert press_hits[0]["section_heading"] == "IFRS – INR Press Release"

    # Artificial standalone PRESS_RELEASE document_type remains rejected by SQLite CHECK
    with pytest.raises(sqlite3.IntegrityError):
        insert_source_document(
            conn,
            document_id="INFY-Q2-FY27-SYNTHETIC-PR",
            company_id="comp_infy",
            source_organisation="NSE",
            source_url="https://nsearchives.nseindia.com/corporate/synthetic.pdf",
            original_filename="synthetic.pdf",
            document_type="PRESS_RELEASE",
            published_at="2026-10-23",
            retrieved_at="2026-12-17T15:36:00Z",
            financial_year="FY2027",
            reporting_period="FY2027-Q2",
            reporting_basis_scope="NARRATIVE",
            sha256_hash="1" * 64,
            storage_rel_path="data/processed/synthetic.pdf",
            page_count=8,
        )

    conn.close()


def test_unknown_section_defaults_to_unclassified_not_statutory_and_rejects_bad_roles(
    tmp_path: Path,
) -> None:
    conn = open_connection(tmp_path / "unclassified_default.sqlite3")
    init_schema(conn)

    insert_company(
        conn,
        company_id="comp_infy",
        legal_name="Infosys Limited",
        isin="INE009A01021",
        nse_symbol="INFY",
        bse_scrip_code="500209",
        sector="Information Technology",
        created_at="2026-12-17T15:30:00Z",
    )
    insert_source_document(
        conn,
        document_id="doc_infy",
        company_id="comp_infy",
        source_organisation="NSE",
        source_url="https://nsearchives.nseindia.com/corporate/sample.pdf",
        original_filename="sample.pdf",
        document_type="QUARTERLY_FINANCIAL_RESULTS",
        published_at="2026-10-23",
        retrieved_at="2026-12-17T14:53:08Z",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        reporting_basis_scope="BOTH",
        sha256_hash="a" * 64,
        storage_rel_path="data/processed/sample.pdf",
        page_count=10,
    )

    # 1. Repository default when section_role is omitted
    insert_classified_evidence_span(
        conn,
        span_id="span_repo_default",
        company_id="comp_infy",
        document_id="doc_infy",
        page_number=2,
        span_kind="COMMENTARY_BLOCK",
        section_heading="Cover Letter Allotment Note",
        verbatim_quote="Allotted 15,578 equity shares.",
        extraction_method="pymupdf-text-v1",
        created_at="2026-12-17T16:15:00Z",
    )
    row_repo = conn.execute(
        "SELECT section_role, section_heading FROM evidence_spans WHERE span_id = 'span_repo_default'"
    ).fetchone()
    assert row_repo["section_role"] == "UNCLASSIFIED"
    assert row_repo["section_heading"] == "Cover Letter Allotment Note"

    # 2. Direct SQL INSERT omitting section_role must default to UNCLASSIFIED (never STATUTORY)
    conn.execute(
        """
        INSERT INTO evidence_spans (
            span_id, company_id, document_id, page_number, span_kind,
            section_heading, verbatim_quote, extraction_method, created_at
        ) VALUES (
            'span_sql_default', 'comp_infy', 'doc_infy', 1, 'COMMENTARY_BLOCK',
            'Unclassified Cover Page', 'To all stock exchanges', 'raw-sql', '2026-12-17T16:15:00Z'
        )
        """
    )
    row_sql = conn.execute(
        "SELECT section_role FROM evidence_spans WHERE span_id = 'span_sql_default'"
    ).fetchone()
    assert row_sql["section_role"] == "UNCLASSIFIED"

    # 3. Direct SQL INSERT with unknown section_role must fail CHECK constraint
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO evidence_spans (
                span_id, company_id, document_id, page_number, span_kind,
                section_role, verbatim_quote, extraction_method, created_at
            ) VALUES (
                'span_bad_role', 'comp_infy', 'doc_infy', 1, 'COMMENTARY_BLOCK',
                'INVENTED_ROLE', 'Bad role', 'raw-sql', '2026-12-17T16:15:00Z'
            )
            """
        )

    conn.close()


def test_synthetic_document_id_embedded_prefix_and_illegal_section_combinations_rejected() -> None:
    with pytest.raises(SectionClassificationError):
        validate_section_classification(
            parent_document_id="INFY-Q2-FY27-OUTCOME",
            span_document_id="INFY-Q2-FY27-OUTCOME::press_release",
            parent_document_type=DocumentType.QUARTERLY_FINANCIAL_RESULTS,
            section_role=BundledSectionRole.BUNDLED_PRESS_RELEASE,
            span_kind=SpanKind.COMMENTARY_BLOCK,
            page_number=25,
            section_heading="IFRS – INR Press Release",
        )

    with pytest.raises(SectionClassificationError):
        validate_section_classification(
            parent_document_id="INFY-FY26-AR",
            span_document_id="INFY-FY26-AR",
            parent_document_type=DocumentType.ANNUAL_REPORT_SECTION,
            section_role=BundledSectionRole.PRESENTATION_SLIDE,
            span_kind=SpanKind.COMMENTARY_BLOCK,
            page_number=76,
            section_heading="MD&A",
        )

    # Passing legacy '[BUNDLED_PRESS_RELEASE]' embedded prefix inside section_heading is rejected
    with pytest.raises(SectionClassificationError):
        validate_section_classification(
            parent_document_id="INFY-Q2-FY27-OUTCOME",
            span_document_id="INFY-Q2-FY27-OUTCOME",
            parent_document_type=DocumentType.QUARTERLY_FINANCIAL_RESULTS,
            section_role=BundledSectionRole.BUNDLED_PRESS_RELEASE,
            span_kind=SpanKind.COMMENTARY_BLOCK,
            page_number=25,
            section_heading="[BUNDLED_PRESS_RELEASE] IFRS – INR Press Release",
        )


def test_minimal_backend_health_scaffold() -> None:
    payload = health_check()
    assert payload["status"] == "ok"
    assert payload["milestone"] == "BL-02.1"
