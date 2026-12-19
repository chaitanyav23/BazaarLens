# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Deterministic evidence-packet assembly and grounded prompt construction."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from app.research.schemas import AnchorKind
from app.retrieval.financial_models import (
    CombinedEvidenceBundle,
    StructuredCalculatedMetric,
    StructuredFinancialFact,
)
from app.retrieval.models import ContextNeighbour, RetrievalHit

PROMPT_VERSION = "bl05_t2_v3"

_SYSTEM_INSTRUCTION = (
    "You are Bazaar Lens, an evidence-first Indian equity research assistant. "
    "You must ONLY state facts, metrics, and commentary grounded in the supplied EVIDENCE PACKET.\n"
    "Non-negotiable rules:\n"
    "1. EVIDENCE-LINK COMPLETENESS (V-01/V-02): Every numerical figure mentioned in `claim_text` MUST have "
    "an entry in `referenced_numbers`, and EVERY `anchor_id` inside `referenced_numbers` MUST ALSO appear "
    "in that exact claim's `evidence_links` with matching `anchor_kind` (`FACT`, `CALC`, or `SPAN`). "
    "Never attach unrelated `referenced_numbers` or unrelated `evidence_links`. For management commentary or "
    "guidance numbers (e.g. deal TCV, margin guidance) quoted from a `BUNDLED_PRESS_RELEASE` or `ANNUAL_REPORT_MDA` "
    "span (`basis_match=MATCHES_RUN_BASIS`), bind each quoted number in `referenced_numbers` directly to that "
    "`SPAN` `anchor_id` and list that `SPAN` in `evidence_links` with `support_role=\"MANAGEMENT_NARRATIVE\"`. "
    "Only cite `FACT` anchors (`support_role=\"REPORTED_FACT\"`) when asserting those statutory figures.\n"
    "2. ACCOUNTING-STANDARD SEPARATION & SCOPE NOTES (V-03): NEVER combine `IND_AS` and `IFRS_INR` `FACT` "
    "anchors in the same `VERIFIED_FACT` claim. Use SEPARATE `VERIFIED_FACT` claims for statutory figures "
    "belonging to different accounting standards (e.g. one `VERIFIED_FACT` claim for `IND_AS` revenue and PAT, "
    "and a separate `VERIFIED_FACT` claim for `IFRS_INR` reported operating profit), preserving reporting basis "
    "and period without converting, reconciling, or merging figures across standards. "
    "A `DEFINITION_AND_SCOPE_NOTES` claim may note that the filing reports different metrics under different "
    "accounting standards, MUST NEVER combine `IND_AS` and `IFRS_INR` `FACT` anchors under `VERIFIED_FACT`, "
    "and if merely describing that the distinction exists, must use an appropriate epistemic class "
    "(e.g. `MODEL_INTERPRETATION` with `narrative_verdict=null` and `verdict_provenance=null`, citing only "
    "supporting evidence). NEVER create a `MODEL_INTERPRETATION` claim merely to bypass V-03, NEVER invent "
    "accounting-policy explanations, and NEVER imply two standards are equivalent or directly comparable "
    "without evidence. If the distinction is already clear from the separate `FINANCIAL_SNAPSHOT` claims, "
    "omit a redundant `DEFINITION_AND_SCOPE_NOTES` claim.\n"
    "3. EPISTEMIC & VERDICT CONTRACT (V-05):\n"
    "   - `VERIFIED_FACT`: MUST set `fact_attribution_kind` (`STATUTORY_FINANCIAL_FACT` for `FACT` anchors, "
    "or `SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT` for direct management quotes from `SPAN` anchors), AND MUST "
    "set BOTH `narrative_verdict=null` and `verdict_provenance=null`.\n"
    "   - `CALCULATED_METRIC`: for `CALC` anchors; MUST set `fact_attribution_kind=null`, `narrative_verdict=null`, "
    "and `verdict_provenance=null`. Never describe derived EBITDA or derived operating profit proxies as company-reported EBITDA.\n"
    "   - `MODEL_INTERPRETATION`: the ONLY epistemic class allowed to carry a non-null `narrative_verdict`; "
    "MUST set `fact_attribution_kind=null`. If `narrative_verdict` is set, `verdict_provenance` MUST be "
    "`\"MODEL_ASSESSED\"`; if a verdict cannot be justified by the claim's linked evidence, set both to `null`.\n"
    "   - `UNRESOLVED_UNCERTAINTY`: abstentions/gaps; MUST set `fact_attribution_kind=null`, `narrative_verdict=null`, "
    "and `verdict_provenance=null`.\n"
    "4. Respect reporting basis (`CONSOLIDATED` vs `STANDALONE`). Never cite `CROSS_SCOPE_CONTEXT_ONLY` spans "
    "as `REPORTED_FACT` or `SUPPORTING_CALCULATION`.\n"
    "5. Avoid vague quantitative prose such as 'nearly doubled', 'more than twice', or 'high single digits', "
    "and NEVER give investment advice, buy/sell/hold recommendations, target prices, fair-value verdicts, or allocation advice."
)


@dataclass(frozen=True)
class AnchorIndexEntry:
    """Authoritative metadata for one evidence anchor inside a bounded EvidencePacket."""

    anchor_id: str
    anchor_kind: AnchorKind
    company_id: str
    document_id: str | None
    reporting_basis: str
    accounting_standard: str
    section_role: str | None
    basis_match_status: Literal["MATCHES_RUN_BASIS", "CROSS_SCOPE_CONTEXT_ONLY"]
    can_substantiate_financial_figures: bool
    reporting_period: str | None
    comparison_period: str | None = None
    metric_code: str | None = None
    is_derived_proxy: bool = False
    numeric_candidates: tuple[str, ...] = ()
    searchable_text: str = ""


@dataclass(frozen=True)
class EvidencePacket:
    """Bounded deterministic snapshot + documentary context passed to the LLM and verifier."""

    company_id: str
    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"]
    focus_period: str
    query_text: str
    selected_doc_ids: tuple[str, ...]
    bundle: CombinedEvidenceBundle
    anchors: dict[str, AnchorIndexEntry] = field(default_factory=dict)
    packet_text: str = ""


def _fact_numeric_candidates(fact: StructuredFinancialFact) -> tuple[str, ...]:
    return tuple(
        v
        for v in (
            fact.raw_value_text,
            fact.display_value_crores,
            fact.canonical_value_inr,
        )
        if v
    )


def _calc_numeric_candidates(metric: StructuredCalculatedMetric) -> tuple[str, ...]:
    vals: list[str] = []
    if metric.output_value:
        vals.append(metric.output_value)
    for inp in metric.inputs:
        for candidate in (inp.raw_value_text, inp.display_value_crores, inp.canonical_value_inr):
            if candidate:
                vals.append(candidate)
    return tuple(vals)


def _index_fact(
    fact: StructuredFinancialFact,
    anchors: dict[str, AnchorIndexEntry],
) -> None:
    nums = _fact_numeric_candidates(fact)
    anchors[fact.fact_id] = AnchorIndexEntry(
        anchor_id=fact.fact_id,
        anchor_kind=AnchorKind.FACT,
        company_id=fact.company_id,
        document_id=fact.document_id,
        reporting_basis=fact.reporting_basis,
        accounting_standard=fact.accounting_standard,
        section_role=fact.section_role,
        basis_match_status="MATCHES_RUN_BASIS",
        can_substantiate_financial_figures=True,
        reporting_period=fact.reporting_period,
        metric_code=fact.metric_code,
        is_derived_proxy=False,
        numeric_candidates=nums,
        searchable_text=(
            f"{fact.metric_code} {fact.source_metric_label} {fact.reporting_period} "
            f"{fact.raw_value_text} {fact.raw_unit} {fact.display_value_crores} INR Cr "
            f"{fact.verbatim_quote}"
        ),
    )


def _index_calc(
    metric: StructuredCalculatedMetric,
    anchors: dict[str, AnchorIndexEntry],
) -> None:
    is_proxy = (
        metric.calc_metric_code.startswith("DERIVED_")
        or metric.calc_metric_code.endswith("_DERIVED")
        or metric.calc_metric_code in {"EBITDA_DERIVED", "OPERATING_PROFIT_DERIVED"}
    )
    doc_id = metric.inputs[0].document_id if metric.inputs else None
    anchors[metric.calc_id] = AnchorIndexEntry(
        anchor_id=metric.calc_id,
        anchor_kind=AnchorKind.CALC,
        company_id=metric.company_id,
        document_id=doc_id,
        reporting_basis=metric.reporting_basis,
        accounting_standard=metric.accounting_basis,
        section_role=None,
        basis_match_status="MATCHES_RUN_BASIS",
        can_substantiate_financial_figures=True,
        reporting_period=metric.reporting_period,
        comparison_period=metric.comparison_period,
        metric_code=metric.calc_metric_code,
        is_derived_proxy=is_proxy,
        numeric_candidates=_calc_numeric_candidates(metric),
        searchable_text=(
            f"{metric.calc_metric_code} {metric.formula_version} {metric.reporting_period} "
            f"{metric.comparison_period or ''} {metric.output_value or 'ABSTAINED'} {metric.output_unit} "
            f"{metric.metric_definition_note}"
        ),
    )


def _basis_status_for_span(
    raw_status: str,
    requested_basis: str,
) -> Literal["MATCHES_RUN_BASIS", "CROSS_SCOPE_CONTEXT_ONLY"]:
    if raw_status == "MATCHES_RUN_BASIS":
        return "MATCHES_RUN_BASIS"
    if raw_status == requested_basis:
        return "MATCHES_RUN_BASIS"
    return "CROSS_SCOPE_CONTEXT_ONLY"


def _index_span_like(
    span: RetrievalHit | ContextNeighbour,
    requested_basis: str,
    anchors: dict[str, AnchorIndexEntry],
    *,
    fallback_reporting_period: str | None = None,
    fallback_document_id: str | None = None,
) -> None:
    if span.span_id in anchors:
        return
    raw_status = span.basis_match_status.value
    basis_status = _basis_status_for_span(raw_status, requested_basis)
    can_substantiate = bool(getattr(span, "can_substantiate_financial_figures", False))
    if basis_status != "MATCHES_RUN_BASIS":
        can_substantiate = False

    reporting_period = getattr(span, "reporting_period", fallback_reporting_period)
    doc_id = getattr(span, "document_id", fallback_document_id)
    anchors[span.span_id] = AnchorIndexEntry(
        anchor_id=span.span_id,
        anchor_kind=AnchorKind.SPAN,
        company_id=span.company_id,
        document_id=doc_id,
        reporting_basis=span.disclosure_reporting_scope.value,
        accounting_standard="UNSPECIFIED_TEXT",
        section_role=span.section_role,
        basis_match_status=basis_status,
        can_substantiate_financial_figures=can_substantiate,
        reporting_period=reporting_period,
        metric_code=None,
        is_derived_proxy=False,
        numeric_candidates=(),
        searchable_text=f"{span.section_heading or ''} {span.verbatim_quote}",
    )


def infer_period_codes_from_query(query_text: str) -> list[str]:
    """Extract canonical reporting period codes (e.g., Q2 FY27 -> FY2027-Q2) in mention order."""
    periods: list[str] = []

    def _norm_fy(raw_yr: str) -> str:
        return f"FY20{raw_yr}" if len(raw_yr) == 2 else f"FY{raw_yr}"

    for match in re.finditer(r"\bQ([1-4])\s*[-/\s]?\s*FY\s*(\d{2}|\d{4})\b", query_text, re.I):
        code = f"{_norm_fy(match.group(2))}-Q{match.group(1)}"
        if code not in periods:
            periods.append(code)
    for match in re.finditer(r"\bFY\s*(\d{2}|\d{4})\b(?!\s*[-/\s]?Q[1-4])", query_text, re.I):
        code = f"{_norm_fy(match.group(1))}-FY"
        if code not in periods:
            periods.append(code)
    return periods


def build_evidence_packet(
    bundle: CombinedEvidenceBundle,
    *,
    query_text: str,
    focus_period: str | None = None,
    max_facts: int = 16,
    max_metrics: int = 14,
    max_hits: int = 6,
) -> EvidencePacket:
    """Assemble deterministic financial + documentary anchors and bounded packet text."""
    fin = bundle.financial
    anchors: dict[str, AnchorIndexEntry] = {}

    query_periods = infer_period_codes_from_query(query_text)
    resolved_focus_period = (
        focus_period
        or (query_periods[0] if query_periods else None)
        or (fin.requested_periods[0] if fin.requested_periods else None)
        or (fin.available_periods[-1] if fin.available_periods else "ALL_AVAILABLE")
    )
    priority_periods: list[str] = [resolved_focus_period, *query_periods]
    priority_rank = {p: idx for idx, p in enumerate(dict.fromkeys(priority_periods))}

    sorted_facts = sorted(
        fin.reported_facts,
        key=lambda f: (priority_rank.get(f.reporting_period, 999), f.reporting_period, f.metric_code, f.fact_id),
    )
    facts = sorted_facts[:max_facts]
    for fact in facts:
        _index_fact(fact, anchors)

    sorted_metrics = sorted(
        fin.computed_metrics,
        key=lambda m: (
            priority_rank.get(m.reporting_period, 999),
            priority_rank.get(m.comparison_period or "", 998),
            m.reporting_period,
            m.calc_metric_code,
            m.calc_id,
        ),
    )
    metrics = sorted_metrics[:max_metrics]
    for metric in metrics:
        _index_calc(metric, anchors)

    abstained_metrics = sorted(
        fin.abstained_metrics,
        key=lambda m: (priority_rank.get(m.reporting_period, 999), m.reporting_period, m.calc_metric_code, m.calc_id),
    )[:8]
    for metric in abstained_metrics:
        _index_calc(metric, anchors)

    hits: list[RetrievalHit] = []
    if bundle.documentary is not None:
        hits = bundle.documentary.hits[:max_hits]
        for hit in hits:
            _index_span_like(hit, bundle.reporting_basis, anchors)
            for neighbour in hit.context_neighbours:
                _index_span_like(
                    neighbour,
                    bundle.reporting_basis,
                    anchors,
                    fallback_reporting_period=hit.reporting_period,
                    fallback_document_id=hit.document_id,
                )
    selected_doc_ids = tuple(
        doc.document_id for doc in bundle.corpus_coverage.documents if doc.ingestion_status == "EXTRACTED"
    )

    lines: list[str] = [
        f"COMPANY: {bundle.company_id} | REQUESTED_BASIS: {bundle.reporting_basis} | FOCUS_PERIOD: {resolved_focus_period}",
        f"QUERY: {query_text}",
        f"BOUNDARY_NOTICE: {bundle.evidentiary_boundary_notice}",
        "",
        "=== REPORTED STATUTORY FACTS (VERIFIED_FACT / STATUTORY_FINANCIAL_FACT) ===",
    ]
    for f in facts:
        lines.append(
            f"[FACT:{f.fact_id}] period={f.reporting_period} | std={f.accounting_standard} | "
            f"basis={f.reporting_basis} | metric={f.metric_code} ({f.source_metric_label}) | "
            f"raw={f.raw_value_text} {f.raw_unit} | inr_cr={f.display_value_crores} | "
            f"doc={f.original_filename} p.{f.page_number}"
        )

    lines.append("")
    lines.append("=== DETERMINISTIC CALCULATED METRICS (CALCULATED_METRIC) ===")
    for m in metrics:
        input_ids = ",".join(inp.fact_id for inp in m.inputs)
        lines.append(
            f"[CALC:{m.calc_id}] period={m.reporting_period} vs={m.comparison_period or '-'} | "
            f"code={m.calc_metric_code} | lineage={m.formula_lineage_id or '-'} ({m.formula_version}) | "
            f"std={m.accounting_basis} | value={m.output_value} {m.output_unit} | "
            f"note={m.metric_definition_note} | inputs=[{input_ids}]"
        )

    lines.append("")
    lines.append("=== ABSTENTIONS & GAPS (UNRESOLVED_UNCERTAINTY) ===")
    for m in abstained_metrics:
        lines.append(
            f"[CALC_ABSTAINED:{m.calc_id}] period={m.reporting_period} code={m.calc_metric_code} "
            f"status={m.computation_status.value} note={m.metric_definition_note}"
        )
    for fa in fin.fact_abstentions[:15]:
        lines.append(
            f"[FACT_ABSTENTION] period={fa.reporting_period} std={fa.accounting_standard} "
            f"metric={fa.metric_code} kind={fa.abstention_kind.value}: {fa.reason}"
        )
    for gap in fin.evidence_gaps[:15]:
        lines.append(f"[GAP:{gap.gap_type.value}] {gap.target_dimension}: {gap.explanation}")
    for notice in fin.definition_and_scope_notices[:10]:
        lines.append(f"[SCOPE_NOTICE] {notice}")

    lines.append("")
    lines.append("=== DOCUMENTARY EVIDENCE SPANS ===")
    if not hits:
        lines.append("No matching FTS5 documentary spans retrieved for this query.")
    for hit in hits:
        lines.append(
            f"[SPAN:{hit.span_id}] doc={hit.original_filename} ({hit.document_type}) "
            f"period={hit.reporting_period} p.{hit.page_number} role={hit.section_role} "
            f"scope={hit.disclosure_reporting_scope.value} basis_match={hit.basis_match_status.value} "
            f"can_substantiate_figures={hit.can_substantiate_financial_figures} | "
            f"quote={hit.verbatim_quote[:450]}"
        )
        for nb in hit.context_neighbours:
            lines.append(
                f"  [NEIGHBOUR_SPAN:{nb.span_id}] p.{nb.page_number} role={nb.section_role} "
                f"basis_match={nb.basis_match_status.value} | quote={nb.verbatim_quote[:250]}"
            )

    return EvidencePacket(
        company_id=bundle.company_id,
        reporting_basis=bundle.reporting_basis,
        focus_period=resolved_focus_period,
        query_text=query_text,
        selected_doc_ids=selected_doc_ids,
        bundle=bundle,
        anchors=anchors,
        packet_text="\n".join(lines),
    )


def build_synthesis_prompts(packet: EvidencePacket) -> tuple[str, str]:
    """Return ``(system_instruction, user_prompt)`` for structured JSON synthesis."""
    user_prompt = (
        f"Synthesize a concise, evidence-grounded research brief answering the user query.\n"
        f"Focus Period: {packet.focus_period}\n"
        f"Requested Reporting Basis: {packet.reporting_basis}\n"
        f"User Query: {packet.query_text}\n\n"
        f"Strict structure and quality rules:\n"
        f"- Output 4 to 6 concise single-sentence claims covering:\n"
        f"  (1) `FINANCIAL_SNAPSHOT` `VERIFIED_FACT` claim for `IND_AS` reported revenue & PAT only (never mix IFRS_INR),\n"
        f"  (2) `FINANCIAL_SNAPSHOT` `VERIFIED_FACT` claim for `IFRS_INR` reported operating profit separately,\n"
        f"  (3) `FINANCIAL_SNAPSHOT` `CALCULATED_METRIC` claim for YoY growth rates,\n"
        f"  (4) `NARRATIVE_VS_NUMBERS` `VERIFIED_FACT` (`SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT`, `narrative_verdict=null`) "
        f"quoting press-release commentary bound directly to its `SPAN` anchor(s), AND/OR a `MODEL_INTERPRETATION` "
        f"comparing management commentary with linked financial figures (`verdict_provenance=\"MODEL_ASSESSED\"`),\n"
        f"  (5) Optional `DEFINITION_AND_SCOPE_NOTES` and/or `UNRESOLVED_UNCERTAINTIES`: omit a scope note if the "
        f"separate financial claims already make the accounting-standard distinction sufficiently clear; if included, "
        f"never combine `IND_AS` and `IFRS_INR` `FACT` anchors under `VERIFIED_FACT`, never use `MODEL_INTERPRETATION` "
        f"merely to bypass V-03, and never invent policy equivalence without evidence.\n"
        f"- For every `referenced_numbers` item, set `reporting_period` to the exact period code "
        f"(e.g. 'FY2027-Q2' or 'FY2026-Q2'), ensure every referenced `anchor_id` is ALSO in that claim's "
        f"`evidence_links`, and cite ONLY exact anchor IDs present below.\n\n"
        f"EVIDENCE PACKET:\n{packet.packet_text}"
    )
    return _SYSTEM_INSTRUCTION, user_prompt
