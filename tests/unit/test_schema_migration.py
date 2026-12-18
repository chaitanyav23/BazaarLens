# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""BL-02.1 schema migration tests covering fresh DBs, valid BL-02 upgrades, and corrupt BL-02 rollbacks."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core.section_classification import BundledSectionRole
from app.db.connection import init_schema, open_connection
from app.db.migrations import (
    BL02_1_SCHEMA_VERSION,
    BL04_V3_SCHEMA_VERSION,
    CURRENT_SCHEMA_VERSION,
    SchemaMigrationError,
    get_schema_version,
    migrate_bl02_1_to_bl04_v3,
    migrate_bl02_to_bl02_1,
)
from app.db.repository import (
    insert_financial_fact_with_unit_normalisation,
    search_evidence_spans_fts,
)

# Exact legacy BL-02 DDL (before BL-02.1 corrective changes)
LEGACY_BL02_DDL = """
CREATE TABLE companies (
    company_id              TEXT PRIMARY KEY,
    legal_name              TEXT NOT NULL,
    isin                    TEXT NOT NULL UNIQUE,
    nse_symbol              TEXT UNIQUE,
    bse_scrip_code          TEXT UNIQUE,
    sector                  TEXT NOT NULL,
    fy_end_month            INTEGER NOT NULL DEFAULT 3 CHECK (fy_end_month BETWEEN 1 AND 12),
    default_reporting_basis TEXT NOT NULL DEFAULT 'CONSOLIDATED'
                            CHECK (default_reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
    created_at              TEXT NOT NULL
) STRICT;

CREATE TABLE source_documents (
    document_id             TEXT PRIMARY KEY,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    source_organisation     TEXT NOT NULL
                            CHECK (source_organisation IN ('NSE', 'BSE', 'COMPANY_IR', 'USER_UPLOAD')),
    source_url              TEXT NOT NULL,
    original_filename       TEXT NOT NULL,
    document_type           TEXT NOT NULL
                            CHECK (document_type IN (
                                'QUARTERLY_FINANCIAL_RESULTS',
                                'INVESTOR_PRESENTATION',
                                'ANNUAL_REPORT_SECTION'
                            )),
    published_at            TEXT NOT NULL,
    retrieved_at            TEXT NOT NULL,
    financial_year          TEXT NOT NULL,
    reporting_period        TEXT NOT NULL,
    reporting_basis_scope   TEXT NOT NULL
                            CHECK (reporting_basis_scope IN ('CONSOLIDATED', 'STANDALONE', 'BOTH', 'NARRATIVE')),
    document_version        TEXT NOT NULL DEFAULT 'v1',
    sha256_hash             TEXT NOT NULL UNIQUE,
    storage_rel_path        TEXT NOT NULL,
    page_count              INTEGER NOT NULL CHECK (page_count >= 1),
    ingestion_status        TEXT NOT NULL
                            CHECK (ingestion_status IN ('INGESTED', 'EXTRACTED', 'FLAGGED_SCANNED', 'FAILED')),
    status_notes            TEXT
) STRICT;

CREATE TABLE evidence_spans (
    span_rowid              INTEGER PRIMARY KEY AUTOINCREMENT,
    span_id                 TEXT NOT NULL UNIQUE,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    document_id             TEXT NOT NULL REFERENCES source_documents(document_id) ON DELETE RESTRICT,
    page_number             INTEGER NOT NULL CHECK (page_number >= 1),
    span_kind               TEXT NOT NULL
                            CHECK (span_kind IN ('TABLE_CELL', 'TABLE_ROW', 'COMMENTARY_BLOCK', 'FOOTNOTE')),
    section_heading         TEXT,
    bbox_json               TEXT,
    table_row_idx           INTEGER,
    table_col_idx           INTEGER,
    verbatim_quote          TEXT NOT NULL,
    extraction_method       TEXT NOT NULL,
    created_at              TEXT NOT NULL
) STRICT;

CREATE VIRTUAL TABLE evidence_spans_fts USING fts5(
    section_heading,
    verbatim_quote,
    content='evidence_spans',
    content_rowid='span_rowid',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER trg_evidence_spans_fts_ai
AFTER INSERT ON evidence_spans BEGIN
    INSERT INTO evidence_spans_fts(rowid, section_heading, verbatim_quote)
    VALUES (new.span_rowid, new.section_heading, new.verbatim_quote);
END;

CREATE TABLE financial_facts (
    fact_id                 TEXT PRIMARY KEY,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    document_id             TEXT NOT NULL REFERENCES source_documents(document_id) ON DELETE RESTRICT,
    evidence_span_id        TEXT NOT NULL REFERENCES evidence_spans(span_id) ON DELETE RESTRICT,
    metric_code             TEXT NOT NULL
                            CHECK (metric_code IN (
                                'REVENUE',
                                'OPERATING_PROFIT_REPORTED',
                                'EBITDA_REPORTED',
                                'PBT_BEFORE_EXCEPTIONAL',
                                'FINANCE_COSTS',
                                'DEPRECIATION_AMORTISATION',
                                'PAT'
                            )),
    source_metric_label     TEXT NOT NULL,
    reporting_basis         TEXT NOT NULL
                            CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
    financial_year          TEXT NOT NULL,
    reporting_period        TEXT NOT NULL,
    period_type             TEXT NOT NULL CHECK (period_type IN ('Q', 'FY')),
    period_end              TEXT NOT NULL,
    raw_value_text          TEXT NOT NULL,
    currency                TEXT NOT NULL DEFAULT 'INR',
    raw_unit                TEXT NOT NULL
                            CHECK (raw_unit IN ('CRORES', 'LAKHS', 'MILLIONS', 'BILLIONS', 'ABSOLUTE')),
    scale_multiplier        TEXT NOT NULL,
    canonical_value_inr     TEXT NOT NULL,
    display_value_crores    TEXT NOT NULL,
    extraction_method       TEXT NOT NULL,
    validation_status       TEXT NOT NULL
                            CHECK (validation_status IN ('AUTO_VALIDATED', 'NEEDS_HUMAN_REVIEW', 'HUMAN_VERIFIED', 'REJECTED')),
    validation_notes        TEXT,
    created_at              TEXT NOT NULL
) STRICT;

CREATE TABLE calculated_metrics (
    calc_id                 TEXT PRIMARY KEY,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    reporting_basis         TEXT NOT NULL CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
    calc_metric_code        TEXT NOT NULL,
    metric_definition_note  TEXT NOT NULL,
    reporting_period        TEXT NOT NULL,
    comparison_period       TEXT,
    formula_expression      TEXT NOT NULL,
    computation_status      TEXT NOT NULL,
    output_value            TEXT,
    output_unit             TEXT NOT NULL,
    computed_at             TEXT NOT NULL
) STRICT;

CREATE TABLE calculated_metric_inputs (
    calc_id                 TEXT NOT NULL REFERENCES calculated_metrics(calc_id) ON DELETE RESTRICT,
    input_role              TEXT NOT NULL,
    fact_id                 TEXT NOT NULL REFERENCES financial_facts(fact_id) ON DELETE RESTRICT,
    PRIMARY KEY (calc_id, input_role)
) STRICT;

CREATE TABLE research_runs (
    run_id                  TEXT PRIMARY KEY,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    reporting_basis         TEXT NOT NULL,
    focus_period            TEXT NOT NULL,
    selected_doc_ids_json   TEXT NOT NULL,
    llm_provider            TEXT NOT NULL,
    llm_model_id            TEXT NOT NULL,
    run_status              TEXT NOT NULL,
    created_at              TEXT NOT NULL
) STRICT;

CREATE TABLE generated_claims (
    claim_id                TEXT PRIMARY KEY,
    run_id                  TEXT NOT NULL REFERENCES research_runs(run_id) ON DELETE RESTRICT,
    brief_section           TEXT NOT NULL,
    display_order           INTEGER NOT NULL,
    epistemic_class         TEXT NOT NULL,
    narrative_verdict       TEXT,
    claim_text              TEXT NOT NULL,
    verification_status     TEXT NOT NULL,
    verification_notes      TEXT
) STRICT;

CREATE TABLE claim_evidence_links (
    link_id                 TEXT PRIMARY KEY,
    claim_id                TEXT NOT NULL REFERENCES generated_claims(claim_id) ON DELETE RESTRICT,
    support_role            TEXT NOT NULL,
    span_id                 TEXT REFERENCES evidence_spans(span_id) ON DELETE RESTRICT,
    fact_id                 TEXT REFERENCES financial_facts(fact_id) ON DELETE RESTRICT,
    calc_id                 TEXT REFERENCES calculated_metrics(calc_id) ON DELETE RESTRICT,
    CHECK (span_id IS NOT NULL OR fact_id IS NOT NULL OR calc_id IS NOT NULL)
) STRICT;
"""


def _build_legacy_bl02_db(db_file: Path, *, inject_corrupt_fact: bool = False) -> None:
    conn = open_connection(db_file)
    conn.executescript(LEGACY_BL02_DDL)
    conn.execute("PRAGMA foreign_keys = ON;")

    conn.execute(
        "INSERT INTO companies VALUES ('comp_infy', 'Infosys Limited', 'INE009A01021', 'INFY', '500209', 'IT', 3, 'CONSOLIDATED', '2026-12-17T15:00:00Z')"
    )
    conn.execute(
        "INSERT INTO companies VALUES ('comp_lt', 'Larsen & Toubro Limited', 'INE018A01030', 'LT', '500510', 'Industrial', 3, 'CONSOLIDATED', '2026-12-17T15:00:00Z')"
    )
    conn.execute(
        """
        INSERT INTO source_documents VALUES (
            'doc_infy_q2', 'comp_infy', 'NSE',
            'https://nsearchives.nseindia.com/corporate/Infosys_23102026160704_BM_Outcome_Oct232026_1.pdf',
            'Infosys_23102026160704_BM_Outcome_Oct232026_1.pdf',
            'QUARTERLY_FINANCIAL_RESULTS', '2026-10-23', '2026-12-17T14:53:08Z',
            'FY2027', 'FY2027-Q2', 'BOTH', 'v1',
            '65e459d2b8bc4ed1e754d15250e209f68db29d06e0b98593c7a023d29b6ef151',
            'data/processed/corpus/infosys/Infosys_23102026160704_BM_Outcome_Oct232026_1.pdf',
            195, 'EXTRACTED', NULL
        )
        """
    )

    # 1. Legacy bracket-prefixed Press Release heading
    conn.execute(
        """
        INSERT INTO evidence_spans (
            span_id, company_id, document_id, page_number, span_kind,
            section_heading, verbatim_quote, extraction_method, created_at
        ) VALUES (
            'span_pr', 'comp_infy', 'doc_infy_q2', 26, 'COMMENTARY_BLOCK',
            '[BUNDLED_PRESS_RELEASE] IFRS – INR Press Release',
            'FY27 operating margin guidance retained at 20% to 22%.',
            'pymupdf-text-v1', '2026-12-17T15:05:00Z'
        )
        """
    )
    # 2. Legacy unprefixed heading (must migrate to UNCLASSIFIED, NOT STATUTORY)
    conn.execute(
        """
        INSERT INTO evidence_spans (
            span_id, company_id, document_id, page_number, span_kind,
            section_heading, verbatim_quote, extraction_method, created_at
        ) VALUES (
            'span_unprefixed', 'comp_infy', 'doc_infy_q2', 120, 'FOOTNOTE',
            'Notes to Financial Statements',
            'Foreign currency translation accounting policy.',
            'pymupdf-text-v1', '2026-12-17T15:05:00Z'
        )
        """
    )
    # 3. Legacy NULL heading (must migrate to UNCLASSIFIED)
    conn.execute(
        """
        INSERT INTO evidence_spans (
            span_id, company_id, document_id, page_number, span_kind,
            section_heading, verbatim_quote, extraction_method, created_at
        ) VALUES (
            'span_null_heading', 'comp_infy', 'doc_infy_q2', 162, 'TABLE_ROW',
            NULL,
            'Revenue from operations 49,244',
            'pdfplumber-text-v1', '2026-12-17T15:05:00Z'
        )
        """
    )

    # Valid fact with explicit Ind AS metadata note (span remains NULL heading for BL-02.1 test)
    conn.execute(
        """
        INSERT INTO financial_facts VALUES (
            'fact_infy_rev', 'comp_infy', 'doc_infy_q2', 'span_null_heading',
            'REVENUE', 'Revenue from operations', 'CONSOLIDATED',
            'FY2027', 'FY2027-Q2', 'Q', '2026-09-30',
            '49,244', 'INR', 'CRORES', '10000000', '492440000000', '49244',
            'pdfplumber-text-v1', 'AUTO_VALIDATED', 'IND_AS statement; legacy v1 sample.', '2026-12-17T15:06:00Z'
        )
        """
    )

    if inject_corrupt_fact:
        # In legacy BL-02, single-column FKs allowed comp_lt + doc_infy_q2 + span_null_heading!
        conn.execute(
            """
            INSERT INTO financial_facts VALUES (
                'fact_corrupt', 'comp_lt', 'doc_infy_q2', 'span_null_heading',
                'REVENUE', 'Corrupt Cross-Company Row', 'CONSOLIDATED',
                'FY2027', 'FY2027-Q2', 'Q', '2026-09-30',
                '49,244', 'INR', 'CRORES', '10000000', '492440000000', '49244',
                'legacy-bug', 'AUTO_VALIDATED', NULL, '2026-12-17T15:06:00Z'
            )
            """
        )

    conn.commit()
    conn.close()


def test_fresh_database_initializes_directly_to_bl02_1_and_is_idempotent(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "fresh.sqlite3"
    conn = open_connection(db_file)
    init_schema(conn)
    assert get_schema_version(conn) == CURRENT_SCHEMA_VERSION
    assert conn.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []

    # Re-running init_schema is a safe idempotent no-op
    init_schema(conn)
    assert get_schema_version(conn) == CURRENT_SCHEMA_VERSION
    conn.close()


def test_existing_bl02_database_migrates_cleanly_to_bl02_1(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy_bl02.sqlite3"
    _build_legacy_bl02_db(db_file, inject_corrupt_fact=False)

    conn = open_connection(db_file)
    assert get_schema_version(conn) == 0

    # Trigger BL-02 -> BL-02.1 migration
    init_schema(conn)

    assert get_schema_version(conn) == CURRENT_SCHEMA_VERSION
    assert conn.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []

    # Verify legacy bracket prefix was extracted cleanly and unprefixed/NULL became UNCLASSIFIED
    spans = {
        r["span_id"]: (r["section_role"], r["section_heading"])
        for r in conn.execute(
            "SELECT span_id, section_role, section_heading FROM evidence_spans"
        ).fetchall()
    }
    assert spans["span_pr"] == ("BUNDLED_PRESS_RELEASE", "IFRS – INR Press Release")
    assert spans["span_unprefixed"] == ("UNCLASSIFIED", "Notes to Financial Statements")
    assert spans["span_null_heading"] == ("UNCLASSIFIED", None)

    # Verify FTS5 rebuilt index works with SQL section_role filter
    hits = search_evidence_spans_fts(
        conn,
        company_id="comp_infy",
        fts_query='"operating margin"',
        section_role=BundledSectionRole.BUNDLED_PRESS_RELEASE,
    )
    assert len(hits) == 1
    assert hits[0]["span_id"] == "span_pr"
    assert hits[0]["section_heading"] == "IFRS – INR Press Release"

    # Verify new metric code OTHER_INCOME works on migrated DB
    insert_financial_fact_with_unit_normalisation(
        conn=conn,
        fact_id="fact_infy_other_inc_post_mig",
        company_id="comp_infy",
        document_id="doc_infy_q2",
        evidence_span_id="span_null_heading",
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
        created_at="2026-12-17T16:20:00Z",
    )

    # Verify composite FK now blocks direct SQL cross-company span insert on migrated DB
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO evidence_spans (
                span_id, company_id, document_id, page_number, span_kind,
                section_role, verbatim_quote, extraction_method, created_at
            ) VALUES (
                'span_post_mig_bad', 'comp_lt', 'doc_infy_q2', 1, 'COMMENTARY_BLOCK',
                'UNCLASSIFIED', 'Invalid cross-company span', 'raw-sql', '2026-12-17T16:20:00Z'
            )
            """
        )

    conn.close()


def test_corrupt_legacy_bl02_database_aborts_and_rolls_back_migration(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "corrupt_bl02.sqlite3"
    _build_legacy_bl02_db(db_file, inject_corrupt_fact=True)

    conn = open_connection(db_file)
    with pytest.raises(SchemaMigrationError):
        init_schema(conn)

    # Migration rolled back cleanly and restored foreign_keys = ON
    assert get_schema_version(conn) == 0
    assert conn.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
    assert "section_role" not in {
        r[1] for r in conn.execute("PRAGMA table_info(evidence_spans);").fetchall()
    }
    conn.close()


def _build_v2_database_with_facts(
    db_file: Path,
    *,
    facts: list[tuple[str, str, str, str | None, str | None]],
) -> None:
    """Create a real v2 (BL-02.1) database using v1 -> v2 migration, then seed custom v2 facts.

    Each tuple in `facts` is: (fact_id, span_id, metric_code, section_heading, validation_notes).
    """
    conn = open_connection(db_file)
    conn.executescript(LEGACY_BL02_DDL)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(
        "INSERT INTO companies VALUES ('comp_infy', 'Infosys Limited', 'INE009A01021', 'INFY', '500209', 'IT', 3, 'CONSOLIDATED', '2026-12-17T15:00:00Z')"
    )
    conn.execute(
        """
        INSERT INTO source_documents VALUES (
            'doc_infy_q2', 'comp_infy', 'NSE',
            'https://nsearchives.nseindia.com/corporate/Infosys_23102026160704_BM_Outcome_Oct232026_1.pdf',
            'Infosys_23102026160704_BM_Outcome_Oct232026_1.pdf',
            'QUARTERLY_FINANCIAL_RESULTS', '2026-10-23', '2026-12-17T14:53:08Z',
            'FY2027', 'FY2027-Q2', 'BOTH', 'v1',
            '65e459d2b8bc4ed1e754d15250e209f68db29d06e0b98593c7a023d29b6ef151',
            'data/processed/corpus/infosys/Infosys_23102026160704_BM_Outcome_Oct232026_1.pdf',
            195, 'EXTRACTED', NULL
        )
        """
    )
    conn.commit()
    migrate_bl02_to_bl02_1(conn)
    assert get_schema_version(conn) == BL02_1_SCHEMA_VERSION

    for fact_id, span_id, metric_code, heading, notes in facts:
        conn.execute(
            """
            INSERT INTO evidence_spans (
                span_id, company_id, document_id, page_number, span_kind,
                section_role, section_heading, verbatim_quote, extraction_method, created_at
            ) VALUES (?, 'comp_infy', 'doc_infy_q2', 85, 'TABLE_ROW', 'STATUTORY_FINANCIAL_STATEMENT', ?, 'Sample row 100', 'test', '2026-12-18T10:00:00Z')
            """,
            (span_id, heading),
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
                ?, 'comp_infy', 'doc_infy_q2', ?, ?, 'Line item', 'CONSOLIDATED',
                'FY2027', 'FY2027-Q2', 'Q', '2026-09-30',
                '100', 'INR', 'CRORES', '10000000', '1000000000', '100',
                'test', 'AUTO_VALIDATED', ?, '2026-12-18T10:00:00Z'
            )
            """,
            (fact_id, span_id, metric_code, notes),
        )

    conn.commit()
    conn.close()


def test_populated_v2_database_migrates_cleanly_to_v3_preserving_facts_and_provenance(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "populated_v2.sqlite3"
    _build_v2_database_with_facts(
        db_file,
        facts=[
            (
                "fact_ifrs",
                "spn_ifrs",
                "OPERATING_PROFIT_REPORTED",
                "Consolidated Statement of Comprehensive Income (IFRS – INR)",
                "IFRS_INR statement; dual-strategy match on column 'Three months ended September 30, 2026'.",
            ),
            (
                "fact_indas",
                "spn_indas",
                "REVENUE",
                "Condensed Consolidated Statement of Profit and Loss (Ind AS)",
                "IND_AS statement; dual-strategy match on column 'Three months ended September 30, 2026'.",
            ),
        ],
    )

    conn = open_connection(db_file)
    assert migrate_bl02_1_to_bl04_v3(conn) is True
    assert get_schema_version(conn) == BL04_V3_SCHEMA_VERSION
    assert conn.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []

    rows = {
        r["fact_id"]: r["accounting_standard"]
        for r in conn.execute("SELECT fact_id, accounting_standard FROM financial_facts").fetchall()
    }
    assert rows == {"fact_ifrs": "IFRS_INR", "fact_indas": "IND_AS"}

    # Re-running v3 migration is idempotent; init_schema upgrades cleanly to CURRENT_SCHEMA_VERSION (v4)
    assert migrate_bl02_1_to_bl04_v3(conn) is False
    init_schema(conn)
    assert get_schema_version(conn) == CURRENT_SCHEMA_VERSION
    conn.close()


def test_v2_to_v3_aborts_and_rolls_back_on_unclassifiable_or_contradictory_accounting_standard(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "unclassifiable_v2.sqlite3"
    _build_v2_database_with_facts(
        db_file,
        facts=[
            (
                "fact_valid_indas",
                "spn_ok",
                "REVENUE",
                "Condensed Consolidated Statement of Profit and Loss (Ind AS)",
                "IND_AS statement; dual-strategy match.",
            ),
            (
                "fact_missing_std",
                "spn_missing",
                "PAT",
                "Summary Financials",
                None,
            ),
            (
                "fact_contradictory_std",
                "spn_contra",
                "OTHER_INCOME",
                "Condensed Consolidated Statement (Ind AS)",
                "IFRS_INR statement; conflicting manual note.",
            ),
        ],
    )

    conn = open_connection(db_file)
    with pytest.raises(SchemaMigrationError) as exc_info:
        migrate_bl02_1_to_bl04_v3(conn)

    err_msg = str(exc_info.value)
    assert "fact_missing_std" in err_msg
    assert "fact_contradictory_std" in err_msg
    assert "fact_valid_indas" not in err_msg

    # Complete rollback: v2 schema, version=2, foreign_keys restored, zero temp tables
    assert get_schema_version(conn) == BL02_1_SCHEMA_VERSION
    assert conn.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
    assert not conn.in_transaction
    assert "accounting_standard" not in {
        r[1] for r in conn.execute("PRAGMA table_info(financial_facts);").fetchall()
    }
    assert conn.execute("SELECT COUNT(*) FROM financial_facts").fetchone()[0] == 3
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    conn.close()


def test_v3_migration_rejects_active_caller_transaction_without_commit_or_rollback(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "active_tx_v2.sqlite3"
    _build_v2_database_with_facts(
        db_file,
        facts=[
            (
                "fact_initial",
                "spn_initial",
                "REVENUE",
                "Condensed Consolidated Statement of Profit and Loss (Ind AS)",
                "IND_AS statement; dual-strategy match.",
            )
        ],
    )

    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")

    # Caller opens transaction with uncommitted work
    conn.execute(
        "INSERT INTO companies VALUES ('comp_pending', 'Pending Co', 'INE999A01001', 'PEND', '500999', 'IT', 3, 'CONSOLIDATED', '2026-12-18T11:00:00Z')"
    )
    assert conn.in_transaction is True

    with pytest.raises(SchemaMigrationError, match="caller transaction is active"):
        migrate_bl02_1_to_bl04_v3(conn)

    # Caller's transaction, pending insert, schema version, and foreign_keys remain untouched
    assert conn.in_transaction is True
    assert get_schema_version(conn) == BL02_1_SCHEMA_VERSION
    assert conn.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM companies WHERE company_id = 'comp_pending'"
        ).fetchone()[0]
        == 1
    )

    # Caller rolls back their own pending change (migration never committed it)
    conn.rollback()
    assert conn.in_transaction is False
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM companies WHERE company_id = 'comp_pending'"
        ).fetchone()[0]
        == 0
    )

    # Retry succeeds cleanly once caller has closed their transaction
    assert migrate_bl02_1_to_bl04_v3(conn) is True
    assert get_schema_version(conn) == BL04_V3_SCHEMA_VERSION
    conn.close()


@pytest.mark.parametrize("initial_fk", [0, 1])
def test_v3_migration_preserves_initial_foreign_keys_state_on_success_and_rollback(
    tmp_path: Path,
    initial_fk: int,
) -> None:
    # 1. Success path preserves initial_fk (both 0 and 1)
    ok_db = tmp_path / f"fk_{initial_fk}_ok.sqlite3"
    _build_v2_database_with_facts(
        ok_db,
        facts=[
            (
                "fact_ok",
                "spn_ok",
                "REVENUE",
                "Condensed Consolidated Statement (Ind AS)",
                "IND_AS statement; dual-strategy match.",
            )
        ],
    )
    conn_ok = sqlite3.connect(str(ok_db))
    conn_ok.row_factory = sqlite3.Row
    conn_ok.execute(f"PRAGMA foreign_keys = {'ON' if initial_fk else 'OFF'};")
    assert int(conn_ok.execute("PRAGMA foreign_keys;").fetchone()[0]) == initial_fk

    assert migrate_bl02_1_to_bl04_v3(conn_ok) is True
    assert get_schema_version(conn_ok) == BL04_V3_SCHEMA_VERSION
    assert int(conn_ok.execute("PRAGMA foreign_keys;").fetchone()[0]) == initial_fk
    conn_ok.close()

    # 2. Failure rollback path (pre-existing calculated_metrics rows abort inside BEGIN IMMEDIATE)
    fail_db = tmp_path / f"fk_{initial_fk}_fail.sqlite3"
    _build_v2_database_with_facts(
        fail_db,
        facts=[
            (
                "fact_ok",
                "spn_ok",
                "REVENUE",
                "Condensed Consolidated Statement (Ind AS)",
                "IND_AS statement; dual-strategy match.",
            )
        ],
    )
    seed_conn = open_connection(fail_db)
    seed_conn.execute(
        """
        INSERT INTO calculated_metrics VALUES (
            'calc_legacy', 'comp_infy', 'CONSOLIDATED', 'OPERATING_MARGIN_PCT',
            'legacy', 'FY2027-Q2', NULL, 'x/y', 'COMPUTED', '20.0', 'PERCENT', '2026-12-18T10:00:00Z'
        )
        """
    )
    seed_conn.commit()
    seed_conn.close()

    conn_fail = sqlite3.connect(str(fail_db))
    conn_fail.row_factory = sqlite3.Row
    conn_fail.execute(f"PRAGMA foreign_keys = {'ON' if initial_fk else 'OFF'};")

    with pytest.raises(SchemaMigrationError, match="pre-existing calculated_metrics"):
        migrate_bl02_1_to_bl04_v3(conn_fail)

    assert not conn_fail.in_transaction
    assert get_schema_version(conn_fail) == BL02_1_SCHEMA_VERSION
    assert int(conn_fail.execute("PRAGMA foreign_keys;").fetchone()[0]) == initial_fk
    assert "accounting_standard" not in {
        r[1] for r in conn_fail.execute("PRAGMA table_info(financial_facts);").fetchall()
    }
    conn_fail.close()


def test_v3_migration_cleanup_failure_does_not_mask_original_exception(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "mask_test.sqlite3"
    _build_v2_database_with_facts(
        db_file,
        facts=[
            (
                "fact_ok",
                "spn_ok",
                "REVENUE",
                "Condensed Consolidated Statement (Ind AS)",
                "IND_AS statement; dual-strategy match.",
            )
        ],
    )
    seed = open_connection(db_file)
    seed.execute(
        """
        INSERT INTO calculated_metrics VALUES (
            'calc_legacy', 'comp_infy', 'CONSOLIDATED', 'OPERATING_MARGIN_PCT',
            'legacy', 'FY2027-Q2', NULL, 'x/y', 'COMPUTED', '20.0', 'PERCENT', '2026-12-18T10:00:00Z'
        )
        """
    )
    seed.commit()
    seed.close()

    class _MaskCheckConn:
        """Proxy failing PRAGMA foreign_keys restoration inside cleanup to test exception preservation."""

        def __init__(self, inner: sqlite3.Connection) -> None:
            self._inner = inner
            self._off_done = False

        @property
        def in_transaction(self) -> bool:
            return self._inner.in_transaction

        def execute(self, sql: str, *args, **kwargs):
            if sql.strip().upper() == "PRAGMA FOREIGN_KEYS = OFF;":
                self._off_done = True
            elif self._off_done and sql.strip().upper().startswith("PRAGMA FOREIGN_KEYS = ON"):
                raise RuntimeError("Simulated cleanup failure during PRAGMA foreign_keys restore")
            return self._inner.execute(sql, *args, **kwargs)

    inner_conn = open_connection(db_file)
    proxy = _MaskCheckConn(inner_conn)

    with pytest.raises(SchemaMigrationError, match="pre-existing calculated_metrics") as exc_info:
        migrate_bl02_1_to_bl04_v3(proxy)  # type: ignore[arg-type]

    assert any("PRAGMA foreign_keys=ON" in note for note in getattr(exc_info.value, "__notes__", []))
    assert get_schema_version(inner_conn) == BL02_1_SCHEMA_VERSION
    inner_conn.close()
