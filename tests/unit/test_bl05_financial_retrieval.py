# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""BL-05.3 unit, negative, and adversarial tests for structured financial retrieval."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.section_classification import BundledSectionRole, DocumentType, SpanKind
from app.core.units import RawMonetaryUnit
from app.db.connection import init_schema, open_connection
from app.db.repository import (
    insert_classified_evidence_span,
    insert_company,
    insert_financial_fact_with_unit_normalisation,
    insert_source_document,
    upsert_calculated_metric_with_inputs,
)
from app.engine.models import ComputationStatus, FinancialEngineError
from app.retrieval import (
    BL04_FORMULA_ORIGIN_REGISTRY,
    EVIDENTIARY_BOUNDARY_NOTICE,
    EpistemicClass,
    EvidenceGapType,
    FactAbstentionKind,
    FactAttributionKind,
    FinancialFactCandidate,
    FinancialRetrievalRequest,
    MetricOriginKind,
    RetrievalSearchRequest,
    StructuredFinancialFact,
    classify_calculated_metric_origin,
    retrieve_company_evidence_bundle,
    retrieve_financial_evidence,
)

_ALL_TABLES_ORDER = (
    ("companies", "company_id"),
    ("source_documents", "document_id"),
    ("evidence_spans", "span_id"),
    ("financial_facts", "fact_id"),
    ("calculated_metrics", "calc_id"),
    ("calculated_metric_inputs", "calc_id, input_role"),
)


def _snapshot_all_tables(conn: sqlite3.Connection) -> dict[str, list[tuple]]:
    return {
        tbl: [
            tuple(r)
            for r in conn.execute(f"SELECT * FROM {tbl} ORDER BY {order_col} ASC").fetchall()
        ]
        for tbl, order_col in _ALL_TABLES_ORDER
    }


def _seed_financial_retrieval_db(db_file: Path) -> sqlite3.Connection:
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
    insert_company(
        conn,
        company_id="comp_peer",
        legal_name="Peer Technologies Limited",
        isin="INE999A01099",
        nse_symbol="PEER",
        bse_scrip_code="500999",
        sector="IT",
        created_at="2026-12-18T10:00:00Z",
    )

    docs = [
        ("INFY-Q2-FY27-OUTCOME", "comp_infy", DocumentType.QUARTERLY_FINANCIAL_RESULTS, "2026-10-15", "FY2027", "FY2027-Q2", "BOTH", "1" * 64, "EXTRACTED"),
        ("INFY-Q4-FY26-OUTCOME", "comp_infy", DocumentType.QUARTERLY_FINANCIAL_RESULTS, "2026-04-16", "FY2026", "FY2026-FY", "BOTH", "2" * 64, "EXTRACTED"),
        ("INFY-FY26-AR", "comp_infy", DocumentType.ANNUAL_REPORT_SECTION, "2026-06-01", "FY2026", "FY2026-FY", "BOTH", "3" * 64, "EXTRACTED"),
        ("INFY-Q3-FY27-QUAR", "comp_infy", DocumentType.QUARTERLY_FINANCIAL_RESULTS, "2026-11-10", "FY2027", "FY2027-Q3", "BOTH", "4" * 64, "FLAGGED_SCANNED"),
        ("INFY-Q4-FY27-EXT-NODATA", "comp_infy", DocumentType.QUARTERLY_FINANCIAL_RESULTS, "2026-11-20", "FY2027", "FY2027-Q4", "BOTH", "5" * 64, "EXTRACTED"),
        ("PEER-Q2-FY27-OUTCOME", "comp_peer", DocumentType.QUARTERLY_FINANCIAL_RESULTS, "2026-10-20", "FY2027", "FY2027-Q2", "CONSOLIDATED", "6" * 64, "EXTRACTED"),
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
        ("spn_infy_q2_stat", "comp_infy", "INFY-Q2-FY27-OUTCOME", 162, SpanKind.TABLE_ROW, BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT, "Condensed Consolidated Statement of Profit and Loss (Ind AS)", "Revenue from operations 49,244"),
        ("spn_infy_q2_ifrs_stat", "comp_infy", "INFY-Q2-FY27-OUTCOME", 85, SpanKind.TABLE_ROW, BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT, "Consolidated Statement of Comprehensive Income (IFRS – INR)", "Operating profit 10,330"),
        ("spn_infy_q2_sa_stat", "comp_infy", "INFY-Q2-FY27-OUTCOME", 170, SpanKind.TABLE_ROW, BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT, "Condensed Standalone Statement of Profit and Loss (Ind AS)", "Standalone statement rows"),
        ("spn_infy_fy26_q4_stat", "comp_infy", "INFY-Q4-FY26-OUTCOME", 140, SpanKind.TABLE_ROW, BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT, "Consolidated Statement of Profit and Loss (Ind AS)", "FY26 Revenue 178,940"),
        ("spn_infy_fy26_ar_stat", "comp_infy", "INFY-FY26-AR", 220, SpanKind.TABLE_ROW, BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT, "Consolidated Statement of Profit and Loss (Ind AS)", "FY26 Revenue 178,940"),
        ("spn_infy_ar_mda", "comp_infy", "INFY-FY26-AR", 85, SpanKind.COMMENTARY_BLOCK, BundledSectionRole.ANNUAL_REPORT_MDA, "Management's Discussion and Analysis", "Topaz AI and digital commentary for FY26 group narrative."),
        ("spn_infy_q2_pr", "comp_infy", "INFY-Q2-FY27-OUTCOME", 25, SpanKind.COMMENTARY_BLOCK, BundledSectionRole.BUNDLED_PRESS_RELEASE, "IFRS – INR Press Release (Page 2 Of 8)", "Operating margin was stable at 21.0%."),
        ("spn_infy_q2_fs", "comp_infy", "INFY-Q2-FY27-OUTCOME", 6, SpanKind.TABLE_ROW, BundledSectionRole.BUNDLED_FACT_SHEET, "Fact Sheet — Consolidated Financial Data", "Fact sheet non-statutory revenue 49,244"),
        ("spn_infy_q2_unclass", "comp_infy", "INFY-Q2-FY27-OUTCOME", 5, SpanKind.COMMENTARY_BLOCK, BundledSectionRole.UNCLASSIFIED, "Unclassified header", "Unclassified number 123"),
        ("spn_peer_stat", "comp_peer", "PEER-Q2-FY27-OUTCOME", 10, SpanKind.TABLE_ROW, BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT, "Consolidated Statement of Profit and Loss (Ind AS)", "Peer Revenue 65,000"),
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
        # Valid CONSOLIDATED Q2 FY27 (CROSS_STANDARD ingredients)
        ("fct_q2_cons_rev", "comp_infy", "INFY-Q2-FY27-OUTCOME", "spn_infy_q2_stat", "REVENUE", "Revenue from operations", "IND_AS", "CONSOLIDATED", "FY2027", "FY2027-Q2", "Q", "2026-09-30", "49,244", RawMonetaryUnit.CRORES, "AUTO_VALIDATED"),
        ("fct_q2_cons_da", "comp_infy", "INFY-Q2-FY27-OUTCOME", "spn_infy_q2_stat", "DEPRECIATION_AMORTISATION", "Depreciation and amortisation", "IND_AS", "CONSOLIDATED", "FY2027", "FY2027-Q2", "Q", "2026-09-30", "1,359", RawMonetaryUnit.CRORES, "AUTO_VALIDATED"),
        ("fct_q2_cons_pat", "comp_infy", "INFY-Q2-FY27-OUTCOME", "spn_infy_q2_stat", "PAT", "Profit for the period", "IND_AS", "CONSOLIDATED", "FY2027", "FY2027-Q2", "Q", "2026-09-30", "7,401", RawMonetaryUnit.CRORES, "AUTO_VALIDATED"),
        ("fct_q2_cons_op_ifrs", "comp_infy", "INFY-Q2-FY27-OUTCOME", "spn_infy_q2_ifrs_stat", "OPERATING_PROFIT_REPORTED", "Operating profit", "IFRS_INR", "CONSOLIDATED", "FY2027", "FY2027-Q2", "Q", "2026-09-30", "10,330", RawMonetaryUnit.CRORES, "AUTO_VALIDATED"),
        # Identical confirming pair for FY2026-FY REVENUE (AR canonical + Q4 confirming)
        ("fct_fy26_cons_rev_q4", "comp_infy", "INFY-Q4-FY26-OUTCOME", "spn_infy_fy26_q4_stat", "REVENUE", "Revenue from operations", "IND_AS", "CONSOLIDATED", "FY2026", "FY2026-FY", "FY", "2026-03-31", "178,940", RawMonetaryUnit.CRORES, "AUTO_VALIDATED"),
        ("fct_fy26_cons_rev_ar", "comp_infy", "INFY-FY26-AR", "spn_infy_fy26_ar_stat", "REVENUE", "Revenue from operations", "IND_AS", "CONSOLIDATED", "FY2026", "FY2026-FY", "FY", "2026-03-31", "178,940", RawMonetaryUnit.CRORES, "AUTO_VALIDATED"),
        # Valid STANDALONE Q2 FY27 Ind AS statutory components (no OPERATING_PROFIT_REPORTED line)
        ("fct_q2_sa_rev", "comp_infy", "INFY-Q2-FY27-OUTCOME", "spn_infy_q2_sa_stat", "REVENUE", "Revenue from operations", "IND_AS", "STANDALONE", "FY2027", "FY2027-Q2", "Q", "2026-09-30", "41,500", RawMonetaryUnit.CRORES, "AUTO_VALIDATED"),
        ("fct_q2_sa_pbt", "comp_infy", "INFY-Q2-FY27-OUTCOME", "spn_infy_q2_sa_stat", "PBT_BEFORE_EXCEPTIONAL", "Profit before exceptional items and tax", "IND_AS", "STANDALONE", "FY2027", "FY2027-Q2", "Q", "2026-09-30", "9,900", RawMonetaryUnit.CRORES, "AUTO_VALIDATED"),
        ("fct_q2_sa_fc", "comp_infy", "INFY-Q2-FY27-OUTCOME", "spn_infy_q2_sa_stat", "FINANCE_COSTS", "Finance costs", "IND_AS", "STANDALONE", "FY2027", "FY2027-Q2", "Q", "2026-09-30", "60", RawMonetaryUnit.CRORES, "AUTO_VALIDATED"),
        ("fct_q2_sa_oi", "comp_infy", "INFY-Q2-FY27-OUTCOME", "spn_infy_q2_sa_stat", "OTHER_INCOME", "Other income, net", "IND_AS", "STANDALONE", "FY2027", "FY2027-Q2", "Q", "2026-09-30", "920", RawMonetaryUnit.CRORES, "AUTO_VALIDATED"),
        ("fct_q2_sa_da", "comp_infy", "INFY-Q2-FY27-OUTCOME", "spn_infy_q2_sa_stat", "DEPRECIATION_AMORTISATION", "Depreciation and amortisation", "IND_AS", "STANDALONE", "FY2027", "FY2027-Q2", "Q", "2026-09-30", "1,020", RawMonetaryUnit.CRORES, "AUTO_VALIDATED"),
        # Peer fact (must never leak into comp_infy results)
        ("fct_peer_rev", "comp_peer", "PEER-Q2-FY27-OUTCOME", "spn_peer_stat", "REVENUE", "Revenue from operations", "IND_AS", "CONSOLIDATED", "FY2027", "FY2027-Q2", "Q", "2026-09-30", "65,000", RawMonetaryUnit.CRORES, "AUTO_VALIDATED"),
    ]
    for (
        fid, cid, did, sid, mcode, label, std, basis, fy, per, ptype, pend, raw_val, unit, vstat
    ) in facts:
        insert_financial_fact_with_unit_normalisation(
            conn,
            fact_id=fid,
            company_id=cid,
            document_id=did,
            evidence_span_id=sid,
            metric_code=mcode,
            source_metric_label=label,
            accounting_standard=std,
            reporting_basis=basis,
            financial_year=fy,
            reporting_period=per,
            period_type=ptype,
            period_end=pend,
            raw_value_text=raw_val,
            raw_unit=unit,
            currency="INR",
            extraction_method="test",
            validation_status=vstat,
            created_at="2026-12-18T10:02:00Z",
        )

    # Computed metrics + CROSS_STANDARD provenance + proxy metrics + STANDALONE metric
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_q2_cons_margin",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_version="op_margin_ifrs_op_rep_over_rev_v1",
        metric_definition_note="IFRS_INR operating profit / IND_AS revenue * 100.",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 / 49244 * 100",
        computation_status="COMPUTED",
        output_value="20.98",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:03:00Z",
        inputs=[
            ("CURRENT_OPERATING_PROFIT_REPORTED", "fct_q2_cons_op_ifrs"),
            ("CURRENT_REVENUE", "fct_q2_cons_rev"),
        ],
    )
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_q2_cons_ebitda",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="EBITDA_DERIVED",
        formula_version="ebitda_from_ifrs_op_rep_plus_indas_da_v1",
        metric_definition_note="Internally derived EBITDA proxy.",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 + 1359",
        computation_status="COMPUTED",
        output_value="11689",
        output_unit="INR_CRORES",
        computed_at="2026-12-18T10:03:00Z",
        inputs=[
            ("CURRENT_OPERATING_PROFIT_REPORTED", "fct_q2_cons_op_ifrs"),
            ("CURRENT_DEPRECIATION_AMORTISATION", "fct_q2_cons_da"),
        ],
    )
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_q2_sa_op_proxy",
        company_id="comp_infy",
        reporting_basis="STANDALONE",
        accounting_basis="IND_AS",
        calc_metric_code="OPERATING_PROFIT_DERIVED",
        formula_version="op_profit_indas_pbt_ex_proxy_v1",
        metric_definition_note="Standalone Ind AS pre-exceptional operating profit proxy.",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="9900 + 60 - 920",
        computation_status="COMPUTED",
        output_value="9040",
        output_unit="INR_CRORES",
        computed_at="2026-12-18T10:03:00Z",
        inputs=[
            ("CURRENT_PBT_BEFORE_EXCEPTIONAL", "fct_q2_sa_pbt"),
            ("CURRENT_FINANCE_COSTS", "fct_q2_sa_fc"),
            ("CURRENT_OTHER_INCOME", "fct_q2_sa_oi"),
        ],
    )
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_q2_sa_margin_proxy",
        company_id="comp_infy",
        reporting_basis="STANDALONE",
        accounting_basis="IND_AS",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_version="op_margin_indas_proxy_over_rev_v1",
        metric_definition_note="Standalone Ind AS operating-margin proxy.",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="9040 / 41500 * 100",
        computation_status="COMPUTED",
        output_value="21.78",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:03:00Z",
        inputs=[
            ("CURRENT_PBT_BEFORE_EXCEPTIONAL", "fct_q2_sa_pbt"),
            ("CURRENT_REVENUE", "fct_q2_sa_rev"),
        ],
    )
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_peer_rev_yoy",
        company_id="comp_peer",
        reporting_basis="CONSOLIDATED",
        accounting_basis="IND_AS",
        calc_metric_code="REVENUE_YOY_PCT",
        formula_version="growth_pct_direct_fact_v1",
        metric_definition_note="Peer YoY revenue growth.",
        reporting_period="FY2027-Q2",
        comparison_period="FY2026-Q2",
        formula_expression="missing",
        computation_status="NOT_COMPARABLE_MISSING_PERIOD",
        output_value=None,
        output_unit="PERCENT",
        computed_at="2026-12-18T10:03:00Z",
        inputs=[("CURRENT_REVENUE", "fct_peer_rev")],
    )
    conn.commit()
    return conn


def test_request_validation_basis_isolation_and_confirming_duplicates(tmp_path: Path) -> None:
    db_file = tmp_path / "fin_basic.sqlite3"
    conn = _seed_financial_retrieval_db(db_file)
    pre_snapshot = _snapshot_all_tables(conn)

    # 1. FD-2: missing or invalid reporting_basis / malformed period rejected cleanly
    with pytest.raises(ValidationError):
        FinancialRetrievalRequest(company_id="comp_infy")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        FinancialRetrievalRequest(company_id="comp_infy", reporting_basis="BOTH")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        FinancialRetrievalRequest(
            company_id="comp_infy", reporting_basis="CONSOLIDATED", reporting_periods=["2027-BAD"]
        )

    # 2. Enforce query_only read safety
    conn.execute("PRAGMA query_only = ON;")

    cons = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(company_id="comp_infy", reporting_basis="CONSOLIDATED"),
    )
    assert cons.reporting_basis == "CONSOLIDATED"
    assert all(f.reporting_basis == "CONSOLIDATED" and f.company_id == "comp_infy" for f in cons.reported_facts)
    assert all(
        m.reporting_basis == "CONSOLIDATED"
        and all(inp.reporting_basis == "CONSOLIDATED" for inp in m.inputs)
        for m in cons.computed_metrics + cons.abstained_metrics
    )

    # Multi-filing confirming fact (FD-3): AR wins canonically; Q4 preserved in confirming_fact_refs
    fy26_rev = next(f for f in cons.reported_facts if f.reporting_period == "FY2026-FY" and f.metric_code == "REVENUE")
    assert isinstance(fy26_rev, StructuredFinancialFact)
    assert fy26_rev.epistemic_class == EpistemicClass.VERIFIED_FACT
    assert fy26_rev.fact_attribution_kind == FactAttributionKind.STATUTORY_FINANCIAL_FACT
    assert fy26_rev.is_derived is False
    assert fy26_rev.document_id == "INFY-FY26-AR"
    assert [r.document_id for r in fy26_rev.confirming_fact_refs] == ["INFY-Q4-FY26-OUTCOME"]
    assert all(isinstance(f.display_value_crores, str) and isinstance(f.canonical_value_inr, str) for f in cons.reported_facts)

    # STANDALONE never leaks CONSOLIDATED IFRS_INR facts or Consolidated metrics
    sa = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(company_id="comp_infy", reporting_basis="STANDALONE"),
    )
    assert all(f.reporting_basis == "STANDALONE" and f.accounting_standard == "IND_AS" for f in sa.reported_facts)
    assert any(m.calc_metric_code == "OPERATING_PROFIT_DERIVED" and m.metric_origin == MetricOriginKind.DERIVED_PROXY_NOT_COMPANY_REPORTED for m in sa.computed_metrics)
    assert any("Standalone Ind AS proxy disclaimer" in n for n in sa.definition_and_scope_notices)

    # CROSS_STANDARD preserves individual IFRS_INR + IND_AS provenance on inputs
    margin = next(m for m in cons.computed_metrics if m.calc_metric_code == "OPERATING_MARGIN_PCT")
    assert margin.epistemic_class == EpistemicClass.CALCULATED_METRIC
    assert margin.is_derived is True and margin.is_company_reported is False
    assert margin.metric_origin == MetricOriginKind.DERIVED_FROM_REPORTED_COMPONENTS
    assert margin.cross_standard_input_standards == ["IFRS_INR", "IND_AS"]
    assert {inp.accounting_standard for inp in margin.inputs} == {"IFRS_INR", "IND_AS"}

    ebitda = next(m for m in cons.computed_metrics if m.calc_metric_code == "EBITDA_DERIVED")
    assert ebitda.metric_origin == MetricOriginKind.DERIVED_PROXY_NOT_COMPANY_REPORTED
    assert any("Derived EBITDA disclaimer" in n for n in cons.definition_and_scope_notices)

    # Pre/post full 6-table immutability check
    conn.execute("PRAGMA query_only = OFF;")
    assert _snapshot_all_tables(conn) == pre_snapshot
    conn.close()


def test_statutory_provenance_invariants_and_abstention_candidates(tmp_path: Path) -> None:
    db_file = tmp_path / "fin_prov_abstain.sqlite3"
    conn = _seed_financial_retrieval_db(db_file)

    # 1. Add conflicting FY2027-Q2 REVENUE value and NEEDS_HUMAN_REVIEW PAT value (CONSOLIDATED)
    insert_financial_fact_with_unit_normalisation(
        conn,
        fact_id="fct_q2_cons_rev_conflict",
        company_id="comp_infy",
        document_id="INFY-Q4-FY26-OUTCOME",
        evidence_span_id="spn_infy_fy26_q4_stat",
        metric_code="REVENUE",
        source_metric_label="Revenue from operations",
        accounting_standard="IND_AS",
        reporting_basis="CONSOLIDATED",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        period_type="Q",
        period_end="2026-09-30",
        raw_value_text="49,999",
        raw_unit=RawMonetaryUnit.CRORES,
        currency="INR",
        extraction_method="test",
        validation_status="AUTO_VALIDATED",
        created_at="2026-12-18T10:02:00Z",
    )
    insert_financial_fact_with_unit_normalisation(
        conn,
        fact_id="fct_q2_cons_pat_unrev",
        company_id="comp_infy",
        document_id="INFY-Q4-FY26-OUTCOME",
        evidence_span_id="spn_infy_fy26_q4_stat",
        metric_code="PAT",
        source_metric_label="Profit for the period",
        accounting_standard="IND_AS",
        reporting_basis="CONSOLIDATED",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        period_type="Q",
        period_end="2026-09-30",
        raw_value_text="7,401",
        raw_unit=RawMonetaryUnit.CRORES,
        currency="INR",
        extraction_method="test",
        validation_status="NEEDS_HUMAN_REVIEW",
        created_at="2026-12-18T10:02:00Z",
    )

    # 2. Seed facts violating non-statutory section_role (valid FKs: BUNDLED_PRESS_RELEASE, BUNDLED_FACT_SHEET, ANNUAL_REPORT_MDA, UNCLASSIFIED)
    for idx, (sid, mcode) in enumerate(
        [
            ("spn_infy_q2_pr", "OTHER_INCOME"),
            ("spn_infy_q2_fs", "FINANCE_COSTS"),
            ("spn_infy_ar_mda", "PBT_BEFORE_EXCEPTIONAL"),
            ("spn_infy_q2_unclass", "REVENUE"),  # Non-statutory duplicate in FY2026-FY REVENUE slot!
        ],
        start=1,
    ):
        insert_financial_fact_with_unit_normalisation(
            conn,
            fact_id=f"fct_non_stat_{idx}",
            company_id="comp_infy",
            document_id="INFY-Q2-FY27-OUTCOME" if sid != "spn_infy_ar_mda" else "INFY-FY26-AR",
            evidence_span_id=sid,
            metric_code=mcode,
            source_metric_label=mcode,
            accounting_standard="IND_AS",
            reporting_basis="CONSOLIDATED",
            financial_year="FY2026" if mcode == "REVENUE" else "FY2027",
            reporting_period="FY2026-FY" if mcode == "REVENUE" else "FY2027-Q2",
            period_type="FY" if mcode == "REVENUE" else "Q",
            period_end="2026-03-31" if mcode == "REVENUE" else "2026-09-30",
            raw_value_text="178,940" if mcode == "REVENUE" else "100",
            raw_unit=RawMonetaryUnit.CRORES,
            currency="INR",
            extraction_method="test",
            validation_status="AUTO_VALIDATED",
            created_at="2026-12-18T10:02:00Z",
        )
    conn.commit()

    # 3. With FKs OFF on an isolated test DB, inject missing-span & cross-company-span adversarial rows
    conn.execute("PRAGMA foreign_keys = OFF;")
    conn.execute(
        """
        INSERT INTO financial_facts (
            fact_id, company_id, document_id, evidence_span_id,
            metric_code, source_metric_label, accounting_standard, reporting_basis,
            financial_year, reporting_period, period_type, period_end,
            raw_value_text, currency, raw_unit, scale_multiplier,
            canonical_value_inr, display_value_crores,
            extraction_method, validation_status, validation_notes, created_at
        ) VALUES (
            'fct_missing_span', 'comp_infy', 'INFY-Q2-FY27-OUTCOME', 'spn_does_not_exist',
            'OTHER_INCOME', 'Other income', 'IND_AS', 'CONSOLIDATED',
            'FY2027', 'FY2027-Q1', 'Q', '2026-06-30',
            '500', 'INR', 'CRORES', '10000000', '5000000000', '500',
            'test', 'AUTO_VALIDATED', NULL, '2026-12-18T10:02:00Z'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO financial_facts (
            fact_id, company_id, document_id, evidence_span_id,
            metric_code, source_metric_label, accounting_standard, reporting_basis,
            financial_year, reporting_period, period_type, period_end,
            raw_value_text, currency, raw_unit, scale_multiplier,
            canonical_value_inr, display_value_crores,
            extraction_method, validation_status, validation_notes, created_at
        ) VALUES (
            'fct_cross_doc_span', 'comp_infy', 'INFY-Q2-FY27-OUTCOME', 'spn_peer_stat',
            'FINANCE_COSTS', 'Finance costs', 'IND_AS', 'CONSOLIDATED',
            'FY2027', 'FY2027-Q1', 'Q', '2026-06-30',
            '50', 'INR', 'CRORES', '10000000', '500000000', '50',
            'test', 'AUTO_VALIDATED', NULL, '2026-12-18T10:02:00Z'
        )
        """
    )
    conn.commit()
    conn.execute("PRAGMA query_only = ON;")

    resp = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(company_id="comp_infy", reporting_basis="CONSOLIDATED"),
    )

    # Conflicting REVENUE and NEEDS_HUMAN_REVIEW PAT must NOT appear in reported_facts!
    reported_keys = {(f.metric_code, f.reporting_period) for f in resp.reported_facts}
    assert ("REVENUE", "FY2027-Q2") not in reported_keys
    assert ("PAT", "FY2027-Q2") not in reported_keys
    assert ("OTHER_INCOME", "FY2027-Q2") not in reported_keys
    assert ("FINANCE_COSTS", "FY2027-Q2") not in reported_keys
    assert ("PBT_BEFORE_EXCEPTIONAL", "FY2027-Q2") not in reported_keys
    assert ("OTHER_INCOME", "FY2027-Q1") not in reported_keys
    assert ("FINANCE_COSTS", "FY2027-Q1") not in reported_keys

    # Non-statutory duplicate 'fct_non_stat_4' rejected from FY2026-FY REVENUE confirming_fact_refs!
    fy26_rev = next(f for f in resp.reported_facts if f.reporting_period == "FY2026-FY" and f.metric_code == "REVENUE")
    assert [r.fact_id for r in fy26_rev.confirming_fact_refs] == ["fct_fy26_cons_rev_q4"]

    # Abstained slots must carry FinancialFactCandidate instances with epistemic_class = UNRESOLVED_UNCERTAINTY
    by_kind = {a.abstention_kind: [] for a in resp.fact_abstentions}
    for a in resp.fact_abstentions:
        by_kind[a.abstention_kind].append(a)
        assert a.epistemic_class == EpistemicClass.UNRESOLVED_UNCERTAINTY
        assert all(
            isinstance(c, FinancialFactCandidate)
            and c.epistemic_class == EpistemicClass.UNRESOLVED_UNCERTAINTY
            for c in a.candidates
        )

    assert len(by_kind[FactAbstentionKind.CONFLICTING_INPUTS]) == 1
    assert {c.fact_id for c in by_kind[FactAbstentionKind.CONFLICTING_INPUTS][0].candidates} == {
        "fct_q2_cons_rev",
        "fct_q2_cons_rev_conflict",
    }
    assert len(by_kind[FactAbstentionKind.UNVALIDATED_INPUT]) == 1
    invalid_prov_fact_ids = {
        c.fact_id
        for a in by_kind[FactAbstentionKind.INVALID_PROVENANCE]
        for c in a.candidates
    }
    assert invalid_prov_fact_ids == {
        "fct_non_stat_1",
        "fct_non_stat_2",
        "fct_non_stat_3",
        "fct_non_stat_4",
        "fct_missing_span",
        "fct_cross_doc_span",
    }
    assert resp.retrieval_audit.invalid_provenance_fact_rows == 6

    # Malformed non-Decimal value raises FinancialEngineError instead of silently coercing
    conn.execute("PRAGMA query_only = OFF;")
    conn.execute("UPDATE financial_facts SET display_value_crores = 'not-a-number' WHERE fact_id = 'fct_q2_sa_rev'")
    conn.commit()
    with pytest.raises(FinancialEngineError):
        retrieve_financial_evidence(
            conn,
            FinancialRetrievalRequest(company_id="comp_infy", reporting_basis="STANDALONE"),
        )
    conn.close()


def test_formula_registry_unknown_formulas_and_non_computed_statuses(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "fin_formulas_statuses.sqlite3"
    conn = _seed_financial_retrieval_db(db_file)

    # 1. Verify all 17 exact registered BL-04 pairs explicitly
    assert len(BL04_FORMULA_ORIGIN_REGISTRY) == 17
    expected_derived_from_reported = {
        ("REVENUE_YOY_PCT", "growth_pct_direct_fact_v1"),
        ("REVENUE_QOQ_PCT", "growth_pct_direct_fact_v1"),
        ("PAT_YOY_PCT", "growth_pct_direct_fact_v1"),
        ("PAT_QOQ_PCT", "growth_pct_direct_fact_v1"),
        ("OP_PROFIT_YOY_PCT", "op_growth_pct_ifrs_rep_v1"),
        ("OP_PROFIT_QOQ_PCT", "op_growth_pct_ifrs_rep_v1"),
        ("OPERATING_MARGIN_PCT", "op_margin_ifrs_op_rep_over_rev_v1"),
        ("OP_MARGIN_YOY_BPS", "op_margin_bps_ifrs_rep_v1"),
        ("OP_MARGIN_QOQ_BPS", "op_margin_bps_ifrs_rep_v1"),
    }
    expected_proxies = {
        ("EBITDA_DERIVED", "ebitda_from_ifrs_op_rep_plus_indas_da_v1"),
        ("EBITDA_DERIVED", "ebitda_from_indas_op_proxy_plus_da_v1"),
        ("OPERATING_PROFIT_DERIVED", "op_profit_indas_pbt_ex_proxy_v1"),
        ("OPERATING_MARGIN_PCT", "op_margin_indas_proxy_over_rev_v1"),
        ("OP_MARGIN_YOY_BPS", "op_margin_bps_indas_proxy_v1"),
        ("OP_MARGIN_QOQ_BPS", "op_margin_bps_indas_proxy_v1"),
        ("OP_PROFIT_YOY_PCT", "op_growth_pct_indas_proxy_v1"),
        ("OP_PROFIT_QOQ_PCT", "op_growth_pct_indas_proxy_v1"),
    }
    for pair in expected_derived_from_reported:
        assert classify_calculated_metric_origin(*pair) == MetricOriginKind.DERIVED_FROM_REPORTED_COMPONENTS
    for pair in expected_proxies:
        assert classify_calculated_metric_origin(*pair) == MetricOriginKind.DERIVED_PROXY_NOT_COMPANY_REPORTED

    # Substring/pattern lookalike must NOT inherit established proxy or derived classification
    assert classify_calculated_metric_origin("EBITDA_DERIVED", "custom_ebitda_proxy_v99") == MetricOriginKind.UNCLASSIFIED_DERIVED_FORMULA
    assert classify_calculated_metric_origin("OPERATING_MARGIN_PCT", "future_margin_v2") == MetricOriginKind.UNCLASSIFIED_DERIVED_FORMULA

    # 2. Seed all 5 non-COMPUTED statuses + 1 unknown formula marked COMPUTED in DB
    for idx, (status, code, comp_period) in enumerate(
        [
            (ComputationStatus.NOT_COMPARABLE_MISSING_PERIOD, "REVENUE_YOY_PCT", "FY2026-Q2"),
            (ComputationStatus.NOT_APPLICABLE_NON_POSITIVE_BASE, "PAT_YOY_PCT", "FY2026-Q2"),
            (ComputationStatus.DEFINITION_MISMATCH, "OP_MARGIN_YOY_BPS", "FY2026-Q2"),
            (ComputationStatus.CONFLICTING_INPUTS, "REVENUE_QOQ_PCT", "FY2027-Q1"),
            (ComputationStatus.UNVALIDATED_INPUT, "PAT_QOQ_PCT", "FY2027-Q1"),
        ],
        start=1,
    ):
        upsert_calculated_metric_with_inputs(
            conn,
            calc_id=f"calc_abstain_{idx}",
            company_id="comp_infy",
            reporting_basis="CONSOLIDATED",
            accounting_basis="IND_AS",
            calc_metric_code=code,
            formula_version="growth_pct_direct_fact_v1" if code != "OP_MARGIN_YOY_BPS" else "op_margin_bps_ifrs_rep_v1",
            metric_definition_note=f"Abstained status {status.value}",
            reporting_period="FY2027-Q2",
            comparison_period=comp_period,
            formula_expression="abstained",
            computation_status=status.value,
            output_value=None,
            output_unit="BPS" if code == "OP_MARGIN_YOY_BPS" else "PERCENT",
            computed_at="2026-12-18T10:03:00Z",
            inputs=[("CURRENT_REVENUE", "fct_q2_cons_rev")],
        )

    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_unknown_formula_v99",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="EBITDA_DERIVED",
        formula_version="custom_ebitda_v99",
        formula_lineage_id="custom_ebitda_v99_lineage",
        metric_definition_note="Custom unapproved formula.",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 + 1359",
        computation_status="COMPUTED",
        output_value="11689",
        output_unit="INR_CRORES",
        computed_at="2026-12-18T10:03:00Z",
        inputs=[("CURRENT_OPERATING_PROFIT_REPORTED", "fct_q2_cons_op_ifrs")],
    )
    conn.commit()
    conn.execute("PRAGMA query_only = ON;")

    resp = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(company_id="comp_infy", reporting_basis="CONSOLIDATED"),
    )
    assert {m.calc_id for m in resp.computed_metrics} == {"calc_q2_cons_margin", "calc_q2_cons_ebitda"}

    abstained_by_id = {m.calc_id: m for m in resp.abstained_metrics}
    assert set(abstained_by_id) == {
        "calc_abstain_1",
        "calc_abstain_2",
        "calc_abstain_3",
        "calc_abstain_4",
        "calc_abstain_5",
        "calc_unknown_formula_v99",
    }
    for m in resp.abstained_metrics:
        assert m.epistemic_class == EpistemicClass.UNRESOLVED_UNCERTAINTY
    for i in range(1, 6):
        assert abstained_by_id[f"calc_abstain_{i}"].output_value is None

    unk = abstained_by_id["calc_unknown_formula_v99"]
    assert unk.metric_origin == MetricOriginKind.UNCLASSIFIED_DERIVED_FORMULA
    assert unk.epistemic_class == EpistemicClass.UNRESOLVED_UNCERTAINTY
    assert resp.retrieval_audit.unclassified_formula_metrics_count == 1
    assert any("custom_ebitda_v99" in n for n in resp.definition_and_scope_notices)
    conn.close()


def test_evidence_gap_precedence_overlapping_scenarios_and_bundle_boundary(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "fin_gaps_bundle.sqlite3"
    conn = _seed_financial_retrieval_db(db_file)
    conn.execute("PRAGMA query_only = ON;")

    # 1. Unknown company -> NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS
    g_unknown = retrieve_financial_evidence(
        conn, FinancialRetrievalRequest(company_id="comp_missing", reporting_basis="CONSOLIDATED")
    )
    assert [(g.gap_type, g.target_dimension) for g in g_unknown.evidence_gaps] == [
        (EvidenceGapType.NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS, "company:comp_missing")
    ]

    # 2. Overlap A: reporting_periods=["FY2027-H1", "FY2026-Q3"] + metric_codes=["EBITDA_REPORTED"]
    #    Must NOT falsely emit METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS because no active extracted periods exist!
    overlap_a = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(
            company_id="comp_infy",
            reporting_basis="CONSOLIDATED",
            reporting_periods=["FY2027-H1", "FY2026-Q3"],
            metric_codes=["EBITDA_REPORTED"],
        ),
    )
    assert {(g.gap_type, g.target_dimension) for g in overlap_a.evidence_gaps} == {
        (EvidenceGapType.EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE, "reporting_period:FY2027-H1"),
        (EvidenceGapType.NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS, "reporting_period:FY2026-Q3"),
    }

    # 3. Overlap B: reporting_periods=["FY2027-H1", "FY2027-Q2"] + metric_codes=["EBITDA_REPORTED"]
    #    FY2027-Q2 IS extracted with sibling REVENUE + D&A -> EBITDA_REPORTED emits METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS
    overlap_b = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(
            company_id="comp_infy",
            reporting_basis="CONSOLIDATED",
            reporting_periods=["FY2027-H1", "FY2027-Q2"],
            metric_codes=["EBITDA_REPORTED"],
        ),
    )
    assert {(g.gap_type, g.target_dimension) for g in overlap_b.evidence_gaps} == {
        (EvidenceGapType.EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE, "reporting_period:FY2027-H1"),
        (EvidenceGapType.METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS, "metric_code:EBITDA_REPORTED"),
    }

    # 4. Overlap C: Quarantined period FY2027-Q3 + metric_codes=["EBITDA_REPORTED"]
    #    Must emit DOCUMENT_QUARANTINED_SCANNED only (never METRIC_NOT_REPORTED)
    overlap_c = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(
            company_id="comp_infy",
            reporting_basis="CONSOLIDATED",
            reporting_periods=["FY2027-Q3"],
            metric_codes=["EBITDA_REPORTED"],
        ),
    )
    assert [(g.gap_type, g.target_dimension) for g in overlap_c.evidence_gaps] == [
        (EvidenceGapType.DOCUMENT_QUARANTINED_SCANNED, "reporting_period:FY2027-Q3")
    ]

    # 5. Overlap D: Extracted document FY2027-Q4 with 0 structured facts + metric_codes=["REVENUE"]
    #    Must emit ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS only
    overlap_d = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(
            company_id="comp_infy",
            reporting_basis="CONSOLIDATED",
            reporting_periods=["FY2027-Q4"],
            metric_codes=["REVENUE"],
        ),
    )
    assert [(g.gap_type, g.target_dimension) for g in overlap_d.evidence_gaps] == [
        (EvidenceGapType.ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS, "reporting_period:FY2027-Q4")
    ]

    # 6. STANDALONE OPERATING_PROFIT_REPORTED -> METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS;
    #    CONSOLIDATED FINANCE_COSTS_FINANCIAL_SERVICES -> conservative ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS;
    #    unpersisted calc_metric_code -> ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS without running BL-04
    sa_op = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(
            company_id="comp_infy",
            reporting_basis="STANDALONE",
            reporting_periods=["FY2027-Q2"],
            metric_codes=["OPERATING_PROFIT_REPORTED"],
        ),
    )
    assert [(g.gap_type, g.target_dimension) for g in sa_op.evidence_gaps] == [
        (EvidenceGapType.METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS, "metric_code:OPERATING_PROFIT_REPORTED")
    ]

    fin_svc = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(
            company_id="comp_infy",
            reporting_basis="CONSOLIDATED",
            reporting_periods=["FY2027-Q2"],
            metric_codes=["FINANCE_COSTS_FINANCIAL_SERVICES"],
            calc_metric_codes=["REVENUE_YOY_PCT"],
        ),
    )
    assert {(g.gap_type, g.target_dimension) for g in fin_svc.evidence_gaps} == {
        (EvidenceGapType.ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS, "metric_code:FINANCE_COSTS_FINANCIAL_SERVICES"),
        (EvidenceGapType.ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS, "calc_metric_code:REVENUE_YOY_PCT"),
    }

    # 7. CombinedEvidenceBundle boundary enforcement
    fin_req = FinancialRetrievalRequest(
        company_id="comp_infy", reporting_basis="STANDALONE", reporting_periods=["FY2027-Q2"]
    )
    with pytest.raises(ValueError, match="Company mismatch"):
        retrieve_company_evidence_bundle(
            conn,
            financial_request=fin_req,
            lexical_request=RetrievalSearchRequest(
                company_id="comp_peer", query="Topaz", reporting_basis="STANDALONE"
            ),
        )
    with pytest.raises(ValueError, match="Reporting-basis mismatch"):
        retrieve_company_evidence_bundle(
            conn,
            financial_request=fin_req,
            lexical_request=RetrievalSearchRequest(
                company_id="comp_infy", query="Topaz", reporting_basis="CONSOLIDATED"
            ),
        )
    with pytest.raises(ValueError, match="Reporting-basis mismatch"):
        retrieve_company_evidence_bundle(
            conn,
            financial_request=fin_req,
            lexical_request=RetrievalSearchRequest(
                company_id="comp_infy", query="Topaz", reporting_basis=None
            ),
        )

    bundle = retrieve_company_evidence_bundle(
        conn,
        financial_request=fin_req,
        lexical_request=RetrievalSearchRequest(
            company_id="comp_infy",
            query="Topaz AI",
            reporting_basis="STANDALONE",
            include_cross_scope_context=True,
        ),
    )
    assert bundle.evidentiary_boundary_notice == EVIDENTIARY_BOUNDARY_NOTICE
    assert len(bundle.documentary.hits) == 1  # type: ignore[union-attr]
    assert bundle.documentary.hits[0].can_substantiate_financial_figures is False  # type: ignore[union-attr]
    assert all(f.reporting_basis == "STANDALONE" for f in bundle.financial.reported_facts)
    conn.close()


def test_calculated_metric_input_provenance_completeness_and_adversarial_links(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "fin_input_completeness.sqlite3"
    conn = _seed_financial_retrieval_db(db_file)

    # Seed isolated adversarial facts for missing doc, missing span, and non-statutory span checks
    conn.execute("PRAGMA foreign_keys = OFF;")
    # 1. Calculation with ZERO persisted input links (missing input link)
    conn.execute(
        """
        INSERT INTO calculated_metrics (
            calc_id, company_id, reporting_basis, accounting_basis,
            calc_metric_code, formula_lineage_id, formula_version, metric_definition_note,
            reporting_period, comparison_period, comparison_period_key,
            formula_expression, computation_status, output_value, output_unit, computed_at
        ) VALUES (
            'calc_zero_links', 'comp_infy', 'CONSOLIDATED', 'IND_AS',
            'REVENUE_YOY_PCT', 'revenue_yoy_direct_fact', 'growth_pct_direct_fact_v1', 'Missing input links test',
            'FY2027-Q2', 'FY2026-Q2', 'FY2026-Q2', 'missing / link', 'COMPUTED', '10.69', 'PERCENT',
            '2026-12-18T10:03:00Z'
        )
        """
    )

    # 2. Calculation with 1 valid link + 1 link to a missing financial_facts row
    conn.execute(
        """
        INSERT INTO calculated_metrics (
            calc_id, company_id, reporting_basis, accounting_basis,
            calc_metric_code, formula_lineage_id, formula_version, metric_definition_note,
            reporting_period, comparison_period, comparison_period_key,
            formula_expression, computation_status, output_value, output_unit, computed_at
        ) VALUES (
            'calc_missing_fact_link', 'comp_infy', 'CONSOLIDATED', 'IND_AS',
            'REVENUE_QOQ_PCT', 'revenue_qoq_direct_fact', 'growth_pct_direct_fact_v1', 'Missing fact input test',
            'FY2027-Q2', 'FY2027-Q1', 'FY2027-Q1', 'cur / missing', 'COMPUTED', '2.14', 'PERCENT',
            '2026-12-18T10:03:00Z'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO calculated_metric_inputs VALUES
            ('calc_missing_fact_link', 'CURRENT_REVENUE', 'fct_q2_cons_rev', 'comp_infy', 'CONSOLIDATED'),
            ('calc_missing_fact_link', 'PRIOR_REVENUE', 'fct_does_not_exist', 'comp_infy', 'CONSOLIDATED')
        """
    )

    # 3. Calculation with cross-company input link (comp_peer)
    conn.execute(
        """
        INSERT INTO calculated_metrics (
            calc_id, company_id, reporting_basis, accounting_basis,
            calc_metric_code, formula_lineage_id, formula_version, metric_definition_note,
            reporting_period, comparison_period, comparison_period_key,
            formula_expression, computation_status, output_value, output_unit, computed_at
        ) VALUES (
            'calc_cross_company_link', 'comp_infy', 'CONSOLIDATED', 'IND_AS',
            'PAT_YOY_PCT', 'pat_yoy_direct_fact', 'growth_pct_direct_fact_v1', 'Cross-company input test',
            'FY2027-Q2', 'FY2026-Q2', 'FY2026-Q2', 'cur / peer', 'COMPUTED', '5.00', 'PERCENT',
            '2026-12-18T10:03:00Z'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO calculated_metric_inputs VALUES
            ('calc_cross_company_link', 'CURRENT_PAT', 'fct_q2_cons_pat', 'comp_infy', 'CONSOLIDATED'),
            ('calc_cross_company_link', 'PRIOR_PAT', 'fct_peer_rev', 'comp_peer', 'CONSOLIDATED')
        """
    )

    # 4. Calculation with cross-basis input link (STANDALONE fact on CONSOLIDATED calc)
    conn.execute(
        """
        INSERT INTO calculated_metrics (
            calc_id, company_id, reporting_basis, accounting_basis,
            calc_metric_code, formula_lineage_id, formula_version, metric_definition_note,
            reporting_period, comparison_period, comparison_period_key,
            formula_expression, computation_status, output_value, output_unit, computed_at
        ) VALUES (
            'calc_cross_basis_link', 'comp_infy', 'CONSOLIDATED', 'IND_AS',
            'PAT_QOQ_PCT', 'pat_qoq_direct_fact', 'growth_pct_direct_fact_v1', 'Cross-basis input test',
            'FY2027-Q2', 'FY2027-Q1', 'FY2027-Q1', 'cur / standalone', 'COMPUTED', '3.00', 'PERCENT',
            '2026-12-18T10:03:00Z'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO calculated_metric_inputs VALUES
            ('calc_cross_basis_link', 'CURRENT_PAT', 'fct_q2_cons_pat', 'comp_infy', 'CONSOLIDATED'),
            ('calc_cross_basis_link', 'PRIOR_PAT', 'fct_q2_sa_rev', 'comp_infy', 'STANDALONE')
        """
    )

    # 5. Calculations with unresolvable source_document, unresolvable evidence_span, and non-statutory span
    conn.execute(
        """
        INSERT INTO financial_facts (
            fact_id, company_id, document_id, evidence_span_id,
            metric_code, source_metric_label, accounting_standard, reporting_basis,
            financial_year, reporting_period, period_type, period_end,
            raw_value_text, currency, raw_unit, scale_multiplier,
            canonical_value_inr, display_value_crores,
            extraction_method, validation_status, validation_notes, created_at
        ) VALUES
            ('fct_bad_doc_ref', 'comp_infy', 'DOC-DOES-NOT-EXIST', 'spn_infy_q2_stat',
             'REVENUE', 'Revenue', 'IND_AS', 'CONSOLIDATED', 'FY2026', 'FY2026-Q2', 'Q', '2025-09-30',
             '44,490', 'INR', 'CRORES', '10000000', '444900000000', '44490', 'test', 'AUTO_VALIDATED', NULL, '2026-12-18T10:02:00Z'),
            ('fct_bad_span_ref', 'comp_infy', 'INFY-Q2-FY27-OUTCOME', 'spn_does_not_exist',
             'PAT', 'PAT', 'IND_AS', 'CONSOLIDATED', 'FY2026', 'FY2026-Q2', 'Q', '2025-09-30',
             '7,000', 'INR', 'CRORES', '10000000', '70000000000', '7000', 'test', 'AUTO_VALIDATED', NULL, '2026-12-18T10:02:00Z'),
            ('fct_non_stat_span_ref', 'comp_infy', 'INFY-Q2-FY27-OUTCOME', 'spn_infy_q2_pr',
             'OPERATING_PROFIT_REPORTED', 'Op profit', 'IFRS_INR', 'CONSOLIDATED', 'FY2026', 'FY2026-Q2', 'Q', '2025-09-30',
             '9,500', 'INR', 'CRORES', '10000000', '95000000000', '9500', 'test', 'AUTO_VALIDATED', NULL, '2026-12-18T10:02:00Z')
        """
    )
    conn.execute(
        """
        INSERT INTO calculated_metrics (
            calc_id, company_id, reporting_basis, accounting_basis,
            calc_metric_code, formula_lineage_id, formula_version, metric_definition_note,
            reporting_period, comparison_period, comparison_period_key,
            formula_expression, computation_status, output_value, output_unit, computed_at
        ) VALUES
            ('calc_missing_doc_input', 'comp_infy', 'CONSOLIDATED', 'IND_AS',
             'REVENUE_YOY_PCT', 'revenue_yoy_direct_fact', 'growth_pct_direct_fact_v1', 'Missing doc input test',
             'FY2026-FY', 'FY2025-FY', 'FY2025-FY', 'a / b', 'COMPUTED', '7.50', 'PERCENT', '2026-12-18T10:03:00Z'),
            ('calc_missing_span_input', 'comp_infy', 'CONSOLIDATED', 'IND_AS',
             'PAT_YOY_PCT', 'pat_yoy_direct_fact', 'growth_pct_direct_fact_v1', 'Missing span input test',
             'FY2026-FY', 'FY2025-FY', 'FY2025-FY', 'a / b', 'COMPUTED', '6.10', 'PERCENT', '2026-12-18T10:03:00Z'),
            ('calc_non_stat_span_input', 'comp_infy', 'CONSOLIDATED', 'IFRS_INR',
             'OP_PROFIT_YOY_PCT', 'op_profit_yoy_ifrs_rep', 'op_growth_pct_ifrs_rep_v1', 'Non-statutory span input test',
             'FY2026-FY', 'FY2025-FY', 'FY2025-FY', 'a / b', 'COMPUTED', '8.20', 'PERCENT', '2026-12-18T10:03:00Z')
        """
    )
    conn.execute(
        """
        INSERT INTO calculated_metric_inputs VALUES
            ('calc_missing_doc_input', 'PRIOR_REVENUE', 'fct_bad_doc_ref', 'comp_infy', 'CONSOLIDATED'),
            ('calc_missing_span_input', 'PRIOR_PAT', 'fct_bad_span_ref', 'comp_infy', 'CONSOLIDATED'),
            ('calc_non_stat_span_input', 'PRIOR_OP', 'fct_non_stat_span_ref', 'comp_infy', 'CONSOLIDATED')
        """
    )
    conn.commit()
    conn.execute("PRAGMA query_only = ON;")

    resp = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(company_id="comp_infy", reporting_basis="CONSOLIDATED"),
    )

    # Complete calculations retain exact values & CALCULATED_METRIC classification
    computed_by_id = {m.calc_id: m for m in resp.computed_metrics}
    assert set(computed_by_id) == {"calc_q2_cons_margin", "calc_q2_cons_ebitda"}
    assert computed_by_id["calc_q2_cons_margin"].epistemic_class == EpistemicClass.CALCULATED_METRIC
    assert computed_by_id["calc_q2_cons_margin"].output_value == "20.98"
    assert computed_by_id["calc_q2_cons_margin"].input_provenance_complete is True
    assert computed_by_id["calc_q2_cons_margin"].expected_input_links_count == 2
    assert computed_by_id["calc_q2_cons_margin"].hydrated_input_links_count == 2
    assert computed_by_id["calc_q2_cons_ebitda"].output_value == "11689"
    assert computed_by_id["calc_q2_cons_ebitda"].input_provenance_complete is True

    # All 7 incomplete/corrupted metrics are excluded from computed_metrics & routed to abstained_metrics
    abstained_by_id = {m.calc_id: m for m in resp.abstained_metrics}
    expected_incomplete = {
        "calc_zero_links",
        "calc_missing_fact_link",
        "calc_cross_company_link",
        "calc_cross_basis_link",
        "calc_missing_doc_input",
        "calc_missing_span_input",
        "calc_non_stat_span_input",
    }
    assert set(abstained_by_id) == expected_incomplete
    for cid in expected_incomplete:
        m = abstained_by_id[cid]
        assert m.epistemic_class == EpistemicClass.UNRESOLVED_UNCERTAINTY
        assert m.input_provenance_complete is False
        assert len(m.unresolved_input_provenance_reasons) >= 1
        assert any(cid in n for n in resp.definition_and_scope_notices)

    # Check exact hydrated vs expected counts for partial link failures
    mf = abstained_by_id["calc_missing_fact_link"]
    assert mf.expected_input_links_count == 2
    assert mf.hydrated_input_links_count == 1
    assert mf.output_value == "2.14"

    # Retrieval audit must NOT claim all links were hydrated
    audit = resp.retrieval_audit
    assert audit.incomplete_provenance_metrics_count == 7
    assert audit.persisted_input_links_scanned == 13  # 4 complete + 6 partial (2+2+2) + 3 single failed = 13
    assert audit.input_provenance_links_hydrated == 7  # 4 complete + 3 valid halves = 7
    assert audit.unresolved_input_links_count == 6

    # Even when include_abstained_metrics=False, incomplete provenance metrics NEVER enter computed_metrics
    no_abs = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(
            company_id="comp_infy",
            reporting_basis="CONSOLIDATED",
            include_abstained_metrics=False,
        ),
    )
    assert {m.calc_id for m in no_abs.computed_metrics} == {"calc_q2_cons_margin", "calc_q2_cons_ebitda"}
    assert expected_incomplete.issubset({m.calc_id for m in no_abs.abstained_metrics})
    conn.close()
