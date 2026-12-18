# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""End-to-end Infosys BL-03 ingestion, triage, extraction, and provenance persistence pipeline."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.core.section_classification import BundledSectionRole, DocumentType
from app.db.repository import (
    insert_classified_evidence_span,
    insert_financial_fact_with_unit_normalisation,
)
from app.extraction.commentary import extract_commentary_spans_from_pages
from app.extraction.financial_tables import extract_financial_facts_from_statement_page
from app.extraction.models import (
    DocumentExtractionReport,
    ExtractedCommentarySpan,
    ExtractedFactRecord,
    ExtractionWarning,
    InfosysCorpusExtractionReport,
    RoutedStatementPage,
)
from app.extraction.section_router import route_infosys_document_pages
from app.ingestion.manifest import (
    INFOSYS_COMPANY_ID,
    ManifestDocument,
    find_existing_document_by_sha256,
    load_infosys_manifest_documents,
    register_verified_document,
    verify_manifest_document,
)
from app.ingestion.triage import DocumentDisposition, triage_pdf_pages


def _duplicate_document_report(
    doc_id: str,
    verified_sha256: str,
    recommended_status: str,
    triage: object,
) -> DocumentExtractionReport:
    report = DocumentExtractionReport(
        doc_id=doc_id,
        was_duplicate=True,
        ingestion_status=recommended_status,
        triage=triage,  # type: ignore[arg-type]
    )
    report.warnings.append(
        ExtractionWarning(
            doc_id=doc_id,
            page_number=None,
            code="DUPLICATE_DOCUMENT_SKIPPED",
            message=(
                f"Document with SHA-256 {verified_sha256[:12]}... "
                f"already ingested as {doc_id!r}; skipped duplicate extraction."
            ),
        )
    )
    return report


def ingest_and_extract_infosys_document(
    conn: sqlite3.Connection,
    repo_root: Path,
    manifest_doc: ManifestDocument,
) -> DocumentExtractionReport:
    """Verify SHA-256, triage pages, extract tables & commentary, and persist atomically to SQLite."""
    verified = verify_manifest_document(repo_root, manifest_doc)
    triage = triage_pdf_pages(verified.absolute_path, manifest_doc.doc_id)

    existing = find_existing_document_by_sha256(conn, verified.verified_sha256)
    if existing is not None:
        return _duplicate_document_report(
            str(existing["document_id"]),
            verified.verified_sha256,
            triage.recommended_ingestion_status,
            triage,
        )

    is_quarantined = triage.disposition == DocumentDisposition.QUARANTINED_SCANNED
    routed_statement_pages: list[RoutedStatementPage] = []
    routed_commentary_pages = []
    extracted_facts_by_stmt: list[tuple[RoutedStatementPage, list[ExtractedFactRecord]]] = []
    extracted_commentary_spans: list[ExtractedCommentarySpan] = []
    pre_warnings: list[ExtractionWarning] = []
    unresolved_cases = []

    if is_quarantined:
        pre_warnings.append(
            ExtractionWarning(
                doc_id=manifest_doc.doc_id,
                page_number=None,
                code="DOCUMENT_QUARANTINED_SCANNED",
                message=triage.summary_note,
            )
        )
    else:
        # Execute read-only PDF routing and extraction outside SQLite write locks
        is_ar = manifest_doc.canonical_document_type == DocumentType.ANNUAL_REPORT_SECTION
        routing = route_infosys_document_pages(
            verified.absolute_path,
            triage,
            is_annual_report=is_ar,
        )
        routed_statement_pages.extend(routing.statement_pages)
        routed_commentary_pages.extend(routing.commentary_pages)

        if routing.skipped_scanned_candidate_pages:
            pre_warnings.append(
                ExtractionWarning(
                    doc_id=manifest_doc.doc_id,
                    page_number=routing.skipped_scanned_candidate_pages[0],
                    code="SCANNED_FINANCIAL_PAGES_QUARANTINED",
                    message=(
                        f"Quarantined {len(routing.skipped_scanned_candidate_pages)} scanned/OCR "
                        f"financial candidate pages ({list(routing.skipped_scanned_candidate_pages)}) "
                        f"and routed extraction to pure native-digital statement pages."
                    ),
                )
            )

        for stmt_page in routing.statement_pages:
            facts, page_warnings, page_unresolved = extract_financial_facts_from_statement_page(
                verified.absolute_path, manifest_doc.doc_id, stmt_page
            )
            pre_warnings.extend(page_warnings)
            unresolved_cases.extend(page_unresolved)
            extracted_facts_by_stmt.append((stmt_page, facts))

        commentary_spans, comm_warnings = extract_commentary_spans_from_pages(
            verified.absolute_path, manifest_doc.doc_id, routing.commentary_pages
        )
        pre_warnings.extend(comm_warnings)
        extracted_commentary_spans.extend(commentary_spans)

    started_tx = False
    savepoint_name: str | None = None
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE;")
        started_tx = True
    else:
        savepoint_name = f"sp_bl03_doc_{uuid.uuid4().hex[:12]}"
        conn.execute(f"SAVEPOINT {savepoint_name};")

    try:
        doc_id, was_duplicate = register_verified_document(
            conn,
            verified,
            actual_page_count=triage.page_count,
            ingestion_status=triage.recommended_ingestion_status,
            status_notes=triage.summary_note,
        )
        if was_duplicate:
            if started_tx:
                conn.execute("COMMIT;")
            else:
                conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
            return _duplicate_document_report(
                doc_id,
                verified.verified_sha256,
                triage.recommended_ingestion_status,
                triage,
            )

        report = DocumentExtractionReport(
            doc_id=doc_id,
            was_duplicate=False,
            ingestion_status=triage.recommended_ingestion_status,
            triage=triage,
        )
        report.routed_statement_pages.extend(routed_statement_pages)
        report.routed_commentary_pages.extend(routed_commentary_pages)
        report.warnings.extend(pre_warnings)
        report.unresolved_cases.extend(unresolved_cases)

        if not is_quarantined:
            now_utc = datetime.now(timezone.utc).isoformat()
            inserted_span_ids: set[str] = set()

            # 1. Persist financial statement facts and statutory evidence spans
            for stmt_page, facts in extracted_facts_by_stmt:
                report.extracted_facts.extend(facts)
                for fact in facts:
                    if fact.span_id not in inserted_span_ids:
                        insert_classified_evidence_span(
                            conn,
                            span_id=fact.span_id,
                            company_id=INFOSYS_COMPANY_ID,
                            document_id=doc_id,
                            page_number=fact.page_number,
                            span_kind="TABLE_ROW",
                            section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
                            section_heading=stmt_page.statement_title,
                            verbatim_quote=fact.verbatim_row_quote,
                            extraction_method=fact.extraction_method,
                            created_at=now_utc,
                            bbox_json=json.dumps(list(fact.bbox)) if fact.bbox else None,
                            table_row_idx=fact.table_row_idx,
                            table_col_idx=fact.table_col_idx,
                        )
                        inserted_span_ids.add(fact.span_id)
                        report.persisted_span_count += 1

                    insert_financial_fact_with_unit_normalisation(
                        conn,
                        fact_id=fact.fact_id,
                        company_id=INFOSYS_COMPANY_ID,
                        document_id=doc_id,
                        evidence_span_id=fact.span_id,
                        metric_code=fact.metric_code,
                        source_metric_label=fact.source_metric_label,
                        reporting_basis=fact.reporting_basis,
                        accounting_standard=fact.accounting_standard,
                        financial_year=fact.financial_year,
                        reporting_period=fact.reporting_period,
                        period_type=fact.period_type,
                        period_end=fact.period_end,
                        raw_value_text=fact.raw_value_text,
                        raw_unit=fact.raw_unit,
                        currency=fact.currency,
                        extraction_method=fact.extraction_method,
                        validation_status=fact.validation_status,
                        validation_notes=fact.validation_notes,
                        created_at=now_utc,
                    )
                    report.persisted_fact_count += 1

            # 2. Persist bundled Press Release, Fact Sheet, and AR MD&A commentary spans
            report.extracted_commentary_spans.extend(extracted_commentary_spans)
            for cspan in extracted_commentary_spans:
                if cspan.span_id in inserted_span_ids:
                    continue
                insert_classified_evidence_span(
                    conn,
                    span_id=cspan.span_id,
                    company_id=INFOSYS_COMPANY_ID,
                    document_id=doc_id,
                    page_number=cspan.page_number,
                    span_kind=cspan.span_kind,
                    section_role=cspan.section_role,
                    section_heading=cspan.section_heading,
                    verbatim_quote=cspan.verbatim_quote,
                    extraction_method=cspan.extraction_method,
                    created_at=now_utc,
                    bbox_json=json.dumps(list(cspan.bbox)) if cspan.bbox else None,
                )
                inserted_span_ids.add(cspan.span_id)
                report.persisted_span_count += 1

        if started_tx:
            conn.execute("COMMIT;")
        else:
            conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
        return report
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
                f"Cleanup warning: failed to roll back BL-03 extraction persistence: {cleanup_exc!r}"
            )
        raise


def run_infosys_bl03_pipeline(
    conn: sqlite3.Connection,
    repo_root: Path,
    manifest_path: Path | None = None,
) -> InfosysCorpusExtractionReport:
    """Run BL-03 ingestion and extraction strictly over the 5 verified Infosys PDFs."""
    mpath = manifest_path or (repo_root / "data" / "samples" / "manifest.json")
    infy_docs = load_infosys_manifest_documents(mpath)

    doc_reports: list[DocumentExtractionReport] = []
    quarantined = 0
    duplicates = 0
    total_spans = 0
    total_facts = 0

    for mdoc in infy_docs:
        rep = ingest_and_extract_infosys_document(conn, repo_root, mdoc)
        doc_reports.append(rep)
        if rep.was_duplicate:
            duplicates += 1
        elif rep.ingestion_status == "FLAGGED_SCANNED":
            quarantined += 1
        total_spans += rep.persisted_span_count
        total_facts += rep.persisted_fact_count

    return InfosysCorpusExtractionReport(
        documents_processed=len(doc_reports),
        documents_quarantined=quarantined,
        documents_skipped_duplicate=duplicates,
        total_persisted_spans=total_spans,
        total_persisted_facts=total_facts,
        document_reports=doc_reports,
    )
