# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""BL-02 tests for deterministic Decimal monetary unit handling (including BILLIONS)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core.section_classification import BundledSectionRole
from app.core.units import (
    RawMonetaryUnit,
    UnitConversionError,
    normalise_monetary_value,
    parse_unit_header,
)
from app.db.connection import init_schema, open_connection
from app.db.repository import (
    insert_classified_evidence_span,
    insert_company,
    insert_financial_fact_with_unit_normalisation,
    insert_source_document,
)


def test_billions_and_all_supported_units_convert_deterministically_to_inr() -> None:
    # L&T Analyst Presentation style: ₹ 1477 bn -> 1,477,000,000,000 INR -> 147,700 Crores
    lt_bn = normalise_monetary_value("1,477", RawMonetaryUnit.BILLIONS, currency="INR")
    assert lt_bn.raw_value_text == "1,477"
    assert lt_bn.raw_unit == RawMonetaryUnit.BILLIONS
    assert lt_bn.scale_multiplier == "1000000000"
    assert lt_bn.canonical_value_inr == "1477000000000"
    assert lt_bn.display_value_crores == "147700"

    # Fractional billions: 896.45 bn -> 89,645 Crores
    lt_frac_bn = normalise_monetary_value("896.45", "BILLIONS")
    assert lt_frac_bn.canonical_value_inr == "896450000000"
    assert lt_frac_bn.display_value_crores == "89645"

    # L&T Reg 33 Consolidated Revenue: ₹ 1,46,691.68 Crore
    lt_cr = normalise_monetary_value("1,46,691.68", RawMonetaryUnit.CRORES)
    assert lt_cr.raw_value_text == "1,46,691.68"
    assert lt_cr.canonical_value_inr == "1466916800000"
    assert lt_cr.display_value_crores == "146691.68"

    # Lakhs -> INR & Crores
    lakhs = normalise_monetary_value("41,250", RawMonetaryUnit.LAKHS)
    assert lakhs.canonical_value_inr == "4125000000"
    assert lakhs.display_value_crores == "412.5"

    # Millions -> INR & Crores
    millions = normalise_monetary_value("5,145", RawMonetaryUnit.MILLIONS)
    assert millions.canonical_value_inr == "5145000000"
    assert millions.display_value_crores == "514.5"

    # Thousands -> INR & Crores (approved in BL-04 v3)
    thousands = normalise_monetary_value("41,250", RawMonetaryUnit.THOUSANDS)
    assert thousands.scale_multiplier == "1000"
    assert thousands.canonical_value_inr == "41250000"
    assert thousands.display_value_crores == "4.125"

    # Parenthetical accounting negative
    neg_cr = normalise_monetary_value("(1,420.50)", RawMonetaryUnit.CRORES)
    assert neg_cr.raw_value_text == "(1,420.50)"
    assert neg_cr.canonical_value_inr == "-14205000000"
    assert neg_cr.display_value_crores == "-1420.5"


def test_float_inputs_non_inr_and_unknown_units_are_rejected() -> None:
    with pytest.raises(UnitConversionError):
        normalise_monetary_value(78749.94, RawMonetaryUnit.CRORES)  # type: ignore[arg-type]

    with pytest.raises(UnitConversionError):
        normalise_monetary_value("100", "TRILLIONS")

    with pytest.raises(UnitConversionError):
        normalise_monetary_value("5,145", RawMonetaryUnit.MILLIONS, currency="USD")


def test_glyph_tolerant_indian_unit_header_parsing() -> None:
    assert parse_unit_header("(In ₹ crore, except equity share data)") == RawMonetaryUnit.CRORES
    assert parse_unit_header("` Crore") == RawMonetaryUnit.CRORES
    assert parse_unit_header("I Crore") == RawMonetaryUnit.CRORES
    assert parse_unit_header("(Amount in ₹ bn)") == RawMonetaryUnit.BILLIONS
    assert parse_unit_header("REVENUE (₹ Bn)") == RawMonetaryUnit.BILLIONS
    assert parse_unit_header("₹ in Lakhs") == RawMonetaryUnit.LAKHS
    assert parse_unit_header("(In ₹ thousands)") == RawMonetaryUnit.THOUSANDS


def test_sqlite_schema_persists_billions_fact_preserving_raw_fields(
    tmp_path: Path,
) -> None:
    conn = open_connection(tmp_path / "units_db.sqlite3")
    init_schema(conn)

    insert_company(
        conn,
        company_id="comp_lt",
        legal_name="Larsen & Toubro Limited",
        isin="INE018A01030",
        nse_symbol="LT",
        bse_scrip_code="500510",
        sector="Industrial Conglomerate",
        created_at="2026-12-17T15:30:00Z",
    )
    insert_source_document(
        conn,
        document_id="doc_lt_q4_pres",
        company_id="comp_lt",
        source_organisation="COMPANY_IR",
        source_url="https://investors.larsentoubro.com/upload/AnalystPres/FY2026AnalystPresL&T Q4FY26 Analyst Presentation.pdf",
        original_filename="FY2026AnalystPresLandT_Q4FY26_Analyst_Presentation.pdf",
        document_type="INVESTOR_PRESENTATION",
        published_at="2026-05-05",
        retrieved_at="2026-12-17T14:54:39Z",
        financial_year="FY2026",
        reporting_period="FY2026-Q4",
        reporting_basis_scope="CONSOLIDATED",
        sha256_hash="27f3b16b7a26418ace4c4369f1d553c1077ef9801df584c87cb18a885b07a1ad",
        storage_rel_path="data/processed/corpus/larsen_toubro/FY2026AnalystPresLandT_Q4FY26_Analyst_Presentation.pdf",
        page_count=45,
        ingestion_status="EXTRACTED",
    )
    insert_classified_evidence_span(
        conn,
        span_id="span_lt_p5_rev",
        company_id="comp_lt",
        document_id="doc_lt_q4_pres",
        page_number=5,
        span_kind="TABLE_ROW",
        section_role=BundledSectionRole.PRESENTATION_SLIDE,
        section_heading="Key Financial Indicators",
        verbatim_quote="(Amount in ₹ bn) Revenue 896",
        extraction_method="pymupdf-text-v1",
        created_at="2026-12-17T15:31:00Z",
    )
    insert_financial_fact_with_unit_normalisation(
        conn,
        fact_id="fact_lt_q4_rev_bn",
        company_id="comp_lt",
        document_id="doc_lt_q4_pres",
        evidence_span_id="span_lt_p5_rev",
        metric_code="REVENUE",
        source_metric_label="Revenue (Group P&L Construct)",
        accounting_standard="IND_AS",
        reporting_basis="CONSOLIDATED",
        financial_year="FY2026",
        reporting_period="FY2026-Q4",
        period_type="Q",
        period_end="2026-03-31",
        raw_value_text="896",
        raw_unit=RawMonetaryUnit.BILLIONS,
        extraction_method="pymupdf-text-v1",
        validation_status="AUTO_VALIDATED",
        created_at="2026-12-17T15:32:00Z",
    )

    stored = conn.execute(
        "SELECT raw_value_text, raw_unit, scale_multiplier, canonical_value_inr, display_value_crores "
        "FROM financial_facts WHERE fact_id = 'fact_lt_q4_rev_bn'"
    ).fetchone()
    assert stored["raw_value_text"] == "896"
    assert stored["raw_unit"] == "BILLIONS"
    assert stored["scale_multiplier"] == "1000000000"
    assert stored["canonical_value_inr"] == "896000000000"
    assert stored["display_value_crores"] == "89600"

    # Unapproved unit directly via SQL must be blocked by SQLite CHECK constraint
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO financial_facts (
                fact_id, company_id, document_id, evidence_span_id,
                metric_code, source_metric_label, accounting_standard, reporting_basis,
                financial_year, reporting_period, period_type, period_end,
                raw_value_text, currency, raw_unit, scale_multiplier,
                canonical_value_inr, display_value_crores,
                extraction_method, validation_status, created_at
            ) VALUES (
                'fact_bad_unit', 'comp_lt', 'doc_lt_q4_pres', 'span_lt_p5_rev',
                'REVENUE', 'Revenue', 'IND_AS', 'CONSOLIDATED',
                'FY2026', 'FY2026-Q4', 'Q', '2026-03-31',
                '10', 'INR', 'TRILLIONS', '1000000000000', '10000000000000', '1000000',
                'test', 'AUTO_VALIDATED', '2026-12-17T15:33:00Z'
            )
            """
        )
    conn.close()
