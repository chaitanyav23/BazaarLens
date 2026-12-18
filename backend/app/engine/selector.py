# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Deterministic fact selection, deduplication, conflict detection, and period matching (BL-04)."""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from app.engine.models import FactCandidate, FinancialEngineError, SeriesResolution

_PERIOD_RE = re.compile(r"^FY(\d{4})-(Q[1-4]|FY)$")

_DOC_TYPE_PRIORITY: dict[str, int] = {
    "ANNUAL_REPORT_SECTION": 0,
    "QUARTERLY_FINANCIAL_RESULTS": 1,
    "INVESTOR_PRESENTATION": 2,
}


def parse_decimal_text(raw_text: str | Decimal, *, context: str) -> Decimal:
    """Parse a Decimal strictly from string/Decimal, rejecting binary floats."""
    if isinstance(raw_text, float):
        raise FinancialEngineError(f"IEEE-754 float rejected in financial engine ({context}).")
    if isinstance(raw_text, Decimal):
        val = raw_text
    elif isinstance(raw_text, str):
        try:
            val = Decimal(raw_text.strip())
        except InvalidOperation as exc:
            raise FinancialEngineError(f"Invalid Decimal value {raw_text!r} ({context}).") from exc
    else:
        raise FinancialEngineError(f"Expected Decimal string, got {type(raw_text).__name__} ({context}).")

    if not val.is_finite():
        raise FinancialEngineError(f"Non-finite Decimal rejected ({context}).")
    return val


def parse_reporting_period(reporting_period: str) -> tuple[int, str, str | None]:
    """Parse 'FY2027-Q2' or 'FY2026-FY' into (fy_year, period_type, quarter_tag)."""
    match = _PERIOD_RE.match(reporting_period.strip())
    if not match:
        raise FinancialEngineError(f"Unsupported reporting_period format: {reporting_period!r}")
    fy_num = int(match.group(1))
    suffix = match.group(2)
    if suffix == "FY":
        return fy_num, "FY", None
    return fy_num, "Q", suffix


def yoy_base_period(reporting_period: str) -> str:
    """Return the exact year-over-year comparative period key."""
    fy_num, period_type, quarter = parse_reporting_period(reporting_period)
    if period_type == "FY":
        return f"FY{fy_num - 1}-FY"
    return f"FY{fy_num - 1}-{quarter}"


def qoq_base_period(reporting_period: str) -> str | None:
    """Return sequential quarter comparative period key, or None for annual FY rows."""
    fy_num, period_type, quarter = parse_reporting_period(reporting_period)
    if period_type != "Q" or quarter is None:
        return None
    q_num = int(quarter[1])
    if q_num == 1:
        return f"FY{fy_num - 1}-Q4"
    return f"FY{fy_num}-Q{q_num - 1}"


def period_sort_key(reporting_period: str) -> tuple[int, int]:
    """Deterministic chronological sort key across Q1..Q4 and FY."""
    fy_num, period_type, quarter = parse_reporting_period(reporting_period)
    order = 5 if period_type == "FY" else int(quarter[1])  # type: ignore[index]
    return (fy_num, order)


def load_fact_candidates(conn: sqlite3.Connection, company_id: str) -> list[FactCandidate]:
    """Load all persisted financial facts joined with filing metadata for deterministic selection."""
    rows = conn.execute(
        """
        SELECT
            ff.fact_id,
            ff.company_id,
            ff.document_id,
            sd.document_type,
            sd.published_at,
            ff.evidence_span_id,
            ff.metric_code,
            ff.source_metric_label,
            ff.accounting_standard,
            ff.reporting_basis,
            ff.reporting_period,
            ff.period_type,
            ff.period_end,
            ff.canonical_value_inr,
            ff.display_value_crores,
            ff.validation_status
        FROM financial_facts AS ff
        JOIN source_documents AS sd
          ON sd.document_id = ff.document_id
         AND sd.company_id = ff.company_id
        WHERE ff.company_id = ?
        ORDER BY ff.fact_id ASC
        """,
        (company_id,),
    ).fetchall()

    candidates: list[FactCandidate] = []
    for row in rows:
        fid = str(row["fact_id"])
        candidates.append(
            FactCandidate(
                fact_id=fid,
                company_id=str(row["company_id"]),
                document_id=str(row["document_id"]),
                document_type=str(row["document_type"]),
                published_at=str(row["published_at"]),
                evidence_span_id=str(row["evidence_span_id"]),
                metric_code=str(row["metric_code"]),
                source_metric_label=str(row["source_metric_label"]),
                accounting_standard=str(row["accounting_standard"]),
                reporting_basis=str(row["reporting_basis"]),
                reporting_period=str(row["reporting_period"]),
                period_type=str(row["period_type"]),
                period_end=str(row["period_end"]),
                canonical_value_inr=parse_decimal_text(
                    row["canonical_value_inr"], context=f"{fid}.canonical_value_inr"
                ),
                display_value_crores=parse_decimal_text(
                    row["display_value_crores"], context=f"{fid}.display_value_crores"
                ),
                validation_status=str(row["validation_status"]),
            )
        )
    return candidates


def _candidate_rank_key(candidate: FactCandidate) -> tuple[int, tuple[int, ...], str]:
    doc_prio = _DOC_TYPE_PRIORITY.get(candidate.document_type, 99)
    # Invert ASCII code points so later ISO-8601 published_at dates sort first
    inv_date = tuple(-ord(ch) for ch in candidate.published_at)
    return (doc_prio, inv_date, candidate.fact_id)


def resolve_series(
    candidates: list[FactCandidate],
) -> dict[tuple[str, str, str, str], SeriesResolution]:
    """Group and resolve candidates per (reporting_basis, accounting_standard, metric_code, period).

    - REJECTED candidates are ignored unless no non-rejected candidate exists.
    - Any NEEDS_HUMAN_REVIEW non-rejected candidate forces UNVALIDATED abstention.
    - Distinct canonical INR values across authoritative filings force CONFLICTING abstention.
    - Identical multi-filing values (e.g. AR vs Q4 Outcome) pick ANNUAL_REPORT_SECTION > QTR > PRES.
    """
    grouped: dict[tuple[str, str, str, str], list[FactCandidate]] = defaultdict(list)
    for cand in candidates:
        key = (
            cand.reporting_basis,
            cand.accounting_standard,
            cand.metric_code,
            cand.reporting_period,
        )
        grouped[key].append(cand)

    resolved: dict[tuple[str, str, str, str], SeriesResolution] = {}
    for key, items in sorted(grouped.items()):
        non_rejected = [c for c in items if c.validation_status != "REJECTED"]
        if not non_rejected:
            ranked_rej = tuple(sorted(items, key=_candidate_rank_key))
            resolved[key] = SeriesResolution(
                status="UNVALIDATED",
                canonical=None,
                candidates=ranked_rej,
                reason=f"All candidate facts for {key} are REJECTED: {[c.fact_id for c in ranked_rej]}.",
            )
            continue

        ranked = tuple(sorted(non_rejected, key=_candidate_rank_key))
        unreviewed = [c for c in ranked if c.validation_status == "NEEDS_HUMAN_REVIEW"]
        if unreviewed:
            resolved[key] = SeriesResolution(
                status="UNVALIDATED",
                canonical=None,
                candidates=ranked,
                reason=(
                    f"Candidate fact(s) require human review before calculation: "
                    f"{[c.fact_id for c in unreviewed]}."
                ),
            )
            continue

        distinct_vals = {c.canonical_value_inr for c in ranked}
        if len(distinct_vals) > 1:
            detail = ", ".join(
                f"{c.fact_id}({c.document_id}={c.display_value_crores}Cr)" for c in ranked
            )
            resolved[key] = SeriesResolution(
                status="CONFLICTING",
                canonical=None,
                candidates=ranked,
                reason=f"Conflicting canonical values across filings for {key}: {detail}.",
            )
            continue

        confirming = [c.fact_id for c in ranked[1:]]
        note = (
            f"Confirmed identically across {len(ranked)} filings; canonical={ranked[0].fact_id}, "
            f"confirming={confirming}."
            if confirming
            else None
        )
        resolved[key] = SeriesResolution(
            status="RESOLVED",
            canonical=ranked[0],
            candidates=ranked,
            reason=note,
        )

    return resolved
