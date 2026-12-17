# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Section-level content classification for primary and bundled disclosures (BL-02.1).

Infosys NSE Board Meeting Outcome PDFs bundle statutory financial statements,
native-digital IFRS-INR press releases, and fact sheets inside a single official
PDF filing. Per Founder Decisions (BL-02 / BL-02.1):
- Original source-document identity (`document_id`, `sha256_hash`, `source_url`)
  is preserved as a single `source_documents` record (`QUARTERLY_FINANCIAL_RESULTS`).
- Artificial standalone child documents are prohibited.
- Section classification is stored in the dedicated constrained column
  `evidence_spans.section_role` (with explicit `'UNCLASSIFIED'` default).
- `evidence_spans.section_heading` stores the clean human-readable heading only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum


class DocumentType(StrEnum):
    QUARTERLY_FINANCIAL_RESULTS = "QUARTERLY_FINANCIAL_RESULTS"
    INVESTOR_PRESENTATION = "INVESTOR_PRESENTATION"
    ANNUAL_REPORT_SECTION = "ANNUAL_REPORT_SECTION"


class SpanKind(StrEnum):
    TABLE_CELL = "TABLE_CELL"
    TABLE_ROW = "TABLE_ROW"
    COMMENTARY_BLOCK = "COMMENTARY_BLOCK"
    FOOTNOTE = "FOOTNOTE"


class BundledSectionRole(StrEnum):
    STATUTORY_FINANCIAL_STATEMENT = "STATUTORY_FINANCIAL_STATEMENT"
    BUNDLED_PRESS_RELEASE = "BUNDLED_PRESS_RELEASE"
    BUNDLED_FACT_SHEET = "BUNDLED_FACT_SHEET"
    PRESENTATION_SLIDE = "PRESENTATION_SLIDE"
    ANNUAL_REPORT_MDA = "ANNUAL_REPORT_MDA"
    FOOTNOTE_OR_NOTE = "FOOTNOTE_OR_NOTE"
    UNCLASSIFIED = "UNCLASSIFIED"


ALLOWED_SECTIONS_BY_DOCUMENT_TYPE: dict[DocumentType, frozenset[BundledSectionRole]] = {
    DocumentType.QUARTERLY_FINANCIAL_RESULTS: frozenset(
        {
            BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
            BundledSectionRole.BUNDLED_PRESS_RELEASE,
            BundledSectionRole.BUNDLED_FACT_SHEET,
            BundledSectionRole.FOOTNOTE_OR_NOTE,
            BundledSectionRole.UNCLASSIFIED,
        }
    ),
    DocumentType.INVESTOR_PRESENTATION: frozenset(
        {
            BundledSectionRole.PRESENTATION_SLIDE,
            BundledSectionRole.FOOTNOTE_OR_NOTE,
            BundledSectionRole.UNCLASSIFIED,
        }
    ),
    DocumentType.ANNUAL_REPORT_SECTION: frozenset(
        {
            BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
            BundledSectionRole.ANNUAL_REPORT_MDA,
            BundledSectionRole.FOOTNOTE_OR_NOTE,
            BundledSectionRole.UNCLASSIFIED,
        }
    ),
}

_LEGACY_PREFIX_RE = re.compile(r"^\[([A-Z_]+)\]\s*(.*)$")


class SectionClassificationError(ValueError):
    """Raised on invalid document/section classification or synthetic document splitting."""


@dataclass(frozen=True)
class ClassifiedSectionSpan:
    parent_document_id: str
    parent_document_type: DocumentType
    section_role: BundledSectionRole
    span_kind: SpanKind
    page_number: int
    section_heading: str | None


def validate_section_classification(
    *,
    parent_document_id: str,
    span_document_id: str,
    parent_document_type: DocumentType | str,
    section_role: BundledSectionRole | str | None,
    span_kind: SpanKind | str,
    page_number: int,
    section_heading: str | None = None,
) -> ClassifiedSectionSpan:
    """Validate section-level classification while preserving human-readable heading."""
    if not parent_document_id or not parent_document_id.strip():
        raise SectionClassificationError("parent_document_id cannot be empty.")
    if span_document_id != parent_document_id:
        raise SectionClassificationError(
            f"Bundled section must retain original parent document_id {parent_document_id!r}; "
            f"artificial standalone document_id {span_document_id!r} is prohibited."
        )
    if page_number < 1:
        raise SectionClassificationError(f"page_number must be >= 1, got {page_number}")

    try:
        doc_type = DocumentType(parent_document_type)
    except ValueError as exc:
        raise SectionClassificationError(
            f"Unsupported document_type: {parent_document_type!r}"
        ) from exc

    if section_role is None:
        role = BundledSectionRole.UNCLASSIFIED
    else:
        try:
            role = BundledSectionRole(section_role)
        except ValueError as exc:
            raise SectionClassificationError(
                f"Unsupported section_role: {section_role!r}"
            ) from exc

    try:
        kind = SpanKind(span_kind)
    except ValueError as exc:
        raise SectionClassificationError(f"Unsupported span_kind: {span_kind!r}") from exc

    allowed_roles = ALLOWED_SECTIONS_BY_DOCUMENT_TYPE[doc_type]
    if role not in allowed_roles:
        raise SectionClassificationError(
            f"Section role {role.value!r} is not permitted inside document_type {doc_type.value!r}."
        )

    clean_heading: str | None = None
    if section_heading is not None:
        stripped = section_heading.strip()
        if stripped:
            # Prevent re-introducing legacy bracketed role prefixes into human headings
            match = _LEGACY_PREFIX_RE.match(stripped)
            if match:
                try:
                    BundledSectionRole(match.group(1))
                except ValueError:
                    pass
                else:
                    raise SectionClassificationError(
                        "section_heading must be a human-readable heading without an embedded "
                        f"[{match.group(1)}] classification prefix; pass section_role explicitly."
                    )
            clean_heading = stripped

    return ClassifiedSectionSpan(
        parent_document_id=parent_document_id,
        parent_document_type=doc_type,
        section_role=role,
        span_kind=kind,
        page_number=page_number,
        section_heading=clean_heading,
    )


def extract_legacy_bl02_section_role(
    legacy_heading: str | None,
) -> tuple[BundledSectionRole, str | None]:
    """Migration helper: split legacy BL-02 '[ROLE] Heading' into (section_role, clean_heading).

    Unknown or unprefixed headings map strictly to BundledSectionRole.UNCLASSIFIED
    and are never silently defaulted to STATUTORY_FINANCIAL_STATEMENT.
    """
    if legacy_heading is None:
        return BundledSectionRole.UNCLASSIFIED, None
    stripped = legacy_heading.strip()
    if not stripped:
        return BundledSectionRole.UNCLASSIFIED, None

    match = _LEGACY_PREFIX_RE.match(stripped)
    if match:
        tag, remainder = match.group(1), match.group(2).strip()
        try:
            role = BundledSectionRole(tag)
            return role, (remainder or None)
        except ValueError:
            return BundledSectionRole.UNCLASSIFIED, stripped

    return BundledSectionRole.UNCLASSIFIED, stripped
