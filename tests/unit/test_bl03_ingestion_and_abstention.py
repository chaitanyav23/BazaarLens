# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""BL-03 unit tests for SHA-256 verification, scanned triage, duplicate prevention, and abstention."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pymupdf
import pytest

from app.db.connection import init_schema, open_connection
from app.extraction.financial_tables import extract_financial_facts_from_statement_page
from app.extraction.models import RoutedStatementPage
from app.ingestion.manifest import (
    ManifestIntegrityError,
    compute_file_sha256,
    load_infosys_manifest_documents,
    register_verified_document,
    verify_manifest_document,
)
from app.ingestion.triage import DocumentDisposition, PageQuality, triage_pdf_pages


def _create_native_pdf(path: Path, page_texts: list[str]) -> None:
    doc = pymupdf.open()
    for text in page_texts:
        page = doc.new_page(width=595, height=842)
        y = 50
        for line in text.splitlines():
            page.insert_text((45, y), line, fontsize=10)
            y += 14
    doc.save(path)
    doc.close()


def _create_image_only_pdf(path: Path, num_pages: int = 3) -> None:
    # Build a small solid raster image and stamp it covering 100% of each page
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 280), 0)
    pix.set_rect(pix.irect, (240, 240, 240))
    png_bytes = pix.tobytes("png")

    doc = pymupdf.open()
    for _ in range(num_pages):
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=png_bytes)
    doc.save(path)
    doc.close()


def _create_hybrid_pdf(path: Path) -> None:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 280), 0)
    pix.set_rect(pix.irect, (235, 235, 235))
    png_bytes = pix.tobytes("png")

    doc = pymupdf.open()
    # Page 1: Full-page raster image with overlaid OCR text
    p1 = doc.new_page(width=595, height=842)
    p1.insert_image(p1.rect, stream=png_bytes)
    p1.insert_text((50, 80), "Scanned OCR page text with more than fifty characters of sample OCR output.", fontsize=10)

    # Page 2: Clean native digital text page
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((50, 80), "Clean native digital financial statement page with zero raster scan images.", fontsize=10)
    doc.save(path)
    doc.close()


def test_sha256_mismatch_non_infosys_and_invalid_pdf_rejected(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    manifest_docs = load_infosys_manifest_documents(repo_root / "data" / "samples" / "manifest.json")
    assert len(manifest_docs) == 5
    assert all(d.nse_symbol == "INFY" for d in manifest_docs)

    sample = manifest_docs[0]

    # 1. Tampered expected SHA-256 must fail before processing
    bad_sha = replace(sample, sha256_checksum="0" * 64)
    with pytest.raises(ManifestIntegrityError, match="SHA-256 mismatch"):
        verify_manifest_document(repo_root, bad_sha)

    # 2. Non-Infosys company entry must be refused in BL-03
    non_infy = replace(sample, nse_symbol="LT")
    with pytest.raises(ManifestIntegrityError, match="restricted to Infosys"):
        verify_manifest_document(repo_root, non_infy)

    # 3. Non-PDF magic header must be rejected
    fake_file = tmp_path / "fake.pdf"
    fake_file.write_bytes(b"NOT_A_PDF_HEADER")
    fake_sha = compute_file_sha256(fake_file)
    fake_doc = replace(
        sample,
        local_rel_path=str(fake_file.name),
        file_size_bytes=fake_file.stat().st_size,
        sha256_checksum=fake_sha,
    )
    with pytest.raises(ManifestIntegrityError, match="%PDF-"):
        verify_manifest_document(tmp_path, fake_doc)


def test_triage_distinguishes_native_scanned_and_hybrid_pdfs(tmp_path: Path) -> None:
    native_pdf = tmp_path / "native.pdf"
    _create_native_pdf(
        native_pdf,
        ["Infosys Limited native digital quarterly statement page with ample text content."],
    )
    native_rep = triage_pdf_pages(native_pdf, "DOC-NATIVE")
    assert native_rep.disposition == DocumentDisposition.NATIVE_DIGITAL
    assert native_rep.recommended_ingestion_status == "EXTRACTED"
    assert native_rep.native_digital_pages == (1,)
    assert native_rep.quarantined_pages == ()

    scanned_pdf = tmp_path / "scanned.pdf"
    _create_image_only_pdf(scanned_pdf, num_pages=3)
    scanned_rep = triage_pdf_pages(scanned_pdf, "DOC-SCANNED")
    assert scanned_rep.disposition == DocumentDisposition.QUARANTINED_SCANNED
    assert scanned_rep.recommended_ingestion_status == "FLAGGED_SCANNED"
    assert len(scanned_rep.quarantined_pages) == 3
    assert all(q.page_quality == PageQuality.SCANNED_IMAGE_ONLY for q in scanned_rep.quarantined_pages)

    hybrid_pdf = tmp_path / "hybrid.pdf"
    _create_hybrid_pdf(hybrid_pdf)
    hybrid_rep = triage_pdf_pages(hybrid_pdf, "DOC-HYBRID")
    assert hybrid_rep.disposition == DocumentDisposition.HYBRID_PARTIAL_QUARANTINE
    assert hybrid_rep.recommended_ingestion_status == "EXTRACTED"
    assert hybrid_rep.scanned_ocr_pages == (1,)
    assert hybrid_rep.native_digital_pages == (2,)
    assert len(hybrid_rep.quarantined_pages) == 1
    assert hybrid_rep.quarantined_pages[0].page_number == 1


def test_duplicate_ingestion_prevented_by_sha256(tmp_path: Path) -> None:
    pdf_path = tmp_path / "dup.pdf"
    _create_native_pdf(pdf_path, ["Infosys Limited sample disclosure content for duplicate check."])
    sha = compute_file_sha256(pdf_path)

    repo_root = Path(__file__).resolve().parents[2]
    base_doc = load_infosys_manifest_documents(repo_root / "data" / "samples" / "manifest.json")[0]
    custom_doc = replace(
        base_doc,
        doc_id="INFY-SYNTH-DUP",
        local_rel_path="dup.pdf",
        file_size_bytes=pdf_path.stat().st_size,
        sha256_checksum=sha,
        page_count=1,
    )
    verified = verify_manifest_document(tmp_path, custom_doc)

    conn = open_connection(tmp_path / "dup_test.sqlite3")
    init_schema(conn)
    doc_id_1, dup_1 = register_verified_document(
        conn, verified, actual_page_count=1, ingestion_status="EXTRACTED"
    )
    doc_id_2, dup_2 = register_verified_document(
        conn, verified, actual_page_count=1, ingestion_status="EXTRACTED"
    )
    assert doc_id_1 == "INFY-SYNTH-DUP" and dup_1 is False
    assert doc_id_2 == "INFY-SYNTH-DUP" and dup_2 is True
    assert conn.execute("SELECT COUNT(*) FROM source_documents").fetchone()[0] == 1
    conn.close()


def test_table_extractor_abstains_on_non_inr_usd_or_missing_headers_or_ambiguous_cells(
    tmp_path: Path,
) -> None:
    # 1. USD / Dollars in millions page must abstain cleanly (zero facts)
    usd_pdf = tmp_path / "usd.pdf"
    _create_native_pdf(
        usd_pdf,
        [
            "Infosys Limited and subsidiaries\n"
            "(Dollars in millions except equity share data)\n"
            "Three months ended September 30,\n"
            "2026    2025\n"
            "Revenue from operations   5,145   4,950\n"
            "Profit for the period     800     750"
        ],
    )
    routed = RoutedStatementPage(
        page_number=1,
        statement_title="USD Statement",
        accounting_standard="IND_AS",
        reporting_basis="CONSOLIDATED",
    )
    facts_usd, warns_usd, _ = extract_financial_facts_from_statement_page(usd_pdf, "DOC-USD", routed)
    assert facts_usd == []
    assert any(w.code == "UNRECOGNISED_OR_NON_INR_UNIT" for w in warns_usd)

    # 2. Ambiguous double-token cell inside one column window must abstain rather than guess
    ambig_pdf = tmp_path / "ambig.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((45, 50), "(In ₹ crore)", fontsize=10)
    page.insert_text((280, 70), "Three months ended September 30,", fontsize=10)
    page.insert_text((300, 90), "2026", fontsize=10)
    page.insert_text((420, 90), "2025", fontsize=10)
    page.insert_text((45, 115), "Revenue from operations", fontsize=10)
    # Place TWO separate numeric tokens inside the 2026 column window!
    page.insert_text((288, 115), "49,244", fontsize=10)
    page.insert_text((326, 115), "99,999", fontsize=10)
    page.insert_text((415, 115), "44,490", fontsize=10)
    doc.save(ambig_pdf)
    doc.close()

    facts_ambig, _, unres_ambig = extract_financial_facts_from_statement_page(
        ambig_pdf, "DOC-AMBIG", routed
    )
    # Must abstain on ambiguous 2026 cell and record UnresolvedExtractionCase, while cleanly extracting unambiguous 2025 cell
    assert any("Ambiguous multiple tokens" in u.reason for u in unres_ambig)
    assert all(f.reporting_period != "FY2027-Q2" for f in facts_ambig)
    assert any(f.reporting_period == "FY2026-Q2" and f.raw_value_text == "44,490" for f in facts_ambig)
