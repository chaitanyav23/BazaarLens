# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""BL-02.1 tests for SQLite WAL, STRICT typing, table count, metric codes, and composite provenance FKs."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core.section_classification import BundledSectionRole
from app.db.connection import init_schema, open_connection
from app.db.migrations import CURRENT_SCHEMA_VERSION, get_schema_version
from app.db.repository import (
    insert_classified_evidence_span,
    insert_company,
    insert_financial_fact_with_unit_normalisation,
    insert_source_document,
)


@pytest.fixture()
def db_conn(tmp_path: Path) -> sqlite3.Connection:
    db_file = tmp_path / "test_bazaar_lens.sqlite3"
    conn = open_connection(db_file)
    init_schema(conn)
    yield conn
    conn.close()


def _seed_two_companies_and_docs(conn: sqlite3.Connection) -> None:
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
        document_id="doc_infy_q2_fy27",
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
        document_id="doc_infy_q1_fy27",
        company_id="comp_infy",
        source_organisation="NSE",
        source_url="https://nsearchives.nseindia.com/corporate/Infosys_23072026161911_Outcome23072026V1_1.pdf",
        original_filename="Infosys_23072026161911_Outcome23072026V1_1.pdf",
        document_type="QUARTERLY_FINANCIAL_RESULTS",
        published_at="2026-07-23",
        retrieved_at="2026-12-17T14:53:11Z",
        financial_year="FY2027",
        reporting_period="FY2027-Q1",
        reporting_basis_scope="BOTH",
        sha256_hash="333cc90436c5ca52e2b606733ca66ad4247c7e34b9219f291fbac3d589a46f22",
        storage_rel_path="data/processed/corpus/infosys/Infosys_23072026161911_Outcome23072026V1_1.pdf",
        page_count=193,
        ingestion_status="EXTRACTED",
    )
    insert_source_document(
        conn,
        document_id="doc_lt_q2_fy27",
        company_id="comp_lt",
        source_organisation="COMPANY_IR",
        source_url="https://investors.larsentoubro.com/upload/Quarterly/FY2027QuarterlyLnTResultsSeptember2026.pdf",
        original_filename="FY2027QuarterlyLnTResultsSeptember2026.pdf",
        document_type="QUARTERLY_FINANCIAL_RESULTS",
        published_at="2026-10-27",
        retrieved_at="2026-12-17T14:54:31Z",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        reporting_basis_scope="BOTH",
        sha256_hash="dd9f06b475b96ebdf2042c88e59b81687cff732fc8ec694b7c70a97be9117730",
        storage_rel_path="data/processed/corpus/larsen_toubro/FY2027QuarterlyLnTResultsSeptember2026.pdf",
        page_count=10,
        ingestion_status="EXTRACTED",
    )
    insert_classified_evidence_span(
        conn,
        span_id="span_infy_q2_rev",
        company_id="comp_infy",
        document_id="doc_infy_q2_fy27",
        page_number=162,
        span_kind="TABLE_ROW",
        section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
        section_heading="Condensed Consolidated Statement of Profit and Loss",
        verbatim_quote="Revenue from operations 2.16 49,244 44,490 97,454 86,769",
        extraction_method="pdfplumber-text-v1",
        created_at="2026-12-17T15:31:00Z",
    )
    insert_classified_evidence_span(
        conn,
        span_id="span_lt_q2_fin_fs",
        company_id="comp_lt",
        document_id="doc_lt_q2_fy27",
        page_number=1,
        span_kind="TABLE_ROW",
        section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
        section_heading="Statement of Unaudited Consolidated Financial Results",
        verbatim_quote="Finance cost of financial services business and finance lease activity 1,620.15",
        extraction_method="pdfplumber-text-v1",
        created_at="2026-12-17T15:31:00Z",
    )


def test_wal_fk_pragmas_schema_version_and_exact_table_count(db_conn: sqlite3.Connection) -> None:
    journal_mode = db_conn.execute("PRAGMA journal_mode;").fetchone()[0]
    fk_enabled = db_conn.execute("PRAGMA foreign_keys;").fetchone()[0]
    rt_enabled = db_conn.execute("PRAGMA recursive_triggers;").fetchone()[0]
    busy_timeout = db_conn.execute("PRAGMA busy_timeout;").fetchone()[0]
    assert journal_mode.lower() == "wal"
    assert fk_enabled == 1
    assert rt_enabled == 1
    assert busy_timeout == 10_000
    assert get_schema_version(db_conn) == CURRENT_SCHEMA_VERSION

    # Verify exact 14 physical STRICT relational tables + 1 FTS5 virtual table
    rows = db_conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'table' "
        "AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'evidence_spans_fts_%'"
    ).fetchall()
    table_names = {r["name"] for r in rows}
    expected_relational = {
        "companies",
        "source_documents",
        "evidence_spans",
        "financial_facts",
        "calculated_metrics",
        "calculated_metric_inputs",
        "research_runs",
        "generated_claims",
        "claim_evidence_links",
        "users",
        "sessions",
        "processing_jobs",
        "app_settings",
        "change_events",
    }
    assert table_names == expected_relational | {"evidence_spans_fts"}
    assert len(expected_relational) == 14


def test_strict_table_typing_rejects_wrong_column_types(db_conn: sqlite3.Connection) -> None:
    _seed_two_companies_and_docs(db_conn)
    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            """
            INSERT INTO evidence_spans (
                span_id, company_id, document_id, page_number, span_kind,
                section_role, verbatim_quote, extraction_method, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "span_bad_type",
                "comp_infy",
                "doc_infy_q2_fy27",
                "not_an_integer_page",
                "TABLE_ROW",
                "STATUTORY_FINANCIAL_STATEMENT",
                "Sample quote",
                "test-v1",
                "2026-12-17T15:32:00Z",
            ),
        )


def test_foreign_keys_reject_orphaned_documents_spans_and_facts(
    db_conn: sqlite3.Connection,
) -> None:
    _seed_two_companies_and_docs(db_conn)

    with pytest.raises(sqlite3.IntegrityError):
        insert_source_document(
            db_conn,
            document_id="doc_orphan",
            company_id="comp_missing",
            source_organisation="NSE",
            source_url="https://example.org/orphan.pdf",
            original_filename="orphan.pdf",
            document_type="QUARTERLY_FINANCIAL_RESULTS",
            published_at="2026-10-23",
            retrieved_at="2026-12-17T15:30:00Z",
            financial_year="FY2027",
            reporting_period="FY2027-Q2",
            reporting_basis_scope="CONSOLIDATED",
            sha256_hash="0" * 64,
            storage_rel_path="data/processed/orphan.pdf",
            page_count=10,
        )

    with pytest.raises(sqlite3.IntegrityError):
        insert_classified_evidence_span(
            db_conn,
            span_id="span_orphan",
            company_id="comp_infy",
            document_id="doc_missing",
            page_number=1,
            span_kind="COMMENTARY_BLOCK",
            section_role=BundledSectionRole.BUNDLED_PRESS_RELEASE,
            section_heading="Press Release",
            verbatim_quote="Orphan quote",
            extraction_method="pymupdf-text-v1",
            created_at="2026-12-17T15:30:00Z",
        )

    with pytest.raises(sqlite3.IntegrityError):
        insert_financial_fact_with_unit_normalisation(
            db_conn,
            fact_id="fact_orphan_span",
            company_id="comp_infy",
            document_id="doc_infy_q2_fy27",
            evidence_span_id="span_does_not_exist",
            metric_code="REVENUE",
            source_metric_label="Revenue from operations",
            accounting_standard="IND_AS",
            reporting_basis="CONSOLIDATED",
            financial_year="FY2027",
            reporting_period="FY2027-Q2",
            period_type="Q",
            period_end="2026-09-30",
            raw_value_text="49,244",
            raw_unit="CRORES",
            extraction_method="pdfplumber-text-v1",
            validation_status="AUTO_VALIDATED",
            created_at="2026-12-17T15:32:00Z",
        )


def test_direct_sql_rejects_cross_company_and_cross_document_provenance_violations(
    db_conn: sqlite3.Connection,
) -> None:
    """Negative provenance-integrity tests executed directly through SQL, bypassing repositories."""
    _seed_two_companies_and_docs(db_conn)

    # 1. Direct SQL: evidence_span company_id != parent source_document company_id
    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            """
            INSERT INTO evidence_spans (
                span_id, company_id, document_id, page_number, span_kind,
                section_role, section_heading, verbatim_quote, extraction_method, created_at
            ) VALUES (
                'span_bad_company', 'comp_lt', 'doc_infy_q2_fy27', 162, 'TABLE_ROW',
                'STATUTORY_FINANCIAL_STATEMENT', 'Mismatched Company Span',
                'Revenue 49,244', 'raw-sql-attack', '2026-12-17T16:00:00Z'
            )
            """
        )

    # 2. Direct SQL: financial_fact company_id != source_document company_id
    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            """
            INSERT INTO financial_facts (
                fact_id, company_id, document_id, evidence_span_id,
                metric_code, source_metric_label, accounting_standard, reporting_basis,
                financial_year, reporting_period, period_type, period_end,
                raw_value_text, currency, raw_unit, scale_multiplier,
                canonical_value_inr, display_value_crores,
                extraction_method, validation_status, created_at
            ) VALUES (
                'fact_bad_doc_company', 'comp_lt', 'doc_infy_q2_fy27', 'span_infy_q2_rev',
                'REVENUE', 'Revenue from operations', 'IND_AS', 'CONSOLIDATED',
                'FY2027', 'FY2027-Q2', 'Q', '2026-09-30',
                '49,244', 'INR', 'CRORES', '10000000', '492440000000', '49244',
                'raw-sql-attack', 'AUTO_VALIDATED', '2026-12-17T16:00:00Z'
            )
            """
        )

    # 3. Direct SQL: financial_fact evidence_span belongs to DIFFERENT document of SAME company
    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            """
            INSERT INTO financial_facts (
                fact_id, company_id, document_id, evidence_span_id,
                metric_code, source_metric_label, accounting_standard, reporting_basis,
                financial_year, reporting_period, period_type, period_end,
                raw_value_text, currency, raw_unit, scale_multiplier,
                canonical_value_inr, display_value_crores,
                extraction_method, validation_status, created_at
            ) VALUES (
                'fact_cross_doc_same_co', 'comp_infy', 'doc_infy_q1_fy27', 'span_infy_q2_rev',
                'REVENUE', 'Revenue from operations', 'IND_AS', 'CONSOLIDATED',
                'FY2027', 'FY2027-Q1', 'Q', '2026-06-30',
                '49,244', 'INR', 'CRORES', '10000000', '492440000000', '49244',
                'raw-sql-attack', 'AUTO_VALIDATED', '2026-12-17T16:00:00Z'
            )
            """
        )

    # 4. Direct SQL: financial_fact evidence_span belongs to DIFFERENT company altogether
    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            """
            INSERT INTO financial_facts (
                fact_id, company_id, document_id, evidence_span_id,
                metric_code, source_metric_label, accounting_standard, reporting_basis,
                financial_year, reporting_period, period_type, period_end,
                raw_value_text, currency, raw_unit, scale_multiplier,
                canonical_value_inr, display_value_crores,
                extraction_method, validation_status, created_at
            ) VALUES (
                'fact_cross_company_span', 'comp_infy', 'doc_infy_q2_fy27', 'span_lt_q2_fin_fs',
                'FINANCE_COSTS_FINANCIAL_SERVICES', 'Finance cost FS', 'IND_AS', 'CONSOLIDATED',
                'FY2027', 'FY2027-Q2', 'Q', '2026-09-30',
                '1,620.15', 'INR', 'CRORES', '10000000', '16201500000', '1620.15',
                'raw-sql-attack', 'AUTO_VALIDATED', '2026-12-17T16:00:00Z'
            )
            """
        )

    # 5. Direct SQL: UPDATE breaking span company or parent document company must fail
    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            "UPDATE evidence_spans SET company_id = 'comp_lt' WHERE span_id = 'span_infy_q2_rev'"
        )
    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            "UPDATE source_documents SET company_id = 'comp_lt' WHERE document_id = 'doc_infy_q2_fy27'"
        )


def test_approved_reported_component_metric_codes_accepted_and_invalid_rejected(
    db_conn: sqlite3.Connection,
) -> None:
    _seed_two_companies_and_docs(db_conn)

    # OTHER_INCOME stored as reported source component (Infosys)
    insert_financial_fact_with_unit_normalisation(
        conn=db_conn,
        fact_id="fact_infy_q2_other_inc",
        company_id="comp_infy",
        document_id="doc_infy_q2_fy27",
        evidence_span_id="span_infy_q2_rev",
        metric_code="OTHER_INCOME",
        source_metric_label="Other income, net",
        accounting_standard="IND_AS",
        reporting_basis="CONSOLIDATED",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        period_type="Q",
        period_end="2026-09-30",
        raw_value_text="848",
        raw_unit="CRORES",
        extraction_method="pdfplumber-text-v1",
        validation_status="AUTO_VALIDATED",
        created_at="2026-12-17T16:05:00Z",
    )

    # FINANCE_COSTS_FINANCIAL_SERVICES stored as reported source component (L&T)
    insert_financial_fact_with_unit_normalisation(
        conn=db_conn,
        fact_id="fact_lt_q2_fin_fs",
        company_id="comp_lt",
        document_id="doc_lt_q2_fy27",
        evidence_span_id="span_lt_q2_fin_fs",
        metric_code="FINANCE_COSTS_FINANCIAL_SERVICES",
        source_metric_label="Finance cost of financial services business and finance lease activity",
        accounting_standard="IND_AS",
        reporting_basis="CONSOLIDATED",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        period_type="Q",
        period_end="2026-09-30",
        raw_value_text="1,620.15",
        raw_unit="CRORES",
        extraction_method="pdfplumber-text-v1",
        validation_status="AUTO_VALIDATED",
        created_at="2026-12-17T16:05:00Z",
    )

    codes = {
        r["metric_code"]
        for r in db_conn.execute("SELECT metric_code FROM financial_facts").fetchall()
    }
    assert codes == {"OTHER_INCOME", "FINANCE_COSTS_FINANCIAL_SERVICES"}

    # Unapproved metric code must be rejected by SQLite CHECK
    with pytest.raises(sqlite3.IntegrityError):
        insert_financial_fact_with_unit_normalisation(
            conn=db_conn,
            fact_id="fact_bad_metric",
            company_id="comp_lt",
            document_id="doc_lt_q2_fy27",
            evidence_span_id="span_lt_q2_fin_fs",
            metric_code="ASSUMED_UNIVERSAL_EBITDA",
            source_metric_label="Assumed EBITDA",
            accounting_standard="IND_AS",
            reporting_basis="CONSOLIDATED",
            financial_year="FY2027",
            reporting_period="FY2027-Q2",
            period_type="Q",
            period_end="2026-09-30",
            raw_value_text="100",
            raw_unit="CRORES",
            extraction_method="test",
            validation_status="AUTO_VALIDATED",
            created_at="2026-12-17T16:05:00Z",
        )


def test_on_delete_restrict_prevents_provenance_destruction(
    db_conn: sqlite3.Connection,
) -> None:
    _seed_two_companies_and_docs(db_conn)
    insert_financial_fact_with_unit_normalisation(
        db_conn,
        fact_id="fact_infy_q2_rev",
        company_id="comp_infy",
        document_id="doc_infy_q2_fy27",
        evidence_span_id="span_infy_q2_rev",
        metric_code="REVENUE",
        source_metric_label="Revenue from operations",
        accounting_standard="IND_AS",
        reporting_basis="CONSOLIDATED",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        period_type="Q",
        period_end="2026-09-30",
        raw_value_text="49,244",
        raw_unit="CRORES",
        extraction_method="pdfplumber-text-v1",
        validation_status="AUTO_VALIDATED",
        created_at="2026-12-17T15:33:00Z",
    )

    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute("DELETE FROM evidence_spans WHERE span_id = 'span_infy_q2_rev'")

    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute("DELETE FROM source_documents WHERE document_id = 'doc_infy_q2_fy27'")

    db_conn.execute(
        """
        INSERT INTO research_runs (
            run_id, company_id, reporting_basis, focus_period, query_text,
            execution_mode, prompt_version, selected_doc_ids_json, llm_provider,
            llm_model_id, run_status, created_at
        ) VALUES (
            'run_1', 'comp_infy', 'CONSOLIDATED', 'FY2027-Q2', 'Revenue snapshot',
            'DETERMINISTIC_ONLY', 'bl05_det_v1', '["doc_infy_q2_fy27"]', 'UNSET',
            'UNSET', 'COMPLETED_DETERMINISTIC_ONLY', '2026-12-17T15:35:00Z'
        )
        """
    )
    db_conn.execute(
        """
        INSERT INTO generated_claims (
            claim_id, run_id, company_id, brief_section, display_order,
            epistemic_class, fact_attribution_kind, narrative_verdict,
            verdict_provenance, claim_text, deterministic_check_status
        ) VALUES (
            'claim_1', 'run_1', 'comp_infy', 'FINANCIAL_SNAPSHOT', 1,
            'VERIFIED_FACT', 'STATUTORY_FINANCIAL_FACT', NULL,
            NULL, 'Consolidated revenue was ₹49,244 Cr.', 'DETERMINISTIC_CHECKS_PASSED'
        )
        """
    )
    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            """
            INSERT INTO claim_evidence_links (
                link_id, claim_id, company_id, support_role, basis_match_status,
                span_id, fact_id, calc_id
            ) VALUES (
                'lnk_empty', 'claim_1', 'comp_infy', 'REPORTED_FACT', 'MATCHES_RUN_BASIS',
                NULL, NULL, NULL
            )
            """
        )
