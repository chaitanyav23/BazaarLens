# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Read-only deterministic structured financial retrieval (BL-05.3).

Consumes persisted BL-03 financial facts and frozen BL-04 calculated metrics/inputs
via read-only SQL queries, enforces 5-point statutory provenance invariants, reuses
frozen `resolve_series()`, classifies derived vs. proxy formulas via an explicit
registry, and enforces deterministic 6-step `EvidenceGapType` precedence.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from decimal import Decimal
from typing import Any

from app.core.section_classification import BundledSectionRole
from app.core.formula_registry import (
    BL04_FORMULA_REGISTRY,
    FormulaLifecycleStatus,
    SelectionTier,
    lookup_formula_spec,
)
from app.engine.models import ComputationStatus, FactCandidate
from app.engine.selector import parse_decimal_text, period_sort_key, resolve_series
from app.retrieval.financial_models import (
    EXCLUDED_V01_PERIOD_RE,
    SUPPORTED_V01_PERIOD_RE,
    CalculatedMetricInputProvenance,
    CombinedEvidenceBundle,
    ConfirmingFactRef,
    DefinitionSelectionMode,
    EpistemicClass,
    FactAbstentionKind,
    FinancialEvidenceGap,
    FinancialFactAbstention,
    FinancialFactCandidate,
    FinancialRetrievalAudit,
    FinancialRetrievalRequest,
    FinancialRetrievalResponse,
    MetricOriginKind,
    PrimarySelectionAbstention,
    PrimarySelectionStatus,
    StructuredCalculatedMetric,
    StructuredFinancialFact,
)
from app.retrieval.fts_retriever import build_corpus_coverage, search_evidence
from app.retrieval.models import CorpusCoverage, EvidenceGapType, RetrievalSearchRequest

BL04_FORMULA_ORIGIN_REGISTRY: dict[tuple[str, str], MetricOriginKind] = {
    key: MetricOriginKind(spec.metric_origin_value)
    for key, spec in BL04_FORMULA_REGISTRY.items()
}


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table_name});").fetchall()}

EVIDENTIARY_BOUNDARY_NOTICE = (
    "Structured financial figures and documentary text passages are maintained in strictly separated "
    "channels. Documentary evidence with BOTH or GROUP_NARRATIVE reporting scope provides management "
    "commentary or footnote context only and never substitutes for or substantiates statutory financial figures."
)

_STATUTORY_ROLE = BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT.value


def classify_calculated_metric_origin(
    calc_metric_code: str,
    formula_version: str,
) -> MetricOriginKind:
    """Classify a BL-04 metric formula strictly via explicit registry lookup (no heuristics)."""
    spec = lookup_formula_spec(
        calc_metric_code,
        formula_version,
        registry=BL04_FORMULA_REGISTRY,
    )
    if spec is not None:
        return MetricOriginKind(spec.metric_origin_value)
    return MetricOriginKind.UNCLASSIFIED_DERIVED_FORMULA


def _in_clause(column: str, values: list[str], params: list[Any]) -> str:
    placeholders = ",".join("?" for _ in values)
    params.extend(values)
    return f"{column} IN ({placeholders})"


def _validate_fact_row_and_decimals(
    row: sqlite3.Row,
    *,
    requested_company_id: str,
    requested_reporting_basis: str,
) -> tuple[bool, str | None, Decimal, Decimal]:
    """Validate 5-point statutory provenance and Decimal numerical integrity."""
    fact_id = str(row["fact_id"])
    canonical_dec = parse_decimal_text(row["canonical_value_inr"], context=f"{fact_id}.canonical_value_inr")
    display_dec = parse_decimal_text(row["display_value_crores"], context=f"{fact_id}.display_value_crores")
    parse_decimal_text(row["scale_multiplier"], context=f"{fact_id}.scale_multiplier")

    failures: list[str] = []
    if str(row["company_id"]) != requested_company_id:
        failures.append(f"fact company_id={row['company_id']!r} != {requested_company_id!r}")
    if row["sd_document_id"] is None:
        failures.append(f"missing parent source_document {row['document_id']!r}")
    elif str(row["sd_company_id"]) != requested_company_id:
        failures.append(f"source_document company_id={row['sd_company_id']!r} != {requested_company_id!r}")

    if str(row["reporting_basis"]) != requested_reporting_basis:
        failures.append(f"fact reporting_basis={row['reporting_basis']!r} != {requested_reporting_basis!r}")

    if row["es_span_id"] is None:
        failures.append(f"missing linked evidence_span {row['evidence_span_id']!r}")
    else:
        if str(row["es_company_id"]) != str(row["company_id"]):
            failures.append(f"evidence_span company_id={row['es_company_id']!r} != {row['company_id']!r}")
        if str(row["es_document_id"]) != str(row["document_id"]):
            failures.append(f"evidence_span document_id={row['es_document_id']!r} != {row['document_id']!r}")
        if str(row["es_section_role"]) != _STATUTORY_ROLE:
            failures.append(
                f"evidence_span section_role={row['es_section_role']!r} != {_STATUTORY_ROLE!r}"
            )

    if failures:
        return False, "; ".join(failures), canonical_dec, display_dec
    return True, None, canonical_dec, display_dec


def _row_to_abstention_candidate(
    row: sqlite3.Row,
    *,
    provenance_valid: bool,
    failure_reason: str | None,
) -> FinancialFactCandidate:
    return FinancialFactCandidate(
        fact_id=str(row["fact_id"]),
        company_id=str(row["company_id"]),
        reporting_basis=str(row["reporting_basis"]),
        accounting_standard=str(row["accounting_standard"]),
        metric_code=str(row["metric_code"]),
        source_metric_label=str(row["source_metric_label"]),
        financial_year=str(row["financial_year"]),
        reporting_period=str(row["reporting_period"]),
        period_type=str(row["period_type"]),
        period_end=str(row["period_end"]),
        raw_value_text=str(row["raw_value_text"]),
        currency=str(row["currency"]),
        raw_unit=str(row["raw_unit"]),
        scale_multiplier=str(row["scale_multiplier"]),
        canonical_value_inr=str(row["canonical_value_inr"]),
        display_value_crores=str(row["display_value_crores"]),
        extraction_method=str(row["extraction_method"]),
        validation_status=str(row["validation_status"]),
        validation_notes=row["validation_notes"],
        document_id=str(row["document_id"]),
        source_organisation=row["sd_source_organisation"],
        source_url=row["sd_source_url"],
        original_filename=row["sd_original_filename"],
        document_type=row["sd_document_type"],
        document_version=row["sd_document_version"],
        published_at=row["sd_published_at"],
        evidence_span_id=str(row["evidence_span_id"]),
        page_number=int(row["es_page_number"]) if row["es_page_number"] is not None else None,
        section_role=row["es_section_role"],
        section_heading=row["es_section_heading"],
        verbatim_quote=row["es_verbatim_quote"],
        bbox_json=row["es_bbox_json"],
        provenance_valid=provenance_valid,
        provenance_failure_reason=failure_reason,
    )


def _row_to_verified_fact(
    row: sqlite3.Row,
    confirming_rows: list[sqlite3.Row],
) -> StructuredFinancialFact:
    confirming_refs = [
        ConfirmingFactRef(
            fact_id=str(crow["fact_id"]),
            document_id=str(crow["document_id"]),
            original_filename=str(crow["sd_original_filename"]),
            document_type=str(crow["sd_document_type"]),
            document_version=str(crow["sd_document_version"]),
            published_at=str(crow["sd_published_at"]),
            evidence_span_id=str(crow["evidence_span_id"]),
            page_number=int(crow["es_page_number"]),
            section_role="STATUTORY_FINANCIAL_STATEMENT",
            raw_value_text=str(crow["raw_value_text"]),
            raw_unit=str(crow["raw_unit"]),
            display_value_crores=str(crow["display_value_crores"]),
            validation_status=str(crow["validation_status"]),
        )
        for crow in confirming_rows
    ]
    return StructuredFinancialFact(
        fact_id=str(row["fact_id"]),
        company_id=str(row["company_id"]),
        reporting_basis=row["reporting_basis"],  # type: ignore[arg-type]
        accounting_standard=row["accounting_standard"],  # type: ignore[arg-type]
        metric_code=str(row["metric_code"]),
        source_metric_label=str(row["source_metric_label"]),
        financial_year=str(row["financial_year"]),
        reporting_period=str(row["reporting_period"]),
        period_type=row["period_type"],  # type: ignore[arg-type]
        period_end=str(row["period_end"]),
        raw_value_text=str(row["raw_value_text"]),
        currency=str(row["currency"]),
        raw_unit=str(row["raw_unit"]),
        scale_multiplier=str(row["scale_multiplier"]),
        canonical_value_inr=str(row["canonical_value_inr"]),
        display_value_crores=str(row["display_value_crores"]),
        extraction_method=str(row["extraction_method"]),
        validation_status=str(row["validation_status"]),
        validation_notes=row["validation_notes"],
        document_id=str(row["document_id"]),
        source_organisation=str(row["sd_source_organisation"]),
        source_url=str(row["sd_source_url"]),
        original_filename=str(row["sd_original_filename"]),
        document_type=str(row["sd_document_type"]),
        document_version=str(row["sd_document_version"]),
        published_at=str(row["sd_published_at"]),
        evidence_span_id=str(row["evidence_span_id"]),
        page_number=int(row["es_page_number"]),
        section_role="STATUTORY_FINANCIAL_STATEMENT",
        section_heading=row["es_section_heading"],
        verbatim_quote=str(row["es_verbatim_quote"]),
        bbox_json=row["es_bbox_json"],
        confirming_fact_refs=confirming_refs,
    )


def _fetch_raw_fact_rows(
    conn: sqlite3.Connection,
    request: FinancialRetrievalRequest,
    valid_req_periods: list[str] | None,
) -> list[sqlite3.Row]:
    if valid_req_periods is not None and not valid_req_periods:
        return []
    if request.metric_codes is not None and not request.metric_codes:
        return []
    if request.accounting_standards is not None and not request.accounting_standards:
        return []

    clauses = ["ff.company_id = ?", "ff.reporting_basis = ?"]
    params: list[Any] = [request.company_id, request.reporting_basis]
    if "lifecycle_status" in _table_columns(conn, "source_documents") and not request.include_archived_documents:
        clauses.append("(sd.document_id IS NULL OR sd.lifecycle_status = 'ACTIVE')")
    if valid_req_periods is not None:
        clauses.append(_in_clause("ff.reporting_period", valid_req_periods, params))
    if request.metric_codes is not None:
        clauses.append(_in_clause("ff.metric_code", request.metric_codes, params))
    if request.accounting_standards is not None:
        clauses.append(_in_clause("ff.accounting_standard", request.accounting_standards, params))

    return conn.execute(
        f"""
        SELECT
            ff.fact_id, ff.company_id, ff.document_id, ff.evidence_span_id,
            ff.metric_code, ff.source_metric_label, ff.accounting_standard,
            ff.reporting_basis, ff.financial_year, ff.reporting_period,
            ff.period_type, ff.period_end, ff.raw_value_text, ff.currency,
            ff.raw_unit, ff.scale_multiplier, ff.canonical_value_inr,
            ff.display_value_crores, ff.extraction_method,
            ff.validation_status, ff.validation_notes,
            sd.document_id AS sd_document_id,
            sd.company_id AS sd_company_id,
            sd.source_organisation AS sd_source_organisation,
            sd.source_url AS sd_source_url,
            sd.original_filename AS sd_original_filename,
            sd.document_type AS sd_document_type,
            sd.document_version AS sd_document_version,
            sd.published_at AS sd_published_at,
            es.span_id AS es_span_id,
            es.company_id AS es_company_id,
            es.document_id AS es_document_id,
            es.page_number AS es_page_number,
            es.section_role AS es_section_role,
            es.section_heading AS es_section_heading,
            es.verbatim_quote AS es_verbatim_quote,
            es.bbox_json AS es_bbox_json
        FROM financial_facts AS ff
        LEFT JOIN source_documents AS sd ON sd.document_id = ff.document_id
        LEFT JOIN evidence_spans AS es ON es.span_id = ff.evidence_span_id
        WHERE {' AND '.join(clauses)}
        ORDER BY ff.fact_id ASC
        """,
        params,
    ).fetchall()


def _validate_calc_input_row(
    ir: sqlite3.Row,
    *,
    requested_company_id: str,
    requested_reporting_basis: str,
) -> list[str]:
    """Verify full company, reporting-basis, fact, document, and statutory span provenance."""
    role = str(ir["input_role"])
    fact_id = str(ir["cmi_fact_id"])
    failures: list[str] = []

    if str(ir["cmi_company_id"]) != requested_company_id:
        failures.append(
            f"{role} ({fact_id}): link company_id={ir['cmi_company_id']!r} != {requested_company_id!r}"
        )
    if str(ir["cmi_reporting_basis"]) != requested_reporting_basis:
        failures.append(
            f"{role} ({fact_id}): link reporting_basis={ir['cmi_reporting_basis']!r} != {requested_reporting_basis!r}"
        )

    if ir["ff_fact_id"] is None:
        failures.append(f"{role} ({fact_id}): referenced financial_fact row is missing")
        return failures

    if str(ir["ff_company_id"]) != requested_company_id:
        failures.append(
            f"{role} ({fact_id}): fact company_id={ir['ff_company_id']!r} != {requested_company_id!r}"
        )
    if str(ir["ff_reporting_basis"]) != requested_reporting_basis:
        failures.append(
            f"{role} ({fact_id}): fact reporting_basis={ir['ff_reporting_basis']!r} != {requested_reporting_basis!r}"
        )

    if ir["sd_document_id"] is None:
        failures.append(
            f"{role} ({fact_id}): referenced source_document={ir['ff_document_id']!r} cannot be resolved"
        )
    elif str(ir["sd_company_id"]) != requested_company_id:
        failures.append(
            f"{role} ({fact_id}): source_document company_id={ir['sd_company_id']!r} != {requested_company_id!r}"
        )

    if ir["es_span_id"] is None:
        failures.append(
            f"{role} ({fact_id}): referenced evidence_span={ir['ff_evidence_span_id']!r} cannot be resolved"
        )
    else:
        if str(ir["es_company_id"]) != requested_company_id:
            failures.append(
                f"{role} ({fact_id}): evidence_span company_id={ir['es_company_id']!r} != {requested_company_id!r}"
            )
        if str(ir["es_document_id"]) != str(ir["ff_document_id"]):
            failures.append(
                f"{role} ({fact_id}): evidence_span document_id={ir['es_document_id']!r} != fact document_id={ir['ff_document_id']!r}"
            )
        if str(ir["es_section_role"]) != _STATUTORY_ROLE:
            failures.append(
                f"{role} ({fact_id}): evidence_span section_role={ir['es_section_role']!r} != {_STATUTORY_ROLE!r}"
            )

    return failures


def _fetch_calculated_metric_rows(
    conn: sqlite3.Connection,
    request: FinancialRetrievalRequest,
    valid_req_periods: list[str] | None,
) -> tuple[
    list[sqlite3.Row],
    dict[str, int],
    dict[str, list[CalculatedMetricInputProvenance]],
    dict[str, list[str]],
]:
    if valid_req_periods is not None and not valid_req_periods:
        return [], {}, {}, {}
    if request.calc_metric_codes is not None and not request.calc_metric_codes:
        return [], {}, {}, {}
    if request.formula_lineage_ids is not None and not request.formula_lineage_ids:
        return [], {}, {}, {}
    if request.accounting_bases is not None and not request.accounting_bases:
        return [], {}, {}, {}

    cm_cols = _table_columns(conn, "calculated_metrics")
    has_calc_v5 = {"formula_lineage_id", "calc_revision", "lifecycle_status"}.issubset(cm_cols)

    clauses = ["cm.company_id = ?", "cm.reporting_basis = ?"]
    params: list[Any] = [request.company_id, request.reporting_basis]
    if has_calc_v5:
        clauses.append("cm.lifecycle_status = 'ACTIVE'")
        v5_select = ", cm.formula_lineage_id, cm.calc_revision, cm.lifecycle_status"
    else:
        v5_select = ""

    if valid_req_periods is not None:
        clauses.append(_in_clause("cm.reporting_period", valid_req_periods, params))
    if request.calc_metric_codes is not None:
        clauses.append(_in_clause("cm.calc_metric_code", request.calc_metric_codes, params))
    if request.formula_lineage_ids is not None and has_calc_v5:
        clauses.append(_in_clause("cm.formula_lineage_id", request.formula_lineage_ids, params))
    if request.accounting_bases is not None:
        clauses.append(_in_clause("cm.accounting_basis", request.accounting_bases, params))

    metric_rows = conn.execute(
        f"""
        SELECT
            cm.calc_id, cm.company_id, cm.reporting_basis, cm.accounting_basis,
            cm.calc_metric_code, cm.formula_version, cm.metric_definition_note,
            cm.reporting_period, cm.comparison_period, cm.formula_expression,
            cm.computation_status, cm.output_value, cm.output_unit, cm.computed_at
            {v5_select}
        FROM calculated_metrics AS cm
        WHERE {' AND '.join(clauses)}
        ORDER BY cm.calc_id ASC
        """,
        params,
    ).fetchall()
    if request.formula_lineage_ids is not None and not has_calc_v5:
        wanted = set(request.formula_lineage_ids)
        filtered: list[sqlite3.Row] = []
        for mr in metric_rows:
            spec = lookup_formula_spec(str(mr["calc_metric_code"]), str(mr["formula_version"]))
            if spec is not None and spec.formula_lineage_id in wanted:
                filtered.append(mr)
        metric_rows = filtered
    if not metric_rows:
        return [], {}, {}, {}

    calc_ids = [str(r["calc_id"]) for r in metric_rows]
    in_params: list[Any] = []
    calc_in = _in_clause("cmi.calc_id", calc_ids, in_params)

    # LEFT JOIN preserves unresolved, missing, cross-company, or cross-basis links for explicit detection
    input_rows = conn.execute(
        f"""
        SELECT
            cmi.calc_id,
            cmi.input_role,
            cmi.fact_id AS cmi_fact_id,
            cmi.company_id AS cmi_company_id,
            cmi.reporting_basis AS cmi_reporting_basis,
            ff.fact_id AS ff_fact_id,
            ff.company_id AS ff_company_id,
            ff.metric_code,
            ff.source_metric_label,
            ff.accounting_standard,
            ff.reporting_basis AS ff_reporting_basis,
            ff.reporting_period,
            ff.raw_value_text,
            ff.raw_unit,
            ff.currency,
            ff.display_value_crores,
            ff.canonical_value_inr,
            ff.validation_status,
            ff.document_id AS ff_document_id,
            ff.evidence_span_id AS ff_evidence_span_id,
            sd.document_id AS sd_document_id,
            sd.company_id AS sd_company_id,
            sd.original_filename,
            sd.document_version,
            sd.published_at,
            es.span_id AS es_span_id,
            es.company_id AS es_company_id,
            es.document_id AS es_document_id,
            es.page_number,
            es.section_role AS es_section_role
        FROM calculated_metric_inputs AS cmi
        LEFT JOIN financial_facts AS ff ON ff.fact_id = cmi.fact_id
        LEFT JOIN source_documents AS sd ON sd.document_id = ff.document_id
        LEFT JOIN evidence_spans AS es ON es.span_id = ff.evidence_span_id
        WHERE {calc_in}
        ORDER BY cmi.calc_id ASC, cmi.input_role ASC, cmi.fact_id ASC
        """,
        in_params,
    ).fetchall()

    persisted_count_by_calc: dict[str, int] = defaultdict(int)
    inputs_by_calc: dict[str, list[CalculatedMetricInputProvenance]] = defaultdict(list)
    unresolved_by_calc: dict[str, list[str]] = defaultdict(list)

    for ir in input_rows:
        calc_id = str(ir["calc_id"])
        persisted_count_by_calc[calc_id] += 1
        failures = _validate_calc_input_row(
            ir,
            requested_company_id=request.company_id,
            requested_reporting_basis=request.reporting_basis,
        )
        if failures:
            unresolved_by_calc[calc_id].extend(failures)
            continue

        fid = str(ir["ff_fact_id"])
        parse_decimal_text(ir["canonical_value_inr"], context=f"{fid}.canonical_value_inr")
        parse_decimal_text(ir["display_value_crores"], context=f"{fid}.display_value_crores")
        inputs_by_calc[calc_id].append(
            CalculatedMetricInputProvenance(
                input_role=str(ir["input_role"]),
                fact_id=fid,
                metric_code=str(ir["metric_code"]),
                source_metric_label=str(ir["source_metric_label"]),
                accounting_standard=str(ir["accounting_standard"]),
                reporting_basis=ir["ff_reporting_basis"],  # type: ignore[arg-type]
                reporting_period=str(ir["reporting_period"]),
                raw_value_text=str(ir["raw_value_text"]),
                raw_unit=str(ir["raw_unit"]),
                currency=str(ir["currency"]),
                display_value_crores=str(ir["display_value_crores"]),
                canonical_value_inr=str(ir["canonical_value_inr"]),
                validation_status=str(ir["validation_status"]),
                document_id=str(ir["ff_document_id"]),
                original_filename=str(ir["original_filename"]),
                document_version=str(ir["document_version"]),
                published_at=str(ir["published_at"]),
                evidence_span_id=str(ir["ff_evidence_span_id"]),
                page_number=int(ir["page_number"]),
                section_role=str(ir["es_section_role"]),
            )
        )

    return metric_rows, persisted_count_by_calc, inputs_by_calc, unresolved_by_calc


def _build_definition_and_scope_notices(
    *,
    reporting_basis: str,
    reported_facts: list[StructuredFinancialFact],
    computed_metrics: list[StructuredCalculatedMetric],
    abstained_metrics: list[StructuredCalculatedMetric],
) -> list[str]:
    notices: list[str] = []
    all_metrics = computed_metrics + abstained_metrics

    cross_std = [m for m in computed_metrics if m.accounting_basis == "CROSS_STANDARD"]
    if cross_std:
        stds = sorted({s for m in cross_std for s in m.cross_standard_input_standards})
        notices.append(
            f"CROSS_STANDARD disclosure: {len(cross_std)} computed metric(s) combine inputs across "
            f"{stds} while preserving each underlying input fact's original accounting standard."
        )

    ebitda_proxies = [m for m in all_metrics if m.calc_metric_code == "EBITDA_DERIVED"]
    if ebitda_proxies:
        notices.append(
            "Derived EBITDA disclaimer: EBITDA_DERIVED is an internal analytical proxy computed from "
            "component facts; it is NOT a company-reported EBITDA figure."
        )

    sa_proxies = [
        m
        for m in all_metrics
        if m.reporting_basis == "STANDALONE"
        and m.metric_origin == MetricOriginKind.DERIVED_PROXY_NOT_COMPANY_REPORTED
        and m.calc_metric_code != "EBITDA_DERIVED"
    ]
    if sa_proxies:
        notices.append(
            "Standalone Ind AS proxy disclaimer: Standalone operating-profit/margin/growth figures use a "
            "pre-exceptional PBT proxy (not a statutory reported Operating Profit line; see FY2026-FY "
            "Labour Codes/PPE caveats inside metric_definition_note)."
        )

    if reporting_basis == "CONSOLIDATED" and any(f.metric_code == "PAT" for f in reported_facts):
        notices.append(
            "Consolidated PAT scope note: Ind AS Consolidated PAT reflects total profit for the period "
            "across the consolidated group (not solely profit attributable to equity holders of the parent)."
        )

    unclassified = sorted(
        {
            (m.calc_metric_code, m.formula_version)
            for m in abstained_metrics
            if m.metric_origin == MetricOriginKind.UNCLASSIFIED_DERIVED_FORMULA
        }
    )
    if unclassified:
        pairs_desc = ", ".join(f"({c}, {v})" for c, v in unclassified)
        notices.append(
            f"Unclassified derived formula abstention: unregistered pair(s) [{pairs_desc}] were withheld "
            "from computed_metrics and quarantined as UNRESOLVED_UNCERTAINTY."
        )

    for m in abstained_metrics:
        if not m.input_provenance_complete:
            reasons_txt = "; ".join(m.unresolved_input_provenance_reasons)
            notices.append(
                f"Incomplete input provenance abstention: calculation '{m.calc_id}' "
                f"({m.calc_metric_code}, {m.reporting_period}) hydrated {m.hydrated_input_links_count}/"
                f"{m.expected_input_links_count} persisted input links and was moved to UNRESOLVED_UNCERTAINTY "
                f"({reasons_txt})."
            )

    return notices


def _fetch_basis_db_snapshot(
    conn: sqlite3.Connection,
    *,
    company_id: str,
    reporting_basis: str,
    include_archived_documents: bool = False,
) -> tuple[dict[str, set[str]], dict[str, set[str]], set[str]]:
    """Load unfiltered statutory fact metrics and calculated metrics per period for gap analysis."""
    has_doc_v5 = "lifecycle_status" in _table_columns(conn, "source_documents")
    doc_filter = "AND sd.lifecycle_status = 'ACTIVE'" if (has_doc_v5 and not include_archived_documents) else ""
    fact_rows = conn.execute(
        f"""
        SELECT ff.reporting_period, ff.metric_code, ff.accounting_standard
        FROM financial_facts AS ff
        JOIN source_documents AS sd
          ON sd.document_id = ff.document_id AND sd.company_id = ff.company_id
        JOIN evidence_spans AS es
          ON es.span_id = ff.evidence_span_id AND es.document_id = ff.document_id AND es.company_id = ff.company_id
        WHERE ff.company_id = ?
          AND ff.reporting_basis = ?
          AND es.section_role = ?
          {doc_filter}
        """,
        (company_id, reporting_basis, _STATUTORY_ROLE),
    ).fetchall()

    statutory_by_period: dict[str, set[str]] = defaultdict(set)
    standards_seen: set[str] = set()
    for r in fact_rows:
        statutory_by_period[str(r["reporting_period"])].add(str(r["metric_code"]))
        standards_seen.add(str(r["accounting_standard"]))

    has_calc_v5 = "lifecycle_status" in _table_columns(conn, "calculated_metrics")
    calc_filter = "AND lifecycle_status = 'ACTIVE'" if has_calc_v5 else ""
    calc_rows = conn.execute(
        f"""
        SELECT reporting_period, calc_metric_code
        FROM calculated_metrics
        WHERE company_id = ? AND reporting_basis = ?
          {calc_filter}
        """,
        (company_id, reporting_basis),
    ).fetchall()
    calcs_by_period: dict[str, set[str]] = defaultdict(set)
    for r in calc_rows:
        calcs_by_period[str(r["reporting_period"])].add(str(r["calc_metric_code"]))

    return statutory_by_period, calcs_by_period, standards_seen


def _classify_financial_gaps(
    conn: sqlite3.Connection,
    *,
    request: FinancialRetrievalRequest,
    valid_req_periods: list[str] | None,
    excluded_req_periods: list[str],
    coverage: CorpusCoverage,
    reported_facts: list[StructuredFinancialFact],
    fact_abstentions: list[FinancialFactAbstention],
    computed_metrics: list[StructuredCalculatedMetric],
    abstained_metrics: list[StructuredCalculatedMetric],
) -> list[FinancialEvidenceGap]:
    """Ordered 6-step deterministic EvidenceGapType decision procedure."""
    gaps: list[FinancialEvidenceGap] = []

    # Rule 1: Complete corpus absence for company
    if coverage.total_registered_documents == 0:
        gaps.append(
            FinancialEvidenceGap(
                gap_type=EvidenceGapType.NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS,
                target_dimension=f"company:{request.company_id}",
                explanation=f"No primary source documents are registered for '{request.company_id}'.",
            )
        )
        return gaps

    # Rule 2: Requested periods outside v0.1 Q/FY extraction scope (e.g. H1/H2/9M/YTD)
    for period in excluded_req_periods:
        gaps.append(
            FinancialEvidenceGap(
                gap_type=EvidenceGapType.EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE,
                target_dimension=f"reporting_period:{period}",
                explanation=(
                    f"Period '{period}' uses a half-year/cumulative cadence excluded from v0.1 "
                    "structured extraction (which supports Q and FY periods only)."
                ),
            )
        )

    statutory_by_period, calcs_by_period, standards_seen = _fetch_basis_db_snapshot(
        conn,
        company_id=request.company_id,
        reporting_basis=request.reporting_basis,
        include_archived_documents=request.include_archived_documents,
    )

    # Rules 3 & 4: Evaluate period-level absence before any metric-level non-disclosure checks
    if valid_req_periods is not None:
        for period in valid_req_periods:
            has_db_facts = bool(statutory_by_period.get(period))
            has_db_calcs = bool(calcs_by_period.get(period))
            if has_db_facts or has_db_calcs:
                continue

            matching_docs = [d for d in coverage.documents if d.reporting_period == period]
            if matching_docs and all(d.ingestion_status == "FLAGGED_SCANNED" for d in matching_docs):
                q_ids = ", ".join(d.document_id for d in matching_docs)
                gaps.append(
                    FinancialEvidenceGap(
                        gap_type=EvidenceGapType.DOCUMENT_QUARANTINED_SCANNED,
                        target_dimension=f"reporting_period:{period}",
                        explanation=(
                            f"Registered disclosure(s) for '{period}' ({q_ids}) are quarantined as "
                            "scanned/image-only PDFs with OCR deferred in v0.1."
                        ),
                    )
                )
            elif any(d.ingestion_status == "EXTRACTED" for d in matching_docs):
                ext_ids = ", ".join(d.document_id for d in matching_docs if d.ingestion_status == "EXTRACTED")
                gaps.append(
                    FinancialEvidenceGap(
                        gap_type=EvidenceGapType.ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS,
                        target_dimension=f"reporting_period:{period}",
                        explanation=(
                            f"Extracted disclosure(s) exist for '{period}' ({ext_ids}), but zero structured "
                            f"{request.reporting_basis} facts or calculations are recorded for this period."
                        ),
                    )
                )
            else:
                gaps.append(
                    FinancialEvidenceGap(
                        gap_type=EvidenceGapType.NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS,
                        target_dimension=f"reporting_period:{period}",
                        explanation=f"No registered filing covers reporting period '{period}' in the current corpus.",
                    )
                )
    elif not statutory_by_period and not calcs_by_period:
        if coverage.extracted_documents_count == 0 and coverage.quarantined_documents_count > 0:
            gaps.append(
                FinancialEvidenceGap(
                    gap_type=EvidenceGapType.DOCUMENT_QUARANTINED_SCANNED,
                    target_dimension=f"company:{request.company_id}",
                    explanation=(
                        f"All registered document(s) for '{request.company_id}' are quarantined as scanned PDFs."
                    ),
                )
            )
        else:
            gaps.append(
                FinancialEvidenceGap(
                    gap_type=EvidenceGapType.ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS,
                    target_dimension=f"company:{request.company_id}",
                    explanation=(
                        f"Extracted document(s) exist for '{request.company_id}', but no structured "
                        f"{request.reporting_basis} financial facts or calculations are recorded."
                    ),
                )
            )
        return gaps

    # Rule 5: Metric-level gap classification ONLY on periods confirmed to have extracted statutory facts
    if valid_req_periods is not None:
        extracted_active_periods = [p for p in valid_req_periods if p in statutory_by_period]
    else:
        extracted_active_periods = sorted(statutory_by_period.keys(), key=period_sort_key)

    if not extracted_active_periods:
        return gaps

    sibling_metrics: set[str] = set()
    for p in extracted_active_periods:
        sibling_metrics.update(statutory_by_period[p])

    active_period_set = set(extracted_active_periods)
    found_fact_codes = {
        f.metric_code for f in reported_facts if f.reporting_period in active_period_set
    } | {a.metric_code for a in fact_abstentions if a.reporting_period in active_period_set}

    if request.metric_codes:
        for mc in request.metric_codes:
            if mc in found_fact_codes:
                continue
            if mc == "EBITDA_REPORTED" and {"REVENUE", "DEPRECIATION_AMORTISATION"}.issubset(sibling_metrics):
                has_proxy = any("EBITDA_DERIVED" in calcs_by_period.get(p, set()) for p in extracted_active_periods)
                proxy_note = (
                    " An internally derived EBITDA_DERIVED analytical proxy is available separately."
                    if has_proxy
                    else ""
                )
                gaps.append(
                    FinancialEvidenceGap(
                        gap_type=EvidenceGapType.METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS,
                        target_dimension=f"metric_code:{mc}",
                        explanation=(
                            f"Inspected {request.reporting_basis} statutory statements contain sibling P&L lines "
                            f"for {extracted_active_periods} without disclosing EBITDA_REPORTED.{proxy_note}"
                        ),
                    )
                )
            elif (
                mc == "OPERATING_PROFIT_REPORTED"
                and request.reporting_basis == "STANDALONE"
                and {"REVENUE", "PBT_BEFORE_EXCEPTIONAL", "FINANCE_COSTS", "OTHER_INCOME"}.issubset(sibling_metrics)
                and (request.accounting_standards is None or "IND_AS" in request.accounting_standards)
                and "IND_AS" in standards_seen
            ):
                gaps.append(
                    FinancialEvidenceGap(
                        gap_type=EvidenceGapType.METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS,
                        target_dimension=f"metric_code:{mc}",
                        explanation=(
                            "Standalone Ind AS statutory statements report PBT before exceptional items without "
                            "a separate OPERATING_PROFIT_REPORTED line (OPERATING_PROFIT_DERIVED is a proxy)."
                        ),
                    )
                )
            else:
                gaps.append(
                    FinancialEvidenceGap(
                        gap_type=EvidenceGapType.ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS,
                        target_dimension=f"metric_code:{mc}",
                        explanation=(
                            f"No structured {request.reporting_basis} records were found for metric '{mc}' "
                            f"under active filters across periods {extracted_active_periods}."
                        ),
                    )
                )

    found_calc_codes = {
        m.calc_metric_code for m in (computed_metrics + abstained_metrics) if m.reporting_period in active_period_set
    }
    if request.calc_metric_codes:
        for cm_code in request.calc_metric_codes:
            if cm_code in found_calc_codes:
                continue
            gaps.append(
                FinancialEvidenceGap(
                    gap_type=EvidenceGapType.ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS,
                    target_dimension=f"calc_metric_code:{cm_code}",
                    explanation=(
                        f"No persisted BL-04 calculation row exists for '{cm_code}' under "
                        f"{request.reporting_basis} and active filters (BL-05.3 does not recalculate on read)."
                    ),
                )
            )

    return gaps


def retrieve_financial_evidence(
    conn: sqlite3.Connection,
    request: FinancialRetrievalRequest,
) -> FinancialRetrievalResponse:
    """Retrieve deterministic BL-03 facts and BL-04 metrics strictly read-only."""
    coverage = build_corpus_coverage(
        conn,
        company_id=request.company_id,
        include_archived_documents=request.include_archived_documents,
    )

    valid_req_periods: list[str] | None = None
    excluded_req_periods: list[str] = []
    if request.reporting_periods is not None:
        valid_req_periods = [p for p in request.reporting_periods if SUPPORTED_V01_PERIOD_RE.match(p)]
        excluded_req_periods = [p for p in request.reporting_periods if EXCLUDED_V01_PERIOD_RE.match(p)]

    raw_fact_rows = _fetch_raw_fact_rows(conn, request, valid_req_periods)

    row_by_id: dict[str, sqlite3.Row] = {}
    valid_candidates: list[FactCandidate] = []
    invalid_prov_by_slot: dict[tuple[str, str, str, str], list[FinancialFactCandidate]] = defaultdict(list)

    for row in raw_fact_rows:
        fid = str(row["fact_id"])
        prov_ok, failure_reason, canonical_dec, display_dec = _validate_fact_row_and_decimals(
            row,
            requested_company_id=request.company_id,
            requested_reporting_basis=request.reporting_basis,
        )
        slot_key = (
            str(row["reporting_basis"]),
            str(row["accounting_standard"]),
            str(row["metric_code"]),
            str(row["reporting_period"]),
        )
        if not prov_ok:
            invalid_prov_by_slot[slot_key].append(
                _row_to_abstention_candidate(row, provenance_valid=False, failure_reason=failure_reason)
            )
            continue

        row_by_id[fid] = row
        valid_candidates.append(
            FactCandidate(
                fact_id=fid,
                company_id=str(row["company_id"]),
                document_id=str(row["document_id"]),
                document_type=str(row["sd_document_type"]),
                published_at=str(row["sd_published_at"]),
                evidence_span_id=str(row["evidence_span_id"]),
                metric_code=str(row["metric_code"]),
                source_metric_label=str(row["source_metric_label"]),
                accounting_standard=str(row["accounting_standard"]),
                reporting_basis=str(row["reporting_basis"]),
                reporting_period=str(row["reporting_period"]),
                period_type=str(row["period_type"]),
                period_end=str(row["period_end"]),
                canonical_value_inr=canonical_dec,
                display_value_crores=display_dec,
                validation_status=str(row["validation_status"]),
            )
        )

    resolutions = resolve_series(valid_candidates)
    reported_facts: list[StructuredFinancialFact] = []
    fact_abstentions: list[FinancialFactAbstention] = []
    confirming_attached = 0

    for slot_key, res in sorted(resolutions.items()):
        if res.status == "RESOLVED" and res.canonical is not None:
            canon_row = row_by_id[res.canonical.fact_id]
            confirming_rows = (
                [row_by_id[c.fact_id] for c in res.candidates[1:]]
                if request.include_confirming_facts
                else []
            )
            confirming_attached += len(confirming_rows)
            reported_facts.append(_row_to_verified_fact(canon_row, confirming_rows))
        elif request.include_fact_abstentions:
            ab_kind = (
                FactAbstentionKind.CONFLICTING_INPUTS
                if res.status == "CONFLICTING"
                else FactAbstentionKind.UNVALIDATED_INPUT
            )
            cands = [
                _row_to_abstention_candidate(row_by_id[c.fact_id], provenance_valid=True, failure_reason=None)
                for c in res.candidates
            ]
            fact_abstentions.append(
                FinancialFactAbstention(
                    abstention_kind=ab_kind,
                    reporting_basis=slot_key[0],  # type: ignore[arg-type]
                    accounting_standard=slot_key[1],
                    metric_code=slot_key[2],
                    reporting_period=slot_key[3],
                    reason=res.reason or f"Series {slot_key} abstained ({res.status}).",
                    candidates=cands,
                )
            )

    if request.include_fact_abstentions:
        for slot_key, bad_cands in sorted(invalid_prov_by_slot.items()):
            reasons = "; ".join(c.provenance_failure_reason or "invalid provenance" for c in bad_cands)
            fact_abstentions.append(
                FinancialFactAbstention(
                    abstention_kind=FactAbstentionKind.INVALID_PROVENANCE,
                    reporting_basis=slot_key[0],  # type: ignore[arg-type]
                    accounting_standard=slot_key[1],
                    metric_code=slot_key[2],
                    reporting_period=slot_key[3],
                    reason=f"Rejected {len(bad_cands)} candidate(s) from VERIFIED_FACT due to invalid statutory provenance: {reasons}",
                    candidates=bad_cands,
                )
            )

    reported_facts.sort(
        key=lambda f: (
            -period_sort_key(f.reporting_period)[0],
            -period_sort_key(f.reporting_period)[1],
            f.metric_code,
            f.accounting_standard,
            f.fact_id,
        )
    )
    fact_abstentions.sort(
        key=lambda a: (
            -period_sort_key(a.reporting_period)[0],
            -period_sort_key(a.reporting_period)[1],
            a.metric_code,
            a.accounting_standard,
            a.abstention_kind.value,
        )
    )

    (
        metric_rows,
        persisted_count_by_calc,
        inputs_by_calc,
        unresolved_by_calc,
    ) = _fetch_calculated_metric_rows(conn, request, valid_req_periods)
    computed_metrics: list[StructuredCalculatedMetric] = []
    abstained_metrics: list[StructuredCalculatedMetric] = []
    primary_selection_abstentions: list[PrimarySelectionAbstention] = []
    unclassified_count = 0
    stale_deprecated_count = 0
    persisted_links_total = 0
    inputs_hydrated = 0
    unresolved_links_total = 0
    incomplete_provenance_count = 0
    stale_deprecated_notices: list[str] = []

    has_calc_v5 = {"formula_lineage_id", "calc_revision", "lifecycle_status"}.issubset(
        _table_columns(conn, "calculated_metrics")
    )

    for mr in metric_rows:
        calc_id = str(mr["calc_id"])
        out_val = mr["output_value"]
        if out_val is not None:
            parse_decimal_text(str(out_val), context=f"{calc_id}.output_value")
            out_val = str(out_val)

        code = str(mr["calc_metric_code"])
        formula_ver = str(mr["formula_version"])
        spec = lookup_formula_spec(code, formula_ver)
        origin = classify_calculated_metric_origin(code, formula_ver)
        is_stale_deprecated = (
            spec is not None and spec.lifecycle_status == FormulaLifecycleStatus.DEPRECATED
        )
        if is_stale_deprecated:
            stale_deprecated_count += 1
            stale_deprecated_notices.append(
                f"Stale deprecated formula abstention: active calculation '{calc_id}' uses deprecated "
                f"formula ({code}, {formula_ver}) and was withheld as UNRESOLVED_UNCERTAINTY."
            )

        lineage_id = (
            str(mr["formula_lineage_id"])
            if has_calc_v5
            else (spec.formula_lineage_id if spec is not None else None)
        )
        calc_revision = int(mr["calc_revision"]) if has_calc_v5 else 1
        row_lifecycle = str(mr["lifecycle_status"]) if has_calc_v5 else "ACTIVE"
        selection_tier = spec.selection_tier.value if spec is not None else None
        coexistence_group = spec.coexistence_group if spec is not None else None

        calc_inputs = inputs_by_calc.get(calc_id, [])
        expected_links = persisted_count_by_calc.get(calc_id, 0)
        hydrated_links = len(calc_inputs)
        unresolved_reasons = list(unresolved_by_calc.get(calc_id, []))
        comp_status = ComputationStatus(str(mr["computation_status"]))

        if comp_status == ComputationStatus.COMPUTED and expected_links == 0:
            unresolved_reasons.append(
                "Zero persisted calculated_metric_inputs rows exist for this COMPUTED calculation."
            )
        if is_stale_deprecated:
            unresolved_reasons.append(
                f"Formula ({code}, {formula_ver}) is marked DEPRECATED in formula registry."
            )

        input_provenance_complete = (hydrated_links == expected_links) and (
            not any(r for r in unresolved_reasons if "DEPRECATED" not in r)
        )
        persisted_links_total += expected_links
        inputs_hydrated += hydrated_links
        unresolved_links_total += expected_links - hydrated_links
        if not input_provenance_complete:
            incomplete_provenance_count += 1

        input_standards = sorted({inp.accounting_standard for inp in calc_inputs})

        is_computed_valid = (
            comp_status == ComputationStatus.COMPUTED
            and origin != MetricOriginKind.UNCLASSIFIED_DERIVED_FORMULA
            and not is_stale_deprecated
            and input_provenance_complete
        )
        if origin == MetricOriginKind.UNCLASSIFIED_DERIVED_FORMULA:
            unclassified_count += 1

        epistemic = (
            EpistemicClass.CALCULATED_METRIC if is_computed_valid else EpistemicClass.UNRESOLVED_UNCERTAINTY
        )
        metric_obj = StructuredCalculatedMetric(
            calc_id=calc_id,
            company_id=str(mr["company_id"]),
            reporting_basis=mr["reporting_basis"],  # type: ignore[arg-type]
            accounting_basis=str(mr["accounting_basis"]),
            calc_metric_code=code,
            formula_lineage_id=lineage_id,
            formula_version=formula_ver,
            calc_revision=calc_revision,
            lifecycle_status=row_lifecycle,  # type: ignore[arg-type]
            selection_tier=selection_tier,
            coexistence_group=coexistence_group,
            formula_expression=str(mr["formula_expression"]),
            metric_definition_note=str(mr["metric_definition_note"]),
            reporting_period=str(mr["reporting_period"]),
            comparison_period=mr["comparison_period"],
            computation_status=comp_status,
            output_value=out_val,
            output_unit=str(mr["output_unit"]),
            computed_at=str(mr["computed_at"]),
            epistemic_class=epistemic,
            metric_origin=origin,
            cross_standard_input_standards=input_standards,
            expected_input_links_count=expected_links,
            hydrated_input_links_count=hydrated_links,
            input_provenance_complete=input_provenance_complete,
            unresolved_input_provenance_reasons=unresolved_reasons,
            inputs=calc_inputs,
        )
        if is_computed_valid:
            computed_metrics.append(metric_obj)
        elif (
            request.include_abstained_metrics
            or origin == MetricOriginKind.UNCLASSIFIED_DERIVED_FORMULA
            or is_stale_deprecated
            or not input_provenance_complete
        ):
            abstained_metrics.append(metric_obj)

    primary_notices: list[str] = []
    if request.definition_selection_mode == DefinitionSelectionMode.PRIMARY_ONLY:
        buckets: dict[tuple[str, str, str, str, str | None], list[StructuredCalculatedMetric]] = defaultdict(list)
        for m in computed_metrics:
            buckets[(m.reporting_basis, m.accounting_basis, m.calc_metric_code, m.reporting_period, m.comparison_period)].append(m)

        selected_computed: list[StructuredCalculatedMetric] = []
        for b_key, b_items in sorted(
            buckets.items(),
            key=lambda kv: (kv[0][0], kv[0][1], kv[0][2], kv[0][3], kv[0][4] or ""),
        ):
            primaries = [
                m for m in b_items if m.selection_tier == SelectionTier.PRIMARY_REPORTED_COMPONENT.value
            ]
            if len(primaries) == 1:
                selected_computed.append(
                    primaries[0].model_copy(
                        update={
                            "is_primary_definition": True,
                            "primary_selection_status": PrimarySelectionStatus.SELECTED,
                        }
                    )
                )
            elif len(primaries) == 0 and len(b_items) == 1:
                selected_computed.append(
                    b_items[0].model_copy(
                        update={
                            "is_primary_definition": True,
                            "primary_selection_status": PrimarySelectionStatus.SELECTED,
                        }
                    )
                )
            else:
                reason = (
                    f"PRIMARY_ONLY selection abstained for bucket {b_key}: found {len(b_items)} competing "
                    f"active definitions ({[m.formula_lineage_id or m.formula_version for m in b_items]}) "
                    "without a single unique PRIMARY_REPORTED_COMPONENT; lexical tie-breaking is prohibited."
                )
                primary_notices.append(reason)
                primary_selection_abstentions.append(
                    PrimarySelectionAbstention(
                        reporting_basis=b_key[0],  # type: ignore[arg-type]
                        accounting_basis=b_key[1],
                        calc_metric_code=b_key[2],
                        reporting_period=b_key[3],
                        comparison_period=b_key[4],
                        primary_selection_status=PrimarySelectionStatus.AMBIGUOUS_MULTIPLE_DEFINITIONS,
                        candidate_calc_ids=[m.calc_id for m in b_items],
                        candidate_lineage_ids=[m.formula_lineage_id or m.formula_version for m in b_items],
                        reason=reason,
                    )
                )
                for m in b_items:
                    abstained_metrics.append(
                        m.model_copy(
                            update={
                                "epistemic_class": EpistemicClass.UNRESOLVED_UNCERTAINTY,
                                "is_primary_definition": False,
                                "primary_selection_status": PrimarySelectionStatus.AMBIGUOUS_MULTIPLE_DEFINITIONS,
                            }
                        )
                    )
        computed_metrics = selected_computed

    def _calc_sort_key(m: StructuredCalculatedMetric) -> tuple[int, int, str, str, str, str]:
        p_fy, p_ord = period_sort_key(m.reporting_period)
        return (-p_fy, -p_ord, m.calc_metric_code, m.accounting_basis, m.formula_version, m.calc_id)

    computed_metrics.sort(key=_calc_sort_key)
    abstained_metrics.sort(key=_calc_sort_key)

    notices = _build_definition_and_scope_notices(
        reporting_basis=request.reporting_basis,
        reported_facts=reported_facts,
        computed_metrics=computed_metrics,
        abstained_metrics=abstained_metrics,
    )
    notices.extend(stale_deprecated_notices)
    notices.extend(primary_notices)
    gaps = _classify_financial_gaps(
        conn,
        request=request,
        valid_req_periods=valid_req_periods,
        excluded_req_periods=excluded_req_periods,
        coverage=coverage,
        reported_facts=reported_facts,
        fact_abstentions=fact_abstentions,
        computed_metrics=computed_metrics,
        abstained_metrics=abstained_metrics,
    )

    available_periods = sorted(
        {
            *(f.reporting_period for f in reported_facts),
            *(a.reporting_period for a in fact_abstentions),
            *(m.reporting_period for m in computed_metrics),
            *(m.reporting_period for m in abstained_metrics),
        },
        key=period_sort_key,
    )

    invalid_fact_rows = sum(len(v) for v in invalid_prov_by_slot.values())
    return FinancialRetrievalResponse(
        company_id=request.company_id,
        reporting_basis=request.reporting_basis,
        requested_periods=request.reporting_periods,
        available_periods=available_periods,
        reported_facts=reported_facts,
        computed_metrics=computed_metrics,
        abstained_metrics=abstained_metrics,
        primary_selection_abstentions=primary_selection_abstentions,
        fact_abstentions=fact_abstentions,
        definition_and_scope_notices=notices,
        evidence_gaps=gaps,
        corpus_coverage=coverage,
        retrieval_audit=FinancialRetrievalAudit(
            raw_fact_rows_scanned=len(raw_fact_rows),
            valid_statutory_fact_rows=len(valid_candidates),
            invalid_provenance_fact_rows=invalid_fact_rows,
            canonical_facts_returned=len(reported_facts),
            confirming_facts_attached=confirming_attached,
            fact_abstentions_count=len(fact_abstentions),
            computed_metrics_returned=len(computed_metrics),
            abstained_metrics_returned=len(abstained_metrics),
            unclassified_formula_metrics_count=unclassified_count,
            stale_deprecated_metrics_count=stale_deprecated_count,
            persisted_input_links_scanned=persisted_links_total,
            input_provenance_links_hydrated=inputs_hydrated,
            unresolved_input_links_count=unresolved_links_total,
            incomplete_provenance_metrics_count=incomplete_provenance_count,
        ),
    )


def retrieve_company_evidence_bundle(
    conn: sqlite3.Connection,
    *,
    financial_request: FinancialRetrievalRequest,
    lexical_request: RetrievalSearchRequest | None = None,
) -> CombinedEvidenceBundle:
    """Retrieve separated structured financial figures and optional FTS5 documentary hits."""
    if lexical_request is not None:
        if lexical_request.company_id != financial_request.company_id:
            raise ValueError(
                f"Company mismatch between financial_request ({financial_request.company_id!r}) "
                f"and lexical_request ({lexical_request.company_id!r})."
            )
        if lexical_request.reporting_basis != financial_request.reporting_basis:
            raise ValueError(
                f"Reporting-basis mismatch: financial_request={financial_request.reporting_basis!r}, "
                f"lexical_request={lexical_request.reporting_basis!r} (both must match explicitly)."
            )

    financial = retrieve_financial_evidence(conn, financial_request)
    documentary = search_evidence(conn, lexical_request) if lexical_request is not None else None

    return CombinedEvidenceBundle(
        company_id=financial_request.company_id,
        reporting_basis=financial_request.reporting_basis,
        financial=financial,
        documentary=documentary,
        evidentiary_boundary_notice=EVIDENTIARY_BOUNDARY_NOTICE,
        corpus_coverage=financial.corpus_coverage,
    )
