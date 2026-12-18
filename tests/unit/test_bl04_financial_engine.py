# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""BL-04 unit tests for deterministic Decimal formulas, abstentions, conflicts, and SQL invariants."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core.section_classification import BundledSectionRole
from app.db.connection import init_schema, open_connection
from app.db.repository import (
    insert_classified_evidence_span,
    insert_company,
    insert_financial_fact_with_unit_normalisation,
    insert_source_document,
    upsert_calculated_metric_with_inputs,
)
from app.engine.models import ComputationStatus, FinancialEngineError
from app.engine.selector import parse_decimal_text
from app.engine.service import run_financial_engine_for_company
from app.ingestion.manifest import INFOSYS_COMPANY_ID


def _seed_infy_base(conn: sqlite3.Connection) -> None:
    insert_company(
        conn,
        company_id=INFOSYS_COMPANY_ID,
        legal_name="Infosys Limited",
        isin="INE009A01021",
        nse_symbol="INFY",
        bse_scrip_code="500209",
        sector="Information Technology",
        created_at="2026-12-18T10:00:00Z",
    )
    insert_source_document(
        conn,
        document_id="doc_q4",
        company_id=INFOSYS_COMPANY_ID,
        source_organisation="NSE",
        source_url="https://example.org/q4.pdf",
        original_filename="q4.pdf",
        document_type="QUARTERLY_FINANCIAL_RESULTS",
        published_at="2026-04-23",
        retrieved_at="2026-12-18T10:00:00Z",
        financial_year="FY2026",
        reporting_period="FY2026-Q4",
        reporting_basis_scope="BOTH",
        sha256_hash="a" * 64,
        storage_rel_path="data/processed/q4.pdf",
        page_count=100,
        ingestion_status="EXTRACTED",
    )
    insert_source_document(
        conn,
        document_id="doc_ar",
        company_id=INFOSYS_COMPANY_ID,
        source_organisation="NSE",
        source_url="https://example.org/ar.pdf",
        original_filename="ar.pdf",
        document_type="ANNUAL_REPORT_SECTION",
        published_at="2026-05-30",
        retrieved_at="2026-12-18T10:00:00Z",
        financial_year="FY2026",
        reporting_period="FY2026-FY",
        reporting_basis_scope="BOTH",
        sha256_hash="b" * 64,
        storage_rel_path="data/processed/ar.pdf",
        page_count=200,
        ingestion_status="EXTRACTED",
    )
    insert_classified_evidence_span(
        conn,
        span_id="spn_q4",
        company_id=INFOSYS_COMPANY_ID,
        document_id="doc_q4",
        page_number=10,
        span_kind="TABLE_ROW",
        section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
        section_heading="Statement",
        verbatim_quote="Sample Q4 row",
        extraction_method="test",
        created_at="2026-12-18T10:00:00Z",
    )
    insert_classified_evidence_span(
        conn,
        span_id="spn_ar",
        company_id=INFOSYS_COMPANY_ID,
        document_id="doc_ar",
        page_number=20,
        span_kind="TABLE_ROW",
        section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
        section_heading="Annual Statement",
        verbatim_quote="Sample AR row",
        extraction_method="test",
        created_at="2026-12-18T10:00:00Z",
    )


def _add_fact(
    conn: sqlite3.Connection,
    *,
    fact_id: str,
    doc_id: str = "doc_q4",
    span_id: str = "spn_q4",
    metric_code: str,
    accounting_standard: str = "IND_AS",
    reporting_basis: str = "CONSOLIDATED",
    reporting_period: str,
    raw_value_text: str,
    raw_unit: str = "CRORES",
    validation_status: str = "AUTO_VALIDATED",
) -> None:
    fy = reporting_period.split("-")[0]
    ptype = "FY" if reporting_period.endswith("-FY") else "Q"
    insert_financial_fact_with_unit_normalisation(
        conn,
        fact_id=fact_id,
        company_id=INFOSYS_COMPANY_ID,
        document_id=doc_id,
        evidence_span_id=span_id,
        metric_code=metric_code,
        source_metric_label=metric_code,
        reporting_basis=reporting_basis,
        accounting_standard=accounting_standard,
        financial_year=fy,
        reporting_period=reporting_period,
        period_type=ptype,
        period_end="2026-09-30",
        raw_value_text=raw_value_text,
        raw_unit=raw_unit,
        extraction_method="test",
        validation_status=validation_status,
        created_at="2026-12-18T10:00:00Z",
    )


def test_float_inputs_and_non_infosys_company_rejected(tmp_path: Path) -> None:
    with pytest.raises(FinancialEngineError, match="float rejected"):
        parse_decimal_text(49244.0, context="unit_test")  # type: ignore[arg-type]

    conn = open_connection(tmp_path / "non_infy.sqlite3")
    init_schema(conn)
    with pytest.raises(FinancialEngineError, match="restricted to Infosys"):
        run_financial_engine_for_company(conn, company_id="comp_lt")
    conn.close()


def test_unrounded_decimal_bps_negative_margin_and_non_positive_base_guards(
    tmp_path: Path,
) -> None:
    conn = open_connection(tmp_path / "edge_cases.sqlite3")
    init_schema(conn)
    _seed_infy_base(conn)

    # Exact Q2 FY27 vs Q2 FY26 figures verifying unrounded -4.5527 bps -> -5 bps (not -4 bps)
    _add_fact(conn, fact_id="f_rev_27q2", metric_code="REVENUE", reporting_period="FY2027-Q2", raw_value_text="49,244")
    _add_fact(conn, fact_id="f_op_27q2", metric_code="OPERATING_PROFIT_REPORTED", accounting_standard="IFRS_INR", reporting_period="FY2027-Q2", raw_value_text="10,330")
    _add_fact(conn, fact_id="f_da_27q2", metric_code="DEPRECIATION_AMORTISATION", reporting_period="FY2027-Q2", raw_value_text="1,359")
    _add_fact(conn, fact_id="f_pat_27q2", metric_code="PAT", reporting_period="FY2027-Q2", raw_value_text="7,838")

    _add_fact(conn, fact_id="f_rev_26q2", metric_code="REVENUE", reporting_period="FY2026-Q2", raw_value_text="44,490")
    _add_fact(conn, fact_id="f_op_26q2", metric_code="OPERATING_PROFIT_REPORTED", accounting_standard="IFRS_INR", reporting_period="FY2026-Q2", raw_value_text="9,353")
    _add_fact(conn, fact_id="f_da_26q2", metric_code="DEPRECIATION_AMORTISATION", reporting_period="FY2026-Q2", raw_value_text="1,182")
    _add_fact(conn, fact_id="f_pat_26q2", metric_code="PAT", reporting_period="FY2026-Q2", raw_value_text="7,375")

    # Standalone period with negative operating profit and zero prior PAT -> valid negative margin, non-positive base abstention
    _add_fact(conn, fact_id="sa_rev_27q2", metric_code="REVENUE", reporting_basis="STANDALONE", reporting_period="FY2027-Q2", raw_value_text="1,000")
    _add_fact(conn, fact_id="sa_pbt_27q2", metric_code="PBT_BEFORE_EXCEPTIONAL", reporting_basis="STANDALONE", reporting_period="FY2027-Q2", raw_value_text="(200)")
    _add_fact(conn, fact_id="sa_fin_27q2", metric_code="FINANCE_COSTS", reporting_basis="STANDALONE", reporting_period="FY2027-Q2", raw_value_text="50")
    _add_fact(conn, fact_id="sa_oth_27q2", metric_code="OTHER_INCOME", reporting_basis="STANDALONE", reporting_period="FY2027-Q2", raw_value_text="100")
    _add_fact(conn, fact_id="sa_da_27q2", metric_code="DEPRECIATION_AMORTISATION", reporting_basis="STANDALONE", reporting_period="FY2027-Q2", raw_value_text="40")
    _add_fact(conn, fact_id="sa_pat_27q2", metric_code="PAT", reporting_basis="STANDALONE", reporting_period="FY2027-Q2", raw_value_text="(150)")

    _add_fact(conn, fact_id="sa_rev_26q2", metric_code="REVENUE", reporting_basis="STANDALONE", reporting_period="FY2026-Q2", raw_value_text="0")
    _add_fact(conn, fact_id="sa_pbt_26q2", metric_code="PBT_BEFORE_EXCEPTIONAL", reporting_basis="STANDALONE", reporting_period="FY2026-Q2", raw_value_text="-100")
    _add_fact(conn, fact_id="sa_fin_26q2", metric_code="FINANCE_COSTS", reporting_basis="STANDALONE", reporting_period="FY2026-Q2", raw_value_text="0")
    _add_fact(conn, fact_id="sa_oth_26q2", metric_code="OTHER_INCOME", reporting_basis="STANDALONE", reporting_period="FY2026-Q2", raw_value_text="0")
    _add_fact(conn, fact_id="sa_pat_26q2", metric_code="PAT", reporting_basis="STANDALONE", reporting_period="FY2026-Q2", raw_value_text="0")
    conn.commit()

    summary = run_financial_engine_for_company(conn)
    by_key = {
        (m.reporting_basis, m.calc_metric_code, m.reporting_period, m.comparison_period): m
        for m in summary.calculated_metrics
    }

    assert by_key[("CONSOLIDATED", "OP_MARGIN_YOY_BPS", "FY2027-Q2", "FY2026-Q2")].output_value == "-5"
    assert by_key[("STANDALONE", "OPERATING_PROFIT_DERIVED", "FY2027-Q2", None)].output_value == "-250"
    assert by_key[("STANDALONE", "EBITDA_DERIVED", "FY2027-Q2", None)].output_value == "-210"
    assert by_key[("STANDALONE", "OPERATING_MARGIN_PCT", "FY2027-Q2", None)].output_value == "-25.00"

    # Zero prior revenue / zero prior PAT must abstain with NOT_APPLICABLE_NON_POSITIVE_BASE
    rev_zero_base = by_key[("STANDALONE", "REVENUE_YOY_PCT", "FY2027-Q2", "FY2026-Q2")]
    assert rev_zero_base.computation_status == ComputationStatus.NOT_APPLICABLE_NON_POSITIVE_BASE
    assert rev_zero_base.output_value is None

    pat_zero_base = by_key[("STANDALONE", "PAT_YOY_PCT", "FY2027-Q2", "FY2026-Q2")]
    assert pat_zero_base.computation_status == ComputationStatus.NOT_APPLICABLE_NON_POSITIVE_BASE
    assert pat_zero_base.output_value is None

    bps_zero_rev = by_key[("STANDALONE", "OP_MARGIN_YOY_BPS", "FY2027-Q2", "FY2026-Q2")]
    assert bps_zero_rev.computation_status == ComputationStatus.NOT_APPLICABLE_NON_POSITIVE_BASE
    assert bps_zero_rev.output_value is None
    conn.close()


def test_duplicate_precedence_conflicting_inputs_and_unvalidated_input_abstentions(
    tmp_path: Path,
) -> None:
    conn = open_connection(tmp_path / "conflicts.sqlite3")
    init_schema(conn)
    _seed_infy_base(conn)

    # 1. Identical duplicates (AR vs Q4 Outcome) -> AR wins canonically; computes cleanly
    _add_fact(conn, fact_id="f_pat_q4", doc_id="doc_q4", span_id="spn_q4", metric_code="PAT", reporting_period="FY2026-FY", raw_value_text="29,474")
    _add_fact(conn, fact_id="f_pat_ar", doc_id="doc_ar", span_id="spn_ar", metric_code="PAT", reporting_period="FY2026-FY", raw_value_text="29,474")
    _add_fact(conn, fact_id="f_pat_25", doc_id="doc_ar", span_id="spn_ar", metric_code="PAT", reporting_period="FY2025-FY", raw_value_text="26,750")

    # 2. Conflicting REVENUE across AR vs Q4 Outcome -> must abstain with CONFLICTING_INPUTS
    _add_fact(conn, fact_id="f_rev_q4", doc_id="doc_q4", span_id="spn_q4", metric_code="REVENUE", reporting_period="FY2026-FY", raw_value_text="178,650")
    _add_fact(conn, fact_id="f_rev_ar", doc_id="doc_ar", span_id="spn_ar", metric_code="REVENUE", reporting_period="FY2026-FY", raw_value_text="178,999")
    _add_fact(conn, fact_id="f_rev_25", doc_id="doc_ar", span_id="spn_ar", metric_code="REVENUE", reporting_period="FY2025-FY", raw_value_text="162,990")

    # 3. NEEDS_HUMAN_REVIEW Operating profit -> must abstain with UNVALIDATED_INPUT
    _add_fact(conn, fact_id="f_op_26", metric_code="OPERATING_PROFIT_REPORTED", accounting_standard="IFRS_INR", reporting_period="FY2026-FY", raw_value_text="36,254", validation_status="NEEDS_HUMAN_REVIEW")
    _add_fact(conn, fact_id="f_da_26", metric_code="DEPRECIATION_AMORTISATION", reporting_period="FY2026-FY", raw_value_text="4,902")
    conn.commit()

    summary = run_financial_engine_for_company(conn)
    by_key = {
        (m.reporting_basis, m.calc_metric_code, m.reporting_period, m.comparison_period): m
        for m in summary.calculated_metrics
    }

    pat_yoy = by_key[("CONSOLIDATED", "PAT_YOY_PCT", "FY2026-FY", "FY2025-FY")]
    assert pat_yoy.computation_status == ComputationStatus.COMPUTED
    assert pat_yoy.output_value == "10.18"
    assert ("CURRENT_PAT", "f_pat_ar") in pat_yoy.inputs

    rev_yoy = by_key[("CONSOLIDATED", "REVENUE_YOY_PCT", "FY2026-FY", "FY2025-FY")]
    assert rev_yoy.computation_status == ComputationStatus.CONFLICTING_INPUTS
    assert rev_yoy.output_value is None
    linked_fids = {fid for _, fid in rev_yoy.inputs}
    assert {"f_rev_ar", "f_rev_q4", "f_rev_25"}.issubset(linked_fids)

    ebitda = by_key[("CONSOLIDATED", "EBITDA_DERIVED", "FY2026-FY", None)]
    assert ebitda.computation_status == ComputationStatus.UNVALIDATED_INPUT
    assert ebitda.output_value is None
    conn.close()


def test_sqlite_rejects_cross_company_cross_basis_inputs_and_identity_collisions_while_allowing_distinct_formulas(
    tmp_path: Path,
) -> None:
    conn = open_connection(tmp_path / "sql_guards.sqlite3")
    init_schema(conn)
    _seed_infy_base(conn)

    insert_company(
        conn,
        company_id="comp_lt",
        legal_name="Larsen & Toubro Limited",
        isin="INE018A01030",
        nse_symbol="LT",
        bse_scrip_code="500510",
        sector="Industrial Conglomerate",
        created_at="2026-12-18T10:00:00Z",
    )
    _add_fact(conn, fact_id="f_infy_cons_rev", metric_code="REVENUE", reporting_basis="CONSOLIDATED", reporting_period="FY2026-Q4", raw_value_text="46,402")
    _add_fact(conn, fact_id="f_infy_sa_rev", metric_code="REVENUE", reporting_basis="STANDALONE", reporting_period="FY2026-Q4", raw_value_text="38,641")

    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_1",
        company_id=INFOSYS_COMPANY_ID,
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_version="op_margin_ifrs_op_rep_over_rev_v1",
        metric_definition_note="Primary margin",
        reporting_period="FY2026-Q4",
        comparison_period=None,
        formula_expression="op / rev",
        computation_status="COMPUTED",
        output_value="21.00",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:00:00Z",
        inputs=[("CURRENT_REVENUE", "f_infy_cons_rev")],
    )

    # 1. Distinct formula_version for SAME metric/period/basis must succeed cleanly
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_2",
        company_id=INFOSYS_COMPANY_ID,
        reporting_basis="CONSOLIDATED",
        accounting_basis="IND_AS",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_version="op_margin_indas_proxy_over_rev_v1",
        metric_definition_note="Ind AS diagnostic proxy",
        reporting_period="FY2026-Q4",
        comparison_period=None,
        formula_expression="proxy / rev",
        computation_status="COMPUTED",
        output_value="21.00",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:00:00Z",
        inputs=[("CURRENT_REVENUE", "f_infy_cons_rev")],
    )

    # 2. Direct SQL identity collision (same identity key, different calc_id) must fail
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO calculated_metrics (
                calc_id, company_id, reporting_basis, accounting_basis,
                calc_metric_code, formula_lineage_id, formula_version,
                metric_definition_note, reporting_period, comparison_period,
                comparison_period_key, formula_expression, computation_status,
                output_value, output_unit, computed_at
            ) VALUES (
                'calc_dup', 'comp_infy', 'CONSOLIDATED', 'CROSS_STANDARD',
                'OPERATING_MARGIN_PCT', 'op_margin_ifrs_op_rep_over_rev', 'op_margin_ifrs_op_rep_over_rev_v1',
                'dup', 'FY2026-Q4', NULL, '', 'x', 'COMPUTED', '21.00', 'PERCENT', '2026-12-18T10:00:00Z'
            )
            """
        )

    # 3. Direct SQL: linking STANDALONE fact to CONSOLIDATED metric must fail composite FK
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO calculated_metric_inputs VALUES (
                'calc_1', 'ILLEGAL_SA_INPUT', 'f_infy_sa_rev', 'comp_infy', 'CONSOLIDATED'
            )
            """
        )

    # 4. Direct SQL: cross-company linkage must fail composite FK
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO calculated_metric_inputs VALUES (
                'calc_1', 'ILLEGAL_LT_INPUT', 'f_infy_cons_rev', 'comp_lt', 'CONSOLIDATED'
            )
            """
        )
    conn.close()


def test_omitting_accounting_standard_is_rejected_by_both_repository_and_sqlite(
    tmp_path: Path,
) -> None:
    conn = open_connection(tmp_path / "strict_std.sqlite3")
    init_schema(conn)
    _seed_infy_base(conn)

    # 1. Repository function must require accounting_standard explicitly (TypeError if omitted)
    with pytest.raises(TypeError, match="accounting_standard"):
        insert_financial_fact_with_unit_normalisation(  # type: ignore[call-arg]
            conn,
            fact_id="fact_missing_kwarg",
            company_id=INFOSYS_COMPANY_ID,
            document_id="doc_q4",
            evidence_span_id="spn_q4",
            metric_code="REVENUE",
            source_metric_label="Revenue from operations",
            reporting_basis="CONSOLIDATED",
            financial_year="FY2026",
            reporting_period="FY2026-Q4",
            period_type="Q",
            period_end="2026-03-31",
            raw_value_text="46,402",
            raw_unit="CRORES",
            extraction_method="test",
            validation_status="AUTO_VALIDATED",
            created_at="2026-12-18T12:00:00Z",
        )

    # 2. Direct SQL omitting accounting_standard must fail NOT NULL (zero silent DEFAULT 'IND_AS')
    with pytest.raises(sqlite3.IntegrityError, match="accounting_standard"):
        conn.execute(
            """
            INSERT INTO financial_facts (
                fact_id, company_id, document_id, evidence_span_id,
                metric_code, source_metric_label, reporting_basis,
                financial_year, reporting_period, period_type, period_end,
                raw_value_text, currency, raw_unit, scale_multiplier,
                canonical_value_inr, display_value_crores,
                extraction_method, validation_status, created_at
            ) VALUES (
                'fact_sql_no_std', 'comp_infy', 'doc_q4', 'spn_q4',
                'REVENUE', 'Revenue from operations', 'CONSOLIDATED',
                'FY2026', 'FY2026-Q4', 'Q', '2026-03-31',
                '46,402', 'INR', 'CRORES', '10000000', '464020000000', '46402',
                'raw-sql', 'AUTO_VALIDATED', '2026-12-18T12:00:00Z'
            )
            """
        )

    # 3. Direct SQL with unapproved accounting_standard must fail CHECK
    with pytest.raises(sqlite3.IntegrityError):
        insert_financial_fact_with_unit_normalisation(
            conn,
            fact_id="fact_bad_std",
            company_id=INFOSYS_COMPANY_ID,
            document_id="doc_q4",
            evidence_span_id="spn_q4",
            metric_code="REVENUE",
            source_metric_label="Revenue from operations",
            accounting_standard="US_GAAP",
            reporting_basis="CONSOLIDATED",
            financial_year="FY2026",
            reporting_period="FY2026-Q4",
            period_type="Q",
            period_end="2026-03-31",
            raw_value_text="46,402",
            raw_unit="CRORES",
            extraction_method="test",
            validation_status="AUTO_VALIDATED",
            created_at="2026-12-18T12:00:00Z",
        )

    assert conn.execute("SELECT COUNT(*) FROM financial_facts").fetchone()[0] == 0
    conn.close()
