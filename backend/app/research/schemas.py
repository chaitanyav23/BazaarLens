# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Schemas, database-aligned enums, and inline Gemini responseSchema for research synthesis."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.retrieval.financial_models import CombinedEvidenceBundle


class BriefSection(str, Enum):
    FINANCIAL_SNAPSHOT = "FINANCIAL_SNAPSHOT"
    NARRATIVE_VS_NUMBERS = "NARRATIVE_VS_NUMBERS"
    DEFINITION_AND_SCOPE_NOTES = "DEFINITION_AND_SCOPE_NOTES"
    UNRESOLVED_UNCERTAINTIES = "UNRESOLVED_UNCERTAINTIES"


class ResearchEpistemicClass(str, Enum):
    VERIFIED_FACT = "VERIFIED_FACT"
    CALCULATED_METRIC = "CALCULATED_METRIC"
    MODEL_INTERPRETATION = "MODEL_INTERPRETATION"
    UNRESOLVED_UNCERTAINTY = "UNRESOLVED_UNCERTAINTY"


class DraftFactAttributionKind(str, Enum):
    STATUTORY_FINANCIAL_FACT = "STATUTORY_FINANCIAL_FACT"
    SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT = "SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT"


class NarrativeVerdict(str, Enum):
    SUPPORTED = "SUPPORTED"
    PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class VerdictProvenance(str, Enum):
    MODEL_ASSESSED = "MODEL_ASSESSED"
    DETERMINISTIC_SYSTEM = "DETERMINISTIC_SYSTEM"
    HUMAN_REVIEWED = "HUMAN_REVIEWED"


class SupportRole(str, Enum):
    MANAGEMENT_NARRATIVE = "MANAGEMENT_NARRATIVE"
    REPORTED_FACT = "REPORTED_FACT"
    SUPPORTING_CALCULATION = "SUPPORTING_CALCULATION"
    FOOTNOTE_CONTEXT = "FOOTNOTE_CONTEXT"


class AnchorKind(str, Enum):
    SPAN = "SPAN"
    FACT = "FACT"
    CALC = "CALC"


class DeterministicCheckStatus(str, Enum):
    PASSED = "DETERMINISTIC_CHECKS_PASSED"
    FAILED = "DETERMINISTIC_CHECKS_FAILED"
    REJECTED_POLICY_VIOLATION = "REJECTED_POLICY_VIOLATION"


class ResearchRunStatus(str, Enum):
    COMPLETED_CHECKS_PASSED = "COMPLETED_CHECKS_PASSED"
    COMPLETED_WITH_DOWNGRADES = "COMPLETED_WITH_DOWNGRADES"
    COMPLETED_DETERMINISTIC_ONLY = "COMPLETED_DETERMINISTIC_ONLY"
    FAILED = "FAILED"


class DraftEvidenceLink(BaseModel):
    model_config = ConfigDict(extra="forbid")

    anchor_kind: AnchorKind
    anchor_id: str = Field(min_length=1)
    support_role: SupportRole


class DraftReferencedNumber(BaseModel):
    model_config = ConfigDict(extra="forbid")

    anchor_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    value_text: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    reporting_period: str = Field(min_length=1)


class DraftClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brief_section: BriefSection
    epistemic_class: ResearchEpistemicClass
    fact_attribution_kind: DraftFactAttributionKind | None = None
    narrative_verdict: NarrativeVerdict | None = None
    verdict_provenance: VerdictProvenance | None = None
    claim_text: str = Field(min_length=1)
    referenced_numbers: list[DraftReferencedNumber] = Field(default_factory=list)
    evidence_links: list[DraftEvidenceLink] = Field(default_factory=list)
    evidence_gap_type: str | None = None


class DraftResearchBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claims: list[DraftClaim] = Field(default_factory=list)
    synthesis_notes: str | None = None


# Explicit inline OpenAPI-3.0 schema for Gemini `responseSchema` (no $defs / $ref allowed).
GEMINI_RESEARCH_BRIEF_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "required": ["claims"],
    "properties": {
        "synthesis_notes": {"type": "STRING", "nullable": True},
        "claims": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "required": [
                    "brief_section",
                    "epistemic_class",
                    "claim_text",
                    "referenced_numbers",
                    "evidence_links",
                ],
                "properties": {
                    "brief_section": {
                        "type": "STRING",
                        "enum": [e.value for e in BriefSection],
                    },
                    "epistemic_class": {
                        "type": "STRING",
                        "enum": [e.value for e in ResearchEpistemicClass],
                    },
                    "fact_attribution_kind": {
                        "type": "STRING",
                        "nullable": True,
                        "enum": [e.value for e in DraftFactAttributionKind],
                    },
                    "narrative_verdict": {
                        "type": "STRING",
                        "nullable": True,
                        "enum": [e.value for e in NarrativeVerdict],
                    },
                    "verdict_provenance": {
                        "type": "STRING",
                        "nullable": True,
                        "enum": [VerdictProvenance.MODEL_ASSESSED.value],
                    },
                    "claim_text": {"type": "STRING"},
                    "evidence_gap_type": {
                        "type": "STRING",
                        "nullable": True,
                        "enum": [
                            "NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS",
                            "EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE",
                            "DOCUMENT_QUARANTINED_SCANNED",
                            "METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS",
                            "ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS",
                        ],
                    },
                    "referenced_numbers": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "required": [
                                "anchor_id",
                                "label",
                                "value_text",
                                "unit",
                                "reporting_period",
                            ],
                            "properties": {
                                "anchor_id": {"type": "STRING"},
                                "label": {"type": "STRING"},
                                "value_text": {"type": "STRING"},
                                "unit": {"type": "STRING"},
                                "reporting_period": {"type": "STRING"},
                            },
                        },
                    },
                    "evidence_links": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "required": ["anchor_kind", "anchor_id", "support_role"],
                            "properties": {
                                "anchor_kind": {
                                    "type": "STRING",
                                    "enum": [e.value for e in AnchorKind],
                                },
                                "anchor_id": {"type": "STRING"},
                                "support_role": {
                                    "type": "STRING",
                                    "enum": [e.value for e in SupportRole],
                                },
                            },
                        },
                    },
                },
            },
        },
    },
}


class VerifiedEvidenceLink(BaseModel):
    model_config = ConfigDict(extra="forbid")

    link_id: str
    anchor_kind: AnchorKind
    span_id: str | None = None
    fact_id: str | None = None
    calc_id: str | None = None
    support_role: SupportRole
    basis_match_status: Literal["MATCHES_RUN_BASIS", "CROSS_SCOPE_CONTEXT_ONLY"]

    @model_validator(mode="after")
    def _validate_single_anchor(self) -> VerifiedEvidenceLink:
        count = sum(1 for v in (self.span_id, self.fact_id, self.calc_id) if v is not None)
        if count != 1:
            raise ValueError("VerifiedEvidenceLink must reference exactly one anchor ID.")
        return self


class VerifiedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str
    company_id: str
    brief_section: BriefSection
    display_order: int
    epistemic_class: ResearchEpistemicClass
    fact_attribution_kind: DraftFactAttributionKind | None = None
    narrative_verdict: NarrativeVerdict | None = None
    verdict_provenance: VerdictProvenance | None = None
    claim_text: str
    deterministic_check_status: DeterministicCheckStatus
    semantic_review_status: Literal["NOT_REVIEWED", "SEMANTICALLY_REVIEWED"] = "NOT_REVIEWED"
    referenced_numbers: list[DraftReferencedNumber] = Field(default_factory=list)
    evidence_gap_type: str | None = None
    verification_notes: str | None = None
    evidence_links: list[VerifiedEvidenceLink] = Field(default_factory=list)


class ResearchRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: str = Field(min_length=1)
    query_text: str = Field(min_length=1)
    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"] = "CONSOLIDATED"
    focus_period: str | None = None
    execution_mode: Literal["LLM_SYNTHESIS", "DETERMINISTIC_ONLY"] = "LLM_SYNTHESIS"
    reporting_periods: list[str] | None = None
    context_window: int = Field(default=1, ge=0, le=2)
    retrieval_limit: int = Field(default=10, ge=1, le=25)
    initiated_by_user_id: str | None = None


class ResearchRunResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    company_id: str
    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"]
    focus_period: str
    query_text: str
    execution_mode: Literal["LLM_SYNTHESIS", "DETERMINISTIC_ONLY"]
    prompt_version: str
    llm_provider: str
    llm_model_id: str
    run_status: ResearchRunStatus
    created_at: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None
    error_summary: str | None = None
    passed_claims_count: int = 0
    downgraded_claims_count: int = 0
    rejected_policy_claims_count: int = 0
    claims: list[VerifiedClaim] = Field(default_factory=list)
    evidence_bundle: CombinedEvidenceBundle
