# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Transactional persistence service for BL-04 deterministic financial engine."""

from __future__ import annotations

import sqlite3
import uuid
from collections import Counter
from datetime import datetime, timezone

from app.db.repository import upsert_calculated_metric_with_inputs
from app.engine.formulas import compute_company_metrics
from app.engine.models import ComputationStatus, EngineRunSummary, FinancialEngineError
from app.engine.selector import load_fact_candidates, resolve_series
from app.ingestion.manifest import INFOSYS_COMPANY_ID


def run_financial_engine_for_company(
    conn: sqlite3.Connection,
    company_id: str = INFOSYS_COMPANY_ID,
    *,
    computed_at: str | None = None,
) -> EngineRunSummary:
    """Load facts, compute deterministic metrics, and persist atomically to SQLite."""
    if company_id != INFOSYS_COMPANY_ID:
        raise FinancialEngineError(
            f"BL-04 scope is restricted to Infosys ({INFOSYS_COMPANY_ID!r}); "
            f"received {company_id!r}."
        )

    candidates = load_fact_candidates(conn, company_id)
    resolved = resolve_series(candidates)
    metrics, periods_evaluated = compute_company_metrics(
        company_id=company_id,
        resolved=resolved,
    )

    stamp = computed_at or datetime.now(timezone.utc).isoformat()
    started_tx = False
    savepoint_name: str | None = None
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE;")
        started_tx = True
    else:
        savepoint_name = f"sp_bl04_eng_{uuid.uuid4().hex[:12]}"
        conn.execute(f"SAVEPOINT {savepoint_name};")

    try:
        for spec in metrics:
            upsert_calculated_metric_with_inputs(
                conn,
                calc_id=spec.calc_id,
                company_id=spec.company_id,
                reporting_basis=spec.reporting_basis,
                accounting_basis=spec.accounting_basis.value,
                calc_metric_code=spec.calc_metric_code,
                formula_version=spec.formula_version,
                metric_definition_note=spec.metric_definition_note,
                reporting_period=spec.reporting_period,
                comparison_period=spec.comparison_period,
                formula_expression=spec.formula_expression,
                computation_status=spec.computation_status.value,
                output_value=spec.output_value,
                output_unit=spec.output_unit,
                computed_at=stamp,
                inputs=list(spec.inputs),
            )

        fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_violations:
            raise FinancialEngineError(
                f"Foreign-key check failed after BL-04 persistence: {[tuple(v) for v in fk_violations]}"
            )

        if started_tx:
            conn.execute("COMMIT;")
        else:
            conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
    except BaseException as exc:
        try:
            if started_tx:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
            elif savepoint_name is not None:
                conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint_name};")
                conn.execute(f"RELEASE SAVEPOINT {savepoint_name};")
        except Exception as cleanup_exc:
            exc.add_note(
                f"Cleanup warning: failed to roll back BL-04 engine persistence: {cleanup_exc!r}"
            )
        raise

    counts = Counter(m.computation_status.value for m in metrics)
    computed_cnt = counts.get(ComputationStatus.COMPUTED.value, 0)
    abstained_cnt = len(metrics) - computed_cnt

    return EngineRunSummary(
        company_id=company_id,
        periods_evaluated=periods_evaluated,
        metrics_computed=computed_cnt,
        metrics_abstained=abstained_cnt,
        metrics_by_status=dict(sorted(counts.items())),
        calculated_metrics=tuple(metrics),
    )
