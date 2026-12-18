# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Minimal repository helpers for BL-02.1 persistence and SQL-filtered FTS5 retrieval."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from app.core.section_classification import (
    BundledSectionRole,
    validate_section_classification,
)
from app.core.units import RawMonetaryUnit, normalise_monetary_value
from app.core.formula_registry import resolve_formula_lineage_id


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table_name});").fetchall()}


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
    updated_at: str | None = None,
) -> None:
    if "row_version" in _table_columns(conn, "companies"):
        eff_updated_at = updated_at if updated_at is not None else created_at
        conn.execute(
            """
            INSERT INTO companies (
                company_id, legal_name, isin, nse_symbol, bse_scrip_code,
                sector, fy_end_month, default_reporting_basis, row_version,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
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
                eff_updated_at,
            ),
        )
        return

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
    lifecycle_status: str = "ACTIVE",
    superseded_by_document_id: str | None = None,
    status_notes: str | None = None,
    updated_at: str | None = None,
) -> None:
    if "lifecycle_status" in _table_columns(conn, "source_documents"):
        eff_updated_at = updated_at if updated_at is not None else retrieved_at
        conn.execute(
            """
            INSERT INTO source_documents (
                document_id, company_id, source_organisation, source_url,
                original_filename, document_type, published_at, retrieved_at,
                financial_year, reporting_period, reporting_basis_scope,
                document_version, sha256_hash, storage_rel_path, page_count,
                ingestion_status, lifecycle_status, superseded_by_document_id,
                status_notes, row_version, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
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
                lifecycle_status,
                superseded_by_document_id,
                status_notes,
                eff_updated_at,
            ),
        )
        return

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
    updated_at: str | None = None,
) -> None:
    """Normalise monetary unit deterministically to INR while preserving raw text, unit, and accounting standard."""
    norm = normalise_monetary_value(
        raw_value_text=raw_value_text,
        raw_unit=raw_unit,
        currency=currency,
    )
    if "row_version" in _table_columns(conn, "financial_facts"):
        eff_updated_at = updated_at if updated_at is not None else created_at
        conn.execute(
            """
            INSERT INTO financial_facts (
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
                eff_updated_at,
            ),
        )
        return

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


class CalculatedMetricReferencedError(ValueError):
    """Raised when recalculation attempts to mutate/delete a calc_id referenced by claim_evidence_links."""


class CalculationSupersessionError(ValueError):
    """Raised when atomic calculation supersession or retirement violates identity/lifecycle invariants."""


_VALID_RETIREMENT_REASONS = frozenset(
    {
        "SOURCE_DOCUMENT_ARCHIVED",
        "SOURCE_DOCUMENT_SUPERSEDED",
        "FORMULA_LINEAGE_DEPRECATED",
        "SUPERSEDED_WITHOUT_REPLACEMENT",
        "MANUAL_ADMIN_RETIREMENT",
    }
)


def _canonical_comparison_period_key(comparison_period: str | None) -> str:
    return "" if comparison_period is None else str(comparison_period)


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
    formula_lineage_id: str | None = None,
    calc_revision: int = 1,
) -> None:
    """Persist a deterministic ACTIVE calculated metric and its leaf fact inputs cleanly.

    Idempotency targets the active lineage identity key in v5 databases or the v3/v4
    formula_version identity key on legacy v3/v4 databases. Preserves referenced
    `claim_evidence_links` rows rather than mutating/deleting referenced metrics.
    """
    cm_cols = _table_columns(conn, "calculated_metrics")
    has_v5_calc = {
        "formula_lineage_id",
        "calc_revision",
        "comparison_period_key",
        "lifecycle_status",
    }.issubset(cm_cols)

    eff_lineage_id: str | None = None
    if has_v5_calc:
        eff_lineage_id = (
            formula_lineage_id
            if formula_lineage_id is not None
            else resolve_formula_lineage_id(calc_metric_code, formula_version)
        )
    comp_key = _canonical_comparison_period_key(comparison_period)

    started_tx = False
    savepoint_name: str | None = None
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE;")
        started_tx = True
    else:
        savepoint_name = f"sp_bl04_upsert_{uuid.uuid4().hex[:12]}"
        conn.execute(f"SAVEPOINT {savepoint_name};")

    def _finish_tx() -> None:
        if started_tx:
            conn.execute("COMMIT;")
        else:
            conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")

    try:
        if has_v5_calc:
            existing = conn.execute(
                """
                SELECT
                    calc_id,
                    formula_version,
                    calc_revision,
                    metric_definition_note,
                    formula_expression,
                    computation_status,
                    output_value,
                    output_unit
                FROM calculated_metrics
                WHERE company_id = ?
                  AND reporting_basis = ?
                  AND accounting_basis = ?
                  AND calc_metric_code = ?
                  AND formula_lineage_id = ?
                  AND reporting_period = ?
                  AND comparison_period_key = ?
                  AND lifecycle_status = 'ACTIVE'
                """,
                (
                    company_id,
                    reporting_basis,
                    accounting_basis,
                    calc_metric_code,
                    eff_lineage_id,
                    reporting_period,
                    comp_key,
                ),
            ).fetchone()
        else:
            existing = conn.execute(
                """
                SELECT
                    calc_id,
                    formula_version,
                    metric_definition_note,
                    formula_expression,
                    computation_status,
                    output_value,
                    output_unit
                FROM calculated_metrics
                WHERE company_id = ?
                  AND reporting_basis = ?
                  AND accounting_basis = ?
                  AND calc_metric_code = ?
                  AND formula_version = ?
                  AND reporting_period = ?
                  AND COALESCE(comparison_period, '') = ?
                """,
                (
                    company_id,
                    reporting_basis,
                    accounting_basis,
                    calc_metric_code,
                    formula_version,
                    reporting_period,
                    comp_key,
                ),
            ).fetchone()

        if existing is not None:
            old_calc_id = str(existing["calc_id"])
            ref_count = int(
                conn.execute(
                    "SELECT COUNT(*) FROM claim_evidence_links WHERE calc_id = ?",
                    (old_calc_id,),
                ).fetchone()[0]
            )
            existing_inputs = [
                (str(r["input_role"]), str(r["fact_id"]))
                for r in conn.execute(
                    """
                    SELECT input_role, fact_id
                    FROM calculated_metric_inputs
                    WHERE calc_id = ?
                    ORDER BY input_role ASC, fact_id ASC
                    """,
                    (old_calc_id,),
                ).fetchall()
            ]
            incoming_inputs_sorted = sorted((str(role), str(fid)) for role, fid in inputs)
            same_semantics = (
                str(existing["formula_version"]) == formula_version
                and str(existing["metric_definition_note"]) == metric_definition_note
                and str(existing["formula_expression"]) == formula_expression
                and str(existing["computation_status"]) == computation_status
                and existing["output_value"] == output_value
                and str(existing["output_unit"]) == output_unit
                and existing_inputs == incoming_inputs_sorted
            )

            if ref_count > 0:
                if same_semantics:
                    conn.execute(
                        "UPDATE calculated_metrics SET computed_at = ? WHERE calc_id = ?",
                        (computed_at, old_calc_id),
                    )
                    _finish_tx()
                    return
                raise CalculatedMetricReferencedError(
                    f"Cannot mutate or delete calculated metric {old_calc_id!r} referenced by "
                    f"{ref_count} claim_evidence_links row(s); use supersede_calculated_metric_with_inputs."
                )

            if old_calc_id == calc_id:
                conn.execute(
                    """
                    UPDATE calculated_metrics
                    SET formula_version = ?,
                        metric_definition_note = ?,
                        formula_expression = ?,
                        computation_status = ?,
                        output_value = ?,
                        output_unit = ?,
                        computed_at = ?
                    WHERE calc_id = ?
                    """,
                    (
                        formula_version,
                        metric_definition_note,
                        formula_expression,
                        computation_status,
                        output_value,
                        output_unit,
                        computed_at,
                        old_calc_id,
                    ),
                )
                conn.execute(
                    "DELETE FROM calculated_metric_inputs WHERE calc_id = ?",
                    (old_calc_id,),
                )
                for input_role, fact_id in inputs:
                    conn.execute(
                        """
                        INSERT INTO calculated_metric_inputs (
                            calc_id, input_role, fact_id, company_id, reporting_basis
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        (old_calc_id, input_role, fact_id, company_id, reporting_basis),
                    )
                _finish_tx()
                return

            conn.execute(
                "DELETE FROM calculated_metric_inputs WHERE calc_id = ?",
                (old_calc_id,),
            )
            conn.execute(
                "DELETE FROM calculated_metrics WHERE calc_id = ?",
                (old_calc_id,),
            )

        if has_v5_calc:
            conn.execute(
                """
                INSERT INTO calculated_metrics (
                    calc_id, company_id, reporting_basis, accounting_basis,
                    calc_metric_code, formula_lineage_id, formula_version, calc_revision,
                    metric_definition_note, reporting_period, comparison_period, comparison_period_key,
                    formula_expression, computation_status, output_value, output_unit, computed_at,
                    lifecycle_status, superseded_at, superseded_by_calc_id, retired_at, retirement_reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', NULL, NULL, NULL, NULL)
                """,
                (
                    calc_id,
                    company_id,
                    reporting_basis,
                    accounting_basis,
                    calc_metric_code,
                    eff_lineage_id,
                    formula_version,
                    calc_revision,
                    metric_definition_note,
                    reporting_period,
                    comparison_period,
                    comp_key,
                    formula_expression,
                    computation_status,
                    output_value,
                    output_unit,
                    computed_at,
                ),
            )
        else:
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
        _finish_tx()
    except BaseException as exc:
        try:
            if started_tx:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
            elif savepoint_name is not None:
                conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint_name};")
                conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
        except Exception as cleanup_exc:
            exc.add_note(
                f"Cleanup warning: failed to roll back upsert_calculated_metric_with_inputs: {cleanup_exc!r}"
            )
        raise


def supersede_calculated_metric_with_inputs(
    conn: sqlite3.Connection,
    *,
    old_calc_id: str,
    new_calc_id: str,
    company_id: str,
    reporting_basis: str,
    accounting_basis: str,
    calc_metric_code: str,
    formula_lineage_id: str,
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
    superseded_at: str | None = None,
) -> int:
    """Atomically supersede an ACTIVE calculation with a strictly higher ACTIVE revision."""
    if old_calc_id == new_calc_id:
        raise CalculationSupersessionError(
            "new_calc_id must differ from old_calc_id during calculation supersession."
        )

    comp_key = _canonical_comparison_period_key(comparison_period)
    eff_superseded_at = superseded_at or computed_at

    started_tx = False
    savepoint_name: str | None = None
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE;")
        started_tx = True
    else:
        savepoint_name = f"sp_v5_sup_{uuid.uuid4().hex[:12]}"
        conn.execute(f"SAVEPOINT {savepoint_name};")

    try:
        old_row = conn.execute(
            """
            SELECT
                calc_id, company_id, reporting_basis, accounting_basis,
                calc_metric_code, formula_lineage_id, reporting_period,
                comparison_period_key, calc_revision, lifecycle_status
            FROM calculated_metrics
            WHERE calc_id = ?
            """,
            (old_calc_id,),
        ).fetchone()
        if old_row is None:
            raise CalculationSupersessionError(f"Calculation {old_calc_id!r} not found.")
        if str(old_row["lifecycle_status"]) != "ACTIVE":
            raise CalculationSupersessionError(
                f"Calculation {old_calc_id!r} is in terminal state {old_row['lifecycle_status']!r}; cannot supersede."
            )

        incoming_identity = (
            company_id,
            reporting_basis,
            accounting_basis,
            calc_metric_code,
            formula_lineage_id,
            reporting_period,
            comp_key,
        )
        old_identity = (
            str(old_row["company_id"]),
            str(old_row["reporting_basis"]),
            str(old_row["accounting_basis"]),
            str(old_row["calc_metric_code"]),
            str(old_row["formula_lineage_id"]),
            str(old_row["reporting_period"]),
            str(old_row["comparison_period_key"]),
        )
        if old_identity != incoming_identity:
            raise CalculationSupersessionError(
                f"Supersession identity mismatch between old_calc_id={old_calc_id!r} "
                f"{old_identity!r} and replacement {incoming_identity!r}."
            )

        new_revision = int(old_row["calc_revision"]) + 1

        # Step 1: Transition old calculation ACTIVE -> SUPERSEDED (composite FK is DEFERRABLE INITIALLY DEFERRED)
        cur = conn.execute(
            """
            UPDATE calculated_metrics
            SET lifecycle_status = 'SUPERSEDED',
                superseded_at = ?,
                superseded_by_calc_id = ?
            WHERE calc_id = ?
              AND lifecycle_status = 'ACTIVE'
            """,
            (eff_superseded_at, new_calc_id, old_calc_id),
        )
        if cur.rowcount != 1:
            raise CalculationSupersessionError(
                f"Failed marking calculation {old_calc_id!r} SUPERSEDED atomically."
            )

        # Step 2: Insert replacement revision as ACTIVE with its immutable input provenance
        conn.execute(
            """
            INSERT INTO calculated_metrics (
                calc_id, company_id, reporting_basis, accounting_basis,
                calc_metric_code, formula_lineage_id, formula_version, calc_revision,
                metric_definition_note, reporting_period, comparison_period, comparison_period_key,
                formula_expression, computation_status, output_value, output_unit, computed_at,
                lifecycle_status, superseded_at, superseded_by_calc_id, retired_at, retirement_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', NULL, NULL, NULL, NULL)
            """,
            (
                new_calc_id,
                company_id,
                reporting_basis,
                accounting_basis,
                calc_metric_code,
                formula_lineage_id,
                formula_version,
                new_revision,
                metric_definition_note,
                reporting_period,
                comparison_period,
                comp_key,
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
                (new_calc_id, input_role, fact_id, company_id, reporting_basis),
            )

        for tbl in ("calculated_metrics", "calculated_metric_inputs"):
            fk_violations = conn.execute(f"PRAGMA foreign_key_check({tbl});").fetchall()
            if fk_violations:
                raise sqlite3.IntegrityError(
                    f"Foreign-key violation in {tbl} during supersession: {[tuple(v) for v in fk_violations]}"
                )

        if started_tx:
            conn.execute("COMMIT;")
        else:
            conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
        return new_revision
    except BaseException as exc:
        try:
            if started_tx:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
            elif savepoint_name is not None:
                conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint_name};")
                conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
        except Exception as cleanup_exc:
            exc.add_note(
                f"Cleanup warning: failed rolling back supersede_calculated_metric_with_inputs: {cleanup_exc!r}"
            )
        raise


def retire_calculated_metric(
    conn: sqlite3.Connection,
    *,
    calc_id: str,
    company_id: str,
    retirement_reason: str,
    retired_at: str,
) -> None:
    """Atomically retire an ACTIVE calculated metric into terminal RETIRED state."""
    if retirement_reason not in _VALID_RETIREMENT_REASONS:
        raise ValueError(
            f"Invalid retirement_reason={retirement_reason!r}; expected one of {sorted(_VALID_RETIREMENT_REASONS)}"
        )

    started_tx = False
    savepoint_name: str | None = None
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE;")
        started_tx = True
    else:
        savepoint_name = f"sp_v5_ret_{uuid.uuid4().hex[:12]}"
        conn.execute(f"SAVEPOINT {savepoint_name};")

    try:
        row = conn.execute(
            "SELECT lifecycle_status FROM calculated_metrics WHERE calc_id = ? AND company_id = ?",
            (calc_id, company_id),
        ).fetchone()
        if row is None:
            raise CalculationSupersessionError(
                f"Calculation {calc_id!r} for company {company_id!r} not found."
            )
        if str(row["lifecycle_status"]) != "ACTIVE":
            raise CalculationSupersessionError(
                f"Cannot retire calculation {calc_id!r} from terminal state {row['lifecycle_status']!r}."
            )

        conn.execute(
            """
            UPDATE calculated_metrics
            SET lifecycle_status = 'RETIRED',
                retired_at = ?,
                retirement_reason = ?
            WHERE calc_id = ?
              AND company_id = ?
              AND lifecycle_status = 'ACTIVE'
            """,
            (retired_at, retirement_reason, calc_id, company_id),
        )
        if started_tx:
            conn.execute("COMMIT;")
        else:
            conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
    except BaseException as exc:
        try:
            if started_tx:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
            elif savepoint_name is not None:
                conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint_name};")
                conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
        except Exception as cleanup_exc:
            exc.add_note(
                f"Cleanup warning: failed rolling back retire_calculated_metric: {cleanup_exc!r}"
            )
        raise


def archive_source_document_and_retire_metrics(
    conn: sqlite3.Connection,
    *,
    document_id: str,
    company_id: str,
    target_lifecycle_status: str = "ARCHIVED",
    superseded_by_document_id: str | None = None,
    updated_at: str,
) -> list[str]:
    """Transition an ACTIVE document to ARCHIVED/SUPERSEDED and retire dependent ACTIVE metrics."""
    if target_lifecycle_status not in {"ARCHIVED", "SUPERSEDED"}:
        raise ValueError(
            f"target_lifecycle_status must be ARCHIVED or SUPERSEDED; got {target_lifecycle_status!r}"
        )
    if target_lifecycle_status == "SUPERSEDED" and (
        not superseded_by_document_id or superseded_by_document_id == document_id
    ):
        raise ValueError("SUPERSEDED document requires a distinct superseded_by_document_id.")
    if target_lifecycle_status == "ARCHIVED" and superseded_by_document_id is not None:
        raise ValueError("ARCHIVED document must not carry superseded_by_document_id.")

    retirement_reason = (
        "SOURCE_DOCUMENT_SUPERSEDED"
        if target_lifecycle_status == "SUPERSEDED"
        else "SOURCE_DOCUMENT_ARCHIVED"
    )

    started_tx = False
    savepoint_name: str | None = None
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE;")
        started_tx = True
    else:
        savepoint_name = f"sp_v5_docarch_{uuid.uuid4().hex[:12]}"
        conn.execute(f"SAVEPOINT {savepoint_name};")

    try:
        doc_row = conn.execute(
            "SELECT lifecycle_status FROM source_documents WHERE document_id = ? AND company_id = ?",
            (document_id, company_id),
        ).fetchone()
        if doc_row is None:
            raise ValueError(f"Document {document_id!r} for company {company_id!r} not found.")
        if str(doc_row["lifecycle_status"]) != "ACTIVE":
            raise ValueError(
                f"Document {document_id!r} is already {doc_row['lifecycle_status']!r}."
            )

        conn.execute(
            """
            UPDATE source_documents
            SET lifecycle_status = ?,
                superseded_by_document_id = ?,
                row_version = row_version + 1,
                updated_at = ?
            WHERE document_id = ?
              AND company_id = ?
              AND lifecycle_status = 'ACTIVE'
            """,
            (
                target_lifecycle_status,
                superseded_by_document_id,
                updated_at,
                document_id,
                company_id,
            ),
        )

        dependent_rows = conn.execute(
            """
            SELECT DISTINCT cm.calc_id
            FROM calculated_metrics AS cm
            JOIN calculated_metric_inputs AS cmi
              ON cmi.calc_id = cm.calc_id
             AND cmi.company_id = cm.company_id
            JOIN financial_facts AS ff
              ON ff.fact_id = cmi.fact_id
             AND ff.company_id = cmi.company_id
            WHERE cm.company_id = ?
              AND ff.document_id = ?
              AND cm.lifecycle_status = 'ACTIVE'
            ORDER BY cm.calc_id ASC
            """,
            (company_id, document_id),
        ).fetchall()
        retired_calc_ids = [str(r["calc_id"]) for r in dependent_rows]

        for cid in retired_calc_ids:
            conn.execute(
                """
                UPDATE calculated_metrics
                SET lifecycle_status = 'RETIRED',
                    retired_at = ?,
                    retirement_reason = ?
                WHERE calc_id = ?
                  AND company_id = ?
                  AND lifecycle_status = 'ACTIVE'
                """,
                (updated_at, retirement_reason, cid, company_id),
            )

        if started_tx:
            conn.execute("COMMIT;")
        else:
            conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
        return retired_calc_ids
    except BaseException as exc:
        try:
            if started_tx:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
            elif savepoint_name is not None:
                conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint_name};")
                conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
        except Exception as cleanup_exc:
            exc.add_note(
                f"Cleanup warning: failed rolling back archive_source_document_and_retire_metrics: {cleanup_exc!r}"
            )
        raise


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


MAX_RESEARCH_RUNS_LIST_LIMIT = 200

_VALID_REPORTING_BASES = frozenset({"CONSOLIDATED", "STANDALONE"})
_VALID_EXECUTION_MODES = frozenset({"LLM_SYNTHESIS", "DETERMINISTIC_ONLY"})
_VALID_RUN_STATUSES = frozenset(
    {
        "COMPLETED_CHECKS_PASSED",
        "COMPLETED_WITH_DOWNGRADES",
        "COMPLETED_DETERMINISTIC_ONLY",
        "FAILED",
    }
)
_VALID_BRIEF_SECTIONS = frozenset(
    {
        "FINANCIAL_SNAPSHOT",
        "NARRATIVE_VS_NUMBERS",
        "DEFINITION_AND_SCOPE_NOTES",
        "UNRESOLVED_UNCERTAINTIES",
    }
)
_VALID_EPISTEMIC_CLASSES = frozenset(
    {
        "VERIFIED_FACT",
        "CALCULATED_METRIC",
        "MODEL_INTERPRETATION",
        "UNRESOLVED_UNCERTAINTY",
    }
)
_VALID_FACT_ATTRIBUTION_KINDS = frozenset(
    {
        "STATUTORY_FINANCIAL_FACT",
        "SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT",
    }
)
_VALID_NARRATIVE_VERDICTS = frozenset(
    {
        "SUPPORTED",
        "PARTIALLY_SUPPORTED",
        "CONTRADICTED",
        "INSUFFICIENT_EVIDENCE",
    }
)
_VALID_VERDICT_PROVENANCES = frozenset(
    {
        "MODEL_ASSESSED",
        "DETERMINISTIC_SYSTEM",
        "HUMAN_REVIEWED",
    }
)
_VALID_DETERMINISTIC_CHECK_STATUSES = frozenset(
    {
        "DETERMINISTIC_CHECKS_PASSED",
        "DETERMINISTIC_CHECKS_FAILED",
        "REJECTED_POLICY_VIOLATION",
    }
)
_VALID_SEMANTIC_REVIEW_STATUSES = frozenset({"NOT_REVIEWED", "SEMANTICALLY_REVIEWED"})
_VALID_EVIDENCE_GAP_TYPES = frozenset(
    {
        "NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS",
        "EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE",
        "DOCUMENT_QUARANTINED_SCANNED",
        "METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS",
        "ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS",
    }
)
_VALID_SUPPORT_ROLES = frozenset(
    {
        "MANAGEMENT_NARRATIVE",
        "REPORTED_FACT",
        "SUPPORTING_CALCULATION",
        "FOOTNOTE_CONTEXT",
    }
)
_VALID_BASIS_MATCH_STATUSES = frozenset({"MATCHES_RUN_BASIS", "CROSS_SCOPE_CONTEXT_ONLY"})


def _validate_enum(
    value: Any,
    *,
    field_name: str,
    allowed: frozenset[str],
    allow_none: bool = False,
) -> str | None:
    if value is None:
        if allow_none:
            return None
        raise ValueError(f"{field_name} must not be None; expected one of {sorted(allowed)}")
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"Invalid {field_name}={value!r}; expected one of {sorted(allowed)}")
    return value


def _validate_json_list(
    raw_json: Any,
    raw_list: Any,
    *,
    json_field: str,
    list_field: str,
    allow_none: bool,
) -> str | None:
    if raw_json is not None:
        if not isinstance(raw_json, str):
            raise ValueError(f"{json_field} must be a JSON string representing a list")
        try:
            decoded = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in {json_field}: {exc}") from exc
        if not isinstance(decoded, list):
            raise ValueError(f"{json_field} must decode to a JSON array")
        return raw_json

    if raw_list is None:
        return None if allow_none else "[]"
    if isinstance(raw_list, (str, bytes, dict)) or not isinstance(raw_list, (list, tuple)):
        raise ValueError(f"{list_field} must be a list or tuple")
    return json.dumps(list(raw_list))


def _prepare_research_run_payload(
    run: dict[str, Any],
    claims: list[dict[str, Any]],
) -> tuple[tuple[Any, ...], list[tuple[tuple[Any, ...], list[tuple[Any, ...]]]]]:
    """Validate enum, pairing, JSON, and explicit basis_match_status contracts before SQL writes."""
    company_id = str(run["company_id"])
    run_id = str(run["run_id"])
    reporting_basis = _validate_enum(
        run.get("reporting_basis"),
        field_name="reporting_basis",
        allowed=_VALID_REPORTING_BASES,
    )
    execution_mode = _validate_enum(
        run.get("execution_mode"),
        field_name="execution_mode",
        allowed=_VALID_EXECUTION_MODES,
    )
    run_status = _validate_enum(
        run.get("run_status"),
        field_name="run_status",
        allowed=_VALID_RUN_STATUSES,
    )
    if "selected_doc_ids_json" in run:
        if run["selected_doc_ids_json"] is None:
            raise ValueError("selected_doc_ids_json must not be None")
        selected_doc_ids_json = _validate_json_list(
            run["selected_doc_ids_json"],
            None,
            json_field="selected_doc_ids_json",
            list_field="selected_doc_ids",
            allow_none=False,
        )
    else:
        selected_doc_ids_json = _validate_json_list(
            None,
            run.get("selected_doc_ids"),
            json_field="selected_doc_ids_json",
            list_field="selected_doc_ids",
            allow_none=False,
        )

    run_params = (
        run_id,
        company_id,
        reporting_basis,
        str(run["focus_period"]),
        str(run["query_text"]),
        execution_mode,
        str(run["prompt_version"]),
        selected_doc_ids_json,
        str(run["llm_provider"]),
        str(run["llm_model_id"]),
        run_status,
        run.get("input_tokens"),
        run.get("output_tokens"),
        run.get("latency_ms"),
        run.get("error_summary"),
        run.get("initiated_by_user_id"),
        str(run["created_at"]),
    )

    prepared_claims: list[tuple[tuple[Any, ...], list[tuple[Any, ...]]]] = []
    for claim in claims:
        claim_id = str(claim["claim_id"])
        claim_company = str(claim.get("company_id", company_id))
        brief_section = _validate_enum(
            claim.get("brief_section"),
            field_name="brief_section",
            allowed=_VALID_BRIEF_SECTIONS,
        )
        epistemic_class = _validate_enum(
            claim.get("epistemic_class"),
            field_name="epistemic_class",
            allowed=_VALID_EPISTEMIC_CLASSES,
        )
        fact_attribution_kind = _validate_enum(
            claim.get("fact_attribution_kind"),
            field_name="fact_attribution_kind",
            allowed=_VALID_FACT_ATTRIBUTION_KINDS,
            allow_none=True,
        )
        if epistemic_class == "VERIFIED_FACT" and fact_attribution_kind is None:
            raise ValueError("VERIFIED_FACT claims require a non-None fact_attribution_kind")
        if epistemic_class != "VERIFIED_FACT" and fact_attribution_kind is not None:
            raise ValueError(
                f"{epistemic_class} claims must have fact_attribution_kind=None"
            )

        narrative_verdict = _validate_enum(
            claim.get("narrative_verdict"),
            field_name="narrative_verdict",
            allowed=_VALID_NARRATIVE_VERDICTS,
            allow_none=True,
        )
        verdict_provenance = _validate_enum(
            claim.get("verdict_provenance"),
            field_name="verdict_provenance",
            allowed=_VALID_VERDICT_PROVENANCES,
            allow_none=True,
        )
        if (narrative_verdict is None) != (verdict_provenance is None):
            raise ValueError(
                "narrative_verdict and verdict_provenance must both be None or both non-None"
            )

        deterministic_check_status = _validate_enum(
            claim.get("deterministic_check_status"),
            field_name="deterministic_check_status",
            allowed=_VALID_DETERMINISTIC_CHECK_STATUSES,
        )
        raw_sem_status = (
            claim["semantic_review_status"]
            if "semantic_review_status" in claim
            else "NOT_REVIEWED"
        )
        semantic_review_status = _validate_enum(
            raw_sem_status,
            field_name="semantic_review_status",
            allowed=_VALID_SEMANTIC_REVIEW_STATUSES,
        )
        evidence_gap_type = _validate_enum(
            claim.get("evidence_gap_type"),
            field_name="evidence_gap_type",
            allowed=_VALID_EVIDENCE_GAP_TYPES,
            allow_none=True,
        )
        if "referenced_numbers_json" in claim:
            ref_nums_json = _validate_json_list(
                claim["referenced_numbers_json"],
                None,
                json_field="referenced_numbers_json",
                list_field="referenced_numbers",
                allow_none=True,
            )
        else:
            ref_nums_json = _validate_json_list(
                None,
                claim.get("referenced_numbers"),
                json_field="referenced_numbers_json",
                list_field="referenced_numbers",
                allow_none=True,
            )

        claim_params = (
            claim_id,
            run_id,
            claim_company,
            brief_section,
            int(claim["display_order"]),
            epistemic_class,
            fact_attribution_kind,
            narrative_verdict,
            verdict_provenance,
            str(claim["claim_text"]),
            deterministic_check_status,
            semantic_review_status,
            ref_nums_json,
            evidence_gap_type,
            claim.get("verification_notes"),
        )

        prepared_links: list[tuple[Any, ...]] = []
        for link in claim.get("evidence_links", []):
            support_role = _validate_enum(
                link.get("support_role"),
                field_name="support_role",
                allowed=_VALID_SUPPORT_ROLES,
            )
            if "basis_match_status" not in link:
                raise ValueError(
                    "basis_match_status is required explicitly on every claim evidence link"
                )
            basis_match_status = _validate_enum(
                link["basis_match_status"],
                field_name="basis_match_status",
                allowed=_VALID_BASIS_MATCH_STATUSES,
            )
            prepared_links.append(
                (
                    str(link["link_id"]),
                    claim_id,
                    str(link.get("company_id", claim_company)),
                    support_role,
                    basis_match_status,
                    link.get("span_id"),
                    link.get("fact_id"),
                    link.get("calc_id"),
                )
            )

        prepared_claims.append((claim_params, prepared_links))

    return run_params, prepared_claims


def insert_research_run_with_claims(
    conn: sqlite3.Connection,
    *,
    run: dict[str, Any],
    claims: list[dict[str, Any]],
) -> None:
    """Persist a research run, its classified claims, and single-anchor evidence links atomically."""
    run_params, prepared_claims = _prepare_research_run_payload(run, claims)

    started_tx = False
    savepoint_name: str | None = None
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE;")
        started_tx = True
    else:
        savepoint_name = f"sp_bl05_run_{uuid.uuid4().hex[:12]}"
        conn.execute(f"SAVEPOINT {savepoint_name};")

    try:
        conn.execute(
            """
            INSERT INTO research_runs (
                run_id, company_id, reporting_basis, focus_period,
                query_text, execution_mode, prompt_version, selected_doc_ids_json,
                llm_provider, llm_model_id, run_status,
                input_tokens, output_tokens, latency_ms, error_summary,
                initiated_by_user_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            run_params,
        )

        for claim_params, link_params_list in prepared_claims:
            conn.execute(
                """
                INSERT INTO generated_claims (
                    claim_id, run_id, company_id, brief_section, display_order,
                    epistemic_class, fact_attribution_kind, narrative_verdict,
                    verdict_provenance, claim_text, deterministic_check_status,
                    semantic_review_status, referenced_numbers_json,
                    evidence_gap_type, verification_notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                claim_params,
            )

            for link_params in link_params_list:
                conn.execute(
                    """
                    INSERT INTO claim_evidence_links (
                        link_id, claim_id, company_id, support_role,
                        basis_match_status, span_id, fact_id, calc_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    link_params,
                )

        for tbl in ("research_runs", "generated_claims", "claim_evidence_links"):
            fk_violations = conn.execute(f"PRAGMA foreign_key_check({tbl});").fetchall()
            if fk_violations:
                raise sqlite3.IntegrityError(
                    f"Foreign-key violation in {tbl} after persisting research run: "
                    f"{[tuple(v) for v in fk_violations]}"
                )

        if started_tx:
            conn.execute("COMMIT;")
        else:
            conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
    except BaseException as exc:
        try:
            if started_tx:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
            elif savepoint_name is not None:
                conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint_name};")
                conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
        except Exception as cleanup_exc:
            exc.add_note(
                f"Cleanup warning: failed to roll back research persistence: {cleanup_exc!r}"
            )
        raise


def get_research_run(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    company_id: str | None = None,
) -> dict[str, Any] | None:
    """Fetch a persisted research run with its ordered claims and evidence links."""
    where_params: list[Any] = [run_id]
    company_clause = ""
    gc_company_clause = ""
    if company_id is not None:
        company_clause = "AND company_id = ?"
        gc_company_clause = "AND gc.company_id = ?"
        where_params.append(company_id)

    run_row = conn.execute(
        f"""
        SELECT
            run_id, company_id, reporting_basis, focus_period,
            query_text, execution_mode, prompt_version, selected_doc_ids_json,
            llm_provider, llm_model_id, run_status,
            input_tokens, output_tokens, latency_ms, error_summary,
            initiated_by_user_id, created_at
        FROM research_runs
        WHERE run_id = ?
          {company_clause}
        """,
        where_params,
    ).fetchone()
    if run_row is None:
        return None

    run_dict = dict(run_row)
    run_dict["selected_doc_ids"] = json.loads(run_dict["selected_doc_ids_json"])

    claim_rows = conn.execute(
        f"""
        SELECT
            claim_id, run_id, company_id, brief_section, display_order,
            epistemic_class, fact_attribution_kind, narrative_verdict,
            verdict_provenance, claim_text, deterministic_check_status,
            semantic_review_status, referenced_numbers_json,
            evidence_gap_type, verification_notes
        FROM generated_claims
        WHERE run_id = ?
          {company_clause}
        ORDER BY
            CASE brief_section
                WHEN 'FINANCIAL_SNAPSHOT' THEN 0
                WHEN 'NARRATIVE_VS_NUMBERS' THEN 1
                WHEN 'DEFINITION_AND_SCOPE_NOTES' THEN 2
                WHEN 'UNRESOLVED_UNCERTAINTIES' THEN 3
                ELSE 4
            END ASC,
            display_order ASC,
            claim_id ASC
        """,
        where_params,
    ).fetchall()

    link_rows = conn.execute(
        f"""
        SELECT
            cel.link_id, cel.claim_id, cel.company_id, cel.support_role,
            cel.basis_match_status, cel.span_id, cel.fact_id, cel.calc_id
        FROM claim_evidence_links AS cel
        JOIN generated_claims AS gc ON gc.claim_id = cel.claim_id
        WHERE gc.run_id = ?
          {gc_company_clause}
        ORDER BY cel.claim_id ASC, cel.link_id ASC
        """,
        where_params,
    ).fetchall()

    links_by_claim: dict[str, list[dict[str, Any]]] = {}
    for lrow in link_rows:
        ld = dict(lrow)
        links_by_claim.setdefault(ld["claim_id"], []).append(ld)

    claims: list[dict[str, Any]] = []
    for crow in claim_rows:
        cd = dict(crow)
        cd["referenced_numbers"] = (
            json.loads(cd["referenced_numbers_json"])
            if cd["referenced_numbers_json"] is not None
            else []
        )
        cd["evidence_links"] = links_by_claim.get(cd["claim_id"], [])
        claims.append(cd)

    run_dict["claims"] = claims
    return run_dict


def list_research_runs(
    conn: sqlite3.Connection,
    *,
    company_id: str,
    reporting_basis: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """List persisted research runs filtered in SQL prior to LIMIT/OFFSET."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > MAX_RESEARCH_RUNS_LIST_LIMIT:
        raise ValueError(
            f"limit must be an integer between 1 and {MAX_RESEARCH_RUNS_LIST_LIMIT}; got {limit!r}"
        )
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError(f"offset must be a non-negative integer; got {offset!r}")

    params: list[Any] = [company_id]
    basis_clause = ""
    if reporting_basis is not None:
        validated_basis = _validate_enum(
            reporting_basis,
            field_name="reporting_basis",
            allowed=_VALID_REPORTING_BASES,
        )
        basis_clause = "AND reporting_basis = ?"
        params.append(validated_basis)
    params.extend([limit, offset])

    rows = conn.execute(
        f"""
        SELECT
            run_id, company_id, reporting_basis, focus_period,
            query_text, execution_mode, prompt_version, selected_doc_ids_json,
            llm_provider, llm_model_id, run_status,
            input_tokens, output_tokens, latency_ms, error_summary,
            initiated_by_user_id, created_at
        FROM research_runs
        WHERE company_id = ?
          {basis_clause}
        ORDER BY created_at DESC, run_id ASC
        LIMIT ? OFFSET ?
        """,
        params,
    ).fetchall()

    results: list[dict[str, Any]] = []
    for row in rows:
        d = dict(row)
        d["selected_doc_ids"] = json.loads(d["selected_doc_ids_json"])
        results.append(d)
    return results


def get_evidence_span_with_document(
    conn: sqlite3.Connection,
    *,
    span_id: str,
    company_id: str | None = None,
) -> dict[str, Any] | None:
    """Fetch a single evidence span enriched with its parent source document metadata."""
    params: list[Any] = [span_id]
    company_clause = ""
    if company_id is not None:
        company_clause = "AND es.company_id = ?"
        params.append(company_id)

    row = conn.execute(
        f"""
        SELECT
            es.span_rowid, es.span_id, es.company_id, es.document_id,
            es.page_number, es.span_kind, es.section_role, es.section_heading,
            es.bbox_json, es.table_row_idx, es.table_col_idx,
            es.verbatim_quote, es.extraction_method, es.created_at,
            sd.source_organisation, sd.source_url, sd.original_filename,
            sd.document_type, sd.published_at, sd.retrieved_at,
            sd.financial_year, sd.reporting_period, sd.reporting_basis_scope,
            sd.document_version, sd.sha256_hash, sd.storage_rel_path,
            sd.page_count, sd.ingestion_status
        FROM evidence_spans AS es
        JOIN source_documents AS sd
          ON sd.document_id = es.document_id
         AND sd.company_id = es.company_id
        WHERE es.span_id = ?
          {company_clause}
        """,
        params,
    ).fetchone()
    return dict(row) if row is not None else None


def get_research_run_with_provenance(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    company_id: str | None = None,
) -> dict[str, Any] | None:
    """Hydrate a research run including historical SUPERSEDED/RETIRED calculations and ARCHIVED/SUPERSEDED documents."""
    base = get_research_run(conn, run_id=run_id, company_id=company_id)
    if base is None:
        return None

    for claim in base["claims"]:
        for link in claim["evidence_links"]:
            if link["calc_id"] is not None:
                calc_row = conn.execute(
                    """
                    SELECT
                        calc_id, calc_metric_code, formula_lineage_id, formula_version,
                        calc_revision, lifecycle_status, superseded_at, superseded_by_calc_id,
                        retired_at, retirement_reason, computation_status, output_value, output_unit
                    FROM calculated_metrics
                    WHERE calc_id = ? AND company_id = ?
                    """,
                    (link["calc_id"], link["company_id"]),
                ).fetchone()
                link["historical_anchor"] = (
                    {"anchor_type": "CALCULATED_METRIC", **dict(calc_row)}
                    if calc_row is not None
                    else None
                )
            elif link["fact_id"] is not None:
                fact_row = conn.execute(
                    """
                    SELECT
                        ff.fact_id, ff.metric_code, ff.reporting_period, ff.accounting_standard,
                        ff.reporting_basis, ff.display_value_crores, ff.document_id,
                        sd.lifecycle_status AS document_lifecycle_status,
                        sd.superseded_by_document_id, sd.original_filename
                    FROM financial_facts AS ff
                    JOIN source_documents AS sd
                      ON sd.document_id = ff.document_id
                     AND sd.company_id = ff.company_id
                    WHERE ff.fact_id = ? AND ff.company_id = ?
                    """,
                    (link["fact_id"], link["company_id"]),
                ).fetchone()
                link["historical_anchor"] = (
                    {"anchor_type": "FINANCIAL_FACT", **dict(fact_row)}
                    if fact_row is not None
                    else None
                )
            elif link["span_id"] is not None:
                span_row = conn.execute(
                    """
                    SELECT
                        es.span_id, es.document_id, es.page_number, es.section_role,
                        es.verbatim_quote, sd.lifecycle_status AS document_lifecycle_status,
                        sd.superseded_by_document_id, sd.original_filename
                    FROM evidence_spans AS es
                    JOIN source_documents AS sd
                      ON sd.document_id = es.document_id
                     AND sd.company_id = es.company_id
                    WHERE es.span_id = ? AND es.company_id = ?
                    """,
                    (link["span_id"], link["company_id"]),
                ).fetchone()
                link["historical_anchor"] = (
                    {"anchor_type": "EVIDENCE_SPAN", **dict(span_row)}
                    if span_row is not None
                    else None
                )
    return base


SYSTEM_WATERMARK_SETTING_KEY = "system.change_events_watermark"
MAX_CHANGE_EVENT_PAYLOAD_BYTES = 4096

_VALID_EVENT_ENTITY_TYPES = frozenset(
    {
        "COMPANY",
        "SOURCE_DOCUMENT",
        "FINANCIAL_FACT",
        "CALCULATED_METRIC",
        "RESEARCH_RUN",
        "PROCESSING_JOB",
        "APP_SETTING",
        "SYSTEM",
    }
)


def upsert_app_setting(
    conn: sqlite3.Connection,
    *,
    setting_key: str,
    value_obj: Any,
    updated_at: str,
    description: str | None = None,
    updated_by_user_id: str | None = None,
    _allow_system_key: bool = False,
) -> None:
    """Create or update an app_settings row with row_version increment and system.* guard."""
    cleaned_key = setting_key.strip()
    if not cleaned_key:
        raise ValueError("setting_key must not be empty.")
    if cleaned_key.startswith("system.") and not _allow_system_key:
        raise PermissionError(
            f"Setting key {cleaned_key!r} belongs to the protected system.* namespace."
        )

    value_json = json.dumps(value_obj, separators=(",", ":"), sort_keys=True)
    existing = conn.execute(
        "SELECT row_version FROM app_settings WHERE setting_key = ?",
        (cleaned_key,),
    ).fetchone()
    if existing is None:
        conn.execute(
            """
            INSERT INTO app_settings (
                setting_key, value_json, description, updated_by_user_id, row_version, updated_at
            ) VALUES (?, ?, ?, ?, 1, ?)
            """,
            (cleaned_key, value_json, description, updated_by_user_id, updated_at),
        )
    else:
        conn.execute(
            """
            UPDATE app_settings
            SET value_json = ?,
                description = COALESCE(?, description),
                updated_by_user_id = ?,
                row_version = row_version + 1,
                updated_at = ?
            WHERE setting_key = ?
            """,
            (value_json, description, updated_by_user_id, updated_at, cleaned_key),
        )


def append_change_event(
    conn: sqlite3.Connection,
    *,
    event_type: str,
    entity_type: str,
    entity_id: str,
    payload: dict[str, Any],
    created_at: str,
    company_id: str | None = None,
    actor_user_id: str | None = None,
) -> int:
    """Append a bounded <= 4096-byte JSON event to change_events and return its event_id."""
    if not event_type or not event_type.strip():
        raise ValueError("event_type must be a non-empty string.")
    if entity_type not in _VALID_EVENT_ENTITY_TYPES:
        raise ValueError(
            f"Invalid entity_type={entity_type!r}; expected one of {sorted(_VALID_EVENT_ENTITY_TYPES)}"
        )
    if not isinstance(payload, dict):
        raise ValueError("change_event payload must be a JSON object dict.")

    payload_json = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    payload_bytes = len(payload_json.encode("utf-8"))
    if payload_bytes > MAX_CHANGE_EVENT_PAYLOAD_BYTES:
        raise ValueError(
            f"change_events payload size {payload_bytes} bytes exceeds "
            f"MAX_CHANGE_EVENT_PAYLOAD_BYTES={MAX_CHANGE_EVENT_PAYLOAD_BYTES}."
        )

    cur = conn.execute(
        """
        INSERT INTO change_events (
            event_type, entity_type, entity_id, company_id, actor_user_id, payload_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (event_type, entity_type, entity_id, company_id, actor_user_id, payload_json, created_at),
    )
    return int(cur.lastrowid)


def _read_change_events_watermark(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute(
        "SELECT value_json FROM app_settings WHERE setting_key = ?",
        (SYSTEM_WATERMARK_SETTING_KEY,),
    ).fetchone()
    if row is None:
        return {
            "min_available_event_id": 0,
            "pruned_through_event_id": 0,
            "total_pruned": 0,
            "last_pruned_at": None,
        }
    return json.loads(str(row["value_json"]))


def prune_change_events(
    conn: sqlite3.Connection,
    *,
    retain_after_event_id: int,
    pruned_at: str | None = None,
) -> dict[str, Any]:
    """Atomically prune events <= retain_after_event_id and advance the watermark."""
    if isinstance(retain_after_event_id, bool) or not isinstance(retain_after_event_id, int) or retain_after_event_id < 0:
        raise ValueError(f"retain_after_event_id must be a non-negative int; got {retain_after_event_id!r}")

    stamp = pruned_at or datetime.now(timezone.utc).isoformat()
    started_tx = False
    savepoint_name: str | None = None
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE;")
        started_tx = True
    else:
        savepoint_name = f"sp_v5_prune_{uuid.uuid4().hex[:12]}"
        conn.execute(f"SAVEPOINT {savepoint_name};")

    try:
        current_wm = _read_change_events_watermark(conn)
        cur = conn.execute(
            "DELETE FROM change_events WHERE event_id <= ?",
            (retain_after_event_id,),
        )
        deleted_count = int(cur.rowcount or 0)
        new_pruned_through = max(int(current_wm.get("pruned_through_event_id", 0)), retain_after_event_id)
        min_avail_row = conn.execute("SELECT COALESCE(MIN(event_id), 0) FROM change_events").fetchone()
        min_avail = int(min_avail_row[0]) if min_avail_row and int(min_avail_row[0]) > 0 else new_pruned_through + 1

        new_wm = {
            "min_available_event_id": min_avail,
            "pruned_through_event_id": new_pruned_through,
            "total_pruned": int(current_wm.get("total_pruned", 0)) + deleted_count,
            "last_pruned_at": stamp,
        }
        upsert_app_setting(
            conn,
            setting_key=SYSTEM_WATERMARK_SETTING_KEY,
            value_obj=new_wm,
            updated_at=stamp,
            _allow_system_key=True,
        )

        if started_tx:
            conn.execute("COMMIT;")
        else:
            conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
        return {**new_wm, "deleted_count": deleted_count}
    except BaseException as exc:
        try:
            if started_tx:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
            elif savepoint_name is not None:
                conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint_name};")
                conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
        except Exception as cleanup_exc:
            exc.add_note(f"Cleanup warning: failed rolling back prune_change_events: {cleanup_exc!r}")
        raise


def get_change_events_since(
    conn: sqlite3.Connection,
    *,
    last_event_id: int,
    company_id: str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    """Fetch replayable SSE events after last_event_id, or signal resync_required on gaps/regression."""
    if isinstance(last_event_id, bool) or not isinstance(last_event_id, int) or last_event_id < 0:
        raise ValueError(f"last_event_id must be a non-negative int; got {last_event_id!r}")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 1000:
        raise ValueError(f"limit must be an int between 1 and 1000; got {limit!r}")

    wm = _read_change_events_watermark(conn)
    pruned_through = int(wm.get("pruned_through_event_id", 0))
    max_event_row = conn.execute("SELECT COALESCE(MAX(event_id), 0) FROM change_events").fetchone()
    current_max_event_id = max(int(max_event_row[0]), pruned_through)

    if last_event_id < pruned_through:
        return {
            "resync_required": True,
            "reason": f"Client cursor last_event_id={last_event_id} precedes pruned_through_event_id={pruned_through}.",
            "pruned_through_event_id": pruned_through,
            "current_max_event_id": current_max_event_id,
            "events": [],
        }

    if last_event_id > current_max_event_id:
        return {
            "resync_required": True,
            "reason": (
                f"Client cursor last_event_id={last_event_id} exceeds current_max_event_id="
                f"{current_max_event_id} (possible backup restoration or cursor regression)."
            ),
            "pruned_through_event_id": pruned_through,
            "current_max_event_id": current_max_event_id,
            "events": [],
        }

    params: list[Any] = [last_event_id]
    company_clause = ""
    if company_id is not None:
        company_clause = "AND (company_id = ? OR company_id IS NULL)"
        params.append(company_id)
    params.append(limit)

    rows = conn.execute(
        f"""
        SELECT
            event_id, event_type, entity_type, entity_id,
            company_id, actor_user_id, payload_json, created_at
        FROM change_events
        WHERE event_id > ?
          {company_clause}
        ORDER BY event_id ASC
        LIMIT ?
        """,
        params,
    ).fetchall()

    events: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item["payload_json"])
        events.append(item)

    return {
        "resync_required": False,
        "reason": None,
        "pruned_through_event_id": pruned_through,
        "current_max_event_id": current_max_event_id,
        "events": events,
    }
