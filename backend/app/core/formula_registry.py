# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Authoritative BL-04 formula-lineage registry and selection-tier metadata."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from enum import Enum
from typing import Mapping


class FormulaLifecycleStatus(str, Enum):
    ACTIVE = "ACTIVE"
    DEPRECATED = "DEPRECATED"


class SelectionTier(str, Enum):
    PRIMARY_REPORTED_COMPONENT = "PRIMARY_REPORTED_COMPONENT"
    ANALYTICAL_PROXY = "ANALYTICAL_PROXY"
    SECONDARY_ALTERNATIVE = "SECONDARY_ALTERNATIVE"


@dataclass(frozen=True)
class FormulaDefinitionSpec:
    """Authoritative metadata separating formula lineage, formula version, and selection policy."""

    calc_metric_code: str
    formula_version: str
    formula_lineage_id: str
    metric_origin_value: str
    selection_tier: SelectionTier
    coexistence_group: str
    accounting_basis_scope: tuple[str, ...]
    lifecycle_status: FormulaLifecycleStatus = FormulaLifecycleStatus.ACTIVE
    replaces_formula_version: str | None = None
    description: str = ""


_VALID_ORIGIN_VALUES = frozenset(
    {
        "DERIVED_FROM_REPORTED_COMPONENTS",
        "DERIVED_PROXY_NOT_COMPANY_REPORTED",
    }
)


_SPECS: tuple[FormulaDefinitionSpec, ...] = (
    FormulaDefinitionSpec(
        calc_metric_code="REVENUE_YOY_PCT",
        formula_version="growth_pct_direct_fact_v1",
        formula_lineage_id="revenue_yoy_direct_fact",
        metric_origin_value="DERIVED_FROM_REPORTED_COMPONENTS",
        selection_tier=SelectionTier.PRIMARY_REPORTED_COMPONENT,
        coexistence_group="revenue_growth_yoy",
        accounting_basis_scope=("IND_AS",),
        description="YoY revenue percentage growth computed from Ind AS statutory revenue facts.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="REVENUE_QOQ_PCT",
        formula_version="growth_pct_direct_fact_v1",
        formula_lineage_id="revenue_qoq_direct_fact",
        metric_origin_value="DERIVED_FROM_REPORTED_COMPONENTS",
        selection_tier=SelectionTier.PRIMARY_REPORTED_COMPONENT,
        coexistence_group="revenue_growth_qoq",
        accounting_basis_scope=("IND_AS",),
        description="QoQ revenue percentage growth computed from Ind AS statutory revenue facts.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="PAT_YOY_PCT",
        formula_version="growth_pct_direct_fact_v1",
        formula_lineage_id="pat_yoy_direct_fact",
        metric_origin_value="DERIVED_FROM_REPORTED_COMPONENTS",
        selection_tier=SelectionTier.PRIMARY_REPORTED_COMPONENT,
        coexistence_group="pat_growth_yoy",
        accounting_basis_scope=("IND_AS",),
        description="YoY PAT percentage growth computed from Ind AS statutory PAT facts.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="PAT_QOQ_PCT",
        formula_version="growth_pct_direct_fact_v1",
        formula_lineage_id="pat_qoq_direct_fact",
        metric_origin_value="DERIVED_FROM_REPORTED_COMPONENTS",
        selection_tier=SelectionTier.PRIMARY_REPORTED_COMPONENT,
        coexistence_group="pat_growth_qoq",
        accounting_basis_scope=("IND_AS",),
        description="QoQ PAT percentage growth computed from Ind AS statutory PAT facts.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="OP_PROFIT_YOY_PCT",
        formula_version="op_growth_pct_ifrs_rep_v1",
        formula_lineage_id="op_profit_yoy_ifrs_rep",
        metric_origin_value="DERIVED_FROM_REPORTED_COMPONENTS",
        selection_tier=SelectionTier.PRIMARY_REPORTED_COMPONENT,
        coexistence_group="op_profit_yoy_basis_split",
        accounting_basis_scope=("IFRS_INR",),
        description="YoY operating profit growth from IFRS-INR reported operating profit.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="OP_PROFIT_YOY_PCT",
        formula_version="op_growth_pct_indas_proxy_v1",
        formula_lineage_id="op_profit_yoy_indas_proxy",
        metric_origin_value="DERIVED_PROXY_NOT_COMPANY_REPORTED",
        selection_tier=SelectionTier.ANALYTICAL_PROXY,
        coexistence_group="op_profit_yoy_basis_split",
        accounting_basis_scope=("IND_AS",),
        description="YoY operating profit growth from Ind AS PBT+finance-other_income proxy.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="OP_PROFIT_QOQ_PCT",
        formula_version="op_growth_pct_ifrs_rep_v1",
        formula_lineage_id="op_profit_qoq_ifrs_rep",
        metric_origin_value="DERIVED_FROM_REPORTED_COMPONENTS",
        selection_tier=SelectionTier.PRIMARY_REPORTED_COMPONENT,
        coexistence_group="op_profit_qoq_basis_split",
        accounting_basis_scope=("IFRS_INR",),
        description="QoQ operating profit growth from IFRS-INR reported operating profit.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="OP_PROFIT_QOQ_PCT",
        formula_version="op_growth_pct_indas_proxy_v1",
        formula_lineage_id="op_profit_qoq_indas_proxy",
        metric_origin_value="DERIVED_PROXY_NOT_COMPANY_REPORTED",
        selection_tier=SelectionTier.ANALYTICAL_PROXY,
        coexistence_group="op_profit_qoq_basis_split",
        accounting_basis_scope=("IND_AS",),
        description="QoQ operating profit growth from Ind AS PBT+finance-other_income proxy.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_version="op_margin_ifrs_op_rep_over_rev_v1",
        formula_lineage_id="op_margin_ifrs_op_rep_over_rev",
        metric_origin_value="DERIVED_FROM_REPORTED_COMPONENTS",
        selection_tier=SelectionTier.PRIMARY_REPORTED_COMPONENT,
        coexistence_group="operating_margin_basis_split",
        accounting_basis_scope=("CROSS_STANDARD", "IFRS_INR"),
        description="Operating margin (%) using IFRS-INR reported operating profit over revenue.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_version="op_margin_indas_proxy_over_rev_v1",
        formula_lineage_id="op_margin_indas_proxy_over_rev",
        metric_origin_value="DERIVED_PROXY_NOT_COMPANY_REPORTED",
        selection_tier=SelectionTier.ANALYTICAL_PROXY,
        coexistence_group="operating_margin_basis_split",
        accounting_basis_scope=("IND_AS",),
        description="Operating margin (%) using Ind AS operating-profit proxy over Ind AS revenue.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="OP_MARGIN_YOY_BPS",
        formula_version="op_margin_bps_ifrs_rep_v1",
        formula_lineage_id="op_margin_yoy_bps_ifrs_rep",
        metric_origin_value="DERIVED_FROM_REPORTED_COMPONENTS",
        selection_tier=SelectionTier.PRIMARY_REPORTED_COMPONENT,
        coexistence_group="op_margin_yoy_bps_basis_split",
        accounting_basis_scope=("CROSS_STANDARD", "IFRS_INR"),
        description="YoY operating margin change (bps) from IFRS-INR reported operating margin.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="OP_MARGIN_YOY_BPS",
        formula_version="op_margin_bps_indas_proxy_v1",
        formula_lineage_id="op_margin_yoy_bps_indas_proxy",
        metric_origin_value="DERIVED_PROXY_NOT_COMPANY_REPORTED",
        selection_tier=SelectionTier.ANALYTICAL_PROXY,
        coexistence_group="op_margin_yoy_bps_basis_split",
        accounting_basis_scope=("IND_AS",),
        description="YoY operating margin change (bps) from Ind AS proxy operating margin.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="OP_MARGIN_QOQ_BPS",
        formula_version="op_margin_bps_ifrs_rep_v1",
        formula_lineage_id="op_margin_qoq_bps_ifrs_rep",
        metric_origin_value="DERIVED_FROM_REPORTED_COMPONENTS",
        selection_tier=SelectionTier.PRIMARY_REPORTED_COMPONENT,
        coexistence_group="op_margin_qoq_bps_basis_split",
        accounting_basis_scope=("CROSS_STANDARD", "IFRS_INR"),
        description="QoQ operating margin change (bps) from IFRS-INR reported operating margin.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="OP_MARGIN_QOQ_BPS",
        formula_version="op_margin_bps_indas_proxy_v1",
        formula_lineage_id="op_margin_qoq_bps_indas_proxy",
        metric_origin_value="DERIVED_PROXY_NOT_COMPANY_REPORTED",
        selection_tier=SelectionTier.ANALYTICAL_PROXY,
        coexistence_group="op_margin_qoq_bps_basis_split",
        accounting_basis_scope=("IND_AS",),
        description="QoQ operating margin change (bps) from Ind AS proxy operating margin.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="EBITDA_DERIVED",
        formula_version="ebitda_from_ifrs_op_rep_plus_indas_da_v1",
        formula_lineage_id="ebitda_from_ifrs_op_rep_plus_indas_da",
        metric_origin_value="DERIVED_PROXY_NOT_COMPANY_REPORTED",
        selection_tier=SelectionTier.ANALYTICAL_PROXY,
        coexistence_group="ebitda_derived_proxy_basis_split",
        accounting_basis_scope=("CROSS_STANDARD",),
        description="Derived EBITDA proxy: IFRS-INR operating profit plus Ind AS depreciation & amortisation.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="EBITDA_DERIVED",
        formula_version="ebitda_from_indas_op_proxy_plus_da_v1",
        formula_lineage_id="ebitda_from_indas_op_proxy_plus_da",
        metric_origin_value="DERIVED_PROXY_NOT_COMPANY_REPORTED",
        selection_tier=SelectionTier.ANALYTICAL_PROXY,
        coexistence_group="ebitda_derived_proxy_basis_split",
        accounting_basis_scope=("IND_AS",),
        description="Derived EBITDA proxy: Ind AS operating-profit proxy plus Ind AS depreciation & amortisation.",
    ),
    FormulaDefinitionSpec(
        calc_metric_code="OPERATING_PROFIT_DERIVED",
        formula_version="op_profit_indas_pbt_ex_proxy_v1",
        formula_lineage_id="op_profit_indas_pbt_ex_proxy",
        metric_origin_value="DERIVED_PROXY_NOT_COMPANY_REPORTED",
        selection_tier=SelectionTier.ANALYTICAL_PROXY,
        coexistence_group="op_profit_derived_indas_proxy",
        accounting_basis_scope=("IND_AS",),
        description="Derived operating-profit proxy from Ind AS PBT before exceptional + finance costs - other income.",
    ),
)


BL04_FORMULA_REGISTRY: dict[tuple[str, str], FormulaDefinitionSpec] = {
    (spec.calc_metric_code, spec.formula_version): spec for spec in _SPECS
}


def lookup_formula_spec(
    calc_metric_code: str,
    formula_version: str,
    *,
    registry: Mapping[tuple[str, str], FormulaDefinitionSpec] | None = None,
) -> FormulaDefinitionSpec | None:
    """Return the exact registry spec for (calc_metric_code, formula_version) or None."""
    reg = BL04_FORMULA_REGISTRY if registry is None else registry
    return reg.get((calc_metric_code, formula_version))


def resolve_formula_lineage_id(
    calc_metric_code: str,
    formula_version: str,
    *,
    registry: Mapping[tuple[str, str], FormulaDefinitionSpec] | None = None,
) -> str:
    """Deterministically resolve formula_lineage_id; raises KeyError on unmapped definitions."""
    spec = lookup_formula_spec(calc_metric_code, formula_version, registry=registry)
    if spec is None:
        raise KeyError(
            f"Unmapped calculated metric formula ({calc_metric_code!r}, {formula_version!r}); "
            "cannot infer formula_lineage_id."
        )
    return spec.formula_lineage_id


def validate_formula_registry(
    registry: Mapping[tuple[str, str], FormulaDefinitionSpec] = BL04_FORMULA_REGISTRY,
) -> list[str]:
    """Validate structural invariants of a formula-lineage registry."""
    errors: list[str] = []
    if not registry:
        return ["Formula registry cannot be empty."]

    active_versions_by_lineage: dict[tuple[str, str], list[str]] = defaultdict(list)
    versions_by_lineage: dict[tuple[str, str], dict[str, FormulaDefinitionSpec]] = defaultdict(dict)
    primary_by_bucket: dict[tuple[str, str], list[str]] = defaultdict(list)

    for key, spec in registry.items():
        if key != (spec.calc_metric_code, spec.formula_version):
            errors.append(
                f"Registry key {key!r} mismatches spec ({spec.calc_metric_code!r}, {spec.formula_version!r})."
            )
        if not spec.calc_metric_code.strip():
            errors.append(f"Blank calc_metric_code in spec {key!r}.")
        if not spec.formula_version.strip():
            errors.append(f"Blank formula_version in spec {key!r}.")
        if not spec.formula_lineage_id.strip():
            errors.append(f"Blank formula_lineage_id in spec {key!r}.")
        if spec.metric_origin_value not in _VALID_ORIGIN_VALUES:
            errors.append(
                f"Invalid metric_origin_value {spec.metric_origin_value!r} in spec {key!r}."
            )
        if not spec.accounting_basis_scope:
            errors.append(f"Empty accounting_basis_scope in spec {key!r}.")

        lineage_key = (spec.calc_metric_code, spec.formula_lineage_id)
        if spec.formula_version in versions_by_lineage[lineage_key]:
            errors.append(
                f"Duplicate formula_version {spec.formula_version!r} in lineage {lineage_key!r}."
            )
        versions_by_lineage[lineage_key][spec.formula_version] = spec

        if spec.lifecycle_status == FormulaLifecycleStatus.ACTIVE:
            active_versions_by_lineage[lineage_key].append(spec.formula_version)
            if spec.selection_tier == SelectionTier.PRIMARY_REPORTED_COMPONENT:
                for basis in spec.accounting_basis_scope:
                    primary_by_bucket[(spec.calc_metric_code, basis)].append(
                        spec.formula_lineage_id
                    )

    for lineage_key, active_versions in active_versions_by_lineage.items():
        if len(active_versions) > 1:
            errors.append(
                f"Lineage {lineage_key!r} has multiple ACTIVE versions: {active_versions!r}."
            )

    for lineage_key, version_map in versions_by_lineage.items():
        for ver, spec in version_map.items():
            if spec.replaces_formula_version is not None:
                if spec.replaces_formula_version not in version_map:
                    errors.append(
                        f"Spec ({lineage_key!r}, {ver!r}) replaces missing formula_version "
                        f"{spec.replaces_formula_version!r}."
                    )
                    continue
                seen = {ver}
                cursor = spec.replaces_formula_version
                while cursor is not None:
                    if cursor in seen:
                        errors.append(
                            f"Cycle detected in replaces_formula_version chain for {lineage_key!r}: {cursor!r}."
                        )
                        break
                    seen.add(cursor)
                    cursor = version_map[cursor].replaces_formula_version

    for bucket, lineages in primary_by_bucket.items():
        distinct = sorted(set(lineages))
        if len(distinct) > 1:
            errors.append(
                f"Multiple ACTIVE PRIMARY_REPORTED_COMPONENT lineages in bucket {bucket!r}: {distinct!r}."
            )

    return errors


def assert_valid_formula_registry(
    registry: Mapping[tuple[str, str], FormulaDefinitionSpec] = BL04_FORMULA_REGISTRY,
) -> None:
    """Raise ValueError if any formula registry invariant fails."""
    errors = validate_formula_registry(registry)
    if errors:
        raise ValueError("Invalid BL-04 formula registry:\n- " + "\n- ".join(errors))


assert_valid_formula_registry()
