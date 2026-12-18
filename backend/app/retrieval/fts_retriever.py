# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Hardened read-only SQLite FTS5 lexical retriever for BL-05.2.

Enforces:
- Weighted bm25(evidence_spans_fts, 0.25, 1.0) with deterministic tie-breaking.
- Strict SQL-level company, document, page, period, type, and section-role filters.
- Read-only boilerplate suppression with optional diagnostics.
- Exact-quote deduplication preserving all collapsed duplicate source references.
- Strict 4-boundary partition-ordered +/- context windows without claiming
  semantic paragraph reconstruction.
- Explicit disclosure reporting-scope labels and corpus coverage / gap reporting.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from app.core.section_classification import BundledSectionRole
from app.retrieval.models import (
    BasisMatchStatus,
    ContextNeighbour,
    CorpusCoverage,
    DisclosureReportingScope,
    DocumentCoverageEntry,
    DuplicateSourceRef,
    EvidenceGapType,
    HitRole,
    QueryStatus,
    RetrievalAudit,
    RetrievalHit,
    RetrievalSearchRequest,
    RetrievalSearchResponse,
    SuppressedSpanDiagnostic,
)
from app.retrieval.query_parser import parse_fts5_query

BM25_WEIGHT_SECTION_HEADING = 0.25
BM25_WEIGHT_VERBATIM_QUOTE = 1.0

CONTEXT_WINDOW_DISCLAIMER = (
    "Contextual neighbours are ordered within the strict 4-key partition "
    "(company_id, document_id, page_number, section_role) by extraction sequence "
    "(span_rowid) and serve only as a bounded retrieval aid. They do not guarantee "
    "complete paragraph reconstruction or semantic continuity across multi-column layouts."
)

_FACT_SHEET_TEMPLATE_RE = re.compile(
    r"fact\s+sheet\s+consolidated\s+financial\s+data\s*-\s*second\s+quarter,\s*fiscal\s+2023\b",
    re.IGNORECASE,
)
_FACT_SHEET_BANNER_RE = re.compile(
    r"^fact\s+sheet\b.*consolidated\s+financial\s+data\s*-",
    re.IGNORECASE,
)
_SAFE_HARBOR_START_RE = re.compile(
    r"^(?:safe\s+harbor\b|certain\s+statements\s+in\s+this\s+release,\s+including\s+those\s+concerning\s+our\s+future)",
    re.IGNORECASE,
)
_ABOUT_INFOSYS_START_RE = re.compile(r"^about\s+infosys\b", re.IGNORECASE)
_IR_MEDIA_CONTACT_RE = re.compile(r"^(?:investor\s+relations|media\s+relations)\b", re.IGNORECASE)


def derive_disclosure_reporting_scope(
    *,
    section_role: str,
    section_heading: str | None,
    doc_reporting_basis_scope: str,
) -> DisclosureReportingScope:
    """Resolve the explicit reporting scope of an indexed span."""
    heading_lower = (section_heading or "").lower()
    has_cons = "consolidated" in heading_lower
    has_standalone = "standalone" in heading_lower

    if has_cons and not has_standalone:
        return DisclosureReportingScope.CONSOLIDATED
    if has_standalone and not has_cons:
        return DisclosureReportingScope.STANDALONE
    if has_cons and has_standalone:
        return DisclosureReportingScope.BOTH

    if section_role == BundledSectionRole.ANNUAL_REPORT_MDA.value:
        return DisclosureReportingScope.GROUP_NARRATIVE
    if section_role == BundledSectionRole.BUNDLED_FACT_SHEET.value:
        return DisclosureReportingScope.CONSOLIDATED
    if section_role == BundledSectionRole.BUNDLED_PRESS_RELEASE.value and "ifrs" in heading_lower:
        return DisclosureReportingScope.CONSOLIDATED

    if doc_reporting_basis_scope == "NARRATIVE":
        return DisclosureReportingScope.GROUP_NARRATIVE
    if doc_reporting_basis_scope == "CONSOLIDATED":
        return DisclosureReportingScope.CONSOLIDATED
    if doc_reporting_basis_scope == "STANDALONE":
        return DisclosureReportingScope.STANDALONE
    return DisclosureReportingScope.BOTH


def evaluate_basis_match(
    *,
    requested_reporting_basis: str | None,
    disclosure_scope: DisclosureReportingScope,
    section_role: str,
) -> tuple[BasisMatchStatus | None, bool]:
    """Return (BasisMatchStatus or None if excluded, can_substantiate_financial_figures)."""
    is_statutory = section_role == BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT.value

    if requested_reporting_basis is None:
        return BasisMatchStatus.BASIS_UNSPECIFIED, False

    if requested_reporting_basis == "CONSOLIDATED":
        if disclosure_scope in {
            DisclosureReportingScope.CONSOLIDATED,
            DisclosureReportingScope.BOTH,
            DisclosureReportingScope.GROUP_NARRATIVE,
        }:
            can_substantiate = is_statutory and disclosure_scope == DisclosureReportingScope.CONSOLIDATED
            return BasisMatchStatus.MATCHES_RUN_BASIS, can_substantiate
        # STANDALONE evidence during CONSOLIDATED query:
        if is_statutory:
            return None, False
        return BasisMatchStatus.CROSS_SCOPE_CONTEXT_ONLY, False

    # requested_reporting_basis == "STANDALONE"
    if disclosure_scope in {
        DisclosureReportingScope.STANDALONE,
        DisclosureReportingScope.BOTH,
    }:
        can_substantiate = is_statutory and disclosure_scope == DisclosureReportingScope.STANDALONE
        return BasisMatchStatus.MATCHES_RUN_BASIS, can_substantiate

    # CONSOLIDATED or GROUP_NARRATIVE evidence during STANDALONE query:
    if is_statutory:
        return None, False
    return BasisMatchStatus.CROSS_SCOPE_CONTEXT_ONLY, False


def classify_boilerplate_span(
    *,
    section_role: str,
    section_heading: str | None,
    verbatim_quote: str,
) -> tuple[str, str] | None:
    """Identify recurring non-substantive boilerplate spans without modifying stored rows."""
    collapsed = " ".join(verbatim_quote.split()).strip()
    lower = collapsed.lower()

    if _FACT_SHEET_TEMPLATE_RE.search(collapsed):
        return (
            "FACT_SHEET_TEMPLATE_ARTIFACT",
            "Recurring Fact Sheet template header artifact ('Fiscal 2023').",
        )

    if section_role == BundledSectionRole.BUNDLED_FACT_SHEET.value and len(collapsed) <= 120:
        if _FACT_SHEET_BANNER_RE.match(collapsed):
            return (
                "FACT_SHEET_RUNNING_HEADER",
                "Short Fact Sheet running page header.",
            )

    if _SAFE_HARBOR_START_RE.match(collapsed) or (
        "safe harbor" in lower and "forward-looking" in lower
    ):
        return (
            "SAFE_HARBOR_DISCLAIMER",
            "Standard forward-looking Safe Harbor legal disclaimer.",
        )

    if _ABOUT_INFOSYS_START_RE.match(collapsed):
        return (
            "CORPORATE_BOILERPLATE_ABOUT",
            "Standard recurring 'About Infosys' corporate boilerplate.",
        )

    if len(collapsed) <= 250 and _IR_MEDIA_CONTACT_RE.match(collapsed):
        return (
            "INVESTOR_RELATIONS_CONTACT_BLOCK",
            "Recurring Investor/Media Relations contact footer block.",
        )

    return None


def _parse_bbox(bbox_json: str | None) -> tuple[float, float, float, float] | None:
    if not bbox_json:
        return None
    try:
        raw = json.loads(bbox_json)
    except (ValueError, TypeError):
        return None
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        return (float(raw[0]), float(raw[1]), float(raw[2]), float(raw[3]))
    if isinstance(raw, dict) and all(k in raw for k in ("x0", "y0", "x1", "y1")):
        return (float(raw["x0"]), float(raw["y0"]), float(raw["x1"]), float(raw["y1"]))
    return None


def classify_span_relationship(
    *,
    anchor_partition_key: tuple[str, str, int, str],
    anchor_rank: int,
    candidate_partition_key: tuple[str, str, int, str],
    candidate_rank: int,
    context_window: int,
) -> HitRole:
    """Classify span role relative to an anchor under strict 4-key partition boundaries."""
    if candidate_partition_key != anchor_partition_key:
        return HitRole.UNRELATED_OR_DIFFERENT_PARTITION
    rank_delta = abs(candidate_rank - anchor_rank)
    if rank_delta == 0:
        return HitRole.PRIMARY_HIT
    if 1 <= rank_delta <= context_window:
        return HitRole.CONTEXTUAL_NEIGHBOUR
    return HitRole.UNRELATED_OR_DIFFERENT_PARTITION


def _compute_geometry_metrics(
    *,
    anchor_bbox_json: str | None,
    candidate_bbox_json: str | None,
    rank_delta: int,
) -> tuple[float | None, str | None]:
    anchor_box = _parse_bbox(anchor_bbox_json)
    cand_box = _parse_bbox(candidate_bbox_json)
    if anchor_box is None or cand_box is None:
        return (
            None,
            "Bounding box metadata is absent; ordering reflects extraction sequence only "
            "(paragraph continuity across columns cannot be inferred).",
        )

    ax0, ay0, ax1, ay1 = anchor_box
    cx0, cy0, cx1, cy1 = cand_box
    if rank_delta > 0:
        vgap = round(cy0 - ay1, 2)
        y_inverted = (cy0 + 2.0) < ay0
    else:
        vgap = round(ay0 - cy1, 2)
        y_inverted = (ay0 + 2.0) < cy0

    y_overlap = min(ay1, cy1) > max(ay0, cy0) + 2.0
    x_separated = (cx1 < ax0) or (ax1 < cx0)

    if y_inverted or (y_overlap and x_separated):
        return (
            vgap,
            "Non-monotonic vertical coordinates or side-by-side multi-column geometry detected; "
            "neighbouring span may originate from a separate column or visual block.",
        )
    return vgap, None


def _fetch_partition_rows(
    conn: sqlite3.Connection,
    *,
    company_id: str,
    document_id: str,
    page_number: int,
    section_role: str,
) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT
            es.span_rowid, es.span_id, es.company_id, es.document_id,
            es.page_number, es.section_role, es.section_heading,
            es.span_kind, es.verbatim_quote, es.bbox_json,
            sd.reporting_basis_scope
        FROM evidence_spans AS es
        JOIN source_documents AS sd
          ON sd.document_id = es.document_id
         AND sd.company_id = es.company_id
        WHERE es.company_id = ?
          AND es.document_id = ?
          AND es.page_number = ?
          AND es.section_role = ?
        ORDER BY es.span_rowid ASC
        """,
        (company_id, document_id, page_number, section_role),
    ).fetchall()


def _build_context_from_partition_rows(
    partition_rows: list[sqlite3.Row],
    *,
    anchor_span_id: str,
    context_window: int,
    requested_reporting_basis: str | None,
    include_cross_scope_context: bool = True,
) -> tuple[int, int, list[ContextNeighbour]]:
    anchor_idx = next(
        (idx for idx, row in enumerate(partition_rows) if str(row["span_id"]) == anchor_span_id),
        None,
    )
    if anchor_idx is None:
        return -1, len(partition_rows), []
    if context_window <= 0:
        return anchor_idx, len(partition_rows), []

    anchor_row = partition_rows[anchor_idx]
    anchor_rowid = int(anchor_row["span_rowid"])
    anchor_key = (
        str(anchor_row["company_id"]),
        str(anchor_row["document_id"]),
        int(anchor_row["page_number"]),
        str(anchor_row["section_role"]),
    )

    neighbours: list[ContextNeighbour] = []
    for cand_idx, cand_row in enumerate(partition_rows):
        cand_key = (
            str(cand_row["company_id"]),
            str(cand_row["document_id"]),
            int(cand_row["page_number"]),
            str(cand_row["section_role"]),
        )
        role = classify_span_relationship(
            anchor_partition_key=anchor_key,
            anchor_rank=anchor_idx,
            candidate_partition_key=cand_key,
            candidate_rank=cand_idx,
            context_window=context_window,
        )
        if role != HitRole.CONTEXTUAL_NEIGHBOUR:
            continue

        rank_delta = cand_idx - anchor_idx
        rowid_gap = abs(int(cand_row["span_rowid"]) - anchor_rowid)
        scope = derive_disclosure_reporting_scope(
            section_role=str(cand_row["section_role"]),
            section_heading=cand_row["section_heading"],
            doc_reporting_basis_scope=str(cand_row["reporting_basis_scope"]),
        )
        basis_status, _ = evaluate_basis_match(
            requested_reporting_basis=requested_reporting_basis,
            disclosure_scope=scope,
            section_role=str(cand_row["section_role"]),
        )
        if basis_status is None:
            continue
        if (
            basis_status == BasisMatchStatus.CROSS_SCOPE_CONTEXT_ONLY
            and not include_cross_scope_context
        ):
            continue

        vgap, layout_caution = _compute_geometry_metrics(
            anchor_bbox_json=anchor_row["bbox_json"],
            candidate_bbox_json=cand_row["bbox_json"],
            rank_delta=rank_delta,
        )
        neighbours.append(
            ContextNeighbour(
                span_id=str(cand_row["span_id"]),
                span_rowid=int(cand_row["span_rowid"]),
                company_id=str(cand_row["company_id"]),
                document_id=str(cand_row["document_id"]),
                page_number=int(cand_row["page_number"]),
                section_role=str(cand_row["section_role"]),
                section_heading=cand_row["section_heading"],
                span_kind=str(cand_row["span_kind"]),
                verbatim_quote=str(cand_row["verbatim_quote"]),
                bbox_json=cand_row["bbox_json"],
                hit_role=HitRole.CONTEXTUAL_NEIGHBOUR,
                is_primary_hit=False,
                partition_rank=cand_idx,
                partition_rank_delta=rank_delta,
                is_immediately_adjacent_in_partition=(abs(rank_delta) == 1),
                rowid_gap=rowid_gap,
                bbox_vertical_gap_pts=vgap,
                layout_caution=layout_caution,
                disclosure_reporting_scope=scope,
                basis_match_status=basis_status,
                can_substantiate_financial_figures=False,
            )
        )

    return anchor_idx, len(partition_rows), neighbours


def get_span_context(
    conn: sqlite3.Connection,
    *,
    anchor_span_id: str,
    context_window: int = 1,
    requested_reporting_basis: str | None = None,
    include_cross_scope_context: bool = True,
) -> list[ContextNeighbour]:
    """Fetch strict 4-boundary partition-ordered contextual neighbours for a span."""
    if isinstance(context_window, bool) or context_window < 0 or context_window > 2:
        raise ValueError("context_window must be an integer between 0 and 2")
    if requested_reporting_basis is not None and requested_reporting_basis not in {
        "CONSOLIDATED",
        "STANDALONE",
    }:
        raise ValueError("requested_reporting_basis must be 'CONSOLIDATED', 'STANDALONE', or None")

    anchor = conn.execute(
        """
        SELECT company_id, document_id, page_number, section_role
        FROM evidence_spans
        WHERE span_id = ?
        """,
        (anchor_span_id,),
    ).fetchone()
    if anchor is None:
        return []
    if context_window == 0:
        return []

    partition_rows = _fetch_partition_rows(
        conn,
        company_id=str(anchor["company_id"]),
        document_id=str(anchor["document_id"]),
        page_number=int(anchor["page_number"]),
        section_role=str(anchor["section_role"]),
    )
    _, _, neighbours = _build_context_from_partition_rows(
        partition_rows,
        anchor_span_id=anchor_span_id,
        context_window=context_window,
        requested_reporting_basis=requested_reporting_basis,
        include_cross_scope_context=include_cross_scope_context,
    )
    return neighbours


def build_corpus_coverage(
    conn: sqlite3.Connection,
    *,
    company_id: str,
    include_archived_documents: bool = False,
) -> CorpusCoverage:
    """Inspect registered documents and indexed span counts for a company."""
    has_doc_v5 = "lifecycle_status" in {
        str(row[1]) for row in conn.execute("PRAGMA table_info(source_documents);").fetchall()
    }
    doc_filter = (
        "AND sd.lifecycle_status = 'ACTIVE'"
        if (has_doc_v5 and not include_archived_documents)
        else ""
    )
    doc_rows = conn.execute(
        f"""
        SELECT
            sd.document_id, sd.original_filename, sd.document_type,
            sd.reporting_period, sd.financial_year, sd.reporting_basis_scope,
            sd.published_at, sd.page_count, sd.ingestion_status, sd.status_notes,
            COALESCE(sc.span_count, 0) AS indexed_span_count
        FROM source_documents AS sd
        LEFT JOIN (
            SELECT document_id, COUNT(*) AS span_count
            FROM evidence_spans
            WHERE company_id = ?
            GROUP BY document_id
        ) AS sc ON sc.document_id = sd.document_id
        WHERE sd.company_id = ?
          {doc_filter}
        ORDER BY sd.published_at DESC, sd.document_id ASC
        """,
        (company_id, company_id),
    ).fetchall()

    docs: list[DocumentCoverageEntry] = []
    extracted_ids: list[str] = []
    quarantined_ids: list[str] = []
    periods_seen: list[str] = []
    types_seen: list[str] = []
    total_spans = 0

    for row in doc_rows:
        span_cnt = int(row["indexed_span_count"])
        total_spans += span_cnt
        doc_id = str(row["document_id"])
        status = str(row["ingestion_status"])
        period = str(row["reporting_period"])
        dtype = str(row["document_type"])

        if status == "EXTRACTED":
            extracted_ids.append(doc_id)
        elif status == "FLAGGED_SCANNED":
            quarantined_ids.append(doc_id)

        if period not in periods_seen:
            periods_seen.append(period)
        if dtype not in types_seen:
            types_seen.append(dtype)

        docs.append(
            DocumentCoverageEntry(
                document_id=doc_id,
                original_filename=str(row["original_filename"]),
                document_type=dtype,
                reporting_period=period,
                financial_year=str(row["financial_year"]),
                reporting_basis_scope=str(row["reporting_basis_scope"]),
                published_at=str(row["published_at"]),
                page_count=int(row["page_count"]),
                ingestion_status=status,
                indexed_span_count=span_cnt,
                status_notes=row["status_notes"],
            )
        )

    if not docs:
        notice = (
            f"No primary disclosures are registered or indexed for company '{company_id}' "
            "in the current corpus."
        )
    else:
        quarantine_part = (
            f" Quarantined scanned document(s): {', '.join(quarantined_ids)}."
            if quarantined_ids
            else ""
        )
        notice = (
            f"Indexed corpus for '{company_id}' covers only {len(docs)} registered document(s) "
            f"({len(extracted_ids)} extracted, {len(quarantined_ids)} quarantined; "
            f"{total_spans} indexed spans across periods {', '.join(periods_seen)})."
            f"{quarantine_part} It does not represent all historical company disclosures, "
            "concall transcripts, or unextracted periods."
        )

    return CorpusCoverage(
        company_id=company_id,
        total_registered_documents=len(docs),
        extracted_documents_count=len(extracted_ids),
        quarantined_documents_count=len(quarantined_ids),
        total_indexed_spans=total_spans,
        covered_reporting_periods=periods_seen,
        covered_document_types=types_seen,
        extracted_document_ids=extracted_ids,
        quarantined_document_ids=quarantined_ids,
        documents=docs,
        coverage_limitation_notice=notice,
    )


def _matching_filtered_documents(
    coverage: CorpusCoverage,
    request: RetrievalSearchRequest,
) -> list[DocumentCoverageEntry]:
    matched = coverage.documents
    if request.document_ids is not None:
        doc_set = set(request.document_ids)
        matched = [d for d in matched if d.document_id in doc_set]
    if request.document_types is not None:
        type_set = set(request.document_types)
        matched = [d for d in matched if d.document_type in type_set]
    if request.reporting_periods is not None:
        period_set = set(request.reporting_periods)
        matched = [d for d in matched if d.reporting_period in period_set]
    return matched


def _count_role_spans_for_filter(
    conn: sqlite3.Connection,
    request: RetrievalSearchRequest,
    section_roles: list[str],
) -> int:
    clauses = ["company_id = ?"]
    params: list[Any] = [request.company_id]
    role_ph = ",".join("?" for _ in section_roles)
    clauses.append(f"section_role IN ({role_ph})")
    params.extend(section_roles)

    if request.document_ids is not None:
        if not request.document_ids:
            return 0
        clauses.append(f"document_id IN ({','.join('?' for _ in request.document_ids)})")
        params.extend(request.document_ids)
    if request.page_numbers is not None:
        if not request.page_numbers:
            return 0
        clauses.append(f"page_number IN ({','.join('?' for _ in request.page_numbers)})")
        params.extend(request.page_numbers)

    sql = f"SELECT COUNT(*) FROM evidence_spans WHERE {' AND '.join(clauses)}"
    return int(conn.execute(sql, params).fetchone()[0])


def classify_empty_result_gap(
    conn: sqlite3.Connection,
    *,
    request: RetrievalSearchRequest,
    coverage: CorpusCoverage,
    cross_scope_statutory_excluded_count: int,
    boilerplate_suppressed_count: int,
) -> tuple[EvidenceGapType, str]:
    """Classify why a valid query produced zero returned hits."""
    if coverage.total_registered_documents == 0 or coverage.total_indexed_spans == 0:
        return (
            EvidenceGapType.NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS,
            f"No indexed documents or evidence spans exist for company '{request.company_id}'.",
        )

    filtered_docs = _matching_filtered_documents(coverage, request)
    if filtered_docs and all(d.ingestion_status == "FLAGGED_SCANNED" for d in filtered_docs):
        q_ids = ", ".join(d.document_id for d in filtered_docs)
        return (
            EvidenceGapType.DOCUMENT_QUARANTINED_SCANNED,
            f"Targeted document(s) ({q_ids}) are quarantined as scanned/image-only PDFs with OCR deferred in v0.1.",
        )

    if request.document_types is not None:
        missing_types = sorted(set(request.document_types) - set(coverage.covered_document_types))
        if missing_types and not filtered_docs:
            return (
                EvidenceGapType.EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE,
                f"Document type(s) {missing_types} are not present in the indexed corpus for '{request.company_id}'.",
            )

    if request.section_roles is not None and request.section_roles:
        if _count_role_spans_for_filter(conn, request, request.section_roles) == 0:
            if set(request.section_roles).issubset(
                {
                    BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT.value,
                }
            ):
                return (
                    EvidenceGapType.ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS,
                    "No indexed statutory financial statement spans exist for the requested company/document/page filter.",
                )
            return (
                EvidenceGapType.EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE,
                f"No evidence spans with section_role {request.section_roles} are extracted in the current corpus.",
            )

    if cross_scope_statutory_excluded_count > 0:
        return (
            EvidenceGapType.METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS,
            f"Matched {cross_scope_statutory_excluded_count} statutory span(s), all in another reporting basis "
            f"and excluded from '{request.reporting_basis}' substantiation.",
        )

    q_lower = request.query.lower()
    if "reported ebitda" in q_lower or "ebitda" in q_lower:
        return (
            EvidenceGapType.METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS,
            "No matching reported EBITDA disclosure found in the inspected company filings.",
        )

    if boilerplate_suppressed_count > 0:
        return (
            EvidenceGapType.NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS,
            f"All {boilerplate_suppressed_count} matching span(s) were non-substantive boilerplate suppressed under "
            "exclude_boilerplate=True; inspect with include_suppression_diagnostics=True or exclude_boilerplate=False.",
        )

    return (
        EvidenceGapType.NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS,
        "No indexed evidence spans matched the query terms and active filters within the current corpus.",
    )


def search_evidence(
    conn: sqlite3.Connection,
    request: RetrievalSearchRequest,
) -> RetrievalSearchResponse:
    """Execute hardened, read-only weighted FTS5 search with diagnostics and partition context."""
    parsed_query = parse_fts5_query(request.query)
    coverage = build_corpus_coverage(
        conn,
        company_id=request.company_id,
        include_archived_documents=request.include_archived_documents,
    )

    def _empty_response(
        *,
        gap_type: EvidenceGapType | None,
        gap_explanation: str | None,
        raw_count: int = 0,
        cross_stat_excluded: int = 0,
        bp_count: int = 0,
        dup_count: int = 0,
        suppressed_diag: list[SuppressedSpanDiagnostic] | None = None,
    ) -> RetrievalSearchResponse:
        return RetrievalSearchResponse(
            company_id=request.company_id,
            parsed_query=parsed_query,
            hits=[],
            evidence_gap_type=gap_type,
            evidence_gap_explanation=gap_explanation,
            retrieval_audit=RetrievalAudit(
                bm25_weights={
                    "section_heading": BM25_WEIGHT_SECTION_HEADING,
                    "verbatim_quote": BM25_WEIGHT_VERBATIM_QUOTE,
                },
                raw_fts_candidates_matched=raw_count,
                cross_scope_statutory_excluded_count=cross_stat_excluded,
                boilerplate_suppressed_count=bp_count,
                duplicates_collapsed_count=dup_count,
                total_eligible_hits_after_dedup=0,
                returned_hits_count=0,
                exclude_boilerplate=request.exclude_boilerplate,
                deduplicate_exact_quotes=request.deduplicate_exact_quotes,
                context_window=request.context_window,
                context_window_disclaimer=CONTEXT_WINDOW_DISCLAIMER,
                suppressed_diagnostics=suppressed_diag or [],
            ),
            corpus_coverage=coverage,
        )

    if parsed_query.status != QueryStatus.VALID or parsed_query.fts5_match_expr is None:
        return _empty_response(gap_type=None, gap_explanation=None)

    # Check empty explicit filter lists before querying SQLite
    for filter_list in (
        request.document_ids,
        request.document_types,
        request.reporting_periods,
        request.page_numbers,
        request.section_roles,
    ):
        if filter_list is not None and len(filter_list) == 0:
            gap_type, gap_exp = classify_empty_result_gap(
                conn,
                request=request,
                coverage=coverage,
                cross_scope_statutory_excluded_count=0,
                boilerplate_suppressed_count=0,
            )
            return _empty_response(gap_type=gap_type, gap_explanation=gap_exp)

    where_clauses = [
        "evidence_spans_fts MATCH ?",
        "es.company_id = ?",
    ]
    params: list[Any] = [parsed_query.fts5_match_expr, request.company_id]

    has_doc_v5 = "lifecycle_status" in {
        str(row[1]) for row in conn.execute("PRAGMA table_info(source_documents);").fetchall()
    }
    if has_doc_v5 and not request.include_archived_documents:
        where_clauses.append("sd.lifecycle_status = 'ACTIVE'")

    if request.document_ids is not None:
        where_clauses.append(f"es.document_id IN ({','.join('?' for _ in request.document_ids)})")
        params.extend(request.document_ids)
    if request.document_types is not None:
        where_clauses.append(f"sd.document_type IN ({','.join('?' for _ in request.document_types)})")
        params.extend(request.document_types)
    if request.reporting_periods is not None:
        where_clauses.append(
            f"sd.reporting_period IN ({','.join('?' for _ in request.reporting_periods)})"
        )
        params.extend(request.reporting_periods)
    if request.page_numbers is not None:
        where_clauses.append(f"es.page_number IN ({','.join('?' for _ in request.page_numbers)})")
        params.extend(request.page_numbers)
    if request.section_roles is not None:
        where_clauses.append(f"es.section_role IN ({','.join('?' for _ in request.section_roles)})")
        params.extend(request.section_roles)

    sql = f"""
        SELECT
            es.span_rowid,
            es.span_id,
            es.company_id,
            es.document_id,
            es.page_number,
            es.span_kind,
            es.section_role,
            es.section_heading,
            es.bbox_json,
            es.verbatim_quote,
            es.extraction_method,
            sd.source_organisation,
            sd.source_url,
            sd.original_filename,
            sd.document_type,
            sd.document_version,
            sd.published_at,
            sd.reporting_period,
            sd.financial_year,
            sd.reporting_basis_scope,
            bm25(evidence_spans_fts, {BM25_WEIGHT_SECTION_HEADING}, {BM25_WEIGHT_VERBATIM_QUOTE}) AS bm25_score
        FROM evidence_spans_fts
        JOIN evidence_spans AS es
          ON es.span_rowid = evidence_spans_fts.rowid
        JOIN source_documents AS sd
          ON sd.document_id = es.document_id
         AND sd.company_id = es.company_id
        WHERE {' AND '.join(where_clauses)}
        ORDER BY
            bm25_score ASC,
            sd.published_at DESC,
            es.document_id ASC,
            es.page_number ASC,
            es.span_rowid ASC
    """

    try:
        raw_rows = conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        parsed_query = parsed_query.model_copy(
            update={
                "status": QueryStatus.MALFORMED_REJECTED,
                "fts5_match_expr": None,
                "error_reason": "Search expression could not be executed safely against the FTS index.",
            }
        )
        return _empty_response(gap_type=None, gap_explanation=None)

    cross_scope_statutory_excluded_count = 0
    boilerplate_suppressed_count = 0
    suppressed_diagnostics: list[SuppressedSpanDiagnostic] = []
    eligible_items: list[tuple[sqlite3.Row, DisclosureReportingScope, BasisMatchStatus, bool]] = []

    for row in raw_rows:
        scope = derive_disclosure_reporting_scope(
            section_role=str(row["section_role"]),
            section_heading=row["section_heading"],
            doc_reporting_basis_scope=str(row["reporting_basis_scope"]),
        )
        basis_status, can_substantiate = evaluate_basis_match(
            requested_reporting_basis=request.reporting_basis,
            disclosure_scope=scope,
            section_role=str(row["section_role"]),
        )
        if basis_status is None:
            cross_scope_statutory_excluded_count += 1
            continue
        if (
            basis_status == BasisMatchStatus.CROSS_SCOPE_CONTEXT_ONLY
            and not request.include_cross_scope_context
        ):
            continue

        if request.exclude_boilerplate:
            bp = classify_boilerplate_span(
                section_role=str(row["section_role"]),
                section_heading=row["section_heading"],
                verbatim_quote=str(row["verbatim_quote"]),
            )
            if bp is not None:
                boilerplate_suppressed_count += 1
                if request.include_suppression_diagnostics:
                    rule_id, reason = bp
                    preview = " ".join(str(row["verbatim_quote"]).split()).strip()[:160]
                    suppressed_diagnostics.append(
                        SuppressedSpanDiagnostic(
                            span_id=str(row["span_id"]),
                            span_rowid=int(row["span_rowid"]),
                            document_id=str(row["document_id"]),
                            page_number=int(row["page_number"]),
                            section_role=str(row["section_role"]),
                            section_heading=row["section_heading"],
                            suppression_rule_id=rule_id,
                            suppression_reason=reason,
                            bm25_score=float(row["bm25_score"]),
                            quote_preview=preview,
                        )
                    )
                continue

        eligible_items.append((row, scope, basis_status, can_substantiate))

    # Deduplicate exact quotes while preserving all collapsed source references
    deduped_entries: list[
        tuple[sqlite3.Row, DisclosureReportingScope, BasisMatchStatus, bool, list[DuplicateSourceRef]]
    ] = []
    seen_quotes: dict[str, int] = {}
    duplicates_collapsed_count = 0

    for row, scope, basis_status, can_substantiate in eligible_items:
        norm_quote = " ".join(str(row["verbatim_quote"]).split()).strip()
        if request.deduplicate_exact_quotes and norm_quote in seen_quotes:
            survivor_idx = seen_quotes[norm_quote]
            duplicates_collapsed_count += 1
            deduped_entries[survivor_idx][4].append(
                DuplicateSourceRef(
                    span_id=str(row["span_id"]),
                    span_rowid=int(row["span_rowid"]),
                    document_id=str(row["document_id"]),
                    original_filename=str(row["original_filename"]),
                    document_type=str(row["document_type"]),
                    reporting_period=str(row["reporting_period"]),
                    published_at=str(row["published_at"]),
                    page_number=int(row["page_number"]),
                    section_role=str(row["section_role"]),
                    section_heading=row["section_heading"],
                    disclosure_reporting_scope=scope,
                    bm25_score=float(row["bm25_score"]),
                )
            )
            continue

        if request.deduplicate_exact_quotes:
            seen_quotes[norm_quote] = len(deduped_entries)
        deduped_entries.append((row, scope, basis_status, can_substantiate, []))

    total_eligible = len(deduped_entries)
    paged_entries = deduped_entries[request.offset : request.offset + request.limit]

    # Cache partition fetches across returned hits
    partition_cache: dict[tuple[str, str, int, str], list[sqlite3.Row]] = {}
    hits: list[RetrievalHit] = []

    for row, scope, basis_status, can_substantiate, dup_refs in paged_entries:
        pkey = (
            str(row["company_id"]),
            str(row["document_id"]),
            int(row["page_number"]),
            str(row["section_role"]),
        )
        if pkey not in partition_cache:
            partition_cache[pkey] = _fetch_partition_rows(
                conn,
                company_id=pkey[0],
                document_id=pkey[1],
                page_number=pkey[2],
                section_role=pkey[3],
            )
        p_rows = partition_cache[pkey]
        rank, p_size, neighbours = _build_context_from_partition_rows(
            p_rows,
            anchor_span_id=str(row["span_id"]),
            context_window=request.context_window,
            requested_reporting_basis=request.reporting_basis,
            include_cross_scope_context=request.include_cross_scope_context,
        )

        hits.append(
            RetrievalHit(
                span_id=str(row["span_id"]),
                span_rowid=int(row["span_rowid"]),
                company_id=str(row["company_id"]),
                document_id=str(row["document_id"]),
                source_organisation=str(row["source_organisation"]),
                source_url=str(row["source_url"]),
                original_filename=str(row["original_filename"]),
                document_type=str(row["document_type"]),
                document_version=str(row["document_version"]),
                published_at=str(row["published_at"]),
                reporting_period=str(row["reporting_period"]),
                financial_year=str(row["financial_year"]),
                page_number=int(row["page_number"]),
                section_role=str(row["section_role"]),
                section_heading=row["section_heading"],
                span_kind=str(row["span_kind"]),
                verbatim_quote=str(row["verbatim_quote"]),
                bbox_json=row["bbox_json"],
                extraction_method=str(row["extraction_method"]),
                hit_role=HitRole.PRIMARY_HIT,
                is_primary_hit=True,
                bm25_score=float(row["bm25_score"]),
                disclosure_reporting_scope=scope,
                basis_match_status=basis_status,
                can_substantiate_financial_figures=can_substantiate,
                partition_rank=rank,
                partition_size=p_size,
                duplicate_sources=dup_refs,
                context_neighbours=neighbours,
            )
        )

    gap_type: EvidenceGapType | None = None
    gap_explanation: str | None = None
    if not hits:
        gap_type, gap_explanation = classify_empty_result_gap(
            conn,
            request=request,
            coverage=coverage,
            cross_scope_statutory_excluded_count=cross_scope_statutory_excluded_count,
            boilerplate_suppressed_count=boilerplate_suppressed_count,
        )

    return RetrievalSearchResponse(
        company_id=request.company_id,
        parsed_query=parsed_query,
        hits=hits,
        evidence_gap_type=gap_type,
        evidence_gap_explanation=gap_explanation,
        retrieval_audit=RetrievalAudit(
            bm25_weights={
                "section_heading": BM25_WEIGHT_SECTION_HEADING,
                "verbatim_quote": BM25_WEIGHT_VERBATIM_QUOTE,
            },
            raw_fts_candidates_matched=len(raw_rows),
            cross_scope_statutory_excluded_count=cross_scope_statutory_excluded_count,
            boilerplate_suppressed_count=boilerplate_suppressed_count,
            duplicates_collapsed_count=duplicates_collapsed_count,
            total_eligible_hits_after_dedup=total_eligible,
            returned_hits_count=len(hits),
            exclude_boilerplate=request.exclude_boilerplate,
            deduplicate_exact_quotes=request.deduplicate_exact_quotes,
            context_window=request.context_window,
            context_window_disclaimer=CONTEXT_WINDOW_DISCLAIMER,
            suppressed_diagnostics=suppressed_diagnostics,
        ),
        corpus_coverage=coverage,
    )
