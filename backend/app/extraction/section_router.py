# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Deterministic native-digital page router for Infosys filings (BL-03).

Operates strictly on pages classified as NATIVE_DIGITAL by triage.py, ensuring
quarantined scanned/OCR pages are never routed to financial table extraction.
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from app.core.section_classification import BundledSectionRole
from app.extraction.models import (
    PageRoutingResult,
    RoutedCommentaryPage,
    RoutedStatementPage,
)
from app.ingestion.triage import DocumentTriageReport, PageQuality


def _find_toc_mda_range(doc: pymupdf.Document) -> tuple[int, int] | None:
    """Locate Management's Discussion and Analysis page span from embedded PDF bookmarks."""
    toc = doc.get_toc()
    if not toc:
        return None
    for idx, item in enumerate(toc):
        level, title, start_page = int(item[0]), str(item[1]), int(item[2])
        norm_title = title.lower().replace("\u2019", "'")
        if "management" in norm_title and "discussion and analysis" in norm_title:
            end_page = len(doc)
            for nxt in toc[idx + 1 :]:
                nxt_level, nxt_page = int(nxt[0]), int(nxt[2])
                if nxt_level <= level and nxt_page > start_page:
                    end_page = nxt_page - 1
                    break
            return start_page, end_page
    return None


def route_infosys_document_pages(
    pdf_path: Path,
    triage: DocumentTriageReport,
    *,
    is_annual_report: bool = False,
) -> PageRoutingResult:
    """Identify target financial statement and commentary pages among NATIVE_DIGITAL pages."""
    native_set = set(triage.native_digital_pages)
    quarantined_set = {p.page_number for p in triage.quarantined_pages}

    statement_pages: list[RoutedStatementPage] = []
    commentary_pages: list[RoutedCommentaryPage] = []
    skipped_scanned_candidates: list[int] = []

    seen_statement_keys: set[tuple[str, str]] = set()

    with pymupdf.open(pdf_path) as doc:
        mda_range = _find_toc_mda_range(doc) if is_annual_report else None

        for p_idx in range(len(doc)):
            pno = p_idx + 1
            page = doc[p_idx]
            txt = page.get_text("text", sort=True) or ""
            low = txt.lower()
            head_snippet = "\n".join(txt.splitlines()[:12]).lower()

            if pno in quarantined_set:
                if any(
                    kw in low
                    for kw in (
                        "revenue from operations",
                        "statement of consolidated",
                        "statement of standalone",
                        "operating profit",
                    )
                ):
                    skipped_scanned_candidates.append(pno)
                continue

            if pno not in native_set:
                continue

            top_block = low[:1400]

            # 1. Bundled Fact Sheet pages (retain parent quarterly document_id)
            if "fact sheet" in top_block and "consolidated financial data" in top_block:
                page_match = re.search(r"page\s+\d+\s+of\s+\d+", top_block)
                suffix = f" ({page_match.group(0).title()})" if page_match else ""
                commentary_pages.append(
                    RoutedCommentaryPage(
                        page_number=pno,
                        section_role=BundledSectionRole.BUNDLED_FACT_SHEET,
                        section_heading=f"Fact Sheet — Consolidated Financial Data{suffix}",
                    )
                )
                continue

            # 2. Bundled IFRS-INR Press Release pages (skip IFRS-USD duplicate press release)
            # Note: Page 1 shadowed banner can extract as 'IFRSIFRS– INR– INR', so allow optional space before dash.
            if (
                re.search(r"ifrs\s*[\u2013-]\s*inr", low)
                and "press release" in low
                and not re.search(r"ifrs\s*[\u2013-]\s*usd", low)
            ):
                page_match = re.search(r"page\s+\d+\s+of\s+\d+", low)
                suffix = f" ({page_match.group(0).title()})" if page_match else ""
                commentary_pages.append(
                    RoutedCommentaryPage(
                        page_number=pno,
                        section_role=BundledSectionRole.BUNDLED_PRESS_RELEASE,
                        section_heading=f"IFRS – INR Press Release{suffix}",
                    )
                )
                continue

            # 3. Annual Report MD&A pages (ToC-bounded)
            if mda_range is not None and mda_range[0] <= pno <= mda_range[1]:
                commentary_pages.append(
                    RoutedCommentaryPage(
                        page_number=pno,
                        section_role=BundledSectionRole.ANNUAL_REPORT_MDA,
                        section_heading="Management's Discussion and Analysis",
                    )
                )
                continue

            # 4. Primary Statutory Financial Statement Pages (INR Crore only, never USD/millions)
            has_crore_unit = "crore" in top_block and "dollars in millions" not in top_block
            if not has_crore_unit:
                continue

            # 4a. IFRS-INR Consolidated Statement of Comprehensive Income (direct Operating profit)
            if (
                not is_annual_report
                and "consolidated statement of comprehensive income for the" in top_block
                and "operating profit" in low
                and "net profit" in low
                and "extracted from" not in top_block
                and ("IFRS_INR", "CONSOLIDATED") not in seen_statement_keys
            ):
                seen_statement_keys.add(("IFRS_INR", "CONSOLIDATED"))
                statement_pages.append(
                    RoutedStatementPage(
                        page_number=pno,
                        statement_title="Consolidated Statement of Comprehensive Income (IFRS – INR)",
                        accounting_standard="IFRS_INR",
                        reporting_basis="CONSOLIDATED",
                    )
                )
                continue

            # 4b. Ind AS Standalone Statement of Profit and Loss (Interim Condensed or Annual)
            standalone_phrase = (
                "standalone statement of profit and loss"
                if is_annual_report
                else "condensed standalone statement of profit and loss"
            )
            if (
                standalone_phrase in top_block
                and "revenue from operations" in low
                and ("profit for the period" in low or "profit for the year" in low)
                and ("IND_AS", "STANDALONE") not in seen_statement_keys
            ):
                seen_statement_keys.add(("IND_AS", "STANDALONE"))
                title = (
                    "Standalone Statement of Profit and Loss (Ind AS)"
                    if is_annual_report
                    else "Condensed Standalone Statement of Profit and Loss (Ind AS)"
                )
                statement_pages.append(
                    RoutedStatementPage(
                        page_number=pno,
                        statement_title=title,
                        accounting_standard="IND_AS",
                        reporting_basis="STANDALONE",
                    )
                )
                continue

            # 4c. Ind AS Consolidated Statement of Profit and Loss (Interim Condensed or Annual)
            consolidated_phrase = (
                "consolidated statement of profit and loss"
                if is_annual_report
                else "condensed consolidated statement of profit and loss"
            )
            if (
                consolidated_phrase in top_block
                and "revenue from operations" in low
                and ("profit for the period" in low or "profit for the year" in low)
                and ("IND_AS", "CONSOLIDATED") not in seen_statement_keys
            ):
                seen_statement_keys.add(("IND_AS", "CONSOLIDATED"))
                title = (
                    "Consolidated Statement of Profit and Loss (Ind AS)"
                    if is_annual_report
                    else "Condensed Consolidated Statement of Profit and Loss (Ind AS)"
                )
                statement_pages.append(
                    RoutedStatementPage(
                        page_number=pno,
                        statement_title=title,
                        accounting_standard="IND_AS",
                        reporting_basis="CONSOLIDATED",
                    )
                )
                continue

    return PageRoutingResult(
        statement_pages=tuple(statement_pages),
        commentary_pages=tuple(commentary_pages),
        skipped_scanned_candidate_pages=tuple(skipped_scanned_candidates),
    )
