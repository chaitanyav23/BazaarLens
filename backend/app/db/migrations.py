# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Deterministic SQLite schema migrations tracked via PRAGMA user_version (BL-02.1, BL-04 v3 & BL-05 v4).

Because SQLite ALTER TABLE cannot add composite UNIQUE/FOREIGN KEY constraints or
modify CHECK constraints in place, schema upgrades use SQLite's transactional
table-rebuild procedure with active-transaction guards, PRAGMA foreign_keys
preservation, PRAGMA foreign_key_check verification, and deterministic backfills.
"""

from __future__ import annotations

import re
import sqlite3

from app.core.section_classification import extract_legacy_bl02_section_role

BL02_1_SCHEMA_VERSION = 2
BL04_V3_SCHEMA_VERSION = 3
CURRENT_SCHEMA_VERSION = 4

_IFRS_NOTE_RE = re.compile(r"^IFRS_INR(?:\b|\s|;|$)", re.IGNORECASE)
_INDAS_NOTE_RE = re.compile(r"^IND_AS(?:\b|\s|;|$)", re.IGNORECASE)
_IFRS_HEADING_RE = re.compile(r"IFRS\s*[\u2013-]\s*INR|\bIFRS_INR\b|\(IFRS", re.IGNORECASE)
_INDAS_HEADING_RE = re.compile(r"\(Ind\s+AS\)|\bIND_AS\b|\bInd\s+AS\b", re.IGNORECASE)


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


def classify_legacy_fact_accounting_standard(
    validation_notes: str | None,
    section_heading: str | None,
) -> str | None:
    """Deterministically classify a legacy v2 financial fact into 'IFRS_INR' or 'IND_AS'.

    Returns None when markers are absent, generic, or contradictory rather than guessing.
    """
    notes = (validation_notes or "").strip()
    heading = (section_heading or "").strip()

    has_ifrs = bool(_IFRS_NOTE_RE.match(notes) or _IFRS_HEADING_RE.search(heading))
    has_indas = bool(_INDAS_NOTE_RE.match(notes) or _INDAS_HEADING_RE.search(heading))

    if has_ifrs and not has_indas:
        return "IFRS_INR"
    if has_indas and not has_ifrs:
        return "IND_AS"
    return None


def _classify_v2_facts_snapshot(conn: sqlite3.Connection) -> dict[str, str]:
    """Classify all existing v2 financial_facts rows deterministically or abort with fact_ids."""
    rows = conn.execute(
        """
        SELECT ff.fact_id, ff.validation_notes, es.section_heading
        FROM financial_facts AS ff
        JOIN evidence_spans AS es ON es.span_id = ff.evidence_span_id
        ORDER BY ff.fact_id ASC
        """
    ).fetchall()

    classified: dict[str, str] = {}
    unclassifiable: list[str] = []
    for row in rows:
        std = classify_legacy_fact_accounting_standard(
            row["validation_notes"], row["section_heading"]
        )
        if std is None:
            unclassifiable.append(str(row["fact_id"]))
        else:
            classified[str(row["fact_id"])] = std

    if unclassifiable:
        raise SchemaMigrationError(
            "Cannot deterministically classify accounting_standard during v2 -> v3 migration "
            f"for fact_id(s): {unclassifiable}. Aborting without modifying database."
        )
    return classified


def _restore_foreign_keys(
    conn: sqlite3.Connection,
    original_fk: int,
    migration_exc: BaseException | None,
) -> None:
    """Restore PRAGMA foreign_keys outside a transaction without masking migration failures."""
    target_state = "ON" if original_fk else "OFF"
    try:
        conn.execute(f"PRAGMA foreign_keys = {target_state};")
    except Exception as fk_exc:
        if migration_exc is not None:
            migration_exc.add_note(
                f"Cleanup warning: failed to restore PRAGMA foreign_keys={target_state}: {fk_exc!r}"
            )
        else:
            raise


def migrate_bl02_to_bl02_1(conn: sqlite3.Connection) -> bool:
    """Upgrade an existing BL-02 database in place to BL-02.1 (user_version=2).

    Returns True if migration was executed, False if already at >= BL-02.1.
    """
    if conn.in_transaction:
        raise SchemaMigrationError(
            "Cannot run BL-02 -> BL-02.1 migration while a caller transaction is active; "
            "explicitly commit or roll back before retrying."
        )

    if get_schema_version(conn) >= BL02_1_SCHEMA_VERSION:
        return False

    if not _table_exists(conn, "companies"):
        raise SchemaMigrationError(
            "Cannot migrate empty database; call init_schema() to initialize fresh schema."
        )

    if "section_role" in _column_names(conn, "evidence_spans"):
        # Schema already has BL-02.1 columns; verify FK integrity before stamping version
        fk_errors = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_errors:
            raise SchemaMigrationError(
                f"Existing database failed PRAGMA foreign_key_check: {fk_errors!r}"
            )
        conn.execute(f"PRAGMA user_version = {BL02_1_SCHEMA_VERSION};")
        return False

    # Load legacy evidence_spans rows before toggling PRAGMA foreign_keys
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

    original_fk = int(conn.execute("PRAGMA foreign_keys;").fetchone()[0])
    conn.execute("PRAGMA foreign_keys = OFF;")
    migration_exc: BaseException | None = None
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

        conn.execute(f"PRAGMA user_version = {BL02_1_SCHEMA_VERSION};")
        conn.execute("COMMIT;")
        return True
    except BaseException as exc:
        migration_exc = exc
        try:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
        except Exception as rb_exc:
            exc.add_note(f"Cleanup warning: rollback failed: {rb_exc!r}")
        raise
    finally:
        _restore_foreign_keys(conn, original_fk, migration_exc)


def migrate_bl02_1_to_bl04_v3(conn: sqlite3.Connection) -> bool:
    """Upgrade a BL-02.1 database (or chained BL-02 DB) in place to BL-04 v3 (user_version=3).

    Enforces:
    - Immediate rejection if conn.in_transaction is True (never commits caller work).
    - Deterministic accounting_standard classification both pre-flight and inside BEGIN IMMEDIATE.
    - Preservation of all existing financial facts, spans, documents, FTS5, and provenance FKs.
    - PRAGMA foreign_keys capture before transaction and guaranteed restoration without masking errors.
    """
    # 1. Active caller transaction guard as the very first operation
    if conn.in_transaction:
        raise SchemaMigrationError(
            "Cannot run BL-04 v3 migration while a caller transaction is active; "
            "explicitly commit or roll back before retrying."
        )

    current_ver = get_schema_version(conn)
    if current_ver >= BL04_V3_SCHEMA_VERSION:
        return False

    if not _table_exists(conn, "companies"):
        raise SchemaMigrationError(
            "Cannot migrate empty database; call init_schema() to initialize fresh v3 schema."
        )

    # Chain BL-02 -> BL-02.1 first when starting from legacy v0/v1
    if current_ver < BL02_1_SCHEMA_VERSION:
        migrate_bl02_to_bl02_1(conn)
        if conn.in_transaction:
            raise SchemaMigrationError("Chained v1 -> v2 migration left transaction open.")

    if "accounting_standard" in _column_names(conn, "financial_facts"):
        fk_errors = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_errors:
            raise SchemaMigrationError(
                f"Existing database failed PRAGMA foreign_key_check: {fk_errors!r}"
            )
        conn.execute(f"PRAGMA user_version = {BL04_V3_SCHEMA_VERSION};")
        return False

    # 2. Read-only pre-flight classification before altering connection state
    _classify_v2_facts_snapshot(conn)

    # 3. Capture caller foreign_keys setting and disable outside any transaction
    original_fk = int(conn.execute("PRAGMA foreign_keys;").fetchone()[0])
    conn.execute("PRAGMA foreign_keys = OFF;")
    migration_exc: BaseException | None = None
    try:
        # 4. Execute transactional table rebuild
        conn.execute("BEGIN IMMEDIATE;")

        # Repeat accounting_standard classification inside BEGIN IMMEDIATE for snapshot consistency
        classified_map = _classify_v2_facts_snapshot(conn)

        legacy_calc_count = int(
            conn.execute("SELECT COUNT(*) FROM calculated_metrics").fetchone()[0]
        )
        if legacy_calc_count > 0:
            raise SchemaMigrationError(
                f"Cannot auto-migrate {legacy_calc_count} pre-existing calculated_metrics rows "
                "lacking formula_version and accounting_basis."
            )

        pre_counts = {
            tbl: int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
            for tbl in ("companies", "source_documents", "evidence_spans", "financial_facts")
        }

        existing_facts = conn.execute(
            """
            SELECT
                fact_id, company_id, document_id, evidence_span_id,
                metric_code, source_metric_label, reporting_basis,
                financial_year, reporting_period, period_type, period_end,
                raw_value_text, currency, raw_unit, scale_multiplier,
                canonical_value_inr, display_value_crores,
                extraction_method, validation_status, validation_notes, created_at
            FROM financial_facts
            ORDER BY rowid ASC
            """
        ).fetchall()

        conn.execute(
            """
            CREATE TABLE financial_facts__bl04_v3 (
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
                accounting_standard     TEXT NOT NULL
                                        CHECK (accounting_standard IN ('IND_AS', 'IFRS_INR')),
                reporting_basis         TEXT NOT NULL
                                        CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
                financial_year          TEXT NOT NULL,
                reporting_period        TEXT NOT NULL,
                period_type             TEXT NOT NULL CHECK (period_type IN ('Q', 'FY')),
                period_end              TEXT NOT NULL,
                raw_value_text          TEXT NOT NULL,
                currency                TEXT NOT NULL DEFAULT 'INR',
                raw_unit                TEXT NOT NULL
                                        CHECK (raw_unit IN ('CRORES', 'LAKHS', 'MILLIONS', 'BILLIONS', 'THOUSANDS', 'ABSOLUTE')),
                scale_multiplier        TEXT NOT NULL,
                canonical_value_inr     TEXT NOT NULL,
                display_value_crores    TEXT NOT NULL,
                extraction_method       TEXT NOT NULL,
                validation_status       TEXT NOT NULL
                                        CHECK (validation_status IN ('AUTO_VALIDATED', 'NEEDS_HUMAN_REVIEW', 'HUMAN_VERIFIED', 'REJECTED')),
                validation_notes        TEXT,
                created_at              TEXT NOT NULL,
                UNIQUE (fact_id, company_id, reporting_basis),
                FOREIGN KEY (document_id, company_id)
                    REFERENCES source_documents(document_id, company_id) ON DELETE RESTRICT,
                FOREIGN KEY (evidence_span_id, document_id, company_id)
                    REFERENCES evidence_spans(span_id, document_id, company_id) ON DELETE RESTRICT
            ) STRICT;
            """
        )

        for row in existing_facts:
            fact_id = str(row["fact_id"])
            acc_std = classified_map[fact_id]
            conn.execute(
                """
                INSERT INTO financial_facts__bl04_v3 (
                    fact_id, company_id, document_id, evidence_span_id,
                    metric_code, source_metric_label, accounting_standard, reporting_basis,
                    financial_year, reporting_period, period_type, period_end,
                    raw_value_text, currency, raw_unit, scale_multiplier,
                    canonical_value_inr, display_value_crores,
                    extraction_method, validation_status, validation_notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["fact_id"],
                    row["company_id"],
                    row["document_id"],
                    row["evidence_span_id"],
                    row["metric_code"],
                    row["source_metric_label"],
                    acc_std,
                    row["reporting_basis"],
                    row["financial_year"],
                    row["reporting_period"],
                    row["period_type"],
                    row["period_end"],
                    row["raw_value_text"],
                    row["currency"],
                    row["raw_unit"],
                    row["scale_multiplier"],
                    row["canonical_value_inr"],
                    row["display_value_crores"],
                    row["extraction_method"],
                    row["validation_status"],
                    row["validation_notes"],
                    row["created_at"],
                ),
            )

        conn.execute("DROP TABLE financial_facts;")
        conn.execute("ALTER TABLE financial_facts__bl04_v3 RENAME TO financial_facts;")
        conn.execute(
            """
            CREATE INDEX idx_facts_series
                ON financial_facts(company_id, reporting_basis, metric_code, reporting_period);
            """
        )
        conn.execute(
            """
            CREATE INDEX idx_facts_series_std
                ON financial_facts(company_id, reporting_basis, accounting_standard, metric_code, reporting_period);
            """
        )

        # Rebuild calculated_metric_inputs and calculated_metrics with identity & composite FKs
        conn.execute("DROP TABLE calculated_metric_inputs;")
        conn.execute("DROP TABLE calculated_metrics;")
        conn.execute(
            """
            CREATE TABLE calculated_metrics (
                calc_id                 TEXT PRIMARY KEY,
                company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
                reporting_basis         TEXT NOT NULL CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
                accounting_basis        TEXT NOT NULL CHECK (accounting_basis IN ('IFRS_INR', 'IND_AS', 'CROSS_STANDARD')),
                calc_metric_code        TEXT NOT NULL
                                        CHECK (calc_metric_code IN (
                                            'EBITDA_DERIVED',
                                            'OPERATING_PROFIT_DERIVED',
                                            'OPERATING_MARGIN_PCT',
                                            'REVENUE_YOY_PCT',
                                            'REVENUE_QOQ_PCT',
                                            'OP_PROFIT_YOY_PCT',
                                            'OP_PROFIT_QOQ_PCT',
                                            'PAT_YOY_PCT',
                                            'PAT_QOQ_PCT',
                                            'OP_MARGIN_YOY_BPS',
                                            'OP_MARGIN_QOQ_BPS'
                                        )),
                formula_version         TEXT NOT NULL,
                metric_definition_note  TEXT NOT NULL,
                reporting_period        TEXT NOT NULL,
                comparison_period       TEXT,
                formula_expression      TEXT NOT NULL,
                computation_status      TEXT NOT NULL
                                        CHECK (computation_status IN (
                                            'COMPUTED',
                                            'NOT_COMPARABLE_MISSING_PERIOD',
                                            'NOT_APPLICABLE_NON_POSITIVE_BASE',
                                            'DEFINITION_MISMATCH',
                                            'CONFLICTING_INPUTS',
                                            'UNVALIDATED_INPUT'
                                        )),
                output_value            TEXT,
                output_unit             TEXT NOT NULL CHECK (output_unit IN ('INR_CRORES', 'PERCENT', 'BPS')),
                computed_at             TEXT NOT NULL,
                UNIQUE (calc_id, company_id, reporting_basis)
            ) STRICT;
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX idx_calc_metrics_identity
                ON calculated_metrics(
                    company_id,
                    reporting_basis,
                    accounting_basis,
                    calc_metric_code,
                    formula_version,
                    reporting_period,
                    COALESCE(comparison_period, '')
                );
            """
        )
        conn.execute(
            """
            CREATE TABLE calculated_metric_inputs (
                calc_id                 TEXT NOT NULL REFERENCES calculated_metrics(calc_id) ON DELETE RESTRICT,
                input_role              TEXT NOT NULL,
                fact_id                 TEXT NOT NULL REFERENCES financial_facts(fact_id) ON DELETE RESTRICT,
                company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
                reporting_basis         TEXT NOT NULL CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
                PRIMARY KEY (calc_id, input_role),
                FOREIGN KEY (calc_id, company_id, reporting_basis)
                    REFERENCES calculated_metrics(calc_id, company_id, reporting_basis) ON DELETE RESTRICT,
                FOREIGN KEY (fact_id, company_id, reporting_basis)
                    REFERENCES financial_facts(fact_id, company_id, reporting_basis) ON DELETE RESTRICT
            ) STRICT;
            """
        )

        # Verify row preservation and 100% FK integrity before commit
        post_counts = {
            tbl: int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
            for tbl in ("companies", "source_documents", "evidence_spans", "financial_facts")
        }
        if post_counts != pre_counts:
            raise SchemaMigrationError(
                f"v2 -> v3 migration aborted due to row count mismatch: pre={pre_counts}, post={post_counts}"
            )

        fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_violations:
            details = [tuple(v) for v in fk_violations]
            raise SchemaMigrationError(
                f"BL-02.1 -> BL-04 v3 migration aborted due to provenance FK violations: {details}"
            )

        conn.execute(f"PRAGMA user_version = {BL04_V3_SCHEMA_VERSION};")
        conn.execute("COMMIT;")
        return True
    except BaseException as exc:
        migration_exc = exc
        try:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
        except Exception as rb_exc:
            exc.add_note(f"Cleanup warning: rollback failed: {rb_exc!r}")
        raise
    finally:
        _restore_foreign_keys(conn, original_fk, migration_exc)


_V4_RESEARCH_RUNS_COLUMNS = frozenset(
    {
        "run_id",
        "company_id",
        "reporting_basis",
        "focus_period",
        "query_text",
        "execution_mode",
        "prompt_version",
        "selected_doc_ids_json",
        "llm_provider",
        "llm_model_id",
        "run_status",
        "input_tokens",
        "output_tokens",
        "latency_ms",
        "error_summary",
        "created_at",
    }
)

_V4_GENERATED_CLAIMS_COLUMNS = frozenset(
    {
        "claim_id",
        "run_id",
        "company_id",
        "brief_section",
        "display_order",
        "epistemic_class",
        "fact_attribution_kind",
        "narrative_verdict",
        "verdict_provenance",
        "claim_text",
        "deterministic_check_status",
        "semantic_review_status",
        "referenced_numbers_json",
        "evidence_gap_type",
        "verification_notes",
    }
)

_V4_CLAIM_EVIDENCE_LINKS_COLUMNS = frozenset(
    {
        "link_id",
        "claim_id",
        "company_id",
        "support_role",
        "basis_match_status",
        "span_id",
        "fact_id",
        "calc_id",
    }
)

_V4_PARENT_UNIQUE_INDEXES: dict[str, tuple[str, tuple[str, ...]]] = {
    "idx_spans_id_company": ("evidence_spans", ("span_id", "company_id")),
    "idx_facts_id_company": ("financial_facts", ("fact_id", "company_id")),
    "idx_calcs_id_company": ("calculated_metrics", ("calc_id", "company_id")),
}

_V4_RESEARCH_INDEXES = (
    "idx_research_runs_company_created",
    "idx_generated_claims_run_order",
    "idx_claim_links_claim",
)

_V4_ONLY_RESEARCH_INDEXES = (
    "idx_research_runs_company_created",
    "idx_generated_claims_run_order",
)


def _index_exists(conn: sqlite3.Connection, index_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = ?",
        (index_name,),
    ).fetchone()
    return row is not None


def _table_sql_normalized(conn: sqlite3.Connection, table_name: str) -> str:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    if row is None or row[0] is None:
        return ""
    return " ".join(str(row[0]).split()).upper()


def _foreign_key_signatures(
    conn: sqlite3.Connection, table_name: str
) -> set[tuple[str, tuple[str, ...], tuple[str, ...]]]:
    rows = conn.execute(f"PRAGMA foreign_key_list({table_name});").fetchall()
    grouped: dict[int, list[sqlite3.Row]] = {}
    for row in rows:
        grouped.setdefault(int(row["id"]), []).append(row)
    signatures: set[tuple[str, tuple[str, ...], tuple[str, ...]]] = set()
    for fk_rows in grouped.values():
        fk_rows.sort(key=lambda r: int(r["seq"]))
        target_table = str(fk_rows[0]["table"])
        from_cols = tuple(str(r["from"]) for r in fk_rows)
        to_cols = tuple(str(r["to"]) for r in fk_rows)
        signatures.add((target_table, from_cols, to_cols))
    return signatures


def _has_any_v4_schema_markers(conn: sqlite3.Connection) -> bool:
    """Detect whether any v4-only column or parent unique index already exists."""
    rr_cols = _column_names(conn, "research_runs") if _table_exists(conn, "research_runs") else set()
    gc_cols = _column_names(conn, "generated_claims") if _table_exists(conn, "generated_claims") else set()
    cel_cols = (
        _column_names(conn, "claim_evidence_links")
        if _table_exists(conn, "claim_evidence_links")
        else set()
    )

    if rr_cols & {
        "query_text",
        "execution_mode",
        "prompt_version",
        "input_tokens",
        "output_tokens",
        "latency_ms",
        "error_summary",
    }:
        return True
    if gc_cols & {
        "company_id",
        "fact_attribution_kind",
        "verdict_provenance",
        "deterministic_check_status",
        "semantic_review_status",
        "referenced_numbers_json",
        "evidence_gap_type",
    }:
        return True
    if cel_cols & {"company_id", "basis_match_status"}:
        return True
    for idx_name in _V4_PARENT_UNIQUE_INDEXES:
        if _index_exists(conn, idx_name):
            return True
    for idx_name in _V4_ONLY_RESEARCH_INDEXES:
        if _index_exists(conn, idx_name):
            return True
    return False


def _validate_complete_v4_schema(conn: sqlite3.Connection) -> list[str]:
    """Verify full v4 structural and constraint completeness before stamping user_version=4."""
    issues: list[str] = []

    required_tables = (
        ("research_runs", _V4_RESEARCH_RUNS_COLUMNS),
        ("generated_claims", _V4_GENERATED_CLAIMS_COLUMNS),
        ("claim_evidence_links", _V4_CLAIM_EVIDENCE_LINKS_COLUMNS),
    )
    for tbl, expected_cols in required_tables:
        if not _table_exists(conn, tbl):
            issues.append(f"missing table {tbl}")
            continue
        actual_cols = _column_names(conn, tbl)
        missing_cols = sorted(expected_cols - actual_cols)
        if missing_cols:
            issues.append(f"{tbl} missing columns {missing_cols}")
        norm_sql = _table_sql_normalized(conn, tbl)
        if "STRICT" not in norm_sql:
            issues.append(f"{tbl} is not STRICT")

    for idx_name, (tbl_name, expected_idx_cols) in _V4_PARENT_UNIQUE_INDEXES.items():
        if not _index_exists(conn, idx_name):
            issues.append(f"missing parent unique index {idx_name}")
            continue
        idx_rows = conn.execute(f"PRAGMA index_list({tbl_name});").fetchall()
        matched_idx = next((r for r in idx_rows if str(r["name"]) == idx_name), None)
        if matched_idx is None or int(matched_idx["unique"]) != 1:
            issues.append(f"index {idx_name} on {tbl_name} is not UNIQUE")
            continue
        info_rows = sorted(
            conn.execute(f"PRAGMA index_info({idx_name});").fetchall(),
            key=lambda r: int(r["seqno"]),
        )
        actual_idx_cols = tuple(str(r["name"]) for r in info_rows)
        if actual_idx_cols != expected_idx_cols:
            issues.append(
                f"index {idx_name} columns mismatch: expected {expected_idx_cols}, got {actual_idx_cols}"
            )

    for idx_name in _V4_RESEARCH_INDEXES:
        if not _index_exists(conn, idx_name):
            issues.append(f"missing research index {idx_name}")

    rr_sql = _table_sql_normalized(conn, "research_runs")
    if rr_sql and "UNIQUE (RUN_ID, COMPANY_ID)" not in rr_sql:
        issues.append("research_runs missing UNIQUE (run_id, company_id)")

    gc_sql = _table_sql_normalized(conn, "generated_claims")
    if gc_sql:
        if "(NARRATIVE_VERDICT IS NULL) = (VERDICT_PROVENANCE IS NULL)" not in gc_sql:
            issues.append("generated_claims missing narrative_verdict/verdict_provenance pairing CHECK")
        if (
            "(EPISTEMIC_CLASS = 'VERIFIED_FACT' AND FACT_ATTRIBUTION_KIND IS NOT NULL)"
            not in gc_sql
            or "(EPISTEMIC_CLASS != 'VERIFIED_FACT' AND FACT_ATTRIBUTION_KIND IS NULL)"
            not in gc_sql
        ):
            issues.append("generated_claims missing VERIFIED_FACT/fact_attribution_kind pairing CHECK")
        if "DEFAULT 'NOT_REVIEWED'" not in gc_sql:
            issues.append("generated_claims semantic_review_status missing DEFAULT 'NOT_REVIEWED'")
        if ("research_runs", ("run_id", "company_id"), ("run_id", "company_id")) not in _foreign_key_signatures(
            conn, "generated_claims"
        ):
            issues.append("generated_claims missing composite FK (run_id, company_id)")

    cel_sql = _table_sql_normalized(conn, "claim_evidence_links")
    if cel_sql:
        if "DEFAULT 'MATCHES_RUN_BASIS'" in cel_sql:
            issues.append("claim_evidence_links still carries disallowed DEFAULT 'MATCHES_RUN_BASIS'")
        if "((SPAN_ID IS NOT NULL) + (FACT_ID IS NOT NULL) + (CALC_ID IS NOT NULL)) = 1" not in cel_sql:
            issues.append("claim_evidence_links missing single-anchor XOR CHECK")
        cel_fks = _foreign_key_signatures(conn, "claim_evidence_links")
        for expected_fk in (
            ("generated_claims", ("claim_id", "company_id"), ("claim_id", "company_id")),
            ("evidence_spans", ("span_id", "company_id"), ("span_id", "company_id")),
            ("financial_facts", ("fact_id", "company_id"), ("fact_id", "company_id")),
            ("calculated_metrics", ("calc_id", "company_id"), ("calc_id", "company_id")),
        ):
            if expected_fk not in cel_fks:
                issues.append(f"claim_evidence_links missing composite FK {expected_fk}")

    return issues


def migrate_bl04_v3_to_bl05_v4(conn: sqlite3.Connection) -> bool:
    """Upgrade a BL-04 v3 database (or chained v1/v2 DB) in place to BL-05 v4 (user_version=4).

    Enforces:
    - Immediate rejection if conn.in_transaction is True (never commits caller work).
    - Preservation of all existing companies, source_documents, evidence_spans, FTS5,
      financial_facts, calculated_metrics, and calculated_metric_inputs rows.
    - Composite company_id provenance FKs and single-anchor XOR checks on research tables.
    - PRAGMA foreign_keys capture before transaction and restoration without masking errors.
    """
    # 1. Active caller transaction guard as the very first operation
    if conn.in_transaction:
        raise SchemaMigrationError(
            "Cannot run BL-05 v4 migration while a caller transaction is active; "
            "explicitly commit or roll back before retrying."
        )

    current_ver = get_schema_version(conn)
    if current_ver >= CURRENT_SCHEMA_VERSION:
        return False

    if not _table_exists(conn, "companies"):
        raise SchemaMigrationError(
            "Cannot migrate empty database; call init_schema() to initialize fresh v4 schema."
        )

    # Chain v1/v2 -> v3 first when starting from an earlier schema version
    if current_ver < BL04_V3_SCHEMA_VERSION:
        migrate_bl02_1_to_bl04_v3(conn)
        if conn.in_transaction:
            raise SchemaMigrationError("Chained migration to v3 left transaction open.")

    if _has_any_v4_schema_markers(conn):
        issues = _validate_complete_v4_schema(conn)
        if issues:
            raise SchemaMigrationError(
                "Partially upgraded or inconsistent BL-05 v4 schema detected; "
                f"aborting without modifying database: {issues}"
            )
        fk_errors = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_errors:
            raise SchemaMigrationError(
                f"Existing database failed PRAGMA foreign_key_check: {fk_errors!r}"
            )
        conn.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION};")
        return False

    # 2. Capture caller foreign_keys setting and disable outside any transaction
    original_fk = int(conn.execute("PRAGMA foreign_keys;").fetchone()[0])
    conn.execute("PRAGMA foreign_keys = OFF;")
    migration_exc: BaseException | None = None
    try:
        # 3. Execute transactional upgrade
        conn.execute("BEGIN IMMEDIATE;")

        legacy_research_counts = {
            tbl: int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
            for tbl in ("research_runs", "generated_claims", "claim_evidence_links")
        }
        if any(legacy_research_counts.values()):
            raise SchemaMigrationError(
                f"Cannot auto-migrate non-empty legacy v3 research tables: {legacy_research_counts}"
            )

        preserved_tables = (
            "companies",
            "source_documents",
            "evidence_spans",
            "financial_facts",
            "calculated_metrics",
            "calculated_metric_inputs",
        )
        pre_counts = {
            tbl: int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
            for tbl in preserved_tables
        }

        # Add lightweight parent UNIQUE indexes (zero rebuild of data tables)
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_spans_id_company ON evidence_spans(span_id, company_id);"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_facts_id_company ON financial_facts(fact_id, company_id);"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_calcs_id_company ON calculated_metrics(calc_id, company_id);"
        )

        # Rebuild the 3 empty research tables into v4 contracts
        conn.execute("DROP TABLE claim_evidence_links;")
        conn.execute("DROP TABLE generated_claims;")
        conn.execute("DROP TABLE research_runs;")

        conn.execute(
            """
            CREATE TABLE research_runs (
                run_id                  TEXT PRIMARY KEY,
                company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
                reporting_basis         TEXT NOT NULL CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
                focus_period            TEXT NOT NULL,
                query_text              TEXT NOT NULL,
                execution_mode          TEXT NOT NULL
                                        CHECK (execution_mode IN (
                                            'LLM_SYNTHESIS',
                                            'DETERMINISTIC_ONLY',
                                            'DETERMINISTIC_FALLBACK'
                                        )),
                prompt_version          TEXT NOT NULL,
                selected_doc_ids_json   TEXT NOT NULL,
                llm_provider            TEXT NOT NULL,
                llm_model_id            TEXT NOT NULL,
                run_status              TEXT NOT NULL
                                        CHECK (run_status IN (
                                            'COMPLETED_CHECKS_PASSED',
                                            'COMPLETED_WITH_DOWNGRADES',
                                            'COMPLETED_DETERMINISTIC_ONLY',
                                            'COMPLETED_DETERMINISTIC_FALLBACK',
                                            'FAILED'
                                        )),
                input_tokens            INTEGER,
                output_tokens           INTEGER,
                latency_ms              INTEGER,
                error_summary           TEXT,
                created_at              TEXT NOT NULL,
                UNIQUE (run_id, company_id)
            ) STRICT;
            """
        )
        conn.execute(
            "CREATE INDEX idx_research_runs_company_created ON research_runs(company_id, created_at DESC);"
        )

        conn.execute(
            """
            CREATE TABLE generated_claims (
                claim_id                    TEXT PRIMARY KEY,
                run_id                      TEXT NOT NULL REFERENCES research_runs(run_id) ON DELETE RESTRICT,
                company_id                  TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
                brief_section               TEXT NOT NULL
                                            CHECK (brief_section IN (
                                                'FINANCIAL_SNAPSHOT',
                                                'NARRATIVE_VS_NUMBERS',
                                                'DEFINITION_AND_SCOPE_NOTES',
                                                'UNRESOLVED_UNCERTAINTIES'
                                            )),
                display_order               INTEGER NOT NULL,
                epistemic_class             TEXT NOT NULL
                                            CHECK (epistemic_class IN (
                                                'VERIFIED_FACT',
                                                'CALCULATED_METRIC',
                                                'MODEL_INTERPRETATION',
                                                'UNRESOLVED_UNCERTAINTY'
                                            )),
                fact_attribution_kind       TEXT
                                            CHECK (fact_attribution_kind IS NULL OR fact_attribution_kind IN (
                                                'STATUTORY_FINANCIAL_FACT',
                                                'SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT'
                                            )),
                narrative_verdict           TEXT
                                            CHECK (narrative_verdict IS NULL OR narrative_verdict IN (
                                                'SUPPORTED',
                                                'PARTIALLY_SUPPORTED',
                                                'CONTRADICTED',
                                                'INSUFFICIENT_EVIDENCE'
                                            )),
                verdict_provenance          TEXT
                                            CHECK (verdict_provenance IS NULL OR verdict_provenance IN (
                                                'MODEL_ASSESSED',
                                                'DETERMINISTIC_SYSTEM',
                                                'HUMAN_REVIEWED'
                                            )),
                claim_text                  TEXT NOT NULL,
                deterministic_check_status  TEXT NOT NULL
                                            CHECK (deterministic_check_status IN (
                                                'DETERMINISTIC_CHECKS_PASSED',
                                                'DETERMINISTIC_CHECKS_FAILED',
                                                'REJECTED_POLICY_VIOLATION'
                                            )),
                semantic_review_status      TEXT NOT NULL DEFAULT 'NOT_REVIEWED'
                                            CHECK (semantic_review_status IN (
                                                'NOT_REVIEWED',
                                                'SEMANTICALLY_REVIEWED'
                                            )),
                referenced_numbers_json     TEXT,
                evidence_gap_type           TEXT
                                            CHECK (evidence_gap_type IS NULL OR evidence_gap_type IN (
                                                'NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS',
                                                'EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE',
                                                'DOCUMENT_QUARANTINED_SCANNED',
                                                'METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS',
                                                'ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS'
                                            )),
                verification_notes          TEXT,
                CHECK ((narrative_verdict IS NULL) = (verdict_provenance IS NULL)),
                CHECK (
                    (epistemic_class = 'VERIFIED_FACT' AND fact_attribution_kind IS NOT NULL)
                    OR (epistemic_class != 'VERIFIED_FACT' AND fact_attribution_kind IS NULL)
                ),
                UNIQUE (claim_id, company_id),
                FOREIGN KEY (run_id, company_id)
                    REFERENCES research_runs(run_id, company_id) ON DELETE RESTRICT
            ) STRICT;
            """
        )
        conn.execute(
            "CREATE INDEX idx_generated_claims_run_order ON generated_claims(run_id, brief_section, display_order);"
        )

        conn.execute(
            """
            CREATE TABLE claim_evidence_links (
                link_id                 TEXT PRIMARY KEY,
                claim_id                TEXT NOT NULL REFERENCES generated_claims(claim_id) ON DELETE RESTRICT,
                company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
                support_role            TEXT NOT NULL
                                        CHECK (support_role IN (
                                            'MANAGEMENT_NARRATIVE',
                                            'REPORTED_FACT',
                                            'SUPPORTING_CALCULATION',
                                            'FOOTNOTE_CONTEXT'
                                        )),
                basis_match_status      TEXT NOT NULL
                                        CHECK (basis_match_status IN (
                                            'MATCHES_RUN_BASIS',
                                            'CROSS_SCOPE_CONTEXT_ONLY'
                                        )),
                span_id                 TEXT REFERENCES evidence_spans(span_id) ON DELETE RESTRICT,
                fact_id                 TEXT REFERENCES financial_facts(fact_id) ON DELETE RESTRICT,
                calc_id                 TEXT REFERENCES calculated_metrics(calc_id) ON DELETE RESTRICT,
                CHECK (((span_id IS NOT NULL) + (fact_id IS NOT NULL) + (calc_id IS NOT NULL)) = 1),
                FOREIGN KEY (claim_id, company_id)
                    REFERENCES generated_claims(claim_id, company_id) ON DELETE RESTRICT,
                FOREIGN KEY (span_id, company_id)
                    REFERENCES evidence_spans(span_id, company_id) ON DELETE RESTRICT,
                FOREIGN KEY (fact_id, company_id)
                    REFERENCES financial_facts(fact_id, company_id) ON DELETE RESTRICT,
                FOREIGN KEY (calc_id, company_id)
                    REFERENCES calculated_metrics(calc_id, company_id) ON DELETE RESTRICT
            ) STRICT;
            """
        )
        conn.execute(
            "CREATE INDEX idx_claim_links_claim ON claim_evidence_links(claim_id);"
        )

        post_counts = {
            tbl: int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
            for tbl in preserved_tables
        }
        if post_counts != pre_counts:
            raise SchemaMigrationError(
                f"v3 -> v4 migration aborted due to row count mismatch: pre={pre_counts}, post={post_counts}"
            )

        fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_violations:
            details = [tuple(v) for v in fk_violations]
            raise SchemaMigrationError(
                f"BL-04 v3 -> BL-05 v4 migration aborted due to provenance FK violations: {details}"
            )

        conn.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION};")
        conn.execute("COMMIT;")
        return True
    except BaseException as exc:
        migration_exc = exc
        try:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
        except Exception as rb_exc:
            exc.add_note(f"Cleanup warning: rollback failed: {rb_exc!r}")
        raise
    finally:
        _restore_foreign_keys(conn, original_fk, migration_exc)
