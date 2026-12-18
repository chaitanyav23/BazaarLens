# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""BL-05.1 tests for SQLite v3 -> v4 migration safeguards, composite research FKs, and repositories."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core.section_classification import BundledSectionRole
from app.db.connection import init_schema, open_connection
from app.db.migrations import (
    BL02_1_SCHEMA_VERSION,
    BL04_V3_SCHEMA_VERSION,
    BL05_V4_SCHEMA_VERSION,
    CURRENT_SCHEMA_VERSION,
    SchemaMigrationError,
    get_schema_version,
    migrate_bl02_1_to_bl04_v3,
    migrate_bl02_to_bl02_1,
    migrate_bl04_v3_to_bl05_v4,
)
from app.db.repository import (
    MAX_RESEARCH_RUNS_LIST_LIMIT,
    get_evidence_span_with_document,
    get_research_run,
    insert_research_run_with_claims,
    list_research_runs,
    search_evidence_spans_fts,
    upsert_calculated_metric_with_inputs,
)

LEGACY_V1_DDL = """
CREATE TABLE companies (
    company_id TEXT PRIMARY KEY, legal_name TEXT NOT NULL, isin TEXT NOT NULL UNIQUE,
    nse_symbol TEXT UNIQUE, bse_scrip_code TEXT UNIQUE, sector TEXT NOT NULL,
    fy_end_month INTEGER NOT NULL DEFAULT 3, default_reporting_basis TEXT NOT NULL DEFAULT 'CONSOLIDATED',
    created_at TEXT NOT NULL
) STRICT;
CREATE TABLE source_documents (
    document_id TEXT PRIMARY KEY, company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    source_organisation TEXT NOT NULL, source_url TEXT NOT NULL, original_filename TEXT NOT NULL,
    document_type TEXT NOT NULL, published_at TEXT NOT NULL, retrieved_at TEXT NOT NULL,
    financial_year TEXT NOT NULL, reporting_period TEXT NOT NULL, reporting_basis_scope TEXT NOT NULL,
    document_version TEXT NOT NULL DEFAULT 'v1', sha256_hash TEXT NOT NULL UNIQUE,
    storage_rel_path TEXT NOT NULL, page_count INTEGER NOT NULL, ingestion_status TEXT NOT NULL,
    status_notes TEXT
) STRICT;
CREATE TABLE evidence_spans (
    span_rowid INTEGER PRIMARY KEY AUTOINCREMENT, span_id TEXT NOT NULL UNIQUE,
    company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    document_id TEXT NOT NULL REFERENCES source_documents(document_id) ON DELETE RESTRICT,
    page_number INTEGER NOT NULL, span_kind TEXT NOT NULL, section_heading TEXT,
    bbox_json TEXT, table_row_idx INTEGER, table_col_idx INTEGER,
    verbatim_quote TEXT NOT NULL, extraction_method TEXT NOT NULL, created_at TEXT NOT NULL
) STRICT;
CREATE VIRTUAL TABLE evidence_spans_fts USING fts5(
    section_heading, verbatim_quote, content='evidence_spans', content_rowid='span_rowid'
);
CREATE TABLE financial_facts (
    fact_id TEXT PRIMARY KEY, company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    document_id TEXT NOT NULL REFERENCES source_documents(document_id) ON DELETE RESTRICT,
    evidence_span_id TEXT NOT NULL REFERENCES evidence_spans(span_id) ON DELETE RESTRICT,
    metric_code TEXT NOT NULL, source_metric_label TEXT NOT NULL, reporting_basis TEXT NOT NULL,
    financial_year TEXT NOT NULL, reporting_period TEXT NOT NULL, period_type TEXT NOT NULL,
    period_end TEXT NOT NULL, raw_value_text TEXT NOT NULL, currency TEXT NOT NULL DEFAULT 'INR',
    raw_unit TEXT NOT NULL, scale_multiplier TEXT NOT NULL, canonical_value_inr TEXT NOT NULL,
    display_value_crores TEXT NOT NULL, extraction_method TEXT NOT NULL,
    validation_status TEXT NOT NULL, validation_notes TEXT, created_at TEXT NOT NULL
) STRICT;
CREATE TABLE calculated_metrics (
    calc_id TEXT PRIMARY KEY, company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    reporting_basis TEXT NOT NULL, calc_metric_code TEXT NOT NULL, metric_definition_note TEXT NOT NULL,
    reporting_period TEXT NOT NULL, comparison_period TEXT, formula_expression TEXT NOT NULL,
    computation_status TEXT NOT NULL, output_value TEXT, output_unit TEXT NOT NULL, computed_at TEXT NOT NULL
) STRICT;
CREATE TABLE calculated_metric_inputs (
    calc_id TEXT NOT NULL REFERENCES calculated_metrics(calc_id) ON DELETE RESTRICT,
    input_role TEXT NOT NULL,
    fact_id TEXT NOT NULL REFERENCES financial_facts(fact_id) ON DELETE RESTRICT,
    PRIMARY KEY (calc_id, input_role)
) STRICT;
CREATE TABLE research_runs (
    run_id TEXT PRIMARY KEY, company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    reporting_basis TEXT NOT NULL, focus_period TEXT NOT NULL, selected_doc_ids_json TEXT NOT NULL,
    llm_provider TEXT NOT NULL, llm_model_id TEXT NOT NULL, run_status TEXT NOT NULL, created_at TEXT NOT NULL
) STRICT;
CREATE TABLE generated_claims (
    claim_id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES research_runs(run_id) ON DELETE RESTRICT,
    brief_section TEXT NOT NULL, display_order INTEGER NOT NULL, epistemic_class TEXT NOT NULL,
    narrative_verdict TEXT, claim_text TEXT NOT NULL, verification_status TEXT NOT NULL, verification_notes TEXT
) STRICT;
CREATE TABLE claim_evidence_links (
    link_id TEXT PRIMARY KEY, claim_id TEXT NOT NULL REFERENCES generated_claims(claim_id) ON DELETE RESTRICT,
    support_role TEXT NOT NULL, span_id TEXT, fact_id TEXT, calc_id TEXT
) STRICT;
"""

_BL04_DATA_TABLES = (
    ("companies", "company_id"),
    ("source_documents", "document_id"),
    ("evidence_spans", "span_id"),
    ("financial_facts", "fact_id"),
    ("calculated_metrics", "calc_id"),
    ("calculated_metric_inputs", "calc_id, input_role"),
)


def _snapshot_bl04_tables(conn: sqlite3.Connection) -> dict[str, list[tuple]]:
    return {
        tbl: [
            tuple(r)
            for r in conn.execute(f"SELECT * FROM {tbl} ORDER BY {order_col} ASC").fetchall()
        ]
        for tbl, order_col in _BL04_DATA_TABLES
    }


def _seed_legacy_v1_populated(db_file: Path) -> None:
    """Create a populated legacy v1 DB (prior to BL-02.1/BL-04/BL-05)."""
    conn = open_connection(db_file)
    conn.executescript(LEGACY_V1_DDL)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(
        "INSERT INTO companies VALUES ('comp_infy', 'Infosys Limited', 'INE009A01021', 'INFY', '500209', 'IT', 3, 'CONSOLIDATED', '2026-12-18T10:00:00Z')"
    )
    conn.execute(
        "INSERT INTO companies VALUES ('comp_peer', 'Peer Technologies Limited', 'INE999A01099', 'PEER', '500999', 'IT', 3, 'CONSOLIDATED', '2026-12-18T10:00:00Z')"
    )
    conn.execute(
        """
        INSERT INTO source_documents VALUES (
            'doc_infy_q2', 'comp_infy', 'NSE',
            'https://example.org/infy_q2.pdf', 'infy_q2.pdf',
            'QUARTERLY_FINANCIAL_RESULTS', '2026-10-23', '2026-12-18T10:00:00Z',
            'FY2027', 'FY2027-Q2', 'BOTH', 'v1', ?,
            'data/processed/infy_q2.pdf', 195, 'EXTRACTED', NULL
        )
        """,
        ("a" * 64,),
    )
    conn.execute(
        """
        INSERT INTO source_documents VALUES (
            'doc_peer_q2', 'comp_peer', 'COMPANY_IR',
            'https://example.org/peer_q2.pdf', 'peer_q2.pdf',
            'QUARTERLY_FINANCIAL_RESULTS', '2026-10-27', '2026-12-18T10:00:00Z',
            'FY2027', 'FY2027-Q2', 'BOTH', 'v1', ?,
            'data/processed/peer_q2.pdf', 10, 'EXTRACTED', NULL
        )
        """,
        ("b" * 64,),
    )
    conn.execute(
        """
        INSERT INTO evidence_spans (
            span_id, company_id, document_id, page_number, span_kind,
            section_heading, verbatim_quote, extraction_method, created_at
        ) VALUES (
            'spn_infy_pr', 'comp_infy', 'doc_infy_q2', 25, 'COMMENTARY_BLOCK',
            '[BUNDLED_PRESS_RELEASE] IFRS – INR Press Release',
            'Operating margin was stable at 21.0% with FY27 margin guidance of 20%-22%.',
            'pymupdf-blocks-v1', '2026-12-18T10:01:00Z'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO evidence_spans (
            span_id, company_id, document_id, page_number, span_kind,
            section_heading, verbatim_quote, extraction_method, created_at
        ) VALUES (
            'spn_infy_stat', 'comp_infy', 'doc_infy_q2', 162, 'TABLE_ROW',
            'Condensed Consolidated Statement of Profit and Loss (Ind AS)',
            'Revenue from operations 49,244',
            'pymupdf-coords+pdfplumber-text-v1', '2026-12-18T10:01:00Z'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO evidence_spans (
            span_id, company_id, document_id, page_number, span_kind,
            section_heading, verbatim_quote, extraction_method, created_at
        ) VALUES (
            'spn_peer_stat', 'comp_peer', 'doc_peer_q2', 1, 'TABLE_ROW',
            'Statement of Financial Results (Ind AS)',
            'Revenue from operations 65,000',
            'test', '2026-12-18T10:01:00Z'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO financial_facts (
            fact_id, company_id, document_id, evidence_span_id,
            metric_code, source_metric_label, reporting_basis,
            financial_year, reporting_period, period_type, period_end,
            raw_value_text, currency, raw_unit, scale_multiplier,
            canonical_value_inr, display_value_crores,
            extraction_method, validation_status, validation_notes, created_at
        ) VALUES (
            'fct_infy_rev', 'comp_infy', 'doc_infy_q2', 'spn_infy_stat',
            'REVENUE', 'Revenue from operations', 'CONSOLIDATED',
            'FY2027', 'FY2027-Q2', 'Q', '2026-09-30',
            '49,244', 'INR', 'CRORES', '10000000', '492440000000', '49244',
            'test', 'AUTO_VALIDATED', 'IND_AS statement; sample.', '2026-12-18T10:02:00Z'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO financial_facts (
            fact_id, company_id, document_id, evidence_span_id,
            metric_code, source_metric_label, reporting_basis,
            financial_year, reporting_period, period_type, period_end,
            raw_value_text, currency, raw_unit, scale_multiplier,
            canonical_value_inr, display_value_crores,
            extraction_method, validation_status, validation_notes, created_at
        ) VALUES (
            'fct_infy_op', 'comp_infy', 'doc_infy_q2', 'spn_infy_pr',
            'OPERATING_PROFIT_REPORTED', 'Operating profit', 'CONSOLIDATED',
            'FY2027', 'FY2027-Q2', 'Q', '2026-09-30',
            '10,330', 'INR', 'CRORES', '10000000', '103300000000', '10330',
            'test', 'AUTO_VALIDATED', 'IFRS_INR statement; sample.', '2026-12-18T10:02:00Z'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO financial_facts (
            fact_id, company_id, document_id, evidence_span_id,
            metric_code, source_metric_label, reporting_basis,
            financial_year, reporting_period, period_type, period_end,
            raw_value_text, currency, raw_unit, scale_multiplier,
            canonical_value_inr, display_value_crores,
            extraction_method, validation_status, validation_notes, created_at
        ) VALUES (
            'fct_peer_rev', 'comp_peer', 'doc_peer_q2', 'spn_peer_stat',
            'REVENUE', 'Revenue from operations', 'CONSOLIDATED',
            'FY2027', 'FY2027-Q2', 'Q', '2026-09-30',
            '65,000', 'INR', 'CRORES', '10000000', '650000000000', '65000',
            'test', 'AUTO_VALIDATED', 'IND_AS statement; sample.', '2026-12-18T10:02:00Z'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO financial_facts (
            fact_id, company_id, document_id, evidence_span_id,
            metric_code, source_metric_label, reporting_basis,
            financial_year, reporting_period, period_type, period_end,
            raw_value_text, currency, raw_unit, scale_multiplier,
            canonical_value_inr, display_value_crores,
            extraction_method, validation_status, validation_notes, created_at
        ) VALUES (
            'fct_peer_op', 'comp_peer', 'doc_peer_q2', 'spn_peer_stat',
            'OPERATING_PROFIT_REPORTED', 'Operating profit', 'CONSOLIDATED',
            'FY2027', 'FY2027-Q2', 'Q', '2026-09-30',
            '13,000', 'INR', 'CRORES', '10000000', '130000000000', '13000',
            'test', 'AUTO_VALIDATED', 'IND_AS statement; sample.', '2026-12-18T10:02:00Z'
        )
        """
    )
    conn.execute("INSERT INTO evidence_spans_fts(evidence_spans_fts) VALUES ('rebuild');")
    conn.commit()
    conn.close()


def _build_populated_v3_database(db_file: Path) -> None:
    """Create a populated BL-04 v3 database by upgrading cleanly through v1 -> v2 -> v3."""
    _seed_legacy_v1_populated(db_file)
    conn = open_connection(db_file)
    assert migrate_bl02_to_bl02_1(conn) is True
    assert get_schema_version(conn) == BL02_1_SCHEMA_VERSION
    assert migrate_bl02_1_to_bl04_v3(conn) is True
    assert get_schema_version(conn) == BL04_V3_SCHEMA_VERSION

    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_infy_margin",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_version="op_margin_ifrs_op_rep_over_rev_v1",
        metric_definition_note="Consolidated operating margin.",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 / 49244 * 100",
        computation_status="COMPUTED",
        output_value="20.98",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:03:00Z",
        inputs=[
            ("CURRENT_OPERATING_PROFIT_REPORTED", "fct_infy_op"),
            ("CURRENT_REVENUE", "fct_infy_rev"),
        ],
    )
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_peer_margin",
        company_id="comp_peer",
        reporting_basis="CONSOLIDATED",
        accounting_basis="IND_AS",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_version="op_margin_indas_proxy_over_rev_v1",
        metric_definition_note="Peer consolidated operating margin.",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="13000 / 65000 * 100",
        computation_status="COMPUTED",
        output_value="20.00",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:03:00Z",
        inputs=[
            ("CURRENT_OPERATING_PROFIT_REPORTED", "fct_peer_op"),
            ("CURRENT_REVENUE", "fct_peer_rev"),
        ],
    )
    conn.commit()
    conn.close()


def _valid_run_dict(
    *,
    run_id: str = "run_infy_1",
    company_id: str = "comp_infy",
    reporting_basis: str = "CONSOLIDATED",
    created_at: str = "2026-12-18T12:00:00Z",
) -> dict:
    return {
        "run_id": run_id,
        "company_id": company_id,
        "reporting_basis": reporting_basis,
        "focus_period": "FY2027-Q2",
        "query_text": "Margin analysis",
        "execution_mode": "DETERMINISTIC_ONLY",
        "prompt_version": "bl05_det_v1",
        "selected_doc_ids": ["doc_infy_q2"] if company_id == "comp_infy" else ["doc_peer_q2"],
        "llm_provider": "NONE",
        "llm_model_id": "NONE",
        "run_status": "COMPLETED_DETERMINISTIC_ONLY",
        "created_at": created_at,
    }


def _valid_claim_dict(
    *,
    claim_id: str = "clm_1",
    brief_section: str = "FINANCIAL_SNAPSHOT",
    display_order: int = 1,
    epistemic_class: str = "VERIFIED_FACT",
    fact_attribution_kind: str | None = "STATUTORY_FINANCIAL_FACT",
    narrative_verdict: str | None = None,
    verdict_provenance: str | None = None,
    span_id: str | None = None,
    fact_id: str | None = "fct_infy_rev",
    calc_id: str | None = None,
    support_role: str = "REPORTED_FACT",
    basis_match_status: str = "MATCHES_RUN_BASIS",
    evidence_gap_type: str | None = None,
) -> dict:
    link: dict = {
        "link_id": f"lnk_{claim_id}",
        "support_role": support_role,
        "basis_match_status": basis_match_status,
    }
    if span_id is not None:
        link["span_id"] = span_id
    if fact_id is not None:
        link["fact_id"] = fact_id
    if calc_id is not None:
        link["calc_id"] = calc_id

    return {
        "claim_id": claim_id,
        "brief_section": brief_section,
        "display_order": display_order,
        "epistemic_class": epistemic_class,
        "fact_attribution_kind": fact_attribution_kind,
        "narrative_verdict": narrative_verdict,
        "verdict_provenance": verdict_provenance,
        "claim_text": "Reported figure or interpretation.",
        "deterministic_check_status": "DETERMINISTIC_CHECKS_PASSED",
        "evidence_gap_type": evidence_gap_type,
        "evidence_links": [link],
    }


def test_fresh_v4_init_and_table_count_and_idempotency(tmp_path: Path) -> None:
    db_file = tmp_path / "fresh_v4.sqlite3"
    conn = open_connection(db_file)
    init_schema(conn)

    assert get_schema_version(conn) == CURRENT_SCHEMA_VERSION == 5
    assert conn.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []

    tables = {
        r["name"]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'evidence_spans_fts_%'"
        ).fetchall()
    }
    assert len(tables) == 15
    assert "evidence_spans_fts" in tables

    assert migrate_bl04_v3_to_bl05_v4(conn) is False
    init_schema(conn)
    assert get_schema_version(conn) == 5
    conn.close()


def test_populated_v3_database_migrates_cleanly_to_v4_and_preserves_exact_rows(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "pop_v3.sqlite3"
    _build_populated_v3_database(db_file)

    conn = open_connection(db_file)
    assert get_schema_version(conn) == BL04_V3_SCHEMA_VERSION
    pre_snapshot = _snapshot_bl04_tables(conn)

    assert migrate_bl04_v3_to_bl05_v4(conn) is True
    assert get_schema_version(conn) == BL05_V4_SCHEMA_VERSION
    assert conn.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []

    post_snapshot = _snapshot_bl04_tables(conn)
    assert post_snapshot == pre_snapshot

    # FTS5 external-content index remains consistent and searchable
    conn.execute("INSERT INTO evidence_spans_fts(evidence_spans_fts) VALUES ('integrity-check');")
    hits = search_evidence_spans_fts(
        conn,
        company_id="comp_infy",
        fts_query='"operating margin"',
        section_role=BundledSectionRole.BUNDLED_PRESS_RELEASE,
    )
    assert [h["span_id"] for h in hits] == ["spn_infy_pr"]
    conn.close()


def test_v3_with_preexisting_claim_links_index_migrates_cleanly_to_v4(tmp_path: Path) -> None:
    """Genuine BL-04 v3 DBs created from schema.sql already contain idx_claim_links_claim."""
    db_file = tmp_path / "pop_v3_with_idx.sqlite3"
    _build_populated_v3_database(db_file)

    conn = open_connection(db_file)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_claim_links_claim ON claim_evidence_links(claim_id);")
    conn.commit()
    pre_snapshot = _snapshot_bl04_tables(conn)

    assert migrate_bl04_v3_to_bl05_v4(conn) is True
    assert get_schema_version(conn) == BL05_V4_SCHEMA_VERSION == 4
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    assert _snapshot_bl04_tables(conn) == pre_snapshot
    conn.close()


def test_populated_chained_v1_to_v4_via_direct_migration_and_init_schema(
    tmp_path: Path,
) -> None:
    for runner_name, runner, expected_ver in (
        ("direct_migrate", migrate_bl04_v3_to_bl05_v4, BL05_V4_SCHEMA_VERSION),
        ("init_schema", init_schema, CURRENT_SCHEMA_VERSION),
    ):
        db_file = tmp_path / f"chained_v1_{runner_name}.sqlite3"
        _seed_legacy_v1_populated(db_file)

        conn = open_connection(db_file)
        assert get_schema_version(conn) == 0
        pre_companies = [tuple(r) for r in conn.execute("SELECT company_id, legal_name, isin FROM companies ORDER BY company_id").fetchall()]
        pre_docs = [tuple(r) for r in conn.execute("SELECT document_id, company_id, sha256_hash FROM source_documents ORDER BY document_id").fetchall()]
        pre_fact_ids = [r[0] for r in conn.execute("SELECT fact_id FROM financial_facts ORDER BY fact_id").fetchall()]

        runner(conn)
        assert get_schema_version(conn) == expected_ver
        assert not conn.in_transaction
        assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
        conn.execute("INSERT INTO evidence_spans_fts(evidence_spans_fts) VALUES ('integrity-check');")

        post_companies = [tuple(r) for r in conn.execute("SELECT company_id, legal_name, isin FROM companies ORDER BY company_id").fetchall()]
        post_docs = [tuple(r) for r in conn.execute("SELECT document_id, company_id, sha256_hash FROM source_documents ORDER BY document_id").fetchall()]
        post_facts = {
            r["fact_id"]: (r["accounting_standard"], r["canonical_value_inr"])
            for r in conn.execute(
                "SELECT fact_id, accounting_standard, canonical_value_inr FROM financial_facts"
            ).fetchall()
        }
        assert post_companies == pre_companies
        assert post_docs == pre_docs
        assert sorted(post_facts) == pre_fact_ids
        assert post_facts == {
            "fct_infy_op": ("IFRS_INR", "103300000000"),
            "fct_infy_rev": ("IND_AS", "492440000000"),
            "fct_peer_op": ("IND_AS", "130000000000"),
            "fct_peer_rev": ("IND_AS", "650000000000"),
        }
        conn.close()


def test_v4_migration_rejects_active_caller_transaction_without_commit_or_rollback(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "active_tx_v3.sqlite3"
    _build_populated_v3_database(db_file)

    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")

    conn.execute(
        "INSERT INTO companies VALUES ('comp_pending', 'Pending Co', 'INE999A01001', 'PEND', '500998', 'IT', 3, 'CONSOLIDATED', '2026-12-18T12:00:00Z')"
    )
    assert conn.in_transaction is True

    with pytest.raises(SchemaMigrationError, match="caller transaction is active"):
        migrate_bl04_v3_to_bl05_v4(conn)

    assert conn.in_transaction is True
    assert get_schema_version(conn) == BL04_V3_SCHEMA_VERSION
    assert conn.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
    assert (
        conn.execute("SELECT COUNT(*) FROM companies WHERE company_id = 'comp_pending'").fetchone()[0]
        == 1
    )

    conn.rollback()
    assert conn.in_transaction is False
    assert (
        conn.execute("SELECT COUNT(*) FROM companies WHERE company_id = 'comp_pending'").fetchone()[0]
        == 0
    )

    assert migrate_bl04_v3_to_bl05_v4(conn) is True
    assert get_schema_version(conn) == BL05_V4_SCHEMA_VERSION
    conn.close()


@pytest.mark.parametrize("initial_fk", [0, 1])
@pytest.mark.parametrize("non_empty_table", ["research_runs", "generated_claims", "claim_evidence_links"])
def test_v4_migration_refuses_non_empty_legacy_research_tables_and_preserves_fk(
    tmp_path: Path,
    initial_fk: int,
    non_empty_table: str,
) -> None:
    db_file = tmp_path / f"legacy_{non_empty_table}_{initial_fk}.sqlite3"
    _build_populated_v3_database(db_file)
    seed = open_connection(db_file)
    if non_empty_table in {"research_runs", "generated_claims", "claim_evidence_links"}:
        seed.execute(
            """
            INSERT INTO research_runs VALUES (
                'run_legacy', 'comp_infy', 'CONSOLIDATED', 'FY2027-Q2',
                '["doc_infy_q2"]', 'UNSET', 'UNSET', 'COMPLETED_VERIFIED', '2026-12-18T11:00:00Z'
            )
            """
        )
    if non_empty_table in {"generated_claims", "claim_evidence_links"}:
        seed.execute(
            """
            INSERT INTO generated_claims VALUES (
                'clm_legacy', 'run_legacy', 'FINANCIAL_SNAPSHOT', 1, 'VERIFIED_FACT',
                NULL, 'Legacy claim', 'VERIFIED', NULL
            )
            """
        )
    if non_empty_table == "claim_evidence_links":
        seed.execute(
            """
            INSERT INTO claim_evidence_links VALUES (
                'lnk_legacy', 'clm_legacy', 'REPORTED_FACT', NULL, 'fct_infy_rev', NULL
            )
            """
        )
    seed.commit()
    seed.close()

    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA foreign_keys = {'ON' if initial_fk else 'OFF'};")

    with pytest.raises(SchemaMigrationError, match="non-empty legacy v3 research tables"):
        migrate_bl04_v3_to_bl05_v4(conn)

    assert not conn.in_transaction
    assert get_schema_version(conn) == BL04_V3_SCHEMA_VERSION
    assert int(conn.execute("PRAGMA foreign_keys;").fetchone()[0]) == initial_fk
    conn.close()


@pytest.mark.parametrize("initial_fk", [0, 1])
def test_v4_migration_preserves_initial_fk_on_success(tmp_path: Path, initial_fk: int) -> None:
    ok_db = tmp_path / f"v4_fk_{initial_fk}_ok.sqlite3"
    _build_populated_v3_database(ok_db)
    conn_ok = sqlite3.connect(str(ok_db))
    conn_ok.row_factory = sqlite3.Row
    conn_ok.execute(f"PRAGMA foreign_keys = {'ON' if initial_fk else 'OFF'};")

    assert migrate_bl04_v3_to_bl05_v4(conn_ok) is True
    assert get_schema_version(conn_ok) == BL05_V4_SCHEMA_VERSION
    assert int(conn_ok.execute("PRAGMA foreign_keys;").fetchone()[0]) == initial_fk
    conn_ok.close()


@pytest.mark.parametrize("initial_fk", [0, 1])
def test_v4_migration_mid_ddl_failure_rolls_back_and_restores_fk(
    tmp_path: Path,
    initial_fk: int,
) -> None:
    db_file = tmp_path / f"v4_mid_ddl_{initial_fk}.sqlite3"
    _build_populated_v3_database(db_file)

    inspect_conn = open_connection(db_file)
    pre_snapshot = _snapshot_bl04_tables(inspect_conn)
    inspect_conn.close()

    class _MidDdlFailConn:
        def __init__(self, inner: sqlite3.Connection) -> None:
            self._inner = inner
            self.dropped_legacy_tables = False
            self.created_unique_indexes = 0

        @property
        def in_transaction(self) -> bool:
            return self._inner.in_transaction

        def execute(self, sql: str, *args, **kwargs):
            upper = sql.upper()
            if "CREATE UNIQUE INDEX" in upper:
                self.created_unique_indexes += 1
            elif "DROP TABLE RESEARCH_RUNS" in upper:
                self.dropped_legacy_tables = True
            elif self.dropped_legacy_tables and "CREATE TABLE CLAIM_EVIDENCE_LINKS" in upper:
                raise sqlite3.OperationalError("Simulated mid-DDL disk failure after drops")
            return self._inner.execute(sql, *args, **kwargs)

    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA foreign_keys = {'ON' if initial_fk else 'OFF'};")
    proxy = _MidDdlFailConn(conn)

    with pytest.raises(sqlite3.OperationalError, match="Simulated mid-DDL disk failure"):
        migrate_bl04_v3_to_bl05_v4(proxy)  # type: ignore[arg-type]

    # Confirm failure genuinely happened AFTER indexes were added & legacy tables dropped
    assert proxy.created_unique_indexes == 3
    assert proxy.dropped_legacy_tables is True
    assert not conn.in_transaction
    assert get_schema_version(conn) == BL04_V3_SCHEMA_VERSION
    assert int(conn.execute("PRAGMA foreign_keys;").fetchone()[0]) == initial_fk

    # Verify DDL rollback restored v3 schema & removed partial v4 indexes
    indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
    assert "idx_spans_id_company" not in indexes
    assert "idx_facts_id_company" not in indexes
    assert "idx_calcs_id_company" not in indexes
    assert "deterministic_check_status" not in {
        r[1] for r in conn.execute("PRAGMA table_info(generated_claims);").fetchall()
    }
    assert "execution_mode" not in {
        r[1] for r in conn.execute("PRAGMA table_info(research_runs);").fetchall()
    }
    assert _snapshot_bl04_tables(conn) == pre_snapshot
    conn.close()


@pytest.mark.parametrize("initial_fk", [0, 1])
def test_v4_migration_fk_check_failure_rolls_back_and_restores_fk(
    tmp_path: Path,
    initial_fk: int,
) -> None:
    db_file = tmp_path / f"v4_fk_check_fail_{initial_fk}.sqlite3"
    _build_populated_v3_database(db_file)

    corrupt = sqlite3.connect(str(db_file))
    corrupt.execute("PRAGMA foreign_keys = OFF;")
    corrupt.execute(
        "UPDATE calculated_metric_inputs SET fact_id = 'fct_nonexistent' WHERE calc_id = 'calc_infy_margin'"
    )
    corrupt.commit()
    corrupt.close()

    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA foreign_keys = {'ON' if initial_fk else 'OFF'};")

    with pytest.raises(SchemaMigrationError, match="provenance FK violations"):
        migrate_bl04_v3_to_bl05_v4(conn)

    assert not conn.in_transaction
    assert get_schema_version(conn) == BL04_V3_SCHEMA_VERSION
    assert int(conn.execute("PRAGMA foreign_keys;").fetchone()[0]) == initial_fk
    indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
    assert "idx_spans_id_company" not in indexes
    assert "deterministic_check_status" not in {
        r[1] for r in conn.execute("PRAGMA table_info(generated_claims);").fetchall()
    }
    conn.close()


@pytest.mark.parametrize("initial_fk", [0, 1])
@pytest.mark.parametrize("fail_rollback_too", [False, True])
def test_v4_migration_cleanup_failure_does_not_mask_original_exception(
    tmp_path: Path,
    initial_fk: int,
    fail_rollback_too: bool,
) -> None:
    db_file = tmp_path / f"v4_cleanup_{initial_fk}_{fail_rollback_too}.sqlite3"
    _build_populated_v3_database(db_file)
    seed = open_connection(db_file)
    seed.execute(
        """
        INSERT INTO research_runs VALUES (
            'run_legacy', 'comp_infy', 'CONSOLIDATED', 'FY2027-Q2',
            '["doc_infy_q2"]', 'UNSET', 'UNSET', 'COMPLETED_VERIFIED', '2026-12-18T11:00:00Z'
        )
        """
    )
    seed.commit()
    seed.close()

    expected_restore_sql = f"PRAGMA FOREIGN_KEYS = {'ON' if initial_fk else 'OFF'}"

    class _MaskCheckConn:
        def __init__(self, inner: sqlite3.Connection) -> None:
            self._inner = inner
            self._off_done = False

        @property
        def in_transaction(self) -> bool:
            return self._inner.in_transaction

        def execute(self, sql: str, *args, **kwargs):
            upper = sql.strip().upper()
            if not self._off_done and upper == "PRAGMA FOREIGN_KEYS = OFF;":
                self._off_done = True
            elif fail_rollback_too and self._off_done and upper == "ROLLBACK;":
                self._inner.execute("ROLLBACK;")
                raise RuntimeError("Simulated cleanup failure during ROLLBACK")
            elif self._off_done and upper.startswith(expected_restore_sql):
                raise RuntimeError("Simulated cleanup failure during PRAGMA foreign_keys restore")
            return self._inner.execute(sql, *args, **kwargs)

    inner_conn = sqlite3.connect(str(db_file))
    inner_conn.row_factory = sqlite3.Row
    inner_conn.execute(f"PRAGMA foreign_keys = {'ON' if initial_fk else 'OFF'};")
    proxy = _MaskCheckConn(inner_conn)

    with pytest.raises(SchemaMigrationError, match="non-empty legacy v3 research tables") as exc_info:
        migrate_bl04_v3_to_bl05_v4(proxy)  # type: ignore[arg-type]

    notes = getattr(exc_info.value, "__notes__", [])
    target_tag = "ON" if initial_fk else "OFF"
    assert any(f"PRAGMA foreign_keys={target_tag}" in note for note in notes)
    if fail_rollback_too:
        assert any("rollback failed" in note for note in notes)
    assert get_schema_version(inner_conn) == BL04_V3_SCHEMA_VERSION
    inner_conn.close()


def test_v4_migration_idempotency_checks_complete_schema(tmp_path: Path) -> None:
    # 1. Complete v4 schema with outdated user_version = 3 -> repairs user_version safely
    complete_db = tmp_path / "complete_outdated_ver.sqlite3"
    _build_populated_v3_database(complete_db)
    conn1 = open_connection(complete_db)
    assert migrate_bl04_v3_to_bl05_v4(conn1) is True
    conn1.execute("PRAGMA user_version = 3;")
    assert migrate_bl04_v3_to_bl05_v4(conn1) is False
    assert get_schema_version(conn1) == BL05_V4_SCHEMA_VERSION == 4
    conn1.close()

    # 2. Missing v4 parent unique index with user_version = 3 -> rejected without stamping v4
    missing_idx_db = tmp_path / "missing_idx.sqlite3"
    _build_populated_v3_database(missing_idx_db)
    conn2 = open_connection(missing_idx_db)
    assert migrate_bl04_v3_to_bl05_v4(conn2) is True
    conn2.execute("DROP INDEX idx_calcs_id_company;")
    conn2.execute("PRAGMA user_version = 3;")
    with pytest.raises(SchemaMigrationError, match="idx_calcs_id_company"):
        migrate_bl04_v3_to_bl05_v4(conn2)
    assert get_schema_version(conn2) == 3
    conn2.close()

    # 3. Missing v4 column on research_runs/claim_evidence_links -> rejected without stamping v4
    missing_col_db = tmp_path / "missing_col.sqlite3"
    _build_populated_v3_database(missing_col_db)
    conn3 = open_connection(missing_col_db)
    assert migrate_bl04_v3_to_bl05_v4(conn3) is True
    conn3.execute("PRAGMA foreign_keys = OFF;")
    conn3.execute("DROP TABLE research_runs;")
    conn3.execute(
        """
        CREATE TABLE research_runs (
            run_id TEXT PRIMARY KEY, company_id TEXT NOT NULL, reporting_basis TEXT NOT NULL,
            focus_period TEXT NOT NULL, selected_doc_ids_json TEXT NOT NULL,
            llm_provider TEXT NOT NULL, llm_model_id TEXT NOT NULL,
            run_status TEXT NOT NULL, created_at TEXT NOT NULL
        ) STRICT;
        """
    )
    conn3.execute("PRAGMA foreign_keys = ON;")
    conn3.execute("PRAGMA user_version = 3;")
    with pytest.raises(SchemaMigrationError, match="research_runs missing columns"):
        migrate_bl04_v3_to_bl05_v4(conn3)
    assert get_schema_version(conn3) == 3
    conn3.close()

    # 4. Partially upgraded v3 DB (only idx_spans_id_company added) -> rejected without stamping v4
    partial_v3_db = tmp_path / "partial_v3.sqlite3"
    _build_populated_v3_database(partial_v3_db)
    conn4 = open_connection(partial_v3_db)
    conn4.execute("CREATE UNIQUE INDEX idx_spans_id_company ON evidence_spans(span_id, company_id);")
    conn4.commit()
    with pytest.raises(SchemaMigrationError, match="Partially upgraded or inconsistent BL-05 v4 schema"):
        migrate_bl04_v3_to_bl05_v4(conn4)
    assert get_schema_version(conn4) == 3
    assert "deterministic_check_status" not in {
        r[1] for r in conn4.execute("PRAGMA table_info(generated_claims);").fetchall()
    }
    conn4.close()


def test_v4_sql_constraints_block_cross_company_links_multi_anchor_and_invalid_enums(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "v4_constraints.sqlite3"
    _build_populated_v3_database(db_file)
    conn = open_connection(db_file)
    init_schema(conn)

    conn.execute(
        """
        INSERT INTO research_runs (
            run_id, company_id, reporting_basis, focus_period, query_text,
            execution_mode, prompt_version, selected_doc_ids_json, llm_provider,
            llm_model_id, run_status, created_at
        ) VALUES (
            'run_infy_1', 'comp_infy', 'CONSOLIDATED', 'FY2027-Q2', 'Margin analysis',
            'DETERMINISTIC_ONLY', 'bl05_v1', '["doc_infy_q2"]', 'NONE', 'NONE',
            'COMPLETED_DETERMINISTIC_ONLY', '2026-12-18T12:00:00Z'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO generated_claims (
            claim_id, run_id, company_id, brief_section, display_order,
            epistemic_class, fact_attribution_kind, narrative_verdict,
            verdict_provenance, claim_text, deterministic_check_status,
            semantic_review_status
        ) VALUES (
            'clm_infy_1', 'run_infy_1', 'comp_infy', 'FINANCIAL_SNAPSHOT', 1,
            'VERIFIED_FACT', 'STATUTORY_FINANCIAL_FACT', NULL,
            NULL, 'Revenue was INR 49,244 Cr.', 'DETERMINISTIC_CHECKS_PASSED',
            'NOT_REVIEWED'
        )
        """
    )

    # 1. Legacy run_status rejected
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO research_runs (
                run_id, company_id, reporting_basis, focus_period, query_text,
                execution_mode, prompt_version, selected_doc_ids_json, llm_provider,
                llm_model_id, run_status, created_at
            ) VALUES (
                'run_bad_status', 'comp_infy', 'CONSOLIDATED', 'FY2027-Q2', 'q',
                'DETERMINISTIC_ONLY', 'bl05_v1', '[]', 'NONE', 'NONE',
                'COMPLETED_VERIFIED', '2026-12-18T12:00:00Z'
            )
            """
        )

    # 2. Cross-company generated_claims rejected
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO generated_claims (
                claim_id, run_id, company_id, brief_section, display_order,
                epistemic_class, fact_attribution_kind, claim_text, deterministic_check_status
            ) VALUES (
                'clm_cross_co', 'run_infy_1', 'comp_peer', 'FINANCIAL_SNAPSHOT', 2,
                'VERIFIED_FACT', 'STATUTORY_FINANCIAL_FACT',
                'Bad cross-company claim', 'DETERMINISTIC_CHECKS_PASSED'
            )
            """
        )

    # 3. Independently verified cross-company links blocked for span_id, fact_id, AND calc_id
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO claim_evidence_links (
                link_id, claim_id, company_id, support_role, basis_match_status, span_id
            ) VALUES ('lnk_bad_span', 'clm_infy_1', 'comp_infy', 'FOOTNOTE_CONTEXT', 'MATCHES_RUN_BASIS', 'spn_peer_stat')
            """
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO claim_evidence_links (
                link_id, claim_id, company_id, support_role, basis_match_status, fact_id
            ) VALUES ('lnk_bad_fact', 'clm_infy_1', 'comp_infy', 'REPORTED_FACT', 'MATCHES_RUN_BASIS', 'fct_peer_rev')
            """
        )
    # Matching (claim_id, company_id) = ('clm_infy_1', 'comp_infy'), peer calc_id = 'calc_peer_margin':
    # strictly isolates FOREIGN KEY (calc_id, company_id) -> calculated_metrics(calc_id, company_id).
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO claim_evidence_links (
                link_id, claim_id, company_id, support_role, basis_match_status, calc_id
            ) VALUES ('lnk_bad_calc', 'clm_infy_1', 'comp_infy', 'SUPPORTING_CALCULATION', 'MATCHES_RUN_BASIS', 'calc_peer_margin')
            """
        )

    # 4. Zero-anchor and multi-anchor (2 & 3 anchors) rejected by XOR CHECK
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO claim_evidence_links (
                link_id, claim_id, company_id, support_role, basis_match_status, span_id, fact_id, calc_id
            ) VALUES ('lnk_zero', 'clm_infy_1', 'comp_infy', 'REPORTED_FACT', 'MATCHES_RUN_BASIS', NULL, NULL, NULL)
            """
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO claim_evidence_links (
                link_id, claim_id, company_id, support_role, basis_match_status, span_id, fact_id, calc_id
            ) VALUES ('lnk_two', 'clm_infy_1', 'comp_infy', 'REPORTED_FACT', 'MATCHES_RUN_BASIS', 'spn_infy_pr', 'fct_infy_rev', NULL)
            """
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO claim_evidence_links (
                link_id, claim_id, company_id, support_role, basis_match_status, span_id, fact_id, calc_id
            ) VALUES ('lnk_three', 'clm_infy_1', 'comp_infy', 'REPORTED_FACT', 'MATCHES_RUN_BASIS', 'spn_infy_pr', 'fct_infy_rev', 'calc_infy_margin')
            """
        )

    # 5. M-1: Omitting basis_match_status rejected by SQL NOT NULL (never silently defaults)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO claim_evidence_links (
                link_id, claim_id, company_id, support_role, span_id
            ) VALUES ('lnk_missing_basis', 'clm_infy_1', 'comp_infy', 'MANAGEMENT_NARRATIVE', 'spn_infy_pr')
            """
        )

    # 6. M-2: Both directions of provenance pairing rejected by SQL CHECK constraints
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO generated_claims (
                claim_id, run_id, company_id, brief_section, display_order,
                epistemic_class, fact_attribution_kind, claim_text, deterministic_check_status
            ) VALUES (
                'clm_vf_no_attr', 'run_infy_1', 'comp_infy', 'FINANCIAL_SNAPSHOT', 2,
                'VERIFIED_FACT', NULL, 'Missing attribution', 'DETERMINISTIC_CHECKS_PASSED'
            )
            """
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO generated_claims (
                claim_id, run_id, company_id, brief_section, display_order,
                epistemic_class, fact_attribution_kind, claim_text, deterministic_check_status
            ) VALUES (
                'clm_interp_with_attr', 'run_infy_1', 'comp_infy', 'NARRATIVE_VS_NUMBERS', 2,
                'MODEL_INTERPRETATION', 'SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT', 'Disallowed attr', 'DETERMINISTIC_CHECKS_PASSED'
            )
            """
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO generated_claims (
                claim_id, run_id, company_id, brief_section, display_order,
                epistemic_class, narrative_verdict, verdict_provenance, claim_text, deterministic_check_status
            ) VALUES (
                'clm_verdict_no_prov', 'run_infy_1', 'comp_infy', 'NARRATIVE_VS_NUMBERS', 2,
                'MODEL_INTERPRETATION', 'SUPPORTED', NULL, 'Missing verdict provenance', 'DETERMINISTIC_CHECKS_PASSED'
            )
            """
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO generated_claims (
                claim_id, run_id, company_id, brief_section, display_order,
                epistemic_class, narrative_verdict, verdict_provenance, claim_text, deterministic_check_status
            ) VALUES (
                'clm_prov_no_verdict', 'run_infy_1', 'comp_infy', 'NARRATIVE_VS_NUMBERS', 2,
                'MODEL_INTERPRETATION', NULL, 'MODEL_ASSESSED', 'Missing verdict', 'DETERMINISTIC_CHECKS_PASSED'
            )
            """
        )

    # 7. Invalid mechanical/semantic/provenance/attribution/gap/basis enums rejected
    for bad_col, bad_val in (
        ("deterministic_check_status", "VERIFIED"),
        ("semantic_review_status", "AUTO_APPROVED"),
        ("fact_attribution_kind", "UNVERIFIED_SOURCE"),
        ("verdict_provenance", "LLM_VERIFIED"),
        ("evidence_gap_type", "UNKNOWN_GAP"),
    ):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                f"""
                INSERT INTO generated_claims (
                    claim_id, run_id, company_id, brief_section, display_order,
                    epistemic_class, fact_attribution_kind, narrative_verdict,
                    verdict_provenance, claim_text, deterministic_check_status,
                    semantic_review_status, evidence_gap_type
                ) VALUES (
                    'clm_bad_{bad_col}', 'run_infy_1', 'comp_infy', 'NARRATIVE_VS_NUMBERS', 9,
                    '{'VERIFIED_FACT' if bad_col == 'fact_attribution_kind' else 'MODEL_INTERPRETATION'}',
                    {repr(bad_val) if bad_col == 'fact_attribution_kind' else 'NULL'},
                    {'NULL' if bad_col == 'fact_attribution_kind' else "'SUPPORTED'"},
                    {repr(bad_val) if bad_col == 'verdict_provenance' else ('NULL' if bad_col == 'fact_attribution_kind' else "'MODEL_ASSESSED'")},
                    'x',
                    {repr(bad_val) if bad_col == 'deterministic_check_status' else "'DETERMINISTIC_CHECKS_PASSED'"},
                    {repr(bad_val) if bad_col == 'semantic_review_status' else "'NOT_REVIEWED'"},
                    {repr(bad_val) if bad_col == 'evidence_gap_type' else 'NULL'}
                )
                """
            )

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO claim_evidence_links (
                link_id, claim_id, company_id, support_role, basis_match_status, span_id
            ) VALUES ('lnk_bad_basis', 'clm_infy_1', 'comp_infy', 'MANAGEMENT_NARRATIVE', 'WRONG_BASIS', 'spn_infy_pr')
            """
        )

    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    conn.close()


def test_all_defined_enum_values_accepted_by_sql_and_repository(tmp_path: Path) -> None:
    db_file = tmp_path / "all_enums.sqlite3"
    _build_populated_v3_database(db_file)
    conn = open_connection(db_file)
    init_schema(conn)

    claims: list[dict] = []
    idx = 0
    for attr in ("STATUTORY_FINANCIAL_FACT", "SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT"):
        idx += 1
        claims.append(
            _valid_claim_dict(
                claim_id=f"clm_attr_{idx}",
                display_order=idx,
                epistemic_class="VERIFIED_FACT",
                fact_attribution_kind=attr,
                fact_id="fct_infy_rev",
            )
        )
    for prov in ("MODEL_ASSESSED", "DETERMINISTIC_SYSTEM", "HUMAN_REVIEWED"):
        idx += 1
        claims.append(
            _valid_claim_dict(
                claim_id=f"clm_prov_{idx}",
                brief_section="NARRATIVE_VS_NUMBERS",
                display_order=idx,
                epistemic_class="MODEL_INTERPRETATION",
                fact_attribution_kind=None,
                narrative_verdict="SUPPORTED",
                verdict_provenance=prov,
                span_id="spn_infy_pr",
                fact_id=None,
                support_role="MANAGEMENT_NARRATIVE",
                basis_match_status="CROSS_SCOPE_CONTEXT_ONLY",
            )
        )
    for gap in (
        "NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS",
        "EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE",
        "DOCUMENT_QUARANTINED_SCANNED",
        "METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS",
        "ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS",
    ):
        idx += 1
        claims.append(
            _valid_claim_dict(
                claim_id=f"clm_gap_{idx}",
                brief_section="UNRESOLVED_UNCERTAINTIES",
                display_order=idx,
                epistemic_class="UNRESOLVED_UNCERTAINTY",
                fact_attribution_kind=None,
                span_id="spn_infy_pr",
                fact_id=None,
                support_role="FOOTNOTE_CONTEXT",
                evidence_gap_type=gap,
            )
        )

    insert_research_run_with_claims(conn, run=_valid_run_dict(), claims=claims)
    loaded = get_research_run(conn, run_id="run_infy_1")
    assert loaded is not None
    assert len(loaded["claims"]) == idx
    assert {c["fact_attribution_kind"] for c in loaded["claims"] if c["fact_attribution_kind"]} == {
        "STATUTORY_FINANCIAL_FACT",
        "SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT",
    }
    assert {c["verdict_provenance"] for c in loaded["claims"] if c["verdict_provenance"]} == {
        "MODEL_ASSESSED",
        "DETERMINISTIC_SYSTEM",
        "HUMAN_REVIEWED",
    }
    assert {c["evidence_gap_type"] for c in loaded["claims"] if c["evidence_gap_type"]} == {
        "NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS",
        "EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE",
        "DOCUMENT_QUARANTINED_SCANNED",
        "METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS",
        "ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS",
    }
    conn.close()


def test_research_repository_validation_ordering_pagination_and_isolation(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "repo_reads.sqlite3"
    _build_populated_v3_database(db_file)
    conn = open_connection(db_file)
    init_schema(conn)

    # Validation errors on omitted basis_match_status, bad pairing, bad JSON, explicit None enums
    bad_payloads = [
        ("omitted_basis", _valid_run_dict(), [{**_valid_claim_dict(), "evidence_links": [{"link_id": "l1", "support_role": "REPORTED_FACT", "fact_id": "fct_infy_rev"}]}]),
        ("verdict_without_prov", _valid_run_dict(), [_valid_claim_dict(epistemic_class="MODEL_INTERPRETATION", fact_attribution_kind=None, narrative_verdict="SUPPORTED", verdict_provenance=None)]),
        ("vf_without_attr", _valid_run_dict(), [_valid_claim_dict(epistemic_class="VERIFIED_FACT", fact_attribution_kind=None)]),
        ("non_vf_with_attr", _valid_run_dict(), [_valid_claim_dict(epistemic_class="CALCULATED_METRIC", fact_attribution_kind="STATUTORY_FINANCIAL_FACT")]),
        ("bad_doc_json", {**_valid_run_dict(), "selected_doc_ids_json": "{not json"}, []),
        ("bad_ref_json", _valid_run_dict(), [{**_valid_claim_dict(), "referenced_numbers_json": "not-json"}]),
        ("none_sem_status", _valid_run_dict(), [{**_valid_claim_dict(), "semantic_review_status": None}]),
    ]
    for label, r_payload, c_payload in bad_payloads:
        with pytest.raises(ValueError, match=r".+"):
            insert_research_run_with_claims(conn, run=r_payload, claims=c_payload)

    # Persist runs across two companies and both reporting bases, plus multi-section out-of-order claims
    insert_research_run_with_claims(
        conn,
        run=_valid_run_dict(run_id="run_sa_1", reporting_basis="STANDALONE", created_at="2026-12-18T12:00:00Z"),
        claims=[],
    )
    insert_research_run_with_claims(
        conn,
        run=_valid_run_dict(run_id="run_cons_older", reporting_basis="CONSOLIDATED", created_at="2026-12-18T12:01:00Z"),
        claims=[],
    )
    insert_research_run_with_claims(
        conn,
        run=_valid_run_dict(
            run_id="run_peer_1",
            company_id="comp_peer",
            reporting_basis="CONSOLIDATED",
            created_at="2026-12-18T12:02:00Z",
        ),
        claims=[
            _valid_claim_dict(
                claim_id="clm_peer_1",
                fact_id="fct_peer_rev",
                support_role="REPORTED_FACT",
            )
        ],
    )
    insert_research_run_with_claims(
        conn,
        run={
            **_valid_run_dict(run_id="run_cons_newer", reporting_basis="CONSOLIDATED", created_at="2026-12-18T12:05:00Z"),
            "execution_mode": "LLM_SYNTHESIS",
            "llm_provider": "mock",
            "llm_model_id": "mock-model",
            "run_status": "COMPLETED_CHECKS_PASSED",
            "input_tokens": 1200,
            "output_tokens": 350,
            "latency_ms": 420,
        },
        claims=[
            _valid_claim_dict(
                claim_id="clm_u_1",
                brief_section="UNRESOLVED_UNCERTAINTIES",
                display_order=1,
                epistemic_class="UNRESOLVED_UNCERTAINTY",
                fact_attribution_kind=None,
                span_id="spn_infy_pr",
                fact_id=None,
                support_role="FOOTNOTE_CONTEXT",
                evidence_gap_type="NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS",
            ),
            _valid_claim_dict(
                claim_id="clm_n_2",
                brief_section="NARRATIVE_VS_NUMBERS",
                display_order=2,
                epistemic_class="MODEL_INTERPRETATION",
                fact_attribution_kind=None,
                narrative_verdict="SUPPORTED",
                verdict_provenance="MODEL_ASSESSED",
                calc_id="calc_infy_margin",
                fact_id=None,
                support_role="SUPPORTING_CALCULATION",
            ),
            _valid_claim_dict(
                claim_id="clm_d_1",
                brief_section="DEFINITION_AND_SCOPE_NOTES",
                display_order=1,
                epistemic_class="UNRESOLVED_UNCERTAINTY",
                fact_attribution_kind=None,
                span_id="spn_infy_stat",
                fact_id=None,
                support_role="FOOTNOTE_CONTEXT",
            ),
            _valid_claim_dict(
                claim_id="clm_f_1",
                brief_section="FINANCIAL_SNAPSHOT",
                display_order=1,
                epistemic_class="VERIFIED_FACT",
                fact_attribution_kind="STATUTORY_FINANCIAL_FACT",
                fact_id="fct_infy_rev",
                support_role="REPORTED_FACT",
            ),
        ],
    )

    loaded = get_research_run(conn, run_id="run_cons_newer", company_id="comp_infy")
    assert loaded is not None
    assert [c["claim_id"] for c in loaded["claims"]] == [
        "clm_f_1",
        "clm_n_2",
        "clm_d_1",
        "clm_u_1",
    ]
    assert loaded["claims"][0]["semantic_review_status"] == "NOT_REVIEWED"

    # Company isolation in get_research_run & get_evidence_span_with_document
    assert get_research_run(conn, run_id="run_cons_newer", company_id="comp_peer") is None
    assert get_research_run(conn, run_id="run_missing") is None

    span_doc = get_evidence_span_with_document(conn, span_id="spn_infy_pr", company_id="comp_infy")
    assert span_doc is not None
    assert span_doc["document_id"] == "doc_infy_q2"
    assert span_doc["document_version"] == "v1"
    assert span_doc["sha256_hash"] == "a" * 64
    assert get_evidence_span_with_document(conn, span_id="spn_infy_pr", company_id="comp_peer") is None
    assert get_evidence_span_with_document(conn, span_id="spn_missing") is None

    # Multi-company isolation + pagination in list_research_runs
    assert [r["run_id"] for r in list_research_runs(conn, company_id="comp_infy")] == [
        "run_cons_newer",
        "run_cons_older",
        "run_sa_1",
    ]
    assert [r["run_id"] for r in list_research_runs(conn, company_id="comp_peer")] == ["run_peer_1"]
    assert [
        r["run_id"]
        for r in list_research_runs(conn, company_id="comp_infy", limit=1, offset=1)
    ] == ["run_cons_older"]
    assert [
        r["run_id"]
        for r in list_research_runs(
            conn, company_id="comp_infy", reporting_basis="CONSOLIDATED", limit=1, offset=0
        )
    ] == ["run_cons_newer"]

    for bad_kw in (
        {"limit": 0},
        {"limit": -1},
        {"limit": MAX_RESEARCH_RUNS_LIST_LIMIT + 1},
        {"limit": True},
        {"offset": -1},
        {"offset": False},
    ):
        with pytest.raises(ValueError):
            list_research_runs(conn, company_id="comp_infy", **bad_kw)

    conn.close()


def test_research_repository_atomic_rollback_and_nested_savepoint_behavior(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "repo_atomic.sqlite3"
    _build_populated_v3_database(db_file)
    conn = open_connection(db_file)
    init_schema(conn)

    # 1. Standalone failure at generated_claims level leaves zero partial research_runs rows
    with pytest.raises(sqlite3.IntegrityError):
        insert_research_run_with_claims(
            conn,
            run=_valid_run_dict(run_id="run_fail_claim_standalone"),
            claims=[
                {
                    **_valid_claim_dict(claim_id="clm_bad_company"),
                    "company_id": "comp_peer",  # Mismatches run company_id='comp_infy' at FK insert
                }
            ],
        )
    assert get_research_run(conn, run_id="run_fail_claim_standalone") is None
    assert conn.execute("SELECT COUNT(*) FROM research_runs").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM generated_claims").fetchone()[0] == 0

    # 2. Failed claim insertion INSIDE an active caller transaction preserves caller write
    conn.execute("BEGIN IMMEDIATE;")
    conn.execute(
        """
        INSERT INTO companies (
            company_id, legal_name, isin, nse_symbol, bse_scrip_code,
            sector, fy_end_month, default_reporting_basis, created_at
        ) VALUES ('comp_caller_1', 'Caller Keep 1', 'INE888A01001', 'CKEEP1', '500881', 'IT', 3, 'CONSOLIDATED', '2026-12-18T12:10:00Z')
        """
    )
    with pytest.raises(sqlite3.IntegrityError):
        insert_research_run_with_claims(
            conn,
            run=_valid_run_dict(run_id="run_fail_claim_nested"),
            claims=[
                {
                    **_valid_claim_dict(claim_id="clm_bad_nested"),
                    "company_id": "comp_peer",
                }
            ],
        )
    assert conn.in_transaction is True
    assert get_research_run(conn, run_id="run_fail_claim_nested") is None
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM companies WHERE company_id = 'comp_caller_1'").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM research_runs").fetchone()[0] == 0

    # 3. Failed evidence-link insertion INSIDE an active caller transaction rolls back run+claims & keeps caller write
    conn.execute("BEGIN IMMEDIATE;")
    conn.execute(
        """
        INSERT INTO companies (
            company_id, legal_name, isin, nse_symbol, bse_scrip_code,
            sector, fy_end_month, default_reporting_basis, created_at
        ) VALUES ('comp_caller_2', 'Caller Keep 2', 'INE888A01002', 'CKEEP2', '500882', 'IT', 3, 'CONSOLIDATED', '2026-12-18T12:11:00Z')
        """
    )
    with pytest.raises(sqlite3.IntegrityError):
        insert_research_run_with_claims(
            conn,
            run=_valid_run_dict(run_id="run_fail_link_nested"),
            claims=[
                _valid_claim_dict(
                    claim_id="clm_ok_rolled_back",
                    calc_id="calc_peer_margin",  # Cross-company calc FK failure on link
                    fact_id=None,
                    support_role="SUPPORTING_CALCULATION",
                )
            ],
        )
    assert conn.in_transaction is True
    assert get_research_run(conn, run_id="run_fail_link_nested") is None
    assert conn.execute("SELECT COUNT(*) FROM generated_claims WHERE run_id = 'run_fail_link_nested'").fetchone()[0] == 0
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM companies WHERE company_id = 'comp_caller_2'").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM research_runs").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM generated_claims").fetchone()[0] == 0

    # 4. Successful nested insertion INSIDE caller transaction commits with caller write
    conn.execute("BEGIN IMMEDIATE;")
    conn.execute(
        """
        INSERT INTO companies (
            company_id, legal_name, isin, nse_symbol, bse_scrip_code,
            sector, fy_end_month, default_reporting_basis, created_at
        ) VALUES ('comp_caller_3', 'Caller Keep 3', 'INE888A01003', 'CKEEP3', '500883', 'IT', 3, 'CONSOLIDATED', '2026-12-18T12:12:00Z')
        """
    )
    insert_research_run_with_claims(
        conn,
        run=_valid_run_dict(run_id="run_nested_ok"),
        claims=[_valid_claim_dict(claim_id="clm_nested_ok")],
    )
    assert conn.in_transaction is True
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM companies WHERE company_id = 'comp_caller_3'").fetchone()[0] == 1
    loaded_ok = get_research_run(conn, run_id="run_nested_ok")
    assert loaded_ok is not None
    assert [c["claim_id"] for c in loaded_ok["claims"]] == ["clm_nested_ok"]

    # 5. Cleanup failure during savepoint rollback does not mask original exception
    class _SavepointMaskConn:
        def __init__(self, inner: sqlite3.Connection) -> None:
            self._inner = inner

        @property
        def in_transaction(self) -> bool:
            return self._inner.in_transaction

        def execute(self, sql: str, *args, **kwargs):
            if sql.strip().upper().startswith("ROLLBACK TO SAVEPOINT"):
                raise RuntimeError("Simulated savepoint rollback failure")
            return self._inner.execute(sql, *args, **kwargs)

    conn.execute("BEGIN IMMEDIATE;")
    proxy = _SavepointMaskConn(conn)
    with pytest.raises(sqlite3.IntegrityError) as sp_exc:
        insert_research_run_with_claims(
            proxy,  # type: ignore[arg-type]
            run=_valid_run_dict(run_id="run_mask_test"),
            claims=[_valid_claim_dict(claim_id="clm_mask", fact_id="fct_peer_rev")],
        )
    assert any("roll back research persistence" in note for note in getattr(sp_exc.value, "__notes__", []))
    conn.rollback()
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    conn.close()
