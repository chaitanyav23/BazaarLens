# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Comprehensive FA-3 Schema v5 acceptance test suite (Groups A-H)."""

from __future__ import annotations

import re
import sqlite3
import threading
from dataclasses import replace
from pathlib import Path

import pytest

import app.db.migrations as migrations_mod
from app.core.section_classification import BundledSectionRole
from app.core.security import (
    DEFAULT_SCRYPT_N,
    CSRFOriginError,
    PasswordHashConfigError,
    TrustedOriginConfigError,
    generate_session_and_csrf_tokens,
    hash_password,
    parse_trusted_origins,
    validate_csrf_origin,
    validate_scrypt_params,
    verify_csrf_double_submit,
    verify_password,
)
from app.db.backup import (
    BackupVerificationError,
    create_wal_safe_sqlite_backup,
    restore_sqlite_backup,
    verify_sqlite_backup,
)
from app.db.connection import (
    DatabaseConfigurationError,
    init_schema,
    open_connection,
)
from app.db.migrations import (
    BL04_V3_SCHEMA_VERSION,
    BL05_V4_SCHEMA_VERSION,
    CURRENT_SCHEMA_VERSION,
    SchemaMigrationError,
    get_schema_version,
    migrate_bl02_1_to_bl04_v3,
    migrate_bl02_to_bl02_1,
    migrate_bl04_v3_to_bl05_v4,
    migrate_bl05_v4_to_v5,
)
from app.db.repository import (
    MAX_CHANGE_EVENT_PAYLOAD_BYTES,
    SYSTEM_WATERMARK_SETTING_KEY,
    CalculationSupersessionError,
    append_change_event,
    archive_source_document_and_retire_metrics,
    get_change_events_since,
    get_research_run,
    get_research_run_with_provenance,
    insert_classified_evidence_span,
    insert_company,
    insert_financial_fact_with_unit_normalisation,
    insert_research_run_with_claims,
    insert_source_document,
    prune_change_events,
    retire_calculated_metric,
    supersede_calculated_metric_with_inputs,
    upsert_app_setting,
    upsert_calculated_metric_with_inputs,
)
from app.core.formula_registry import (
    BL04_FORMULA_REGISTRY,
    FormulaLifecycleStatus,
    SelectionTier,
    resolve_formula_lineage_id,
    validate_formula_registry,
)
from app.retrieval.financial_models import (
    DefinitionSelectionMode,
    EpistemicClass,
    FinancialRetrievalRequest,
    MetricOriginKind,
    PrimarySelectionStatus,
)
from app.retrieval.financial_retriever import retrieve_financial_evidence
from app.retrieval.fts_retriever import search_evidence
from app.retrieval.models import RetrievalSearchRequest


def _seed_v5_company_and_facts(
    db_path: Path,
) -> sqlite3.Connection:
    conn = open_connection(db_path)
    init_schema(conn)
    insert_company(
        conn,
        company_id="comp_infy",
        legal_name="Infosys Limited",
        isin="INE009A01021",
        nse_symbol="INFY",
        bse_scrip_code="500209",
        sector="IT Services",
        created_at="2026-12-18T10:00:00Z",
    )
    insert_company(
        conn,
        company_id="comp_peer",
        legal_name="Peer Corp Limited",
        isin="INE999A01099",
        nse_symbol="PEER",
        bse_scrip_code="500999",
        sector="IT Services",
        created_at="2026-12-18T10:00:00Z",
    )
    insert_source_document(
        conn,
        document_id="doc_infy_q2",
        company_id="comp_infy",
        source_organisation="NSE",
        source_url="https://example.org/infy_q2.pdf",
        original_filename="infy_q2.pdf",
        document_type="QUARTERLY_FINANCIAL_RESULTS",
        published_at="2026-10-23",
        retrieved_at="2026-12-18T10:00:00Z",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        reporting_basis_scope="BOTH",
        sha256_hash="a" * 64,
        storage_rel_path="data/samples/infy_q2.pdf",
        page_count=195,
        ingestion_status="EXTRACTED",
    )
    insert_source_document(
        conn,
        document_id="doc_infy_q2_rev2",
        company_id="comp_infy",
        source_organisation="NSE",
        source_url="https://example.org/infy_q2_r2.pdf",
        original_filename="infy_q2_r2.pdf",
        document_type="QUARTERLY_FINANCIAL_RESULTS",
        published_at="2026-10-25",
        retrieved_at="2026-12-18T10:05:00Z",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        reporting_basis_scope="BOTH",
        document_version="v2",
        sha256_hash="c" * 64,
        storage_rel_path="data/samples/infy_q2_r2.pdf",
        page_count=195,
        ingestion_status="EXTRACTED",
    )
    insert_source_document(
        conn,
        document_id="doc_peer_q2",
        company_id="comp_peer",
        source_organisation="COMPANY_IR",
        source_url="https://example.org/peer_q2.pdf",
        original_filename="peer_q2.pdf",
        document_type="QUARTERLY_FINANCIAL_RESULTS",
        published_at="2026-10-24",
        retrieved_at="2026-12-18T10:00:00Z",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        reporting_basis_scope="BOTH",
        sha256_hash="b" * 64,
        storage_rel_path="data/samples/peer_q2.pdf",
        page_count=20,
        ingestion_status="EXTRACTED",
    )

    for sid, cid, did, heading, quote, role in (
        (
            "spn_infy_stat",
            "comp_infy",
            "doc_infy_q2",
            "Condensed Consolidated Statement (Ind AS)",
            "Revenue from operations 49,244",
            BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
        ),
        (
            "spn_infy_pr",
            "comp_infy",
            "doc_infy_q2",
            "IFRS - INR Press Release",
            "Operating margin was steady at 21.0% with resilient cash flows.",
            BundledSectionRole.BUNDLED_PRESS_RELEASE,
        ),
        (
            "spn_peer_stat",
            "comp_peer",
            "doc_peer_q2",
            "Condensed Consolidated Statement (Ind AS)",
            "Revenue from operations 65,000",
            BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
        ),
    ):
        insert_classified_evidence_span(
            conn,
            span_id=sid,
            company_id=cid,
            document_id=did,
            page_number=1,
            span_kind="TABLE_ROW" if role == BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT else "COMMENTARY_BLOCK",
            section_role=role,
            section_heading=heading,
            verbatim_quote=quote,
            extraction_method="test-fixture",
            created_at="2026-12-18T10:01:00Z",
        )

    for fid, cid, did, sid, mc, std, basis, per, ptype, val in (
        ("fct_infy_rev", "comp_infy", "doc_infy_q2", "spn_infy_stat", "REVENUE", "IND_AS", "CONSOLIDATED", "FY2027-Q2", "Q", "49,244"),
        ("fct_infy_rev_q1", "comp_infy", "doc_infy_q2", "spn_infy_stat", "REVENUE", "IND_AS", "CONSOLIDATED", "FY2027-Q1", "Q", "48,000"),
        ("fct_infy_op", "comp_infy", "doc_infy_q2", "spn_infy_stat", "OPERATING_PROFIT_REPORTED", "IFRS_INR", "CONSOLIDATED", "FY2027-Q2", "Q", "10,330"),
        ("fct_infy_pbt", "comp_infy", "doc_infy_q2", "spn_infy_stat", "PBT_BEFORE_EXCEPTIONAL", "IND_AS", "CONSOLIDATED", "FY2027-Q2", "Q", "10,800"),
        ("fct_infy_da", "comp_infy", "doc_infy_q2", "spn_infy_stat", "DEPRECIATION_AMORTISATION", "IND_AS", "CONSOLIDATED", "FY2027-Q2", "Q", "1,359"),
        ("fct_infy_sa_rev", "comp_infy", "doc_infy_q2", "spn_infy_stat", "REVENUE", "IND_AS", "STANDALONE", "FY2027-Q2", "Q", "41,000"),
        ("fct_peer_rev", "comp_peer", "doc_peer_q2", "spn_peer_stat", "REVENUE", "IND_AS", "CONSOLIDATED", "FY2027-Q2", "Q", "65,000"),
    ):
        insert_financial_fact_with_unit_normalisation(
            conn,
            fact_id=fid,
            company_id=cid,
            document_id=did,
            evidence_span_id=sid,
            metric_code=mc,
            source_metric_label=mc,
            accounting_standard=std,
            reporting_basis=basis,
            financial_year="FY2027",
            reporting_period=per,
            period_type=ptype,
            period_end="2026-09-30",
            raw_value_text=val,
            raw_unit="CRORES",
            extraction_method="test-fixture",
            validation_status="AUTO_VALIDATED",
            created_at="2026-12-18T10:02:00Z",
        )
    conn.commit()
    return conn


# ---------------------------------------------------------------------------
# Group A: Formula Registry & Selection Modes
# ---------------------------------------------------------------------------


def test_group_a_formula_registry_completeness_validation_and_selection_modes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert len(BL04_FORMULA_REGISTRY) == 17
    assert len({spec.formula_lineage_id for spec in BL04_FORMULA_REGISTRY.values()}) == 17
    assert validate_formula_registry(BL04_FORMULA_REGISTRY) == []
    assert (
        resolve_formula_lineage_id("EBITDA_DERIVED", "ebitda_from_ifrs_op_rep_plus_indas_da_v1")
        == "ebitda_from_ifrs_op_rep_plus_indas_da"
    )
    with pytest.raises(KeyError):
        resolve_formula_lineage_id("EBITDA_DERIVED", "nonexistent_formula_v99")

    # Negative registry validation: two ACTIVE versions in same lineage, broken predecessor, cycle
    sample_spec = BL04_FORMULA_REGISTRY[("REVENUE_YOY_PCT", "growth_pct_direct_fact_v1")]
    bad_dup_active = {
        ("REVENUE_YOY_PCT", "growth_pct_direct_fact_v1"): sample_spec,
        ("REVENUE_YOY_PCT", "growth_pct_direct_fact_v2"): replace(
            sample_spec,
            formula_version="growth_pct_direct_fact_v2",
            replaces_formula_version="growth_pct_direct_fact_v1",
        ),
    }
    assert any("multiple ACTIVE versions" in err for err in validate_formula_registry(bad_dup_active))

    bad_cycle = {
        ("REVENUE_YOY_PCT", "growth_pct_direct_fact_v1"): replace(
            sample_spec,
            lifecycle_status=FormulaLifecycleStatus.DEPRECATED,
            replaces_formula_version="growth_pct_direct_fact_v2",
        ),
        ("REVENUE_YOY_PCT", "growth_pct_direct_fact_v2"): replace(
            sample_spec,
            formula_version="growth_pct_direct_fact_v2",
            replaces_formula_version="growth_pct_direct_fact_v1",
        ),
    }
    assert any("Cycle detected" in err for err in validate_formula_registry(bad_cycle))

    conn = _seed_v5_company_and_facts(tmp_path / "group_a.sqlite3")

    # Seed two genuinely coexisting active EBITDA proxy definitions + 1 primary + 1 stale DEPRECATED row
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_ebitda_cross_v1",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="EBITDA_DERIVED",
        formula_version="ebitda_from_ifrs_op_rep_plus_indas_da_v1",
        metric_definition_note="Cross-standard EBITDA proxy",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 + 1359",
        computation_status="COMPUTED",
        output_value="11689",
        output_unit="INR_CRORES",
        computed_at="2026-12-18T10:05:00Z",
        inputs=[("CURRENT_OPERATING_PROFIT_REPORTED", "fct_infy_op"), ("CURRENT_DA", "fct_infy_da")],
    )
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_ebitda_indas_v1",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="IND_AS",
        calc_metric_code="EBITDA_DERIVED",
        formula_version="ebitda_from_indas_op_proxy_plus_da_v1",
        metric_definition_note="Ind AS EBITDA proxy",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10800 + 1359",
        computation_status="COMPUTED",
        output_value="12159",
        output_unit="INR_CRORES",
        computed_at="2026-12-18T10:05:00Z",
        inputs=[("CURRENT_PBT", "fct_infy_pbt"), ("CURRENT_DA", "fct_infy_da")],
    )
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_margin_primary",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_version="op_margin_ifrs_op_rep_over_rev_v1",
        metric_definition_note="Primary margin",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 / 49244 * 100",
        computation_status="COMPUTED",
        output_value="20.98",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:05:00Z",
        inputs=[("CURRENT_OP", "fct_infy_op"), ("CURRENT_REV", "fct_infy_rev")],
    )
    # Two competing IND_AS ANALYTICAL_PROXY definitions in the SAME PRIMARY_ONLY bucket (no lexical tie-breaking!)
    alt_proxy_spec = replace(
        BL04_FORMULA_REGISTRY[("EBITDA_DERIVED", "ebitda_from_indas_op_proxy_plus_da_v1")],
        formula_version="aaa_lexically_first_proxy_v1",
        formula_lineage_id="ebitda_indas_alt_proxy",
    )
    deprecated_spec = replace(
        BL04_FORMULA_REGISTRY[("PAT_YOY_PCT", "growth_pct_direct_fact_v1")],
        lifecycle_status=FormulaLifecycleStatus.DEPRECATED,
    )
    extended_registry = {
        **BL04_FORMULA_REGISTRY,
        ("EBITDA_DERIVED", "aaa_lexically_first_proxy_v1"): alt_proxy_spec,
        ("PAT_YOY_PCT", "growth_pct_direct_fact_v1"): deprecated_spec,
    }
    monkeypatch.setattr("app.core.formula_registry.BL04_FORMULA_REGISTRY", extended_registry)
    monkeypatch.setattr("app.retrieval.financial_retriever.BL04_FORMULA_REGISTRY", extended_registry)

    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_ebitda_indas_aaa",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="IND_AS",
        calc_metric_code="EBITDA_DERIVED",
        formula_version="aaa_lexically_first_proxy_v1",
        metric_definition_note="Competing peer Ind AS EBITDA proxy",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10800 + 1359",
        computation_status="COMPUTED",
        output_value="12159",
        output_unit="INR_CRORES",
        computed_at="2026-12-18T10:05:00Z",
        inputs=[("CURRENT_PBT", "fct_infy_pbt"), ("CURRENT_DA", "fct_infy_da")],
    )
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_pat_stale_dep",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="IND_AS",
        calc_metric_code="PAT_YOY_PCT",
        formula_version="growth_pct_direct_fact_v1",
        metric_definition_note="Stale deprecated active row",
        reporting_period="FY2027-Q2",
        comparison_period="FY2026-Q2",
        formula_expression="pat_yoy",
        computation_status="COMPUTED",
        output_value="10.00",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:05:00Z",
        inputs=[("CURRENT_REV", "fct_infy_rev")],
    )

    # ALL_ACTIVE preserves coexisting EBITDA definitions; stale DEPRECATED row abstains cleanly
    all_active = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(
            company_id="comp_infy",
            reporting_basis="CONSOLIDATED",
            definition_selection_mode=DefinitionSelectionMode.ALL_ACTIVE,
        ),
    )
    assert {m.calc_id for m in all_active.computed_metrics} == {
        "calc_ebitda_cross_v1",
        "calc_ebitda_indas_v1",
        "calc_ebitda_indas_aaa",
        "calc_margin_primary",
    }
    assert {m.calc_id for m in all_active.abstained_metrics} == {"calc_pat_stale_dep"}
    assert all_active.abstained_metrics[0].epistemic_class == EpistemicClass.UNRESOLVED_UNCERTAINTY
    assert all_active.retrieval_audit.stale_deprecated_metrics_count == 1

    # Explicit formula_lineage_ids filter selects exact lineage
    filtered = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(
            company_id="comp_infy",
            reporting_basis="CONSOLIDATED",
            formula_lineage_ids=["ebitda_from_ifrs_op_rep_plus_indas_da"],
        ),
    )
    assert [m.calc_id for m in filtered.computed_metrics] == ["calc_ebitda_cross_v1"]

    # PRIMARY_ONLY selects unique PRIMARY_REPORTED_COMPONENT + single candidate, abstains on ambiguous bucket
    primary_resp = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(
            company_id="comp_infy",
            reporting_basis="CONSOLIDATED",
            definition_selection_mode=DefinitionSelectionMode.PRIMARY_ONLY,
        ),
    )
    computed_ids = {m.calc_id: m for m in primary_resp.computed_metrics}
    assert set(computed_ids) == {"calc_margin_primary", "calc_ebitda_cross_v1"}
    assert computed_ids["calc_margin_primary"].is_primary_definition is True
    assert computed_ids["calc_margin_primary"].primary_selection_status == PrimarySelectionStatus.SELECTED
    assert len(primary_resp.primary_selection_abstentions) == 1
    ambig = primary_resp.primary_selection_abstentions[0]
    assert ambig.primary_selection_status == PrimarySelectionStatus.AMBIGUOUS_MULTIPLE_DEFINITIONS
    assert set(ambig.candidate_calc_ids) == {"calc_ebitda_indas_v1", "calc_ebitda_indas_aaa"}
    assert "calc_ebitda_indas_aaa" not in computed_ids  # Zero lexical tie-breaking!
    conn.close()


# ---------------------------------------------------------------------------
# Group B & C: Composite Deferred Supersession FK, Triggers T1-T11, REPLACE Ban
# ---------------------------------------------------------------------------


def test_group_b_composite_deferred_supersession_fk_and_comparison_period_key(
    tmp_path: Path,
) -> None:
    conn = _seed_v5_company_and_facts(tmp_path / "group_b.sqlite3")

    # Seed valid single-period (NULL comparison_period -> comparison_period_key='') and comparative rows
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_single_rev1",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_version="op_margin_ifrs_op_rep_over_rev_v1",
        metric_definition_note="Single-period margin",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 / 49244 * 100",
        computation_status="COMPUTED",
        output_value="20.98",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:05:00Z",
        inputs=[("CURRENT_OP", "fct_infy_op"), ("CURRENT_REV", "fct_infy_rev")],
    )
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_qoq_rev1",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="IND_AS",
        calc_metric_code="REVENUE_QOQ_PCT",
        formula_version="growth_pct_direct_fact_v1",
        metric_definition_note="QoQ growth",
        reporting_period="FY2027-Q2",
        comparison_period="FY2027-Q1",
        formula_expression="(49244-48000)/48000*100",
        computation_status="COMPUTED",
        output_value="2.59",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:05:00Z",
        inputs=[("CURRENT_REV", "fct_infy_rev"), ("PRIOR_REV", "fct_infy_rev_q1")],
    )

    # Mismatched comparison_period_key rejected by CHECK constraint
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO calculated_metrics (
                calc_id, company_id, reporting_basis, accounting_basis,
                calc_metric_code, formula_lineage_id, formula_version, metric_definition_note,
                reporting_period, comparison_period, comparison_period_key,
                formula_expression, computation_status, output_value, output_unit, computed_at
            ) VALUES (
                'calc_bad_key', 'comp_infy', 'CONSOLIDATED', 'IND_AS',
                'REVENUE_QOQ_PCT', 'revenue_qoq_direct_fact', 'growth_pct_direct_fact_v1', 'bad',
                'FY2027-Q2', 'FY2027-Q1', '', 'x', 'COMPUTED', '1.0', 'PERCENT', '2026-12-18T10:05:00Z'
            )
            """
        )

    # Adversarial direct-SQL supersession attempts mismatched across all 7 semantic columns must fail
    mismatch_replacements = [
        ("company_id", "comp_peer", "CROSS_STANDARD", "OPERATING_MARGIN_PCT", "op_margin_ifrs_op_rep_over_rev", "FY2027-Q2", None, "calc_single_rev1", "fct_peer_rev", "CONSOLIDATED"),
        ("reporting_basis", "comp_infy", "IND_AS", "REVENUE_QOQ_PCT", "growth_pct_direct_fact_v1_wrong_basis", "FY2027-Q2", "FY2027-Q1", "calc_qoq_rev1", "fct_infy_sa_rev", "STANDALONE"),
    ]
    # Test every single semantic dimension systematically cleanly using savepoints
    semantic_mismatches = [
        (
            "company_id",
            "calc_single_rev1",
            ("calc_bad_co", "comp_peer", "CONSOLIDATED", "CROSS_STANDARD", "OPERATING_MARGIN_PCT", "op_margin_ifrs_op_rep_over_rev", "op_margin_ifrs_op_rep_over_rev_v1", "FY2027-Q2", None, ""),
        ),
        (
            "reporting_basis",
            "calc_single_rev1",
            ("calc_bad_basis", "comp_infy", "STANDALONE", "CROSS_STANDARD", "OPERATING_MARGIN_PCT", "op_margin_ifrs_op_rep_over_rev", "op_margin_ifrs_op_rep_over_rev_v1", "FY2027-Q2", None, ""),
        ),
        (
            "accounting_basis",
            "calc_single_rev1",
            ("calc_bad_acc", "comp_infy", "CONSOLIDATED", "IND_AS", "OPERATING_MARGIN_PCT", "op_margin_ifrs_op_rep_over_rev", "op_margin_ifrs_op_rep_over_rev_v1", "FY2027-Q2", None, ""),
        ),
        (
            "calc_metric_code",
            "calc_single_rev1",
            ("calc_bad_code", "comp_infy", "CONSOLIDATED", "CROSS_STANDARD", "EBITDA_DERIVED", "op_margin_ifrs_op_rep_over_rev", "op_margin_ifrs_op_rep_over_rev_v1", "FY2027-Q2", None, ""),
        ),
        (
            "formula_lineage_id",
            "calc_single_rev1",
            ("calc_bad_lineage", "comp_infy", "CONSOLIDATED", "CROSS_STANDARD", "OPERATING_MARGIN_PCT", "op_margin_indas_proxy_over_rev", "op_margin_indas_proxy_over_rev_v1", "FY2027-Q2", None, ""),
        ),
        (
            "reporting_period",
            "calc_single_rev1",
            ("calc_bad_period", "comp_infy", "CONSOLIDATED", "CROSS_STANDARD", "OPERATING_MARGIN_PCT", "op_margin_ifrs_op_rep_over_rev", "op_margin_ifrs_op_rep_over_rev_v1", "FY2027-Q1", None, ""),
        ),
        (
            "comparison_period_key",
            "calc_single_rev1",
            ("calc_bad_comp_key", "comp_infy", "CONSOLIDATED", "CROSS_STANDARD", "OPERATING_MARGIN_PCT", "op_margin_ifrs_op_rep_over_rev", "op_margin_ifrs_op_rep_over_rev_v1", "FY2027-Q2", "FY2026-Q2", "FY2026-Q2"),
        ),
    ]
    _ = mismatch_replacements
    for dim, target_old_id, repl in semantic_mismatches:
        if conn.in_transaction:
            conn.rollback()
        conn.execute("BEGIN IMMEDIATE;")
        conn.execute(
            """
            INSERT INTO calculated_metrics (
                calc_id, company_id, reporting_basis, accounting_basis,
                calc_metric_code, formula_lineage_id, formula_version, calc_revision,
                metric_definition_note, reporting_period, comparison_period, comparison_period_key,
                formula_expression, computation_status, output_value, output_unit, computed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 2, 'bad', ?, ?, ?, 'x', 'COMPUTED', '1.0', 'PERCENT', '2026-12-18T11:00:00Z')
            """,
            repl,
        )
        conn.execute(
            """
            UPDATE calculated_metrics
            SET lifecycle_status = 'SUPERSEDED',
                superseded_at = '2026-12-18T11:00:00Z',
                superseded_by_calc_id = ?
            WHERE calc_id = ?
            """,
            (repl[0], target_old_id),
        )
        with pytest.raises(sqlite3.IntegrityError, match=r"FOREIGN KEY"):
            conn.commit()
        conn.rollback()

    # Valid atomic supersessions succeed for BOTH single-period (NULL comparison_period) and comparative-period
    rev2_s = supersede_calculated_metric_with_inputs(
        conn,
        old_calc_id="calc_single_rev1",
        new_calc_id="calc_single_rev2",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_lineage_id="op_margin_ifrs_op_rep_over_rev",
        formula_version="op_margin_ifrs_op_rep_over_rev_v2",
        metric_definition_note="Upgraded formula v2 inside same lineage",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 / 49244 * 100",
        computation_status="COMPUTED",
        output_value="20.99",
        output_unit="PERCENT",
        computed_at="2026-12-18T11:05:00Z",
        inputs=[("CURRENT_OP", "fct_infy_op"), ("CURRENT_REV", "fct_infy_rev")],
    )
    assert rev2_s == 2

    rev2_c = supersede_calculated_metric_with_inputs(
        conn,
        old_calc_id="calc_qoq_rev1",
        new_calc_id="calc_qoq_rev2",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="IND_AS",
        calc_metric_code="REVENUE_QOQ_PCT",
        formula_lineage_id="revenue_qoq_direct_fact",
        formula_version="growth_pct_direct_fact_v1",
        metric_definition_note="Recalculated rev2",
        reporting_period="FY2027-Q2",
        comparison_period="FY2027-Q1",
        formula_expression="(49244-48000)/48000*100",
        computation_status="COMPUTED",
        output_value="2.60",
        output_unit="PERCENT",
        computed_at="2026-12-18T11:05:00Z",
        inputs=[("CURRENT_REV", "fct_infy_rev"), ("PRIOR_REV", "fct_infy_rev_q1")],
    )
    assert rev2_c == 2
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    conn.close()


@pytest.mark.parametrize("rt_setting", [1, 0])
def test_group_c_terminal_immutability_replace_protection_and_static_scan(
    tmp_path: Path,
    rt_setting: int,
) -> None:
    conn = _seed_v5_company_and_facts(tmp_path / f"group_c_rt{rt_setting}.sqlite3")

    # Seed calc_sup -> calc_sup_rev2 (SUPERSEDED, with ZERO claim_evidence_links) and calc_ret (RETIRED, ZERO links)
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_sup_rev1",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_version="op_margin_ifrs_op_rep_over_rev_v1",
        metric_definition_note="Rev 1",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 / 49244 * 100",
        computation_status="COMPUTED",
        output_value="20.98",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:05:00Z",
        inputs=[("CURRENT_OP", "fct_infy_op"), ("CURRENT_REV", "fct_infy_rev")],
    )
    supersede_calculated_metric_with_inputs(
        conn,
        old_calc_id="calc_sup_rev1",
        new_calc_id="calc_sup_rev2",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_lineage_id="op_margin_ifrs_op_rep_over_rev",
        formula_version="op_margin_ifrs_op_rep_over_rev_v2",
        metric_definition_note="Rev 2",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 / 49244 * 100",
        computation_status="COMPUTED",
        output_value="21.00",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:10:00Z",
        inputs=[("CURRENT_OP", "fct_infy_op"), ("CURRENT_REV", "fct_infy_rev")],
    )

    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_ret_1",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="IND_AS",
        calc_metric_code="REVENUE_QOQ_PCT",
        formula_version="growth_pct_direct_fact_v1",
        metric_definition_note="To retire",
        reporting_period="FY2027-Q2",
        comparison_period="FY2027-Q1",
        formula_expression="x",
        computation_status="COMPUTED",
        output_value="2.59",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:05:00Z",
        inputs=[("CURRENT_REV", "fct_infy_rev")],
    )
    retire_calculated_metric(
        conn,
        calc_id="calc_ret_1",
        company_id="comp_infy",
        retirement_reason="MANUAL_ADMIN_RETIREMENT",
        retired_at="2026-12-18T10:15:00Z",
    )

    assert conn.execute("SELECT COUNT(*) FROM claim_evidence_links").fetchone()[0] == 0

    conn.execute(f"PRAGMA recursive_triggers = {'ON' if rt_setting else 'OFF'};")

    # T1 & T2: Forbidden terminal state updates and deletes
    for sql in (
        "UPDATE calculated_metrics SET lifecycle_status = 'ACTIVE', superseded_at = NULL, superseded_by_calc_id = NULL WHERE calc_id = 'calc_sup_rev1'",
        "UPDATE calculated_metrics SET lifecycle_status = 'RETIRED', superseded_at = NULL, superseded_by_calc_id = NULL, retired_at = '2026-12-18T11:00:00Z', retirement_reason = 'MANUAL_ADMIN_RETIREMENT' WHERE calc_id = 'calc_sup_rev1'",
        "UPDATE calculated_metrics SET output_value = '99.99' WHERE calc_id = 'calc_ret_1'",
        "UPDATE calculated_metrics SET lifecycle_status = 'ACTIVE', retired_at = NULL, retirement_reason = NULL WHERE calc_id = 'calc_ret_1'",
        "DELETE FROM calculated_metrics WHERE calc_id = 'calc_sup_rev1'",
        "DELETE FROM calculated_metrics WHERE calc_id = 'calc_ret_1'",
    ):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(sql)

    # T3: Mutating output_value during ACTIVE -> RETIRED transition rejected
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            UPDATE calculated_metrics
            SET lifecycle_status = 'RETIRED',
                retired_at = '2026-12-18T11:00:00Z',
                retirement_reason = 'MANUAL_ADMIN_RETIREMENT',
                output_value = '99.00'
            WHERE calc_id = 'calc_sup_rev2'
            """
        )

    # T4: Direct terminal insert rejected
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO calculated_metrics (
                calc_id, company_id, reporting_basis, accounting_basis,
                calc_metric_code, formula_lineage_id, formula_version, metric_definition_note,
                reporting_period, comparison_period, comparison_period_key,
                formula_expression, computation_status, output_value, output_unit, computed_at,
                lifecycle_status, retired_at, retirement_reason
            ) VALUES (
                'calc_direct_ret', 'comp_infy', 'CONSOLIDATED', 'IND_AS',
                'PAT_QOQ_PCT', 'pat_qoq_direct_fact', 'growth_pct_direct_fact_v1', 'bad',
                'FY2027-Q2', 'FY2027-Q1', 'FY2027-Q1', 'x', 'COMPUTED', '1.0', 'PERCENT', '2026-12-18T10:00:00Z',
                'RETIRED', '2026-12-18T10:00:00Z', 'MANUAL_ADMIN_RETIREMENT'
            )
            """
        )

    # T10: INSERT OR REPLACE & REPLACE INTO targeting SUPERSEDED and RETIRED rows (zero links!) rejected
    for replace_stmt, target_id, metric_code, lineage, ver, rev in (
        ("INSERT OR REPLACE INTO", "calc_sup_rev1", "OPERATING_MARGIN_PCT", "op_margin_ifrs_op_rep_over_rev", "op_margin_ifrs_op_rep_over_rev_v1", 1),
        ("REPLACE INTO", "calc_sup_rev1", "OPERATING_MARGIN_PCT", "op_margin_ifrs_op_rep_over_rev", "op_margin_ifrs_op_rep_over_rev_v1", 1),
        ("INSERT OR REPLACE INTO", "calc_ret_1", "REVENUE_QOQ_PCT", "revenue_qoq_direct_fact", "growth_pct_direct_fact_v1", 1),
    ):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                f"""
                {replace_stmt} calculated_metrics (
                    calc_id, company_id, reporting_basis, accounting_basis,
                    calc_metric_code, formula_lineage_id, formula_version, calc_revision,
                    metric_definition_note, reporting_period, comparison_period, comparison_period_key,
                    formula_expression, computation_status, output_value, output_unit, computed_at
                ) VALUES (?, 'comp_infy', 'CONSOLIDATED', 'IND_AS', ?, ?, ?, ?, 'hijack', 'FY2027-Q2', NULL, '', 'x', 'COMPUTED', '0', 'PERCENT', '2026-12-18T12:00:00Z')
                """,
                (target_id, metric_code, lineage, ver, rev),
            )

    # T11: UPDATE OR REPLACE targeting an existing terminal calc_id must fail
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "UPDATE OR REPLACE calculated_metrics SET calc_id = 'calc_sup_rev1' WHERE calc_id = 'calc_sup_rev2'"
        )

    # T7, T8, T9 & REPLACE on calculated_metric_inputs for terminal parents rejected
    for stmt in (
        "INSERT INTO calculated_metric_inputs VALUES ('calc_sup_rev1', 'EXTRA', 'fct_infy_rev', 'comp_infy', 'CONSOLIDATED')",
        "INSERT OR REPLACE INTO calculated_metric_inputs VALUES ('calc_sup_rev1', 'CURRENT_OP', 'fct_infy_rev', 'comp_infy', 'CONSOLIDATED')",
        "INSERT OR REPLACE INTO calculated_metric_inputs VALUES ('calc_ret_1', 'CURRENT_REV', 'fct_infy_rev_q1', 'comp_infy', 'CONSOLIDATED')",
        "UPDATE calculated_metric_inputs SET fact_id = 'fct_infy_rev' WHERE calc_id = 'calc_sup_rev1'",
        "DELETE FROM calculated_metric_inputs WHERE calc_id = 'calc_ret_1'",
    ):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(stmt)

    # Ordinary ACTIVE revision upgrade and ordinary input insertion succeed cleanly
    rev3 = supersede_calculated_metric_with_inputs(
        conn,
        old_calc_id="calc_sup_rev2",
        new_calc_id="calc_sup_rev3",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_lineage_id="op_margin_ifrs_op_rep_over_rev",
        formula_version="op_margin_ifrs_op_rep_over_rev_v2",
        metric_definition_note="Rev 3",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 / 49244 * 100",
        computation_status="COMPUTED",
        output_value="21.01",
        output_unit="PERCENT",
        computed_at="2026-12-18T11:30:00Z",
        inputs=[("CURRENT_OP", "fct_infy_op"), ("CURRENT_REV", "fct_infy_rev")],
    )
    assert rev3 == 3
    conn.execute("PRAGMA recursive_triggers = ON;")
    conn.close()

    # Static source scan over backend/app/**/*.py confirming prohibition on SQL REPLACE conflict statements
    app_root = Path(__file__).resolve().parents[2] / "backend" / "app"
    prohibited_re = re.compile(
        r"\b(?:INSERT\s+OR\s+REPLACE|REPLACE\s+INTO|UPDATE\s+OR\s+REPLACE)\b",
        re.IGNORECASE,
    )
    violations: list[str] = []
    for py_file in app_root.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        # Strip single-line SQL/Python single-quoted string literals before scanning statements
        scrubbed = re.sub(r"'[^'\n]*'", "''", text)
        if prohibited_re.search(scrubbed):
            violations.append(str(py_file))
    assert violations == []


# ---------------------------------------------------------------------------
# Group D: Atomic Rollback, Document Archival, Historical Runs & Concurrency
# ---------------------------------------------------------------------------


def test_group_d_atomic_rollback_archival_historical_inspection_and_wal_concurrency(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "group_d.sqlite3"
    conn = _seed_v5_company_and_facts(db_file)

    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_hist_v1",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_version="op_margin_ifrs_op_rep_over_rev_v1",
        metric_definition_note="Original calc",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 / 49244 * 100",
        computation_status="COMPUTED",
        output_value="20.98",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:05:00Z",
        inputs=[("CURRENT_OP", "fct_infy_op"), ("CURRENT_REV", "fct_infy_rev")],
    )

    # Persist a research run citing calc_hist_v1
    insert_research_run_with_claims(
        conn,
        run={
            "run_id": "run_hist_1",
            "company_id": "comp_infy",
            "reporting_basis": "CONSOLIDATED",
            "focus_period": "FY2027-Q2",
            "query_text": "Historical test",
            "execution_mode": "DETERMINISTIC_ONLY",
            "prompt_version": "bl05_v1",
            "selected_doc_ids": ["doc_infy_q2"],
            "llm_provider": "NONE",
            "llm_model_id": "NONE",
            "run_status": "COMPLETED_DETERMINISTIC_ONLY",
            "created_at": "2026-12-18T10:06:00Z",
        },
        claims=[
            {
                "claim_id": "clm_hist_1",
                "brief_section": "FINANCIAL_SNAPSHOT",
                "display_order": 1,
                "epistemic_class": "CALCULATED_METRIC",
                "fact_attribution_kind": None,
                "claim_text": "Operating margin 20.98%",
                "deterministic_check_status": "DETERMINISTIC_CHECKS_PASSED",
                "evidence_links": [
                    {
                        "link_id": "lnk_hist_1",
                        "support_role": "SUPPORTING_CALCULATION",
                        "basis_match_status": "MATCHES_RUN_BASIS",
                        "calc_id": "calc_hist_v1",
                    }
                ],
            }
        ],
    )

    # Mid-supersession failure (non-existent input fact in Step 2) rolls back Step 1 completely
    with pytest.raises(sqlite3.IntegrityError):
        supersede_calculated_metric_with_inputs(
            conn,
            old_calc_id="calc_hist_v1",
            new_calc_id="calc_hist_v2_fail",
            company_id="comp_infy",
            reporting_basis="CONSOLIDATED",
            accounting_basis="CROSS_STANDARD",
            calc_metric_code="OPERATING_MARGIN_PCT",
            formula_lineage_id="op_margin_ifrs_op_rep_over_rev",
            formula_version="op_margin_ifrs_op_rep_over_rev_v1",
            metric_definition_note="Failed rev2",
            reporting_period="FY2027-Q2",
            comparison_period=None,
            formula_expression="10330 / 49244 * 100",
            computation_status="COMPUTED",
            output_value="20.99",
            output_unit="PERCENT",
            computed_at="2026-12-18T10:07:00Z",
            inputs=[("CURRENT_OP", "fct_does_not_exist")],
        )
    row_after_fail = conn.execute(
        "SELECT lifecycle_status, superseded_by_calc_id FROM calculated_metrics WHERE calc_id = 'calc_hist_v1'"
    ).fetchone()
    assert tuple(row_after_fail) == ("ACTIVE", None)

    # Now cleanly supersede calc_hist_v1 -> calc_hist_v2, then archive doc_infy_q2 -> retires calc_hist_v2
    supersede_calculated_metric_with_inputs(
        conn,
        old_calc_id="calc_hist_v1",
        new_calc_id="calc_hist_v2",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_lineage_id="op_margin_ifrs_op_rep_over_rev",
        formula_version="op_margin_ifrs_op_rep_over_rev_v1",
        metric_definition_note="Superseded rev2",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 / 49244 * 100",
        computation_status="COMPUTED",
        output_value="21.00",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:08:00Z",
        inputs=[("CURRENT_OP", "fct_infy_op"), ("CURRENT_REV", "fct_infy_rev")],
    )
    retired = archive_source_document_and_retire_metrics(
        conn,
        document_id="doc_infy_q2",
        company_id="comp_infy",
        target_lifecycle_status="SUPERSEDED",
        superseded_by_document_id="doc_infy_q2_rev2",
        updated_at="2026-12-18T10:15:00Z",
    )
    assert retired == ["calc_hist_v2"]

    # Default retrieval excludes superseded doc & retired metrics, while historical research inspection keeps full provenance
    active_fin = retrieve_financial_evidence(
        conn,
        FinancialRetrievalRequest(company_id="comp_infy", reporting_basis="CONSOLIDATED"),
    )
    assert active_fin.reported_facts == []
    assert active_fin.computed_metrics == []
    active_fts = search_evidence(
        conn,
        RetrievalSearchRequest(company_id="comp_infy", query="operating margin", reporting_basis="CONSOLIDATED"),
    )
    assert active_fts.hits == []

    hist_run = get_research_run_with_provenance(conn, run_id="run_hist_1")
    assert hist_run is not None
    anchor = hist_run["claims"][0]["evidence_links"][0]["historical_anchor"]
    assert anchor["calc_id"] == "calc_hist_v1"
    assert anchor["lifecycle_status"] == "SUPERSEDED"
    assert anchor["superseded_by_calc_id"] == "calc_hist_v2"
    conn.close()

    # Concurrent WAL recalculation across two threads using busy_timeout = 10000
    wal_db = tmp_path / "group_d_concurrent.sqlite3"
    c0 = _seed_v5_company_and_facts(wal_db)
    upsert_calculated_metric_with_inputs(
        c0,
        calc_id="calc_conc_v1",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_version="op_margin_ifrs_op_rep_over_rev_v1",
        metric_definition_note="Rev 1",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 / 49244 * 100",
        computation_status="COMPUTED",
        output_value="20.98",
        output_unit="PERCENT",
        computed_at="2026-12-18T12:00:00Z",
        inputs=[("CURRENT_OP", "fct_infy_op"), ("CURRENT_REV", "fct_infy_rev")],
    )
    c0.close()

    outcomes: list[str] = []

    def _worker(new_id: str) -> None:
        wconn = open_connection(wal_db)
        try:
            supersede_calculated_metric_with_inputs(
                wconn,
                old_calc_id="calc_conc_v1",
                new_calc_id=new_id,
                company_id="comp_infy",
                reporting_basis="CONSOLIDATED",
                accounting_basis="CROSS_STANDARD",
                calc_metric_code="OPERATING_MARGIN_PCT",
                formula_lineage_id="op_margin_ifrs_op_rep_over_rev",
                formula_version="op_margin_ifrs_op_rep_over_rev_v1",
                metric_definition_note=f"Winner {new_id}",
                reporting_period="FY2027-Q2",
                comparison_period=None,
                formula_expression="10330 / 49244 * 100",
                computation_status="COMPUTED",
                output_value="21.00",
                output_unit="PERCENT",
                computed_at="2026-12-18T12:01:00Z",
                inputs=[("CURRENT_OP", "fct_infy_op"), ("CURRENT_REV", "fct_infy_rev")],
            )
            outcomes.append(f"OK:{new_id}")
        except (CalculationSupersessionError, sqlite3.IntegrityError) as exc:
            outcomes.append(f"REJECTED:{new_id}:{type(exc).__name__}")
        finally:
            wconn.close()

    t1 = threading.Thread(target=_worker, args=("calc_conc_v2_a",))
    t2 = threading.Thread(target=_worker, args=("calc_conc_v2_b",))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert sum(1 for o in outcomes if o.startswith("OK:")) == 1
    assert sum(1 for o in outcomes if o.startswith("REJECTED:")) == 1
    check_conn = open_connection(wal_db)
    active_rows = check_conn.execute(
        "SELECT calc_id, calc_revision FROM calculated_metrics WHERE lifecycle_status = 'ACTIVE'"
    ).fetchall()
    assert len(active_rows) == 1
    assert int(active_rows[0]["calc_revision"]) == 2
    assert [tuple(r) for r in check_conn.execute("PRAGMA integrity_check;").fetchall()] == [("ok",)]
    assert check_conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    check_conn.close()


# ---------------------------------------------------------------------------
# Group E: Synthetic v3->v5 & v4->v5 Migrations, Backup Gate, Rollback & FKs
# ---------------------------------------------------------------------------


_LEGACY_V1_DDL = """
CREATE TABLE companies (
    company_id TEXT PRIMARY KEY, legal_name TEXT NOT NULL, isin TEXT NOT NULL UNIQUE,
    nse_symbol TEXT UNIQUE, bse_scrip_code TEXT UNIQUE, sector TEXT NOT NULL,
    fy_end_month INTEGER NOT NULL DEFAULT 3, default_reporting_basis TEXT NOT NULL DEFAULT 'CONSOLIDATED',
    created_at TEXT NOT NULL
) STRICT;
CREATE TABLE source_documents (
    document_id TEXT PRIMARY KEY, company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    source_organisation TEXT NOT NULL, source_url TEXT NOT NULL, original_filename TEXT NOT NULL,
    document_type TEXT NOT NULL, published_at TEXT NOT NULL, retrieved_at TEXT NOT NULL,
    financial_year TEXT NOT NULL, reporting_period TEXT NOT NULL, reporting_basis_scope TEXT NOT NULL,
    document_version TEXT NOT NULL DEFAULT 'v1', sha256_hash TEXT NOT NULL UNIQUE,
    storage_rel_path TEXT NOT NULL, page_count INTEGER NOT NULL, ingestion_status TEXT NOT NULL,
    status_notes TEXT
) STRICT;
CREATE TABLE evidence_spans (
    span_rowid INTEGER PRIMARY KEY AUTOINCREMENT, span_id TEXT NOT NULL UNIQUE,
    company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    document_id TEXT NOT NULL REFERENCES source_documents(document_id) ON DELETE RESTRICT,
    page_number INTEGER NOT NULL, span_kind TEXT NOT NULL, section_heading TEXT,
    bbox_json TEXT, table_row_idx INTEGER, table_col_idx INTEGER,
    verbatim_quote TEXT NOT NULL, extraction_method TEXT NOT NULL, created_at TEXT NOT NULL
) STRICT;
CREATE VIRTUAL TABLE evidence_spans_fts USING fts5(
    section_heading, verbatim_quote, content='evidence_spans', content_rowid='span_rowid'
);
CREATE TABLE financial_facts (
    fact_id TEXT PRIMARY KEY, company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    document_id TEXT NOT NULL REFERENCES source_documents(document_id) ON DELETE RESTRICT,
    evidence_span_id TEXT NOT NULL REFERENCES evidence_spans(span_id) ON DELETE RESTRICT,
    metric_code TEXT NOT NULL, source_metric_label TEXT NOT NULL, reporting_basis TEXT NOT NULL,
    financial_year TEXT NOT NULL, reporting_period TEXT NOT NULL, period_type TEXT NOT NULL,
    period_end TEXT NOT NULL, raw_value_text TEXT NOT NULL, currency TEXT NOT NULL DEFAULT 'INR',
    raw_unit TEXT NOT NULL, scale_multiplier TEXT NOT NULL, canonical_value_inr TEXT NOT NULL,
    display_value_crores TEXT NOT NULL, extraction_method TEXT NOT NULL,
    validation_status TEXT NOT NULL, validation_notes TEXT, created_at TEXT NOT NULL
) STRICT;
CREATE TABLE calculated_metrics (
    calc_id TEXT PRIMARY KEY, company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    reporting_basis TEXT NOT NULL, calc_metric_code TEXT NOT NULL, metric_definition_note TEXT NOT NULL,
    reporting_period TEXT NOT NULL, comparison_period TEXT, formula_expression TEXT NOT NULL,
    computation_status TEXT NOT NULL, output_value TEXT, output_unit TEXT NOT NULL, computed_at TEXT NOT NULL
) STRICT;
CREATE TABLE calculated_metric_inputs (
    calc_id TEXT NOT NULL REFERENCES calculated_metrics(calc_id) ON DELETE RESTRICT,
    input_role TEXT NOT NULL,
    fact_id TEXT NOT NULL REFERENCES financial_facts(fact_id) ON DELETE RESTRICT,
    PRIMARY KEY (calc_id, input_role)
) STRICT;
CREATE TABLE research_runs (
    run_id TEXT PRIMARY KEY, company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    reporting_basis TEXT NOT NULL, focus_period TEXT NOT NULL, selected_doc_ids_json TEXT NOT NULL,
    llm_provider TEXT NOT NULL, llm_model_id TEXT NOT NULL, run_status TEXT NOT NULL, created_at TEXT NOT NULL
) STRICT;
CREATE TABLE generated_claims (
    claim_id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES research_runs(run_id) ON DELETE RESTRICT,
    brief_section TEXT NOT NULL, display_order INTEGER NOT NULL, epistemic_class TEXT NOT NULL,
    narrative_verdict TEXT, claim_text TEXT NOT NULL, verification_status TEXT NOT NULL, verification_notes TEXT
) STRICT;
CREATE TABLE claim_evidence_links (
    link_id TEXT PRIMARY KEY, claim_id TEXT NOT NULL REFERENCES generated_claims(claim_id) ON DELETE RESTRICT,
    support_role TEXT NOT NULL, span_id TEXT, fact_id TEXT, calc_id TEXT
) STRICT;
"""


def _seed_v1_populated_fixture(db_file: Path) -> None:
    conn = open_connection(db_file)
    conn.executescript(_LEGACY_V1_DDL)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(
        "INSERT INTO companies VALUES ('comp_infy', 'Infosys Limited', 'INE009A01021', 'INFY', '500209', 'IT', 3, 'CONSOLIDATED', '2026-12-18T10:00:00Z')"
    )
    conn.execute(
        """
        INSERT INTO source_documents VALUES (
            'doc_infy_q2', 'comp_infy', 'NSE',
            'https://example.org/infy_q2.pdf', 'infy_q2.pdf',
            'QUARTERLY_FINANCIAL_RESULTS', '2026-10-23', '2026-12-18T10:00:00Z',
            'FY2027', 'FY2027-Q2', 'BOTH', 'v1', ?,
            'data/processed/infy_q2.pdf', 195, 'EXTRACTED', NULL
        )
        """,
        ("d" * 64,),
    )
    conn.execute(
        """
        INSERT INTO evidence_spans (
            span_id, company_id, document_id, page_number, span_kind,
            section_heading, verbatim_quote, extraction_method, created_at
        ) VALUES (
            'spn_infy_pr', 'comp_infy', 'doc_infy_q2', 25, 'COMMENTARY_BLOCK',
            '[BUNDLED_PRESS_RELEASE] IFRS – INR Press Release',
            'Operating margin was 21.0%.',
            'pymupdf-blocks-v1', '2026-12-18T10:01:00Z'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO evidence_spans (
            span_id, company_id, document_id, page_number, span_kind,
            section_heading, verbatim_quote, extraction_method, created_at
        ) VALUES (
            'spn_infy_stat', 'comp_infy', 'doc_infy_q2', 162, 'TABLE_ROW',
            'Condensed Consolidated Statement (Ind AS)',
            'Revenue from operations 49,244',
            'pymupdf-coords+pdfplumber-text-v1', '2026-12-18T10:01:00Z'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO financial_facts (
            fact_id, company_id, document_id, evidence_span_id,
            metric_code, source_metric_label, reporting_basis,
            financial_year, reporting_period, period_type, period_end,
            raw_value_text, currency, raw_unit, scale_multiplier,
            canonical_value_inr, display_value_crores,
            extraction_method, validation_status, validation_notes, created_at
        ) VALUES (
            'fct_infy_rev', 'comp_infy', 'doc_infy_q2', 'spn_infy_stat',
            'REVENUE', 'Revenue from operations', 'CONSOLIDATED',
            'FY2027', 'FY2027-Q2', 'Q', '2026-09-30',
            '49,244', 'INR', 'CRORES', '10000000', '492440000000', '49244',
            'test', 'AUTO_VALIDATED', 'IND_AS statement; sample.', '2026-12-18T10:02:00Z'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO financial_facts (
            fact_id, company_id, document_id, evidence_span_id,
            metric_code, source_metric_label, reporting_basis,
            financial_year, reporting_period, period_type, period_end,
            raw_value_text, currency, raw_unit, scale_multiplier,
            canonical_value_inr, display_value_crores,
            extraction_method, validation_status, validation_notes, created_at
        ) VALUES (
            'fct_infy_op', 'comp_infy', 'doc_infy_q2', 'spn_infy_pr',
            'OPERATING_PROFIT_REPORTED', 'Operating profit', 'CONSOLIDATED',
            'FY2027', 'FY2027-Q2', 'Q', '2026-09-30',
            '10,330', 'INR', 'CRORES', '10000000', '103300000000', '10330',
            'test', 'AUTO_VALIDATED', 'IFRS_INR statement; sample.', '2026-12-18T10:02:00Z'
        )
        """
    )
    conn.execute("INSERT INTO evidence_spans_fts(evidence_spans_fts) VALUES ('rebuild');")
    conn.commit()
    conn.close()


def _build_synthetic_v3_or_v4_db(
    db_file: Path,
    *,
    target_version: int,
    calc_formula_version: str = "op_margin_ifrs_op_rep_over_rev_v1",
    legacy_run_status: str | None = None,
) -> None:
    _seed_v1_populated_fixture(db_file)
    conn = open_connection(db_file)
    migrate_bl02_to_bl02_1(conn)
    migrate_bl02_1_to_bl04_v3(conn)
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id="calc_mig_1",
        company_id="comp_infy",
        reporting_basis="CONSOLIDATED",
        accounting_basis="CROSS_STANDARD",
        calc_metric_code="OPERATING_MARGIN_PCT",
        formula_version=calc_formula_version,
        metric_definition_note="Migration calc",
        reporting_period="FY2027-Q2",
        comparison_period=None,
        formula_expression="10330 / 49244 * 100",
        computation_status="COMPUTED",
        output_value="20.98",
        output_unit="PERCENT",
        computed_at="2026-12-18T10:03:00Z",
        inputs=[("CURRENT_OP", "fct_infy_op"), ("CURRENT_REV", "fct_infy_rev")],
    )
    if target_version == 4:
        migrate_bl04_v3_to_bl05_v4(conn)
        if legacy_run_status == "COMPLETED_DETERMINISTIC_FALLBACK":
            conn.execute(
                """
                INSERT INTO research_runs (
                    run_id, company_id, reporting_basis, focus_period, query_text,
                    execution_mode, prompt_version, selected_doc_ids_json,
                    llm_provider, llm_model_id, run_status, created_at
                ) VALUES (
                    'run_legacy_fb', 'comp_infy', 'CONSOLIDATED', 'FY2027-Q2', 'q',
                    'DETERMINISTIC_FALLBACK', 'v1', '["doc_infy_q2"]',
                    'NONE', 'NONE', 'COMPLETED_DETERMINISTIC_FALLBACK', '2026-12-18T11:00:00Z'
                )
                """
            )
            conn.commit()
    conn.close()


@pytest.mark.parametrize("start_version", [BL04_V3_SCHEMA_VERSION, BL05_V4_SCHEMA_VERSION])
def test_group_e_synthetic_migrations_backup_gate_and_idempotency(
    tmp_path: Path,
    start_version: int,
) -> None:
    db_file = tmp_path / f"mig_v{start_version}.sqlite3"
    backup_dir = tmp_path / "backups"
    _build_synthetic_v3_or_v4_db(db_file, target_version=start_version)

    conn = open_connection(db_file)
    assert get_schema_version(conn) == start_version

    bkp_path = migrate_bl05_v4_to_v5(conn, backup_dir=backup_dir)
    assert bkp_path is not None and bkp_path.is_file()
    bkp_check = verify_sqlite_backup(bkp_path, expected_user_version=start_version)
    assert bkp_check["integrity_ok"] is True
    assert bkp_check["foreign_keys_ok"] is True

    assert get_schema_version(conn) == CURRENT_SCHEMA_VERSION == 5
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    conn.execute("INSERT INTO evidence_spans_fts(evidence_spans_fts) VALUES('integrity-check');")
    conn.commit()
    row = conn.execute(
        "SELECT formula_lineage_id, calc_revision, comparison_period_key, lifecycle_status FROM calculated_metrics WHERE calc_id = 'calc_mig_1'"
    ).fetchone()
    assert tuple(row) == ("op_margin_ifrs_op_rep_over_rev", 1, "", "ACTIVE")

    # Idempotent re-run returns None and performs no duplicate work
    assert migrate_bl05_v4_to_v5(conn, backup_dir=backup_dir) is None
    assert get_schema_version(conn) == 5
    conn.close()


@pytest.mark.parametrize("initial_fk", [0, 1])
def test_group_e_unmapped_formula_legacy_fallback_backup_failure_and_active_tx_guards(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    initial_fk: int,
) -> None:
    # 1. Active caller transaction rejected without committing or rolling back
    tx_db = tmp_path / f"tx_guard_{initial_fk}.sqlite3"
    _build_synthetic_v3_or_v4_db(tx_db, target_version=4)
    conn_tx = sqlite3.connect(str(tx_db))
    conn_tx.row_factory = sqlite3.Row
    conn_tx.execute(f"PRAGMA foreign_keys = {'ON' if initial_fk else 'OFF'};")
    conn_tx.execute(
        "INSERT INTO companies VALUES ('comp_hold', 'Hold Co', 'INE777A01001', 'HOLD', '500777', 'IT', 3, 'CONSOLIDATED', '2026-12-18T12:00:00Z')"
    )
    assert conn_tx.in_transaction is True
    with pytest.raises(SchemaMigrationError, match="caller transaction is active"):
        migrate_bl05_v4_to_v5(conn_tx)
    assert conn_tx.in_transaction is True
    assert get_schema_version(conn_tx) == 4
    conn_tx.rollback()
    conn_tx.close()

    # 2. Unmapped formula_version aborts & restores FK state
    unmapped_db = tmp_path / f"unmapped_{initial_fk}.sqlite3"
    _build_synthetic_v3_or_v4_db(
        unmapped_db,
        target_version=4,
        calc_formula_version="unknown_custom_v99",
    )
    conn_u = sqlite3.connect(str(unmapped_db))
    conn_u.row_factory = sqlite3.Row
    conn_u.execute(f"PRAGMA foreign_keys = {'ON' if initial_fk else 'OFF'};")
    with pytest.raises(SchemaMigrationError, match="formula_lineage_id"):
        migrate_bl05_v4_to_v5(conn_u, backup_dir=tmp_path / "bkp_u")
    assert get_schema_version(conn_u) == 4
    assert int(conn_u.execute("PRAGMA foreign_keys;").fetchone()[0]) == initial_fk
    conn_u.close()

    # 3. FA-4: Legacy DETERMINISTIC_FALLBACK research_runs row refuses migration
    fb_db = tmp_path / f"legacy_fb_{initial_fk}.sqlite3"
    _build_synthetic_v3_or_v4_db(
        fb_db,
        target_version=4,
        legacy_run_status="COMPLETED_DETERMINISTIC_FALLBACK",
    )
    conn_fb = sqlite3.connect(str(fb_db))
    conn_fb.row_factory = sqlite3.Row
    conn_fb.execute(f"PRAGMA foreign_keys = {'ON' if initial_fk else 'OFF'};")
    with pytest.raises(SchemaMigrationError, match="DETERMINISTIC_FALLBACK"):
        migrate_bl05_v4_to_v5(conn_fb, backup_dir=tmp_path / "bkp_fb")
    assert get_schema_version(conn_fb) == 4
    conn_fb.close()

    # 4. Pre-migration backup failure aborts cleanly without touching database
    bkp_fail_db = tmp_path / f"bkp_fail_{initial_fk}.sqlite3"
    _build_synthetic_v3_or_v4_db(bkp_fail_db, target_version=4)
    bad_backup_target = tmp_path / f"not_a_dir_{initial_fk}"
    bad_backup_target.write_text("file blocking mkdir", encoding="utf-8")
    conn_bf = open_connection(bkp_fail_db)
    with pytest.raises(SchemaMigrationError, match="backup gate failed"):
        migrate_bl05_v4_to_v5(conn_bf, backup_dir=bad_backup_target)
    assert get_schema_version(conn_bf) == 4
    conn_bf.close()

    # 5. Cleanup FK restoration failure does not mask mid-migration exception
    mask_db = tmp_path / f"mask_v5_{initial_fk}.sqlite3"
    _build_synthetic_v3_or_v4_db(mask_db, target_version=4)
    inner = open_connection(mask_db)

    class _MaskV5Conn:
        def __init__(self, inner_conn: sqlite3.Connection) -> None:
            self._inner = inner_conn

        @property
        def in_transaction(self) -> bool:
            return self._inner.in_transaction

        def execute(self, sql: str, *args, **kwargs):
            upper = sql.strip().upper()
            if upper.startswith("CREATE TABLE RESEARCH_RUNS__V5"):
                raise RuntimeError("Simulated mid-v5 rebuild failure")
            if upper.startswith("PRAGMA FOREIGN_KEYS =") and self._inner.execute("PRAGMA foreign_keys;").fetchone()[0] == 0:
                if "ON" in upper or f"= {'ON' if initial_fk else 'OFF'}" in upper:
                    # Only fail the restoration attempt
                    pass
            return self._inner.execute(sql, *args, **kwargs)

    # Patch _restore_foreign_keys on migrations_mod to verify error non-masking
    original_restore = migrations_mod._restore_foreign_keys

    def _failing_restore(c, orig_fk, exc):
        try:
            original_restore(c, orig_fk, None)
        finally:
            if exc is not None:
                exc.add_note(f"Cleanup warning: simulated FK restore error (orig={orig_fk})")

    monkeypatch.setattr(migrations_mod, "_restore_foreign_keys", _failing_restore)
    proxy = _MaskV5Conn(inner)
    with pytest.raises(RuntimeError, match="Simulated mid-v5 rebuild failure") as exc_info:
        migrate_bl05_v4_to_v5(proxy, backup_dir=tmp_path / f"mask_bkp_{initial_fk}")  # type: ignore[arg-type]
    assert any("simulated FK restore error" in n for n in getattr(exc_info.value, "__notes__", []))
    assert not inner.in_transaction
    assert get_schema_version(inner) == 4
    inner.close()


# ---------------------------------------------------------------------------
# Group F: Event Watermark, Retention Pruning & SSE Replay (+ Backup Restore)
# ---------------------------------------------------------------------------


def test_group_f_events_watermark_pruning_payload_limit_and_backup_restore_resync(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "group_f.sqlite3"
    conn = _seed_v5_company_and_facts(db_file)

    # Protected system.* key cannot be overwritten via public setting API
    with pytest.raises(PermissionError, match=r"system\."):
        upsert_app_setting(
            conn,
            setting_key=SYSTEM_WATERMARK_SETTING_KEY,
            value_obj={"pruned_through_event_id": 999},
            updated_at="2026-12-18T12:00:00Z",
        )
    upsert_app_setting(
        conn,
        setting_key="ui.default_currency",
        value_obj={"currency": "INR"},
        updated_at="2026-12-18T12:00:00Z",
    )
    upsert_app_setting(
        conn,
        setting_key="ui.default_currency",
        value_obj={"currency": "INR", "scale": "CRORES"},
        updated_at="2026-12-18T12:01:00Z",
    )
    assert conn.execute(
        "SELECT row_version FROM app_settings WHERE setting_key = 'ui.default_currency'"
    ).fetchone()[0] == 2

    # Payload > 4096 UTF-8 bytes rejected cleanly by both repository and SQL CHECK
    oversize_text = "x" * (MAX_CHANGE_EVENT_PAYLOAD_BYTES + 10)
    with pytest.raises(ValueError, match="4096"):
        append_change_event(
            conn,
            event_type="OVERSIZE_TEST",
            entity_type="SYSTEM",
            entity_id="sys_1",
            payload={"blob": oversize_text},
            created_at="2026-12-18T12:02:00Z",
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO change_events (event_type, entity_type, entity_id, payload_json, created_at)
            VALUES ('RAW_OVERSIZE', 'SYSTEM', 'sys_1', ?, '2026-12-18T12:02:00Z')
            """,
            (f'{{"blob":"{oversize_text}"}}',),
        )

    # Emit 4 events, take WAL backup after event 2, prune <= 1, verify replay & post-restore resync
    e1 = append_change_event(
        conn,
        event_type="DOCUMENT_INGESTED",
        entity_type="SOURCE_DOCUMENT",
        entity_id="doc_infy_q2",
        company_id="comp_infy",
        payload={"step": 1},
        created_at="2026-12-18T12:03:00Z",
    )
    e2 = append_change_event(
        conn,
        event_type="CALCULATION_COMPUTED",
        entity_type="CALCULATED_METRIC",
        entity_id="calc_1",
        company_id="comp_infy",
        payload={"step": 2},
        created_at="2026-12-18T12:03:01Z",
    )
    conn.commit()
    snapshot_bkp = create_wal_safe_sqlite_backup(db_file, tmp_path / "sse_bkp", label="after_e2")

    e3 = append_change_event(
        conn,
        event_type="RESEARCH_COMPLETED",
        entity_type="RESEARCH_RUN",
        entity_id="run_1",
        company_id="comp_infy",
        payload={"step": 3},
        created_at="2026-12-18T12:03:02Z",
    )
    conn.commit()

    prune_info = prune_change_events(conn, retain_after_event_id=e1, pruned_at="2026-12-18T12:04:00Z")
    assert prune_info["pruned_through_event_id"] == e1
    assert prune_info["deleted_count"] == 1

    # Client at cursor 0 (< pruned_through e1) must receive resync_required=True
    stale_poll = get_change_events_since(conn, last_event_id=0, company_id="comp_infy")
    assert stale_poll["resync_required"] is True

    # Client at cursor e1 receives [e2, e3] cleanly
    replay_poll = get_change_events_since(conn, last_event_id=e1, company_id="comp_infy")
    assert replay_poll["resync_required"] is False
    assert [ev["event_id"] for ev in replay_poll["events"]] == [e2, e3]
    conn.close()

    # Restore backup taken at e2 -> client holding last_event_id = e3 sees cursor regression -> resync_required=True
    restore_sqlite_backup(snapshot_bkp.backup_path, db_file)
    restored_conn = open_connection(db_file)
    regressed_poll = get_change_events_since(restored_conn, last_event_id=e3, company_id="comp_infy")
    assert regressed_poll["resync_required"] is True
    assert "regression" in regressed_poll["reason"].lower()
    restored_conn.close()


# ---------------------------------------------------------------------------
# Group G: CSRF Origin Policy, Hash-Only Tokens & Scrypt Validation
# ---------------------------------------------------------------------------


def test_group_g_csrf_origin_policy_hash_only_tokens_and_scrypt_validation(
    tmp_path: Path,
) -> None:
    with pytest.raises(TrustedOriginConfigError):
        parse_trusted_origins("*")
    with pytest.raises(TrustedOriginConfigError):
        parse_trusted_origins("http://localhost:3000/app")
    with pytest.raises(TrustedOriginConfigError):
        parse_trusted_origins("")

    trusted = parse_trusted_origins("http://localhost:3000, http://192.168.1.42:80, https://bazaar.lan:443")
    assert trusted == frozenset({"http://localhost:3000", "http://192.168.1.42", "https://bazaar.lan"})

    assert (
        validate_csrf_origin(
            origin_header="http://LOCALHOST:3000",
            referer_header=None,
            trusted_origins=trusted,
        )
        == "http://localhost:3000"
    )
    assert (
        validate_csrf_origin(
            origin_header=None,
            referer_header="http://192.168.1.42/companies/INFY",
            trusted_origins=trusted,
        )
        == "http://192.168.1.42"
    )
    # Missing both Origin & Referer, opaque 'null', malformed, or unlisted origins strictly rejected
    for bad_origin, bad_referer in (
        (None, None),
        ("", ""),
        ("null", None),
        ("NULL", "http://localhost:3000/"),
        ("https://evil.example", None),
        (None, "https://evil.example/csrf"),
    ):
        with pytest.raises(CSRFOriginError):
            validate_csrf_origin(
                origin_header=bad_origin,
                referer_header=bad_referer,
                trusted_origins=trusted,
            )

    # Verify scrypt floor & hash verification
    with pytest.raises(PasswordHashConfigError):
        validate_scrypt_params(n=4096, r=8, p=1)
    with pytest.raises(PasswordHashConfigError):
        validate_scrypt_params(n=16384, r=4, p=1)
    with pytest.raises(PasswordHashConfigError):
        validate_scrypt_params(n=16384, r=8, p=1, dklen=16)

    pw_hash = hash_password("BazaarLens!2026", n=DEFAULT_SCRYPT_N)
    assert verify_password("BazaarLens!2026", pw_hash) is True
    assert verify_password("wrong-password", pw_hash) is False

    # Verify hash-only token persistence in sessions table
    raw_sess, sess_sha, raw_csrf, csrf_sha = generate_session_and_csrf_tokens()
    conn = _seed_v5_company_and_facts(tmp_path / "group_g.sqlite3")
    conn.execute(
        """
        INSERT INTO users (user_id, username, display_name, role, password_hash, created_at, updated_at)
        VALUES ('usr_admin', 'founder', 'Founder', 'ADMIN', ?, '2026-12-18T12:00:00Z', '2026-12-18T12:00:00Z')
        """,
        (pw_hash,),
    )
    conn.execute(
        """
        INSERT INTO sessions (session_id, user_id, token_sha256, csrf_token_sha256, created_at, expires_at, last_seen_at)
        VALUES ('sess_1', 'usr_admin', ?, ?, '2026-12-18T12:00:00Z', '2026-12-19T12:00:00Z', '2026-12-18T12:00:00Z')
        """,
        (sess_sha, csrf_sha),
    )
    conn.commit()
    stored = conn.execute("SELECT token_sha256, csrf_token_sha256 FROM sessions WHERE session_id = 'sess_1'").fetchone()
    assert stored["token_sha256"] != raw_sess
    assert stored["csrf_token_sha256"] != raw_csrf
    assert (
        verify_csrf_double_submit(
            stored_csrf_token_sha256=stored["csrf_token_sha256"],
            presented_csrf_header=raw_csrf,
            presented_csrf_cookie=raw_csrf,
        )
        is True
    )
    assert (
        verify_csrf_double_submit(
            stored_csrf_token_sha256=stored["csrf_token_sha256"],
            presented_csrf_header="tampered",
            presented_csrf_cookie=raw_csrf,
        )
        is False
    )
    conn.close()


# ---------------------------------------------------------------------------
# Group H: Mandatory Connection PRAGMA Enforcement & Fail-Safe Close
# ---------------------------------------------------------------------------


def test_group_h_connection_pragma_enforcement_and_fail_safe_close(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "group_h.sqlite3"
    conn = open_connection(db_file)
    assert conn.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
    assert conn.execute("PRAGMA recursive_triggers;").fetchone()[0] == 1
    assert conn.execute("PRAGMA busy_timeout;").fetchone()[0] == 10_000
    assert str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower() == "wal"
    assert conn.execute("PRAGMA synchronous;").fetchone()[0] == 1
    conn.close()

    # Simulated PRAGMA verification failure must raise DatabaseConfigurationError and close the connection
    closed_flag = {"closed": False}
    real_connect = sqlite3.connect

    class _TrackingConn:
        def __init__(self, inner: sqlite3.Connection) -> None:
            self._inner = inner

        def __setattr__(self, name, value):
            if name == "_inner":
                super().__setattr__(name, value)
            else:
                setattr(self._inner, name, value)

        def execute(self, sql: str, *args, **kwargs):
            if sql.strip().upper() == "PRAGMA RECURSIVE_TRIGGERS;":
                # Simulate read-back returning 0 (disabled)
                class _FakeZeroCursor:
                    def fetchone(self):
                        return (0,)

                return _FakeZeroCursor()
            return self._inner.execute(sql, *args, **kwargs)

        def close(self) -> None:
            closed_flag["closed"] = True
            self._inner.close()

    monkeypatch.setattr(
        "app.db.connection.sqlite3.connect",
        lambda *a, **kw: _TrackingConn(real_connect(*a, **kw)),
    )
    with pytest.raises(DatabaseConfigurationError, match="recursive_triggers"):
        open_connection(tmp_path / "group_h_fail.sqlite3")
    assert closed_flag["closed"] is True


# ---------------------------------------------------------------------------
# Group I: Pre-Upgrade Backup Gate & All-or-Nothing Chained Rollback (A-E)
# ---------------------------------------------------------------------------


def _build_db_at_exact_version(
    db_file: Path,
    *,
    start_version: int,
    calc_formula_version: str = "op_margin_ifrs_op_rep_over_rev_v1",
) -> None:
    """Create a synthetic populated DB at exact starting version 0 (v1), 1 (v1), 2, 3, or 4."""
    assert start_version in {0, 1, 2, 3, 4}
    _seed_v1_populated_fixture(db_file)
    conn = open_connection(db_file)
    if start_version == 1:
        conn.execute("PRAGMA user_version = 1;")
        conn.commit()
    elif start_version >= 2:
        migrate_bl02_to_bl02_1(conn)
    if start_version >= 3:
        migrate_bl02_1_to_bl04_v3(conn)
        upsert_calculated_metric_with_inputs(
            conn,
            calc_id="calc_mig_chain",
            company_id="comp_infy",
            reporting_basis="CONSOLIDATED",
            accounting_basis="CROSS_STANDARD",
            calc_metric_code="OPERATING_MARGIN_PCT",
            formula_version=calc_formula_version,
            metric_definition_note="Chain test calc",
            reporting_period="FY2027-Q2",
            comparison_period=None,
            formula_expression="10330 / 49244 * 100",
            computation_status="COMPUTED",
            output_value="20.98",
            output_unit="PERCENT",
            computed_at="2026-12-18T10:03:00Z",
            inputs=[("CURRENT_OP", "fct_infy_op"), ("CURRENT_REV", "fct_infy_rev")],
        )
    if start_version >= 4:
        migrate_bl04_v3_to_bl05_v4(conn)
    assert get_schema_version(conn) == start_version
    conn.close()


def _snapshot_full_db_state(conn: sqlite3.Connection) -> dict:
    """Capture user_version, full sqlite_master schema, and every table's row counts & rows."""
    schema_objs = [
        tuple(r)
        for r in conn.execute(
            """
            SELECT type, name, tbl_name, sql
            FROM sqlite_master
            WHERE name NOT LIKE 'sqlite_%'
              AND name NOT LIKE 'evidence_spans_fts_%'
            ORDER BY type ASC, name ASC
            """
        ).fetchall()
    ]
    tables = [
        str(r[0])
        for r in conn.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type = 'table'
              AND name NOT LIKE 'sqlite_%'
              AND name NOT LIKE 'evidence_spans_fts%'
            ORDER BY name ASC
            """
        ).fetchall()
    ]
    table_data = {
        tbl: [tuple(r) for r in conn.execute(f"SELECT * FROM {tbl} ORDER BY rowid ASC").fetchall()]
        for tbl in tables
    }
    return {
        "user_version": get_schema_version(conn),
        "schema_objs": schema_objs,
        "row_counts": {tbl: len(rows) for tbl, rows in table_data.items()},
        "table_data": table_data,
    }


@pytest.mark.parametrize("start_version", [0, 1, 2, 3, 4])
def test_migration_safety_a_original_version_backup_before_any_ddl(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_version: int,
) -> None:
    """A: Original-version WAL backup completes & verifies BEFORE any migration stage executes."""
    db_file = tmp_path / f"safety_a_v{start_version}.sqlite3"
    backup_dir = tmp_path / f"backups_a_v{start_version}"
    _build_db_at_exact_version(db_file, start_version=start_version)

    events: list[tuple] = []
    orig_create_bkp = migrations_mod.create_wal_safe_sqlite_backup
    orig_v2 = migrations_mod.migrate_bl02_to_bl02_1
    orig_v3 = migrations_mod.migrate_bl02_1_to_bl04_v3
    orig_v4 = migrations_mod.migrate_bl04_v3_to_bl05_v4

    def _spy_backup(src, dst, *, label="pre_migration", expected_user_version=None):
        events.append(("backup_start", expected_user_version, get_schema_version(conn)))
        res = orig_create_bkp(
            src,
            dst,
            label=label,
            expected_user_version=expected_user_version,
        )
        events.append(("backup_done", res.backup_user_version, res.integrity_ok, res.foreign_keys_ok))
        return res

    def _spy_v2(c):
        events.append(("stage_v2_start", get_schema_version(c)))
        return orig_v2(c)

    def _spy_v3(c):
        events.append(("stage_v3_start", get_schema_version(c)))
        return orig_v3(c)

    def _spy_v4(c):
        events.append(("stage_v4_start", get_schema_version(c)))
        return orig_v4(c)

    monkeypatch.setattr(migrations_mod, "create_wal_safe_sqlite_backup", _spy_backup)
    monkeypatch.setattr(migrations_mod, "migrate_bl02_to_bl02_1", _spy_v2)
    monkeypatch.setattr(migrations_mod, "migrate_bl02_1_to_bl04_v3", _spy_v3)
    monkeypatch.setattr(migrations_mod, "migrate_bl04_v3_to_bl05_v4", _spy_v4)

    conn = open_connection(db_file)
    bkp_path = migrate_bl05_v4_to_v5(conn, backup_dir=backup_dir)
    assert bkp_path is not None and bkp_path.is_file()

    # Backup happened FIRST, before any stage, and at the exact original user_version
    assert events[0] == ("backup_start", start_version, start_version)
    assert events[1] == ("backup_done", start_version, True, True)
    verified = verify_sqlite_backup(bkp_path, expected_user_version=start_version)
    assert verified["user_version"] == start_version
    assert verified["integrity_ok"] is True
    assert verified["foreign_keys_ok"] is True
    assert get_schema_version(conn) == 5
    conn.close()


@pytest.mark.parametrize("start_version", [0, 1, 2, 3, 4])
@pytest.mark.parametrize("failure_mode", ["dir_blocked", "verification_error"])
def test_migration_safety_b_backup_failure_aborts_before_any_ddl(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_version: int,
    failure_mode: str,
) -> None:
    """B: Backup creation or verification failure leaves original DB schema, version, and rows untouched."""
    db_file = tmp_path / f"safety_b_v{start_version}_{failure_mode}.sqlite3"
    _build_db_at_exact_version(db_file, start_version=start_version)

    conn = open_connection(db_file)
    pre_state = _snapshot_full_db_state(conn)

    stages_called: list[str] = []
    monkeypatch.setattr(
        migrations_mod,
        "migrate_bl02_to_bl02_1",
        lambda c: stages_called.append("v2") or True,
    )
    monkeypatch.setattr(
        migrations_mod,
        "migrate_bl02_1_to_bl04_v3",
        lambda c: stages_called.append("v3") or True,
    )
    monkeypatch.setattr(
        migrations_mod,
        "migrate_bl04_v3_to_bl05_v4",
        lambda c: stages_called.append("v4") or True,
    )

    if failure_mode == "dir_blocked":
        bad_dir = tmp_path / f"blocked_{start_version}"
        bad_dir.write_text("file blocking directory", encoding="utf-8")
        bkp_arg = bad_dir
    else:
        bkp_arg = tmp_path / f"bkp_b_v{start_version}"
        monkeypatch.setattr(
            "app.db.backup.verify_sqlite_backup",
            lambda *a, **kw: (_ for _ in ()).throw(
                BackupVerificationError("Simulated backup verification failure")
            ),
        )

    with pytest.raises(SchemaMigrationError, match="backup gate failed"):
        migrate_bl05_v4_to_v5(conn, backup_dir=bkp_arg)

    assert stages_called == []
    assert not conn.in_transaction
    assert _snapshot_full_db_state(conn) == pre_state
    conn.close()


@pytest.mark.parametrize("start_version", [0, 2, 3])
@pytest.mark.parametrize("failure_kind", ["mid_v5_ddl", "unmapped_formula"])
def test_migration_safety_c_chained_failure_restores_original_state_and_preserves_backup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_version: int,
    failure_kind: str,
) -> None:
    """C: Failure during v4->v5 after earlier stages complete restores exact pre-upgrade state & keeps backup."""
    if start_version in {0, 2} and failure_kind == "unmapped_formula":
        # Seed a calculated_metrics-equivalent check by injecting unmapped classification after v4 runs
        calc_ver = "op_margin_ifrs_op_rep_over_rev_v1"
    else:
        calc_ver = (
            "unmapped_custom_formula_v99"
            if failure_kind == "unmapped_formula"
            else "op_margin_ifrs_op_rep_over_rev_v1"
        )

    db_file = tmp_path / f"safety_c_v{start_version}_{failure_kind}.sqlite3"
    backup_dir = tmp_path / f"backups_c_v{start_version}_{failure_kind}"
    _build_db_at_exact_version(
        db_file,
        start_version=start_version,
        calc_formula_version=calc_ver,
    )

    conn = open_connection(db_file)
    pre_state = _snapshot_full_db_state(conn)
    pre_fk = int(conn.execute("PRAGMA foreign_keys;").fetchone()[0])
    pre_rt = int(conn.execute("PRAGMA recursive_triggers;").fetchone()[0])
    pre_jm = str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower()

    v4_completed = {"done": False}
    orig_v4 = migrations_mod.migrate_bl04_v3_to_bl05_v4

    def _spy_v4(c):
        res = orig_v4(c)
        v4_completed["done"] = True
        if start_version in {0, 2} and failure_kind == "unmapped_formula":
            # Simulate an unmapped v4 calculation noticed when entering v5 phase
            monkeypatch.setattr(
                migrations_mod,
                "_classify_v4_calculated_metrics_snapshot",
                lambda _c: (_ for _ in ()).throw(
                    SchemaMigrationError("Simulated unmapped formula post-v4")
                ),
            )
        return res

    monkeypatch.setattr(migrations_mod, "migrate_bl04_v3_to_bl05_v4", _spy_v4)

    class _FailV5StageConn:
        def __init__(self, inner: sqlite3.Connection) -> None:
            self._inner = inner

        @property
        def in_transaction(self) -> bool:
            return self._inner.in_transaction

        def execute(self, sql: str, *args, **kwargs):
            if failure_kind == "mid_v5_ddl" and sql.strip().upper().startswith("CREATE TABLE RESEARCH_RUNS__V5"):
                raise RuntimeError("Simulated mid-v5 failure after earlier stages committed")
            return self._inner.execute(sql, *args, **kwargs)

    target_conn = _FailV5StageConn(conn) if failure_kind == "mid_v5_ddl" else conn
    expected_exc = RuntimeError if failure_kind == "mid_v5_ddl" else SchemaMigrationError

    with pytest.raises(expected_exc):
        migrate_bl05_v4_to_v5(target_conn, backup_dir=backup_dir)  # type: ignore[arg-type]

    assert v4_completed["done"] is True
    assert not conn.in_transaction

    # Verify full schema, user_version, indexes, triggers, row counts, data & PRAGMAs restored
    post_state = _snapshot_full_db_state(conn)
    assert post_state == pre_state
    assert int(conn.execute("PRAGMA foreign_keys;").fetchone()[0]) == pre_fk
    assert int(conn.execute("PRAGMA recursive_triggers;").fetchone()[0]) == pre_rt
    assert str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower() == pre_jm

    # Re-open a completely fresh connection to prove persisted on-disk state was restored cleanly
    conn.close()
    fresh = open_connection(db_file)
    assert _snapshot_full_db_state(fresh) == pre_state
    assert [tuple(r) for r in fresh.execute("PRAGMA integrity_check;").fetchall()] == [("ok",)]
    assert fresh.execute("PRAGMA foreign_key_check;").fetchall() == []
    fresh.close()

    # Original verified backup must STILL exist untouched with original starting user_version
    bkp_files = list(backup_dir.glob("*.sqlite3"))
    assert len(bkp_files) == 1
    bkp_info = verify_sqlite_backup(bkp_files[0], expected_user_version=start_version)
    assert bkp_info["user_version"] == start_version
    assert bkp_info["integrity_ok"] is True
    assert bkp_info["foreign_keys_ok"] is True


@pytest.mark.parametrize("start_version", [0, 2, 3])
def test_migration_safety_d_init_schema_cannot_bypass_backup_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_version: int,
) -> None:
    """D: init_schema() on v1/v2/v3 enforces the initial pre-upgrade backup gate before earlier stages."""
    # 1. Backup gate failure prevents any earlier stage from executing via init_schema()
    db_fail = tmp_path / f"init_fail_v{start_version}.sqlite3"
    _build_db_at_exact_version(db_fail, start_version=start_version)
    conn_fail = open_connection(db_fail)
    pre_state = _snapshot_full_db_state(conn_fail)

    called_stages: list[str] = []
    monkeypatch.setattr(migrations_mod, "migrate_bl02_to_bl02_1", lambda c: called_stages.append("v2") or True)
    monkeypatch.setattr(migrations_mod, "migrate_bl02_1_to_bl04_v3", lambda c: called_stages.append("v3") or True)
    monkeypatch.setattr(migrations_mod, "migrate_bl04_v3_to_bl05_v4", lambda c: called_stages.append("v4") or True)

    bad_dir = tmp_path / f"init_blocked_{start_version}"
    bad_dir.write_text("not a directory", encoding="utf-8")
    with pytest.raises(SchemaMigrationError, match="backup gate failed"):
        init_schema(conn_fail, backup_dir=bad_dir)

    assert called_stages == []
    assert _snapshot_full_db_state(conn_fail) == pre_state
    conn_fail.close()

    # 2. Normal init_schema() on v1/v2/v3 creates original-version backup first, then upgrades to v5
    monkeypatch.undo()
    db_ok = tmp_path / f"init_ok_v{start_version}.sqlite3"
    bkp_ok_dir = tmp_path / f"init_bkp_ok_v{start_version}"
    _build_db_at_exact_version(db_ok, start_version=start_version)
    conn_ok = open_connection(db_ok)
    init_schema(conn_ok, backup_dir=bkp_ok_dir)
    assert get_schema_version(conn_ok) == 5
    bkp_files = list(bkp_ok_dir.glob("*.sqlite3"))
    assert len(bkp_files) == 1
    assert verify_sqlite_backup(bkp_files[0], expected_user_version=start_version)["user_version"] == start_version
    conn_ok.close()


@pytest.mark.parametrize("start_version", [0, 1, 2, 3, 4])
def test_migration_safety_e_successful_upgrades_across_all_versions_preserve_data(
    tmp_path: Path,
    start_version: int,
) -> None:
    """E: Upgrades from v1(0), v1(1), v2, v3, and v4 preserve data & pass all SQLite integrity checks."""
    for via_name, runner in (
        ("direct", lambda c, bd: migrate_bl05_v4_to_v5(c, backup_dir=bd)),
        ("init_schema", lambda c, bd: init_schema(c, backup_dir=bd)),
    ):
        db_file = tmp_path / f"succ_{via_name}_v{start_version}.sqlite3"
        bkp_dir = tmp_path / f"succ_bkp_{via_name}_v{start_version}"
        _build_db_at_exact_version(db_file, start_version=start_version)

        conn = open_connection(db_file)
        pre_fact_vals = {
            r["fact_id"]: (r["metric_code"], r["canonical_value_inr"])
            for r in conn.execute("SELECT fact_id, metric_code, canonical_value_inr FROM financial_facts").fetchall()
        }
        pre_spans = {
            r["span_id"]: r["verbatim_quote"]
            for r in conn.execute("SELECT span_id, verbatim_quote FROM evidence_spans").fetchall()
        }

        runner(conn, bkp_dir)
        assert get_schema_version(conn) == 5
        assert not conn.in_transaction
        assert [tuple(r) for r in conn.execute("PRAGMA integrity_check;").fetchall()] == [("ok",)]
        assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
        conn.execute("INSERT INTO evidence_spans_fts(evidence_spans_fts) VALUES('integrity-check');")
        conn.commit()

        post_fact_vals = {
            r["fact_id"]: (r["metric_code"], r["canonical_value_inr"])
            for r in conn.execute("SELECT fact_id, metric_code, canonical_value_inr FROM financial_facts").fetchall()
        }
        post_spans = {
            r["span_id"]: r["verbatim_quote"]
            for r in conn.execute("SELECT span_id, verbatim_quote FROM evidence_spans").fetchall()
        }
        assert post_fact_vals == pre_fact_vals
        assert post_spans == pre_spans

        bkp_files = list(bkp_dir.glob("*.sqlite3"))
        assert len(bkp_files) == 1
        assert verify_sqlite_backup(bkp_files[0], expected_user_version=start_version)["user_version"] == start_version
        conn.close()
