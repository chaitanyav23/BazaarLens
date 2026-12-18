# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Regression tests for R1 / FA-1 corrective fixes (DEF-01, DEF-04, DEF-06)."""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

import pymupdf
import pytest

from app.core.section_classification import BundledSectionRole, DocumentType
from app.db.connection import init_schema, open_connection
from app.db.repository import (
    CalculatedMetricReferencedError,
    insert_classified_evidence_span,
    insert_company,
    insert_financial_fact_with_unit_normalisation,
    insert_research_run_with_claims,
    insert_source_document,
    upsert_calculated_metric_with_inputs,
)
from app.engine.formulas import compute_company_metrics
from app.engine.models import ComputationStatus
from app.engine.selector import load_fact_candidates, resolve_series
from app.engine.service import run_financial_engine_for_company
from app.extraction.pipeline import ingest_and_extract_infosys_document
from app.ingestion.manifest import (
    INFOSYS_COMPANY_ID,
    ManifestDocument,
    compute_file_sha256,
)


def _seed_infosys_operating_margin_facts(conn: sqlite3.Connection) -> None:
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
        document_id="doc_infy_q2",
        company_id=INFOSYS_COMPANY_ID,
        source_organisation="NSE",
        source_url="https://example.org/infy_q2.pdf",
        original_filename="infy_q2.pdf",
        document_type="QUARTERLY_FINANCIAL_RESULTS",
        published_at="2026-10-23",
        retrieved_at="2026-12-18T10:00:00Z",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        reporting_basis_scope="BOTH",
        sha256_hash="c" * 64,
        storage_rel_path="data/processed/infy_q2.pdf",
        page_count=195,
        ingestion_status="EXTRACTED",
    )
    insert_classified_evidence_span(
        conn,
        span_id="spn_rev",
        company_id=INFOSYS_COMPANY_ID,
        document_id="doc_infy_q2",
        page_number=162,
        span_kind="TABLE_ROW",
        section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
        section_heading="Condensed Consolidated Statement of Profit and Loss (Ind AS)",
        verbatim_quote="Revenue from operations 40,000",
        extraction_method="test",
        created_at="2026-12-18T10:00:00Z",
    )
    insert_classified_evidence_span(
        conn,
        span_id="spn_op",
        company_id=INFOSYS_COMPANY_ID,
        document_id="doc_infy_q2",
        page_number=85,
        span_kind="TABLE_ROW",
        section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
        section_heading="Consolidated Statement of Comprehensive Income (IFRS - INR)",
        verbatim_quote="Operating profit 8,000",
        extraction_method="test",
        created_at="2026-12-18T10:00:00Z",
    )
    insert_financial_fact_with_unit_normalisation(
        conn,
        fact_id="fct_rev",
        company_id=INFOSYS_COMPANY_ID,
        document_id="doc_infy_q2",
        evidence_span_id="spn_rev",
        metric_code="REVENUE",
        source_metric_label="Revenue from operations",
        accounting_standard="IND_AS",
        reporting_basis="CONSOLIDATED",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        period_type="Q",
        period_end="2026-09-30",
        raw_value_text="40,000",
        raw_unit="CRORES",
        extraction_method="test",
        validation_status="AUTO_VALIDATED",
        created_at="2026-12-18T10:00:00Z",
    )
    insert_financial_fact_with_unit_normalisation(
        conn,
        fact_id="fct_op",
        company_id=INFOSYS_COMPANY_ID,
        document_id="doc_infy_q2",
        evidence_span_id="spn_op",
        metric_code="OPERATING_PROFIT_REPORTED",
        source_metric_label="Operating profit",
        accounting_standard="IFRS_INR",
        reporting_basis="CONSOLIDATED",
        financial_year="FY2027",
        reporting_period="FY2027-Q2",
        period_type="Q",
        period_end="2026-09-30",
        raw_value_text="8,000",
        raw_unit="CRORES",
        extraction_method="test",
        validation_status="AUTO_VALIDATED",
        created_at="2026-12-18T10:00:00Z",
    )
    conn.commit()


def test_def01_referenced_calc_metric_allows_idempotent_rerun_and_blocks_mutation(
    tmp_path: Path,
) -> None:
    conn = open_connection(tmp_path / "def01.sqlite3")
    init_schema(conn)
    _seed_infosys_operating_margin_facts(conn)

    first = run_financial_engine_for_company(
        conn,
        company_id=INFOSYS_COMPANY_ID,
        computed_at="2026-12-18T11:00:00Z",
    )
    margin_spec = next(
        m
        for m in first.calculated_metrics
        if m.calc_metric_code == "OPERATING_MARGIN_PCT"
        and m.computation_status == ComputationStatus.COMPUTED
    )

    insert_research_run_with_claims(
        conn,
        run={
            "run_id": "run_ref_1",
            "company_id": INFOSYS_COMPANY_ID,
            "reporting_basis": "CONSOLIDATED",
            "focus_period": "FY2027-Q2",
            "query_text": "Operating margin check",
            "execution_mode": "DETERMINISTIC_ONLY",
            "prompt_version": "det-v1",
            "selected_doc_ids": ["doc_infy_q2"],
            "llm_provider": "none",
            "llm_model_id": "deterministic",
            "run_status": "COMPLETED_DETERMINISTIC_ONLY",
            "created_at": "2026-12-18T11:05:00Z",
        },
        claims=[
            {
                "claim_id": "clm_ref_1",
                "brief_section": "FINANCIAL_SNAPSHOT",
                "display_order": 1,
                "epistemic_class": "CALCULATED_METRIC",
                "claim_text": "Operating margin was 20.00%.",
                "deterministic_check_status": "DETERMINISTIC_CHECKS_PASSED",
                "evidence_links": [
                    {
                        "link_id": "lnk_ref_1",
                        "support_role": "SUPPORTING_CALCULATION",
                        "basis_match_status": "MATCHES_RUN_BASIS",
                        "calc_id": margin_spec.calc_id,
                    }
                ],
            }
        ],
    )

    # 1. Re-running the financial engine idempotently must NOT fail ON DELETE RESTRICT
    second = run_financial_engine_for_company(
        conn,
        company_id=INFOSYS_COMPANY_ID,
        computed_at="2026-12-18T12:00:00Z",
    )
    assert second.metrics_computed == first.metrics_computed
    assert conn.execute(
        "SELECT computed_at, output_value FROM calculated_metrics WHERE calc_id = ?",
        (margin_spec.calc_id,),
    ).fetchone()[:] == ("2026-12-18T12:00:00Z", "20.00")
    assert conn.execute(
        "SELECT COUNT(*) FROM claim_evidence_links WHERE calc_id = ?",
        (margin_spec.calc_id,),
    ).fetchone()[0] == 1
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []

    # 2. Attempting to overwrite a referenced calculation with different output or inputs must fail explicitly
    with pytest.raises(CalculatedMetricReferencedError, match="claim_evidence_links"):
        upsert_calculated_metric_with_inputs(
            conn,
            calc_id=margin_spec.calc_id,
            company_id=margin_spec.company_id,
            reporting_basis=margin_spec.reporting_basis,
            accounting_basis=margin_spec.accounting_basis.value,
            calc_metric_code=margin_spec.calc_metric_code,
            formula_version=margin_spec.formula_version,
            metric_definition_note=margin_spec.metric_definition_note,
            reporting_period=margin_spec.reporting_period,
            comparison_period=margin_spec.comparison_period,
            formula_expression=margin_spec.formula_expression,
            computation_status=margin_spec.computation_status.value,
            output_value="99.99",
            output_unit=margin_spec.output_unit,
            computed_at="2026-12-18T13:00:00Z",
            inputs=list(margin_spec.inputs),
        )

    with pytest.raises(CalculatedMetricReferencedError, match="claim_evidence_links"):
        upsert_calculated_metric_with_inputs(
            conn,
            calc_id=margin_spec.calc_id,
            company_id=margin_spec.company_id,
            reporting_basis=margin_spec.reporting_basis,
            accounting_basis=margin_spec.accounting_basis.value,
            calc_metric_code=margin_spec.calc_metric_code,
            formula_version=margin_spec.formula_version,
            metric_definition_note=margin_spec.metric_definition_note,
            reporting_period=margin_spec.reporting_period,
            comparison_period=margin_spec.comparison_period,
            formula_expression=margin_spec.formula_expression,
            computation_status=margin_spec.computation_status.value,
            output_value=margin_spec.output_value,
            output_unit=margin_spec.output_unit,
            computed_at="2026-12-18T13:00:00Z",
            inputs=[("CURRENT_OPERATING_PROFIT_REPORTED", "fct_op")],
        )

    # Referenced metric and its inputs remain intact
    assert (
        conn.execute(
            "SELECT output_value FROM calculated_metrics WHERE calc_id = ?",
            (margin_spec.calc_id,),
        ).fetchone()[0]
        == "20.00"
    )
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM calculated_metric_inputs WHERE calc_id = ?",
            (margin_spec.calc_id,),
        ).fetchone()[0]
        == len(margin_spec.inputs)
    )

    # 3. Unreferenced metrics still update cleanly in place
    unreferenced = next(
        m for m in first.calculated_metrics if m.calc_id != margin_spec.calc_id
    )
    upsert_calculated_metric_with_inputs(
        conn,
        calc_id=unreferenced.calc_id,
        company_id=unreferenced.company_id,
        reporting_basis=unreferenced.reporting_basis,
        accounting_basis=unreferenced.accounting_basis.value,
        calc_metric_code=unreferenced.calc_metric_code,
        formula_version=unreferenced.formula_version,
        metric_definition_note="Updated unreferenced note",
        reporting_period=unreferenced.reporting_period,
        comparison_period=unreferenced.comparison_period,
        formula_expression=unreferenced.formula_expression,
        computation_status=unreferenced.computation_status.value,
        output_value=unreferenced.output_value,
        output_unit=unreferenced.output_unit,
        computed_at="2026-12-18T14:00:00Z",
        inputs=list(unreferenced.inputs),
    )
    assert (
        conn.execute(
            "SELECT metric_definition_note FROM calculated_metrics WHERE calc_id = ?",
            (unreferenced.calc_id,),
        ).fetchone()[0]
        == "Updated unreferenced note"
    )

    # 4. Direct caller atomicity (standalone tx): FK failure on 2nd input must roll back parent UPDATE
    with pytest.raises(sqlite3.IntegrityError):
        upsert_calculated_metric_with_inputs(
            conn,
            calc_id=unreferenced.calc_id,
            company_id=unreferenced.company_id,
            reporting_basis=unreferenced.reporting_basis,
            accounting_basis=unreferenced.accounting_basis.value,
            calc_metric_code=unreferenced.calc_metric_code,
            formula_version=unreferenced.formula_version,
            metric_definition_note="Corrupted partial note",
            reporting_period=unreferenced.reporting_period,
            comparison_period=unreferenced.comparison_period,
            formula_expression=unreferenced.formula_expression,
            computation_status=unreferenced.computation_status.value,
            output_value=unreferenced.output_value,
            output_unit=unreferenced.output_unit,
            computed_at="2026-12-18T15:00:00Z",
            inputs=[
                list(unreferenced.inputs)[0],
                ("BROKEN_SECOND_INPUT", "fct_does_not_exist"),
            ],
        )

    assert not conn.in_transaction
    assert (
        conn.execute(
            "SELECT metric_definition_note FROM calculated_metrics WHERE calc_id = ?",
            (unreferenced.calc_id,),
        ).fetchone()[0]
        == "Updated unreferenced note"
    )
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM calculated_metric_inputs WHERE calc_id = ?",
            (unreferenced.calc_id,),
        ).fetchone()[0]
        == len(unreferenced.inputs)
    )

    # 5. Direct caller atomicity inside active caller tx: SAVEPOINT rollback preserves caller work
    conn.execute("BEGIN;")
    insert_company(
        conn,
        company_id="comp_direct_savepoint",
        legal_name="Direct Caller Savepoint Corp",
        isin="INE777Z01077",
        nse_symbol="DCSP",
        bse_scrip_code="577777",
        sector="Technology",
        created_at="2026-12-18T15:05:00Z",
    )
    with pytest.raises(sqlite3.IntegrityError):
        upsert_calculated_metric_with_inputs(
            conn,
            calc_id=unreferenced.calc_id,
            company_id=unreferenced.company_id,
            reporting_basis=unreferenced.reporting_basis,
            accounting_basis=unreferenced.accounting_basis.value,
            calc_metric_code=unreferenced.calc_metric_code,
            formula_version=unreferenced.formula_version,
            metric_definition_note="Corrupted nested note",
            reporting_period=unreferenced.reporting_period,
            comparison_period=unreferenced.comparison_period,
            formula_expression=unreferenced.formula_expression,
            computation_status=unreferenced.computation_status.value,
            output_value=unreferenced.output_value,
            output_unit=unreferenced.output_unit,
            computed_at="2026-12-18T15:10:00Z",
            inputs=[
                list(unreferenced.inputs)[0],
                ("BROKEN_SECOND_INPUT", "fct_does_not_exist"),
            ],
        )

    assert conn.in_transaction
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM companies WHERE company_id = 'comp_direct_savepoint'"
        ).fetchone()[0]
        == 1
    )
    assert (
        conn.execute(
            "SELECT metric_definition_note FROM calculated_metrics WHERE calc_id = ?",
            (unreferenced.calc_id,),
        ).fetchone()[0]
        == "Updated unreferenced note"
    )
    conn.rollback()
    conn.close()


def test_def04_open_connection_busy_timeout_and_concurrent_writes(tmp_path: Path) -> None:
    db_file = tmp_path / "busy.sqlite3"
    conn1 = open_connection(db_file)
    try:
        assert conn1.execute("PRAGMA busy_timeout;").fetchone()[0] == 10_000
        init_schema(conn1)
        conn1.execute("CREATE TABLE lock_probe (id TEXT PRIMARY KEY) STRICT;")
        conn1.commit()
    finally:
        conn1.close()

    conn_custom = open_connection(db_file, busy_timeout_ms=2500)
    try:
        assert conn_custom.execute("PRAGMA busy_timeout;").fetchone()[0] == 2500
    finally:
        conn_custom.close()

    with pytest.raises(ValueError, match="busy_timeout_ms"):
        open_connection(db_file, busy_timeout_ms=-1)
    with pytest.raises(ValueError, match="busy_timeout_ms"):
        open_connection(db_file, busy_timeout_ms=True)  # type: ignore[arg-type]

    writer_b = open_connection(db_file, busy_timeout_ms=5000)
    errors: list[BaseException] = []
    lock_acquired = threading.Event()

    def _hold_write_briefly() -> None:
        writer_a = open_connection(db_file, busy_timeout_ms=5000)
        try:
            writer_a.execute("BEGIN IMMEDIATE;")
            writer_a.execute("INSERT INTO lock_probe VALUES ('from_a');")
            lock_acquired.set()
            time.sleep(0.15)
            writer_a.execute("COMMIT;")
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)
            lock_acquired.set()
        finally:
            writer_a.close()

    t = threading.Thread(target=_hold_write_briefly)
    t.start()
    assert lock_acquired.wait(timeout=2.0)

    # Without busy_timeout this would immediately raise OperationalError: database is locked
    writer_b.execute("BEGIN IMMEDIATE;")
    writer_b.execute("INSERT INTO lock_probe VALUES ('from_b');")
    writer_b.execute("COMMIT;")
    t.join(timeout=3.0)

    assert not errors
    rows = {r[0] for r in writer_b.execute("SELECT id FROM lock_probe").fetchall()}
    assert rows == {"from_a", "from_b"}

    writer_b.close()


def _build_synthetic_digital_statement_pdf(pdf_path: Path) -> None:
    """Create a minimal 1-page native-digital Ind AS statement PDF with 4 extractable Q/Q cells."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((45, 55), "Infosys Limited", fontsize=11)
    page.insert_text((45, 75), "Condensed Consolidated Statement of Profit and Loss (Ind AS)", fontsize=10)
    page.insert_text((45, 95), "(In ₹ crore)", fontsize=9)
    page.insert_text((285, 120), "Three months ended September 30,", fontsize=9)
    page.insert_text((320, 140), "2026", fontsize=9)
    page.insert_text((425, 140), "2025", fontsize=9)

    page.insert_text((45, 175), "Revenue from operations", fontsize=9)
    page.insert_text((315, 175), "40,000", fontsize=9)
    page.insert_text((420, 175), "38,000", fontsize=9)

    page.insert_text((45, 200), "Profit for the period", fontsize=9)
    page.insert_text((318, 200), "7,000", fontsize=9)
    page.insert_text((423, 200), "6,500", fontsize=9)
    doc.save(pdf_path)
    doc.close()


def test_def04_pipeline_rolls_back_atomically_and_preserves_caller_transaction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.extraction.pipeline as pipeline_mod

    pdf_name = "synthetic_infy_q2_fy27.pdf"
    pdf_path = tmp_path / pdf_name
    _build_synthetic_digital_statement_pdf(pdf_path)

    manifest_doc = ManifestDocument(
        doc_id="SYNTH-INFY-Q2-FY27",
        company="Infosys Limited",
        nse_symbol="INFY",
        bse_scrip_code="500209",
        document_title="Synthetic Native Digital Ind AS Statement",
        manifest_document_type="QUARTERLY_FINANCIAL_RESULTS",
        canonical_document_type=DocumentType.QUARTERLY_FINANCIAL_RESULTS,
        source_organisation_raw="NSE",
        canonical_source_org="NSE",
        source_url="https://example.org/synthetic_infy_q2_fy27.pdf",
        publication_date="2026-10-23",
        reporting_period_raw="FY2027-Q2",
        canonical_financial_year="FY2027",
        canonical_reporting_period="FY2027-Q2",
        reporting_basis_scope="CONSOLIDATED",
        local_rel_path=pdf_name,
        retrieved_at_utc="2026-12-18T12:00:00Z",
        file_size_bytes=pdf_path.stat().st_size,
        page_count=1,
        sha256_checksum=compute_file_sha256(pdf_path),
        prototype_role="SYNTHETIC_UNIT_FIXTURE",
    )

    # 0. Sanity baseline without monkeypatch: proves synthetic PDF extracts >= 2 facts end-to-end
    conn_ok = open_connection(tmp_path / "pipeline_ok.sqlite3")
    init_schema(conn_ok)
    ok_report = ingest_and_extract_infosys_document(conn_ok, tmp_path, manifest_doc)
    assert ok_report.persisted_fact_count == 4
    assert conn_ok.execute("SELECT COUNT(*) FROM financial_facts").fetchone()[0] == 4
    conn_ok.close()

    # 1. Standalone failure: mid-insertion exception must leave zero persisted rows
    conn_solo = open_connection(tmp_path / "pipeline_solo.sqlite3")
    init_schema(conn_solo)

    calls = 0
    real_insert = pipeline_mod.insert_financial_fact_with_unit_normalisation

    def _boom_on_second_fact(*args, **kwargs) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("simulated mid-extraction DB failure")
        return real_insert(*args, **kwargs)

    monkeypatch.setattr(
        pipeline_mod, "insert_financial_fact_with_unit_normalisation", _boom_on_second_fact
    )

    with pytest.raises(RuntimeError, match="simulated mid-extraction DB failure"):
        ingest_and_extract_infosys_document(conn_solo, tmp_path, manifest_doc)

    assert calls == 2
    assert not conn_solo.in_transaction
    assert conn_solo.execute("SELECT COUNT(*) FROM source_documents").fetchone()[0] == 0
    assert conn_solo.execute("SELECT COUNT(*) FROM evidence_spans").fetchone()[0] == 0
    assert conn_solo.execute("SELECT COUNT(*) FROM financial_facts").fetchone()[0] == 0
    conn_solo.close()

    # 2. Nested caller transaction failure: SAVEPOINT rollback preserves caller's pending work
    conn_nested = open_connection(tmp_path / "pipeline_nested.sqlite3")
    init_schema(conn_nested)
    conn_nested.execute("BEGIN;")
    insert_company(
        conn_nested,
        company_id="comp_caller_pending",
        legal_name="Pending Caller Corp",
        isin="INE999Z01099",
        nse_symbol="PEND",
        bse_scrip_code="599999",
        sector="Technology",
        created_at="2026-12-18T12:00:00Z",
    )

    calls = 0
    with pytest.raises(RuntimeError, match="simulated mid-extraction DB failure"):
        ingest_and_extract_infosys_document(conn_nested, tmp_path, manifest_doc)

    assert calls == 2
    assert conn_nested.in_transaction
    assert (
        conn_nested.execute(
            "SELECT COUNT(*) FROM companies WHERE company_id = 'comp_caller_pending'"
        ).fetchone()[0]
        == 1
    )
    assert conn_nested.execute("SELECT COUNT(*) FROM source_documents").fetchone()[0] == 0
    assert conn_nested.execute("SELECT COUNT(*) FROM evidence_spans").fetchone()[0] == 0
    assert conn_nested.execute("SELECT COUNT(*) FROM financial_facts").fetchone()[0] == 0
    conn_nested.rollback()
    conn_nested.close()


def test_def04_engine_service_savepoint_rollback_preserves_caller_transaction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.engine.service as service_mod

    conn = open_connection(tmp_path / "engine_savepoint.sqlite3")
    init_schema(conn)
    _seed_infosys_operating_margin_facts(conn)

    conn.execute("BEGIN;")
    insert_company(
        conn,
        company_id="comp_uncommitted_peer",
        legal_name="Uncommitted Peer Ltd",
        isin="INE888Z01088",
        nse_symbol="PEER",
        bse_scrip_code="588888",
        sector="Industrials",
        created_at="2026-12-18T12:00:00Z",
    )

    calls = 0
    real_upsert = service_mod.upsert_calculated_metric_with_inputs

    def _boom_on_second_metric(*args, **kwargs) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("simulated mid-engine DB failure")
        return real_upsert(*args, **kwargs)

    monkeypatch.setattr(
        service_mod, "upsert_calculated_metric_with_inputs", _boom_on_second_metric
    )

    with pytest.raises(RuntimeError, match="simulated mid-engine DB failure"):
        run_financial_engine_for_company(conn, company_id=INFOSYS_COMPANY_ID)

    assert conn.in_transaction
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM companies WHERE company_id = 'comp_uncommitted_peer'"
        ).fetchone()[0]
        == 1
    )
    assert conn.execute("SELECT COUNT(*) FROM calculated_metrics").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM calculated_metric_inputs").fetchone()[0] == 0
    conn.rollback()
    conn.close()


def test_def06_fy26_labour_codes_caveats_are_scoped_strictly_to_infosys(
    tmp_path: Path,
) -> None:
    def _build_fy26_facts(db_file: Path, company_id: str, isin: str, sym: str, scrip: str) -> list:
        conn = open_connection(db_file)
        init_schema(conn)
        insert_company(
            conn,
            company_id=company_id,
            legal_name=f"{company_id} Ltd",
            isin=isin,
            nse_symbol=sym,
            bse_scrip_code=scrip,
            sector="Diversified",
            created_at="2026-12-18T10:00:00Z",
        )
        insert_source_document(
            conn,
            document_id="doc_fy26",
            company_id=company_id,
            source_organisation="NSE",
            source_url="https://example.org/fy26.pdf",
            original_filename="fy26.pdf",
            document_type=DocumentType.ANNUAL_REPORT_SECTION.value,
            published_at="2026-05-30",
            retrieved_at="2026-12-18T10:00:00Z",
            financial_year="FY2026",
            reporting_period="FY2026-FY",
            reporting_basis_scope="BOTH",
            sha256_hash=("d" if company_id == INFOSYS_COMPANY_ID else "e") * 64,
            storage_rel_path="data/processed/fy26.pdf",
            page_count=100,
            ingestion_status="EXTRACTED",
        )
        insert_classified_evidence_span(
            conn,
            span_id="spn_fy26",
            company_id=company_id,
            document_id="doc_fy26",
            page_number=50,
            span_kind="TABLE_ROW",
            section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
            section_heading="Statement",
            verbatim_quote="FY26 row",
            extraction_method="test",
            created_at="2026-12-18T10:00:00Z",
        )
        # Standalone Ind AS FY2026-FY components (triggers Standalone Labour Codes caveat only for comp_infy)
        for idx, (mc, val) in enumerate(
            [
                ("REVENUE", "150,000"),
                ("PBT_BEFORE_EXCEPTIONAL", "35,000"),
                ("FINANCE_COSTS", "300"),
                ("OTHER_INCOME", "2,500"),
                ("DEPRECIATION_AMORTISATION", "3,000"),
            ],
            start=1,
        ):
            insert_financial_fact_with_unit_normalisation(
                conn,
                fact_id=f"fct_sa_{idx}",
                company_id=company_id,
                document_id="doc_fy26",
                evidence_span_id="spn_fy26",
                metric_code=mc,
                source_metric_label=mc,
                accounting_standard="IND_AS",
                reporting_basis="STANDALONE",
                financial_year="FY2026",
                reporting_period="FY2026-FY",
                period_type="FY",
                period_end="2026-03-31",
                raw_value_text=val,
                raw_unit="CRORES",
                extraction_method="test",
                validation_status="AUTO_VALIDATED",
                created_at="2026-12-18T10:00:00Z",
            )
        # Consolidated IFRS_INR Operating Profit + Ind AS Revenue (triggers Consolidated note only for comp_infy)
        insert_financial_fact_with_unit_normalisation(
            conn,
            fact_id="fct_cons_op",
            company_id=company_id,
            document_id="doc_fy26",
            evidence_span_id="spn_fy26",
            metric_code="OPERATING_PROFIT_REPORTED",
            source_metric_label="Operating profit",
            accounting_standard="IFRS_INR",
            reporting_basis="CONSOLIDATED",
            financial_year="FY2026",
            reporting_period="FY2026-FY",
            period_type="FY",
            period_end="2026-03-31",
            raw_value_text="36,000",
            raw_unit="CRORES",
            extraction_method="test",
            validation_status="AUTO_VALIDATED",
            created_at="2026-12-18T10:00:00Z",
        )
        insert_financial_fact_with_unit_normalisation(
            conn,
            fact_id="fct_cons_rev",
            company_id=company_id,
            document_id="doc_fy26",
            evidence_span_id="spn_fy26",
            metric_code="REVENUE",
            source_metric_label="Revenue from operations",
            accounting_standard="IND_AS",
            reporting_basis="CONSOLIDATED",
            financial_year="FY2026",
            reporting_period="FY2026-FY",
            period_type="FY",
            period_end="2026-03-31",
            raw_value_text="170,000",
            raw_unit="CRORES",
            extraction_method="test",
            validation_status="AUTO_VALIDATED",
            created_at="2026-12-18T10:00:00Z",
        )
        conn.commit()
        candidates = load_fact_candidates(conn, company_id)
        conn.close()
        resolved = resolve_series(candidates)
        metrics, _ = compute_company_metrics(company_id=company_id, resolved=resolved)
        return metrics

    infy_metrics = _build_fy26_facts(
        tmp_path / "infy_def06.sqlite3", INFOSYS_COMPANY_ID, "INE009A01021", "INFY", "500209"
    )
    lt_metrics = _build_fy26_facts(
        tmp_path / "lt_def06.sqlite3", "comp_lt", "INE018A01030", "LT", "500510"
    )

    infy_notes = " ".join(m.metric_definition_note for m in infy_metrics)
    assert "Labour Codes" in infy_notes
    assert "1,146" in infy_notes
    assert "1,289" in infy_notes

    lt_notes = " ".join(m.metric_definition_note for m in lt_metrics)
    assert "Labour Codes" not in lt_notes
    assert "Infosys" not in lt_notes
    assert "1,146" not in lt_notes
    assert "1,289" not in lt_notes

    # Verify explicit basis == "CONSOLIDATED" guard on IFRS_INR Consolidated caveat
    from app.engine.formulas import _FY26_CONSOLIDATED_IFRS_NOTE, _resolve_operating_profit_operand

    sa_only_conn = open_connection(tmp_path / "infy_sa_ifrs.sqlite3")
    init_schema(sa_only_conn)
    insert_company(
        sa_only_conn,
        company_id=INFOSYS_COMPANY_ID,
        legal_name="Infosys Limited",
        isin="INE009A01021",
        nse_symbol="INFY",
        bse_scrip_code="500209",
        sector="Information Technology",
        created_at="2026-12-18T10:00:00Z",
    )
    insert_source_document(
        sa_only_conn,
        document_id="doc_sa",
        company_id=INFOSYS_COMPANY_ID,
        source_organisation="NSE",
        source_url="https://example.org/sa.pdf",
        original_filename="sa.pdf",
        document_type=DocumentType.ANNUAL_REPORT_SECTION.value,
        published_at="2026-05-30",
        retrieved_at="2026-12-18T10:00:00Z",
        financial_year="FY2026",
        reporting_period="FY2026-FY",
        reporting_basis_scope="STANDALONE",
        sha256_hash="f" * 64,
        storage_rel_path="data/processed/sa.pdf",
        page_count=10,
        ingestion_status="EXTRACTED",
    )
    insert_classified_evidence_span(
        sa_only_conn,
        span_id="spn_sa",
        company_id=INFOSYS_COMPANY_ID,
        document_id="doc_sa",
        page_number=1,
        span_kind="TABLE_ROW",
        section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
        section_heading="Standalone Statement",
        verbatim_quote="Operating profit 100",
        extraction_method="test",
        created_at="2026-12-18T10:00:00Z",
    )
    insert_financial_fact_with_unit_normalisation(
        sa_only_conn,
        fact_id="fct_sa_ifrs_op",
        company_id=INFOSYS_COMPANY_ID,
        document_id="doc_sa",
        evidence_span_id="spn_sa",
        metric_code="OPERATING_PROFIT_REPORTED",
        source_metric_label="Operating profit",
        accounting_standard="IFRS_INR",
        reporting_basis="STANDALONE",
        financial_year="FY2026",
        reporting_period="FY2026-FY",
        period_type="FY",
        period_end="2026-03-31",
        raw_value_text="100",
        raw_unit="CRORES",
        extraction_method="test",
        validation_status="AUTO_VALIDATED",
        created_at="2026-12-18T10:00:00Z",
    )
    sa_resolved = resolve_series(load_fact_candidates(sa_only_conn, INFOSYS_COMPANY_ID))
    sa_only_conn.close()
    op_operand, _, _, _ = _resolve_operating_profit_operand(
        sa_resolved, INFOSYS_COMPANY_ID, "STANDALONE", "FY2026-FY", "CURRENT"
    )
    assert op_operand is not None
    assert _FY26_CONSOLIDATED_IFRS_NOTE not in op_operand.caveats
