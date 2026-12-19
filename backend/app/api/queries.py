# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Read-only SQLite query helpers and complete PDF-provenance hydration for T3 API."""

from __future__ import annotations

import json
import sqlite3
from typing import Any
from urllib.parse import quote

from app.db.repository import get_research_run, list_research_runs


def _parse_bbox(raw_bbox_json: str | None) -> list[float] | None:
    if not raw_bbox_json:
        return None
    try:
        parsed = json.loads(raw_bbox_json)
        if isinstance(parsed, list) and len(parsed) == 4:
            vals = [float(v) for v in parsed]
            if vals[2] > vals[0] and vals[3] > vals[1]:
                return vals
    except (ValueError, TypeError, json.JSONDecodeError):
        return None
    return None


def _build_pdf_reference(
    *,
    document_id: str,
    original_filename: str,
    page_number: int,
    page_count: int,
    section_role: str | None,
    section_heading: str | None,
    verbatim_quote: str | None,
    bbox_json: str | None,
    label: str,
    source_organisation: str | None,
    source_url: str | None,
    published_at: str | None,
    document_lifecycle_status: str,
) -> dict[str, Any]:
    bbox = _parse_bbox(bbox_json)
    bbox_query = f"?bbox={quote(','.join(f'{v:.2f}' for v in bbox))}" if bbox else ""
    return {
        "document_id": document_id,
        "original_filename": original_filename,
        "page_number": int(page_number),
        "page_count": int(page_count),
        "section_role": section_role,
        "section_heading": section_heading,
        "verbatim_quote": verbatim_quote,
        "bbox": bbox,
        "label": label,
        "source_organisation": source_organisation,
        "source_url": source_url,
        "published_at": published_at,
        "document_lifecycle_status": document_lifecycle_status,
        "pdf_url": f"/api/v1/documents/{quote(document_id)}/pdf#page={int(page_number)}",
        "page_render_url": f"/api/v1/documents/{quote(document_id)}/pages/{int(page_number)}/render{bbox_query}",
    }


def list_companies(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            company_id, legal_name, nse_symbol, bse_scrip_code, isin,
            sector, fy_end_month, default_reporting_basis
        FROM companies
        ORDER BY legal_name ASC, company_id ASC
        """
    ).fetchall()

    results: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        cid = item["company_id"]
        doc_stats = conn.execute(
            """
            SELECT
                SUM(CASE WHEN ingestion_status = 'EXTRACTED' AND lifecycle_status = 'ACTIVE' THEN 1 ELSE 0 END) AS extracted_cnt,
                SUM(CASE WHEN ingestion_status = 'FLAGGED_SCANNED' THEN 1 ELSE 0 END) AS quarantined_cnt
            FROM source_documents
            WHERE company_id = ?
            """,
            (cid,),
        ).fetchone()
        period_rows = conn.execute(
            """
            SELECT DISTINCT reporting_period
            FROM financial_facts
            WHERE company_id = ?
            ORDER BY reporting_period DESC
            """,
            (cid,),
        ).fetchall()
        item["extracted_documents_count"] = int((doc_stats["extracted_cnt"] or 0) if doc_stats else 0)
        item["quarantined_documents_count"] = int((doc_stats["quarantined_cnt"] or 0) if doc_stats else 0)
        item["available_periods"] = [str(p["reporting_period"]) for p in period_rows]
        results.append(item)
    return results


def get_company(conn: sqlite3.Connection, company_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT
            company_id, legal_name, nse_symbol, bse_scrip_code, isin,
            sector, fy_end_month, default_reporting_basis
        FROM companies
        WHERE company_id = ?
        """,
        (company_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def list_source_documents(conn: sqlite3.Connection, company_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            document_id, company_id, source_organisation, source_url,
            original_filename, document_type, published_at,
            financial_year, reporting_period, reporting_basis_scope,
            document_version, page_count, ingestion_status, lifecycle_status
        FROM source_documents
        WHERE company_id = ?
        ORDER BY published_at DESC, document_id ASC
        """,
        (company_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_source_document(conn: sqlite3.Connection, document_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT
            document_id, company_id, source_organisation, source_url,
            original_filename, document_type, published_at,
            financial_year, reporting_period, reporting_basis_scope,
            document_version, sha256_hash, storage_rel_path,
            page_count, ingestion_status, lifecycle_status
        FROM source_documents
        WHERE document_id = ?
        """,
        (document_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def list_research_runs_with_counts(
    conn: sqlite3.Connection,
    *,
    company_id: str,
    reporting_basis: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[dict[str, Any]]:
    runs = list_research_runs(
        conn,
        company_id=company_id,
        reporting_basis=reporting_basis,
        limit=limit,
        offset=offset,
    )
    for run in runs:
        cnt = conn.execute(
            "SELECT COUNT(*) FROM generated_claims WHERE run_id = ?",
            (run["run_id"],),
        ).fetchone()[0]
        run["claims_count"] = int(cnt)
    return runs


def hydrate_research_run_detail(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    company_id: str | None = None,
) -> dict[str, Any] | None:
    """Hydrate a persisted research run with complete PDF/page/bbox provenance for every anchor."""
    base = get_research_run(conn, run_id=run_id, company_id=company_id)
    if base is None:
        return None

    run_company_id = base["company_id"]
    doc_stats = conn.execute(
        """
        SELECT
            COUNT(*) AS total_cnt,
            SUM(CASE WHEN ingestion_status = 'EXTRACTED' AND lifecycle_status = 'ACTIVE' THEN 1 ELSE 0 END) AS extracted_cnt,
            SUM(CASE WHEN ingestion_status = 'FLAGGED_SCANNED' THEN 1 ELSE 0 END) AS quarantined_cnt
        FROM source_documents
        WHERE company_id = ?
        """,
        (run_company_id,),
    ).fetchone()
    period_rows = conn.execute(
        """
        SELECT DISTINCT reporting_period
        FROM financial_facts
        WHERE company_id = ?
        ORDER BY reporting_period DESC
        """,
        (run_company_id,),
    ).fetchall()

    passed_cnt = 0
    downgraded_cnt = 0
    rejected_cnt = 0
    hydrated_claims: list[dict[str, Any]] = []

    for claim in base["claims"]:
        status = claim["deterministic_check_status"]
        if status == "DETERMINISTIC_CHECKS_PASSED":
            passed_cnt += 1
        elif status == "REJECTED_POLICY_VIOLATION":
            rejected_cnt += 1
        else:
            downgraded_cnt += 1

        hydrated_links: list[dict[str, Any]] = []
        for link in claim["evidence_links"]:
            pdf_refs: list[dict[str, Any]] = []
            fact_detail: dict[str, Any] | None = None
            calc_detail: dict[str, Any] | None = None
            anchor_type = "EVIDENCE_SPAN"

            if link["span_id"] is not None:
                anchor_type = "EVIDENCE_SPAN"
                srow = conn.execute(
                    """
                    SELECT
                        es.span_id, es.document_id, es.page_number, es.section_role,
                        es.section_heading, es.verbatim_quote, es.bbox_json,
                        sd.original_filename, sd.page_count, sd.source_organisation,
                        sd.source_url, sd.published_at, sd.lifecycle_status AS doc_lifecycle
                    FROM evidence_spans AS es
                    JOIN source_documents AS sd
                      ON sd.document_id = es.document_id
                     AND sd.company_id = es.company_id
                    WHERE es.span_id = ? AND es.company_id = ?
                    """,
                    (link["span_id"], link["company_id"]),
                ).fetchone()
                if srow is not None:
                    pdf_refs.append(
                        _build_pdf_reference(
                            document_id=srow["document_id"],
                            original_filename=srow["original_filename"],
                            page_number=srow["page_number"],
                            page_count=srow["page_count"],
                            section_role=srow["section_role"],
                            section_heading=srow["section_heading"],
                            verbatim_quote=srow["verbatim_quote"],
                            bbox_json=srow["bbox_json"],
                            label=f"{srow['section_role']} — p.{srow['page_number']}",
                            source_organisation=srow["source_organisation"],
                            source_url=srow["source_url"],
                            published_at=srow["published_at"],
                            document_lifecycle_status=srow["doc_lifecycle"],
                        )
                    )

            elif link["fact_id"] is not None:
                anchor_type = "FINANCIAL_FACT"
                frow = conn.execute(
                    """
                    SELECT
                        ff.fact_id, ff.metric_code, ff.source_metric_label,
                        ff.reporting_period, ff.accounting_standard, ff.reporting_basis,
                        ff.raw_value_text, ff.raw_unit, ff.display_value_crores,
                        ff.validation_status, ff.document_id, ff.evidence_span_id,
                        es.page_number, es.section_role, es.section_heading,
                        es.verbatim_quote, es.bbox_json,
                        sd.original_filename, sd.page_count, sd.source_organisation,
                        sd.source_url, sd.published_at, sd.lifecycle_status AS doc_lifecycle
                    FROM financial_facts AS ff
                    JOIN evidence_spans AS es
                      ON es.span_id = ff.evidence_span_id
                     AND es.company_id = ff.company_id
                    JOIN source_documents AS sd
                      ON sd.document_id = ff.document_id
                     AND sd.company_id = ff.company_id
                    WHERE ff.fact_id = ? AND ff.company_id = ?
                    """,
                    (link["fact_id"], link["company_id"]),
                ).fetchone()
                if frow is not None:
                    fact_detail = {
                        "fact_id": frow["fact_id"],
                        "metric_code": frow["metric_code"],
                        "source_metric_label": frow["source_metric_label"],
                        "reporting_period": frow["reporting_period"],
                        "accounting_standard": frow["accounting_standard"],
                        "reporting_basis": frow["reporting_basis"],
                        "raw_value_text": frow["raw_value_text"],
                        "raw_unit": frow["raw_unit"],
                        "display_value_crores": frow["display_value_crores"],
                        "validation_status": frow["validation_status"],
                    }
                    pdf_refs.append(
                        _build_pdf_reference(
                            document_id=frow["document_id"],
                            original_filename=frow["original_filename"],
                            page_number=frow["page_number"],
                            page_count=frow["page_count"],
                            section_role=frow["section_role"],
                            section_heading=frow["section_heading"],
                            verbatim_quote=frow["verbatim_quote"],
                            bbox_json=frow["bbox_json"],
                            label=(
                                f"{frow['metric_code']} ({frow['reporting_period']}, "
                                f"{frow['accounting_standard']}) — {frow['display_value_crores']} Cr"
                            ),
                            source_organisation=frow["source_organisation"],
                            source_url=frow["source_url"],
                            published_at=frow["published_at"],
                            document_lifecycle_status=frow["doc_lifecycle"],
                        )
                    )

            elif link["calc_id"] is not None:
                anchor_type = "CALCULATED_METRIC"
                crow = conn.execute(
                    """
                    SELECT
                        calc_id, calc_metric_code, formula_lineage_id, formula_version,
                        calc_revision, lifecycle_status, accounting_basis,
                        reporting_period, comparison_period, formula_expression,
                        metric_definition_note, computation_status, output_value, output_unit
                    FROM calculated_metrics
                    WHERE calc_id = ? AND company_id = ?
                    """,
                    (link["calc_id"], link["company_id"]),
                ).fetchone()
                if crow is not None:
                    inp_rows = conn.execute(
                        """
                        SELECT
                            cmi.input_role, ff.fact_id, ff.metric_code,
                            ff.reporting_period, ff.accounting_standard,
                            ff.display_value_crores, ff.document_id,
                            es.page_number, es.section_role, es.section_heading,
                            es.verbatim_quote, es.bbox_json,
                            sd.original_filename, sd.page_count, sd.source_organisation,
                            sd.source_url, sd.published_at, sd.lifecycle_status AS doc_lifecycle
                        FROM calculated_metric_inputs AS cmi
                        JOIN financial_facts AS ff
                          ON ff.fact_id = cmi.fact_id
                         AND ff.company_id = cmi.company_id
                        JOIN evidence_spans AS es
                          ON es.span_id = ff.evidence_span_id
                         AND es.company_id = ff.company_id
                        JOIN source_documents AS sd
                          ON sd.document_id = ff.document_id
                         AND sd.company_id = ff.company_id
                        WHERE cmi.calc_id = ? AND cmi.company_id = ?
                        ORDER BY cmi.input_role ASC, ff.fact_id ASC
                        """,
                        (link["calc_id"], link["company_id"]),
                    ).fetchall()

                    inputs_payload: list[dict[str, Any]] = []
                    for irow in inp_rows:
                        inputs_payload.append(
                            {
                                "input_role": irow["input_role"],
                                "fact_id": irow["fact_id"],
                                "metric_code": irow["metric_code"],
                                "reporting_period": irow["reporting_period"],
                                "accounting_standard": irow["accounting_standard"],
                                "display_value_crores": irow["display_value_crores"],
                                "document_id": irow["document_id"],
                                "original_filename": irow["original_filename"],
                                "page_number": int(irow["page_number"]),
                            }
                        )
                        pdf_refs.append(
                            _build_pdf_reference(
                                document_id=irow["document_id"],
                                original_filename=irow["original_filename"],
                                page_number=irow["page_number"],
                                page_count=irow["page_count"],
                                section_role=irow["section_role"],
                                section_heading=irow["section_heading"],
                                verbatim_quote=irow["verbatim_quote"],
                                bbox_json=irow["bbox_json"],
                                label=(
                                    f"Input {irow['input_role']}: {irow['metric_code']} "
                                    f"({irow['reporting_period']}, {irow['display_value_crores']} Cr)"
                                ),
                                source_organisation=irow["source_organisation"],
                                source_url=irow["source_url"],
                                published_at=irow["published_at"],
                                document_lifecycle_status=irow["doc_lifecycle"],
                            )
                        )

                    calc_detail = {
                        **dict(crow),
                        "inputs": inputs_payload,
                    }

            hydrated_links.append(
                {
                    "link_id": link["link_id"],
                    "anchor_type": anchor_type,
                    "support_role": link["support_role"],
                    "basis_match_status": link["basis_match_status"],
                    "span_id": link["span_id"],
                    "fact_id": link["fact_id"],
                    "calc_id": link["calc_id"],
                    "fact_detail": fact_detail,
                    "calculation_detail": calc_detail,
                    "pdf_references": pdf_refs,
                }
            )

        hydrated_claims.append(
            {
                "claim_id": claim["claim_id"],
                "brief_section": claim["brief_section"],
                "display_order": claim["display_order"],
                "epistemic_class": claim["epistemic_class"],
                "fact_attribution_kind": claim["fact_attribution_kind"],
                "narrative_verdict": claim["narrative_verdict"],
                "verdict_provenance": claim["verdict_provenance"],
                "claim_text": claim["claim_text"],
                "deterministic_check_status": claim["deterministic_check_status"],
                "semantic_review_status": claim["semantic_review_status"],
                "referenced_numbers": claim["referenced_numbers"],
                "evidence_gap_type": claim["evidence_gap_type"],
                "verification_notes": claim["verification_notes"],
                "evidence_links": hydrated_links,
            }
        )

    return {
        "run_id": base["run_id"],
        "company_id": base["company_id"],
        "reporting_basis": base["reporting_basis"],
        "focus_period": base["focus_period"],
        "query_text": base["query_text"],
        "execution_mode": base["execution_mode"],
        "prompt_version": base["prompt_version"],
        "selected_doc_ids": base["selected_doc_ids"],
        "llm_provider": base["llm_provider"],
        "llm_model_id": base["llm_model_id"],
        "run_status": base["run_status"],
        "input_tokens": base["input_tokens"],
        "output_tokens": base["output_tokens"],
        "latency_ms": base["latency_ms"],
        "error_summary": base["error_summary"],
        "created_at": base["created_at"],
        "counts": {
            "total": len(hydrated_claims),
            "passed": passed_cnt,
            "downgraded": downgraded_cnt,
            "rejected_policy": rejected_cnt,
        },
        "corpus_coverage": {
            "total_registered_documents": int((doc_stats["total_cnt"] or 0) if doc_stats else 0),
            "extracted_documents_count": int((doc_stats["extracted_cnt"] or 0) if doc_stats else 0),
            "quarantined_documents_count": int((doc_stats["quarantined_cnt"] or 0) if doc_stats else 0),
            "covered_reporting_periods": [str(p["reporting_period"]) for p in period_rows],
        },
        "claims": hydrated_claims,
    }
