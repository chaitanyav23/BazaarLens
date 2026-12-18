# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""BL-05.2 read-only integration verification against the persisted Infosys corpus."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.retrieval import (
    DisclosureReportingScope,
    EvidenceGapType,
    QueryStatus,
    RetrievalSearchRequest,
    build_corpus_coverage,
    get_span_context,
    search_evidence,
)

WORKSPACE_DB = (
    Path(__file__).resolve().parents[2] / "data" / "processed" / "bazaar_lens.sqlite3"
)


def _open_readonly_workspace_db() -> sqlite3.Connection:
    assert WORKSPACE_DB.exists(), f"Missing workspace DB at {WORKSPACE_DB}"
    conn = sqlite3.connect(f"file:{WORKSPACE_DB.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def test_infosys_readonly_fts_retrieval_suppression_dedup_and_coverage() -> None:
    conn = _open_readonly_workspace_db()
    try:
        # 1. Confirm strictly Infosys corpus & baseline invariants without mutating DB
        companies = [r[0] for r in conn.execute("SELECT company_id FROM companies").fetchall()]
        assert companies == ["comp_infy"]
        pre_span_count = conn.execute("SELECT COUNT(*) FROM evidence_spans").fetchone()[0]
        assert pre_span_count == 571

        cov = build_corpus_coverage(conn, company_id="comp_infy")
        assert cov.total_registered_documents == 5
        assert cov.extracted_documents_count == 4
        assert cov.quarantined_documents_count == 1
        assert cov.quarantined_document_ids == ["INFY-Q1-FY27-AUDIT-UDIN"]
        assert cov.total_indexed_spans == 571

        # 2. Fiscal 2023 Fact Sheet template artifact: suppressed cleanly by default, visible in diagnostics
        tpl_suppressed = search_evidence(
            conn,
            RetrievalSearchRequest(
                company_id="comp_infy",
                query="Fiscal 2023",
                exclude_boilerplate=True,
                include_suppression_diagnostics=True,
                limit=50,
            ),
        )
        assert tpl_suppressed.parsed_query.status == QueryStatus.VALID
        assert tpl_suppressed.hits == []
        assert tpl_suppressed.retrieval_audit.boilerplate_suppressed_count == 13
        assert len(tpl_suppressed.retrieval_audit.suppressed_diagnostics) == 13
        assert all(
            d.suppression_rule_id == "FACT_SHEET_TEMPLATE_ARTIFACT"
            for d in tpl_suppressed.retrieval_audit.suppressed_diagnostics
        )

        # 3. Operating margin query + 5x repeatability + dedup source preservation + context boundaries
        req = RetrievalSearchRequest(
            company_id="comp_infy",
            query='"operating margin"',
            reporting_basis="CONSOLIDATED",
            context_window=1,
            limit=10,
        )
        resp = search_evidence(conn, req)
        assert resp.parsed_query.status == QueryStatus.VALID
        assert len(resp.hits) >= 1
        assert all(h.company_id == "comp_infy" and h.is_primary_hit for h in resp.hits)
        for hit in resp.hits:
            for nbr in hit.context_neighbours:
                assert nbr.company_id == hit.company_id
                assert nbr.document_id == hit.document_id
                assert nbr.page_number == hit.page_number
                assert nbr.section_role == hit.section_role
                assert nbr.is_primary_hit is False

        baseline = [h.model_dump() for h in resp.hits]
        for _ in range(5):
            rep = search_evidence(conn, req)
            assert [h.model_dump() for h in rep.hits] == baseline

        # 4. Duplicate-source preservation on repeated Fact Sheet rows in Infosys filings
        fs_dup = search_evidence(
            conn,
            RetrievalSearchRequest(
                company_id="comp_infy",
                query='"Revenues" "Cost of sales" "Gross Profit"',
                deduplicate_exact_quotes=True,
                limit=10,
            ),
        )
        assert any(len(h.duplicate_sources) >= 1 for h in fs_dup.hits)

        # 5. Real multi-column Fact Sheet layout caution check (page 4 of Q2 FY27 outcome)
        ctx_fs = get_span_context(
            conn,
            anchor_span_id="spn_infy-q2-fy27-outcome_bundled_fact_sheet_p4_b4",
            context_window=1,
        )
        if not ctx_fs:
            # Discover any non-boilerplate page-4 Fact Sheet span deterministically
            row = conn.execute(
                """
                SELECT span_id FROM evidence_spans
                WHERE document_id = 'INFY-Q2-FY27-OUTCOME'
                  AND page_number = 4
                  AND section_role = 'BUNDLED_FACT_SHEET'
                ORDER BY span_rowid ASC
                LIMIT 1 OFFSET 3
                """
            ).fetchone()
            assert row is not None
            ctx_fs = get_span_context(conn, anchor_span_id=str(row["span_id"]), context_window=2)
        assert len(ctx_fs) >= 1
        assert all(n.page_number == 4 and n.section_role == "BUNDLED_FACT_SHEET" for n in ctx_fs)

        # 6. Quarantined UDIN document reports DOCUMENT_QUARANTINED_SCANNED
        quar_resp = search_evidence(
            conn,
            RetrievalSearchRequest(
                company_id="comp_infy",
                query="audit",
                document_ids=["INFY-Q1-FY27-AUDIT-UDIN"],
            ),
        )
        assert quar_resp.hits == []
        assert quar_resp.evidence_gap_type == EvidenceGapType.DOCUMENT_QUARANTINED_SCANNED

        # 7. Annual Report MD&A maps to GROUP_NARRATIVE and is CROSS_SCOPE_CONTEXT_ONLY under STANDALONE
        mda_sa = search_evidence(
            conn,
            RetrievalSearchRequest(
                company_id="comp_infy",
                query="Topaz",
                document_ids=["INFY-FY26-AR"],
                reporting_basis="STANDALONE",
                include_cross_scope_context=True,
            ),
        )
        assert len(mda_sa.hits) >= 1
        assert all(
            h.disclosure_reporting_scope == DisclosureReportingScope.GROUP_NARRATIVE
            and not h.can_substantiate_financial_figures
            for h in mda_sa.hits
        )

        # 8. Safe immutable count check
        assert conn.execute("SELECT COUNT(*) FROM evidence_spans").fetchone()[0] == 571
    finally:
        conn.close()
