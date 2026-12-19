# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Evidence-grounded research packet builder, deterministic verifier, and workflow service."""

from app.research.packet_builder import (
    PROMPT_VERSION,
    AnchorIndexEntry,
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
    DraftClaim,
    DraftEvidenceLink,
    DraftFactAttributionKind,
    DraftReferencedNumber,
    DraftResearchBrief,
    NarrativeVerdict,
    ResearchEpistemicClass,
    ResearchRunRequest,
    ResearchRunResult,
    ResearchRunStatus,
    SupportRole,
    VerdictProvenance,
    VerifiedClaim,
    VerifiedEvidenceLink,
)
from app.research.service import run_research_workflow
from app.research.verifier import REDACTED_ADVISORY_TEXT, VerificationSummary, verify_draft_brief

__all__ = [
    "AnchorIndexEntry",
    "AnchorKind",
    "BriefSection",
    "DeterministicCheckStatus",
    "DraftClaim",
    "DraftEvidenceLink",
    "DraftFactAttributionKind",
    "DraftReferencedNumber",
    "DraftResearchBrief",
    "EvidencePacket",
    "GEMINI_RESEARCH_BRIEF_RESPONSE_SCHEMA",
    "NarrativeVerdict",
    "PROMPT_VERSION",
    "REDACTED_ADVISORY_TEXT",
    "ResearchEpistemicClass",
    "ResearchRunRequest",
    "ResearchRunResult",
    "ResearchRunStatus",
    "SupportRole",
    "VerdictProvenance",
    "VerificationSummary",
    "VerifiedClaim",
    "VerifiedEvidenceLink",
    "build_evidence_packet",
    "build_synthesis_prompts",
    "run_research_workflow",
    "verify_draft_brief",
]
