# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Typed Pydantic v2 contracts and epistemic enums for BL-05.3 financial retrieval."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.engine.models import ComputationStatus
from app.retrieval.models import CorpusCoverage, EvidenceGapType, RetrievalSearchResponse

VALID_REPORTED_METRIC_CODES = frozenset(
    {
        "REVENUE",
        "OPERATING_PROFIT_REPORTED",
        "EBITDA_REPORTED",
        "PBT_BEFORE_EXCEPTIONAL",
        "OTHER_INCOME",
        "FINANCE_COSTS",
        "FINANCE_COSTS_FINANCIAL_SERVICES",
        "DEPRECIATION_AMORTISATION",
        "PAT",
    }
)

VALID_CALC_METRIC_CODES = frozenset(
    {
        "EBITDA_DERIVED",
        "OPERATING_PROFIT_DERIVED",
        "OPERATING_MARGIN_PCT",
        "REVENUE_YOY_PCT",
        "REVENUE_QOQ_PCT",
        "OP_PROFIT_YOY_PCT",
        "OP_PROFIT_QOQ_PCT",
        "PAT_YOY_PCT",
        "PAT_QOQ_PCT",
        "OP_MARGIN_YOY_BPS",
        "OP_MARGIN_QOQ_BPS",
    }
)

VALID_ACCOUNTING_STANDARDS = frozenset({"IND_AS", "IFRS_INR"})
VALID_ACCOUNTING_BASES = frozenset({"IND_AS", "IFRS_INR", "CROSS_STANDARD"})

SUPPORTED_V01_PERIOD_RE = re.compile(r"^FY\d{4}-(Q[1-4]|FY)$")
EXCLUDED_V01_PERIOD_RE = re.compile(r"^FY\d{4}-(H[12]|9M|YTD)$")


class EpistemicClass(StrEnum):
    VERIFIED_FACT = "VERIFIED_FACT"
    CALCULATED_METRIC = "CALCULATED_METRIC"
    MODEL_INTERPRETATION = "MODEL_INTERPRETATION"
    UNRESOLVED_UNCERTAINTY = "UNRESOLVED_UNCERTAINTY"


class FactAttributionKind(StrEnum):
    STATUTORY_FINANCIAL_FACT = "STATUTORY_FINANCIAL_FACT"
    SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT = "SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT"


class MetricOriginKind(StrEnum):
    REPORTED_DIRECT_FACT = "REPORTED_DIRECT_FACT"
    DERIVED_FROM_REPORTED_COMPONENTS = "DERIVED_FROM_REPORTED_COMPONENTS"
    DERIVED_PROXY_NOT_COMPANY_REPORTED = "DERIVED_PROXY_NOT_COMPANY_REPORTED"
    UNCLASSIFIED_DERIVED_FORMULA = "UNCLASSIFIED_DERIVED_FORMULA"


class FactAbstentionKind(StrEnum):
    CONFLICTING_INPUTS = "CONFLICTING_INPUTS"
    UNVALIDATED_INPUT = "UNVALIDATED_INPUT"
    INVALID_PROVENANCE = "INVALID_PROVENANCE"


class DefinitionSelectionMode(StrEnum):
    ALL_ACTIVE = "ALL_ACTIVE"
    PRIMARY_ONLY = "PRIMARY_ONLY"


class PrimarySelectionStatus(StrEnum):
    SELECTED = "SELECTED"
    AMBIGUOUS_MULTIPLE_DEFINITIONS = "AMBIGUOUS_MULTIPLE_DEFINITIONS"
    NO_ACTIVE_DEFINITIONS = "NO_ACTIVE_DEFINITIONS"


class FinancialRetrievalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: str
    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"]
    reporting_periods: list[str] | None = None
    metric_codes: list[str] | None = None
    calc_metric_codes: list[str] | None = None
    formula_lineage_ids: list[str] | None = None
    definition_selection_mode: DefinitionSelectionMode = DefinitionSelectionMode.ALL_ACTIVE
    accounting_standards: list[str] | None = None
    accounting_bases: list[str] | None = None
    include_abstained_metrics: bool = True
    include_fact_abstentions: bool = True
    include_confirming_facts: bool = True
    include_archived_documents: bool = False

    @field_validator("company_id")
    @classmethod
    def _validate_company_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("company_id must not be empty")
        return stripped

    @field_validator("reporting_periods")
    @classmethod
    def _validate_reporting_periods(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        normalised: list[str] = []
        for raw in values:
            item = raw.strip()
            if not (SUPPORTED_V01_PERIOD_RE.match(item) or EXCLUDED_V01_PERIOD_RE.match(item)):
                raise ValueError(
                    f"Unsupported reporting_period format {raw!r}; expected FY<YYYY>-Q<1-4|FY|H1|H2|9M|YTD>"
                )
            if item not in normalised:
                normalised.append(item)
        return normalised

    @field_validator("metric_codes")
    @classmethod
    def _validate_metric_codes(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        invalid = [v for v in values if v not in VALID_REPORTED_METRIC_CODES]
        if invalid:
            raise ValueError(f"Unsupported metric_codes: {invalid}")
        return list(dict.fromkeys(values))

    @field_validator("calc_metric_codes")
    @classmethod
    def _validate_calc_metric_codes(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        invalid = [v for v in values if v not in VALID_CALC_METRIC_CODES]
        if invalid:
            raise ValueError(f"Unsupported calc_metric_codes: {invalid}")
        return list(dict.fromkeys(values))

    @field_validator("accounting_standards")
    @classmethod
    def _validate_accounting_standards(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        invalid = [v for v in values if v not in VALID_ACCOUNTING_STANDARDS]
        if invalid:
            raise ValueError(f"Unsupported accounting_standards: {invalid}")
        return list(dict.fromkeys(values))

    @field_validator("accounting_bases")
    @classmethod
    def _validate_accounting_bases(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        invalid = [v for v in values if v not in VALID_ACCOUNTING_BASES]
        if invalid:
            raise ValueError(f"Unsupported accounting_bases: {invalid}")
        return list(dict.fromkeys(values))


class ConfirmingFactRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fact_id: str
    document_id: str
    original_filename: str
    document_type: str
    document_version: str
    published_at: str
    evidence_span_id: str
    page_number: int
    section_role: Literal["STATUTORY_FINANCIAL_STATEMENT"] = "STATUTORY_FINANCIAL_STATEMENT"
    raw_value_text: str
    raw_unit: str
    display_value_crores: str
    validation_status: str


class StructuredFinancialFact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    epistemic_class: Literal[EpistemicClass.VERIFIED_FACT] = EpistemicClass.VERIFIED_FACT
    fact_attribution_kind: Literal[FactAttributionKind.STATUTORY_FINANCIAL_FACT] = (
        FactAttributionKind.STATUTORY_FINANCIAL_FACT
    )
    metric_origin: Literal[MetricOriginKind.REPORTED_DIRECT_FACT] = (
        MetricOriginKind.REPORTED_DIRECT_FACT
    )
    is_derived: Literal[False] = False

    fact_id: str
    company_id: str
    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"]
    accounting_standard: Literal["IND_AS", "IFRS_INR"]
    metric_code: str
    source_metric_label: str
    financial_year: str
    reporting_period: str
    period_type: Literal["Q", "FY"]
    period_end: str

    raw_value_text: str
    currency: str
    raw_unit: str
    scale_multiplier: str
    canonical_value_inr: str
    display_value_crores: str

    extraction_method: str
    validation_status: str
    validation_notes: str | None = None

    document_id: str
    source_organisation: str
    source_url: str
    original_filename: str
    document_type: str
    document_version: str
    published_at: str

    evidence_span_id: str
    page_number: int
    section_role: Literal["STATUTORY_FINANCIAL_STATEMENT"] = "STATUTORY_FINANCIAL_STATEMENT"
    section_heading: str | None = None
    verbatim_quote: str
    bbox_json: str | None = None

    confirming_fact_refs: list[ConfirmingFactRef] = Field(default_factory=list)


class FinancialFactCandidate(BaseModel):
    """Abstention-only fact candidate; never labelled VERIFIED_FACT."""

    model_config = ConfigDict(extra="forbid")

    epistemic_class: Literal[EpistemicClass.UNRESOLVED_UNCERTAINTY] = (
        EpistemicClass.UNRESOLVED_UNCERTAINTY
    )

    fact_id: str
    company_id: str
    reporting_basis: str
    accounting_standard: str
    metric_code: str
    source_metric_label: str
    financial_year: str
    reporting_period: str
    period_type: str
    period_end: str

    raw_value_text: str
    currency: str
    raw_unit: str
    scale_multiplier: str
    canonical_value_inr: str
    display_value_crores: str

    extraction_method: str
    validation_status: str
    validation_notes: str | None = None

    document_id: str
    source_organisation: str | None = None
    source_url: str | None = None
    original_filename: str | None = None
    document_type: str | None = None
    document_version: str | None = None
    published_at: str | None = None

    evidence_span_id: str
    page_number: int | None = None
    section_role: str | None = None
    section_heading: str | None = None
    verbatim_quote: str | None = None
    bbox_json: str | None = None

    provenance_valid: bool
    provenance_failure_reason: str | None = None


class FinancialFactAbstention(BaseModel):
    model_config = ConfigDict(extra="forbid")

    epistemic_class: Literal[EpistemicClass.UNRESOLVED_UNCERTAINTY] = (
        EpistemicClass.UNRESOLVED_UNCERTAINTY
    )
    abstention_kind: FactAbstentionKind
    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"]
    accounting_standard: str
    metric_code: str
    reporting_period: str
    reason: str
    candidates: list[FinancialFactCandidate] = Field(default_factory=list)


class CalculatedMetricInputProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_role: str
    fact_id: str
    metric_code: str
    source_metric_label: str
    accounting_standard: str
    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"]
    reporting_period: str
    raw_value_text: str
    raw_unit: str
    currency: str
    display_value_crores: str
    canonical_value_inr: str
    validation_status: str
    document_id: str
    original_filename: str
    document_version: str
    published_at: str
    evidence_span_id: str
    page_number: int
    section_role: str


class StructuredCalculatedMetric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    calc_id: str
    company_id: str
    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"]
    accounting_basis: str
    calc_metric_code: str
    formula_lineage_id: str | None = None
    formula_version: str
    calc_revision: int = 1
    lifecycle_status: Literal["ACTIVE", "SUPERSEDED", "RETIRED"] = "ACTIVE"
    selection_tier: str | None = None
    coexistence_group: str | None = None
    is_primary_definition: bool = False
    primary_selection_status: PrimarySelectionStatus | None = None
    formula_expression: str
    metric_definition_note: str
    reporting_period: str
    comparison_period: str | None = None
    computation_status: ComputationStatus
    output_value: str | None = None
    output_unit: str
    computed_at: str

    epistemic_class: Literal[
        EpistemicClass.CALCULATED_METRIC,
        EpistemicClass.UNRESOLVED_UNCERTAINTY,
    ]
    is_derived: Literal[True] = True
    is_company_reported: Literal[False] = False
    metric_origin: MetricOriginKind
    cross_standard_input_standards: list[str] = Field(default_factory=list)
    expected_input_links_count: int = 0
    hydrated_input_links_count: int = 0
    input_provenance_complete: bool = True
    unresolved_input_provenance_reasons: list[str] = Field(default_factory=list)
    inputs: list[CalculatedMetricInputProvenance] = Field(default_factory=list)


class FinancialEvidenceGap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gap_type: EvidenceGapType
    target_dimension: str
    explanation: str


class PrimarySelectionAbstention(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"]
    accounting_basis: str
    calc_metric_code: str
    reporting_period: str
    comparison_period: str | None = None
    primary_selection_status: PrimarySelectionStatus
    candidate_calc_ids: list[str] = Field(default_factory=list)
    candidate_lineage_ids: list[str] = Field(default_factory=list)
    reason: str


class FinancialRetrievalAudit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raw_fact_rows_scanned: int
    valid_statutory_fact_rows: int
    invalid_provenance_fact_rows: int
    canonical_facts_returned: int
    confirming_facts_attached: int
    fact_abstentions_count: int
    computed_metrics_returned: int
    abstained_metrics_returned: int
    unclassified_formula_metrics_count: int
    stale_deprecated_metrics_count: int = 0
    persisted_input_links_scanned: int = 0
    input_provenance_links_hydrated: int
    unresolved_input_links_count: int = 0
    incomplete_provenance_metrics_count: int = 0


class FinancialRetrievalResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: str
    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"]
    requested_periods: list[str] | None = None
    available_periods: list[str] = Field(default_factory=list)
    reported_facts: list[StructuredFinancialFact] = Field(default_factory=list)
    computed_metrics: list[StructuredCalculatedMetric] = Field(default_factory=list)
    abstained_metrics: list[StructuredCalculatedMetric] = Field(default_factory=list)
    primary_selection_abstentions: list[PrimarySelectionAbstention] = Field(default_factory=list)
    fact_abstentions: list[FinancialFactAbstention] = Field(default_factory=list)
    definition_and_scope_notices: list[str] = Field(default_factory=list)
    evidence_gaps: list[FinancialEvidenceGap] = Field(default_factory=list)
    corpus_coverage: CorpusCoverage
    retrieval_audit: FinancialRetrievalAudit


class CombinedEvidenceBundle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: str
    reporting_basis: Literal["CONSOLIDATED", "STANDALONE"]
    financial: FinancialRetrievalResponse
    documentary: RetrievalSearchResponse | None = None
    evidentiary_boundary_notice: str
    corpus_coverage: CorpusCoverage
