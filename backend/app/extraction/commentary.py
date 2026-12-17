# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Bundled commentary extraction (IFRS-INR Press Release, Fact Sheet, AR MD&A) for BL-03.

Preserves exact verbatim wording, 1-indexed page numbers, validated bounding boxes,
dedicated section_role values, clean human-readable section_heading, and the single
original parent source_documents.document_id. Performs zero LLM synthesis.
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from app.core.section_classification import BundledSectionRole
from app.extraction.models import (
    ExtractedCommentarySpan,
    ExtractionWarning,
    RoutedCommentaryPage,
)

MIN_COMMENTARY_BLOCK_CHARS = 45

_BOILERPLATE_PATTERNS = (
    re.compile(r"^page\s+\d+\s+of\s+\d+$", re.IGNORECASE),
    re.compile(r"^www\.infosys\.com$", re.IGNORECASE),
    re.compile(r"^infosys\s+limited\s+[\u2013-]\s+press\s+release$", re.IGNORECASE),
    re.compile(r"^infosys\s+integrated\s+annual\s+report\s+2025-26$", re.IGNORECASE),
)


def _is_boilerplate(text: str) -> bool:
    cleaned = re.sub(r"\s+", " ", text.strip())
    if len(cleaned) < MIN_COMMENTARY_BLOCK_CHARS:
        return True
    return any(pat.match(cleaned) for pat in _BOILERPLATE_PATTERNS)


def _clamp_bbox(
    raw_bbox: tuple[float, float, float, float], width: float, height: float
) -> tuple[float, float, float, float] | None:
    x0 = max(0.0, min(float(raw_bbox[0]), width))
    y0 = max(0.0, min(float(raw_bbox[1]), height))
    x1 = max(0.0, min(float(raw_bbox[2]), width))
    y1 = max(0.0, min(float(raw_bbox[3]), height))
    if x1 <= x0 or y1 <= y0:
        return None
    return (round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2))


def extract_commentary_spans_from_pages(
    pdf_path: Path,
    doc_id: str,
    commentary_pages: tuple[RoutedCommentaryPage, ...],
) -> tuple[list[ExtractedCommentarySpan], list[ExtractionWarning]]:
    """Extract native-digital text blocks from routed Press Release, Fact Sheet, and MD&A pages."""
    spans: list[ExtractedCommentarySpan] = []
    warnings: list[ExtractionWarning] = []
    if not commentary_pages:
        return spans, warnings

    stale_header_warned = False
    with pymupdf.open(pdf_path) as doc:
        for routed in commentary_pages:
            page = doc[routed.page_number - 1]
            page_w = float(page.rect.width)
            page_h = float(page.rect.height)
            blocks = page.get_text("blocks", sort=True)

            # Warn once if Infosys Fact Sheet carries the known stale 'Fiscal 2023' margin header
            if (
                routed.section_role == BundledSectionRole.BUNDLED_FACT_SHEET
                and not stale_header_warned
                and "fiscal 2023" in (page.get_text("text") or "").lower()
            ):
                stale_header_warned = True
                warnings.append(
                    ExtractionWarning(
                        doc_id=doc_id,
                        page_number=routed.page_number,
                        code="STALE_FACTSHEET_RUNNING_HEADER",
                        message=(
                            "Infosys Fact Sheet template margin contains stale 'Fiscal 2023' "
                            "running text; preserved verbatim in spans while parent filing period "
                            "governs metadata."
                        ),
                    )
                )

            block_seq = 0
            for blk in blocks:
                # blk tuple: (x0, y0, x1, y1, text, block_no, block_type); block_type == 0 is text
                if len(blk) < 7 or int(blk[6]) != 0:
                    continue
                raw_text = str(blk[4]).strip()
                normalised_text = re.sub(r"[ \t]+", " ", raw_text)
                normalised_text = re.sub(r"\n{2,}", "\n", normalised_text).strip()
                if _is_boilerplate(normalised_text):
                    continue

                bbox = _clamp_bbox((blk[0], blk[1], blk[2], blk[3]), page_w, page_h)
                block_seq += 1
                span_kind = (
                    "TABLE_ROW"
                    if routed.section_role == BundledSectionRole.BUNDLED_FACT_SHEET
                    else "COMMENTARY_BLOCK"
                )
                span_id = (
                    f"spn_{doc_id.lower()}_{routed.section_role.value.lower()}_"
                    f"p{routed.page_number}_b{block_seq}"
                )
                spans.append(
                    ExtractedCommentarySpan(
                        span_id=span_id,
                        document_id=doc_id,
                        page_number=routed.page_number,
                        span_kind=span_kind,
                        section_role=routed.section_role,
                        section_heading=routed.section_heading,
                        verbatim_quote=normalised_text,
                        bbox=bbox,
                        extraction_method="pymupdf-blocks-v1",
                    )
                )

    return spans, warnings
