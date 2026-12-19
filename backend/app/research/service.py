# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Bounded evidence-grounded research service connecting retrieval, LLM, verifier, and SQLite."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.section_classification import BundledSectionRole
from app.db.repository import insert_research_run_with_claims
from app.llm.errors import LLMError, redact_secrets
from app.llm.gemini import create_llm_provider
from app.llm.models import LLMConfig, LLMRequest
from app.llm.protocol import LLMProvider
from app.research.packet_builder import (
    PROMPT_VERSION,
    EvidencePacket,
    build_evidence_packet,
    build_synthesis_prompts,
    infer_period_codes_from_query,
)
from app.research.schemas import (
    GEMINI_RESEARCH_BRIEF_RESPONSE_SCHEMA,
    AnchorKind,
    BriefSection,
    DeterministicCheckStatus,
    DraftFactAttributionKind,
    DraftResearchBrief,
    ResearchEpistemicClass,
    ResearchRunRequest,
    ResearchRunResult,
    ResearchRunStatus,
    SupportRole,
    VerifiedClaim,
    VerifiedEvidenceLink,
)
from app.research.verifier import verify_draft_brief
from app.retrieval.financial_models import (
    CombinedEvidenceBundle,
    DefinitionSelectionMode,
    FinancialRetrievalRequest,
)
from app.retrieval.financial_retriever import retrieve_company_evidence_bundle
from app.retrieval.fts_retriever import search_evidence
from app.retrieval.models import RetrievalHit, RetrievalSearchRequest, RetrievalSearchResponse


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _claims_to_repo_dicts(claims: list[VerifiedClaim]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for c in claims:
        rows.append(
            {
                "claim_id": c.claim_id,
                "company_id": c.company_id,
                "brief_section": c.brief_section.value,
                "display_order": c.display_order,
                "epistemic_class": c.epistemic_class.value,
                "fact_attribution_kind": (
                    c.fact_attribution_kind.value if c.fact_attribution_kind is not None else None
                ),
                "narrative_verdict": (
                    c.narrative_verdict.value if c.narrative_verdict is not None else None
                ),
                "verdict_provenance": (
                    c.verdict_provenance.value if c.verdict_provenance is not None else None
                ),
                "claim_text": c.claim_text,
                "deterministic_check_status": c.deterministic_check_status.value,
                "semantic_review_status": c.semantic_review_status,
                "referenced_numbers_json": json.dumps(
                    [n.model_dump(mode="json") for n in c.referenced_numbers]
                ),
                "evidence_gap_type": c.evidence_gap_type,
                "verification_notes": c.verification_notes,
                "evidence_links": [
                    {
                        "link_id": lnk.link_id,
                        "support_role": lnk.support_role.value,
                        "basis_match_status": lnk.basis_match_status,
                        "span_id": lnk.span_id,
                        "fact_id": lnk.fact_id,
                        "calc_id": lnk.calc_id,
                    }
                    for lnk in c.evidence_links
                ],
            }
        )
    return rows


def _build_deterministic_only_claims(packet: EvidencePacket) -> list[VerifiedClaim]:
    """Build explicit non-LLM summary claims for DETERMINISTIC_ONLY execution mode."""
    fin = packet.bundle.financial
    claims: list[VerifiedClaim] = []
    order = 1

    for metric in fin.computed_metrics[:6]:
        if metric.output_value is None:
            continue
        claims.append(
            VerifiedClaim(
                claim_id=f"clm_{uuid.uuid4().hex[:16]}",
                company_id=packet.company_id,
                brief_section=BriefSection.FINANCIAL_SNAPSHOT,
                display_order=order,
                epistemic_class=ResearchEpistemicClass.CALCULATED_METRIC,
                fact_attribution_kind=None,
                narrative_verdict=None,
                verdict_provenance=None,
                claim_text=(
                    f"[Deterministic] {metric.calc_metric_code} ({metric.reporting_period}, "
                    f"{metric.reporting_basis}, {metric.accounting_basis}): "
                    f"{metric.output_value} {metric.output_unit}."
                ),
                deterministic_check_status=DeterministicCheckStatus.PASSED,
                semantic_review_status="NOT_REVIEWED",
                referenced_numbers=[],
                verification_notes="Generated in explicit DETERMINISTIC_ONLY mode without LLM synthesis.",
                evidence_links=[
                    VerifiedEvidenceLink(
                        link_id=f"lnk_{uuid.uuid4().hex[:16]}",
                        anchor_kind=AnchorKind.CALC,
                        calc_id=metric.calc_id,
                        support_role=SupportRole.SUPPORTING_CALCULATION,
                        basis_match_status="MATCHES_RUN_BASIS",
                    )
                ],
            )
        )
        order += 1

    if not claims:
        for fact in fin.reported_facts[:5]:
            claims.append(
                VerifiedClaim(
                    claim_id=f"clm_{uuid.uuid4().hex[:16]}",
                    company_id=packet.company_id,
                    brief_section=BriefSection.FINANCIAL_SNAPSHOT,
                    display_order=order,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.STATUTORY_FINANCIAL_FACT,
                    narrative_verdict=None,
                    verdict_provenance=None,
                    claim_text=(
                        f"[Deterministic] Reported {fact.metric_code} ({fact.reporting_period}, "
                        f"{fact.reporting_basis}, {fact.accounting_standard}): "
                        f"INR {fact.display_value_crores} crore."
                    ),
                    deterministic_check_status=DeterministicCheckStatus.PASSED,
                    semantic_review_status="NOT_REVIEWED",
                    referenced_numbers=[],
                    verification_notes="Generated in explicit DETERMINISTIC_ONLY mode without LLM synthesis.",
                    evidence_links=[
                        VerifiedEvidenceLink(
                            link_id=f"lnk_{uuid.uuid4().hex[:16]}",
                            anchor_kind=AnchorKind.FACT,
                            fact_id=fact.fact_id,
                            support_role=SupportRole.REPORTED_FACT,
                            basis_match_status="MATCHES_RUN_BASIS",
                        )
                    ],
                )
            )
            order += 1

    for gap in fin.evidence_gaps[:3]:
        claims.append(
            VerifiedClaim(
                claim_id=f"clm_{uuid.uuid4().hex[:16]}",
                company_id=packet.company_id,
                brief_section=BriefSection.UNRESOLVED_UNCERTAINTIES,
                display_order=order,
                epistemic_class=ResearchEpistemicClass.UNRESOLVED_UNCERTAINTY,
                fact_attribution_kind=None,
                narrative_verdict=None,
                verdict_provenance=None,
                claim_text=f"[Deterministic Gap] {gap.target_dimension}: {gap.explanation}",
                deterministic_check_status=DeterministicCheckStatus.PASSED,
                semantic_review_status="NOT_REVIEWED",
                referenced_numbers=[],
                evidence_gap_type=gap.gap_type.value,
                verification_notes="Generated in explicit DETERMINISTIC_ONLY mode without LLM synthesis.",
                evidence_links=[],
            )
        )
        order += 1

    return claims


_STOPWORDS = frozenset(
    {
        "a", "about", "an", "and", "are", "as", "at", "be", "by", "compare",
        "compared", "did", "do", "does", "for", "from", "had", "has", "have",
        "how", "in", "indicate", "is", "it", "its", "of", "on", "or", "perform",
        "quarter", "show", "tell", "terms", "than", "that", "the", "their", "this",
        "to", "was", "were", "what", "when", "where", "which", "with",
    }
)


def _build_question_subqueries(query_text: str) -> list[tuple[str, list[str] | None]]:
    """Derive bounded positive BL-05.2 FTS5 sub-queries when a strict AND sentence returns 0 hits."""
    lower = query_text.lower()
    subqueries: list[tuple[str, list[str] | None]] = []
    narrative_roles = [
        BundledSectionRole.BUNDLED_PRESS_RELEASE.value,
        BundledSectionRole.ANNUAL_REPORT_MDA.value,
        BundledSectionRole.BUNDLED_FACT_SHEET.value,
    ]

    if "operating" in lower and ("profit" in lower or "margin" in lower):
        subqueries.append(("operating margin", narrative_roles))
    if "revenue" in lower:
        subqueries.append(("revenues", narrative_roles))
    if any(k in lower for k in ("commentary", "management", "outlook", "guidance", "quarter")):
        subqueries.append(("guidance", [BundledSectionRole.BUNDLED_PRESS_RELEASE.value]))
        subqueries.append(("large deal", [BundledSectionRole.BUNDLED_PRESS_RELEASE.value]))
        subqueries.append(("operating margins", [BundledSectionRole.BUNDLED_PRESS_RELEASE.value]))

    # Add cleaned keyword tokens from user query excluding stopwords/period tokens
    raw_tokens = re.findall(r"[A-Za-z]{4,}", query_text)
    cleaned_keywords: list[str] = []
    for tok in raw_tokens:
        tlow = tok.lower()
        if tlow not in _STOPWORDS and not re.match(r"^(fy|q[1-4])", tlow):
            if tlow not in cleaned_keywords:
                cleaned_keywords.append(tlow)
    for kw in cleaned_keywords[:4]:
        subqueries.append((kw, None))

    # Deduplicate preserving order
    seen: set[tuple[str, tuple[str, ...] | None]] = set()
    unique: list[tuple[str, list[str] | None]] = []
    for q, roles in subqueries:
        key = (q, tuple(roles) if roles else None)
        if key not in seen:
            seen.add(key)
            unique.append((q, roles))
    return unique[:8]


def _retrieve_documentary_with_question_fallback(
    conn: sqlite3.Connection,
    request: ResearchRunRequest,
    bundle: CombinedEvidenceBundle,
    focus_period: str | None,
) -> CombinedEvidenceBundle:
    """When a full NL question gets 0 FTS5 AND hits, query bounded topic terms via BL-05.2."""
    doc_resp = bundle.documentary
    if doc_resp is not None and len(doc_resp.hits) > 0:
        return bundle

    periods_filter = request.reporting_periods
    if periods_filter is None and focus_period and focus_period in bundle.financial.available_periods:
        periods_filter = [focus_period]

    subqueries = _build_question_subqueries(request.query_text)
    if not subqueries:
        return bundle

    merged_hits: dict[str, RetrievalHit] = {}
    last_resp: RetrievalSearchResponse | None = doc_resp

    def _run_batch(period_scope: list[str] | None) -> None:
        nonlocal last_resp
        for sub_q, roles in subqueries:
            if len(merged_hits) >= request.retrieval_limit * 2:
                break
            resp = search_evidence(
                conn,
                RetrievalSearchRequest(
                    company_id=request.company_id,
                    query=sub_q,
                    reporting_basis=request.reporting_basis,
                    reporting_periods=period_scope,
                    section_roles=roles,
                    include_cross_scope_context=True,
                    context_window=request.context_window,
                    limit=min(5, request.retrieval_limit),
                ),
            )
            last_resp = resp
            for hit in resp.hits:
                merged_hits.setdefault(hit.span_id, hit)

    _run_batch(periods_filter)
    if not merged_hits and periods_filter is not None:
        _run_batch(request.reporting_periods)

    if not merged_hits or last_resp is None:
        return bundle

    role_priority = {
        BundledSectionRole.BUNDLED_PRESS_RELEASE.value: 0,
        BundledSectionRole.ANNUAL_REPORT_MDA.value: 1,
        BundledSectionRole.BUNDLED_FACT_SHEET.value: 2,
        BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT.value: 3,
    }
    ordered_hits = sorted(
        merged_hits.values(),
        key=lambda h: (role_priority.get(h.section_role, 4), h.bm25_score, h.span_id),
    )[: request.retrieval_limit]

    updated_audit = last_resp.retrieval_audit.model_copy(
        update={
            "total_eligible_hits_after_dedup": len(merged_hits),
            "returned_hits_count": len(ordered_hits),
        }
    )
    base_doc = doc_resp if doc_resp is not None else last_resp
    updated_doc = base_doc.model_copy(
        update={
            "hits": ordered_hits,
            "evidence_gap_type": None,
            "evidence_gap_explanation": None,
            "retrieval_audit": updated_audit,
        }
    )
    return bundle.model_copy(update={"documentary": updated_doc})


def run_research_workflow(
    conn: sqlite3.Connection,
    request: ResearchRunRequest,
    *,
    provider: LLMProvider | None = None,
    repo_root: Path | None = None,
) -> ResearchRunResult:
    """Execute bounded evidence retrieval, optional Gemini synthesis, post-verification, and persistence."""
    run_id = f"run_{uuid.uuid4().hex[:16]}"
    created_at = _utc_now_iso()
    inferred_periods = infer_period_codes_from_query(request.query_text)
    effective_focus_period = request.focus_period or (inferred_periods[0] if inferred_periods else None)

    financial_req = FinancialRetrievalRequest(
        company_id=request.company_id,
        reporting_basis=request.reporting_basis,
        reporting_periods=request.reporting_periods,
        definition_selection_mode=DefinitionSelectionMode.ALL_ACTIVE,
        include_abstained_metrics=True,
        include_fact_abstentions=True,
        include_confirming_facts=True,
    )
    lexical_req = RetrievalSearchRequest(
        company_id=request.company_id,
        query=request.query_text,
        reporting_basis=request.reporting_basis,
        reporting_periods=request.reporting_periods,
        include_cross_scope_context=True,
        context_window=request.context_window,
        limit=request.retrieval_limit,
    )

    bundle = retrieve_company_evidence_bundle(
        conn,
        financial_request=financial_req,
        lexical_request=lexical_req,
    )
    bundle = _retrieve_documentary_with_question_fallback(
        conn,
        request,
        bundle,
        effective_focus_period,
    )
    packet = build_evidence_packet(
        bundle,
        query_text=request.query_text,
        focus_period=effective_focus_period,
    )

    if request.execution_mode == "DETERMINISTIC_ONLY":
        det_claims = _build_deterministic_only_claims(packet)
        run_status = (
            ResearchRunStatus.COMPLETED_DETERMINISTIC_ONLY
            if det_claims
            else ResearchRunStatus.FAILED
        )
        error_summary = (
            None
            if det_claims
            else "No deterministic facts, calculations, or gaps matched the requested company and basis."
        )
        run_row = {
            "run_id": run_id,
            "company_id": request.company_id,
            "reporting_basis": request.reporting_basis,
            "focus_period": packet.focus_period,
            "query_text": request.query_text,
            "execution_mode": "DETERMINISTIC_ONLY",
            "prompt_version": PROMPT_VERSION,
            "selected_doc_ids": list(packet.selected_doc_ids),
            "llm_provider": "NONE",
            "llm_model_id": "DETERMINISTIC_ONLY",
            "run_status": run_status.value,
            "error_summary": error_summary,
            "initiated_by_user_id": request.initiated_by_user_id,
            "created_at": created_at,
        }
        insert_research_run_with_claims(
            conn,
            run=run_row,
            claims=_claims_to_repo_dicts(det_claims),
        )
        return ResearchRunResult(
            run_id=run_id,
            company_id=request.company_id,
            reporting_basis=request.reporting_basis,
            focus_period=packet.focus_period,
            query_text=request.query_text,
            execution_mode="DETERMINISTIC_ONLY",
            prompt_version=PROMPT_VERSION,
            llm_provider="NONE",
            llm_model_id="DETERMINISTIC_ONLY",
            run_status=run_status,
            created_at=created_at,
            error_summary=error_summary,
            passed_claims_count=len(det_claims),
            downgraded_claims_count=0,
            rejected_policy_claims_count=0,
            claims=det_claims,
            evidence_bundle=bundle,
        )

    # LLM_SYNTHESIS mode — honest failure if unconfigured or upstream call fails.
    min_output_tokens = 4096
    active_provider = provider
    provider_name = provider.provider_name if provider is not None else "unconfigured"
    model_id = provider.model_id if provider is not None else "unconfigured"
    request_max_output_tokens = min_output_tokens

    try:
        if active_provider is None:
            config = LLMConfig.from_env(repo_root)
            provider_name = config.provider
            model_id = config.model_id
            request_max_output_tokens = max(min_output_tokens, config.max_output_tokens)
            active_provider = create_llm_provider(config)

        system_instruction, user_prompt = build_synthesis_prompts(packet)
        llm_request = LLMRequest(
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            response_schema=GEMINI_RESEARCH_BRIEF_RESPONSE_SCHEMA,
            temperature=0.0,
            max_output_tokens=request_max_output_tokens,
        )
        llm_response = active_provider.generate_structured(llm_request, DraftResearchBrief)
    except LLMError as exc:
        safe_error = redact_secrets(str(exc))[:500]
        run_row = {
            "run_id": run_id,
            "company_id": request.company_id,
            "reporting_basis": request.reporting_basis,
            "focus_period": packet.focus_period,
            "query_text": request.query_text,
            "execution_mode": "LLM_SYNTHESIS",
            "prompt_version": PROMPT_VERSION,
            "selected_doc_ids": list(packet.selected_doc_ids),
            "llm_provider": provider_name,
            "llm_model_id": model_id,
            "run_status": ResearchRunStatus.FAILED.value,
            "error_summary": safe_error,
            "initiated_by_user_id": request.initiated_by_user_id,
            "created_at": created_at,
        }
        insert_research_run_with_claims(conn, run=run_row, claims=[])
        return ResearchRunResult(
            run_id=run_id,
            company_id=request.company_id,
            reporting_basis=request.reporting_basis,
            focus_period=packet.focus_period,
            query_text=request.query_text,
            execution_mode="LLM_SYNTHESIS",
            prompt_version=PROMPT_VERSION,
            llm_provider=provider_name,
            llm_model_id=model_id,
            run_status=ResearchRunStatus.FAILED,
            created_at=created_at,
            error_summary=safe_error,
            claims=[],
            evidence_bundle=bundle,
        )

    verification = verify_draft_brief(llm_response.parsed, packet)
    run_row = {
        "run_id": run_id,
        "company_id": request.company_id,
        "reporting_basis": request.reporting_basis,
        "focus_period": packet.focus_period,
        "query_text": request.query_text,
        "execution_mode": "LLM_SYNTHESIS",
        "prompt_version": PROMPT_VERSION,
        "selected_doc_ids": list(packet.selected_doc_ids),
        "llm_provider": llm_response.provider,
        "llm_model_id": llm_response.model_id,
        "run_status": verification.run_status.value,
        "input_tokens": llm_response.input_tokens,
        "output_tokens": llm_response.output_tokens,
        "latency_ms": llm_response.latency_ms,
        "error_summary": verification.error_summary,
        "initiated_by_user_id": request.initiated_by_user_id,
        "created_at": created_at,
    }
    insert_research_run_with_claims(
        conn,
        run=run_row,
        claims=_claims_to_repo_dicts(verification.claims),
    )

    return ResearchRunResult(
        run_id=run_id,
        company_id=request.company_id,
        reporting_basis=request.reporting_basis,
        focus_period=packet.focus_period,
        query_text=request.query_text,
        execution_mode="LLM_SYNTHESIS",
        prompt_version=PROMPT_VERSION,
        llm_provider=llm_response.provider,
        llm_model_id=llm_response.model_id,
        run_status=verification.run_status,
        created_at=created_at,
        input_tokens=llm_response.input_tokens,
        output_tokens=llm_response.output_tokens,
        latency_ms=llm_response.latency_ms,
        error_summary=verification.error_summary,
        passed_claims_count=verification.passed_count,
        downgraded_claims_count=verification.downgraded_count,
        rejected_policy_claims_count=verification.rejected_policy_count,
        claims=verification.claims,
        evidence_bundle=bundle,
    )
