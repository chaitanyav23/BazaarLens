# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""BL-02.1 tests for SQLite FTS5 sync triggers, company isolation, and SQL pre-LIMIT section_role filtering."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core.section_classification import BundledSectionRole
from app.db.connection import init_schema, open_connection
from app.db.repository import (
    insert_classified_evidence_span,
    insert_company,
    insert_source_document,
    search_evidence_spans_fts,
)


@pytest.fixture()
def seeded_fts_conn(tmp_path: Path) -> sqlite3.Connection:
    conn = open_connection(tmp_path / "fts_test.sqlite3")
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
    insert_company(
        conn,
        company_id="comp_lt",
        legal_name="Larsen & Toubro Limited",
        isin="INE018A01030",
        nse_symbol="LT",
        bse_scrip_code="500510",
        sector="Industrial Conglomerate",
        created_at="2026-12-17T15:30:00Z",
    )

    insert_source_document(
        conn,
        document_id="doc_infy_q2",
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
        sha256_hash="65e459d2b8bc4ed1e754d15250e209f68db29d06e0b98593c7a023d29b6ef151",
        storage_rel_path="data/processed/corpus/infosys/Infosys_23102026160704_BM_Outcome_Oct232026_1.pdf",
        page_count=195,
        ingestion_status="EXTRACTED",
    )
    insert_source_document(
        conn,
        document_id="doc_lt_q2_pres",
        company_id="comp_lt",
        source_organisation="COMPANY_IR",
        source_url="https://investors.larsentoubro.com/upload/AnalystPres/FY2027AnalystPresL&T Q2 FY27 Analyst Presentation.pdf",
        original_filename="FY2027AnalystPresLandT_Q2_FY27_Analyst_Presentation.pdf",
        document_type="INVESTOR_PRESENTATION",
        published_at="2026-10-27",
        retrieved_at="2026-12-17T14:54:35Z",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        reporting_basis_scope="CONSOLIDATED",
        sha256_hash="635127964c82e4e2be910ef0735aff4df87fa997f86882aece05779317ce3950",
        storage_rel_path="data/processed/corpus/larsen_toubro/FY2027AnalystPresLandT_Q2_FY27_Analyst_Presentation.pdf",
        page_count=35,
        ingestion_status="EXTRACTED",
    )

    insert_classified_evidence_span(
        conn,
        span_id="span_infy_pr_guidance",
        company_id="comp_infy",
        document_id="doc_infy_q2",
        page_number=26,
        span_kind="COMMENTARY_BLOCK",
        section_role=BundledSectionRole.BUNDLED_PRESS_RELEASE,
        section_heading="IFRS – INR Press Release",
        verbatim_quote="FY27 operating margin guidance retained at 20% to 22% with large deal TCV momentum.",
        extraction_method="pymupdf-text-v1",
        created_at="2026-12-17T15:35:00Z",
    )
    insert_classified_evidence_span(
        conn,
        span_id="span_lt_pres_orders",
        company_id="comp_lt",
        document_id="doc_lt_q2_pres",
        page_number=16,
        span_kind="COMMENTARY_BLOCK",
        section_role=BundledSectionRole.PRESENTATION_SLIDE,
        section_heading="Energy - Conventional",
        verbatim_quote="Receipt of Ultra Mega and Mega orders in Hydrocarbon and operating margin discipline.",
        extraction_method="pymupdf-text-v1",
        created_at="2026-12-17T15:35:00Z",
    )
    conn.commit()
    yield conn
    conn.close()


def test_fts5_company_scoped_retrieval_and_provenance(
    seeded_fts_conn: sqlite3.Connection,
) -> None:
    infy_hits = search_evidence_spans_fts(
        seeded_fts_conn,
        company_id="comp_infy",
        fts_query='"operating margin"',
    )
    assert len(infy_hits) == 1
    assert infy_hits[0]["span_id"] == "span_infy_pr_guidance"
    assert infy_hits[0]["document_id"] == "doc_infy_q2"
    assert infy_hits[0]["page_number"] == 26
    assert infy_hits[0]["section_role"] == "BUNDLED_PRESS_RELEASE"
    assert infy_hits[0]["section_heading"] == "IFRS – INR Press Release"

    cross_leak = search_evidence_spans_fts(
        seeded_fts_conn,
        company_id="comp_infy",
        fts_query="Hydrocarbon",
    )
    assert cross_leak == []


def test_fts5_section_role_filtering_runs_in_sql_before_limit_and_offset(
    seeded_fts_conn: sqlite3.Connection,
) -> None:
    """Regression test: high-ranking spans of other roles must not crowd out filtered LIMIT=1."""
    # Add two higher-term-density STATUTORY spans matching "operating margin"
    insert_classified_evidence_span(
        seeded_fts_conn,
        span_id="span_infy_stat_1",
        company_id="comp_infy",
        document_id="doc_infy_q2",
        page_number=85,
        span_kind="TABLE_ROW",
        section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
        section_heading="Operating Margin Summary",
        verbatim_quote="Operating margin operating margin 20.98% reported operating margin.",
        extraction_method="pdfplumber-text-v1",
        created_at="2026-12-17T16:10:00Z",
    )
    insert_classified_evidence_span(
        seeded_fts_conn,
        span_id="span_infy_stat_2",
        company_id="comp_infy",
        document_id="doc_infy_q2",
        page_number=162,
        span_kind="TABLE_ROW",
        section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
        section_heading="Consolidated Profit and Loss",
        verbatim_quote="Operating margin statutory reconciliation operating margin.",
        extraction_method="pdfplumber-text-v1",
        created_at="2026-12-17T16:10:00Z",
    )

    # Confirm unfiltered LIMIT=1 returns a STATUTORY span (higher BM25 rank)
    unfiltered_top1 = search_evidence_spans_fts(
        seeded_fts_conn,
        company_id="comp_infy",
        fts_query='"operating margin"',
        limit=1,
    )
    assert len(unfiltered_top1) == 1
    assert unfiltered_top1[0]["section_role"] == "STATUTORY_FINANCIAL_STATEMENT"

    # Filtering by BUNDLED_PRESS_RELEASE with LIMIT=1 MUST still return the press-release span
    filtered_top1 = search_evidence_spans_fts(
        seeded_fts_conn,
        company_id="comp_infy",
        fts_query='"operating margin"',
        section_role=BundledSectionRole.BUNDLED_PRESS_RELEASE,
        limit=1,
    )
    assert len(filtered_top1) == 1
    assert filtered_top1[0]["span_id"] == "span_infy_pr_guidance"
    assert filtered_top1[0]["section_role"] == "BUNDLED_PRESS_RELEASE"

    # Verify pagination (LIMIT=1 OFFSET=1) across STATUTORY_FINANCIAL_STATEMENT spans
    page_1 = search_evidence_spans_fts(
        seeded_fts_conn,
        company_id="comp_infy",
        fts_query='"operating margin"',
        section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
        limit=1,
        offset=0,
    )
    page_2 = search_evidence_spans_fts(
        seeded_fts_conn,
        company_id="comp_infy",
        fts_query='"operating margin"',
        section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
        limit=1,
        offset=1,
    )
    assert len(page_1) == 1 and len(page_2) == 1
    assert {page_1[0]["span_id"], page_2[0]["span_id"]} == {
        "span_infy_stat_1",
        "span_infy_stat_2",
    }


def test_fts5_update_and_delete_triggers_maintain_index_consistency(
    seeded_fts_conn: sqlite3.Connection,
) -> None:
    seeded_fts_conn.execute(
        "UPDATE evidence_spans SET verbatim_quote = ? WHERE span_id = ?",
        ("Revised commentary highlighting cloud cobalt deals.", "span_infy_pr_guidance"),
    )
    assert (
        search_evidence_spans_fts(
            seeded_fts_conn, company_id="comp_infy", fts_query="guidance"
        )
        == []
    )
    updated_hits = search_evidence_spans_fts(
        seeded_fts_conn, company_id="comp_infy", fts_query="cobalt"
    )
    assert len(updated_hits) == 1
    assert updated_hits[0]["span_id"] == "span_infy_pr_guidance"

    seeded_fts_conn.execute(
        "DELETE FROM evidence_spans WHERE span_id = 'span_infy_pr_guidance'"
    )
    assert (
        search_evidence_spans_fts(
            seeded_fts_conn, company_id="comp_infy", fts_query="cobalt"
        )
        == []
    )
