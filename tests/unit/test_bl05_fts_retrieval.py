# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""BL-05.2 comprehensive unit tests for FTS5 query sanitisation and hardened retrieval."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from app.core.section_classification import BundledSectionRole, DocumentType, SpanKind
from app.db.connection import init_schema, open_connection
from app.db.repository import (
    insert_classified_evidence_span,
    insert_company,
    insert_source_document,
)
from app.retrieval import (
    BM25_WEIGHT_SECTION_HEADING,
    BM25_WEIGHT_VERBATIM_QUOTE,
    CONTEXT_WINDOW_DISCLAIMER,
    BasisMatchStatus,
    DisclosureReportingScope,
    EvidenceGapType,
    HitRole,
    QueryStatus,
    RetrievalSearchRequest,
    build_corpus_coverage,
    classify_span_relationship,
    derive_disclosure_reporting_scope,
    evaluate_basis_match,
    get_span_context,
    parse_fts5_query,
    search_evidence,
)


def _insert_spans_batch(conn: sqlite3.Connection, items: list[dict]) -> None:
    for item in items:
        row = dict(item)
        row.pop("parent_document_type", None)
        insert_classified_evidence_span(conn, **row)


def _seed_retrieval_fixture(db_file: Path) -> sqlite3.Connection:
    """Populate an isolated v4 SQLite DB covering ranking, boilerplate, duplicates, scopes, and boundaries."""
    conn = open_connection(db_file)
    init_schema(conn)

    insert_company(
        conn,
        company_id="comp_infy",
        legal_name="Infosys Limited",
        isin="INE009A01021",
        nse_symbol="INFY",
        bse_scrip_code="500209",
        sector="Information Technology",
        created_at="2026-12-18T10:00:00Z",
    )
    insert_company(
        conn,
        company_id="comp_peer",
        legal_name="Peer Technologies Limited",
        isin="INE999A01099",
        nse_symbol="PEER",
        bse_scrip_code="500999",
        sector="Information Technology",
        created_at="2026-12-18T10:00:00Z",
    )

    insert_source_document(
        conn,
        document_id="INFY-Q2-FY27-OUTCOME",
        company_id="comp_infy",
        source_organisation="NSE",
        source_url="https://example.org/infy_q2_fy27.pdf",
        original_filename="infy_q2_fy27.pdf",
        document_type=DocumentType.QUARTERLY_FINANCIAL_RESULTS,
        published_at="2026-10-15",
        retrieved_at="2026-12-18T10:00:00Z",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        reporting_basis_scope="BOTH",
        sha256_hash="1" * 64,
        storage_rel_path="data/raw/infy_q2_fy27.pdf",
        page_count=195,
        ingestion_status="EXTRACTED",
    )
    insert_source_document(
        conn,
        document_id="INFY-Q1-FY27-OUTCOME",
        company_id="comp_infy",
        source_organisation="NSE",
        source_url="https://example.org/infy_q1_fy27.pdf",
        original_filename="infy_q1_fy27.pdf",
        document_type=DocumentType.QUARTERLY_FINANCIAL_RESULTS,
        published_at="2026-07-23",
        retrieved_at="2026-12-18T10:00:00Z",
        financial_year="FY2027",
        reporting_period="FY2027-Q1",
        reporting_basis_scope="BOTH",
        sha256_hash="2" * 64,
        storage_rel_path="data/raw/infy_q1_fy27.pdf",
        page_count=193,
        ingestion_status="EXTRACTED",
    )
    insert_source_document(
        conn,
        document_id="INFY-FY26-AR",
        company_id="comp_infy",
        source_organisation="COMPANY_IR",
        source_url="https://example.org/infy_fy26_ar.pdf",
        original_filename="infy_fy26_ar.pdf",
        document_type=DocumentType.ANNUAL_REPORT_SECTION,
        published_at="2026-06-01",
        retrieved_at="2026-12-18T10:00:00Z",
        financial_year="FY2026",
        reporting_period="FY2026-FY",
        reporting_basis_scope="BOTH",
        sha256_hash="3" * 64,
        storage_rel_path="data/raw/infy_fy26_ar.pdf",
        page_count=384,
        ingestion_status="EXTRACTED",
    )
    insert_source_document(
        conn,
        document_id="INFY-Q1-FY27-AUDIT-UDIN",
        company_id="comp_infy",
        source_organisation="NSE",
        source_url="https://example.org/infy_q1_udin.pdf",
        original_filename="infy_q1_udin.pdf",
        document_type=DocumentType.QUARTERLY_FINANCIAL_RESULTS,
        published_at="2026-07-23",
        retrieved_at="2026-12-18T10:00:00Z",
        financial_year="FY2027",
        reporting_period="FY2027-Q1",
        reporting_basis_scope="BOTH",
        sha256_hash="4" * 64,
        storage_rel_path="data/raw/infy_q1_udin.pdf",
        page_count=25,
        ingestion_status="FLAGGED_SCANNED",
        status_notes="Document quarantined: scanned pages only.",
    )
    insert_source_document(
        conn,
        document_id="PEER-Q2-FY27-OUTCOME",
        company_id="comp_peer",
        source_organisation="NSE",
        source_url="https://example.org/peer_q2_fy27.pdf",
        original_filename="peer_q2_fy27.pdf",
        document_type=DocumentType.QUARTERLY_FINANCIAL_RESULTS,
        published_at="2026-10-20",
        retrieved_at="2026-12-18T10:00:00Z",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        reporting_basis_scope="CONSOLIDATED",
        sha256_hash="5" * 64,
        storage_rel_path="data/raw/peer_q2_fy27.pdf",
        page_count=40,
        ingestion_status="EXTRACTED",
    )

    spans = [
        # Page 24 end span (must NOT leak into page 25 context)
        {
            "span_id": "spn_p24_last",
            "company_id": "comp_infy",
            "document_id": "INFY-Q2-FY27-OUTCOME",
            "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
            "page_number": 24,
            "span_kind": SpanKind.COMMENTARY_BLOCK,
            "section_role": BundledSectionRole.BUNDLED_PRESS_RELEASE,
            "section_heading": "IFRS – INR Press Release (Page 1 Of 8)",
            "bbox_json": json.dumps([40.0, 680.0, 540.0, 720.0]),
            "verbatim_quote": "Earlier page summary discussing client additions.",
            "extraction_method": "pymupdf-blocks-v1",
            "created_at": "2026-12-18T10:01:00Z",
        },
        # Page 25 BUNDLED_PRESS_RELEASE partition: anchor + neighbours (intentionally non-contiguous rowids later)
        {
            "span_id": "spn_p25_prev",
            "company_id": "comp_infy",
            "document_id": "INFY-Q2-FY27-OUTCOME",
            "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
            "page_number": 25,
            "span_kind": SpanKind.COMMENTARY_BLOCK,
            "section_role": BundledSectionRole.BUNDLED_PRESS_RELEASE,
            "section_heading": "IFRS – INR Press Release (Page 2 Of 8)",
            "bbox_json": json.dumps([40.0, 100.0, 540.0, 140.0]),
            "verbatim_quote": "Revenue in Q2 grew 10.7% YoY to INR 49,244 crore driven by AI-first S/W engagements.",
            "extraction_method": "pymupdf-blocks-v1",
            "created_at": "2026-12-18T10:01:00Z",
        },
    ]
    _insert_spans_batch(conn, spans)

    # Interleave another partition's span so spn_p25_prev -> spn_p25_anchor has a rowid gap!
    _insert_spans_batch(
        conn,
        [
            {
                "span_id": "spn_p25_stat_other_role",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 25,
                "span_kind": SpanKind.TABLE_ROW,
                "section_role": BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
                "section_heading": "Consolidated Statement of Profit and Loss (Ind AS)",
                "bbox_json": json.dumps([40.0, 150.0, 540.0, 175.0]),
                "verbatim_quote": "Revenue from operations ₹49,244 crore",
                "extraction_method": "pymupdf-coords-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            {
                "span_id": "spn_peer_same_page",
                "company_id": "comp_peer",
                "document_id": "PEER-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 25,
                "span_kind": SpanKind.COMMENTARY_BLOCK,
                "section_role": BundledSectionRole.BUNDLED_PRESS_RELEASE,
                "section_heading": "Peer Press Release",
                "bbox_json": json.dumps([40.0, 100.0, 540.0, 140.0]),
                "verbatim_quote": "Peer operating margin guidance was flat in Q2.",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
        ],
    )

    _insert_spans_batch(
        conn,
        [
            {
                "span_id": "spn_p25_anchor",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 25,
                "span_kind": SpanKind.COMMENTARY_BLOCK,
                "section_role": BundledSectionRole.BUNDLED_PRESS_RELEASE,
                "section_heading": "IFRS – INR Press Release (Page 2 Of 8)",
                "bbox_json": json.dumps([40.0, 160.0, 540.0, 210.0]),
                "verbatim_quote": "Operating margin was stable at 21.0% with FY27 margin guidance of 20%-22%.",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            {
                "span_id": "spn_p25_next",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 25,
                "span_kind": SpanKind.COMMENTARY_BLOCK,
                "section_role": BundledSectionRole.BUNDLED_PRESS_RELEASE,
                "section_heading": "IFRS – INR Press Release (Page 2 Of 8)",
                "bbox_json": json.dumps([40.0, 225.0, 540.0, 270.0]),
                "verbatim_quote": "Large deal TCV reached $3.1 billion with 54% net new.",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            {
                "span_id": "spn_p25_next2",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 25,
                "span_kind": SpanKind.COMMENTARY_BLOCK,
                "section_role": BundledSectionRole.BUNDLED_PRESS_RELEASE,
                "section_heading": "IFRS – INR Press Release (Page 2 Of 8)",
                "bbox_json": json.dumps([40.0, 285.0, 540.0, 320.0]),
                "verbatim_quote": "Free cash flow conversion remained strong across verticals.",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            # Page 26 start span (must NOT leak into page 25 context)
            {
                "span_id": "spn_p26_first",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 26,
                "span_kind": SpanKind.COMMENTARY_BLOCK,
                "section_role": BundledSectionRole.BUNDLED_PRESS_RELEASE,
                "section_heading": "IFRS – INR Press Release (Page 3 Of 8)",
                "bbox_json": json.dumps([40.0, 60.0, 540.0, 100.0]),
                "verbatim_quote": "Headcount utilization excluding trainees stood at 85.1%.",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            # Heading-only match to test BM25 weighting (0.25 heading vs 1.0 quote)
            {
                "span_id": "spn_heading_only",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 40,
                "span_kind": SpanKind.COMMENTARY_BLOCK,
                "section_role": BundledSectionRole.BUNDLED_PRESS_RELEASE,
                "section_heading": "Operating margin commentary update",
                "bbox_json": json.dumps([40.0, 100.0, 540.0, 140.0]),
                "verbatim_quote": "Discretionary technology spend in financial services showed steady recovery.",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            # Multi-column & missing bbox partition (Page 6)
            {
                "span_id": "spn_multicol_a",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 6,
                "span_kind": SpanKind.TABLE_ROW,
                "section_role": BundledSectionRole.BUNDLED_FACT_SHEET,
                "section_heading": "Fact Sheet — Consolidated Financial Data",
                "bbox_json": json.dumps([45.0, 270.0, 250.0, 310.0]),
                "verbatim_quote": "Cost of sales 33,943 in column one.",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            {
                "span_id": "spn_multicol_b",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 6,
                "span_kind": SpanKind.TABLE_ROW,
                "section_role": BundledSectionRole.BUNDLED_FACT_SHEET,
                "section_heading": "Fact Sheet — Consolidated Financial Data",
                "bbox_json": json.dumps([280.0, 140.0, 560.0, 300.0]),  # Side-by-side & earlier y0!
                "verbatim_quote": "Digital transformation revenue share expanded steadily.",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            {
                "span_id": "spn_multicol_nobbox",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 6,
                "span_kind": SpanKind.TABLE_ROW,
                "section_role": BundledSectionRole.BUNDLED_FACT_SHEET,
                "section_heading": "Fact Sheet — Consolidated Financial Data",
                "bbox_json": None,
                "verbatim_quote": "Unbounded table footer note without coordinates.",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            # Boilerplate spans + substantive awards span mentioning "Investor Relations"
            {
                "span_id": "spn_bp_template",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 3,
                "span_kind": SpanKind.TABLE_ROW,
                "section_role": BundledSectionRole.BUNDLED_FACT_SHEET,
                "section_heading": "Fact Sheet — Consolidated Financial Data",
                "bbox_json": json.dumps([117.0, 30.0, 569.0, 65.0]),
                "verbatim_quote": "Fact Sheet\nConsolidated Financial Data - Second Quarter, Fiscal 2023",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            {
                "span_id": "spn_bp_safe_harbor",
                "company_id": "comp_infy",
                "document_id": "INFY-Q1-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 33,
                "span_kind": SpanKind.COMMENTARY_BLOCK,
                "section_role": BundledSectionRole.BUNDLED_PRESS_RELEASE,
                "section_heading": "IFRS – INR Press Release (Page 7 Of 8)",
                "bbox_json": json.dumps([40.0, 400.0, 540.0, 600.0]),
                "verbatim_quote": "Safe Harbor \nCertain statements in this release, including those concerning our future events and margin outlook.",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            {
                "span_id": "spn_bp_ir_contact",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 30,
                "span_kind": SpanKind.COMMENTARY_BLOCK,
                "section_role": BundledSectionRole.BUNDLED_PRESS_RELEASE,
                "section_heading": "IFRS – INR Press Release (Page 8 Of 8)",
                "bbox_json": json.dumps([40.0, 620.0, 300.0, 660.0]),
                "verbatim_quote": "Investor Relations \nSandeep Mahindroo \n+91 80 3980 1018",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            {
                "span_id": "spn_substantive_ir_awards",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 27,
                "span_kind": SpanKind.COMMENTARY_BLOCK,
                "section_role": BundledSectionRole.BUNDLED_PRESS_RELEASE,
                "section_heading": "IFRS – INR Press Release (Page 5 Of 8)",
                "bbox_json": json.dumps([40.0, 100.0, 540.0, 300.0]),
                "verbatim_quote": (
                    "Recognitions & Awards: Multiple awards from FinanceAsia, including Best CFO, "
                    "Best Investor Relations and Best Large Cap Company, alongside AI leadership recognition across key verticals "
                    "and sustained client satisfaction milestones in Europe and North America."
                ),
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            # Duplicate exact quote across Q2 and Q1 documents
            {
                "span_id": "spn_dup_q2",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 12,
                "span_kind": SpanKind.TABLE_ROW,
                "section_role": BundledSectionRole.BUNDLED_FACT_SHEET,
                "section_heading": "Fact Sheet — Consolidated Financial Data",
                "bbox_json": json.dumps([40.0, 150.0, 300.0, 190.0]),
                "verbatim_quote": "100 Million dollar + active clients retained cleanly",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            {
                "span_id": "spn_dup_q1",
                "company_id": "comp_infy",
                "document_id": "INFY-Q1-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 12,
                "span_kind": SpanKind.TABLE_ROW,
                "section_role": BundledSectionRole.BUNDLED_FACT_SHEET,
                "section_heading": "Fact Sheet — Consolidated Financial Data",
                "bbox_json": json.dumps([40.0, 150.0, 300.0, 190.0]),
                "verbatim_quote": "100 Million dollar + active clients retained cleanly",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            # Standalone statutory & Annual Report MD&A (GROUP_NARRATIVE) for reporting-scope isolation tests
            {
                "span_id": "spn_standalone_stat",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "parent_document_type": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
                "page_number": 170,
                "span_kind": SpanKind.TABLE_ROW,
                "section_role": BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
                "section_heading": "Condensed Standalone Statement of Profit and Loss (Ind AS)",
                "bbox_json": json.dumps([40.0, 150.0, 540.0, 175.0]),
                "verbatim_quote": "Standalone attrition discipline supported profit resilience.",
                "extraction_method": "pymupdf-coords-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
            {
                "span_id": "spn_ar_mda",
                "company_id": "comp_infy",
                "document_id": "INFY-FY26-AR",
                "parent_document_type": DocumentType.ANNUAL_REPORT_SECTION,
                "page_number": 85,
                "span_kind": SpanKind.COMMENTARY_BLOCK,
                "section_role": BundledSectionRole.ANNUAL_REPORT_MDA,
                "section_heading": "Management's Discussion and Analysis",
                "bbox_json": json.dumps([40.0, 100.0, 540.0, 180.0]),
                "verbatim_quote": "Cloud and Topaz AI resilience anchored full-year profitability.",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:01:00Z",
            },
        ],
    )
    conn.commit()
    return conn


def test_query_parser_sanitises_financial_punctuation_and_rejects_malformed_or_operators() -> None:
    # 1. Valid ordinary queries & financial punctuation
    p1 = parse_fts5_query("operating margin")
    assert p1.status == QueryStatus.VALID
    assert p1.fts5_match_expr == '"operating" AND "margin"'

    p2 = parse_fts5_query('"operating margin" guidance 20%-22% ₹49,244 AI-first S/W (FY27)')
    assert p2.status == QueryStatus.VALID
    assert p2.phrases == ["operating margin"]
    assert p2.tokens == ["guidance", "20%-22%", "₹49,244", "AI-first", "S/W", "FY27"]
    assert p2.fts5_match_expr == (
        '"operating margin" AND "guidance" AND "20%-22%" AND '
        '"₹49,244" AND "AI-first" AND "S/W" AND "FY27"'
    )
    assert any("parentheses" in w.lower() for w in p2.warnings)

    p_and = parse_fts5_query("revenue AND margin")
    assert p_and.status == QueryStatus.VALID
    assert p_and.fts5_match_expr == '"revenue" AND "margin"'

    # Ratio / trailing colon remains allowed (not an FTS5 column filter)
    p_colon = parse_fts5_query("Guidance: 20%-22% ratio 10:30")
    assert p_colon.status == QueryStatus.VALID

    # Standalone punctuation skipped when alphanumeric term exists
    p_sep = parse_fts5_query("operating - margin ?")
    assert p_sep.status == QueryStatus.VALID
    assert p_sep.fts5_match_expr == '"operating" AND "margin"'

    # 2. Empty & pure punctuation queries
    for empty_q in ("", "   \n\t "):
        res = parse_fts5_query(empty_q)
        assert res.status == QueryStatus.EMPTY
        assert res.fts5_match_expr is None

    for no_tok_q in ("---", "???", '"---"'):
        res = parse_fts5_query(no_tok_q)
        assert res.status == QueryStatus.NO_SEARCHABLE_TOKENS
        assert res.fts5_match_expr is None

    # 3. Malformed expressions & unsupported operators must be rejected, never broadened
    bad_queries = [
        '"unclosed phrase',
        '""',
        '"   "',
        "(unbalanced",
        "unbalanced)",
        "()",
        "{verbatim_quote}: margin",
        "verbatim_quote:margin",
        "operating OR margin",
        "margin NOT cost",
        "operating NEAR margin",
        "operating NEAR/3 margin",
        "NEAR(operating margin)",
        "margin*",
        "^operating",
        "AND margin",
        "margin AND",
        "margin AND AND growth",
        "a " * 40,
        "x" * 501,
    ]
    for bad in bad_queries:
        parsed = parse_fts5_query(bad)
        assert parsed.status == QueryStatus.MALFORMED_REJECTED, f"Expected reject for {bad!r}"
        assert parsed.fts5_match_expr is None
        assert parsed.error_reason is not None


def test_search_evidence_bm25_weighting_filters_repeatability_and_no_sql_leak(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "fts_unit.sqlite3"
    conn = _seed_retrieval_fixture(db_file)

    # Quote match ('spn_p25_anchor') must outrank heading-only match ('spn_heading_only') under (0.25, 1.0)
    resp = search_evidence(
        conn,
        RetrievalSearchRequest(company_id="comp_infy", query="operating margin"),
    )
    assert resp.parsed_query.status == QueryStatus.VALID
    assert resp.retrieval_audit.bm25_weights == {
        "section_heading": BM25_WEIGHT_SECTION_HEADING,
        "verbatim_quote": BM25_WEIGHT_VERBATIM_QUOTE,
    }
    hit_ids = [h.span_id for h in resp.hits]
    assert "spn_p25_anchor" in hit_ids
    assert "spn_heading_only" in hit_ids
    assert hit_ids.index("spn_p25_anchor") < hit_ids.index("spn_heading_only")

    # Financial punctuation query matches directly through SQLite FTS5
    punct_resp = search_evidence(
        conn,
        RetrievalSearchRequest(company_id="comp_infy", query="20%-22%"),
    )
    assert [h.span_id for h in punct_resp.hits] == ["spn_p25_anchor"]

    punct_ai = search_evidence(
        conn,
        RetrievalSearchRequest(company_id="comp_infy", query="₹49,244 AI-first S/W"),
    )
    assert [h.span_id for h in punct_ai.hits] == ["spn_p25_prev"]

    # Company isolation + SQL filters (document_ids, document_types, reporting_periods, page_numbers, section_roles)
    peer_resp = search_evidence(
        conn, RetrievalSearchRequest(company_id="comp_peer", query="operating margin")
    )
    assert [h.span_id for h in peer_resp.hits] == ["spn_peer_same_page"]

    filtered = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="operating margin",
            document_ids=["INFY-Q2-FY27-OUTCOME"],
            document_types=["QUARTERLY_FINANCIAL_RESULTS"],
            reporting_periods=["FY2027-Q2"],
            page_numbers=[25],
            section_roles=["BUNDLED_PRESS_RELEASE"],
        ),
    )
    assert [h.span_id for h in filtered.hits] == ["spn_p25_anchor"]

    # Pagination determinism
    page0 = search_evidence(
        conn, RetrievalSearchRequest(company_id="comp_infy", query="operating margin", limit=1, offset=0)
    )
    page1 = search_evidence(
        conn, RetrievalSearchRequest(company_id="comp_infy", query="operating margin", limit=1, offset=1)
    )
    assert len(page0.hits) == 1 and len(page1.hits) == 1
    assert page0.hits[0].span_id != page1.hits[0].span_id

    # 5x repeatability check
    baseline = [h.model_dump() for h in resp.hits]
    for _ in range(5):
        repeat = search_evidence(
            conn, RetrievalSearchRequest(company_id="comp_infy", query="operating margin")
        )
        assert [h.model_dump() for h in repeat.hits] == baseline

    # Malformed query returns safe error_reason without exposing sqlite/fts internals
    bad_resp = search_evidence(
        conn, RetrievalSearchRequest(company_id="comp_infy", query="verbatim_quote:margin OR foo")
    )
    assert bad_resp.parsed_query.status == QueryStatus.MALFORMED_REJECTED
    assert bad_resp.hits == []
    assert bad_resp.evidence_gap_type is None
    assert "sqlite" not in (bad_resp.parsed_query.error_reason or "").lower()
    assert "syntax error" not in (bad_resp.parsed_query.error_reason or "").lower()
    conn.close()


def test_context_boundaries_non_contiguous_rowids_and_layout_caution(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "fts_ctx.sqlite3"
    conn = _seed_retrieval_fixture(db_file)

    # 1. Non-contiguous rowids within valid partition & strict 4-boundary isolation
    # spn_p25_prev -> [other role & peer spans interleaved] -> spn_p25_anchor -> spn_p25_next -> spn_p25_next2
    ctx1 = get_span_context(conn, anchor_span_id="spn_p25_anchor", context_window=1)
    assert [n.span_id for n in ctx1] == ["spn_p25_prev", "spn_p25_next"]
    assert all(n.hit_role == HitRole.CONTEXTUAL_NEIGHBOUR and n.is_primary_hit is False for n in ctx1)

    prev_nbr, next_nbr = ctx1
    assert prev_nbr.partition_rank_delta == -1
    assert prev_nbr.is_immediately_adjacent_in_partition is True
    assert prev_nbr.rowid_gap > 1  # Non-contiguous SQLite rowids due to interleaved spans!
    assert prev_nbr.layout_caution is None
    assert next_nbr.partition_rank_delta == 1
    assert next_nbr.is_immediately_adjacent_in_partition is True
    assert next_nbr.rowid_gap == 1

    # Excluded other-partition spans never leak:
    excluded_ids = {"spn_p24_last", "spn_p26_first", "spn_p25_stat_other_role", "spn_peer_same_page"}
    ctx2 = get_span_context(conn, anchor_span_id="spn_p25_anchor", context_window=2)
    assert [n.span_id for n in ctx2] == ["spn_p25_prev", "spn_p25_next", "spn_p25_next2"]
    assert excluded_ids.isdisjoint({n.span_id for n in ctx2})

    # Zero window & missing span_id
    assert get_span_context(conn, anchor_span_id="spn_p25_anchor", context_window=0) == []
    assert get_span_context(conn, anchor_span_id="spn_missing", context_window=2) == []

    # 2. Direct classifier verification of PRIMARY_HIT, CONTEXTUAL_NEIGHBOUR, and all 4 UNRELATED boundaries
    akey = ("comp_infy", "INFY-Q2-FY27-OUTCOME", 25, "BUNDLED_PRESS_RELEASE")
    assert classify_span_relationship(anchor_partition_key=akey, anchor_rank=2, candidate_partition_key=akey, candidate_rank=2, context_window=1) == HitRole.PRIMARY_HIT
    assert classify_span_relationship(anchor_partition_key=akey, anchor_rank=2, candidate_partition_key=akey, candidate_rank=1, context_window=1) == HitRole.CONTEXTUAL_NEIGHBOUR
    for other_key in (
        ("comp_peer", "INFY-Q2-FY27-OUTCOME", 25, "BUNDLED_PRESS_RELEASE"),  # company boundary
        ("comp_infy", "INFY-Q1-FY27-OUTCOME", 25, "BUNDLED_PRESS_RELEASE"),  # document boundary
        ("comp_infy", "INFY-Q2-FY27-OUTCOME", 26, "BUNDLED_PRESS_RELEASE"),  # page boundary
        ("comp_infy", "INFY-Q2-FY27-OUTCOME", 25, "FOOTNOTE_OR_NOTE"),       # section_role boundary
    ):
        assert (
            classify_span_relationship(
                anchor_partition_key=akey,
                anchor_rank=2,
                candidate_partition_key=other_key,
                candidate_rank=1,
                context_window=2,
            )
            == HitRole.UNRELATED_OR_DIFFERENT_PARTITION
        )

    # 3. Multi-column / non-monotonic bbox and missing bbox trigger explicit layout_caution
    ctx_multi = get_span_context(conn, anchor_span_id="spn_multicol_a", context_window=2)
    assert [n.span_id for n in ctx_multi] == ["spn_multicol_b", "spn_multicol_nobbox"]
    assert "multi-column" in (ctx_multi[0].layout_caution or "").lower()
    assert "absent" in (ctx_multi[1].layout_caution or "").lower()

    resp = search_evidence(
        conn, RetrievalSearchRequest(company_id="comp_infy", query="operating margin")
    )
    assert resp.retrieval_audit.context_window_disclaimer == CONTEXT_WINDOW_DISCLAIMER
    conn.close()


def test_boilerplate_suppression_diagnostics_deduplication_and_immutability(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "fts_bp_dedup.sqlite3"
    conn = _seed_retrieval_fixture(db_file)

    pre_spans = conn.execute("SELECT * FROM evidence_spans ORDER BY span_rowid ASC").fetchall()
    pre_fts = conn.execute("SELECT rowid, * FROM evidence_spans_fts ORDER BY rowid ASC").fetchall()

    # 1. Boilerplate suppressed cleanly when exclude_boilerplate=True, observable via diagnostics
    bp_resp = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="margin",
            exclude_boilerplate=True,
            include_suppression_diagnostics=True,
        ),
    )
    returned_ids = {h.span_id for h in bp_resp.hits}
    assert "spn_bp_safe_harbor" not in returned_ids
    assert bp_resp.retrieval_audit.boilerplate_suppressed_count == 1
    assert len(bp_resp.retrieval_audit.suppressed_diagnostics) == 1
    assert bp_resp.retrieval_audit.suppressed_diagnostics[0].span_id == "spn_bp_safe_harbor"
    assert bp_resp.retrieval_audit.suppressed_diagnostics[0].suppression_rule_id == "SAFE_HARBOR_DISCLAIMER"

    # Substantive awards commentary mentioning "Best Investor Relations" MUST NOT be suppressed,
    # whereas short Investor Relations contact block MUST be suppressed
    ir_resp = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="Investor Relations",
            exclude_boilerplate=True,
            include_suppression_diagnostics=True,
        ),
    )
    assert [h.span_id for h in ir_resp.hits] == ["spn_substantive_ir_awards"]
    assert [d.span_id for d in ir_resp.retrieval_audit.suppressed_diagnostics] == ["spn_bp_ir_contact"]

    # Toggling exclude_boilerplate=False preserves template artifact cleanly without DB mutation
    tpl_resp = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="Fiscal 2023",
            exclude_boilerplate=False,
        ),
    )
    assert [h.span_id for h in tpl_resp.hits] == ["spn_bp_template"]

    # 2. Exact-quote deduplication collapses duplicates while preserving duplicate_sources
    dedup_resp = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="100 Million dollar",
            deduplicate_exact_quotes=True,
        ),
    )
    assert len(dedup_resp.hits) == 1
    assert dedup_resp.retrieval_audit.duplicates_collapsed_count == 1
    survivor = dedup_resp.hits[0]
    assert len(survivor.duplicate_sources) == 1
    assert {survivor.span_id, survivor.duplicate_sources[0].span_id} == {"spn_dup_q2", "spn_dup_q1"}

    no_dedup = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="100 Million dollar",
            deduplicate_exact_quotes=False,
        ),
    )
    assert len(no_dedup.hits) == 2
    assert no_dedup.retrieval_audit.duplicates_collapsed_count == 0

    # 3. Verify complete immutability of evidence_spans and evidence_spans_fts
    post_spans = conn.execute("SELECT * FROM evidence_spans ORDER BY span_rowid ASC").fetchall()
    post_fts = conn.execute("SELECT rowid, * FROM evidence_spans_fts ORDER BY rowid ASC").fetchall()
    assert [tuple(r) for r in post_spans] == [tuple(r) for r in pre_spans]
    assert [tuple(r) for r in post_fts] == [tuple(r) for r in pre_fts]
    conn.execute("INSERT INTO evidence_spans_fts(evidence_spans_fts) VALUES('integrity-check');")
    conn.close()


def test_disclosure_reporting_scopes_and_all_five_evidence_gap_types(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "fts_scopes_gaps.sqlite3"
    conn = _seed_retrieval_fixture(db_file)

    # All 4 DisclosureReportingScope classifications
    assert (
        derive_disclosure_reporting_scope(
            section_role="STATUTORY_FINANCIAL_STATEMENT",
            section_heading="Condensed Consolidated Statement of Profit and Loss (Ind AS)",
            doc_reporting_basis_scope="BOTH",
        )
        == DisclosureReportingScope.CONSOLIDATED
    )
    assert (
        derive_disclosure_reporting_scope(
            section_role="STATUTORY_FINANCIAL_STATEMENT",
            section_heading="Condensed Standalone Statement of Profit and Loss (Ind AS)",
            doc_reporting_basis_scope="BOTH",
        )
        == DisclosureReportingScope.STANDALONE
    )
    assert (
        derive_disclosure_reporting_scope(
            section_role="FOOTNOTE_OR_NOTE",
            section_heading="Notes to Financial Statements",
            doc_reporting_basis_scope="BOTH",
        )
        == DisclosureReportingScope.BOTH
    )
    assert (
        derive_disclosure_reporting_scope(
            section_role="ANNUAL_REPORT_MDA",
            section_heading="Management's Discussion and Analysis",
            doc_reporting_basis_scope="BOTH",
        )
        == DisclosureReportingScope.GROUP_NARRATIVE
    )

    # During STANDALONE search:
    # - STANDALONE statutory figure has MATCHES_RUN_BASIS + can_substantiate_financial_figures=True
    sa_stat = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="attrition resilience",
            reporting_basis="STANDALONE",
        ),
    )
    assert len(sa_stat.hits) == 1
    assert sa_stat.hits[0].disclosure_reporting_scope == DisclosureReportingScope.STANDALONE
    assert sa_stat.hits[0].basis_match_status == BasisMatchStatus.MATCHES_RUN_BASIS
    assert sa_stat.hits[0].can_substantiate_financial_figures is True

    # - CONSOLIDATED press release / AR MD&A commentary returned only as CROSS_SCOPE_CONTEXT_ONLY
    sa_cross = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="Cloud Topaz AI",
            reporting_basis="STANDALONE",
            include_cross_scope_context=True,
        ),
    )
    assert len(sa_cross.hits) == 1
    assert sa_cross.hits[0].disclosure_reporting_scope == DisclosureReportingScope.GROUP_NARRATIVE
    assert sa_cross.hits[0].basis_match_status == BasisMatchStatus.CROSS_SCOPE_CONTEXT_ONLY
    assert sa_cross.hits[0].can_substantiate_financial_figures is False

    sa_cross_off = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="Cloud Topaz AI",
            reporting_basis="STANDALONE",
            include_cross_scope_context=False,
        ),
    )
    assert sa_cross_off.hits == []

    # - Cross-scope STANDALONE statutory statement is ALWAYS excluded during CONSOLIDATED query!
    cons_excl = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="Standalone attrition",
            reporting_basis="CONSOLIDATED",
            include_cross_scope_context=True,
        ),
    )
    assert cons_excl.hits == []
    assert cons_excl.retrieval_audit.cross_scope_statutory_excluded_count == 1
    assert cons_excl.evidence_gap_type == EvidenceGapType.METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS

    # Verify all 5 EvidenceGapType classifications
    # 1. DOCUMENT_QUARANTINED_SCANNED
    g_quar = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="auditor report",
            document_ids=["INFY-Q1-FY27-AUDIT-UDIN"],
        ),
    )
    assert g_quar.evidence_gap_type == EvidenceGapType.DOCUMENT_QUARANTINED_SCANNED

    # 2. EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE (missing Investor Presentation doc_type or FOOTNOTE_OR_NOTE role)
    g_scope = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="slides",
            document_types=["INVESTOR_PRESENTATION"],
        ),
    )
    assert g_scope.evidence_gap_type == EvidenceGapType.EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE

    # 3. ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS (statutory role filter on document/page with 0 statutory spans)
    g_struct = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="revenue",
            document_ids=["INFY-Q1-FY27-OUTCOME"],
            section_roles=["STATUTORY_FINANCIAL_STATEMENT"],
        ),
    )
    assert g_struct.evidence_gap_type == EvidenceGapType.ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS

    # 4. METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS (reported EBITDA not disclosed)
    g_metric = search_evidence(
        conn, RetrievalSearchRequest(company_id="comp_infy", query="reported EBITDA")
    )
    assert g_metric.evidence_gap_type == EvidenceGapType.METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS

    # 5. NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS (unindexed term)
    g_none = search_evidence(
        conn, RetrievalSearchRequest(company_id="comp_infy", query="semiconductor fabrication plant")
    )
    assert g_none.evidence_gap_type == EvidenceGapType.NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS

    cov = build_corpus_coverage(conn, company_id="comp_infy")
    assert cov.total_registered_documents == 4
    assert cov.extracted_documents_count == 3
    assert cov.quarantined_documents_count == 1
    assert cov.quarantined_document_ids == ["INFY-Q1-FY27-AUDIT-UDIN"]
    assert "does not represent all historical" in cov.coverage_limitation_notice.lower()
    conn.close()


def test_correction_a_excludes_mismatched_statutory_from_context_while_preserving_cross_scope_commentary(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "fts_corr_a.sqlite3"
    conn = _seed_retrieval_fixture(db_file)

    _insert_spans_batch(
        conn,
        [
            # Partition p180: CONSOLIDATED anchor flanked immediately by STANDALONE statutory spans
            {
                "span_id": "spn_stat_sa_before",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "page_number": 180,
                "span_kind": SpanKind.TABLE_ROW,
                "section_role": BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
                "section_heading": "Condensed Standalone Statement of Profit and Loss (Ind AS)",
                "bbox_json": json.dumps([40.0, 100.0, 540.0, 120.0]),
                "verbatim_quote": "Standalone statutory figure immediately before consolidated anchor.",
                "extraction_method": "pymupdf-coords-v1",
                "created_at": "2026-12-18T10:02:00Z",
            },
            {
                "span_id": "spn_stat_cons_anchor",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "page_number": 180,
                "span_kind": SpanKind.TABLE_ROW,
                "section_role": BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
                "section_heading": "Condensed Consolidated Statement of Profit and Loss (Ind AS)",
                "bbox_json": json.dumps([40.0, 130.0, 540.0, 150.0]),
                "verbatim_quote": "Consolidated mixed partition net revenue target.",
                "extraction_method": "pymupdf-coords-v1",
                "created_at": "2026-12-18T10:02:00Z",
            },
            {
                "span_id": "spn_stat_sa_after",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "page_number": 180,
                "span_kind": SpanKind.TABLE_ROW,
                "section_role": BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
                "section_heading": "Condensed Standalone Statement of Profit and Loss (Ind AS)",
                "bbox_json": json.dumps([40.0, 160.0, 540.0, 180.0]),
                "verbatim_quote": "Standalone statutory figure immediately after consolidated anchor.",
                "extraction_method": "pymupdf-coords-v1",
                "created_at": "2026-12-18T10:02:00Z",
            },
            # Partition p181: STANDALONE anchor flanked immediately by CONSOLIDATED statutory spans
            {
                "span_id": "spn_stat_cons_before",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "page_number": 181,
                "span_kind": SpanKind.TABLE_ROW,
                "section_role": BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
                "section_heading": "Condensed Consolidated Statement of Profit and Loss (Ind AS)",
                "bbox_json": json.dumps([40.0, 100.0, 540.0, 120.0]),
                "verbatim_quote": "Consolidated statutory row immediately before standalone anchor.",
                "extraction_method": "pymupdf-coords-v1",
                "created_at": "2026-12-18T10:02:00Z",
            },
            {
                "span_id": "spn_stat_sa_anchor",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "page_number": 181,
                "span_kind": SpanKind.TABLE_ROW,
                "section_role": BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
                "section_heading": "Condensed Standalone Statement of Profit and Loss (Ind AS)",
                "bbox_json": json.dumps([40.0, 130.0, 540.0, 150.0]),
                "verbatim_quote": "Standalone mixed partition net revenue target.",
                "extraction_method": "pymupdf-coords-v1",
                "created_at": "2026-12-18T10:02:00Z",
            },
            {
                "span_id": "spn_stat_cons_after",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "page_number": 181,
                "span_kind": SpanKind.TABLE_ROW,
                "section_role": BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
                "section_heading": "Condensed Consolidated Statement of Profit and Loss (Ind AS)",
                "bbox_json": json.dumps([40.0, 160.0, 540.0, 180.0]),
                "verbatim_quote": "Consolidated statutory row immediately after standalone anchor.",
                "extraction_method": "pymupdf-coords-v1",
                "created_at": "2026-12-18T10:02:00Z",
            },
            # Partition p182: STANDALONE commentary flanked by CONSOLIDATED press-release commentary
            {
                "span_id": "spn_pr_cons_before",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "page_number": 182,
                "span_kind": SpanKind.COMMENTARY_BLOCK,
                "section_role": BundledSectionRole.BUNDLED_PRESS_RELEASE,
                "section_heading": "IFRS – INR Press Release",
                "bbox_json": json.dumps([40.0, 100.0, 540.0, 120.0]),
                "verbatim_quote": "Consolidated group commentary preceding standalone note.",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:02:00Z",
            },
            {
                "span_id": "spn_pr_sa_anchor",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "page_number": 182,
                "span_kind": SpanKind.COMMENTARY_BLOCK,
                "section_role": BundledSectionRole.BUNDLED_PRESS_RELEASE,
                "section_heading": "Standalone Management Commentary Note",
                "bbox_json": json.dumps([40.0, 130.0, 540.0, 150.0]),
                "verbatim_quote": "Standalone commentary highlight mixtarget.",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:02:00Z",
            },
            {
                "span_id": "spn_pr_cons_after",
                "company_id": "comp_infy",
                "document_id": "INFY-Q2-FY27-OUTCOME",
                "page_number": 182,
                "span_kind": SpanKind.COMMENTARY_BLOCK,
                "section_role": BundledSectionRole.BUNDLED_PRESS_RELEASE,
                "section_heading": "IFRS – INR Press Release",
                "bbox_json": json.dumps([40.0, 160.0, 540.0, 180.0]),
                "verbatim_quote": "Consolidated group commentary following standalone note.",
                "extraction_method": "pymupdf-blocks-v1",
                "created_at": "2026-12-18T10:02:00Z",
            },
        ],
    )
    conn.commit()

    # 1. Mismatched STANDALONE statutory neighbours must NEVER appear for CONSOLIDATED anchor
    assert (
        get_span_context(
            conn,
            anchor_span_id="spn_stat_cons_anchor",
            context_window=2,
            requested_reporting_basis="CONSOLIDATED",
        )
        == []
    )
    cons_search = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="Consolidated mixed partition",
            reporting_basis="CONSOLIDATED",
            include_cross_scope_context=True,
            context_window=2,
        ),
    )
    assert [h.span_id for h in cons_search.hits] == ["spn_stat_cons_anchor"]
    assert cons_search.hits[0].context_neighbours == []

    # 2. Mismatched CONSOLIDATED statutory neighbours must NEVER appear for STANDALONE anchor
    assert (
        get_span_context(
            conn,
            anchor_span_id="spn_stat_sa_anchor",
            context_window=2,
            requested_reporting_basis="STANDALONE",
        )
        == []
    )
    sa_search = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="Standalone mixed partition",
            reporting_basis="STANDALONE",
            include_cross_scope_context=True,
            context_window=2,
        ),
    )
    assert [h.span_id for h in sa_search.hits] == ["spn_stat_sa_anchor"]
    assert sa_search.hits[0].context_neighbours == []

    # 3. Non-statutory cross-scope commentary IS retained when include_cross_scope_context=True
    pr_sa = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="Standalone commentary highlight mixtarget",
            reporting_basis="STANDALONE",
            include_cross_scope_context=True,
            context_window=1,
        ),
    )
    assert [h.span_id for h in pr_sa.hits] == ["spn_pr_sa_anchor"]
    nbrs = pr_sa.hits[0].context_neighbours
    assert [n.span_id for n in nbrs] == ["spn_pr_cons_before", "spn_pr_cons_after"]
    assert all(
        n.basis_match_status == BasisMatchStatus.CROSS_SCOPE_CONTEXT_ONLY
        and n.can_substantiate_financial_figures is False
        for n in nbrs
    )

    # Excluded cleanly when include_cross_scope_context=False
    pr_sa_no_cross = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="Standalone commentary highlight mixtarget",
            reporting_basis="STANDALONE",
            include_cross_scope_context=False,
            context_window=1,
        ),
    )
    assert [h.span_id for h in pr_sa_no_cross.hits] == ["spn_pr_sa_anchor"]
    assert pr_sa_no_cross.hits[0].context_neighbours == []
    conn.close()


def test_correction_b_unspecified_reporting_basis_never_substantiates(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "fts_corr_b.sqlite3"
    conn = _seed_retrieval_fixture(db_file)

    # 1. Direct evaluate_basis_match contract when requested_reporting_basis=None
    for scope in DisclosureReportingScope:
        status, can_sub = evaluate_basis_match(
            requested_reporting_basis=None,
            disclosure_scope=scope,
            section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT.value,
        )
        assert status == BasisMatchStatus.BASIS_UNSPECIFIED
        assert can_sub is False

    # 2. Both CONSOLIDATED and STANDALONE statutory spans remain retrievable under reporting_basis=None,
    #    labelled BASIS_UNSPECIFIED (never MATCHES_RUN_BASIS), preserving disclosure_reporting_scope
    #    and keeping can_substantiate_financial_figures=False everywhere (including neighbours).
    cons_none = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="Revenue from operations 49,244",
            reporting_basis=None,
            section_roles=[BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT.value],
            context_window=2,
        ),
    )
    assert [h.span_id for h in cons_none.hits] == ["spn_p25_stat_other_role"]
    assert cons_none.hits[0].disclosure_reporting_scope == DisclosureReportingScope.CONSOLIDATED
    assert cons_none.hits[0].basis_match_status == BasisMatchStatus.BASIS_UNSPECIFIED
    assert cons_none.hits[0].can_substantiate_financial_figures is False

    sa_none = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="Standalone attrition",
            reporting_basis=None,
            section_roles=[BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT.value],
            context_window=2,
        ),
    )
    assert [h.span_id for h in sa_none.hits] == ["spn_standalone_stat"]
    assert sa_none.hits[0].disclosure_reporting_scope == DisclosureReportingScope.STANDALONE
    assert sa_none.hits[0].basis_match_status == BasisMatchStatus.BASIS_UNSPECIFIED
    assert sa_none.hits[0].can_substantiate_financial_figures is False

    ctx_none = get_span_context(
        conn,
        anchor_span_id="spn_p25_anchor",
        context_window=1,
        requested_reporting_basis=None,
    )
    assert len(ctx_none) == 2
    assert all(
        n.basis_match_status == BasisMatchStatus.BASIS_UNSPECIFIED
        and n.can_substantiate_financial_figures is False
        for n in ctx_none
    )

    # 3. Contrast: explicit matching reporting_basis returns MATCHES_RUN_BASIS & enables statutory substantiation;
    #    CROSS_SCOPE_CONTEXT_ONLY remains reserved for genuine cross-scope commentary.
    cons_explicit = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="Revenue from operations 49,244",
            reporting_basis="CONSOLIDATED",
            section_roles=[BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT.value],
        ),
    )
    assert [h.span_id for h in cons_explicit.hits] == ["spn_p25_stat_other_role"]
    assert cons_explicit.hits[0].basis_match_status == BasisMatchStatus.MATCHES_RUN_BASIS
    assert cons_explicit.hits[0].can_substantiate_financial_figures is True

    sa_explicit = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="Standalone attrition",
            reporting_basis="STANDALONE",
            section_roles=[BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT.value],
        ),
    )
    assert [h.span_id for h in sa_explicit.hits] == ["spn_standalone_stat"]
    assert sa_explicit.hits[0].basis_match_status == BasisMatchStatus.MATCHES_RUN_BASIS
    assert sa_explicit.hits[0].can_substantiate_financial_figures is True

    cross_commentary = search_evidence(
        conn,
        RetrievalSearchRequest(
            company_id="comp_infy",
            query="Cloud Topaz AI",
            reporting_basis="STANDALONE",
            include_cross_scope_context=True,
        ),
    )
    assert [h.span_id for h in cross_commentary.hits] == ["spn_ar_mda"]
    assert cross_commentary.hits[0].basis_match_status == BasisMatchStatus.CROSS_SCOPE_CONTEXT_ONLY
    assert cross_commentary.hits[0].can_substantiate_financial_figures is False
    conn.close()
