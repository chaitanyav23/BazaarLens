# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Deterministic SQLite schema migrations tracked via PRAGMA user_version (BL-02.1 through FA-3 v5).

Because SQLite ALTER TABLE cannot add composite UNIQUE/FOREIGN KEY constraints or
modify CHECK constraints in place, schema upgrades use SQLite's transactional
table-rebuild procedure with active-transaction guards, PRAGMA foreign_keys
preservation, PRAGMA foreign_key_check verification, and deterministic backfills.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from app.core.section_classification import extract_legacy_bl02_section_role
from app.db.backup import (
    BackupVerificationError,
    create_wal_safe_sqlite_backup,
    restore_sqlite_backup,
    restore_sqlite_backup_into_connection,
)
from app.core.formula_registry import (
    BL04_FORMULA_REGISTRY,
    lookup_formula_spec,
    validate_formula_registry,
)

BL02_1_SCHEMA_VERSION = 2
BL04_V3_SCHEMA_VERSION = 3
BL05_V4_SCHEMA_VERSION = 4
BL05_V5_SCHEMA_VERSION = 5
CURRENT_SCHEMA_VERSION = BL05_V5_SCHEMA_VERSION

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


def _restore_recursive_triggers(
    conn: sqlite3.Connection,
    original_rt: int,
    migration_exc: BaseException | None,
) -> None:
    """Restore PRAGMA recursive_triggers outside a transaction without masking migration failures."""
    target_state = "ON" if original_rt else "OFF"
    try:
        conn.execute(f"PRAGMA recursive_triggers = {target_state};")
    except Exception as rt_exc:
        if migration_exc is not None:
            migration_exc.add_note(
                f"Cleanup warning: failed to restore PRAGMA recursive_triggers={target_state}: {rt_exc!r}"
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
    if current_ver >= BL05_V4_SCHEMA_VERSION:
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
        conn.execute(f"PRAGMA user_version = {BL05_V4_SCHEMA_VERSION};")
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

        conn.execute(f"PRAGMA user_version = {BL05_V4_SCHEMA_VERSION};")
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


_V5_NEW_TABLES = (
    "users",
    "sessions",
    "processing_jobs",
    "app_settings",
    "change_events",
)

_V5_CALC_TRIGGERS = (
    "trg_calc_metrics_terminal_no_update",
    "trg_calc_metrics_terminal_no_delete",
    "trg_calc_metrics_no_mutation_on_terminal_transition",
    "trg_calc_metrics_no_direct_terminal_insert",
    "trg_calc_metrics_supersession_replacement_valid",
    "trg_calc_metrics_supersession_target_check",
    "trg_calc_inputs_no_insert_on_terminal",
    "trg_calc_inputs_no_update_on_terminal",
    "trg_calc_inputs_no_delete_on_terminal",
    "trg_calc_metrics_no_replace_terminal",
    "trg_calc_metrics_no_update_or_replace_terminal",
)


def _trigger_exists(conn: sqlite3.Connection, trigger_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = ?",
        (trigger_name,),
    ).fetchone()
    return row is not None


def _has_any_v5_schema_markers(conn: sqlite3.Connection) -> bool:
    for tbl in _V5_NEW_TABLES:
        if _table_exists(conn, tbl):
            return True
    if _table_exists(conn, "calculated_metrics"):
        cm_cols = _column_names(conn, "calculated_metrics")
        if cm_cols & {
            "formula_lineage_id",
            "calc_revision",
            "comparison_period_key",
            "lifecycle_status",
            "superseded_at",
            "superseded_by_calc_id",
            "retired_at",
            "retirement_reason",
        }:
            return True
    if _table_exists(conn, "source_documents"):
        sd_cols = _column_names(conn, "source_documents")
        if sd_cols & {"lifecycle_status", "superseded_by_document_id", "row_version", "updated_at"}:
            return True
    for trg in _V5_CALC_TRIGGERS:
        if _trigger_exists(conn, trg):
            return True
    return False


def _validate_complete_v5_schema(conn: sqlite3.Connection) -> list[str]:
    """Verify full Schema v5 structural, constraint, trigger, and watermark completeness."""
    issues = _validate_complete_v4_schema(conn)
    issues = [
        issue
        for issue in issues
        if "idx_calcs_id_company" not in issue and "calculated_metrics" not in issue
    ]

    expected_cols_by_table = {
        "companies": {"row_version", "updated_at"},
        "source_documents": {"lifecycle_status", "superseded_by_document_id", "row_version", "updated_at"},
        "financial_facts": {"row_version", "updated_at"},
        "calculated_metrics": {
            "formula_lineage_id",
            "calc_revision",
            "comparison_period_key",
            "lifecycle_status",
            "superseded_at",
            "superseded_by_calc_id",
            "retired_at",
            "retirement_reason",
        },
        "research_runs": {"initiated_by_user_id"},
        "users": {"user_id", "username", "role", "password_hash", "is_active", "row_version"},
        "sessions": {"session_id", "user_id", "token_sha256", "csrf_token_sha256"},
        "processing_jobs": {"job_id", "job_type", "status", "progress_pct", "payload_json", "row_version"},
        "app_settings": {"setting_key", "value_json", "row_version", "updated_at"},
        "change_events": {"event_id", "event_type", "entity_type", "entity_id", "payload_json", "created_at"},
    }
    for tbl, req_cols in expected_cols_by_table.items():
        if not _table_exists(conn, tbl):
            issues.append(f"missing v5 table {tbl}")
            continue
        missing = sorted(req_cols - _column_names(conn, tbl))
        if missing:
            issues.append(f"{tbl} missing v5 columns {missing}")
        if "STRICT" not in _table_sql_normalized(conn, tbl):
            issues.append(f"{tbl} is not STRICT")

    for idx_name in (
        "idx_source_docs_company_lifecycle",
        "idx_calc_metrics_active_lineage",
        "idx_calc_metrics_lineage_revision",
        "idx_calcs_id_company",
        "idx_calc_metrics_superseded_by",
        "idx_sessions_user_active",
        "idx_processing_jobs_status_created",
        "idx_change_events_company_event",
        "idx_change_events_created",
    ):
        if not _index_exists(conn, idx_name):
            issues.append(f"missing v5 index {idx_name}")

    for trg in _V5_CALC_TRIGGERS:
        if not _trigger_exists(conn, trg):
            issues.append(f"missing v5 trigger {trg}")

    rr_sql = _table_sql_normalized(conn, "research_runs")
    if rr_sql:
        if "DETERMINISTIC_FALLBACK" in rr_sql:
            issues.append("research_runs still allows retired DETERMINISTIC_FALLBACK enum")

    if _table_exists(conn, "app_settings"):
        wm = conn.execute(
            "SELECT 1 FROM app_settings WHERE setting_key = 'system.change_events_watermark'"
        ).fetchone()
        if wm is None:
            issues.append("app_settings missing system.change_events_watermark seed row")

    return issues


def _classify_v4_calculated_metrics_snapshot(conn: sqlite3.Connection) -> dict[str, str]:
    """Deterministically resolve formula_lineage_id for every existing calculated_metrics row."""
    rows = conn.execute(
        """
        SELECT calc_id, calc_metric_code, formula_version
        FROM calculated_metrics
        ORDER BY calc_id ASC
        """
    ).fetchall()

    lineage_map: dict[str, str] = {}
    unmapped: list[tuple[str, str, str]] = []
    for row in rows:
        calc_id = str(row["calc_id"])
        code = str(row["calc_metric_code"])
        ver = str(row["formula_version"])
        spec = lookup_formula_spec(code, ver, registry=BL04_FORMULA_REGISTRY)
        if spec is None:
            unmapped.append((calc_id, code, ver))
        else:
            lineage_map[calc_id] = spec.formula_lineage_id

    if unmapped:
        raise SchemaMigrationError(
            "Cannot deterministically resolve formula_lineage_id during v4 -> v5 migration "
            f"for calculated_metrics row(s): {unmapped}. Aborting without modifying database."
        )
    return lineage_map


def _check_v4_research_runs_fa4_compatibility(conn: sqlite3.Connection) -> None:
    """Refuse v5 migration when persisted research_runs use retired fallback enums."""
    legacy_rows = conn.execute(
        """
        SELECT run_id, execution_mode, run_status
        FROM research_runs
        WHERE execution_mode = 'DETERMINISTIC_FALLBACK'
           OR run_status = 'COMPLETED_DETERMINISTIC_FALLBACK'
        ORDER BY run_id ASC
        """
    ).fetchall()
    if legacy_rows:
        details = [(str(r["run_id"]), str(r["execution_mode"]), str(r["run_status"])) for r in legacy_rows]
        raise SchemaMigrationError(
            "Cannot migrate research_runs containing retired FA-4 DETERMINISTIC_FALLBACK / "
            f"COMPLETED_DETERMINISTIC_FALLBACK records: {details}. Resolve or archive them before upgrading."
        )


def _main_database_file_path(conn: sqlite3.Connection) -> Path | None:
    rows = conn.execute("PRAGMA database_list;").fetchall()
    for row in rows:
        if str(row[1]) == "main":
            raw_file = str(row[2] or "").strip()
            if raw_file:
                return Path(raw_file)
    return None


def migrate_bl05_v4_to_v5(
    conn: sqlite3.Connection,
    *,
    backup_dir: Path | str | None = None,
) -> Path | None:
    """Upgrade an existing v1/v2/v3/v4 database cleanly to Schema v5 with one pre-upgrade backup gate.

    Guarantees:
    - Captures original user_version and connection PRAGMAs before any DDL.
    - Creates and verifies a WAL-safe backup of the original database BEFORE running any migration stage.
    - Aborts cleanly with zero DDL executed if backup creation or verification fails.
    - Protects chained upgrades (v1->v2->v3->v4->v5) atomically: any failure restores the
      database back to its exact original state while preserving the verified original backup.
    """
    # 1. Active caller transaction guard as the very first operation
    if conn.in_transaction:
        raise SchemaMigrationError(
            "Cannot run Schema v5 migration while a caller transaction is active; "
            "explicitly commit or roll back before retrying."
        )

    # 2. Capture original schema version & connection PRAGMAs before any DDL
    original_version = get_schema_version(conn)
    if original_version >= BL05_V5_SCHEMA_VERSION:
        issues = _validate_complete_v5_schema(conn)
        if issues:
            raise SchemaMigrationError(
                f"Existing v5 database has incomplete or inconsistent schema: {issues}"
            )
        return None

    if not _table_exists(conn, "companies"):
        raise SchemaMigrationError(
            "Cannot migrate empty database; call init_schema() to initialize fresh v5 schema."
        )

    if original_version == BL05_V4_SCHEMA_VERSION and _has_any_v5_schema_markers(conn):
        issues = _validate_complete_v5_schema(conn)
        if issues:
            raise SchemaMigrationError(
                "Partially upgraded or inconsistent Schema v5 database detected; "
                f"aborting without modifying database: {issues}"
            )

    original_fk = int(conn.execute("PRAGMA foreign_keys;").fetchone()[0])
    original_rt = int(conn.execute("PRAGMA recursive_triggers;").fetchone()[0])
    original_journal_mode = str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower()

    # 3. MANDATORY PRE-UPGRADE BACKUP GATE BEFORE ANY MIGRATION DDL OR EARLIER CHAIN STAGE
    backup_path: Path | None = None
    mem_backup_conn: sqlite3.Connection | None = None
    db_file = _main_database_file_path(conn)
    if db_file is not None:
        target_backup_dir = Path(backup_dir) if backup_dir is not None else db_file.parent / "backups"
        try:
            bkp_result = create_wal_safe_sqlite_backup(
                db_file,
                target_backup_dir,
                label=f"pre_v5_from_v{original_version}",
                expected_user_version=original_version,
            )
            backup_path = bkp_result.backup_path
        except Exception as exc:
            raise SchemaMigrationError(
                f"Mandatory pre-upgrade backup gate failed; database left unchanged at v{original_version}: {exc}"
            ) from exc
    elif isinstance(conn, sqlite3.Connection):
        mem_backup_conn = sqlite3.connect(":memory:")
        conn.backup(mem_backup_conn)

    chained_mutated = False
    migration_exc: BaseException | None = None
    try:
        # 4. Execute earlier chained migrations only AFTER the verified original-version backup exists
        if get_schema_version(conn) < BL02_1_SCHEMA_VERSION:
            migrate_bl02_to_bl02_1(conn)
            chained_mutated = True
        if get_schema_version(conn) < BL04_V3_SCHEMA_VERSION:
            migrate_bl02_1_to_bl04_v3(conn)
            chained_mutated = True
        if get_schema_version(conn) < BL05_V4_SCHEMA_VERSION:
            migrate_bl04_v3_to_bl05_v4(conn)
            chained_mutated = True

        if conn.in_transaction:
            raise SchemaMigrationError("Chained pre-v5 migration left transaction open.")

        if _has_any_v5_schema_markers(conn):
            issues = _validate_complete_v5_schema(conn)
            if issues:
                raise SchemaMigrationError(
                    "Partially upgraded or inconsistent Schema v5 database detected; "
                    f"aborting without modifying database: {issues}"
                )
            fk_errors = conn.execute("PRAGMA foreign_key_check;").fetchall()
            if fk_errors:
                raise SchemaMigrationError(
                    f"Existing database failed PRAGMA foreign_key_check: {fk_errors!r}"
                )
            conn.execute(f"PRAGMA user_version = {BL05_V5_SCHEMA_VERSION};")
            return backup_path

        # 5. Pre-v5 read-only classification & validation
        registry_errors = validate_formula_registry(BL04_FORMULA_REGISTRY)
        if registry_errors:
            raise SchemaMigrationError(f"Formula registry validation failed: {registry_errors}")

        _check_v4_research_runs_fa4_compatibility(conn)
        _classify_v4_calculated_metrics_snapshot(conn)

        # 6. Disable foreign_keys outside transaction right before BEGIN IMMEDIATE v5 rebuild
        conn.execute("PRAGMA foreign_keys = OFF;")
        # 7. Execute transactional v5 rebuild & creation
        conn.execute("BEGIN IMMEDIATE;")

        # Re-validate inside BEGIN IMMEDIATE for snapshot consistency
        _check_v4_research_runs_fa4_compatibility(conn)
        lineage_map = _classify_v4_calculated_metrics_snapshot(conn)

        preserved_tables = (
            "companies",
            "source_documents",
            "evidence_spans",
            "financial_facts",
            "calculated_metrics",
            "calculated_metric_inputs",
            "research_runs",
            "generated_claims",
            "claim_evidence_links",
        )
        pre_counts = {
            tbl: int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
            for tbl in preserved_tables
        }

        # 6a. Rebuild companies (+ row_version, updated_at)
        companies_rows = conn.execute(
            """
            SELECT
                company_id, legal_name, isin, nse_symbol, bse_scrip_code,
                sector, fy_end_month, default_reporting_basis, created_at
            FROM companies
            ORDER BY rowid ASC
            """
        ).fetchall()
        conn.execute(
            """
            CREATE TABLE companies__v5 (
                company_id              TEXT PRIMARY KEY,
                legal_name              TEXT NOT NULL,
                isin                    TEXT NOT NULL UNIQUE,
                nse_symbol              TEXT UNIQUE,
                bse_scrip_code          TEXT UNIQUE,
                sector                  TEXT NOT NULL,
                fy_end_month            INTEGER NOT NULL DEFAULT 3 CHECK (fy_end_month BETWEEN 1 AND 12),
                default_reporting_basis TEXT NOT NULL DEFAULT 'CONSOLIDATED'
                                        CHECK (default_reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
                row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
                created_at              TEXT NOT NULL,
                updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            ) STRICT;
            """
        )
        for row in companies_rows:
            conn.execute(
                """
                INSERT INTO companies__v5 (
                    company_id, legal_name, isin, nse_symbol, bse_scrip_code,
                    sector, fy_end_month, default_reporting_basis,
                    row_version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    row["company_id"],
                    row["legal_name"],
                    row["isin"],
                    row["nse_symbol"],
                    row["bse_scrip_code"],
                    row["sector"],
                    row["fy_end_month"],
                    row["default_reporting_basis"],
                    row["created_at"],
                    row["created_at"],
                ),
            )
        conn.execute("DROP TABLE companies;")
        conn.execute("ALTER TABLE companies__v5 RENAME TO companies;")

        # 6b. Rebuild source_documents (+ lifecycle_status, superseded_by_document_id, row_version, updated_at)
        doc_rows = conn.execute(
            """
            SELECT
                document_id, company_id, source_organisation, source_url,
                original_filename, document_type, published_at, retrieved_at,
                financial_year, reporting_period, reporting_basis_scope,
                document_version, sha256_hash, storage_rel_path, page_count,
                ingestion_status, status_notes
            FROM source_documents
            ORDER BY rowid ASC
            """
        ).fetchall()
        conn.execute(
            """
            CREATE TABLE source_documents__v5 (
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
                lifecycle_status        TEXT NOT NULL DEFAULT 'ACTIVE'
                                        CHECK (lifecycle_status IN ('ACTIVE', 'ARCHIVED', 'SUPERSEDED')),
                superseded_by_document_id TEXT,
                status_notes            TEXT,
                row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
                updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                CHECK (
                    (
                        lifecycle_status = 'SUPERSEDED'
                        AND superseded_by_document_id IS NOT NULL
                        AND superseded_by_document_id != document_id
                    )
                    OR (
                        lifecycle_status != 'SUPERSEDED'
                        AND superseded_by_document_id IS NULL
                    )
                ),
                UNIQUE (document_id, company_id),
                FOREIGN KEY (superseded_by_document_id, company_id)
                    REFERENCES source_documents(document_id, company_id) ON DELETE RESTRICT
            ) STRICT;
            """
        )
        for row in doc_rows:
            conn.execute(
                """
                INSERT INTO source_documents__v5 (
                    document_id, company_id, source_organisation, source_url,
                    original_filename, document_type, published_at, retrieved_at,
                    financial_year, reporting_period, reporting_basis_scope,
                    document_version, sha256_hash, storage_rel_path, page_count,
                    ingestion_status, lifecycle_status, superseded_by_document_id,
                    status_notes, row_version, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', NULL, ?, 1, ?)
                """,
                (
                    row["document_id"],
                    row["company_id"],
                    row["source_organisation"],
                    row["source_url"],
                    row["original_filename"],
                    row["document_type"],
                    row["published_at"],
                    row["retrieved_at"],
                    row["financial_year"],
                    row["reporting_period"],
                    row["reporting_basis_scope"],
                    row["document_version"],
                    row["sha256_hash"],
                    row["storage_rel_path"],
                    row["page_count"],
                    row["ingestion_status"],
                    row["status_notes"],
                    row["retrieved_at"],
                ),
            )
        conn.execute("DROP TABLE source_documents;")
        conn.execute("ALTER TABLE source_documents__v5 RENAME TO source_documents;")
        conn.execute(
            """
            CREATE INDEX idx_source_docs_company_period
                ON source_documents(company_id, reporting_period, document_type);
            """
        )
        conn.execute(
            """
            CREATE INDEX idx_source_docs_company_lifecycle
                ON source_documents(company_id, lifecycle_status);
            """
        )

        # 6c. Rebuild financial_facts (+ row_version, updated_at; keep accounting_standard strict non-default)
        fact_rows = conn.execute(
            """
            SELECT
                fact_id, company_id, document_id, evidence_span_id,
                metric_code, source_metric_label, accounting_standard, reporting_basis,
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
            CREATE TABLE financial_facts__v5 (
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
                row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
                created_at              TEXT NOT NULL,
                updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                UNIQUE (fact_id, company_id, reporting_basis),
                FOREIGN KEY (document_id, company_id)
                    REFERENCES source_documents(document_id, company_id) ON DELETE RESTRICT,
                FOREIGN KEY (evidence_span_id, document_id, company_id)
                    REFERENCES evidence_spans(span_id, document_id, company_id) ON DELETE RESTRICT
            ) STRICT;
            """
        )
        for row in fact_rows:
            conn.execute(
                """
                INSERT INTO financial_facts__v5 (
                    fact_id, company_id, document_id, evidence_span_id,
                    metric_code, source_metric_label, accounting_standard, reporting_basis,
                    financial_year, reporting_period, period_type, period_end,
                    raw_value_text, currency, raw_unit, scale_multiplier,
                    canonical_value_inr, display_value_crores,
                    extraction_method, validation_status, validation_notes,
                    row_version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    row["fact_id"],
                    row["company_id"],
                    row["document_id"],
                    row["evidence_span_id"],
                    row["metric_code"],
                    row["source_metric_label"],
                    row["accounting_standard"],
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
                    row["created_at"],
                ),
            )
        conn.execute("DROP TABLE financial_facts;")
        conn.execute("ALTER TABLE financial_facts__v5 RENAME TO financial_facts;")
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
        conn.execute(
            """
            CREATE UNIQUE INDEX idx_facts_id_company
                ON financial_facts(fact_id, company_id);
            """
        )

        # 6d. Rebuild calculated_metrics with formula lineage, revisions, comparison_period_key, lifecycle, and composite deferred FK
        calc_rows = conn.execute(
            """
            SELECT
                calc_id, company_id, reporting_basis, accounting_basis,
                calc_metric_code, formula_version, metric_definition_note,
                reporting_period, comparison_period, formula_expression,
                computation_status, output_value, output_unit, computed_at
            FROM calculated_metrics
            ORDER BY rowid ASC
            """
        ).fetchall()
        conn.execute(
            """
            CREATE TABLE calculated_metrics__v5 (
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
                formula_lineage_id      TEXT NOT NULL CHECK (length(trim(formula_lineage_id)) > 0),
                formula_version         TEXT NOT NULL,
                calc_revision           INTEGER NOT NULL DEFAULT 1 CHECK (calc_revision >= 1),
                metric_definition_note  TEXT NOT NULL,
                reporting_period        TEXT NOT NULL,
                comparison_period       TEXT,
                comparison_period_key   TEXT NOT NULL DEFAULT '' CHECK (comparison_period_key = COALESCE(comparison_period, '')),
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
                lifecycle_status        TEXT NOT NULL DEFAULT 'ACTIVE'
                                        CHECK (lifecycle_status IN ('ACTIVE', 'SUPERSEDED', 'RETIRED')),
                superseded_at           TEXT,
                superseded_by_calc_id   TEXT,
                retired_at              TEXT,
                retirement_reason       TEXT
                                        CHECK (retirement_reason IS NULL OR retirement_reason IN (
                                            'SOURCE_DOCUMENT_ARCHIVED',
                                            'SOURCE_DOCUMENT_SUPERSEDED',
                                            'FORMULA_LINEAGE_DEPRECATED',
                                            'SUPERSEDED_WITHOUT_REPLACEMENT',
                                            'MANUAL_ADMIN_RETIREMENT'
                                        )),
                CHECK (
                    (
                        lifecycle_status = 'ACTIVE'
                        AND superseded_at IS NULL
                        AND superseded_by_calc_id IS NULL
                        AND retired_at IS NULL
                        AND retirement_reason IS NULL
                    )
                    OR (
                        lifecycle_status = 'SUPERSEDED'
                        AND superseded_at IS NOT NULL
                        AND superseded_by_calc_id IS NOT NULL
                        AND superseded_by_calc_id != calc_id
                        AND retired_at IS NULL
                        AND retirement_reason IS NULL
                    )
                    OR (
                        lifecycle_status = 'RETIRED'
                        AND superseded_at IS NULL
                        AND superseded_by_calc_id IS NULL
                        AND retired_at IS NOT NULL
                        AND retirement_reason IS NOT NULL
                    )
                ),
                UNIQUE (calc_id, company_id, reporting_basis),
                UNIQUE (
                    calc_id,
                    company_id,
                    reporting_basis,
                    accounting_basis,
                    calc_metric_code,
                    formula_lineage_id,
                    reporting_period,
                    comparison_period_key
                ),
                FOREIGN KEY (
                    superseded_by_calc_id,
                    company_id,
                    reporting_basis,
                    accounting_basis,
                    calc_metric_code,
                    formula_lineage_id,
                    reporting_period,
                    comparison_period_key
                ) REFERENCES calculated_metrics__v5(
                    calc_id,
                    company_id,
                    reporting_basis,
                    accounting_basis,
                    calc_metric_code,
                    formula_lineage_id,
                    reporting_period,
                    comparison_period_key
                ) ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED
            ) STRICT;
            """
        )
        for row in calc_rows:
            calc_id = str(row["calc_id"])
            comp_period = row["comparison_period"]
            comp_key = "" if comp_period is None else str(comp_period)
            conn.execute(
                """
                INSERT INTO calculated_metrics__v5 (
                    calc_id, company_id, reporting_basis, accounting_basis,
                    calc_metric_code, formula_lineage_id, formula_version, calc_revision,
                    metric_definition_note, reporting_period, comparison_period, comparison_period_key,
                    formula_expression, computation_status, output_value, output_unit, computed_at,
                    lifecycle_status, superseded_at, superseded_by_calc_id, retired_at, retirement_reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', NULL, NULL, NULL, NULL)
                """,
                (
                    calc_id,
                    row["company_id"],
                    row["reporting_basis"],
                    row["accounting_basis"],
                    row["calc_metric_code"],
                    lineage_map[calc_id],
                    row["formula_version"],
                    row["metric_definition_note"],
                    row["reporting_period"],
                    comp_period,
                    comp_key,
                    row["formula_expression"],
                    row["computation_status"],
                    row["output_value"],
                    row["output_unit"],
                    row["computed_at"],
                ),
            )
        conn.execute("DROP TABLE calculated_metrics;")
        conn.execute("ALTER TABLE calculated_metrics__v5 RENAME TO calculated_metrics;")
        conn.execute(
            """
            CREATE UNIQUE INDEX idx_calc_metrics_active_lineage
                ON calculated_metrics(
                    company_id,
                    reporting_basis,
                    accounting_basis,
                    calc_metric_code,
                    formula_lineage_id,
                    reporting_period,
                    comparison_period_key
                )
                WHERE lifecycle_status = 'ACTIVE';
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX idx_calc_metrics_lineage_revision
                ON calculated_metrics(
                    company_id,
                    reporting_basis,
                    accounting_basis,
                    calc_metric_code,
                    formula_lineage_id,
                    reporting_period,
                    comparison_period_key,
                    calc_revision
                );
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX idx_calcs_id_company
                ON calculated_metrics(calc_id, company_id);
            """
        )
        conn.execute(
            """
            CREATE INDEX idx_calc_metrics_superseded_by
                ON calculated_metrics(superseded_by_calc_id)
                WHERE superseded_by_calc_id IS NOT NULL;
            """
        )

        # 6e. Create users table prior to rebuilding research_runs (FK dependency)
        conn.execute(
            """
            CREATE TABLE users (
                user_id                 TEXT PRIMARY KEY,
                username                TEXT NOT NULL UNIQUE CHECK (length(trim(username)) >= 3),
                display_name            TEXT NOT NULL,
                role                    TEXT NOT NULL CHECK (role IN ('ADMIN', 'ANALYST', 'VIEWER')),
                password_hash           TEXT NOT NULL,
                is_active               INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
                row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
                created_at              TEXT NOT NULL,
                updated_at              TEXT NOT NULL
            ) STRICT;
            """
        )

        # 6f. Rebuild research_runs with FA-4 honest-failure enums & initiated_by_user_id
        rr_rows = conn.execute(
            """
            SELECT
                run_id, company_id, reporting_basis, focus_period,
                query_text, execution_mode, prompt_version, selected_doc_ids_json,
                llm_provider, llm_model_id, run_status,
                input_tokens, output_tokens, latency_ms, error_summary, created_at
            FROM research_runs
            ORDER BY rowid ASC
            """
        ).fetchall()
        conn.execute(
            """
            CREATE TABLE research_runs__v5 (
                run_id                  TEXT PRIMARY KEY,
                company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
                reporting_basis         TEXT NOT NULL CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
                focus_period            TEXT NOT NULL,
                query_text              TEXT NOT NULL,
                execution_mode          TEXT NOT NULL
                                        CHECK (execution_mode IN (
                                            'LLM_SYNTHESIS',
                                            'DETERMINISTIC_ONLY'
                                        )),
                prompt_version          TEXT NOT NULL,
                selected_doc_ids_json   TEXT NOT NULL CHECK (json_valid(selected_doc_ids_json)),
                llm_provider            TEXT NOT NULL,
                llm_model_id            TEXT NOT NULL,
                run_status              TEXT NOT NULL
                                        CHECK (run_status IN (
                                            'COMPLETED_CHECKS_PASSED',
                                            'COMPLETED_WITH_DOWNGRADES',
                                            'COMPLETED_DETERMINISTIC_ONLY',
                                            'FAILED'
                                        )),
                input_tokens            INTEGER,
                output_tokens           INTEGER,
                latency_ms              INTEGER,
                error_summary           TEXT,
                initiated_by_user_id    TEXT REFERENCES users(user_id) ON DELETE SET NULL,
                created_at              TEXT NOT NULL,
                UNIQUE (run_id, company_id)
            ) STRICT;
            """
        )
        for row in rr_rows:
            conn.execute(
                """
                INSERT INTO research_runs__v5 (
                    run_id, company_id, reporting_basis, focus_period,
                    query_text, execution_mode, prompt_version, selected_doc_ids_json,
                    llm_provider, llm_model_id, run_status,
                    input_tokens, output_tokens, latency_ms, error_summary,
                    initiated_by_user_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
                """,
                (
                    row["run_id"],
                    row["company_id"],
                    row["reporting_basis"],
                    row["focus_period"],
                    row["query_text"],
                    row["execution_mode"],
                    row["prompt_version"],
                    row["selected_doc_ids_json"],
                    row["llm_provider"],
                    row["llm_model_id"],
                    row["run_status"],
                    row["input_tokens"],
                    row["output_tokens"],
                    row["latency_ms"],
                    row["error_summary"],
                    row["created_at"],
                ),
            )
        conn.execute("DROP TABLE research_runs;")
        conn.execute("ALTER TABLE research_runs__v5 RENAME TO research_runs;")
        conn.execute(
            "CREATE INDEX idx_research_runs_company_created ON research_runs(company_id, created_at DESC);"
        )

        # 6g. Create remaining new v5 application tables
        conn.execute(
            """
            CREATE TABLE sessions (
                session_id              TEXT PRIMARY KEY,
                user_id                 TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                token_sha256            TEXT NOT NULL UNIQUE CHECK (length(token_sha256) = 64),
                csrf_token_sha256       TEXT NOT NULL CHECK (length(csrf_token_sha256) = 64),
                created_at              TEXT NOT NULL,
                expires_at              TEXT NOT NULL,
                last_seen_at            TEXT NOT NULL,
                revoked_at              TEXT,
                user_agent              TEXT,
                client_ip               TEXT
            ) STRICT;
            """
        )
        conn.execute(
            "CREATE INDEX idx_sessions_user_active ON sessions(user_id, revoked_at, expires_at);"
        )

        conn.execute(
            """
            CREATE TABLE processing_jobs (
                job_id                  TEXT PRIMARY KEY,
                job_type                TEXT NOT NULL
                                        CHECK (job_type IN (
                                            'PDF_INGESTION',
                                            'FINANCIAL_RECALCULATION',
                                            'RESEARCH_SYNTHESIS',
                                            'DOCUMENT_ARCHIVE_CASCADE',
                                            'DATABASE_BACKUP'
                                        )),
                company_id              TEXT REFERENCES companies(company_id) ON DELETE RESTRICT,
                document_id             TEXT REFERENCES source_documents(document_id) ON DELETE RESTRICT,
                initiated_by_user_id    TEXT REFERENCES users(user_id) ON DELETE SET NULL,
                status                  TEXT NOT NULL
                                        CHECK (status IN (
                                            'QUEUED',
                                            'RUNNING',
                                            'SUCCEEDED',
                                            'FAILED',
                                            'CANCELLED',
                                            'INTERRUPTED_BY_RESTART'
                                        )),
                progress_pct            INTEGER NOT NULL DEFAULT 0 CHECK (progress_pct BETWEEN 0 AND 100),
                payload_json            TEXT NOT NULL CHECK (json_valid(payload_json)),
                result_summary_json     TEXT CHECK (result_summary_json IS NULL OR json_valid(result_summary_json)),
                error_summary           TEXT,
                row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
                created_at              TEXT NOT NULL,
                started_at              TEXT,
                finished_at             TEXT,
                updated_at              TEXT NOT NULL,
                FOREIGN KEY (document_id, company_id)
                    REFERENCES source_documents(document_id, company_id) ON DELETE RESTRICT
            ) STRICT;
            """
        )
        conn.execute(
            "CREATE INDEX idx_processing_jobs_status_created ON processing_jobs(status, created_at DESC);"
        )

        conn.execute(
            """
            CREATE TABLE app_settings (
                setting_key             TEXT PRIMARY KEY CHECK (length(trim(setting_key)) > 0),
                value_json              TEXT NOT NULL CHECK (json_valid(value_json)),
                description             TEXT,
                updated_by_user_id      TEXT REFERENCES users(user_id) ON DELETE SET NULL,
                row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
                updated_at              TEXT NOT NULL
            ) STRICT;
            """
        )
        conn.execute(
            """
            INSERT INTO app_settings (
                setting_key, value_json, description, updated_by_user_id, row_version, updated_at
            ) VALUES (
                'system.change_events_watermark',
                '{"min_available_event_id": 0, "pruned_through_event_id": 0, "total_pruned": 0, "last_pruned_at": null}',
                'System-managed watermark for change_events retention pruning and SSE resync detection.',
                NULL,
                1,
                '1970-01-01T00:00:00Z'
            );
            """
        )

        conn.execute(
            """
            CREATE TABLE change_events (
                event_id                INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type              TEXT NOT NULL CHECK (length(trim(event_type)) > 0),
                entity_type             TEXT NOT NULL
                                        CHECK (entity_type IN (
                                            'COMPANY',
                                            'SOURCE_DOCUMENT',
                                            'FINANCIAL_FACT',
                                            'CALCULATED_METRIC',
                                            'RESEARCH_RUN',
                                            'PROCESSING_JOB',
                                            'APP_SETTING',
                                            'SYSTEM'
                                        )),
                entity_id               TEXT NOT NULL,
                company_id              TEXT REFERENCES companies(company_id) ON DELETE RESTRICT,
                actor_user_id           TEXT REFERENCES users(user_id) ON DELETE SET NULL,
                payload_json            TEXT NOT NULL
                                        CHECK (json_valid(payload_json) AND length(CAST(payload_json AS BLOB)) <= 4096),
                created_at              TEXT NOT NULL
            ) STRICT;
            """
        )
        conn.execute(
            "CREATE INDEX idx_change_events_company_event ON change_events(company_id, event_id);"
        )
        conn.execute(
            "CREATE INDEX idx_change_events_created ON change_events(created_at);"
        )

        # 6h. Install Triggers T1-T11 via individual conn.execute() calls (never executescript inside BEGIN IMMEDIATE)
        trigger_ddls = (
            """
            CREATE TRIGGER trg_calc_metrics_terminal_no_update
            BEFORE UPDATE ON calculated_metrics
            WHEN OLD.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
            BEGIN
                SELECT RAISE(ABORT, 'Terminal calculated_metrics rows (SUPERSEDED or RETIRED) are immutable');
            END;
            """,
            """
            CREATE TRIGGER trg_calc_metrics_terminal_no_delete
            BEFORE DELETE ON calculated_metrics
            WHEN OLD.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
            BEGIN
                SELECT RAISE(ABORT, 'Terminal calculated_metrics rows (SUPERSEDED or RETIRED) cannot be deleted');
            END;
            """,
            """
            CREATE TRIGGER trg_calc_metrics_no_mutation_on_terminal_transition
            BEFORE UPDATE ON calculated_metrics
            WHEN OLD.lifecycle_status = 'ACTIVE'
              AND NEW.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
              AND (
                  NEW.calc_id != OLD.calc_id
                  OR NEW.company_id != OLD.company_id
                  OR NEW.reporting_basis != OLD.reporting_basis
                  OR NEW.accounting_basis != OLD.accounting_basis
                  OR NEW.calc_metric_code != OLD.calc_metric_code
                  OR NEW.formula_lineage_id != OLD.formula_lineage_id
                  OR NEW.formula_version != OLD.formula_version
                  OR NEW.calc_revision != OLD.calc_revision
                  OR NEW.metric_definition_note != OLD.metric_definition_note
                  OR NEW.reporting_period != OLD.reporting_period
                  OR NEW.comparison_period IS NOT OLD.comparison_period
                  OR NEW.comparison_period_key != OLD.comparison_period_key
                  OR NEW.formula_expression != OLD.formula_expression
                  OR NEW.computation_status != OLD.computation_status
                  OR NEW.output_value IS NOT OLD.output_value
                  OR NEW.output_unit != OLD.output_unit
                  OR NEW.computed_at != OLD.computed_at
              )
            BEGIN
                SELECT RAISE(ABORT, 'Cannot mutate calculation fields while transitioning to SUPERSEDED or RETIRED');
            END;
            """,
            """
            CREATE TRIGGER trg_calc_metrics_no_direct_terminal_insert
            BEFORE INSERT ON calculated_metrics
            WHEN NEW.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
            BEGIN
                SELECT RAISE(ABORT, 'New calculated_metrics rows must be inserted as ACTIVE');
            END;
            """,
            """
            CREATE TRIGGER trg_calc_metrics_supersession_replacement_valid
            AFTER INSERT ON calculated_metrics
            WHEN EXISTS (
                SELECT 1 FROM calculated_metrics AS old_row
                WHERE old_row.superseded_by_calc_id = NEW.calc_id
                  AND (NEW.lifecycle_status != 'ACTIVE' OR NEW.calc_revision <= old_row.calc_revision)
            )
            BEGIN
                SELECT RAISE(ABORT, 'Superseding calculated_metrics replacement must be ACTIVE with strictly higher calc_revision');
            END;
            """,
            """
            CREATE TRIGGER trg_calc_metrics_supersession_target_check
            AFTER UPDATE OF lifecycle_status, superseded_by_calc_id ON calculated_metrics
            WHEN NEW.lifecycle_status = 'SUPERSEDED'
              AND EXISTS (
                  SELECT 1 FROM calculated_metrics AS repl
                  WHERE repl.calc_id = NEW.superseded_by_calc_id
                    AND (repl.lifecycle_status != 'ACTIVE' OR repl.calc_revision <= NEW.calc_revision)
              )
            BEGIN
                SELECT RAISE(ABORT, 'Superseding calculated_metrics target must be ACTIVE with strictly higher calc_revision');
            END;
            """,
            """
            CREATE TRIGGER trg_calc_inputs_no_insert_on_terminal
            BEFORE INSERT ON calculated_metric_inputs
            WHEN EXISTS (
                SELECT 1 FROM calculated_metrics AS cm
                WHERE cm.calc_id = NEW.calc_id
                  AND cm.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
            )
            BEGIN
                SELECT RAISE(ABORT, 'Cannot insert inputs for a terminal (SUPERSEDED or RETIRED) calculated metric');
            END;
            """,
            """
            CREATE TRIGGER trg_calc_inputs_no_update_on_terminal
            BEFORE UPDATE ON calculated_metric_inputs
            WHEN EXISTS (
                SELECT 1 FROM calculated_metrics AS cm
                WHERE (cm.calc_id = OLD.calc_id OR cm.calc_id = NEW.calc_id)
                  AND cm.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
            )
            BEGIN
                SELECT RAISE(ABORT, 'Cannot update inputs for a terminal (SUPERSEDED or RETIRED) calculated metric');
            END;
            """,
            """
            CREATE TRIGGER trg_calc_inputs_no_delete_on_terminal
            BEFORE DELETE ON calculated_metric_inputs
            WHEN EXISTS (
                SELECT 1 FROM calculated_metrics AS cm
                WHERE cm.calc_id = OLD.calc_id
                  AND cm.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
            )
            BEGIN
                SELECT RAISE(ABORT, 'Cannot delete inputs for a terminal (SUPERSEDED or RETIRED) calculated metric');
            END;
            """,
            """
            CREATE TRIGGER trg_calc_metrics_no_replace_terminal
            BEFORE INSERT ON calculated_metrics
            WHEN EXISTS (
                SELECT 1 FROM calculated_metrics AS existing
                WHERE existing.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
                  AND (
                      existing.calc_id = NEW.calc_id
                      OR (
                          existing.company_id = NEW.company_id
                          AND existing.reporting_basis = NEW.reporting_basis
                          AND existing.accounting_basis = NEW.accounting_basis
                          AND existing.calc_metric_code = NEW.calc_metric_code
                          AND existing.formula_lineage_id = NEW.formula_lineage_id
                          AND existing.reporting_period = NEW.reporting_period
                          AND existing.comparison_period_key = NEW.comparison_period_key
                          AND existing.calc_revision = NEW.calc_revision
                      )
                  )
            )
            BEGIN
                SELECT RAISE(ABORT, 'Prohibited: cannot INSERT OR REPLACE an existing SUPERSEDED or RETIRED calculated_metrics row');
            END;
            """,
            """
            CREATE TRIGGER trg_calc_metrics_no_update_or_replace_terminal
            BEFORE UPDATE ON calculated_metrics
            WHEN EXISTS (
                SELECT 1 FROM calculated_metrics AS existing
                WHERE existing.rowid != OLD.rowid
                  AND existing.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
                  AND (
                      existing.calc_id = NEW.calc_id
                      OR (
                          existing.company_id = NEW.company_id
                          AND existing.reporting_basis = NEW.reporting_basis
                          AND existing.accounting_basis = NEW.accounting_basis
                          AND existing.calc_metric_code = NEW.calc_metric_code
                          AND existing.formula_lineage_id = NEW.formula_lineage_id
                          AND existing.reporting_period = NEW.reporting_period
                          AND existing.comparison_period_key = NEW.comparison_period_key
                          AND existing.calc_revision = NEW.calc_revision
                      )
                  )
            )
            BEGIN
                SELECT RAISE(ABORT, 'Prohibited: cannot UPDATE OR REPLACE into an existing SUPERSEDED or RETIRED calculated_metrics row');
            END;
            """,
        )
        for ddl_stmt in trigger_ddls:
            conn.execute(ddl_stmt)
        post_counts = {
            tbl: int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
            for tbl in preserved_tables
        }
        if post_counts != pre_counts:
            raise SchemaMigrationError(
                f"v4 -> v5 migration aborted due to row count mismatch: pre={pre_counts}, post={post_counts}"
            )

        schema_issues = _validate_complete_v5_schema(conn)
        if schema_issues:
            raise SchemaMigrationError(
                f"Schema v5 completeness check failed inside migration: {schema_issues}"
            )

        fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_violations:
            details = [tuple(v) for v in fk_violations]
            raise SchemaMigrationError(
                f"v4 -> v5 migration aborted due to provenance FK violations: {details}"
            )

        # Verify FTS5 external-content index integrity after table rebuilds
        conn.execute("INSERT INTO evidence_spans_fts(evidence_spans_fts) VALUES('integrity-check');")

        conn.execute(f"PRAGMA user_version = {BL05_V5_SCHEMA_VERSION};")
        conn.execute("COMMIT;")
        return backup_path
    except BaseException as exc:
        migration_exc = exc
        try:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
        except Exception as rb_exc:
            exc.add_note(f"Cleanup warning: rollback failed: {rb_exc!r}")

        # All-or-nothing chained rollback: if earlier chained stage committed DDL before a later failure,
        # restore from the verified pre-upgrade backup (preserving the backup file intact).
        try:
            if chained_mutated or get_schema_version(conn) != original_version:
                if backup_path is not None:
                    if isinstance(conn, sqlite3.Connection):
                        restore_sqlite_backup_into_connection(
                            backup_path,
                            conn,
                            expected_user_version=original_version,
                        )
                    elif db_file is not None:
                        restore_sqlite_backup(backup_path, db_file)
                    if original_journal_mode == "wal":
                        conn.execute("PRAGMA journal_mode = WAL;")
                elif mem_backup_conn is not None and isinstance(conn, sqlite3.Connection):
                    mem_backup_conn.backup(conn)
                    conn.commit()
        except Exception as restore_exc:
            exc.add_note(
                f"Cleanup warning: failed restoring pre-upgrade state from backup: {restore_exc!r}"
            )
        raise
    finally:
        if mem_backup_conn is not None:
            try:
                mem_backup_conn.close()
            except Exception as close_exc:
                if migration_exc is not None:
                    migration_exc.add_note(
                        f"Cleanup warning: failed closing in-memory snapshot: {close_exc!r}"
                    )
        _restore_foreign_keys(conn, original_fk, migration_exc)
        _restore_recursive_triggers(conn, original_rt, migration_exc)
