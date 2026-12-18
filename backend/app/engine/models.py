# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Typed domain models for the BL-04 deterministic Decimal financial engine."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Literal


class FinancialEngineError(ValueError):
    """Raised on invalid financial engine inputs (e.g. floats or malformed periods)."""


class AccountingBasis(StrEnum):
    IFRS_INR = "IFRS_INR"
    IND_AS = "IND_AS"
    CROSS_STANDARD = "CROSS_STANDARD"


class ComputationStatus(StrEnum):
    COMPUTED = "COMPUTED"
    NOT_COMPARABLE_MISSING_PERIOD = "NOT_COMPARABLE_MISSING_PERIOD"
    NOT_APPLICABLE_NON_POSITIVE_BASE = "NOT_APPLICABLE_NON_POSITIVE_BASE"
    DEFINITION_MISMATCH = "DEFINITION_MISMATCH"
    CONFLICTING_INPUTS = "CONFLICTING_INPUTS"
    UNVALIDATED_INPUT = "UNVALIDATED_INPUT"


@dataclass(frozen=True)
class FactCandidate:
    """Immutable Decimal-backed fact record loaded from financial_facts + source_documents."""

    fact_id: str
    company_id: str
    document_id: str
    document_type: str
    published_at: str
    evidence_span_id: str
    metric_code: str
    source_metric_label: str
    accounting_standard: str
    reporting_basis: str
    reporting_period: str
    period_type: str
    period_end: str
    canonical_value_inr: Decimal
    display_value_crores: Decimal
    validation_status: str


@dataclass(frozen=True)
class SeriesResolution:
    """Canonical deduplication and validation result for one series-period slot."""

    status: Literal["RESOLVED", "MISSING", "UNVALIDATED", "CONFLICTING"]
    canonical: FactCandidate | None
    candidates: tuple[FactCandidate, ...]
    reason: str | None = None


@dataclass(frozen=True)
class ComputedMetricSpec:
    """Deterministic derived metric record ready for SQLite persistence."""

    calc_id: str
    company_id: str
    reporting_basis: str
    accounting_basis: AccountingBasis
    calc_metric_code: str
    formula_version: str
    metric_definition_note: str
    reporting_period: str
    comparison_period: str | None
    formula_expression: str
    computation_status: ComputationStatus
    output_value: str | None
    output_unit: str
    inputs: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class EngineRunSummary:
    """Structured summary returned after persisting BL-04 calculated metrics."""

    company_id: str
    periods_evaluated: int
    metrics_computed: int
    metrics_abstained: int
    metrics_by_status: dict[str, int]
    calculated_metrics: tuple[ComputedMetricSpec, ...]
