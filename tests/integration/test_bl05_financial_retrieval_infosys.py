# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""BL-05.3 read-only integration verification against the persisted Infosys BL-04 corpus."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.engine.models import ComputationStatus
from app.retrieval import (
    BasisMatchStatus,
    DisclosureReportingScope,
    EpistemicClass,
    EvidenceGapType,
    FinancialRetrievalRequest,
    MetricOriginKind,
    RetrievalSearchRequest,
    retrieve_company_evidence_bundle,
    retrieve_financial_evidence,
)

WORKSPACE_DB = (
    Path(__file__).resolve().parents[2] / "data" / "processed" / "bazaar_lens.sqlite3"
)


def _open_readonly_workspace_db() -> sqlite3.Connection:
    assert WORKSPACE_DB.exists(), f"Missing workspace DB at {WORKSPACE_DB}"
    conn = sqlite3.connect(f"file:{WORKSPACE_DB.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON;")
    return conn


def test_infosys_readonly_structured_financial_retrieval_and_repeatability() -> None:
    conn = _open_readonly_workspace_db()
    try:
        # 1. Pre-condition baseline checks: strictly Infosys-only persisted corpus
        assert [r[0] for r in conn.execute("SELECT company_id FROM companies").fetchall()] == ["comp_infy"]
        assert conn.execute("SELECT COUNT(*) FROM financial_facts").fetchone()[0] == 128
        assert conn.execute("SELECT COUNT(*) FROM calculated_metrics").fetchone()[0] == 152
        assert conn.execute("SELECT COUNT(*) FROM calculated_metric_inputs").fetchone()[0] == 428

        # 2. Retrieve complete CONSOLIDATED & STANDALONE structured records read-only
        cons_req = FinancialRetrievalRequest(company_id="comp_infy", reporting_basis="CONSOLIDATED")
        sa_req = FinancialRetrievalRequest(company_id="comp_infy", reporting_basis="STANDALONE")

        cons = retrieve_financial_evidence(conn, cons_req)
        sa = retrieve_financial_evidence(conn, sa_req)

        # All 128 facts pass 5-point statutory provenance without silent drops or failures:
        # 68 CONSOLIDATED rows -> 56 canonical + 12 confirming (FY25/FY26 AR+Q4 pairs)
        # 60 STANDALONE rows   -> 48 canonical + 12 confirming (FY25/FY26 AR+Q4 pairs)
        assert cons.retrieval_audit.raw_fact_rows_scanned == 68
        assert cons.retrieval_audit.valid_statutory_fact_rows == 68
        assert cons.retrieval_audit.invalid_provenance_fact_rows == 0
        assert cons.retrieval_audit.canonical_facts_returned == 56
        assert cons.retrieval_audit.confirming_facts_attached == 12
        assert cons.fact_abstentions == []

        assert sa.retrieval_audit.raw_fact_rows_scanned == 60
        assert sa.retrieval_audit.valid_statutory_fact_rows == 60
        assert sa.retrieval_audit.invalid_provenance_fact_rows == 0
        assert sa.retrieval_audit.canonical_facts_returned == 48
        assert sa.retrieval_audit.confirming_facts_attached == 12
        assert sa.fact_abstentions == []

        assert (
            cons.retrieval_audit.valid_statutory_fact_rows
            + sa.retrieval_audit.valid_statutory_fact_rows
        ) == 128

        # Calculated metrics: 152 total across Consolidated (72) + Standalone (80), 428 input links
        total_calcs = (
            cons.retrieval_audit.computed_metrics_returned
            + cons.retrieval_audit.abstained_metrics_returned
            + sa.retrieval_audit.computed_metrics_returned
            + sa.retrieval_audit.abstained_metrics_returned
        )
        total_computed = (
            cons.retrieval_audit.computed_metrics_returned
            + sa.retrieval_audit.computed_metrics_returned
        )
        total_abstained = (
            cons.retrieval_audit.abstained_metrics_returned
            + sa.retrieval_audit.abstained_metrics_returned
        )
        total_inputs = (
            cons.retrieval_audit.input_provenance_links_hydrated
            + sa.retrieval_audit.input_provenance_links_hydrated
        )
        assert total_calcs == 152
        assert total_computed == 104
        assert total_abstained == 48
        assert total_inputs == 428
        assert cons.retrieval_audit.unclassified_formula_metrics_count == 0
        assert sa.retrieval_audit.unclassified_formula_metrics_count == 0

        # 3. Verify worked FY2027-Q2 figures & CROSS_STANDARD input provenance (no float transport)
        q2_facts = {
            (f.accounting_standard, f.metric_code): f
            for f in cons.reported_facts
            if f.reporting_period == "FY2027-Q2"
        }
        assert q2_facts[("IND_AS", "REVENUE")].display_value_crores == "49244"
        assert q2_facts[("IFRS_INR", "OPERATING_PROFIT_REPORTED")].display_value_crores == "10330"

        q2_calcs = {
            m.calc_metric_code: m
            for m in cons.computed_metrics
            if m.reporting_period == "FY2027-Q2"
        }
        q2_margin = q2_calcs["OPERATING_MARGIN_PCT"]
        assert q2_margin.output_value == "20.98"
        assert q2_margin.accounting_basis == "CROSS_STANDARD"
        assert q2_margin.cross_standard_input_standards == ["IFRS_INR", "IND_AS"]
        assert {(i.accounting_standard, i.page_number, i.display_value_crores) for i in q2_margin.inputs} == {
            ("IFRS_INR", 85, "10330"),
            ("IND_AS", 162, "49244"),
        }

        q2_ebitda = q2_calcs["EBITDA_DERIVED"]
        assert q2_ebitda.output_value == "11689"
        assert q2_ebitda.metric_origin == MetricOriginKind.DERIVED_PROXY_NOT_COMPANY_REPORTED
        assert q2_ebitda.is_company_reported is False

        assert all(m.epistemic_class == EpistemicClass.CALCULATED_METRIC for m in cons.computed_metrics)
        assert all(
            m.epistemic_class == EpistemicClass.UNRESOLVED_UNCERTAINTY
            and m.computation_status == ComputationStatus.NOT_COMPARABLE_MISSING_PERIOD
            and m.output_value is None
            for m in cons.abstained_metrics + sa.abstained_metrics
        )

        # 4. Verify real Infosys gap classifications (EBITDA_REPORTED, FY2027-H1, FY2026-Q3)
        ebitda_gap = retrieve_financial_evidence(
            conn,
            FinancialRetrievalRequest(
                company_id="comp_infy",
                reporting_basis="CONSOLIDATED",
                reporting_periods=["FY2027-Q2", "FY2027-H1", "FY2026-Q3"],
                metric_codes=["EBITDA_REPORTED"],
            ),
        )
        assert {(g.gap_type, g.target_dimension) for g in ebitda_gap.evidence_gaps} == {
            (EvidenceGapType.EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE, "reporting_period:FY2027-H1"),
            (EvidenceGapType.NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS, "reporting_period:FY2026-Q3"),
            (EvidenceGapType.METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS, "metric_code:EBITDA_REPORTED"),
        }

        # 5. Verify CombinedEvidenceBundle keeps GROUP_NARRATIVE / BOTH documentary evidence strictly separate
        bundle = retrieve_company_evidence_bundle(
            conn,
            financial_request=FinancialRetrievalRequest(
                company_id="comp_infy", reporting_basis="STANDALONE", reporting_periods=["FY2027-Q2"]
            ),
            lexical_request=RetrievalSearchRequest(
                company_id="comp_infy",
                query="Topaz",
                reporting_basis="STANDALONE",
                include_cross_scope_context=True,
            ),
        )
        assert all(f.reporting_basis == "STANDALONE" for f in bundle.financial.reported_facts)
        assert bundle.documentary is not None and len(bundle.documentary.hits) >= 1
        assert all(
            h.disclosure_reporting_scope
            in {DisclosureReportingScope.GROUP_NARRATIVE, DisclosureReportingScope.CONSOLIDATED}
            and h.basis_match_status == BasisMatchStatus.CROSS_SCOPE_CONTEXT_ONLY
            and not h.can_substantiate_financial_figures
            for h in bundle.documentary.hits
        )
        assert any(
            h.disclosure_reporting_scope == DisclosureReportingScope.GROUP_NARRATIVE
            for h in bundle.documentary.hits
        )

        # 6. 5/5 deterministic repeatability on JSON serialization
        cons_baseline = cons.model_dump_json()
        sa_baseline = sa.model_dump_json()
        for _ in range(5):
            assert retrieve_financial_evidence(conn, cons_req).model_dump_json() == cons_baseline
            assert retrieve_financial_evidence(conn, sa_req).model_dump_json() == sa_baseline
    finally:
        conn.close()
