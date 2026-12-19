# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Unit tests for T2: EvidencePacket, deterministic post-verifier V-01..V-07, and bounded research service."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from app.core.section_classification import BundledSectionRole, DocumentType, SpanKind
from app.core.units import RawMonetaryUnit
from app.db.connection import init_schema, open_connection
from app.db.repository import (
    get_research_run_with_provenance,
    insert_classified_evidence_span,
    insert_company,
    insert_financial_fact_with_unit_normalisation,
    insert_source_document,
    upsert_calculated_metric_with_inputs,
)
from app.llm import LLMRequest, LLMResponse, LLMTransportError
from app.research import (
    REDACTED_ADVISORY_TEXT,
    AnchorKind,
    BriefSection,
    DeterministicCheckStatus,
    DraftClaim,
    DraftEvidenceLink,
    DraftFactAttributionKind,
    DraftReferencedNumber,
    DraftResearchBrief,
    NarrativeVerdict,
    ResearchEpistemicClass,
    ResearchRunRequest,
    ResearchRunStatus,
    SupportRole,
    VerdictProvenance,
    run_research_workflow,
)


class _StubLLMProvider:
    def __init__(self, payload: DraftResearchBrief | Exception) -> None:
        self._payload = payload
        self.last_request: LLMRequest | None = None

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_id(self) -> str:
        return "gemini-2.5-flash"

    def generate_structured(self, request: LLMRequest, response_model: type[DraftResearchBrief]) -> LLMResponse[DraftResearchBrief]:
        self.last_request = request
        if isinstance(self._payload, Exception):
            raise self._payload
        return LLMResponse(
            provider=self.provider_name,
            model_id=self.model_id,
            parsed=self._payload,
            raw_text_excerpt='{"claims": [...]}',
            input_tokens=150,
            output_tokens=90,
            latency_ms=120,
            finish_reason="STOP",
        )


def _seed_v5_research_db(db_file: Path) -> sqlite3.Connection:
    conn = open_connection(db_file)
    init_schema(conn)

    insert_company(
        conn,
        company_id="comp_infy",
        legal_name="Infosys Limited",
        isin="INE009A01021",
        nse_symbol="INFY",
        bse_scrip_code="500209",
        sector="IT",
        created_at="2026-12-18T10:00:00Z",
    )

    docs = [
        ("INFY-Q2-FY27-OUTCOME", "comp_infy", DocumentType.QUARTERLY_FINANCIAL_RESULTS, "2026-10-15", "FY2027", "FY2027-Q2", "BOTH", "1" * 64, "EXTRACTED"),
        ("INFY-Q1-FY27-OUTCOME", "comp_infy", DocumentType.QUARTERLY_FINANCIAL_RESULTS, "2026-07-18", "FY2027", "FY2027-Q1", "BOTH", "2" * 64, "EXTRACTED"),
    ]
    for doc_id, cid, dtype, pub, fy, per, scope, sha, status in docs:
        insert_source_document(
            conn,
            document_id=doc_id,
            company_id=cid,
            source_organisation="NSE",
            source_url=f"https://example.org/{doc_id}.pdf",
            original_filename=f"{doc_id}.pdf",
            document_type=dtype,
            published_at=pub,
            retrieved_at="2026-12-18T10:00:00Z",
            financial_year=fy,
            reporting_period=per,
            reporting_basis_scope=scope,
            sha256_hash=sha,
            storage_rel_path=f"data/raw/{doc_id}.pdf",
            page_count=50,
            ingestion_status=status,
        )

    spans = [
        ("spn_q2_stat", "comp_infy", "INFY-Q2-FY27-OUTCOME", 162, SpanKind.TABLE_ROW, BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT, "Condensed Consolidated Statement of Profit and Loss", "Revenue from operations 49,244 INR crores"),
        ("spn_q2_pr", "comp_infy", "INFY-Q2-FY27-OUTCOME", 25, SpanKind.COMMENTARY_BLOCK, BundledSectionRole.BUNDLED_PRESS_RELEASE, "IFRS - INR Press Release", "Management noted operating margin resilience at 21.0% with strong large deal momentum."),
        ("spn_q1_stat", "comp_infy", "INFY-Q1-FY27-OUTCOME", 160, SpanKind.TABLE_ROW, BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT, "Condensed Consolidated Statement of Profit and Loss", "Revenue from operations 47,100 INR crores"),
    ]
    for sid, cid, did, pg, skind, srole, heading, quote in spans:
        insert_classified_evidence_span(
            conn,
            span_id=sid,
            company_id=cid,
            document_id=did,
            page_number=pg,
            span_kind=skind,
            section_role=srole,
            section_heading=heading,
            bbox_json=json.dumps([40.0, 100.0, 540.0, 130.0]),
            verbatim_quote=quote,
            extraction_method="pymupdf-coords-v1",
            created_at="2026-12-18T10:01:00Z",
        )

    facts = [
        ("fct_q2_rev", "INFY-Q2-FY27-OUTCOME", "spn_q2_stat", "REVENUE", "Revenue from operations", "IND_AS", "CONSOLIDATED", "FY2027", "FY2027-Q2", "2026-09-30", "49,244"),
        ("fct_q2_da", "INFY-Q2-FY27-OUTCOME", "spn_q2_stat", "DEPRECIATION_AMORTISATION", "Depreciation and amortisation", "IND_AS", "CONSOLIDATED", "FY2027", "FY2027-Q2", "2026-09-30", "1,359"),
        ("fct_q2_op_ifrs", "INFY-Q2-FY27-OUTCOME", "spn_q2_stat", "OPERATING_PROFIT_REPORTED", "Operating profit", "IFRS_INR", "CONSOLIDATED", "FY2027", "FY2027-Q2", "2026-09-30", "10,330"),
        ("fct_q1_rev", "INFY-Q1-FY27-OUTCOME", "spn_q1_stat", "REVENUE", "Revenue from operations", "IND_AS", "CONSOLIDATED", "FY2027", "FY2027-Q1", "2026-06-30", "47,100"),
    ]
    for fid, did, sid, mcode, label, std, basis, fy, per, pend, val in facts:
        insert_financial_fact_with_unit_normalisation(
            conn,
            fact_id=fid,
            company_id="comp_infy",
            document_id=did,
            evidence_span_id=sid,
            metric_code=mcode,
            source_metric_label=label,
            accounting_standard=std,
            reporting_basis=basis,
            financial_year=fy,
            reporting_period=per,
            period_type="Q",
            period_end=pend,
            raw_value_text=val,
            raw_unit=RawMonetaryUnit.CRORES,
            currency="INR",
            extraction_method="test",
            validation_status="AUTO_VALIDATED",
            created_at="2026-12-18T10:02:00Z",
        )

    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_q2_ebitda",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="EBITDA_DERIVED",
        formula_lineage_id="ebitda_derived_ifrs_op_plus_indas_da",
        formula_version="ebitda_from_ifrs_op_rep_plus_indas_da_v1",
        metric_definition_note="Internally derived EBITDA proxy: IFRS Operating Profit + Ind AS D&A.",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 + 1359",
        computation_status="COMPUTED",
        output_value="11689",
        output_unit="INR_CRORES",
        computed_at="2026-12-18T10:03:00Z",
        inputs=[
            ("CURRENT_OPERATING_PROFIT_REPORTED", "fct_q2_op_ifrs"),
            ("CURRENT_DEPRECIATION_AMORTISATION", "fct_q2_da"),
        ],
    )
    return conn


def test_grounded_research_run_persists_verified_claims_and_provenance(tmp_path: Path) -> None:
    conn = _seed_v5_research_db(tmp_path / "t2_valid.sqlite3")
    try:
        draft = DraftResearchBrief(
            claims=[
                DraftClaim(
                    brief_section=BriefSection.FINANCIAL_SNAPSHOT,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.STATUTORY_FINANCIAL_FACT,
                    claim_text="Consolidated Q2 FY27 revenue from operations was INR 49,244 crore.",
                    referenced_numbers=[
                        DraftReferencedNumber(
                            anchor_id="fct_q2_rev",
                            label="Q2 FY27 Revenue",
                            value_text="49,244",
                            unit="INR_CRORES",
                            reporting_period="FY2027-Q2",
                        )
                    ],
                    evidence_links=[
                        DraftEvidenceLink(
                            anchor_kind=AnchorKind.FACT,
                            anchor_id="fct_q2_rev",
                            support_role=SupportRole.REPORTED_FACT,
                        )
                    ],
                ),
                DraftClaim(
                    brief_section=BriefSection.NARRATIVE_VS_NUMBERS,
                    epistemic_class=ResearchEpistemicClass.MODEL_INTERPRETATION,
                    narrative_verdict=NarrativeVerdict.SUPPORTED,
                    verdict_provenance=VerdictProvenance.MODEL_ASSESSED,
                    claim_text="Management commentary highlights operating margin resilience consistent with derived EBITDA proxy of INR 11,689 crore.",
                    referenced_numbers=[
                        DraftReferencedNumber(
                            anchor_id="calc_q2_ebitda",
                            label="Derived EBITDA Proxy",
                            value_text="11,689",
                            unit="INR_CRORES",
                            reporting_period="FY2027-Q2",
                        )
                    ],
                    evidence_links=[
                        DraftEvidenceLink(
                            anchor_kind=AnchorKind.SPAN,
                            anchor_id="spn_q2_pr",
                            support_role=SupportRole.MANAGEMENT_NARRATIVE,
                        ),
                        DraftEvidenceLink(
                            anchor_kind=AnchorKind.CALC,
                            anchor_id="calc_q2_ebitda",
                            support_role=SupportRole.SUPPORTING_CALCULATION,
                        ),
                    ],
                ),
            ]
        )

        stub = _StubLLMProvider(draft)
        result = run_research_workflow(
            conn,
            ResearchRunRequest(
                company_id="comp_infy",
                query_text="operating margin resilience",
                reporting_basis="CONSOLIDATED",
                focus_period="FY2027-Q2",
            ),
            provider=stub,
        )

        assert stub.last_request is not None
        assert stub.last_request.max_output_tokens is not None
        assert stub.last_request.max_output_tokens >= 4096
        assert result.run_status == ResearchRunStatus.COMPLETED_CHECKS_PASSED
        assert result.passed_claims_count == 2
        assert result.downgraded_claims_count == 0
        assert all(c.semantic_review_status == "NOT_REVIEWED" for c in result.claims)

        persisted = get_research_run_with_provenance(conn, run_id=result.run_id)
        assert persisted is not None
        assert persisted["run_status"] == "COMPLETED_CHECKS_PASSED"
        assert len(persisted["claims"]) == 2
        assert len(persisted["claims"][1]["evidence_links"]) == 2
    finally:
        conn.close()


def test_verifier_enforces_number_to_anchor_vague_prose_proxy_and_non_advisory(tmp_path: Path) -> None:
    conn = _seed_v5_research_db(tmp_path / "t2_checks.sqlite3")
    try:
        draft = DraftResearchBrief(
            claims=[
                # 1. Valid baseline claim so run completes WITH_DOWNGRADES instead of total FAILED
                DraftClaim(
                    brief_section=BriefSection.FINANCIAL_SNAPSHOT,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.STATUTORY_FINANCIAL_FACT,
                    claim_text="Consolidated Q2 FY27 revenue stood at INR 49,244 crore.",
                    referenced_numbers=[
                        DraftReferencedNumber(
                            anchor_id="fct_q2_rev",
                            label="Revenue",
                            value_text="49,244",
                            unit="INR_CRORES",
                            reporting_period="FY2027-Q2",
                        )
                    ],
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_rev", support_role=SupportRole.REPORTED_FACT)
                    ],
                ),
                # 2. V-02 Wrong anchor: cites Q1 fact value while linked to Q2 period
                DraftClaim(
                    brief_section=BriefSection.FINANCIAL_SNAPSHOT,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.STATUTORY_FINANCIAL_FACT,
                    claim_text="Q2 FY27 revenue was INR 47,100 crore.",
                    referenced_numbers=[
                        DraftReferencedNumber(
                            anchor_id="fct_q2_rev",
                            label="Revenue",
                            value_text="47,100",
                            unit="INR_CRORES",
                            reporting_period="FY2027-Q2",
                        )
                    ],
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_rev", support_role=SupportRole.REPORTED_FACT)
                    ],
                ),
                # 3. V-03 Derived proxy mislabelled as reported EBITDA
                DraftClaim(
                    brief_section=BriefSection.DEFINITION_AND_SCOPE_NOTES,
                    epistemic_class=ResearchEpistemicClass.CALCULATED_METRIC,
                    claim_text="Company reported EBITDA of INR 11,689 crore in Q2 FY27.",
                    referenced_numbers=[
                        DraftReferencedNumber(
                            anchor_id="calc_q2_ebitda",
                            label="EBITDA",
                            value_text="11,689",
                            unit="INR_CRORES",
                            reporting_period="FY2027-Q2",
                        )
                    ],
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.CALC, anchor_id="calc_q2_ebitda", support_role=SupportRole.SUPPORTING_CALCULATION)
                    ],
                ),
                # 4. V-04 Vague quantitative prose
                DraftClaim(
                    brief_section=BriefSection.NARRATIVE_VS_NUMBERS,
                    epistemic_class=ResearchEpistemicClass.MODEL_INTERPRETATION,
                    narrative_verdict=NarrativeVerdict.PARTIALLY_SUPPORTED,
                    verdict_provenance=VerdictProvenance.MODEL_ASSESSED,
                    claim_text="Management implied margin resilience grew in the high single digits.",
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.SPAN, anchor_id="spn_q2_pr", support_role=SupportRole.MANAGEMENT_NARRATIVE)
                    ],
                ),
                # 5. V-07 Indirect investment advice — MUST redact claim_text completely
                DraftClaim(
                    brief_section=BriefSection.NARRATIVE_VS_NUMBERS,
                    epistemic_class=ResearchEpistemicClass.MODEL_INTERPRETATION,
                    narrative_verdict=NarrativeVerdict.SUPPORTED,
                    verdict_provenance=VerdictProvenance.MODEL_ASSESSED,
                    claim_text="The stock appears undervalued with strong upside potential and investors should accumulate on dips.",
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.SPAN, anchor_id="spn_q2_pr", support_role=SupportRole.MANAGEMENT_NARRATIVE)
                    ],
                ),
            ]
        )

        result = run_research_workflow(
            conn,
            ResearchRunRequest(
                company_id="comp_infy",
                query_text="operating margin resilience",
                reporting_basis="CONSOLIDATED",
            ),
            provider=_StubLLMProvider(draft),
        )

        assert result.run_status == ResearchRunStatus.COMPLETED_WITH_DOWNGRADES
        assert result.passed_claims_count == 1
        assert result.downgraded_claims_count == 3
        assert result.rejected_policy_claims_count == 1

        # Verify V-07 claim text is completely redacted in memory and DB
        advisory_claim = result.claims[4]
        assert advisory_claim.deterministic_check_status == DeterministicCheckStatus.REJECTED_POLICY_VIOLATION
        assert advisory_claim.claim_text == REDACTED_ADVISORY_TEXT
        assert "undervalued" not in advisory_claim.claim_text.lower()
        assert advisory_claim.narrative_verdict is None
        assert advisory_claim.verdict_provenance is None

        persisted = get_research_run_with_provenance(conn, run_id=result.run_id)
        assert persisted is not None
        by_id = {c["claim_id"]: c for c in persisted["claims"]}
        db_adv = by_id[advisory_claim.claim_id]
        assert db_adv["claim_text"] == REDACTED_ADVISORY_TEXT
        assert db_adv["epistemic_class"] == "UNRESOLVED_UNCERTAINTY"
    finally:
        conn.close()


def test_honest_failure_when_llm_unconfigured_or_errors_or_all_claims_fail(tmp_path: Path) -> None:
    conn = _seed_v5_research_db(tmp_path / "t2_fail.sqlite3")
    try:
        # 1. Provider not configured (fake repo root without .env)
        missing_result = run_research_workflow(
            conn,
            ResearchRunRequest(
                company_id="comp_infy",
                query_text="operating margin",
                reporting_basis="CONSOLIDATED",
            ),
            repo_root=tmp_path,
        )
        assert missing_result.run_status == ResearchRunStatus.FAILED
        assert "not configured" in (missing_result.error_summary or "")
        assert missing_result.claims == []

        # 2. Upstream transport error persists FAILED with secret redaction
        err_result = run_research_workflow(
            conn,
            ResearchRunRequest(
                company_id="comp_infy",
                query_text="operating margin",
                reporting_basis="CONSOLIDATED",
            ),
            provider=_StubLLMProvider(
                LLMTransportError("Upstream error using AIzaSyLeakAttempt1234567890", status_code=503)
            ),
        )
        assert err_result.run_status == ResearchRunStatus.FAILED
        assert "AIzaSy" not in (err_result.error_summary or "")

        # 3. All draft claims fail V-01 -> run_status MUST be FAILED (not COMPLETED)
        all_bad = DraftResearchBrief(
            claims=[
                DraftClaim(
                    brief_section=BriefSection.FINANCIAL_SNAPSHOT,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.STATUTORY_FINANCIAL_FACT,
                    claim_text="Hallucinated revenue INR 999,999 crore.",
                    referenced_numbers=[
                        DraftReferencedNumber(
                            anchor_id="fct_does_not_exist",
                            label="Revenue",
                            value_text="999,999",
                            unit="INR_CRORES",
                            reporting_period="FY2027-Q2",
                        )
                    ],
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_does_not_exist", support_role=SupportRole.REPORTED_FACT)
                    ],
                )
            ]
        )
        bad_result = run_research_workflow(
            conn,
            ResearchRunRequest(
                company_id="comp_infy",
                query_text="operating margin",
                reporting_basis="CONSOLIDATED",
            ),
            provider=_StubLLMProvider(all_bad),
        )
        assert bad_result.run_status == ResearchRunStatus.FAILED
        assert bad_result.passed_claims_count == 0
    finally:
        conn.close()


def test_explicit_deterministic_only_mode_works_without_llm(tmp_path: Path) -> None:
    conn = _seed_v5_research_db(tmp_path / "t2_det.sqlite3")
    try:
        result = run_research_workflow(
            conn,
            ResearchRunRequest(
                company_id="comp_infy",
                query_text="operating margin",
                reporting_basis="CONSOLIDATED",
                execution_mode="DETERMINISTIC_ONLY",
            ),
            repo_root=tmp_path,
        )
        assert result.run_status == ResearchRunStatus.COMPLETED_DETERMINISTIC_ONLY
        assert result.llm_provider == "NONE"
        assert result.llm_model_id == "DETERMINISTIC_ONLY"
        assert len(result.claims) >= 1
    finally:
        conn.close()


def test_nl_question_fallback_retrieves_q2_press_release_and_range_quotes(tmp_path: Path) -> None:
    conn = _seed_v5_research_db(tmp_path / "t2_nl_fallback.sqlite3")
    try:
        # Insert a realistic Q2 FY27 press-release guidance & large-deal span plus a Standalone span
        insert_classified_evidence_span(
            conn,
            span_id="spn_q2_pr_guidance",
            company_id="comp_infy",
            document_id="INFY-Q2-FY27-OUTCOME",
            page_number=25,
            span_kind=SpanKind.COMMENTARY_BLOCK,
            section_role=BundledSectionRole.BUNDLED_PRESS_RELEASE,
            section_heading="IFRS - INR Press Release",
            bbox_json=json.dumps([40.0, 140.0, 540.0, 180.0]),
            verbatim_quote="FY 27 revenue guidance revised to 1%-2% and large deal TCV reached $5.2 billion.",
            extraction_method="pymupdf-coords-v1",
            created_at="2026-12-18T10:01:00Z",
        )
        insert_classified_evidence_span(
            conn,
            span_id="spn_q2_sa_other",
            company_id="comp_infy",
            document_id="INFY-Q2-FY27-OUTCOME",
            page_number=170,
            span_kind=SpanKind.COMMENTARY_BLOCK,
            section_role=BundledSectionRole.BUNDLED_FACT_SHEET,
            section_heading="Condensed Standalone Statement of Profit and Loss",
            bbox_json=json.dumps([40.0, 200.0, 540.0, 230.0]),
            verbatim_quote="Standalone revenue commentary mentioned 1%-2% guidance.",
            extraction_method="pymupdf-coords-v1",
            created_at="2026-12-18T10:01:00Z",
        )

        # Ask a long natural-language question whose raw AND conjunction has 0 matches
        nl_question = (
            "How did Infosys perform in Q2 FY27 compared with Q2 FY26 in terms of revenue, "
            "operating profit, and PAT, and what does management's commentary indicate about the quarter?"
        )
        draft = DraftResearchBrief(
            claims=[
                # Attributed management quote referencing numeric range 1%-2% from BUNDLED_PRESS_RELEASE
                DraftClaim(
                    brief_section=BriefSection.NARRATIVE_VS_NUMBERS,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT,
                    claim_text="Management revised FY27 revenue guidance to 1%-2% and reported Q2 large deal TCV of $5.2 billion.",
                    referenced_numbers=[
                        DraftReferencedNumber(
                            anchor_id="spn_q2_pr_guidance",
                            label="FY27 Revenue Guidance",
                            value_text="1%-2%",
                            unit="PERCENT",
                            reporting_period="FY2027",
                        ),
                        DraftReferencedNumber(
                            anchor_id="spn_q2_pr_guidance",
                            label="Q2 Large Deal TCV",
                            value_text="5.2",
                            unit="USD_BILLIONS",
                            reporting_period="FY2027-Q2",
                        ),
                    ],
                    evidence_links=[
                        DraftEvidenceLink(
                            anchor_kind=AnchorKind.SPAN,
                            anchor_id="spn_q2_pr_guidance",
                            support_role=SupportRole.MANAGEMENT_NARRATIVE,
                        )
                    ],
                ),
                # Multi-number fabrication check: 1%-99% must FAIL because 99 is absent from span!
                DraftClaim(
                    brief_section=BriefSection.NARRATIVE_VS_NUMBERS,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT,
                    claim_text="Management revised FY27 revenue guidance to 1%-99%.",
                    referenced_numbers=[
                        DraftReferencedNumber(
                            anchor_id="spn_q2_pr_guidance",
                            label="Fabricated Guidance Range",
                            value_text="1%-99%",
                            unit="PERCENT",
                            reporting_period="FY2027",
                        )
                    ],
                    evidence_links=[
                        DraftEvidenceLink(
                            anchor_kind=AnchorKind.SPAN,
                            anchor_id="spn_q2_pr_guidance",
                            support_role=SupportRole.MANAGEMENT_NARRATIVE,
                        )
                    ],
                ),
            ]
        )

        result = run_research_workflow(
            conn,
            ResearchRunRequest(
                company_id="comp_infy",
                query_text=nl_question,
                reporting_basis="CONSOLIDATED",
            ),
            provider=_StubLLMProvider(draft),
        )

        assert result.focus_period == "FY2027-Q2"
        assert result.evidence_bundle.documentary is not None
        hit_ids = {h.span_id for h in result.evidence_bundle.documentary.hits}
        assert "spn_q2_pr_guidance" in hit_ids
        assert result.claims[0].deterministic_check_status == DeterministicCheckStatus.PASSED
        assert result.claims[1].deterministic_check_status == DeterministicCheckStatus.FAILED
    finally:
        conn.close()


def test_evidence_packet_prioritises_focus_period_before_slicing(tmp_path: Path) -> None:
    conn = _seed_v5_research_db(tmp_path / "t2_prio.sqlite3")
    try:
        from app.research import build_evidence_packet
        from app.retrieval.financial_models import DefinitionSelectionMode, FinancialRetrievalRequest
        from app.retrieval.financial_retriever import retrieve_company_evidence_bundle

        bundle = retrieve_company_evidence_bundle(
            conn,
            financial_request=FinancialRetrievalRequest(
                company_id="comp_infy",
                reporting_basis="CONSOLIDATED",
                definition_selection_mode=DefinitionSelectionMode.ALL_ACTIVE,
            ),
            lexical_request=None,
        )
        # Tight slice max_facts=3 must still include FY2027-Q2 facts ahead of FY2027-Q1
        packet = build_evidence_packet(
            bundle,
            query_text="How did Q2 FY27 perform?",
            focus_period="FY2027-Q2",
            max_facts=3,
        )
        assert "fct_q2_rev" in packet.anchors
        assert "fct_q1_rev" not in packet.anchors
    finally:
        conn.close()


def test_t21_prompt_contract_and_accounting_standard_separation(tmp_path: Path) -> None:
    conn = _seed_v5_research_db(tmp_path / "t21_std_sep.sqlite3")
    try:
        from app.research import PROMPT_VERSION, build_evidence_packet, build_synthesis_prompts
        from app.retrieval.financial_models import DefinitionSelectionMode, FinancialRetrievalRequest
        from app.retrieval.financial_retriever import retrieve_company_evidence_bundle

        assert PROMPT_VERSION == "bl05_t2_v3"
        bundle = retrieve_company_evidence_bundle(
            conn,
            financial_request=FinancialRetrievalRequest(
                company_id="comp_infy",
                reporting_basis="CONSOLIDATED",
                definition_selection_mode=DefinitionSelectionMode.ALL_ACTIVE,
            ),
            lexical_request=None,
        )
        packet = build_evidence_packet(bundle, query_text="Q2 FY27 performance", focus_period="FY2027-Q2")
        sys_inst, usr_prompt = build_synthesis_prompts(packet)
        assert "SEPARATE `VERIFIED_FACT` claims for statutory figures belonging to different accounting standards" in sys_inst
        assert "NEVER combine `IND_AS` and `IFRS_INR` `FACT` anchors under `VERIFIED_FACT`" in sys_inst
        assert "NEVER create a `MODEL_INTERPRETATION` claim merely to bypass V-03" in sys_inst
        assert "MUST ALSO appear in that exact claim's `evidence_links`" in sys_inst
        assert "narrative_verdict=null" in sys_inst
        assert "Optional `DEFINITION_AND_SCOPE_NOTES`" in usr_prompt

        # Separate IND_AS and IFRS_INR VERIFIED_FACT claims must both PASS V-03
        separate_draft = DraftResearchBrief(
            claims=[
                DraftClaim(
                    brief_section=BriefSection.FINANCIAL_SNAPSHOT,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.STATUTORY_FINANCIAL_FACT,
                    claim_text="Under IND_AS, consolidated Q2 FY27 revenue was INR 49,244 crore.",
                    referenced_numbers=[
                        DraftReferencedNumber(
                            anchor_id="fct_q2_rev",
                            label="IND_AS Revenue",
                            value_text="49,244",
                            unit="CRORES",
                            reporting_period="FY2027-Q2",
                        )
                    ],
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_rev", support_role=SupportRole.REPORTED_FACT)
                    ],
                ),
                DraftClaim(
                    brief_section=BriefSection.FINANCIAL_SNAPSHOT,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.STATUTORY_FINANCIAL_FACT,
                    claim_text="Under IFRS_INR, consolidated Q2 FY27 reported operating profit was INR 10,330 crore.",
                    referenced_numbers=[
                        DraftReferencedNumber(
                            anchor_id="fct_q2_op_ifrs",
                            label="IFRS_INR Operating Profit",
                            value_text="10,330",
                            unit="CRORES",
                            reporting_period="FY2027-Q2",
                        )
                    ],
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_op_ifrs", support_role=SupportRole.REPORTED_FACT)
                    ],
                ),
            ]
        )
        ok_res = run_research_workflow(
            conn,
            ResearchRunRequest(company_id="comp_infy", query_text="revenue", reporting_basis="CONSOLIDATED", focus_period="FY2027-Q2"),
            provider=_StubLLMProvider(separate_draft),
        )
        assert ok_res.run_status == ResearchRunStatus.COMPLETED_CHECKS_PASSED
        assert ok_res.passed_claims_count == 2
        assert ok_res.downgraded_claims_count == 0

        # Mixing IND_AS and IFRS_INR in one VERIFIED_FACT claim MUST STILL FAIL V-03
        mixed_draft = DraftResearchBrief(
            claims=[
                DraftClaim(
                    brief_section=BriefSection.FINANCIAL_SNAPSHOT,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.STATUTORY_FINANCIAL_FACT,
                    claim_text="Revenue was INR 49,244 crore and operating profit was INR 10,330 crore.",
                    referenced_numbers=[
                        DraftReferencedNumber(anchor_id="fct_q2_rev", label="Revenue", value_text="49,244", unit="CRORES", reporting_period="FY2027-Q2"),
                        DraftReferencedNumber(anchor_id="fct_q2_op_ifrs", label="Operating profit", value_text="10,330", unit="CRORES", reporting_period="FY2027-Q2"),
                    ],
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_rev", support_role=SupportRole.REPORTED_FACT),
                        DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_op_ifrs", support_role=SupportRole.REPORTED_FACT),
                    ],
                )
            ]
        )
        bad_res = run_research_workflow(
            conn,
            ResearchRunRequest(company_id="comp_infy", query_text="revenue", reporting_basis="CONSOLIDATED", focus_period="FY2027-Q2"),
            provider=_StubLLMProvider(mixed_draft),
        )
        assert bad_res.run_status == ResearchRunStatus.FAILED
        assert bad_res.claims[0].deterministic_check_status == DeterministicCheckStatus.FAILED
        assert "V-03" in (bad_res.claims[0].verification_notes or "")
    finally:
        conn.close()


def test_t21_commentary_link_completeness_and_narrative_classification(tmp_path: Path) -> None:
    conn = _seed_v5_research_db(tmp_path / "t21_commentary.sqlite3")
    try:
        # 1. Properly attributed management statement (narrative_verdict=None) + MODEL_INTERPRETATION pass V-02/V-05
        valid_draft = DraftResearchBrief(
            claims=[
                DraftClaim(
                    brief_section=BriefSection.NARRATIVE_VS_NUMBERS,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT,
                    narrative_verdict=None,
                    verdict_provenance=None,
                    claim_text="Management press release commentary highlighted operating margin resilience at 21.0%.",
                    referenced_numbers=[
                        DraftReferencedNumber(
                            anchor_id="spn_q2_pr",
                            label="Press Release Operating Margin",
                            value_text="21.0%",
                            unit="PERCENT",
                            reporting_period="FY2027-Q2",
                        )
                    ],
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.SPAN, anchor_id="spn_q2_pr", support_role=SupportRole.MANAGEMENT_NARRATIVE)
                    ],
                ),
                DraftClaim(
                    brief_section=BriefSection.NARRATIVE_VS_NUMBERS,
                    epistemic_class=ResearchEpistemicClass.MODEL_INTERPRETATION,
                    narrative_verdict=NarrativeVerdict.SUPPORTED,
                    verdict_provenance=VerdictProvenance.MODEL_ASSESSED,
                    claim_text="Management margin commentary aligns with derived EBITDA proxy of INR 11,689 crore.",
                    referenced_numbers=[
                        DraftReferencedNumber(
                            anchor_id="calc_q2_ebitda",
                            label="Derived EBITDA Proxy",
                            value_text="11,689",
                            unit="INR_CRORES",
                            reporting_period="FY2027-Q2",
                        )
                    ],
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.SPAN, anchor_id="spn_q2_pr", support_role=SupportRole.MANAGEMENT_NARRATIVE),
                        DraftEvidenceLink(anchor_kind=AnchorKind.CALC, anchor_id="calc_q2_ebitda", support_role=SupportRole.SUPPORTING_CALCULATION),
                    ],
                ),
            ]
        )
        ok_res = run_research_workflow(
            conn,
            ResearchRunRequest(company_id="comp_infy", query_text="operating margin resilience", reporting_basis="CONSOLIDATED", focus_period="FY2027-Q2"),
            provider=_StubLLMProvider(valid_draft),
        )
        assert ok_res.run_status == ResearchRunStatus.COMPLETED_CHECKS_PASSED
        assert ok_res.passed_claims_count == 2

        # 2. Unlinked FACT in referenced_numbers + narrative_verdict on VERIFIED_FACT MUST STILL FAIL V-02 & V-05
        defective_draft = DraftResearchBrief(
            claims=[
                DraftClaim(
                    brief_section=BriefSection.NARRATIVE_VS_NUMBERS,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT,
                    narrative_verdict=NarrativeVerdict.SUPPORTED,
                    verdict_provenance=VerdictProvenance.MODEL_ASSESSED,
                    claim_text="Management noted operating margin resilience at 21.0% while revenue was 49,244 crore.",
                    referenced_numbers=[
                        DraftReferencedNumber(anchor_id="fct_q2_rev", label="Revenue", value_text="49,244", unit="CRORES", reporting_period="FY2027-Q2")
                    ],
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.SPAN, anchor_id="spn_q2_pr", support_role=SupportRole.MANAGEMENT_NARRATIVE)
                    ],
                )
            ]
        )
        bad_res = run_research_workflow(
            conn,
            ResearchRunRequest(company_id="comp_infy", query_text="operating margin resilience", reporting_basis="CONSOLIDATED", focus_period="FY2027-Q2"),
            provider=_StubLLMProvider(defective_draft),
        )
        assert bad_res.run_status == ResearchRunStatus.FAILED
        notes = bad_res.claims[0].verification_notes or ""
        assert "V-02" in notes and "V-05" in notes
        assert bad_res.claims[0].narrative_verdict is None
    finally:
        conn.close()


def test_t211_scope_note_omission_valid_scope_note_and_unsupported_cross_standard(tmp_path: Path) -> None:
    conn = _seed_v5_research_db(tmp_path / "t211_scope.sqlite3")
    try:
        # 1. Separate IND_AS and IFRS_INR financial claims PASS when redundant scope note is omitted
        omitted_scope_draft = DraftResearchBrief(
            claims=[
                DraftClaim(
                    brief_section=BriefSection.FINANCIAL_SNAPSHOT,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.STATUTORY_FINANCIAL_FACT,
                    claim_text="Under Ind AS, consolidated Q2 FY27 revenue was INR 49,244 crore.",
                    referenced_numbers=[
                        DraftReferencedNumber(anchor_id="fct_q2_rev", label="Revenue", value_text="49,244", unit="CRORES", reporting_period="FY2027-Q2")
                    ],
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_rev", support_role=SupportRole.REPORTED_FACT)
                    ],
                ),
                DraftClaim(
                    brief_section=BriefSection.FINANCIAL_SNAPSHOT,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.STATUTORY_FINANCIAL_FACT,
                    claim_text="Under IFRS (INR), consolidated Q2 FY27 operating profit was INR 10,330 crore.",
                    referenced_numbers=[
                        DraftReferencedNumber(anchor_id="fct_q2_op_ifrs", label="Operating profit", value_text="10,330", unit="CRORES", reporting_period="FY2027-Q2")
                    ],
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_op_ifrs", support_role=SupportRole.REPORTED_FACT)
                    ],
                ),
            ]
        )
        res_omitted = run_research_workflow(
            conn,
            ResearchRunRequest(company_id="comp_infy", query_text="revenue", reporting_basis="CONSOLIDATED", focus_period="FY2027-Q2"),
            provider=_StubLLMProvider(omitted_scope_draft),
        )
        assert res_omitted.run_status == ResearchRunStatus.COMPLETED_CHECKS_PASSED
        assert res_omitted.passed_claims_count == 2
        assert all(c.brief_section != BriefSection.DEFINITION_AND_SCOPE_NOTES for c in res_omitted.claims)

        # 2. Valid scope note explaining distinction without unsupported equivalence passes V-01..V-07
        valid_scope_draft = DraftResearchBrief(
            claims=[
                DraftClaim(
                    brief_section=BriefSection.DEFINITION_AND_SCOPE_NOTES,
                    epistemic_class=ResearchEpistemicClass.MODEL_INTERPRETATION,
                    fact_attribution_kind=None,
                    narrative_verdict=None,
                    verdict_provenance=None,
                    claim_text="In Q2 FY27 consolidated disclosures, revenue follows IND_AS while reported operating profit follows IFRS_INR.",
                    referenced_numbers=[],
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_rev", support_role=SupportRole.REPORTED_FACT),
                        DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_op_ifrs", support_role=SupportRole.REPORTED_FACT),
                    ],
                )
            ]
        )
        res_scope_ok = run_research_workflow(
            conn,
            ResearchRunRequest(company_id="comp_infy", query_text="revenue", reporting_basis="CONSOLIDATED", focus_period="FY2027-Q2"),
            provider=_StubLLMProvider(valid_scope_draft),
        )
        assert res_scope_ok.run_status == ResearchRunStatus.COMPLETED_CHECKS_PASSED
        assert res_scope_ok.claims[0].deterministic_check_status == DeterministicCheckStatus.PASSED

        # 3. Mixed-standard VERIFIED_FACT scope note STILL fails V-03
        mixed_scope_draft = DraftResearchBrief(
            claims=[
                DraftClaim(
                    brief_section=BriefSection.DEFINITION_AND_SCOPE_NOTES,
                    epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                    fact_attribution_kind=DraftFactAttributionKind.STATUTORY_FINANCIAL_FACT,
                    claim_text="Source disclosures report Ind AS revenue and IFRS operating profit separately.",
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_rev", support_role=SupportRole.REPORTED_FACT),
                        DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_op_ifrs", support_role=SupportRole.REPORTED_FACT),
                    ],
                )
            ]
        )
        res_mixed = run_research_workflow(
            conn,
            ResearchRunRequest(company_id="comp_infy", query_text="revenue", reporting_basis="CONSOLIDATED", focus_period="FY2027-Q2"),
            provider=_StubLLMProvider(mixed_scope_draft),
        )
        assert res_mixed.run_status == ResearchRunStatus.FAILED
        assert "V-03" in (res_mixed.claims[0].verification_notes or "")

        # 4. Unsupported cross-standard interpretation citing unbacked equivalence figure stays downgraded
        unsupported_interp_draft = DraftResearchBrief(
            claims=[
                DraftClaim(
                    brief_section=BriefSection.DEFINITION_AND_SCOPE_NOTES,
                    epistemic_class=ResearchEpistemicClass.MODEL_INTERPRETATION,
                    narrative_verdict=NarrativeVerdict.SUPPORTED,
                    verdict_provenance=VerdictProvenance.MODEL_ASSESSED,
                    claim_text="Ind AS and IFRS operating profit are equivalent at INR 10,500 crore after adjustment.",
                    referenced_numbers=[
                        DraftReferencedNumber(
                            anchor_id="fct_q2_op_ifrs",
                            label="Fabricated Equivalent Operating Profit",
                            value_text="10,500",
                            unit="CRORES",
                            reporting_period="FY2027-Q2",
                        )
                    ],
                    evidence_links=[
                        DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_op_ifrs", support_role=SupportRole.REPORTED_FACT)
                    ],
                )
            ]
        )
        res_unsup = run_research_workflow(
            conn,
            ResearchRunRequest(company_id="comp_infy", query_text="revenue", reporting_basis="CONSOLIDATED", focus_period="FY2027-Q2"),
            provider=_StubLLMProvider(unsupported_interp_draft),
        )
        assert res_unsup.run_status == ResearchRunStatus.FAILED
        assert res_unsup.claims[0].deterministic_check_status == DeterministicCheckStatus.FAILED
        assert res_unsup.claims[0].epistemic_class == ResearchEpistemicClass.UNRESOLVED_UNCERTAINTY
        assert "V-02" in (res_unsup.claims[0].verification_notes or "")
    finally:
        conn.close()
