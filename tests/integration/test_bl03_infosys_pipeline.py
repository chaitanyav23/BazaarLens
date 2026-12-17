# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""BL-03 integration tests against the five verified Infosys primary PDFs from BL-01."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pymupdf
import pytest

from app.core.section_classification import BundledSectionRole
from app.db.connection import init_schema, open_connection
from app.db.repository import search_evidence_spans_fts
from app.extraction.pipeline import (
    ingest_and_extract_infosys_document,
    run_infosys_bl03_pipeline,
)
from app.ingestion.manifest import (
    INFOSYS_COMPANY_ID,
    load_infosys_manifest_documents,
)
from app.ingestion.triage import DocumentDisposition

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = REPO_ROOT / "data" / "samples" / "manifest.json"


@pytest.fixture(scope="module")
def infosys_pipeline_state(tmp_path_factory: pytest.TempPathFactory):
    """Run BL-03 pipeline once over all 5 verified Infosys PDFs into an isolated temp DB."""
    tmp_dir = tmp_path_factory.mktemp("bl03_infy_integration")
    db_file = tmp_dir / "bl03_infosys.sqlite3"
    conn = open_connection(db_file)
    init_schema(conn)
    report = run_infosys_bl03_pipeline(conn, REPO_ROOT, MANIFEST_PATH)
    yield conn, report, db_file
    conn.close()


def test_all_five_infosys_docs_processed_and_scanned_audit_quarantined(
    infosys_pipeline_state,
) -> None:
    conn, report, _ = infosys_pipeline_state
    assert report.documents_processed == 5
    assert report.documents_quarantined == 1
    assert report.documents_skipped_duplicate == 0
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []

    by_id = {dr.doc_id: dr for dr in report.document_reports}
    assert set(by_id.keys()) == {
        "INFY-Q2-FY27-OUTCOME",
        "INFY-Q1-FY27-OUTCOME",
        "INFY-Q1-FY27-AUDIT-UDIN",
        "INFY-Q4-FY26-OUTCOME",
        "INFY-FY26-AR",
    }

    # Scanned/OCR auditor UDIN duplicate must be quarantined with 0 persisted facts/spans
    audit_rep = by_id["INFY-Q1-FY27-AUDIT-UDIN"]
    assert audit_rep.ingestion_status == "FLAGGED_SCANNED"
    assert audit_rep.triage.disposition == DocumentDisposition.QUARANTINED_SCANNED
    assert len(audit_rep.triage.quarantined_pages) == 24
    assert audit_rep.persisted_fact_count == 0
    assert audit_rep.persisted_span_count == 0

    # Hybrid quarterly outcomes must preserve native statement pages while quarantining scanned pages
    q2_rep = by_id["INFY-Q2-FY27-OUTCOME"]
    assert q2_rep.ingestion_status == "EXTRACTED"
    assert q2_rep.triage.disposition == DocumentDisposition.HYBRID_PARTIAL_QUARANTINE
    assert len(q2_rep.triage.quarantined_pages) >= 20
    routed_q2 = {(s.page_number, s.accounting_standard, s.reporting_basis) for s in q2_rep.routed_statement_pages}
    assert routed_q2 == {
        (85, "IFRS_INR", "CONSOLIDATED"),
        (127, "IND_AS", "STANDALONE"),
        (162, "IND_AS", "CONSOLIDATED"),
    }


def test_q2_fy27_manually_verified_facts_consolidated_vs_standalone_and_no_calculations(
    infosys_pipeline_state,
) -> None:
    conn, _, _ = infosys_pipeline_state

    # Zero derived/calculated metrics permitted in BL-03
    assert conn.execute("SELECT COUNT(*) FROM calculated_metrics").fetchone()[0] == 0
    # Operating profit must never be misclassified as EBITDA_REPORTED
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM financial_facts WHERE metric_code = 'EBITDA_REPORTED'"
        ).fetchone()[0]
        == 0
    )

    rows = conn.execute(
        """
        SELECT reporting_basis, metric_code, reporting_period, raw_value_text,
               raw_unit, currency, canonical_value_inr, display_value_crores,
               source_metric_label, validation_status, es.page_number
        FROM financial_facts ff
        JOIN evidence_spans es ON es.span_id = ff.evidence_span_id
        WHERE ff.document_id = 'INFY-Q2-FY27-OUTCOME'
        """
    ).fetchall()
    fact_map = {
        (r["reporting_basis"], r["metric_code"], r["reporting_period"]): dict(r)
        for r in rows
    }

    # Manually visually verified Q2 FY27 Consolidated facts (p.162 Ind AS + p.85 IFRS-INR)
    expected_q2_consolidated = {
        ("CONSOLIDATED", "REVENUE", "FY2027-Q2"): ("49,244", "49244", 162),
        ("CONSOLIDATED", "REVENUE", "FY2026-Q2"): ("44,490", "44490", 162),
        ("CONSOLIDATED", "OPERATING_PROFIT_REPORTED", "FY2027-Q2"): ("10,330", "10330", 85),
        ("CONSOLIDATED", "OPERATING_PROFIT_REPORTED", "FY2026-Q2"): ("9,353", "9353", 85),
        ("CONSOLIDATED", "OTHER_INCOME", "FY2027-Q2"): ("848", "848", 162),
        ("CONSOLIDATED", "OTHER_INCOME", "FY2026-Q2"): ("982", "982", 162),
        ("CONSOLIDATED", "DEPRECIATION_AMORTISATION", "FY2027-Q2"): ("1,359", "1359", 162),
        ("CONSOLIDATED", "DEPRECIATION_AMORTISATION", "FY2026-Q2"): ("1,182", "1182", 162),
        ("CONSOLIDATED", "FINANCE_COSTS", "FY2027-Q2"): ("115", "115", 162),
        ("CONSOLIDATED", "FINANCE_COSTS", "FY2026-Q2"): ("106", "106", 162),
        ("CONSOLIDATED", "PBT_BEFORE_EXCEPTIONAL", "FY2027-Q2"): ("11,063", "11063", 162),
        ("CONSOLIDATED", "PBT_BEFORE_EXCEPTIONAL", "FY2026-Q2"): ("10,229", "10229", 162),
        ("CONSOLIDATED", "PAT", "FY2027-Q2"): ("7,838", "7838", 162),
        ("CONSOLIDATED", "PAT", "FY2026-Q2"): ("7,375", "7375", 162),
    }

    # Manually visually verified Q2 FY27 Standalone facts (p.127 Ind AS)
    expected_q2_standalone = {
        ("STANDALONE", "REVENUE", "FY2027-Q2"): ("40,719", "40719", 127),
        ("STANDALONE", "REVENUE", "FY2026-Q2"): ("36,907", "36907", 127),
        ("STANDALONE", "OTHER_INCOME", "FY2027-Q2"): ("1,702", "1702", 127),
        ("STANDALONE", "OTHER_INCOME", "FY2026-Q2"): ("2,268", "2268", 127),
        ("STANDALONE", "DEPRECIATION_AMORTISATION", "FY2027-Q2"): ("662", "662", 127),
        ("STANDALONE", "DEPRECIATION_AMORTISATION", "FY2026-Q2"): ("595", "595", 127),
        ("STANDALONE", "FINANCE_COSTS", "FY2027-Q2"): ("58", "58", 127),
        ("STANDALONE", "FINANCE_COSTS", "FY2026-Q2"): ("52", "52", 127),
        ("STANDALONE", "PBT_BEFORE_EXCEPTIONAL", "FY2027-Q2"): ("10,905", "10905", 127),
        ("STANDALONE", "PBT_BEFORE_EXCEPTIONAL", "FY2026-Q2"): ("10,469", "10469", 127),
        ("STANDALONE", "PAT", "FY2027-Q2"): ("7,893", "7893", 127),
        ("STANDALONE", "PAT", "FY2026-Q2"): ("7,759", "7759", 127),
    }

    for key, (raw_txt, cr_str, expected_page) in {
        **expected_q2_consolidated,
        **expected_q2_standalone,
    }.items():
        assert key in fact_map, f"Missing expected Q2 FY27 fact: {key}"
        row = fact_map[key]
        assert row["raw_value_text"] == raw_txt
        assert row["display_value_crores"] == cr_str
        assert row["raw_unit"] == "CRORES"
        assert row["currency"] == "INR"
        assert row["page_number"] == expected_page
        assert row["validation_status"] == "AUTO_VALIDATED"

    # Consolidated vs Standalone strictly separated (distinct revenues and page numbers)
    assert fact_map[("CONSOLIDATED", "REVENUE", "FY2027-Q2")]["display_value_crores"] == "49244"
    assert fact_map[("STANDALONE", "REVENUE", "FY2027-Q2")]["display_value_crores"] == "40719"


def test_bundled_commentary_section_roles_and_fts5_retrieval(
    infosys_pipeline_state,
) -> None:
    conn, _, _ = infosys_pipeline_state

    # All Q2 FY27 bundled sections share ONE parent source_documents row
    q2_roles = {
        r["section_role"]
        for r in conn.execute(
            "SELECT DISTINCT section_role FROM evidence_spans WHERE document_id = 'INFY-Q2-FY27-OUTCOME'"
        ).fetchall()
    }
    assert q2_roles == {
        "STATUTORY_FINANCIAL_STATEMENT",
        "BUNDLED_PRESS_RELEASE",
        "BUNDLED_FACT_SHEET",
    }

    # FY26 Annual Report includes ANNUAL_REPORT_MDA + STATUTORY_FINANCIAL_STATEMENT
    ar_roles = {
        r["section_role"]
        for r in conn.execute(
            "SELECT DISTINCT section_role FROM evidence_spans WHERE document_id = 'INFY-FY26-AR'"
        ).fetchall()
    }
    assert ar_roles == {"STATUTORY_FINANCIAL_STATEMENT", "ANNUAL_REPORT_MDA"}

    # Clean human-readable section headings (zero embedded [ROLE] prefixes)
    prefixed = conn.execute(
        "SELECT COUNT(*) FROM evidence_spans WHERE section_heading LIKE '[%]%'"
    ).fetchone()[0]
    assert prefixed == 0

    # FTS5 retrieval over bundled IFRS-INR press release finds Q2 FY27 Page 1 (p.25) guidance & CEO quote
    hits = search_evidence_spans_fts(
        conn,
        company_id=INFOSYS_COMPANY_ID,
        fts_query='"operating margin"',
        section_role=BundledSectionRole.BUNDLED_PRESS_RELEASE,
        limit=10,
    )
    assert len(hits) >= 1
    assert all(h["section_role"] == "BUNDLED_PRESS_RELEASE" for h in hits)
    assert any(
        h["document_id"] == "INFY-Q2-FY27-OUTCOME" and h["page_number"] == 25
        for h in hits
    ), "Expected Q2 FY27 IFRS-INR Press Release Page 1 (p.25) to be indexed as BUNDLED_PRESS_RELEASE"


def test_all_persisted_bounding_boxes_within_actual_pdf_page_dimensions(
    infosys_pipeline_state,
) -> None:
    conn, _, _ = infosys_pipeline_state
    docs = conn.execute(
        "SELECT document_id, storage_rel_path FROM source_documents WHERE ingestion_status = 'EXTRACTED'"
    ).fetchall()
    page_dims: dict[tuple[str, int], tuple[float, float]] = {}
    for d in docs:
        with pymupdf.open(REPO_ROOT / d["storage_rel_path"]) as pdf:
            for idx in range(len(pdf)):
                rect = pdf[idx].rect
                page_dims[(d["document_id"], idx + 1)] = (float(rect.width), float(rect.height))

    spans = conn.execute(
        "SELECT span_id, document_id, page_number, bbox_json FROM evidence_spans"
    ).fetchall()
    assert len(spans) > 100

    for sp in spans:
        assert sp["bbox_json"] is not None, f"Missing bbox on {sp['span_id']}"
        bbox = json.loads(sp["bbox_json"])
        assert len(bbox) == 4
        x0, y0, x1, y1 = bbox
        pw, ph = page_dims[(sp["document_id"], sp["page_number"])]
        assert 0.0 <= x0 < x1 <= pw + 0.01, f"Invalid X bbox {bbox} on {sp['span_id']} (w={pw})"
        assert 0.0 <= y0 < y1 <= ph + 0.01, f"Invalid Y bbox {bbox} on {sp['span_id']} (h={ph})"


def test_re_ingesting_same_infosys_pdf_is_prevented_as_duplicate(
    infosys_pipeline_state,
) -> None:
    conn, _, _ = infosys_pipeline_state
    before_docs = conn.execute("SELECT COUNT(*) FROM source_documents").fetchone()[0]
    before_spans = conn.execute("SELECT COUNT(*) FROM evidence_spans").fetchone()[0]
    before_facts = conn.execute("SELECT COUNT(*) FROM financial_facts").fetchone()[0]

    q2_mdoc = load_infosys_manifest_documents(MANIFEST_PATH)[0]
    dup_rep = ingest_and_extract_infosys_document(conn, REPO_ROOT, q2_mdoc)

    assert dup_rep.was_duplicate is True
    assert any(w.code == "DUPLICATE_DOCUMENT_SKIPPED" for w in dup_rep.warnings)
    assert conn.execute("SELECT COUNT(*) FROM source_documents").fetchone()[0] == before_docs
    assert conn.execute("SELECT COUNT(*) FROM evidence_spans").fetchone()[0] == before_spans
    assert conn.execute("SELECT COUNT(*) FROM financial_facts").fetchone()[0] == before_facts
