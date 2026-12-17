# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""PyMuPDF page-level hybrid PDF triage and scanned-page quarantine (BL-03).

Classifies every page individually so hybrid corporate PDFs (such as Infosys NSE
Board Meeting Outcome packages containing both wet-signed scanned pages with OCR
overlays and pure vector digital financial statements) quarantine scanned pages
explicitly while preserving all native digital statement and commentary pages.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import pymupdf

MIN_DIGITAL_CHARS = 50
FULL_PAGE_IMAGE_COVERAGE_THRESHOLD = 0.70
DOCUMENT_SCANNED_RATIO_THRESHOLD = 0.80


class PageQuality(StrEnum):
    NATIVE_DIGITAL = "NATIVE_DIGITAL"
    SCANNED_WITH_OCR_LAYER = "SCANNED_WITH_OCR_LAYER"
    SCANNED_IMAGE_ONLY = "SCANNED_IMAGE_ONLY"
    BLANK_OR_MINIMAL = "BLANK_OR_MINIMAL"


class DocumentDisposition(StrEnum):
    NATIVE_DIGITAL = "NATIVE_DIGITAL"
    HYBRID_PARTIAL_QUARANTINE = "HYBRID_PARTIAL_QUARANTINE"
    QUARANTINED_SCANNED = "QUARANTINED_SCANNED"


@dataclass(frozen=True)
class PageTriageRecord:
    page_number: int
    width_pts: float
    height_pts: float
    char_count: int
    image_count: int
    max_image_coverage: float
    has_ocr_overlay_font: bool
    page_quality: PageQuality
    quarantined: bool
    quarantine_reason: str | None = None


@dataclass(frozen=True)
class DocumentTriageReport:
    doc_id: str
    file_path: str
    page_count: int
    native_digital_pages: tuple[int, ...]
    scanned_ocr_pages: tuple[int, ...]
    scanned_image_only_pages: tuple[int, ...]
    blank_or_minimal_pages: tuple[int, ...]
    quarantined_pages: tuple[PageTriageRecord, ...]
    disposition: DocumentDisposition
    recommended_ingestion_status: str
    summary_note: str
    pages: tuple[PageTriageRecord, ...]


def _detect_ocr_overlay_font(page: pymupdf.Page) -> bool:
    for font_tuple in page.get_fonts():
        font_name = str(font_tuple[3] or "").lower()
        if "hidden" in font_name or "glyphless" in font_name or "ocr" in font_name:
            return True
    return False


def _compute_max_image_coverage(page: pymupdf.Page, image_count: int) -> float:
    if image_count == 0:
        return 0.0
    page_area = float(page.rect.width * page.rect.height)
    if page_area <= 0.0:
        return 0.0
    max_cov = 0.0
    for info in page.get_image_info(xrefs=False):
        bbox = info.get("bbox")
        if not bbox or len(bbox) != 4:
            continue
        width = max(0.0, float(bbox[2]) - float(bbox[0]))
        height = max(0.0, float(bbox[3]) - float(bbox[1]))
        cov = (width * height) / page_area
        if cov > max_cov:
            max_cov = cov
    return round(min(max_cov, 1.5), 4)


def triage_pdf_pages(pdf_path: Path, doc_id: str) -> DocumentTriageReport:
    """Inspect every page of a PDF via PyMuPDF and classify native vs. scanned pages."""
    page_records: list[PageTriageRecord] = []
    native_pages: list[int] = []
    scanned_ocr_pages: list[int] = []
    scanned_img_pages: list[int] = []
    blank_pages: list[int] = []
    quarantined: list[PageTriageRecord] = []

    with pymupdf.open(pdf_path) as doc:
        total_pages = len(doc)
        for idx in range(total_pages):
            page = doc[idx]
            pno = idx + 1
            text = (page.get_text("text") or "").strip()
            char_count = len(text)
            image_count = len(page.get_images(full=False))
            max_cov = _compute_max_image_coverage(page, image_count)
            has_ocr_font = (
                _detect_ocr_overlay_font(page)
                if max_cov >= FULL_PAGE_IMAGE_COVERAGE_THRESHOLD
                else False
            )

            if max_cov >= FULL_PAGE_IMAGE_COVERAGE_THRESHOLD:
                if char_count >= MIN_DIGITAL_CHARS:
                    quality = PageQuality.SCANNED_WITH_OCR_LAYER
                    reason = (
                        f"Full-page raster scan with embedded OCR layer "
                        f"(image_coverage={max_cov:.2f}, ocr_font={has_ocr_font}); "
                        f"quarantined to prevent OCR digit/symbol corruption."
                    )
                    scanned_ocr_pages.append(pno)
                else:
                    quality = PageQuality.SCANNED_IMAGE_ONLY
                    reason = (
                        f"Full-page scanned image without digital text layer "
                        f"(chars={char_count}, image_coverage={max_cov:.2f})."
                    )
                    scanned_img_pages.append(pno)
                rec = PageTriageRecord(
                    page_number=pno,
                    width_pts=round(float(page.rect.width), 2),
                    height_pts=round(float(page.rect.height), 2),
                    char_count=char_count,
                    image_count=image_count,
                    max_image_coverage=max_cov,
                    has_ocr_overlay_font=has_ocr_font,
                    page_quality=quality,
                    quarantined=True,
                    quarantine_reason=reason,
                )
                quarantined.append(rec)
            elif char_count < MIN_DIGITAL_CHARS:
                if image_count >= 1:
                    quality = PageQuality.SCANNED_IMAGE_ONLY
                    reason = (
                        f"Low extractable text ({char_count} chars) with embedded image(s) "
                        f"(images={image_count}); quarantined."
                    )
                    scanned_img_pages.append(pno)
                    rec = PageTriageRecord(
                        page_number=pno,
                        width_pts=round(float(page.rect.width), 2),
                        height_pts=round(float(page.rect.height), 2),
                        char_count=char_count,
                        image_count=image_count,
                        max_image_coverage=max_cov,
                        has_ocr_overlay_font=has_ocr_font,
                        page_quality=quality,
                        quarantined=True,
                        quarantine_reason=reason,
                    )
                    quarantined.append(rec)
                else:
                    quality = PageQuality.BLANK_OR_MINIMAL
                    blank_pages.append(pno)
                    rec = PageTriageRecord(
                        page_number=pno,
                        width_pts=round(float(page.rect.width), 2),
                        height_pts=round(float(page.rect.height), 2),
                        char_count=char_count,
                        image_count=image_count,
                        max_image_coverage=max_cov,
                        has_ocr_overlay_font=has_ocr_font,
                        page_quality=quality,
                        quarantined=False,
                        quarantine_reason=None,
                    )
            else:
                quality = PageQuality.NATIVE_DIGITAL
                native_pages.append(pno)
                rec = PageTriageRecord(
                    page_number=pno,
                    width_pts=round(float(page.rect.width), 2),
                    height_pts=round(float(page.rect.height), 2),
                    char_count=char_count,
                    image_count=image_count,
                    max_image_coverage=max_cov,
                    has_ocr_overlay_font=has_ocr_font,
                    page_quality=quality,
                    quarantined=False,
                    quarantine_reason=None,
                )
            page_records.append(rec)

    scanned_total = len(scanned_ocr_pages) + len(scanned_img_pages)
    scanned_ratio = (scanned_total / total_pages) if total_pages else 1.0

    # Document-level disposition: quarantine entire document only if overwhelmingly scanned
    # (e.g., >= 80% scanned pages and <= 2 native cover pages), otherwise preserve hybrid native pages.
    if total_pages == 0 or len(native_pages) == 0 or (
        scanned_ratio >= DOCUMENT_SCANNED_RATIO_THRESHOLD and len(native_pages) <= 2
    ):
        disposition = DocumentDisposition.QUARANTINED_SCANNED
        rec_status = "FLAGGED_SCANNED"
        summary = (
            f"Document quarantined: {scanned_total}/{total_pages} pages ({scanned_ratio:.0%}) "
            f"are scanned/OCR pages with only {len(native_pages)} native cover page(s)."
        )
    elif scanned_total > 0:
        disposition = DocumentDisposition.HYBRID_PARTIAL_QUARANTINE
        rec_status = "EXTRACTED"
        summary = (
            f"Hybrid PDF: {len(native_pages)}/{total_pages} native digital pages preserved; "
            f"{scanned_total} scanned/OCR pages individually quarantined."
        )
    else:
        disposition = DocumentDisposition.NATIVE_DIGITAL
        rec_status = "EXTRACTED"
        summary = f"Pure native digital PDF: {len(native_pages)}/{total_pages} native pages."

    return DocumentTriageReport(
        doc_id=doc_id,
        file_path=str(pdf_path),
        page_count=total_pages,
        native_digital_pages=tuple(native_pages),
        scanned_ocr_pages=tuple(scanned_ocr_pages),
        scanned_image_only_pages=tuple(scanned_img_pages),
        blank_or_minimal_pages=tuple(blank_pages),
        quarantined_pages=tuple(quarantined),
        disposition=disposition,
        recommended_ingestion_status=rec_status,
        summary_note=summary,
        pages=tuple(page_records),
    )
