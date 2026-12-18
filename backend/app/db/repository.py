# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Minimal repository helpers for BL-02.1 persistence and SQL-filtered FTS5 retrieval."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from app.core.section_classification import (
    BundledSectionRole,
    validate_section_classification,
)
from app.core.units import RawMonetaryUnit, normalise_monetary_value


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
) -> None:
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
    status_notes: str | None = None,
) -> None:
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
) -> None:
    """Normalise monetary unit deterministically to INR while preserving raw text, unit, and accounting standard."""
    norm = normalise_monetary_value(
        raw_value_text=raw_value_text,
        raw_unit=raw_unit,
        currency=currency,
    )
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
) -> None:
    """Persist a deterministic calculated metric and its leaf fact inputs cleanly.

    Idempotency targets the full metric identity key:
    (company_id, reporting_basis, accounting_basis, calc_metric_code,
     formula_version, reporting_period, COALESCE(comparison_period, '')).
    Preserves referenced `claim_evidence_links` rows rather than deleting referenced
    metrics under ON DELETE RESTRICT. Enforces atomic execution via `BEGIN IMMEDIATE`
    for direct callers or a named `SAVEPOINT` when invoked inside a caller transaction.
    """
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
        existing = conn.execute(
            """
            SELECT
                calc_id,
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
              AND COALESCE(comparison_period, '') = COALESCE(?, '')
            """,
            (
                company_id,
                reporting_basis,
                accounting_basis,
                calc_metric_code,
                formula_version,
                reporting_period,
                comparison_period,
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
                str(existing["metric_definition_note"]) == metric_definition_note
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
                    f"{ref_count} claim_evidence_links row(s); preserve existing provenance."
                )

            if old_calc_id == calc_id:
                conn.execute(
                    """
                    UPDATE calculated_metrics
                    SET metric_definition_note = ?,
                        formula_expression = ?,
                        computation_status = ?,
                        output_value = ?,
                        output_unit = ?,
                        computed_at = ?
                    WHERE calc_id = ?
                    """,
                    (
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
_VALID_EXECUTION_MODES = frozenset({"LLM_SYNTHESIS", "DETERMINISTIC_ONLY", "DETERMINISTIC_FALLBACK"})
_VALID_RUN_STATUSES = frozenset(
    {
        "COMPLETED_CHECKS_PASSED",
        "COMPLETED_WITH_DOWNGRADES",
        "COMPLETED_DETERMINISTIC_ONLY",
        "COMPLETED_DETERMINISTIC_FALLBACK",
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
                input_tokens, output_tokens, latency_ms, error_summary, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            input_tokens, output_tokens, latency_ms, error_summary, created_at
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
            input_tokens, output_tokens, latency_ms, error_summary, created_at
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
