# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Dual-strategy financial table extraction for Infosys native-digital statements (BL-03).

Combines:
1. PyMuPDF word-coordinate row/column alignment (`pymupdf-word-coords-v1`).
2. pdfplumber text-based table extraction (`pdfplumber-text-table-v1`).

Neither strategy relies on lattice cell lines (Infosys Ind AS statements omit cell gridlines).
No calculations (operating profit, EBITDA, margins, growth rates) are performed in BL-03.
Ambiguous or disagreeing cells are flagged for human review or logged as unresolved rather
than silently guessed.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pdfplumber
import pymupdf

from app.core.units import (
    RawMonetaryUnit,
    UnitConversionError,
    parse_raw_decimal,
    parse_unit_header,
)
from app.extraction.models import (
    ExtractedFactRecord,
    ExtractionWarning,
    PeriodColumnSpec,
    RoutedStatementPage,
    UnresolvedExtractionCase,
)

_MONTH_MAP: dict[str, int] = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}

_PERIOD_GROUP_RE = re.compile(
    r"(three\s+months\s+ended|six\s+months\s+ended|nine\s+months\s+ended|year\s+ended)\s+"
    r"(january|february|march|april|may|june|july|august|september|october|november|december)\s+"
    r"(\d{1,2}),?",
    re.IGNORECASE,
)

_NUMERIC_CELL_RE = re.compile(r"^\(?[+-]?\d[\d,]*(?:\.\d+)?\)?$")
_YEAR_TOKEN_RE = re.compile(r"^20\d{2}$")

# Stop scanning statement face once post-PAT sections start
_TERMINAL_SECTION_PREFIXES = (
    "other comprehensive income",
    "profit attributable to",
    "total comprehensive income",
    "earnings per equity share",
)

# Exact mapping of verbatim source labels (normalised lowercase) to BL-02.1 metric codes
_IND_AS_LABEL_MAP: dict[str, str] = {
    "revenue from operations": "REVENUE",
    "other income, net": "OTHER_INCOME",
    "other income": "OTHER_INCOME",
    "depreciation and amortization expenses": "DEPRECIATION_AMORTISATION",
    "depreciation and amortisation expenses": "DEPRECIATION_AMORTISATION",
    "finance cost": "FINANCE_COSTS",
    "finance costs": "FINANCE_COSTS",
    "profit before exceptional item and tax": "PBT_BEFORE_EXCEPTIONAL",
    "profit before exceptional items and tax": "PBT_BEFORE_EXCEPTIONAL",
    "profit for the period": "PAT",
    "profit for the year": "PAT",
}

# For IFRS-INR Consolidated P&L, capture the directly reported Operating profit (never equated to EBITDA)
_IFRS_INR_LABEL_MAP: dict[str, str] = {
    "operating profit": "OPERATING_PROFIT_REPORTED",
}


@dataclass(frozen=True)
class _WordToken:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str

    @property
    def x_mid(self) -> float:
        return (self.x0 + self.x1) / 2.0

    @property
    def y_mid(self) -> float:
        return (self.y0 + self.y1) / 2.0


@dataclass(frozen=True)
class _VisualRow:
    row_index: int
    y_mid: float
    bbox: tuple[float, float, float, float]
    words: tuple[_WordToken, ...]

    @property
    def full_text(self) -> str:
        return " ".join(w.text for w in self.words)


def _cluster_words_into_rows(words: list[_WordToken], y_tolerance: float = 3.2) -> list[_VisualRow]:
    if not words:
        return []
    sorted_words = sorted(words, key=lambda w: (w.y_mid, w.x0))
    clusters: list[list[_WordToken]] = []
    for tok in sorted_words:
        if not clusters or abs(tok.y_mid - clusters[-1][0].y_mid) > y_tolerance:
            clusters.append([tok])
        else:
            clusters[-1].append(tok)

    rows: list[_VisualRow] = []
    for idx, cluster in enumerate(clusters):
        ordered = sorted(cluster, key=lambda w: w.x0)
        x0 = min(w.x0 for w in ordered)
        y0 = min(w.y0 for w in ordered)
        x1 = max(w.x1 for w in ordered)
        y1 = max(w.y1 for w in ordered)
        y_avg = sum(w.y_mid for w in ordered) / len(ordered)
        rows.append(
            _VisualRow(
                row_index=idx,
                y_mid=y_avg,
                bbox=(round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)),
                words=tuple(ordered),
            )
        )
    return rows


def _resolve_indian_fiscal_period(
    span_phrase: str, month_name: str, day_num: int, year: int
) -> tuple[str, str, str, str, bool]:
    """Map Indian Apr-Mar fiscal header into (fy, reporting_period, period_type, period_end, in_v01_scope)."""
    span_low = span_phrase.lower().strip()
    month = _MONTH_MAP[month_name.lower()]
    last_day = calendar.monthrange(year, month)[1]
    safe_day = min(day_num, last_day)
    period_end = f"{year:04d}-{month:02d}-{safe_day:02d}"

    # Apr-Mar fiscal year: Apr-Dec of year Y belongs to FY(Y+1); Jan-Mar of year Y belongs to FY(Y)
    fy_num = year + 1 if month >= 4 else year
    fy_label = f"FY{fy_num}"

    if "three months" in span_low:
        quarter_by_month = {6: "Q1", 9: "Q2", 12: "Q3", 3: "Q4"}
        if month not in quarter_by_month:
            return fy_label, f"{fy_label}-Q?", "Q", period_end, False
        q = quarter_by_month[month]
        return fy_label, f"{fy_label}-{q}", "Q", period_end, True

    if "year ended" in span_low:
        return fy_label, f"{fy_label}-FY", "FY", period_end, True

    if "six months" in span_low:
        half = "H1" if month == 9 else "H2"
        return fy_label, f"{fy_label}-{half}", "H", period_end, False

    return fy_label, f"{fy_label}-9M", "9M", period_end, False


def _detect_unit_banner(rows: list[_VisualRow], max_row_idx: int) -> RawMonetaryUnit | None:
    for row in rows[: max_row_idx + 1]:
        txt = row.full_text
        low = txt.lower()
        if "dollars in millions" in low or "usd" in low:
            return None
        if "crore" in low or "lakh" in low or "million" in low or "billion" in low:
            try:
                return parse_unit_header(txt)
            except UnitConversionError:
                continue
    return None


def _parse_period_columns(
    rows: list[_VisualRow], first_data_row_idx: int
) -> tuple[list[PeriodColumnSpec], float]:
    """Identify exact period columns and value-area left X boundary from header rows."""
    header_rows = rows[:first_data_row_idx]
    year_row: _VisualRow | None = None
    year_tokens: list[_WordToken] = []
    for row in reversed(header_rows):
        years = [w for w in row.words if _YEAR_TOKEN_RE.match(w.text)]
        if len(years) >= 2:
            year_row = row
            year_tokens = years
            break

    if year_row is None or len(year_tokens) < 2:
        return [], 0.0

    # Find period-group phrase spans across header rows immediately above year_row
    group_spans: list[tuple[float, float, str, str, int]] = []
    for row in header_rows:
        if row.row_index > year_row.row_index:
            continue
        # Reconstruct text with character offsets mapped to word X-coordinates
        joined = ""
        word_char_ranges: list[tuple[int, int, _WordToken]] = []
        for w in row.words:
            start = len(joined)
            joined += w.text + " "
            word_char_ranges.append((start, len(joined) - 1, w))
        for match in _PERIOD_GROUP_RE.finditer(joined):
            m_start, m_end = match.start(), match.end()
            matched_words = [
                w for s, e, w in word_char_ranges if not (e <= m_start or s >= m_end)
            ]
            if not matched_words:
                continue
            gx0 = min(w.x0 for w in matched_words)
            gx1 = max(w.x1 for w in matched_words)
            group_spans.append(
                (gx0, gx1, match.group(1), match.group(2), int(match.group(3)))
            )

    if not group_spans:
        return [], 0.0

    # Compute column boundaries around year token X centers
    centers = [w.x_mid for w in year_tokens]
    gaps = [centers[i + 1] - centers[i] for i in range(len(centers) - 1)]
    min_gap = min(gaps) if gaps else 50.0
    half_pad = min(min_gap * 0.48, 34.0)

    specs: list[PeriodColumnSpec] = []
    for col_idx, ytok in enumerate(year_tokens):
        x_center = ytok.x_mid
        x_min = (centers[col_idx - 1] + x_center) / 2.0 if col_idx > 0 else x_center - half_pad
        x_max = (
            (x_center + centers[col_idx + 1]) / 2.0
            if col_idx + 1 < len(centers)
            else x_center + half_pad
        )

        # Match to enclosing period group span (or closest group span by horizontal distance)
        best_group = min(
            group_spans,
            key=lambda g: 0.0
            if g[0] - 12.0 <= x_center <= g[1] + 12.0
            else min(abs(x_center - g[0]), abs(x_center - g[1])),
        )
        span_phrase, month_name, day_num = best_group[2], best_group[3], best_group[4]
        year_val = int(ytok.text)
        raw_col_heading = f"{span_phrase} {month_name} {day_num}, {year_val}"
        fy, rep_period, ptype, pend, in_scope = _resolve_indian_fiscal_period(
            span_phrase, month_name, day_num, year_val
        )
        specs.append(
            PeriodColumnSpec(
                col_index=col_idx,
                x_center=round(x_center, 2),
                x_min=round(x_min, 2),
                x_max=round(x_max, 2),
                raw_column_heading=raw_col_heading,
                financial_year=fy,
                reporting_period=rep_period,
                period_type=ptype,
                period_end=pend,
                in_v01_scope=in_scope,
            )
        )

    value_area_x_min = specs[0].x_min
    return specs, value_area_x_min


def _normalise_label(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text.strip()).lower()
    # Strip trailing multi-level Note No. fragments (e.g. '2.16', '2.2,', '2.2, 2.4.2 and 2.21')
    cleaned = re.sub(
        r"\s+\d+(?:\.\d+)+(?:[,\s]+(?:and\s+)?\d+(?:\.\d+)+)*,?$",
        "",
        cleaned,
    )
    return cleaned.strip(" :-,")


def _extract_pdfplumber_text_table_values(
    pdf_path: Path,
    page_number: int,
    columns: list[PeriodColumnSpec],
    value_area_x_min: float,
) -> dict[str, dict[int, str]]:
    """Strategy 2: Independent pdfplumber text-based table + word extraction on the same page.

    Returns mapping {normalised_row_label: {col_index: raw_value_text}}.
    """
    result: dict[str, dict[int, str]] = {}
    with pdfplumber.open(pdf_path, pages=[page_number]) as pdf:
        page = pdf.pages[0]
        # Primary pdfplumber text-based table strategy (no lattice reliance)
        tables = page.extract_tables(
            {
                "vertical_strategy": "text",
                "horizontal_strategy": "text",
                "intersection_x_tolerance": 5,
                "intersection_y_tolerance": 5,
            }
        )
        # Also read pdfplumber word coordinates to assign columns accurately without merging Note No.
        plumb_words = page.extract_words(keep_blank_chars=False, use_text_flow=False)

    # First try column-aligned pdfplumber words (independent from PyMuPDF's tokenizer)
    tokens = [
        _WordToken(
            x0=float(w["x0"]),
            y0=float(w["top"]),
            x1=float(w["x1"]),
            y1=float(w["bottom"]),
            text=str(w["text"]),
        )
        for w in plumb_words
    ]
    rows = _cluster_words_into_rows(tokens, y_tolerance=3.2)
    for row in rows:
        low_full = row.full_text.lower()
        if any(low_full.startswith(term) for term in _TERMINAL_SECTION_PREFIXES):
            break
        label_words = [w for w in row.words if w.x1 <= value_area_x_min]
        norm_lbl = _normalise_label(" ".join(w.text for w in label_words))
        if not norm_lbl:
            continue
        col_vals: dict[int, str] = {}
        for col in columns:
            cell_tokens = [
                w
                for w in row.words
                if col.x_min <= w.x_mid < col.x_max and _NUMERIC_CELL_RE.match(w.text)
            ]
            if len(cell_tokens) == 1:
                col_vals[col.col_index] = cell_tokens[0].text
        if col_vals:
            result[norm_lbl] = col_vals

    # Supplement from pdfplumber.extract_tables text-mode rows if a label was missed
    if tables:
        for table in tables:
            for tbl_row in table:
                non_empty = [c.strip() for c in tbl_row if c and c.strip()]
                if len(non_empty) < len(columns) + 1:
                    continue
                lbl = _normalise_label(non_empty[0])
                if not lbl or lbl in result:
                    continue
                tail = non_empty[-len(columns) :]
                if all(_NUMERIC_CELL_RE.match(v) for v in tail):
                    result[lbl] = {idx: tail[idx] for idx in range(len(columns))}

    return result


def _validate_bbox(
    bbox: tuple[float, float, float, float], page_w: float, page_h: float
) -> tuple[float, float, float, float] | None:
    x0, y0, x1, y1 = bbox
    x0_c = max(0.0, min(x0, page_w))
    y0_c = max(0.0, min(y0, page_h))
    x1_c = max(0.0, min(x1, page_w))
    y1_c = max(0.0, min(y1, page_h))
    if x1_c <= x0_c or y1_c <= y0_c:
        return None
    return (round(x0_c, 2), round(y0_c, 2), round(x1_c, 2), round(y1_c, 2))


def extract_financial_facts_from_statement_page(
    pdf_path: Path,
    doc_id: str,
    routed_page: RoutedStatementPage,
) -> tuple[
    list[ExtractedFactRecord],
    list[ExtractionWarning],
    list[UnresolvedExtractionCase],
]:
    """Extract reported statutory financial facts from one native-digital statement page."""
    facts: list[ExtractedFactRecord] = []
    warnings: list[ExtractionWarning] = []
    unresolved: list[UnresolvedExtractionCase] = []

    with pymupdf.open(pdf_path) as doc:
        page = doc[routed_page.page_number - 1]
        page_w = float(page.rect.width)
        page_h = float(page.rect.height)
        raw_words = page.get_text("words")

    tokens = [
        _WordToken(float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]))
        for w in raw_words
    ]
    rows = _cluster_words_into_rows(tokens, y_tolerance=3.2)

    # Locate first financial data row ('Revenue from operations' or 'Revenues')
    first_data_idx = None
    for row in rows:
        low = row.full_text.lower()
        if low.startswith("revenue from operations") or low.startswith("revenues "):
            first_data_idx = row.row_index
            break

    if first_data_idx is None:
        warnings.append(
            ExtractionWarning(
                doc_id=doc_id,
                page_number=routed_page.page_number,
                code="STATEMENT_START_ROW_NOT_FOUND",
                message="Could not locate Revenue start row on routed statement page; abstaining.",
            )
        )
        return facts, warnings, unresolved

    unit = _detect_unit_banner(rows, first_data_idx)
    if unit is None:
        warnings.append(
            ExtractionWarning(
                doc_id=doc_id,
                page_number=routed_page.page_number,
                code="UNRECOGNISED_OR_NON_INR_UNIT",
                message="Unit banner could not be confirmed as INR monetary unit; abstaining.",
            )
        )
        return facts, warnings, unresolved

    columns, value_area_x_min = _parse_period_columns(rows, first_data_idx)
    if not columns:
        warnings.append(
            ExtractionWarning(
                doc_id=doc_id,
                page_number=routed_page.page_number,
                code="COLUMN_HEADERS_UNPARSEABLE",
                message="Could not determine period column X-coordinates; abstaining.",
            )
        )
        return facts, warnings, unresolved

    # Log any skipped out-of-scope columns (e.g., Six months ended H1)
    for col in columns:
        if not col.in_v01_scope:
            warnings.append(
                ExtractionWarning(
                    doc_id=doc_id,
                    page_number=routed_page.page_number,
                    code="SKIPPED_OUT_OF_SCOPE_PERIOD_COLUMN",
                    message=(
                        f"Skipped column '{col.raw_column_heading}' "
                        f"(period_type={col.period_type!r} outside v0.1 Q/FY schema scope)."
                    ),
                )
            )

    # Detect whether this statement has an Exceptional item / Profit before exceptional item row
    statement_rows: list[_VisualRow] = []
    for row in rows[first_data_idx:]:
        low = row.full_text.lower()
        if any(low.startswith(term) for term in _TERMINAL_SECTION_PREFIXES):
            break
        statement_rows.append(row)

    has_exceptional_section = any(
        "exceptional item" in r.full_text.lower() for r in statement_rows
    )

    label_map = (
        dict(_IFRS_INR_LABEL_MAP)
        if routed_page.accounting_standard == "IFRS_INR"
        else dict(_IND_AS_LABEL_MAP)
    )
    if routed_page.accounting_standard == "IND_AS" and not has_exceptional_section:
        # When no exceptional item exists on statement, Profit before tax is PBT before exceptional
        label_map["profit before tax"] = "PBT_BEFORE_EXCEPTIONAL"

    # Strategy 2: Run independent pdfplumber text extraction for cross-checking
    pdfplumber_map = _extract_pdfplumber_text_table_values(
        pdf_path, routed_page.page_number, columns, value_area_x_min
    )

    # Find Note column X-boundary if a 'Note' header exists left of value_area_x_min
    note_x_min = value_area_x_min
    for hdr in rows[:first_data_idx]:
        for w in hdr.words:
            if w.text.lower() == "note" and w.x1 < value_area_x_min:
                note_x_min = min(note_x_min, w.x0 - 4.0)

    seen_metrics_per_period: set[tuple[str, str]] = set()

    for row in statement_rows:
        label_tokens = [w for w in row.words if w.x1 <= note_x_min]
        if not label_tokens:
            label_tokens = [w for w in row.words if w.x1 <= value_area_x_min]
        raw_label = " ".join(w.text for w in label_tokens).strip()
        raw_label = re.sub(
            r"\s+\d+(?:\.\d+)+(?:[,\s]+(?:and\s+)?\d+(?:\.\d+)+)*,?$",
            "",
            raw_label,
        ).strip(" ,")
        norm_label = _normalise_label(raw_label)
        if norm_label not in label_map:
            continue

        metric_code = label_map[norm_label]
        valid_bbox = _validate_bbox(row.bbox, page_w, page_h)
        plumber_row = pdfplumber_map.get(norm_label, {})

        # Check for ambiguous numeric tokens in value area falling outside column windows
        value_tokens = [
            w
            for w in row.words
            if w.x0 >= value_area_x_min - 6.0 and _NUMERIC_CELL_RE.match(w.text)
        ]

        for col in columns:
            if not col.in_v01_scope or not col.reporting_period or not col.financial_year or not col.period_type or not col.period_end:
                continue

            if (metric_code, col.reporting_period) in seen_metrics_per_period:
                continue

            matched_tokens = [w for w in value_tokens if col.x_min <= w.x_mid < col.x_max]
            if len(matched_tokens) == 0:
                unresolved.append(
                    UnresolvedExtractionCase(
                        doc_id=doc_id,
                        page_number=routed_page.page_number,
                        row_label=raw_label,
                        column_heading=col.raw_column_heading,
                        reason="No numeric token aligned within column X-window; abstained.",
                        pymupdf_value=None,
                        pdfplumber_value=plumber_row.get(col.col_index),
                    )
                )
                continue

            if len(matched_tokens) > 1:
                unresolved.append(
                    UnresolvedExtractionCase(
                        doc_id=doc_id,
                        page_number=routed_page.page_number,
                        row_label=raw_label,
                        column_heading=col.raw_column_heading,
                        reason=(
                            f"Ambiguous multiple tokens {[t.text for t in matched_tokens]} "
                            "in single column window; refused to guess."
                        ),
                        pymupdf_value=" ".join(t.text for t in matched_tokens),
                        pdfplumber_value=plumber_row.get(col.col_index),
                    )
                )
                continue

            pymupdf_raw = matched_tokens[0].text
            plumber_raw = plumber_row.get(col.col_index)

            try:
                pymupdf_dec: Decimal = parse_raw_decimal(pymupdf_raw)
            except UnitConversionError as exc:
                unresolved.append(
                    UnresolvedExtractionCase(
                        doc_id=doc_id,
                        page_number=routed_page.page_number,
                        row_label=raw_label,
                        column_heading=col.raw_column_heading,
                        reason=f"Decimal parse error: {exc}",
                        pymupdf_value=pymupdf_raw,
                        pdfplumber_value=plumber_raw,
                    )
                )
                continue

            # Cross-check Strategy 1 (PyMuPDF) vs Strategy 2 (pdfplumber)
            if plumber_raw is not None:
                try:
                    plumber_dec = parse_raw_decimal(plumber_raw)
                except UnitConversionError:
                    plumber_dec = None

                if plumber_dec is not None and plumber_dec == pymupdf_dec:
                    extraction_method = "pymupdf-coords+pdfplumber-text-v1"
                    validation_status = "AUTO_VALIDATED"
                    val_notes = (
                        f"{routed_page.accounting_standard} statement; dual-strategy match "
                        f"on column '{col.raw_column_heading}'."
                    )
                else:
                    extraction_method = "pymupdf-word-coords-v1"
                    validation_status = "NEEDS_HUMAN_REVIEW"
                    val_notes = (
                        f"Strategy disagreement: PyMuPDF={pymupdf_raw!r} vs "
                        f"pdfplumber={plumber_raw!r} on '{col.raw_column_heading}'."
                    )
                    unresolved.append(
                        UnresolvedExtractionCase(
                            doc_id=doc_id,
                            page_number=routed_page.page_number,
                            row_label=raw_label,
                            column_heading=col.raw_column_heading,
                            reason="Dual-strategy value disagreement; flagged NEEDS_HUMAN_REVIEW.",
                            pymupdf_value=pymupdf_raw,
                            pdfplumber_value=plumber_raw,
                        )
                    )
            else:
                extraction_method = "pymupdf-word-coords-v1"
                validation_status = "NEEDS_HUMAN_REVIEW"
                val_notes = (
                    f"{routed_page.accounting_standard} statement; extracted by PyMuPDF "
                    f"coordinates only (pdfplumber text strategy did not match row)."
                )
                warnings.append(
                    ExtractionWarning(
                        doc_id=doc_id,
                        page_number=routed_page.page_number,
                        code="SINGLE_STRATEGY_EXTRACTION",
                        message=(
                            f"Row '{raw_label}' col '{col.raw_column_heading}' not independently "
                            f"confirmed by pdfplumber; marked NEEDS_HUMAN_REVIEW."
                        ),
                    )
                )

            if metric_code == "OPERATING_PROFIT_REPORTED":
                val_notes = (
                    f"{val_notes} Directly reported IFRS-INR Operating profit "
                    "(after depreciation; distinct from EBITDA)."
                )

            span_id = (
                f"spn_{doc_id.lower()}_p{routed_page.page_number}_r{row.row_index}"
            )
            fact_id = (
                f"fct_{doc_id.lower()}_{routed_page.reporting_basis.lower()}_"
                f"{metric_code.lower()}_{col.reporting_period.lower()}_p{routed_page.page_number}"
            )

            seen_metrics_per_period.add((metric_code, col.reporting_period))
            facts.append(
                ExtractedFactRecord(
                    fact_id=fact_id,
                    span_id=span_id,
                    document_id=doc_id,
                    page_number=routed_page.page_number,
                    accounting_standard=routed_page.accounting_standard,
                    reporting_basis=routed_page.reporting_basis,
                    metric_code=metric_code,
                    source_metric_label=raw_label,
                    raw_column_heading=col.raw_column_heading,
                    financial_year=col.financial_year,
                    reporting_period=col.reporting_period,
                    period_type=col.period_type,
                    period_end=col.period_end,
                    raw_value_text=pymupdf_raw,
                    raw_unit=unit,
                    currency="INR",
                    verbatim_row_quote=row.full_text,
                    bbox=valid_bbox,
                    table_row_idx=row.row_index,
                    table_col_idx=col.col_index,
                    extraction_method=extraction_method,
                    validation_status=validation_status,
                    validation_notes=val_notes,
                    pymupdf_value=pymupdf_raw,
                    pdfplumber_value=plumber_raw,
                )
            )

    return facts, warnings, unresolved
