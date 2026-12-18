# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Deterministic Decimal financial formulas, definition caveats, and provenance assembly (BL-04)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP, localcontext

from app.engine.models import (
    AccountingBasis,
    ComputationStatus,
    ComputedMetricSpec,
    FactCandidate,
    FinancialEngineError,
    SeriesResolution,
)
from app.engine.selector import period_sort_key, qoq_base_period, yoy_base_period
from app.ingestion.manifest import INFOSYS_COMPANY_ID

CRORE_DIVISOR = Decimal("10000000")
HUNDRED = Decimal("100")
TEN_THOUSAND = Decimal("10000")

_FY26_STANDALONE_PROXY_CAVEAT = (
    "FY2026-FY Standalone caveat: Ind AS Profit before exceptional item and tax excludes the "
    "INR 1,146 Cr Labour Codes charge (exceptional item below that subtotal) and Ind AS Other "
    "income, net includes INR 165 Cr profit on sale of PPE; therefore this pre-exceptional proxy "
    "is NOT interchangeable with Infosys's AR MD&A published Standalone Operating Margin (21.9%)."
)

_FY26_CONSOLIDATED_IFRS_NOTE = (
    "FY2026-FY Consolidated note: IFRS-INR Operating profit embeds the INR 1,289 Cr Labour Codes "
    "expense in employee costs and INR 165 Cr PPE sale gain inside administrative expenses "
    "(differing by INR 1,124 Cr from Ind AS PBT-before-exceptional + Finance cost - Other income)."
)


@dataclass(frozen=True)
class _ResolvedOperand:
    """Intermediate unrounded operand with full leaf fact provenance."""

    value_crores: Decimal
    accounting_standard: str
    is_proxy: bool
    formula_tag: str
    display_expr: str
    inputs: tuple[tuple[str, str], ...]
    caveats: tuple[str, ...] = ()


def _format_crores(value: Decimal) -> str:
    quant = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    normalised = Decimal(0) if quant == 0 else quant.normalize()
    text = format(normalised, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _format_percent(value: Decimal) -> str:
    quant = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return format(Decimal("0.00") if quant == 0 else quant, "f")


def _format_bps(value: Decimal) -> str:
    quant = value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return str(int(Decimal(0) if quant == 0 else quant))


def _make_calc_id(
    *,
    company_id: str,
    reporting_basis: str,
    accounting_basis: AccountingBasis,
    calc_metric_code: str,
    formula_version: str,
    reporting_period: str,
    comparison_period: str | None,
) -> str:
    comp_part = f"_vs_{comparison_period.lower()}" if comparison_period else ""
    return (
        f"calc_{company_id.lower()}_{reporting_basis.lower()}_{accounting_basis.value.lower()}_"
        f"{calc_metric_code.lower()}_{formula_version}_{reporting_period.lower()}{comp_part}"
    )


def _crores_from_candidate(cand: FactCandidate) -> Decimal:
    return cand.canonical_value_inr / CRORE_DIVISOR


def _collect_abstained_inputs(
    tagged_resolutions: list[tuple[str, SeriesResolution]],
) -> tuple[ComputationStatus, str, tuple[tuple[str, str], ...]]:
    """Map blocked operand resolutions cleanly into CONFLICTING / UNVALIDATED / MISSING."""
    inputs: list[tuple[str, str]] = []
    reasons: list[str] = []
    has_conflict = False
    has_unvalidated = False

    for role_prefix, res in tagged_resolutions:
        if res.status == "CONFLICTING":
            has_conflict = True
            if res.reason:
                reasons.append(res.reason)
            for idx, cand in enumerate(res.candidates, start=1):
                inputs.append((f"{role_prefix}_CONFLICT_{idx}", cand.fact_id))
        elif res.status == "UNVALIDATED":
            has_unvalidated = True
            if res.reason:
                reasons.append(res.reason)
            for idx, cand in enumerate(res.candidates, start=1):
                inputs.append((f"{role_prefix}_UNVALIDATED_{idx}", cand.fact_id))
        elif res.status == "RESOLVED" and res.canonical is not None:
            inputs.append((role_prefix, res.canonical.fact_id))
        else:
            reasons.append(f"Missing required fact for {role_prefix}.")

    if has_conflict:
        status = ComputationStatus.CONFLICTING_INPUTS
    elif has_unvalidated:
        status = ComputationStatus.UNVALIDATED_INPUT
    else:
        status = ComputationStatus.NOT_COMPARABLE_MISSING_PERIOD

    return status, " ".join(reasons), tuple(inputs)


def _get_res(
    resolved: dict[tuple[str, str, str, str], SeriesResolution],
    basis: str,
    standard: str,
    metric_code: str,
    period: str,
) -> SeriesResolution:
    return resolved.get(
        (basis, standard, metric_code, period),
        SeriesResolution(status="MISSING", canonical=None, candidates=(), reason=None),
    )


def _resolve_indas_op_proxy(
    resolved: dict[tuple[str, str, str, str], SeriesResolution],
    company_id: str,
    basis: str,
    period: str,
    role_prefix: str,
) -> tuple[_ResolvedOperand | None, ComputationStatus | None, str, tuple[tuple[str, str], ...]]:
    pbt_res = _get_res(resolved, basis, "IND_AS", "PBT_BEFORE_EXCEPTIONAL", period)
    fin_res = _get_res(resolved, basis, "IND_AS", "FINANCE_COSTS", period)
    oth_res = _get_res(resolved, basis, "IND_AS", "OTHER_INCOME", period)

    tagged = [
        (f"{role_prefix}_PBT_BEFORE_EXCEPTIONAL", pbt_res),
        (f"{role_prefix}_FINANCE_COSTS", fin_res),
        (f"{role_prefix}_OTHER_INCOME", oth_res),
    ]
    if any(r.status != "RESOLVED" or r.canonical is None for _, r in tagged):
        st, reason, inp = _collect_abstained_inputs(tagged)
        return None, st, reason, inp

    assert pbt_res.canonical and fin_res.canonical and oth_res.canonical
    pbt_cr = _crores_from_candidate(pbt_res.canonical)
    fin_cr = _crores_from_candidate(fin_res.canonical)
    oth_cr = _crores_from_candidate(oth_res.canonical)
    op_cr = pbt_cr + fin_cr - oth_cr

    caveats: tuple[str, ...] = ()
    if company_id == INFOSYS_COMPANY_ID and basis == "STANDALONE" and period == "FY2026-FY":
        caveats = (_FY26_STANDALONE_PROXY_CAVEAT,)

    return (
        _ResolvedOperand(
            value_crores=op_cr,
            accounting_standard="IND_AS",
            is_proxy=True,
            formula_tag="indas_proxy",
            display_expr=(
                f"({pbt_res.canonical.fact_id}[{_format_crores(pbt_cr)}] + "
                f"{fin_res.canonical.fact_id}[{_format_crores(fin_cr)}] - "
                f"{oth_res.canonical.fact_id}[{_format_crores(oth_cr)}])"
            ),
            inputs=(
                (f"{role_prefix}_PBT_BEFORE_EXCEPTIONAL", pbt_res.canonical.fact_id),
                (f"{role_prefix}_FINANCE_COSTS", fin_res.canonical.fact_id),
                (f"{role_prefix}_OTHER_INCOME", oth_res.canonical.fact_id),
            ),
            caveats=caveats,
        ),
        None,
        "",
        (),
    )


def _resolve_operating_profit_operand(
    resolved: dict[tuple[str, str, str, str], SeriesResolution],
    company_id: str,
    basis: str,
    period: str,
    role_prefix: str,
) -> tuple[_ResolvedOperand | None, ComputationStatus | None, str, tuple[tuple[str, str], ...]]:
    """Prefer directly reported IFRS-INR Operating Profit; fall back to Ind AS proxy when absent."""
    rep_res = _get_res(resolved, basis, "IFRS_INR", "OPERATING_PROFIT_REPORTED", period)
    if rep_res.status == "RESOLVED" and rep_res.canonical is not None:
        val_cr = _crores_from_candidate(rep_res.canonical)
        caveats = (
            (_FY26_CONSOLIDATED_IFRS_NOTE,)
            if (company_id == INFOSYS_COMPANY_ID and basis == "CONSOLIDATED" and period == "FY2026-FY")
            else ()
        )
        return (
            _ResolvedOperand(
                value_crores=val_cr,
                accounting_standard="IFRS_INR",
                is_proxy=False,
                formula_tag="ifrs_rep",
                display_expr=f"{rep_res.canonical.fact_id}[{_format_crores(val_cr)}]",
                inputs=((f"{role_prefix}_OPERATING_PROFIT_REPORTED", rep_res.canonical.fact_id),),
                caveats=caveats,
            ),
            None,
            "",
            (),
        )
    if rep_res.status in ("CONFLICTING", "UNVALIDATED"):
        st, reason, inp = _collect_abstained_inputs(
            [(f"{role_prefix}_OPERATING_PROFIT_REPORTED", rep_res)]
        )
        return None, st, reason, inp

    return _resolve_indas_op_proxy(resolved, company_id, basis, period, role_prefix)


def _resolve_direct_fact_operand(
    resolved: dict[tuple[str, str, str, str], SeriesResolution],
    basis: str,
    standard: str,
    metric_code: str,
    period: str,
    role_prefix: str,
) -> tuple[_ResolvedOperand | None, ComputationStatus | None, str, tuple[tuple[str, str], ...]]:
    res = _get_res(resolved, basis, standard, metric_code, period)
    role_name = f"{role_prefix}_{metric_code}"
    if res.status != "RESOLVED" or res.canonical is None:
        st, reason, inp = _collect_abstained_inputs([(role_name, res)])
        return None, st, reason, inp

    val_cr = _crores_from_candidate(res.canonical)
    return (
        _ResolvedOperand(
            value_crores=val_cr,
            accounting_standard=standard,
            is_proxy=False,
            formula_tag=metric_code.lower(),
            display_expr=f"{res.canonical.fact_id}[{_format_crores(val_cr)}]",
            inputs=((role_name, res.canonical.fact_id),),
        ),
        None,
        "",
        (),
    )


def _build_metric(
    *,
    company_id: str,
    reporting_basis: str,
    accounting_basis: AccountingBasis,
    calc_metric_code: str,
    formula_version: str,
    metric_definition_note: str,
    reporting_period: str,
    comparison_period: str | None,
    formula_expression: str,
    computation_status: ComputationStatus,
    output_value: str | None,
    output_unit: str,
    inputs: tuple[tuple[str, str], ...],
) -> ComputedMetricSpec:
    return ComputedMetricSpec(
        calc_id=_make_calc_id(
            company_id=company_id,
            reporting_basis=reporting_basis,
            accounting_basis=accounting_basis,
            calc_metric_code=calc_metric_code,
            formula_version=formula_version,
            reporting_period=reporting_period,
            comparison_period=comparison_period,
        ),
        company_id=company_id,
        reporting_basis=reporting_basis,
        accounting_basis=accounting_basis,
        calc_metric_code=calc_metric_code,
        formula_version=formula_version,
        metric_definition_note=metric_definition_note,
        reporting_period=reporting_period,
        comparison_period=comparison_period,
        formula_expression=formula_expression,
        computation_status=computation_status,
        output_value=output_value,
        output_unit=output_unit,
        inputs=inputs,
    )


def _evaluate_growth_metric(
    *,
    company_id: str,
    basis: str,
    period: str,
    base_period: str,
    calc_metric_code: str,
    formula_version: str,
    accounting_basis: AccountingBasis,
    cur_op: _ResolvedOperand | None,
    cur_err_st: ComputationStatus | None,
    cur_err_msg: str,
    cur_err_inp: tuple[tuple[str, str], ...],
    prev_op: _ResolvedOperand | None,
    prev_err_st: ComputationStatus | None,
    prev_err_msg: str,
    prev_err_inp: tuple[tuple[str, str], ...],
    base_note: str,
) -> ComputedMetricSpec:
    if cur_op is None or prev_op is None:
        statuses = [s for s in (cur_err_st, prev_err_st) if s is not None]
        if ComputationStatus.CONFLICTING_INPUTS in statuses:
            ab_status = ComputationStatus.CONFLICTING_INPUTS
        elif ComputationStatus.UNVALIDATED_INPUT in statuses:
            ab_status = ComputationStatus.UNVALIDATED_INPUT
        else:
            ab_status = ComputationStatus.NOT_COMPARABLE_MISSING_PERIOD

        cur_inputs = cur_op.inputs if cur_op is not None else cur_err_inp
        prev_inputs = prev_op.inputs if prev_op is not None else prev_err_inp
        cur_expr = cur_op.display_expr if cur_op is not None else f"blocked[{period}]"
        prev_expr = prev_op.display_expr if prev_op is not None else f"blocked[{base_period}]"
        msgs = " ".join(m for m in (cur_err_msg, prev_err_msg) if m)
        return _build_metric(
            company_id=company_id,
            reporting_basis=basis,
            accounting_basis=accounting_basis,
            calc_metric_code=calc_metric_code,
            formula_version=formula_version,
            metric_definition_note=f"{base_note} Abstained: {msgs}".strip(),
            reporting_period=period,
            comparison_period=base_period,
            formula_expression=f"(({cur_expr} - {prev_expr}) / {prev_expr}) * 100",
            computation_status=ab_status,
            output_value=None,
            output_unit="PERCENT",
            inputs=tuple(dict.fromkeys(cur_inputs + prev_inputs)),
        )

    if (cur_op.accounting_standard != prev_op.accounting_standard) or (cur_op.is_proxy != prev_op.is_proxy):
        return _build_metric(
            company_id=company_id,
            reporting_basis=basis,
            accounting_basis=accounting_basis,
            calc_metric_code=calc_metric_code,
            formula_version=formula_version,
            metric_definition_note=(
                f"{base_note} Abstained: accounting definition mismatch between {period} "
                f"({cur_op.accounting_standard}, proxy={cur_op.is_proxy}) and {base_period} "
                f"({prev_op.accounting_standard}, proxy={prev_op.is_proxy})."
            ),
            reporting_period=period,
            comparison_period=base_period,
            formula_expression=f"(({cur_op.display_expr} - {prev_op.display_expr}) / {prev_op.display_expr}) * 100",
            computation_status=ComputationStatus.DEFINITION_MISMATCH,
            output_value=None,
            output_unit="PERCENT",
            inputs=cur_op.inputs + prev_op.inputs,
        )

    if prev_op.value_crores <= Decimal("0"):
        return _build_metric(
            company_id=company_id,
            reporting_basis=basis,
            accounting_basis=accounting_basis,
            calc_metric_code=calc_metric_code,
            formula_version=formula_version,
            metric_definition_note=(
                f"{base_note} Abstained: non-positive base value ({_format_crores(prev_op.value_crores)} Cr) "
                f"in {base_period} prevents meaningful percentage growth."
            ),
            reporting_period=period,
            comparison_period=base_period,
            formula_expression=f"(({cur_op.display_expr} - {prev_op.display_expr}) / {prev_op.display_expr}) * 100",
            computation_status=ComputationStatus.NOT_APPLICABLE_NON_POSITIVE_BASE,
            output_value=None,
            output_unit="PERCENT",
            inputs=cur_op.inputs + prev_op.inputs,
        )

    pct = ((cur_op.value_crores - prev_op.value_crores) / prev_op.value_crores) * HUNDRED
    caveats = tuple(dict.fromkeys(cur_op.caveats + prev_op.caveats))
    full_note = f"{base_note} {' '.join(caveats)}".strip()
    return _build_metric(
        company_id=company_id,
        reporting_basis=basis,
        accounting_basis=accounting_basis,
        calc_metric_code=calc_metric_code,
        formula_version=formula_version,
        metric_definition_note=full_note,
        reporting_period=period,
        comparison_period=base_period,
        formula_expression=f"(({cur_op.display_expr} - {prev_op.display_expr}) / {prev_op.display_expr}) * 100",
        computation_status=ComputationStatus.COMPUTED,
        output_value=_format_percent(pct),
        output_unit="PERCENT",
        inputs=cur_op.inputs + prev_op.inputs,
    )


def _evaluate_margin_bps_metric(
    *,
    company_id: str,
    basis: str,
    period: str,
    base_period: str,
    calc_metric_code: str,
    resolved: dict[tuple[str, str, str, str], SeriesResolution],
) -> ComputedMetricSpec:
    cur_op, cur_op_st, cur_op_msg, cur_op_inp = _resolve_operating_profit_operand(
        resolved, company_id, basis, period, "CURRENT"
    )
    cur_rev, cur_rev_st, cur_rev_msg, cur_rev_inp = _resolve_direct_fact_operand(
        resolved, basis, "IND_AS", "REVENUE", period, "CURRENT"
    )
    prev_op, prev_op_st, prev_op_msg, prev_op_inp = _resolve_operating_profit_operand(
        resolved, company_id, basis, base_period, "PRIOR"
    )
    prev_rev, prev_rev_st, prev_rev_msg, prev_rev_inp = _resolve_direct_fact_operand(
        resolved, basis, "IND_AS", "REVENUE", base_period, "PRIOR"
    )

    is_ifrs_rep = cur_op is not None and not cur_op.is_proxy
    acc_basis = AccountingBasis.CROSS_STANDARD if is_ifrs_rep else AccountingBasis.IND_AS
    formula_ver = "op_margin_bps_ifrs_rep_v1" if is_ifrs_rep else "op_margin_bps_indas_proxy_v1"
    base_note = (
        "Operating margin change (bps) using IFRS_INR OPERATING_PROFIT_REPORTED over IND_AS REVENUE "
        "(unrounded intermediate Decimal ratios, ROUND_HALF_UP to integer bps)."
        if is_ifrs_rep
        else "Internally derived Operating margin proxy change (bps) using IND_AS pre-exceptional operating-profit "
        "proxy over IND_AS REVENUE (unrounded intermediate Decimal ratios; NOT interchangeable with published margin bps)."
    )

    missing_or_blocked = [
        (op, st, msg, inp)
        for op, st, msg, inp in (
            (cur_op, cur_op_st, cur_op_msg, cur_op_inp),
            (cur_rev, cur_rev_st, cur_rev_msg, cur_rev_inp),
            (prev_op, prev_op_st, prev_op_msg, prev_op_inp),
            (prev_rev, prev_rev_st, prev_rev_msg, prev_rev_inp),
        )
        if op is None
    ]
    if missing_or_blocked:
        # Preserve priority: CONFLICTING > UNVALIDATED > MISSING_PERIOD
        statuses = [st for _, st, _, _ in missing_or_blocked if st is not None]
        if ComputationStatus.CONFLICTING_INPUTS in statuses:
            final_st = ComputationStatus.CONFLICTING_INPUTS
        elif ComputationStatus.UNVALIDATED_INPUT in statuses:
            final_st = ComputationStatus.UNVALIDATED_INPUT
        else:
            final_st = ComputationStatus.NOT_COMPARABLE_MISSING_PERIOD

        all_inp: list[tuple[str, str]] = []
        for op in (cur_op, cur_rev, prev_op, prev_rev):
            if op is not None:
                all_inp.extend(op.inputs)
        for _, _, _, inp in missing_or_blocked:
            all_inp.extend(inp)
        all_msg = " ".join(msg for _, _, msg, _ in missing_or_blocked if msg)
        return _build_metric(
            company_id=company_id,
            reporting_basis=basis,
            accounting_basis=acc_basis,
            calc_metric_code=calc_metric_code,
            formula_version=formula_ver,
            metric_definition_note=f"{base_note} Abstained: {all_msg}".strip(),
            reporting_period=period,
            comparison_period=base_period,
            formula_expression="((op_cur / rev_cur) - (op_base / rev_base)) * 10000 [abstained]",
            computation_status=final_st,
            output_value=None,
            output_unit="BPS",
            inputs=tuple(dict.fromkeys(all_inp)),
        )

    assert cur_op and cur_rev and prev_op and prev_rev
    if (cur_op.accounting_standard != prev_op.accounting_standard) or (cur_op.is_proxy != prev_op.is_proxy):
        return _build_metric(
            company_id=company_id,
            reporting_basis=basis,
            accounting_basis=acc_basis,
            calc_metric_code=calc_metric_code,
            formula_version=formula_ver,
            metric_definition_note=f"{base_note} Abstained: definition mismatch between {period} and {base_period}.",
            reporting_period=period,
            comparison_period=base_period,
            formula_expression=(
                f"(({cur_op.display_expr} / {cur_rev.display_expr}) - "
                f"({prev_op.display_expr} / {prev_rev.display_expr})) * 10000"
            ),
            computation_status=ComputationStatus.DEFINITION_MISMATCH,
            output_value=None,
            output_unit="BPS",
            inputs=cur_op.inputs + cur_rev.inputs + prev_op.inputs + prev_rev.inputs,
        )

    if cur_rev.value_crores <= Decimal("0") or prev_rev.value_crores <= Decimal("0"):
        return _build_metric(
            company_id=company_id,
            reporting_basis=basis,
            accounting_basis=acc_basis,
            calc_metric_code=calc_metric_code,
            formula_version=formula_ver,
            metric_definition_note=f"{base_note} Abstained: non-positive revenue denominator.",
            reporting_period=period,
            comparison_period=base_period,
            formula_expression=(
                f"(({cur_op.display_expr} / {cur_rev.display_expr}) - "
                f"({prev_op.display_expr} / {prev_rev.display_expr})) * 10000"
            ),
            computation_status=ComputationStatus.NOT_APPLICABLE_NON_POSITIVE_BASE,
            output_value=None,
            output_unit="BPS",
            inputs=cur_op.inputs + cur_rev.inputs + prev_op.inputs + prev_rev.inputs,
        )

    bps = ((cur_op.value_crores / cur_rev.value_crores) - (prev_op.value_crores / prev_rev.value_crores)) * TEN_THOUSAND
    caveats = tuple(dict.fromkeys(cur_op.caveats + prev_op.caveats))
    return _build_metric(
        company_id=company_id,
        reporting_basis=basis,
        accounting_basis=acc_basis,
        calc_metric_code=calc_metric_code,
        formula_version=formula_ver,
        metric_definition_note=f"{base_note} {' '.join(caveats)}".strip(),
        reporting_period=period,
        comparison_period=base_period,
        formula_expression=(
            f"(({cur_op.display_expr} / {cur_rev.display_expr}) - "
            f"({prev_op.display_expr} / {prev_rev.display_expr})) * 10000"
        ),
        computation_status=ComputationStatus.COMPUTED,
        output_value=_format_bps(bps),
        output_unit="BPS",
        inputs=cur_op.inputs + cur_rev.inputs + prev_op.inputs + prev_rev.inputs,
    )


def compute_company_metrics(
    *,
    company_id: str,
    resolved: dict[tuple[str, str, str, str], SeriesResolution],
) -> tuple[list[ComputedMetricSpec], int]:
    """Deterministically compute all scoped BL-04 single-period and comparative metrics."""
    if not resolved:
        raise FinancialEngineError(f"No financial facts found for company_id={company_id!r}.")

    periods_by_basis: dict[str, set[str]] = {"CONSOLIDATED": set(), "STANDALONE": set()}
    for basis, _, _, period in resolved:
        if basis in periods_by_basis:
            periods_by_basis[basis].add(period)

    results: list[ComputedMetricSpec] = []
    periods_evaluated = 0

    with localcontext() as ctx:
        ctx.prec = 28

        for basis in ("CONSOLIDATED", "STANDALONE"):
            sorted_periods = sorted(periods_by_basis[basis], key=period_sort_key)
            periods_evaluated += len(sorted_periods)

            for period in sorted_periods:
                op_op, op_st, op_msg, op_inp = _resolve_operating_profit_operand(
                    resolved, company_id, basis, period, "CURRENT"
                )
                rev_op, rev_st, rev_msg, rev_inp = _resolve_direct_fact_operand(
                    resolved, basis, "IND_AS", "REVENUE", period, "CURRENT"
                )
                da_op, da_st, da_msg, da_inp = _resolve_direct_fact_operand(
                    resolved, basis, "IND_AS", "DEPRECIATION_AMORTISATION", period, "CURRENT"
                )

                # 1. OPERATING_PROFIT_DERIVED (only when OPERATING_PROFIT_REPORTED is absent, i.e., Standalone)
                has_reported_op = (
                    (basis, "IFRS_INR", "OPERATING_PROFIT_REPORTED", period) in resolved
                )
                if not has_reported_op:
                    if op_op is not None:
                        results.append(
                            _build_metric(
                                company_id=company_id,
                                reporting_basis=basis,
                                accounting_basis=AccountingBasis.IND_AS,
                                calc_metric_code="OPERATING_PROFIT_DERIVED",
                                formula_version="op_profit_indas_pbt_ex_proxy_v1",
                                metric_definition_note=(
                                    "Internally derived Ind AS pre-exceptional operating-profit proxy "
                                    "(not a company-reported figure; not interchangeable with published Operating Profit). "
                                    "Formula: IND_AS PBT_BEFORE_EXCEPTIONAL + FINANCE_COSTS - OTHER_INCOME. "
                                    + " ".join(op_op.caveats)
                                ).strip(),
                                reporting_period=period,
                                comparison_period=None,
                                formula_expression=op_op.display_expr,
                                computation_status=ComputationStatus.COMPUTED,
                                output_value=_format_crores(op_op.value_crores),
                                output_unit="INR_CRORES",
                                inputs=op_op.inputs,
                            )
                        )
                    else:
                        assert op_st is not None
                        results.append(
                            _build_metric(
                                company_id=company_id,
                                reporting_basis=basis,
                                accounting_basis=AccountingBasis.IND_AS,
                                calc_metric_code="OPERATING_PROFIT_DERIVED",
                                formula_version="op_profit_indas_pbt_ex_proxy_v1",
                                metric_definition_note=(
                                    f"Internally derived Ind AS pre-exceptional operating-profit proxy. Abstained: {op_msg}"
                                ).strip(),
                                reporting_period=period,
                                comparison_period=None,
                                formula_expression="PBT_BEFORE_EXCEPTIONAL + FINANCE_COSTS - OTHER_INCOME [abstained]",
                                computation_status=op_st,
                                output_value=None,
                                output_unit="INR_CRORES",
                                inputs=op_inp,
                            )
                        )

                # 2. EBITDA_DERIVED (explicitly distinguished from unprinted EBITDA_REPORTED)
                is_cross = has_reported_op
                ebitda_basis = AccountingBasis.CROSS_STANDARD if is_cross else AccountingBasis.IND_AS
                ebitda_ver = (
                    "ebitda_from_ifrs_op_rep_plus_indas_da_v1"
                    if is_cross
                    else "ebitda_from_indas_op_proxy_plus_da_v1"
                )
                ebitda_prefix = (
                    "Internally derived EBITDA proxy (NOT an Infosys-reported figure; Infosys does not disclose EBITDA)."
                    if company_id == INFOSYS_COMPANY_ID
                    else "Internally derived EBITDA proxy (NOT a company-reported figure; derived from component lines)."
                )
                ebitda_note = (
                    f"{ebitda_prefix} "
                    "Combines IFRS_INR OPERATING_PROFIT_REPORTED (post-D&A) + IND_AS DEPRECIATION_AMORTISATION."
                    if is_cross
                    else f"{ebitda_prefix} "
                    "Combines IND_AS pre-exceptional operating-profit proxy + IND_AS DEPRECIATION_AMORTISATION."
                )
                if op_op is not None and da_op is not None:
                    ebitda_val = op_op.value_crores + da_op.value_crores
                    results.append(
                        _build_metric(
                            company_id=company_id,
                            reporting_basis=basis,
                            accounting_basis=ebitda_basis,
                            calc_metric_code="EBITDA_DERIVED",
                            formula_version=ebitda_ver,
                            metric_definition_note=f"{ebitda_note} {' '.join(op_op.caveats)}".strip(),
                            reporting_period=period,
                            comparison_period=None,
                            formula_expression=f"{op_op.display_expr} + {da_op.display_expr}",
                            computation_status=ComputationStatus.COMPUTED,
                            output_value=_format_crores(ebitda_val),
                            output_unit="INR_CRORES",
                            inputs=op_op.inputs + da_op.inputs,
                        )
                    )
                else:
                    ab_st = (
                        ComputationStatus.CONFLICTING_INPUTS
                        if ComputationStatus.CONFLICTING_INPUTS in (op_st, da_st)
                        else (
                            ComputationStatus.UNVALIDATED_INPUT
                            if ComputationStatus.UNVALIDATED_INPUT in (op_st, da_st)
                            else ComputationStatus.NOT_COMPARABLE_MISSING_PERIOD
                        )
                    )
                    eb_inputs = (op_op.inputs if op_op else op_inp) + (da_op.inputs if da_op else da_inp)
                    results.append(
                        _build_metric(
                            company_id=company_id,
                            reporting_basis=basis,
                            accounting_basis=ebitda_basis,
                            calc_metric_code="EBITDA_DERIVED",
                            formula_version=ebitda_ver,
                            metric_definition_note=f"{ebitda_note} Abstained: {op_msg} {da_msg}".strip(),
                            reporting_period=period,
                            comparison_period=None,
                            formula_expression="OperatingProfit + DEPRECIATION_AMORTISATION [abstained]",
                            computation_status=ab_st,
                            output_value=None,
                            output_unit="INR_CRORES",
                            inputs=tuple(dict.fromkeys(eb_inputs)),
                        )
                    )

                # 3. OPERATING_MARGIN_PCT
                margin_basis = AccountingBasis.CROSS_STANDARD if is_cross else AccountingBasis.IND_AS
                margin_ver = "op_margin_ifrs_op_rep_over_rev_v1" if is_cross else "op_margin_indas_proxy_over_rev_v1"
                margin_owner_label = "Infosys's" if company_id == INFOSYS_COMPANY_ID else "the company's"
                margin_note = (
                    "Operating margin (%) computed as IFRS_INR OPERATING_PROFIT_REPORTED / IND_AS REVENUE * 100."
                    if is_cross
                    else "Internally derived Ind AS pre-exceptional operating-margin proxy (%) "
                    f"(NOT interchangeable with {margin_owner_label} published Standalone Operating Margin)."
                )
                if op_op is not None and rev_op is not None:
                    if rev_op.value_crores <= Decimal("0"):
                        results.append(
                            _build_metric(
                                company_id=company_id,
                                reporting_basis=basis,
                                accounting_basis=margin_basis,
                                calc_metric_code="OPERATING_MARGIN_PCT",
                                formula_version=margin_ver,
                                metric_definition_note=f"{margin_note} Abstained: non-positive revenue.",
                                reporting_period=period,
                                comparison_period=None,
                                formula_expression=f"({op_op.display_expr} / {rev_op.display_expr}) * 100",
                                computation_status=ComputationStatus.NOT_APPLICABLE_NON_POSITIVE_BASE,
                                output_value=None,
                                output_unit="PERCENT",
                                inputs=op_op.inputs + rev_op.inputs,
                            )
                        )
                    else:
                        m_pct = (op_op.value_crores / rev_op.value_crores) * HUNDRED
                        results.append(
                            _build_metric(
                                company_id=company_id,
                                reporting_basis=basis,
                                accounting_basis=margin_basis,
                                calc_metric_code="OPERATING_MARGIN_PCT",
                                formula_version=margin_ver,
                                metric_definition_note=f"{margin_note} {' '.join(op_op.caveats)}".strip(),
                                reporting_period=period,
                                comparison_period=None,
                                formula_expression=f"({op_op.display_expr} / {rev_op.display_expr}) * 100",
                                computation_status=ComputationStatus.COMPUTED,
                                output_value=_format_percent(m_pct),
                                output_unit="PERCENT",
                                inputs=op_op.inputs + rev_op.inputs,
                            )
                        )
                else:
                    ab_st = (
                        ComputationStatus.CONFLICTING_INPUTS
                        if ComputationStatus.CONFLICTING_INPUTS in (op_st, rev_st)
                        else (
                            ComputationStatus.UNVALIDATED_INPUT
                            if ComputationStatus.UNVALIDATED_INPUT in (op_st, rev_st)
                            else ComputationStatus.NOT_COMPARABLE_MISSING_PERIOD
                        )
                    )
                    m_inputs = (op_op.inputs if op_op else op_inp) + (rev_op.inputs if rev_op else rev_inp)
                    results.append(
                        _build_metric(
                            company_id=company_id,
                            reporting_basis=basis,
                            accounting_basis=margin_basis,
                            calc_metric_code="OPERATING_MARGIN_PCT",
                            formula_version=margin_ver,
                            metric_definition_note=f"{margin_note} Abstained: {op_msg} {rev_msg}".strip(),
                            reporting_period=period,
                            comparison_period=None,
                            formula_expression="(OperatingProfit / REVENUE) * 100 [abstained]",
                            computation_status=ab_st,
                            output_value=None,
                            output_unit="PERCENT",
                            inputs=tuple(dict.fromkeys(m_inputs)),
                        )
                    )

                # 4. Comparative YoY & QoQ Growth + Margin BPS
                comp_specs: list[tuple[str, str]] = [("YOY", yoy_base_period(period))]
                qoq_prev = qoq_base_period(period)
                if qoq_prev is not None:
                    comp_specs.append(("QOQ", qoq_prev))

                pat_cur, pat_cur_st, pat_cur_msg, pat_cur_inp = _resolve_direct_fact_operand(
                    resolved, basis, "IND_AS", "PAT", period, "CURRENT"
                )

                for kind, base_period in comp_specs:
                    # Revenue YoY / QoQ
                    rev_prev, rev_prev_st, rev_prev_msg, rev_prev_inp = _resolve_direct_fact_operand(
                        resolved, basis, "IND_AS", "REVENUE", base_period, "PRIOR"
                    )
                    results.append(
                        _evaluate_growth_metric(
                            company_id=company_id,
                            basis=basis,
                            period=period,
                            base_period=base_period,
                            calc_metric_code=f"REVENUE_{kind}_PCT",
                            formula_version="growth_pct_direct_fact_v1",
                            accounting_basis=AccountingBasis.IND_AS,
                            cur_op=rev_op,
                            cur_err_st=rev_st,
                            cur_err_msg=rev_msg,
                            cur_err_inp=rev_inp,
                            prev_op=rev_prev,
                            prev_err_st=rev_prev_st,
                            prev_err_msg=rev_prev_msg,
                            prev_err_inp=rev_prev_inp,
                            base_note=f"IND_AS Revenue from operations {kind} growth (%).",
                        )
                    )

                    # Operating Profit YoY / QoQ
                    op_prev, op_prev_st, op_prev_msg, op_prev_inp = _resolve_operating_profit_operand(
                        resolved, company_id, basis, base_period, "PRIOR"
                    )
                    op_acc_basis = AccountingBasis.IFRS_INR if is_cross else AccountingBasis.IND_AS
                    op_growth_ver = "op_growth_pct_ifrs_rep_v1" if is_cross else "op_growth_pct_indas_proxy_v1"
                    op_growth_note = (
                        f"IFRS_INR OPERATING_PROFIT_REPORTED {kind} growth (%)."
                        if is_cross
                        else f"Internally derived IND_AS pre-exceptional operating-profit proxy {kind} growth (%) "
                        "(NOT interchangeable with company-reported growth)."
                    )
                    results.append(
                        _evaluate_growth_metric(
                            company_id=company_id,
                            basis=basis,
                            period=period,
                            base_period=base_period,
                            calc_metric_code=f"OP_PROFIT_{kind}_PCT",
                            formula_version=op_growth_ver,
                            accounting_basis=op_acc_basis,
                            cur_op=op_op,
                            cur_err_st=op_st,
                            cur_err_msg=op_msg,
                            cur_err_inp=op_inp,
                            prev_op=op_prev,
                            prev_err_st=op_prev_st,
                            prev_err_msg=op_prev_msg,
                            prev_err_inp=op_prev_inp,
                            base_note=op_growth_note,
                        )
                    )

                    # PAT YoY / QoQ
                    pat_prev, pat_prev_st, pat_prev_msg, pat_prev_inp = _resolve_direct_fact_operand(
                        resolved, basis, "IND_AS", "PAT", base_period, "PRIOR"
                    )
                    pat_note = (
                        f"IND_AS total PAT (Profit for the period/year, including non-controlling interest) {kind} growth (%)."
                        if basis == "CONSOLIDATED"
                        else f"IND_AS Standalone PAT {kind} growth (%)."
                    )
                    results.append(
                        _evaluate_growth_metric(
                            company_id=company_id,
                            basis=basis,
                            period=period,
                            base_period=base_period,
                            calc_metric_code=f"PAT_{kind}_PCT",
                            formula_version="growth_pct_direct_fact_v1",
                            accounting_basis=AccountingBasis.IND_AS,
                            cur_op=pat_cur,
                            cur_err_st=pat_cur_st,
                            cur_err_msg=pat_cur_msg,
                            cur_err_inp=pat_cur_inp,
                            prev_op=pat_prev,
                            prev_err_st=pat_prev_st,
                            prev_err_msg=pat_prev_msg,
                            prev_err_inp=pat_prev_inp,
                            base_note=pat_note,
                        )
                    )

                    # Operating Margin BPS YoY / QoQ
                    results.append(
                        _evaluate_margin_bps_metric(
                            company_id=company_id,
                            basis=basis,
                            period=period,
                            base_period=base_period,
                            calc_metric_code=f"OP_MARGIN_{kind}_BPS",
                            resolved=resolved,
                        )
                    )

    return results, periods_evaluated
