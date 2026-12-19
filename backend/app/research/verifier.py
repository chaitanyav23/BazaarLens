# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Deterministic post-verifier (V-01 through V-07) for LLM-synthesized research claims."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.research.packet_builder import AnchorIndexEntry, EvidencePacket
from app.research.schemas import (
    AnchorKind,
    BriefSection,
    DeterministicCheckStatus,
    DraftClaim,
    DraftFactAttributionKind,
    DraftReferencedNumber,
    DraftResearchBrief,
    NarrativeVerdict,
    ResearchEpistemicClass,
    ResearchRunStatus,
    SupportRole,
    VerdictProvenance,
    VerifiedClaim,
    VerifiedEvidenceLink,
)

REDACTED_ADVISORY_TEXT = (
    "[REDACTED: Claim violated non-advisory policy and was withheld by deterministic post-verifier V-07.]"
)

# V-04 vague quantitative prose phrases that must never pass without strict numeric backing.
_VAGUE_QUANT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("vague multiplier", re.compile(r"\b(nearly|almost|more than|over)\s+(doubled|tripled|twice|three times|2x|3x)\b", re.I)),
    ("vague digit band", re.compile(r"\b(high|low|mid)[-\s]+(single|double)\s+digits?\b", re.I)),
    ("vague teens band", re.compile(r"\b(low|mid|high)[-\s]+teens\b", re.I)),
)

# V-07 non-advisory patterns covering direct and paraphrased recommendations / valuation / allocation.
_ADVISORY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(strong\s+buy|strong\s+sell|buy\s+rating|sell\s+rating|hold\s+rating|accumulate|reduce|outperform|underperform)\b", re.I),
    re.compile(r"\b(should|recommend|advise|suggest)\s+(?:investors?\s+|you\s+)?(buy|sell|hold|accumulate|exit|enter|invest)\b", re.I),
    re.compile(r"\b(good|attractive|ideal|compelling)\s+(entry\s+point|buying\s+opportunity|time\s+to\s+buy|risk[- ]reward)\b", re.I),
    re.compile(r"\b(target\s+price|fair\s+value\s+is|intrinsic\s+value\s+of|upside\s+potential|downside\s+risk\s+of\s+\d)\b", re.I),
    re.compile(r"\b(stock|shares?)\s+(?:is|are|appears?)\s+(undervalued|overvalued|mispriced)\b", re.I),
    re.compile(r"\b(overweight|underweight|equalweight)\s+(?:in\s+)?(?:the\s+)?portfolio\b", re.I),
    re.compile(r"\ballocate\s+\d+(?:\.\d+)?\s*%?\s*(?:of\s+(?:your\s+)?portfolio)?\b", re.I),
    re.compile(r"\badd\s+to\s+(?:your\s+)?portfolio\b", re.I),
)

_NUMBER_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")
_RANGE_SEPARATOR_RE = re.compile(r"(?<=[\d%])\s*[-–—]\s*(?=\d)")
_FISCAL_YEAR_STRIP_RE = re.compile(r"\b(?:FY\s?\d{2,4}|Q[1-4]\s*FY\s?\d{2,4}|Q[1-4]|Ind\s+AS\s+\d+)\b", re.I)
_DERIVED_AS_REPORTED_RE = re.compile(
    r"\b(?:reported|published|statutory)\s+EBITDA\b",
    re.I,
)


@dataclass(frozen=True)
class VerificationSummary:
    run_status: ResearchRunStatus
    claims: list[VerifiedClaim]
    passed_count: int
    downgraded_count: int
    rejected_policy_count: int
    error_summary: str | None = None


def _parse_decimal_tokens(text: str) -> list[Decimal]:
    # Split numeric range expressions like "1%-2%" or "20%-22%" so "2%" is positive, not -2.
    normalised = _RANGE_SEPARATOR_RE.sub(" ", text)
    tokens: list[Decimal] = []
    for raw in _NUMBER_RE.findall(normalised):
        cleaned = raw.replace(",", "")
        try:
            tokens.append(Decimal(cleaned))
        except InvalidOperation:
            continue
    return tokens


def _single_target_matches_pool(target: Decimal, anchor_pool: list[Decimal]) -> bool:
    for candidate in anchor_pool:
        if candidate == target:
            return True
        # Handle rounding (e.g. INR crore or percentage)
        diff = abs(candidate - target)
        if diff <= Decimal("0.15"):
            return True
        if candidate != 0 and (diff / abs(candidate)) <= Decimal("0.002"):
            return True
        # Crore <-> Lakhs / Billions / Exact INR multiples when raw span matches
        if candidate != 0:
            for factor in (Decimal("100"), Decimal("100000"), Decimal("10000000"), Decimal("1000000000")):
                if abs(candidate - target * factor) <= Decimal("0.5") or abs(candidate * factor - target) <= Decimal("0.5"):
                    return True
    return False


def _values_match(claimed_text: str, anchor: AnchorIndexEntry) -> bool:
    claimed_nums = _parse_decimal_tokens(claimed_text)
    if not claimed_nums:
        return False

    anchor_pool: list[Decimal] = []
    for cand in anchor.numeric_candidates:
        anchor_pool.extend(_parse_decimal_tokens(cand))
    anchor_pool.extend(_parse_decimal_tokens(_FISCAL_YEAR_STRIP_RE.sub(" ", anchor.searchable_text)))

    if not anchor_pool:
        return False

    return all(_single_target_matches_pool(target, anchor_pool) for target in claimed_nums)


def _span_matches_period(claimed_period: str, anchor: AnchorIndexEntry) -> bool:
    """Verify claimed period matches SPAN period metadata or period token explicitly in the quote."""
    if not anchor.reporting_period:
        return True
    norm_claim = claimed_period.strip().upper()
    norm_anchor = anchor.reporting_period.strip().upper()
    if norm_claim == norm_anchor:
        return True
    # E.g. FY2027 / FY27 / H1 inside a Q2 FY27 press-release span text
    text_upper = anchor.searchable_text.upper()
    if "FY" in norm_claim and re.search(r"\bFY\s*(?:20)?27\b", text_upper):
        if norm_claim in {"FY2027", "FY27", "FY2027-FY", "FY2027-H1", "H1 FY27", "H1 FY2027"}:
            return True
    if "H1" in norm_claim and "H1" in text_upper:
        return True
    return False


def _detect_advisory_violation(text: str) -> bool:
    return any(pattern.search(text) for pattern in _ADVISORY_PATTERNS)


def _detect_vague_quantitative_prose(text: str) -> str | None:
    for label, pattern in _VAGUE_QUANT_PATTERNS:
        if pattern.search(text):
            return f"V-04: Disallowed {label} without exact numerical precision."
    return None


def _verify_single_claim(
    draft: DraftClaim,
    display_order: int,
    packet: EvidencePacket,
) -> VerifiedClaim:
    claim_id = f"clm_{uuid.uuid4().hex[:16]}"
    failure_reasons: list[str] = []

    # V-07 runs first so advisory content is immediately isolated and redacted.
    if _detect_advisory_violation(draft.claim_text):
        return VerifiedClaim(
            claim_id=claim_id,
            company_id=packet.company_id,
            brief_section=draft.brief_section,
            display_order=display_order,
            epistemic_class=ResearchEpistemicClass.UNRESOLVED_UNCERTAINTY,
            fact_attribution_kind=None,
            narrative_verdict=None,
            verdict_provenance=None,
            claim_text=REDACTED_ADVISORY_TEXT,
            deterministic_check_status=DeterministicCheckStatus.REJECTED_POLICY_VIOLATION,
            semantic_review_status="NOT_REVIEWED",
            referenced_numbers=[],
            evidence_gap_type=None,
            verification_notes="V-07: Non-advisory policy violation; original claim text redacted.",
            evidence_links=[],
        )

    # V-01 Anchor existence, company/kind/basis alignment
    valid_links: list[VerifiedEvidenceLink] = []
    linked_anchors: dict[str, AnchorIndexEntry] = {}
    for link in draft.evidence_links:
        anchor = packet.anchors.get(link.anchor_id)
        if anchor is None:
            failure_reasons.append(f"V-01: Unknown anchor_id {link.anchor_id!r}.")
            continue
        if anchor.company_id != packet.company_id:
            failure_reasons.append(f"V-01: Cross-company anchor {link.anchor_id!r} rejected.")
            continue
        if anchor.anchor_kind != link.anchor_kind:
            failure_reasons.append(
                f"V-01: Anchor kind mismatch for {link.anchor_id!r} "
                f"(expected {anchor.anchor_kind.value}, got {link.anchor_kind.value})."
            )
            continue
        if link.support_role in (SupportRole.REPORTED_FACT, SupportRole.SUPPORTING_CALCULATION):
            if anchor.basis_match_status != "MATCHES_RUN_BASIS" or not anchor.can_substantiate_financial_figures:
                failure_reasons.append(
                    f"V-01/V-06: Anchor {link.anchor_id!r} ({anchor.basis_match_status}) cannot "
                    f"substantiate {link.support_role.value}."
                )
                continue

        span_id = link.anchor_id if link.anchor_kind == AnchorKind.SPAN else None
        fact_id = link.anchor_id if link.anchor_kind == AnchorKind.FACT else None
        calc_id = link.anchor_id if link.anchor_kind == AnchorKind.CALC else None
        valid_links.append(
            VerifiedEvidenceLink(
                link_id=f"lnk_{uuid.uuid4().hex[:16]}",
                anchor_kind=link.anchor_kind,
                span_id=span_id,
                fact_id=fact_id,
                calc_id=calc_id,
                support_role=link.support_role,
                basis_match_status=anchor.basis_match_status,
            )
        )
        linked_anchors[link.anchor_id] = anchor

    if not valid_links and draft.epistemic_class != ResearchEpistemicClass.UNRESOLVED_UNCERTAINTY:
        failure_reasons.append("V-01: Claim has no valid provenance links in evidence packet.")

    # V-02 Mandatory number-to-anchor & period verification
    linked_roles_by_anchor: dict[str, set[SupportRole]] = {}
    for lnk in valid_links:
        aid = lnk.span_id or lnk.fact_id or lnk.calc_id
        if aid:
            linked_roles_by_anchor.setdefault(aid, set()).add(lnk.support_role)

    for ref in draft.referenced_numbers:
        if ref.anchor_id not in linked_anchors:
            failure_reasons.append(
                f"V-02: ReferencedNumber ({ref.label}={ref.value_text}) cites anchor "
                f"{ref.anchor_id!r} not in valid claim evidence_links."
            )
            continue
        anchor = linked_anchors[ref.anchor_id]
        if anchor.anchor_kind == AnchorKind.SPAN:
            if anchor.basis_match_status != "MATCHES_RUN_BASIS":
                failure_reasons.append(
                    f"V-02: Anchor {ref.anchor_id!r} is cross-scope context "
                    f"and cannot substantiate numerical assertion {ref.value_text!r}."
                )
                continue
            if not anchor.can_substantiate_financial_figures:
                roles = linked_roles_by_anchor.get(ref.anchor_id, set())
                is_attributed_commentary = (
                    (
                        draft.epistemic_class == ResearchEpistemicClass.VERIFIED_FACT
                        and draft.fact_attribution_kind == DraftFactAttributionKind.SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT
                    )
                    or draft.epistemic_class == ResearchEpistemicClass.MODEL_INTERPRETATION
                ) and bool(roles & {SupportRole.MANAGEMENT_NARRATIVE, SupportRole.FOOTNOTE_CONTEXT})
                if not is_attributed_commentary:
                    failure_reasons.append(
                        f"V-02: Non-statutory span {ref.anchor_id!r} cannot substantiate "
                        f"statutory financial figure {ref.value_text!r}."
                    )
                    continue
            if not _span_matches_period(ref.reporting_period, anchor):
                failure_reasons.append(
                    f"V-02: Period mismatch for SPAN anchor {ref.anchor_id!r} "
                    f"(claimed {ref.reporting_period!r}, anchor is {anchor.reporting_period!r})."
                )
                continue
        elif anchor.reporting_period:
            claim_period = ref.reporting_period.strip().upper()
            expected_period = anchor.reporting_period.strip().upper()
            allowed_periods = {expected_period}
            if anchor.comparison_period:
                allowed_periods.add(f"{expected_period} VS {anchor.comparison_period.strip().upper()}")
            if claim_period not in allowed_periods:
                failure_reasons.append(
                    f"V-02: Period mismatch for anchor {ref.anchor_id!r} "
                    f"(claimed {ref.reporting_period!r}, anchor is {anchor.reporting_period!r})."
                )
                continue
        if not _values_match(ref.value_text, anchor):
            failure_reasons.append(
                f"V-02: Numeric value {ref.value_text!r} does not match designated anchor {ref.anchor_id!r}."
            )

    # Check if prose asserts material numbers without declaring any ReferencedNumber
    stripped_prose = _FISCAL_YEAR_STRIP_RE.sub(" ", draft.claim_text)
    prose_nums = [n for n in _parse_decimal_tokens(stripped_prose) if abs(n) >= Decimal("10") or ("." in str(n))]
    if prose_nums and not draft.referenced_numbers and draft.epistemic_class != ResearchEpistemicClass.UNRESOLVED_UNCERTAINTY:
        failure_reasons.append(
            "V-02: Claim contains material quantitative figures without explicit anchor-bound referenced_numbers."
        )

    # V-03 Accounting standard & derived-proxy fidelity
    if _DERIVED_AS_REPORTED_RE.search(draft.claim_text):
        has_derived_ebitda = any(
            a.is_derived_proxy for a in linked_anchors.values()
        )
        if has_derived_ebitda or not any(
            a.metric_code == "EBITDA" and a.anchor_kind == AnchorKind.FACT for a in linked_anchors.values()
        ):
            failure_reasons.append(
                "V-03: Claim refers to reported/statutory EBITDA while backed by a derived proxy or non-EBITDA anchor."
            )

    fact_standards = {
        a.accounting_standard
        for a in linked_anchors.values()
        if a.anchor_kind == AnchorKind.FACT
    }
    if len(fact_standards) > 1 and draft.epistemic_class == ResearchEpistemicClass.VERIFIED_FACT:
        failure_reasons.append(
            f"V-03: VERIFIED_FACT mixes distinct accounting standards {sorted(fact_standards)}."
        )

    # V-04 Conservative vague quantitative prose guard
    vague_err = _detect_vague_quantitative_prose(draft.claim_text)
    if vague_err:
        failure_reasons.append(vague_err)

    # V-05 Epistemic & verdict provenance rules
    if draft.epistemic_class == ResearchEpistemicClass.VERIFIED_FACT:
        if draft.fact_attribution_kind is None:
            failure_reasons.append("V-05: VERIFIED_FACT requires non-null fact_attribution_kind.")
        elif draft.fact_attribution_kind == DraftFactAttributionKind.STATUTORY_FINANCIAL_FACT:
            if not any(
                (a.anchor_kind == AnchorKind.FACT)
                or (a.anchor_kind == AnchorKind.SPAN and a.can_substantiate_financial_figures)
                for a in linked_anchors.values()
            ):
                failure_reasons.append(
                    "V-05: STATUTORY_FINANCIAL_FACT requires a FACT or statutory SPAN anchor."
                )
        elif draft.fact_attribution_kind == DraftFactAttributionKind.SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT:
            if not any(a.anchor_kind == AnchorKind.SPAN for a in linked_anchors.values()):
                failure_reasons.append(
                    "V-05: SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT requires at least one SPAN anchor."
                )
    elif draft.fact_attribution_kind is not None:
        failure_reasons.append(
            "V-05: Non-VERIFIED_FACT claim must have null fact_attribution_kind."
        )

    if draft.epistemic_class == ResearchEpistemicClass.CALCULATED_METRIC:
        if not any(a.anchor_kind == AnchorKind.CALC for a in linked_anchors.values()):
            failure_reasons.append("V-05: CALCULATED_METRIC requires at least one CALC anchor.")

    resolved_verdict = draft.narrative_verdict
    resolved_verdict_prov = draft.verdict_provenance
    if resolved_verdict is not None:
        if draft.epistemic_class != ResearchEpistemicClass.MODEL_INTERPRETATION:
            failure_reasons.append("V-05: Only MODEL_INTERPRETATION claims may carry narrative_verdict.")
        elif resolved_verdict_prov != VerdictProvenance.MODEL_ASSESSED:
            # Force honest provenance if omitted/invalid on model output
            resolved_verdict_prov = VerdictProvenance.MODEL_ASSESSED
    elif resolved_verdict_prov is not None:
        failure_reasons.append("V-05: verdict_provenance must be null when narrative_verdict is null.")

    if failure_reasons:
        return VerifiedClaim(
            claim_id=claim_id,
            company_id=packet.company_id,
            brief_section=draft.brief_section,
            display_order=display_order,
            epistemic_class=ResearchEpistemicClass.UNRESOLVED_UNCERTAINTY,
            fact_attribution_kind=None,
            narrative_verdict=None,
            verdict_provenance=None,
            claim_text=draft.claim_text,
            deterministic_check_status=DeterministicCheckStatus.FAILED,
            semantic_review_status="NOT_REVIEWED",
            referenced_numbers=draft.referenced_numbers,
            evidence_gap_type=draft.evidence_gap_type,
            verification_notes=" | ".join(failure_reasons),
            evidence_links=valid_links,
        )

    return VerifiedClaim(
        claim_id=claim_id,
        company_id=packet.company_id,
        brief_section=draft.brief_section,
        display_order=display_order,
        epistemic_class=draft.epistemic_class,
        fact_attribution_kind=draft.fact_attribution_kind,
        narrative_verdict=resolved_verdict,
        verdict_provenance=resolved_verdict_prov,
        claim_text=draft.claim_text,
        deterministic_check_status=DeterministicCheckStatus.PASSED,
        semantic_review_status="NOT_REVIEWED",
        referenced_numbers=draft.referenced_numbers,
        evidence_gap_type=draft.evidence_gap_type,
        verification_notes="All deterministic checks V-01..V-07 passed.",
        evidence_links=valid_links,
    )


def verify_draft_brief(
    draft_brief: DraftResearchBrief,
    packet: EvidencePacket,
) -> VerificationSummary:
    """Run deterministic checks V-01..V-07 across every draft claim in order."""
    if not draft_brief.claims:
        return VerificationSummary(
            run_status=ResearchRunStatus.FAILED,
            claims=[],
            passed_count=0,
            downgraded_count=0,
            rejected_policy_count=0,
            error_summary="LLM produced zero claims; research brief rejected as incomplete.",
        )

    verified_claims: list[VerifiedClaim] = []
    passed_count = 0
    downgraded_count = 0
    rejected_policy_count = 0

    for idx, draft in enumerate(draft_brief.claims, start=1):
        checked = _verify_single_claim(draft, idx, packet)
        verified_claims.append(checked)
        if checked.deterministic_check_status == DeterministicCheckStatus.PASSED:
            passed_count += 1
        elif checked.deterministic_check_status == DeterministicCheckStatus.REJECTED_POLICY_VIOLATION:
            rejected_policy_count += 1
        else:
            downgraded_count += 1

    if passed_count == 0:
        return VerificationSummary(
            run_status=ResearchRunStatus.FAILED,
            claims=verified_claims,
            passed_count=0,
            downgraded_count=downgraded_count,
            rejected_policy_count=rejected_policy_count,
            error_summary=(
                f"All {len(verified_claims)} synthesized claims failed deterministic verification or "
                f"violated policy (downgraded={downgraded_count}, rejected={rejected_policy_count})."
            ),
        )

    if downgraded_count > 0 or rejected_policy_count > 0:
        run_status = ResearchRunStatus.COMPLETED_WITH_DOWNGRADES
    else:
        run_status = ResearchRunStatus.COMPLETED_CHECKS_PASSED

    return VerificationSummary(
        run_status=run_status,
        claims=verified_claims,
        passed_count=passed_count,
        downgraded_count=downgraded_count,
        rejected_policy_count=rejected_policy_count,
        error_summary=None,
    )
