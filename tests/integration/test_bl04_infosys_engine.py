# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""BL-04 end-to-end integration tests over the 5 verified Infosys PDFs."""

from __future__ import annotations

from pathlib import Path

from app.db.connection import open_connection
from app.engine.runner import run_infosys_bl03_to_bl04

REPO_ROOT = Path(__file__).resolve().parents[2]


def _snapshot_calculated_metrics(db_file: Path) -> list[tuple]:
    conn = open_connection(db_file)
    try:
        rows = conn.execute(
            """
            SELECT calc_id, company_id, reporting_basis, accounting_basis,
                   calc_metric_code, formula_version, reporting_period,
                   comparison_period, formula_expression, computation_status,
                   output_value, output_unit
            FROM calculated_metrics
            ORDER BY calc_id ASC
            """
        ).fetchall()
        return [tuple(r) for r in rows]
    finally:
        conn.close()


def _snapshot_calculated_inputs(db_file: Path) -> list[tuple]:
    conn = open_connection(db_file)
    try:
        rows = conn.execute(
            """
            SELECT calc_id, input_role, fact_id, company_id, reporting_basis
            FROM calculated_metric_inputs
            ORDER BY calc_id ASC, input_role ASC
            """
        ).fetchall()
        return [tuple(r) for r in rows]
    finally:
        conn.close()


def test_infosys_bl03_to_bl04_worked_calculations_and_cross_standard_provenance(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "infosys_bl04_integration.sqlite3"
    summary = run_infosys_bl03_to_bl04(repo_root=REPO_ROOT, db_path=db_file)

    assert summary["bl03_documents_processed"] == 5
    assert summary["bl03_documents_quarantined"] == 1
    assert summary["bl03_persisted_spans"] == 571
    assert summary["bl03_persisted_facts"] == 128
    assert summary["bl04_periods_evaluated"] == 16  # 8 Consolidated + 8 Standalone

    conn = open_connection(db_file)
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    assert conn.execute("SELECT DISTINCT company_id FROM companies").fetchall()[0][0] == "comp_infy"
    assert (
        conn.execute("SELECT COUNT(*) FROM source_documents WHERE company_id != 'comp_infy'").fetchone()[0]
        == 0
    )

    std_counts = dict(
        conn.execute(
            "SELECT accounting_standard, COUNT(*) FROM financial_facts GROUP BY accounting_standard"
        ).fetchall()
    )
    assert std_counts == {"IFRS_INR": 8, "IND_AS": 120}

    calc_rows = {
        (r["reporting_basis"], r["calc_metric_code"], r["reporting_period"], r["comparison_period"]): dict(r)
        for r in conn.execute("SELECT * FROM calculated_metrics").fetchall()
    }

    # Consolidated Q2 FY27 showcase checks
    assert ("CONSOLIDATED", "OPERATING_PROFIT_DERIVED", "FY2027-Q2", None) not in calc_rows
    q2_ebitda = calc_rows[("CONSOLIDATED", "EBITDA_DERIVED", "FY2027-Q2", None)]
    assert q2_ebitda["output_value"] == "11689"
    assert q2_ebitda["accounting_basis"] == "CROSS_STANDARD"
    assert "NOT an Infosys-reported figure" in q2_ebitda["metric_definition_note"]
    assert "IFRS_INR" in q2_ebitda["metric_definition_note"] and "IND_AS" in q2_ebitda["metric_definition_note"]

    # Cross-standard provenance verification via calculated_metric_inputs -> financial_facts
    q2_ebitda_inputs = {
        r["input_role"]: (r["accounting_standard"], r["metric_code"], r["display_value_crores"], r["document_id"])
        for r in conn.execute(
            """
            SELECT cmi.input_role, ff.accounting_standard, ff.metric_code,
                   ff.display_value_crores, ff.document_id
            FROM calculated_metric_inputs AS cmi
            JOIN financial_facts AS ff ON ff.fact_id = cmi.fact_id
            WHERE cmi.calc_id = ?
            """,
            (q2_ebitda["calc_id"],),
        ).fetchall()
    }
    assert q2_ebitda_inputs == {
        "CURRENT_OPERATING_PROFIT_REPORTED": ("IFRS_INR", "OPERATING_PROFIT_REPORTED", "10330", "INFY-Q2-FY27-OUTCOME"),
        "CURRENT_DEPRECIATION_AMORTISATION": ("IND_AS", "DEPRECIATION_AMORTISATION", "1359", "INFY-Q2-FY27-OUTCOME"),
    }

    assert calc_rows[("CONSOLIDATED", "OPERATING_MARGIN_PCT", "FY2027-Q2", None)]["output_value"] == "20.98"
    assert calc_rows[("CONSOLIDATED", "REVENUE_YOY_PCT", "FY2027-Q2", "FY2026-Q2")]["output_value"] == "10.69"
    assert calc_rows[("CONSOLIDATED", "REVENUE_QOQ_PCT", "FY2027-Q2", "FY2027-Q1")]["output_value"] == "2.14"
    assert calc_rows[("CONSOLIDATED", "OP_PROFIT_YOY_PCT", "FY2027-Q2", "FY2026-Q2")]["output_value"] == "10.45"
    assert calc_rows[("CONSOLIDATED", "OP_PROFIT_QOQ_PCT", "FY2027-Q2", "FY2027-Q1")]["output_value"] == "1.64"
    assert calc_rows[("CONSOLIDATED", "PAT_YOY_PCT", "FY2027-Q2", "FY2026-Q2")]["output_value"] == "6.28"
    assert calc_rows[("CONSOLIDATED", "PAT_QOQ_PCT", "FY2027-Q2", "FY2027-Q1")]["output_value"] == "0.81"
    assert calc_rows[("CONSOLIDATED", "OP_MARGIN_YOY_BPS", "FY2027-Q2", "FY2026-Q2")]["output_value"] == "-5"
    assert calc_rows[("CONSOLIDATED", "OP_MARGIN_QOQ_BPS", "FY2027-Q2", "FY2027-Q1")]["output_value"] == "-10"

    # Consolidated FY26 annual checks & AR precedence over Q4 Outcome
    fy26_ebitda = calc_rows[("CONSOLIDATED", "EBITDA_DERIVED", "FY2026-FY", None)]
    assert fy26_ebitda["output_value"] == "41156"
    fy26_margin = calc_rows[("CONSOLIDATED", "OPERATING_MARGIN_PCT", "FY2026-FY", None)]
    assert fy26_margin["output_value"] == "20.29"
    assert calc_rows[("CONSOLIDATED", "OP_MARGIN_YOY_BPS", "FY2026-FY", "FY2025-FY")]["output_value"] == "-83"

    fy26_margin_docs = {
        r["input_role"]: r["document_id"]
        for r in conn.execute(
            """
            SELECT cmi.input_role, ff.document_id
            FROM calculated_metric_inputs AS cmi
            JOIN financial_facts AS ff ON ff.fact_id = cmi.fact_id
            WHERE cmi.calc_id = ?
            """,
            (fy26_margin["calc_id"],),
        ).fetchall()
    }
    assert fy26_margin_docs == {
        "CURRENT_OPERATING_PROFIT_REPORTED": "INFY-Q4-FY26-OUTCOME",
        "CURRENT_REVENUE": "INFY-FY26-AR",
    }

    # Standalone Q2 FY27 & FY26 proxy caveats
    assert calc_rows[("STANDALONE", "OPERATING_PROFIT_DERIVED", "FY2027-Q2", None)]["output_value"] == "9261"
    assert calc_rows[("STANDALONE", "EBITDA_DERIVED", "FY2027-Q2", None)]["output_value"] == "9923"
    assert calc_rows[("STANDALONE", "OPERATING_MARGIN_PCT", "FY2027-Q2", None)]["output_value"] == "22.74"

    sa_fy26_op = calc_rows[("STANDALONE", "OPERATING_PROFIT_DERIVED", "FY2026-FY", None)]
    assert sa_fy26_op["output_value"] == "33619"
    assert "1,146 Cr Labour Codes" in sa_fy26_op["metric_definition_note"]
    assert "165 Cr" in sa_fy26_op["metric_definition_note"]
    sa_fy26_margin = calc_rows[("STANDALONE", "OPERATING_MARGIN_PCT", "FY2026-FY", None)]
    assert sa_fy26_margin["output_value"] == "22.59"
    assert "21.9%" in sa_fy26_margin["metric_definition_note"]

    # Missing FY2026-Q3 causes FY2026-Q4 QoQ abstentions cleanly
    q4_qoq = calc_rows[("CONSOLIDATED", "REVENUE_QOQ_PCT", "FY2026-Q4", "FY2026-Q3")]
    assert q4_qoq["computation_status"] == "NOT_COMPARABLE_MISSING_PERIOD"
    assert q4_qoq["output_value"] is None
    conn.close()


def test_five_consecutive_bl04_runs_are_identical_and_idempotent(tmp_path: Path) -> None:
    db_file = tmp_path / "repro_5x.sqlite3"
    metric_snapshots: list[list[tuple]] = []
    input_snapshots: list[list[tuple]] = []

    for idx in range(5):
        summary = run_infosys_bl03_to_bl04(repo_root=REPO_ROOT, db_path=db_file)
        if idx > 0:
            assert summary["bl03_documents_skipped_duplicate"] == 5
        assert summary["bl03_persisted_facts"] == 128
        assert summary["bl03_persisted_spans"] == 571
        metric_snapshots.append(_snapshot_calculated_metrics(db_file))
        input_snapshots.append(_snapshot_calculated_inputs(db_file))

        conn = open_connection(db_file)
        assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
        conn.close()

    assert len(metric_snapshots[0]) > 0
    for run_idx in range(1, 5):
        assert metric_snapshots[run_idx] == metric_snapshots[0]
        assert input_snapshots[run_idx] == input_snapshots[0]
