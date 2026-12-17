# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Deterministic SQLite schema migrations tracked via PRAGMA user_version (BL-02.1).

Because SQLite ALTER TABLE cannot add composite UNIQUE/FOREIGN KEY constraints or
modify CHECK constraints in place, upgrading an existing BL-02 database to BL-02.1
uses SQLite's standard transactional table-rebuild procedure followed by
PRAGMA foreign_key_check verification and an FTS5 index rebuild.
"""

from __future__ import annotations

import sqlite3

from app.core.section_classification import extract_legacy_bl02_section_role

CURRENT_SCHEMA_VERSION = 2


class SchemaMigrationError(RuntimeError):
    """Raised when migrating an existing SQLite database violates provenance integrity."""


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _column_names(conn: sqlite3.Connection, table_name: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table_name});").fetchall()
    return {row[1] for row in rows}


def get_schema_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version;").fetchone()[0])


def migrate_bl02_to_bl02_1(conn: sqlite3.Connection) -> bool:
    """Upgrade an existing BL-02 database in place to BL-02.1.

    Returns True if migration was executed, False if already at BL-02.1.
    """
    if get_schema_version(conn) >= CURRENT_SCHEMA_VERSION:
        return False

    if not _table_exists(conn, "companies"):
        raise SchemaMigrationError(
            "Cannot migrate empty database; call init_schema() to initialize fresh BL-02.1 schema."
        )

    if "section_role" in _column_names(conn, "evidence_spans"):
        # Schema already has BL-02.1 columns; verify FK integrity before stamping version
        fk_errors = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_errors:
            raise SchemaMigrationError(
                f"Existing database failed PRAGMA foreign_key_check: {fk_errors!r}"
            )
        conn.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION};")
        return False

    # Commit any pending transaction before toggling PRAGMA foreign_keys
    if conn.in_transaction:
        conn.commit()

    # Load legacy evidence_spans rows before rebuilding table
    legacy_spans = conn.execute(
        """
        SELECT
            span_rowid, span_id, company_id, document_id, page_number,
            span_kind, section_heading, bbox_json, table_row_idx, table_col_idx,
            verbatim_quote, extraction_method, created_at
        FROM evidence_spans
        ORDER BY span_rowid ASC
        """
    ).fetchall()

    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        conn.execute("BEGIN IMMEDIATE;")

        # 1. Drop legacy FTS triggers and virtual table
        conn.execute("DROP TRIGGER IF EXISTS trg_evidence_spans_fts_ai;")
        conn.execute("DROP TRIGGER IF EXISTS trg_evidence_spans_fts_ad;")
        conn.execute("DROP TRIGGER IF EXISTS trg_evidence_spans_fts_au;")
        conn.execute("DROP TABLE IF EXISTS evidence_spans_fts;")

        # 2. Rebuild source_documents with UNIQUE (document_id, company_id)
        conn.execute(
            """
            CREATE TABLE source_documents__bl02_1 (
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
                status_notes            TEXT,
                UNIQUE (document_id, company_id)
            ) STRICT;
            """
        )
        conn.execute(
            """
            INSERT INTO source_documents__bl02_1 (
                document_id, company_id, source_organisation, source_url,
                original_filename, document_type, published_at, retrieved_at,
                financial_year, reporting_period, reporting_basis_scope,
                document_version, sha256_hash, storage_rel_path, page_count,
                ingestion_status, status_notes
            )
            SELECT
                document_id, company_id, source_organisation, source_url,
                original_filename, document_type, published_at, retrieved_at,
                financial_year, reporting_period, reporting_basis_scope,
                document_version, sha256_hash, storage_rel_path, page_count,
                ingestion_status, status_notes
            FROM source_documents;
            """
        )
        conn.execute("DROP TABLE source_documents;")
        conn.execute("ALTER TABLE source_documents__bl02_1 RENAME TO source_documents;")
        conn.execute(
            """
            CREATE INDEX idx_source_docs_company_period
                ON source_documents(company_id, reporting_period, document_type);
            """
        )

        # 3. Rebuild evidence_spans with dedicated section_role + composite UNIQUE & FK
        conn.execute(
            """
            CREATE TABLE evidence_spans__bl02_1 (
                span_rowid              INTEGER PRIMARY KEY AUTOINCREMENT,
                span_id                 TEXT NOT NULL UNIQUE,
                company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
                document_id             TEXT NOT NULL REFERENCES source_documents(document_id) ON DELETE RESTRICT,
                page_number             INTEGER NOT NULL CHECK (page_number >= 1),
                span_kind               TEXT NOT NULL
                                        CHECK (span_kind IN ('TABLE_CELL', 'TABLE_ROW', 'COMMENTARY_BLOCK', 'FOOTNOTE')),
                section_role            TEXT NOT NULL DEFAULT 'UNCLASSIFIED'
                                        CHECK (section_role IN (
                                            'STATUTORY_FINANCIAL_STATEMENT',
                                            'BUNDLED_PRESS_RELEASE',
                                            'BUNDLED_FACT_SHEET',
                                            'PRESENTATION_SLIDE',
                                            'ANNUAL_REPORT_MDA',
                                            'FOOTNOTE_OR_NOTE',
                                            'UNCLASSIFIED'
                                        )),
                section_heading         TEXT,
                bbox_json               TEXT,
                table_row_idx           INTEGER,
                table_col_idx           INTEGER,
                verbatim_quote          TEXT NOT NULL,
                extraction_method       TEXT NOT NULL,
                created_at              TEXT NOT NULL,
                UNIQUE (span_id, document_id, company_id),
                FOREIGN KEY (document_id, company_id)
                    REFERENCES source_documents(document_id, company_id) ON DELETE RESTRICT
            ) STRICT;
            """
        )
        for row in legacy_spans:
            role, clean_heading = extract_legacy_bl02_section_role(row["section_heading"])
            conn.execute(
                """
                INSERT INTO evidence_spans__bl02_1 (
                    span_rowid, span_id, company_id, document_id, page_number,
                    span_kind, section_role, section_heading, bbox_json,
                    table_row_idx, table_col_idx, verbatim_quote,
                    extraction_method, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["span_rowid"],
                    row["span_id"],
                    row["company_id"],
                    row["document_id"],
                    row["page_number"],
                    row["span_kind"],
                    role.value,
                    clean_heading,
                    row["bbox_json"],
                    row["table_row_idx"],
                    row["table_col_idx"],
                    row["verbatim_quote"],
                    row["extraction_method"],
                    row["created_at"],
                ),
            )
        conn.execute("DROP TABLE evidence_spans;")
        conn.execute("ALTER TABLE evidence_spans__bl02_1 RENAME TO evidence_spans;")
        conn.execute(
            "CREATE INDEX idx_spans_doc_page ON evidence_spans(document_id, page_number);"
        )
        conn.execute(
            "CREATE INDEX idx_spans_company_role ON evidence_spans(company_id, section_role);"
        )

        # 4. Recreate FTS5 external-content virtual table, triggers, and rebuild index
        conn.execute(
            """
            CREATE VIRTUAL TABLE evidence_spans_fts USING fts5(
                section_heading,
                verbatim_quote,
                content='evidence_spans',
                content_rowid='span_rowid',
                tokenize='unicode61 remove_diacritics 2'
            );
            """
        )
        conn.execute(
            """
            CREATE TRIGGER trg_evidence_spans_fts_ai
            AFTER INSERT ON evidence_spans BEGIN
                INSERT INTO evidence_spans_fts(rowid, section_heading, verbatim_quote)
                VALUES (new.span_rowid, new.section_heading, new.verbatim_quote);
            END;
            """
        )
        conn.execute(
            """
            CREATE TRIGGER trg_evidence_spans_fts_ad
            AFTER DELETE ON evidence_spans BEGIN
                INSERT INTO evidence_spans_fts(evidence_spans_fts, rowid, section_heading, verbatim_quote)
                VALUES ('delete', old.span_rowid, old.section_heading, old.verbatim_quote);
            END;
            """
        )
        conn.execute(
            """
            CREATE TRIGGER trg_evidence_spans_fts_au
            AFTER UPDATE ON evidence_spans BEGIN
                INSERT INTO evidence_spans_fts(evidence_spans_fts, rowid, section_heading, verbatim_quote)
                VALUES ('delete', old.span_rowid, old.section_heading, old.verbatim_quote);
                INSERT INTO evidence_spans_fts(rowid, section_heading, verbatim_quote)
                VALUES (new.span_rowid, new.section_heading, new.verbatim_quote);
            END;
            """
        )
        conn.execute("INSERT INTO evidence_spans_fts(evidence_spans_fts) VALUES('rebuild');")

        # 5. Rebuild financial_facts with expanded metric_code enum + composite provenance FKs
        conn.execute(
            """
            CREATE TABLE financial_facts__bl02_1 (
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
                                            'OTHER_INCOME',
                                            'FINANCE_COSTS',
                                            'FINANCE_COSTS_FINANCIAL_SERVICES',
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
                created_at              TEXT NOT NULL,
                FOREIGN KEY (document_id, company_id)
                    REFERENCES source_documents(document_id, company_id) ON DELETE RESTRICT,
                FOREIGN KEY (evidence_span_id, document_id, company_id)
                    REFERENCES evidence_spans(span_id, document_id, company_id) ON DELETE RESTRICT
            ) STRICT;
            """
        )
        conn.execute(
            """
            INSERT INTO financial_facts__bl02_1 (
                fact_id, company_id, document_id, evidence_span_id,
                metric_code, source_metric_label, reporting_basis,
                financial_year, reporting_period, period_type, period_end,
                raw_value_text, currency, raw_unit, scale_multiplier,
                canonical_value_inr, display_value_crores,
                extraction_method, validation_status, validation_notes, created_at
            )
            SELECT
                fact_id, company_id, document_id, evidence_span_id,
                metric_code, source_metric_label, reporting_basis,
                financial_year, reporting_period, period_type, period_end,
                raw_value_text, currency, raw_unit, scale_multiplier,
                canonical_value_inr, display_value_crores,
                extraction_method, validation_status, validation_notes, created_at
            FROM financial_facts;
            """
        )
        conn.execute("DROP TABLE financial_facts;")
        conn.execute("ALTER TABLE financial_facts__bl02_1 RENAME TO financial_facts;")
        conn.execute(
            """
            CREATE INDEX idx_facts_series
                ON financial_facts(company_id, reporting_basis, metric_code, reporting_period);
            """
        )

        # 6. Verify 100% foreign-key and composite provenance integrity before committing
        fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_violations:
            details = [tuple(v) for v in fk_violations]
            raise SchemaMigrationError(
                f"BL-02 -> BL-02.1 migration aborted due to provenance FK violations: {details}"
            )

        conn.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION};")
        conn.execute("COMMIT;")
        return True
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")
