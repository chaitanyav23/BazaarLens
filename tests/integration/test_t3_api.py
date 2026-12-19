# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Isolated FastAPI integration tests for T3 auth, CSRF, provenance hydration, research, and PDF serving."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_llm_provider_override
from app.cli.create_admin import main as create_admin_main
from app.core.config import Settings
from app.core.section_classification import BundledSectionRole, DocumentType, SpanKind
from app.core.security import parse_trusted_origins
from app.core.units import RawMonetaryUnit
from app.db.auth_repository import create_user
from app.db.connection import init_schema, open_connection
from app.db.repository import (
    insert_classified_evidence_span,
    insert_company,
    insert_financial_fact_with_unit_normalisation,
    insert_source_document,
    upsert_calculated_metric_with_inputs,
)
from app.llm import LLMRequest, LLMResponse, LLMTransportError
from app.main import create_app
from app.research import (
    AnchorKind,
    BriefSection,
    DraftClaim,
    DraftEvidenceLink,
    DraftFactAttributionKind,
    DraftReferencedNumber,
    DraftResearchBrief,
    ResearchEpistemicClass,
    SupportRole,
)

TRUSTED_ORIGIN = "http://127.0.0.1:3000"
UNTRUSTED_ORIGIN = "https://evil.example.com"


class _StubProvider:
    def __init__(self, payload: DraftResearchBrief | Exception) -> None:
        self._payload = payload

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_id(self) -> str:
        return "gemini-3.5-flash-lite"

    def generate_structured(
        self,
        request: LLMRequest,
        response_model: type[DraftResearchBrief],
    ) -> LLMResponse[DraftResearchBrief]:
        if isinstance(self._payload, Exception):
            raise self._payload
        return LLMResponse(
            provider=self.provider_name,
            model_id=self.model_id,
            parsed=self._payload,
            raw_text_excerpt='{"claims": []}',
            input_tokens=321,
            output_tokens=123,
            latency_ms=45,
            finish_reason="STOP",
        )


def _create_synthetic_pdf(target: Path, pages: int = 3) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    for idx in range(1, pages + 1):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 100), f"Synthetic Infosys Disclosure Page {idx}")
        page.insert_text((72, 140), "Revenue from operations 49,244 INR crores")
    doc.save(target)
    doc.close()


def _seed_t3_env(tmp_path: Path) -> tuple[Settings, Path, Path]:
    db_path = tmp_path / "t3_test.sqlite3"
    corpus_dir = tmp_path / "corpus"
    pdf_path = corpus_dir / "infosys" / "sample_q2_fy27.pdf"
    _create_synthetic_pdf(pdf_path, pages=3)

    # Place an outside secret file for traversal negative test
    outside_file = tmp_path / "secret_outside.pdf"
    _create_synthetic_pdf(outside_file, pages=1)

    conn = open_connection(db_path)
    try:
        init_schema(conn)
        create_user(
            conn,
            username="analyst_one",
            display_name="Analyst One",
            role="ANALYST",
            password="StrongAnalystPassword!2026",
        )
        create_user(
            conn,
            username="viewer_one",
            display_name="Viewer One",
            role="VIEWER",
            password="StrongViewerPassword!2026",
        )
        insert_company(
            conn,
            company_id="comp_infy",
            legal_name="Infosys Limited",
            isin="INE009A01021",
            nse_symbol="INFY",
            bse_scrip_code="500209",
            sector="Information Technology",
            created_at="2026-12-19T10:00:00Z",
        )
        insert_source_document(
            conn,
            document_id="DOC-Q2",
            company_id="comp_infy",
            source_organisation="NSE",
            source_url="https://example.org/q2.pdf",
            original_filename="sample_q2_fy27.pdf",
            document_type=DocumentType.QUARTERLY_FINANCIAL_RESULTS,
            published_at="2026-10-23",
            retrieved_at="2026-12-19T10:00:00Z",
            financial_year="FY2027",
            reporting_period="FY2027-Q2",
            reporting_basis_scope="BOTH",
            sha256_hash="a" * 64,
            storage_rel_path="infosys/sample_q2_fy27.pdf",
            page_count=3,
            ingestion_status="EXTRACTED",
        )
        insert_source_document(
            conn,
            document_id="DOC-TRAVERSAL",
            company_id="comp_infy",
            source_organisation="NSE",
            source_url="https://example.org/bad.pdf",
            original_filename="secret_outside.pdf",
            document_type=DocumentType.QUARTERLY_FINANCIAL_RESULTS,
            published_at="2026-10-23",
            retrieved_at="2026-12-19T10:00:00Z",
            financial_year="FY2027",
            reporting_period="FY2027-Q2",
            reporting_basis_scope="BOTH",
            sha256_hash="b" * 64,
            storage_rel_path="../secret_outside.pdf",
            page_count=1,
            ingestion_status="EXTRACTED",
        )
        insert_classified_evidence_span(
            conn,
            span_id="spn_q2_rev",
            company_id="comp_infy",
            document_id="DOC-Q2",
            page_number=2,
            span_kind=SpanKind.TABLE_ROW,
            section_role=BundledSectionRole.STATUTORY_FINANCIAL_STATEMENT,
            section_heading="Condensed Consolidated Statement of Profit and Loss",
            bbox_json=json.dumps([60.0, 120.0, 420.0, 160.0]),
            verbatim_quote="Revenue from operations 49,244",
            extraction_method="pymupdf-coords-v1",
            created_at="2026-12-19T10:01:00Z",
        )
        insert_classified_evidence_span(
            conn,
            span_id="spn_q2_pr",
            company_id="comp_infy",
            document_id="DOC-Q2",
            page_number=1,
            span_kind=SpanKind.COMMENTARY_BLOCK,
            section_role=BundledSectionRole.BUNDLED_PRESS_RELEASE,
            section_heading="IFRS Press Release",
            bbox_json=json.dumps([60.0, 80.0, 480.0, 120.0]),
            verbatim_quote="FY 27 revenue guidance revised to 1%-2% and large deal TCV reached $5.2 billion.",
            extraction_method="pymupdf-coords-v1",
            created_at="2026-12-19T10:01:00Z",
        )
        insert_financial_fact_with_unit_normalisation(
            conn,
            fact_id="fct_q2_rev",
            company_id="comp_infy",
            document_id="DOC-Q2",
            evidence_span_id="spn_q2_rev",
            metric_code="REVENUE",
            source_metric_label="Revenue from operations",
            accounting_standard="IND_AS",
            reporting_basis="CONSOLIDATED",
            financial_year="FY2027",
            reporting_period="FY2027-Q2",
            period_type="Q",
            period_end="2026-09-30",
            raw_value_text="49,244",
            raw_unit=RawMonetaryUnit.CRORES,
            currency="INR",
            extraction_method="test",
            validation_status="AUTO_VALIDATED",
            created_at="2026-12-19T10:02:00Z",
        )
        insert_financial_fact_with_unit_normalisation(
            conn,
            fact_id="fct_q2_prev_rev",
            company_id="comp_infy",
            document_id="DOC-Q2",
            evidence_span_id="spn_q2_rev",
            metric_code="REVENUE",
            source_metric_label="Revenue from operations",
            accounting_standard="IND_AS",
            reporting_basis="CONSOLIDATED",
            financial_year="FY2026",
            reporting_period="FY2026-Q2",
            period_type="Q",
            period_end="2025-09-30",
            raw_value_text="44,490",
            raw_unit=RawMonetaryUnit.CRORES,
            currency="INR",
            extraction_method="test",
            validation_status="AUTO_VALIDATED",
            created_at="2026-12-19T10:02:00Z",
        )
        upsert_calculated_metric_with_inputs(
            conn,
            calc_id="calc_rev_yoy",
            company_id="comp_infy",
            reporting_basis="CONSOLIDATED",
            accounting_basis="IND_AS",
            calc_metric_code="REVENUE_YOY_PCT",
            formula_lineage_id="revenue_yoy_pct_direct",
            formula_version="growth_pct_direct_fact_v1",
            metric_definition_note="Direct YoY percentage change.",
            reporting_period="FY2027-Q2",
            comparison_period="FY2026-Q2",
            formula_expression="(49244 - 44490) / 44490 * 100",
            computation_status="COMPUTED",
            output_value="10.69",
            output_unit="PERCENT",
            computed_at="2026-12-19T10:03:00Z",
            inputs=[
                ("CURRENT_REVENUE", "fct_q2_rev"),
                ("PRIOR_REVENUE", "fct_q2_prev_rev"),
            ],
        )
        conn.commit()
    finally:
        conn.close()

    settings = Settings(
        sqlite_db_path=db_path,
        corpus_dir=corpus_dir,
        trusted_origins=parse_trusted_origins(TRUSTED_ORIGIN),
        cookie_secure=False,
        cookie_samesite="lax",
        session_ttl_hours=12,
    )
    return settings, db_path, corpus_dir


def _login(client: TestClient, username: str, password: str) -> str:
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"Origin": TRUSTED_ORIGIN},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "password" not in json.dumps(body).lower()
    return body["csrf_token"]


def test_auth_lifecycle_csrf_origin_roles_and_rate_limit(tmp_path: Path) -> None:
    settings, db_path, _ = _seed_t3_env(tmp_path)
    app = create_app(settings)
    client = TestClient(app)

    # Unauthenticated access rejected
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/companies").status_code == 401
    assert client.get("/api/v1/documents/DOC-Q2/pdf").status_code == 401

    # Login CSRF: missing or untrusted Origin rejected
    assert client.post("/api/v1/auth/login", json={"username": "analyst_one", "password": "x"}).status_code == 403
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"username": "analyst_one", "password": "x"},
            headers={"Origin": UNTRUSTED_ORIGIN},
        ).status_code
        == 403
    )

    # Wrong credentials -> 401
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"username": "analyst_one", "password": "WrongPassword!"},
            headers={"Origin": TRUSTED_ORIGIN},
        ).status_code
        == 401
    )

    # Valid login + /auth/me + hash-only persistence
    csrf_token = _login(client, "analyst_one", "StrongAnalystPassword!2026")
    me_resp = client.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["user"]["username"] == "analyst_one"

    conn = sqlite3.connect(db_path)
    srow = conn.execute("SELECT token_sha256, csrf_token_sha256 FROM sessions LIMIT 1").fetchone()
    assert srow is not None
    assert csrf_token not in srow
    conn.close()

    # Missing / invalid CSRF token on POST /research/runs rejected (403)
    req_body = {
        "company_id": "comp_infy",
        "query_text": "Q2 FY27 revenue",
        "reporting_basis": "CONSOLIDATED",
        "execution_mode": "DETERMINISTIC_ONLY",
    }
    assert client.post("/api/v1/research/runs", json=req_body, headers={"Origin": TRUSTED_ORIGIN}).status_code == 403
    assert (
        client.post(
            "/api/v1/research/runs",
            json=req_body,
            headers={"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": "wrong-csrf"},
        ).status_code
        == 403
    )

    # Rotate CSRF token and verify old token is rejected while new token succeeds
    rot = client.post("/api/v1/auth/csrf/rotate", headers={"Origin": TRUSTED_ORIGIN})
    assert rot.status_code == 200
    new_csrf = rot.json()["csrf_token"]
    assert new_csrf != csrf_token
    assert (
        client.post(
            "/api/v1/research/runs",
            json=req_body,
            headers={"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": csrf_token},
        ).status_code
        == 403
    )

    # Logout revokes session
    lo = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": new_csrf},
    )
    assert lo.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401

    # Expired session rejected with 401
    expired_csrf = _login(client, "analyst_one", "StrongAnalystPassword!2026")
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE sessions SET expires_at = ? WHERE revoked_at IS NULL", (past,))
    conn.commit()
    conn.close()
    assert client.get("/api/v1/auth/me").status_code == 401
    assert expired_csrf

    # VIEWER cannot trigger POST /research/runs (403)
    viewer_csrf = _login(client, "viewer_one", "StrongViewerPassword!2026")
    assert (
        client.post(
            "/api/v1/research/runs",
            json=req_body,
            headers={"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": viewer_csrf},
        ).status_code
        == 403
    )

    # Login rate limiter trips after max_attempts
    for _ in range(10):
        client.post(
            "/api/v1/auth/login",
            json={"username": "victim_user", "password": "wrong"},
            headers={"Origin": TRUSTED_ORIGIN},
        )
    limited = client.post(
        "/api/v1/auth/login",
        json={"username": "victim_user", "password": "wrong"},
        headers={"Origin": TRUSTED_ORIGIN},
    )
    assert limited.status_code == 429


def test_research_provenance_hydration_downgrades_and_honest_failure(tmp_path: Path) -> None:
    settings, _, _ = _seed_t3_env(tmp_path)
    app = create_app(settings)

    happy_draft = DraftResearchBrief(
        claims=[
            DraftClaim(
                brief_section=BriefSection.FINANCIAL_SNAPSHOT,
                epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                fact_attribution_kind=DraftFactAttributionKind.STATUTORY_FINANCIAL_FACT,
                claim_text="Consolidated Q2 FY27 revenue was INR 49,244 crore.",
                referenced_numbers=[
                    DraftReferencedNumber(anchor_id="fct_q2_rev", label="Revenue", value_text="49,244", unit="CRORES", reporting_period="FY2027-Q2")
                ],
                evidence_links=[
                    DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_rev", support_role=SupportRole.REPORTED_FACT)
                ],
            ),
            DraftClaim(
                brief_section=BriefSection.FINANCIAL_SNAPSHOT,
                epistemic_class=ResearchEpistemicClass.CALCULATED_METRIC,
                claim_text="YoY revenue growth was 10.69%.",
                referenced_numbers=[
                    DraftReferencedNumber(anchor_id="calc_rev_yoy", label="YoY", value_text="10.69", unit="PERCENT", reporting_period="FY2027-Q2")
                ],
                evidence_links=[
                    DraftEvidenceLink(anchor_kind=AnchorKind.CALC, anchor_id="calc_rev_yoy", support_role=SupportRole.SUPPORTING_CALCULATION)
                ],
            ),
            # Deliberately flawed claim to verify downgrade hydration
            DraftClaim(
                brief_section=BriefSection.NARRATIVE_VS_NUMBERS,
                epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                fact_attribution_kind=DraftFactAttributionKind.SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT,
                claim_text="Guidance implied revenue grew to 99,999 crore.",
                referenced_numbers=[
                    DraftReferencedNumber(anchor_id="spn_q2_pr", label="Fake", value_text="99,999", unit="CRORES", reporting_period="FY2027-Q2")
                ],
                evidence_links=[
                    DraftEvidenceLink(anchor_kind=AnchorKind.SPAN, anchor_id="spn_q2_pr", support_role=SupportRole.MANAGEMENT_NARRATIVE)
                ],
            ),
        ]
    )
    app.dependency_overrides[get_llm_provider_override] = lambda: _StubProvider(happy_draft)
    client = TestClient(app)
    csrf = _login(client, "analyst_one", "StrongAnalystPassword!2026")
    headers = {"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": csrf}

    # Companies & docs endpoints
    comps = client.get("/api/v1/companies")
    assert comps.status_code == 200
    assert comps.json()["companies"][0]["company_id"] == "comp_infy"
    assert client.get("/api/v1/companies/comp_infy/documents").status_code == 200
    assert client.get("/api/v1/companies/comp_missing/documents").status_code == 404

    # Run synthesis with mixed pass + downgrade
    res = client.post(
        "/api/v1/research/runs",
        json={
            "company_id": "comp_infy",
            "query_text": "revenue growth",
            "reporting_basis": "CONSOLIDATED",
            "focus_period": "FY2027-Q2",
            "execution_mode": "LLM_SYNTHESIS",
        },
        headers=headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["run_status"] == "COMPLETED_WITH_DOWNGRADES"
    assert body["counts"]["passed"] == 2
    assert body["counts"]["downgraded"] == 1

    # Verify FACT link has page_number + bbox + pdf_url
    fact_link = body["claims"][0]["evidence_links"][0]
    assert fact_link["anchor_type"] == "FINANCIAL_FACT"
    assert fact_link["pdf_references"][0]["page_number"] == 2
    assert fact_link["pdf_references"][0]["bbox"] == [60.0, 120.0, 420.0, 160.0]

    # Verify CALC link exposes formula + all underlying input pdf_references
    calc_link = body["claims"][1]["evidence_links"][0]
    assert calc_link["anchor_type"] == "CALCULATED_METRIC"
    assert len(calc_link["calculation_detail"]["inputs"]) == 2
    assert len(calc_link["pdf_references"]) == 2

    # Retrieve run history and detail
    hist = client.get("/api/v1/research/runs", params={"company_id": "comp_infy"})
    assert hist.status_code == 200
    assert hist.json()["runs"][0]["run_id"] == body["run_id"]
    detail = client.get(f"/api/v1/research/runs/{body['run_id']}")
    assert detail.status_code == 200

    # Deterministic-only execution
    det = client.post(
        "/api/v1/research/runs",
        json={
            "company_id": "comp_infy",
            "query_text": "revenue",
            "reporting_basis": "CONSOLIDATED",
            "execution_mode": "DETERMINISTIC_ONLY",
        },
        headers=headers,
    )
    assert det.status_code == 200
    assert det.json()["run_status"] == "COMPLETED_DETERMINISTIC_ONLY"

    # Honest LLM failure with secret redaction
    app.dependency_overrides[get_llm_provider_override] = lambda: _StubProvider(
        LLMTransportError("Upstream failed with AIzaSyDoNotLeakSecret1234567890", status_code=503)
    )
    failed = client.post(
        "/api/v1/research/runs",
        json={
            "company_id": "comp_infy",
            "query_text": "revenue",
            "reporting_basis": "CONSOLIDATED",
            "execution_mode": "LLM_SYNTHESIS",
        },
        headers=headers,
    )
    assert failed.status_code == 200
    fbody = failed.json()
    assert fbody["run_status"] == "FAILED"
    assert "AIzaSy" not in (fbody["error_summary"] or "")


def test_pdf_byte_range_render_bbox_traversal_and_cli_create_admin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, db_path, _ = _seed_t3_env(tmp_path)
    app = create_app(settings)
    client = TestClient(app)
    _login(client, "analyst_one", "StrongAnalystPassword!2026")

    # Byte-range PDF serving -> 206 Partial Content
    pdf_resp = client.get("/api/v1/documents/DOC-Q2/pdf", headers={"Range": "bytes=0-127"})
    assert pdf_resp.status_code == 206
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.headers.get("content-range", "").startswith("bytes 0-127/")
    assert pdf_resp.content.startswith(b"%PDF")

    # Rendered PNG with bbox highlight
    png_resp = client.get(
        "/api/v1/documents/DOC-Q2/pages/2/render",
        params={"bbox": "60,120,420,160"},
    )
    assert png_resp.status_code == 200
    assert png_resp.headers["content-type"] == "image/png"
    assert png_resp.content.startswith(b"\x89PNG")

    # Invalid page / bbox / missing document / path traversal
    assert client.get("/api/v1/documents/DOC-Q2/pages/0/render").status_code == 400
    assert client.get("/api/v1/documents/DOC-Q2/pages/99/render").status_code == 400
    assert client.get("/api/v1/documents/DOC-Q2/pages/1/render", params={"bbox": "bad"}).status_code == 400
    assert client.get("/api/v1/documents/NO-SUCH-DOC/pdf").status_code == 404
    assert client.get("/api/v1/documents/DOC-TRAVERSAL/pdf").status_code == 403

    # Local CLI create_admin via stdin (weak password rejected, strong succeeds)
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("short\n"))
    assert (
        create_admin_main(
            ["--username", "cli_admin", "--display-name", "CLI Admin", "--db-path", str(db_path), "--password-stdin"]
        )
        == 1
    )
    monkeypatch.setattr("sys.stdin", io.StringIO("StrongCliAdminPass!2026\n"))
    assert (
        create_admin_main(
            ["--username", "cli_admin", "--display-name", "CLI Admin", "--db-path", str(db_path), "--password-stdin"]
        )
        == 0
    )
    conn = sqlite3.connect(db_path)
    row = conn.execute("SELECT password_hash FROM users WHERE username = 'cli_admin'").fetchone()
    assert row is not None and row[0].startswith("scrypt$")
    assert "StrongCliAdminPass!2026" not in row[0]
    conn.close()


def test_s1_research_rate_limit_concurrency_and_exception_release(tmp_path: Path) -> None:
    import threading

    settings, db_path, corpus_dir = _seed_t3_env(tmp_path)
    strict_settings = Settings(
        sqlite_db_path=db_path,
        corpus_dir=corpus_dir,
        app_root=tmp_path,
        trusted_origins=parse_trusted_origins(TRUSTED_ORIGIN),
        cookie_secure=False,
        cookie_samesite="lax",
        session_ttl_hours=12,
        research_rate_limit_max=5,
        research_rate_limit_window_seconds=600,
        research_max_concurrency=1,
    )
    app = create_app(strict_settings)
    draft = DraftResearchBrief(
        claims=[
            DraftClaim(
                brief_section=BriefSection.FINANCIAL_SNAPSHOT,
                epistemic_class=ResearchEpistemicClass.VERIFIED_FACT,
                fact_attribution_kind=DraftFactAttributionKind.STATUTORY_FINANCIAL_FACT,
                claim_text="Consolidated Q2 FY27 revenue was INR 49,244 crore.",
                referenced_numbers=[
                    DraftReferencedNumber(anchor_id="fct_q2_rev", label="Revenue", value_text="49,244", unit="CRORES", reporting_period="FY2027-Q2")
                ],
                evidence_links=[
                    DraftEvidenceLink(anchor_kind=AnchorKind.FACT, anchor_id="fct_q2_rev", support_role=SupportRole.REPORTED_FACT)
                ],
            )
        ]
    )
    app.dependency_overrides[get_llm_provider_override] = lambda: _StubProvider(draft)
    client = TestClient(app)
    csrf = _login(client, "analyst_one", "StrongAnalystPassword!2026")
    headers = {"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": csrf}

    req_llm = {
        "company_id": "comp_infy",
        "query_text": "Q2 FY27 revenue",
        "reporting_basis": "CONSOLIDATED",
        "execution_mode": "LLM_SYNTHESIS",
    }
    # 5 LLM_SYNTHESIS requests succeed; 6th returns 429 with Retry-After
    for _ in range(5):
        r = client.post("/api/v1/research/runs", json=req_llm, headers=headers)
        assert r.status_code == 200, r.text
    sixth = client.post("/api/v1/research/runs", json=req_llm, headers=headers)
    assert sixth.status_code == 429
    assert sixth.json()["error"]["code"] == "RESEARCH_RATE_LIMITED"
    assert int(sixth.headers["retry-after"]) >= 1

    # DETERMINISTIC_ONLY is NOT blocked by the Gemini quota limit
    det = client.post(
        "/api/v1/research/runs",
        json={**req_llm, "execution_mode": "DETERMINISTIC_ONLY"},
        headers=headers,
    )
    assert det.status_code == 200
    assert det.json()["run_status"] == "COMPLETED_DETERMINISTIC_ONLY"

    # Concurrency limit -> 503 with Retry-After when slot held, then released cleanly
    guard = app.state.research_guard
    entered = threading.Event()
    release = threading.Event()

    def _hold_slot() -> None:
        with guard.llm_execution_slot(user_id="other_user"):
            entered.set()
            release.wait(timeout=5)

    holder = threading.Thread(target=_hold_slot)
    holder.start()
    assert entered.wait(timeout=2)
    try:
        busy = client.post("/api/v1/research/runs", json=req_llm, headers=headers)
        assert busy.status_code == 503
        assert busy.json()["error"]["code"] == "RESEARCH_CONCURRENCY_LIMIT"
        assert busy.headers.get("retry-after")
    finally:
        release.set()
        holder.join(timeout=2)

    # Semaphore released cleanly even after an exception inside slot
    with pytest.raises(RuntimeError, match="boom"):
        with guard.llm_execution_slot(user_id="fresh_user"):
            raise RuntimeError("boom")
    with guard.llm_execution_slot(user_id="fresh_user"):
        pass


def test_s2_resolve_app_root_and_container_safety(tmp_path: Path) -> None:
    from app.core.config import resolve_app_root

    explicit = tmp_path / "custom_root"
    explicit.mkdir()
    assert resolve_app_root(explicit) == explicit.resolve()
    assert resolve_app_root(env={"BL_APP_ROOT": str(explicit)}) == explicit.resolve()

    resolved_default = resolve_app_root(env={})
    assert resolved_default.is_dir()
    assert (resolved_default / "backend").is_dir() or (resolved_default / "app").is_dir()


def test_s3_s6_https_cookie_deletion_parity_security_headers_and_prod_docs(tmp_path: Path) -> None:
    settings, db_path, corpus_dir = _seed_t3_env(tmp_path)
    prod_settings = Settings(
        sqlite_db_path=db_path,
        corpus_dir=corpus_dir,
        app_root=tmp_path,
        environment="production",
        trusted_origins=parse_trusted_origins("https://app.example.com"),
        cookie_secure=True,
        cookie_samesite="lax",
        cookie_domain=".example.com",
        session_ttl_hours=12,
    )
    app = create_app(prod_settings)
    client = TestClient(app, base_url="https://api.example.com")

    # OpenAPI docs disabled in production mode
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404

    # Security headers present on health check
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert health.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in health.headers["content-security-policy"]
    assert "max-age=31536000" in health.headers["strict-transport-security"]

    # Login sets Cache-Control: no-store and HTTPS cookie attributes
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"username": "analyst_one", "password": "StrongAnalystPassword!2026"},
        headers={"Origin": "https://app.example.com"},
    )
    assert login_resp.status_code == 200
    assert login_resp.headers["cache-control"] == "no-store"
    csrf = login_resp.json()["csrf_token"]

    me_resp = client.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.headers["cache-control"] == "no-store"

    # Logout emits matching Secure, HttpOnly (session), SameSite=lax, Path=/, Domain=.example.com
    logout_resp = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": "https://app.example.com", "X-CSRF-Token": csrf},
    )
    assert logout_resp.status_code == 200
    assert logout_resp.headers["cache-control"] == "no-store"
    set_cookies = logout_resp.headers.get_list("set-cookie")
    session_del = next(c for c in set_cookies if c.startswith("bl_session="))
    csrf_del = next(c for c in set_cookies if c.startswith("bl_csrf="))
    for hdr in (session_del, csrf_del):
        low = hdr.lower()
        assert "secure" in low
        assert "samesite=lax" in low
        assert "path=/" in low
        assert "domain=.example.com" in low
        assert "max-age=0" in low
    assert "httponly" in session_del.lower()
    assert "httponly" not in csrf_del.lower()


def test_s4_two_tab_csrf_rotation_prevents_duplicate_run(tmp_path: Path) -> None:
    settings, db_path, _ = _seed_t3_env(tmp_path)
    app = create_app(settings)
    client = TestClient(app)

    tab1_csrf = _login(client, "analyst_one", "StrongAnalystPassword!2026")
    # Tab 2 rotates CSRF token
    rot = client.post("/api/v1/auth/csrf/rotate", headers={"Origin": TRUSTED_ORIGIN})
    assert rot.status_code == 200
    tab2_csrf = rot.json()["csrf_token"]
    assert tab2_csrf != tab1_csrf

    payload = {
        "company_id": "comp_infy",
        "query_text": "Q2 FY27 revenue",
        "reporting_basis": "CONSOLIDATED",
        "execution_mode": "DETERMINISTIC_ONLY",
    }
    # Tab 1 submits with stale token -> rejected 403 CSRF_TOKEN_INVALID, 0 runs persisted
    stale = client.post(
        "/api/v1/research/runs",
        json=payload,
        headers={"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": tab1_csrf},
    )
    assert stale.status_code == 403
    assert stale.json()["error"]["code"] == "CSRF_TOKEN_INVALID"

    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM research_runs").fetchone()[0] == 0
    conn.close()

    # Tab 1 recovers with rotated token -> exactly 1 run persisted
    ok = client.post(
        "/api/v1/research/runs",
        json=payload,
        headers={"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": tab2_csrf},
    )
    assert ok.status_code == 200
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM research_runs").fetchone()[0] == 1
    conn.close()


def test_s7_pdf_extension_validation_uppercase_and_symlink_escape(tmp_path: Path) -> None:
    settings, db_path, corpus_dir = _seed_t3_env(tmp_path)
    non_pdf = corpus_dir / "infosys" / "notes.txt"
    non_pdf.write_text("not a pdf", encoding="utf-8")
    upper_pdf = corpus_dir / "infosys" / "UPPER_Q2.PDF"
    _create_synthetic_pdf(upper_pdf, pages=1)

    conn = open_connection(db_path)
    try:
        insert_source_document(
            conn,
            document_id="DOC-NONPDF",
            company_id="comp_infy",
            source_organisation="NSE",
            source_url="https://example.org/notes.txt",
            original_filename="notes.txt",
            document_type=DocumentType.QUARTERLY_FINANCIAL_RESULTS,
            published_at="2026-10-23",
            retrieved_at="2026-12-19T10:00:00Z",
            financial_year="FY2027",
            reporting_period="FY2027-Q2",
            reporting_basis_scope="BOTH",
            sha256_hash="c" * 64,
            storage_rel_path="infosys/notes.txt",
            page_count=1,
            ingestion_status="EXTRACTED",
        )
        insert_source_document(
            conn,
            document_id="DOC-UPPERPDF",
            company_id="comp_infy",
            source_organisation="NSE",
            source_url="https://example.org/upper.pdf",
            original_filename="UPPER_Q2.PDF",
            document_type=DocumentType.QUARTERLY_FINANCIAL_RESULTS,
            published_at="2026-10-23",
            retrieved_at="2026-12-19T10:00:00Z",
            financial_year="FY2027",
            reporting_period="FY2027-Q2",
            reporting_basis_scope="BOTH",
            sha256_hash="d" * 64,
            storage_rel_path="infosys/UPPER_Q2.PDF",
            page_count=1,
            ingestion_status="EXTRACTED",
        )
        conn.commit()
    finally:
        conn.close()

    app = create_app(settings)
    client = TestClient(app)
    _login(client, "analyst_one", "StrongAnalystPassword!2026")

    # Non-PDF rejected with 403 DOCUMENT_TYPE_FORBIDDEN
    non_pdf_resp = client.get("/api/v1/documents/DOC-NONPDF/pdf")
    assert non_pdf_resp.status_code == 403
    assert non_pdf_resp.json()["error"]["code"] == "DOCUMENT_TYPE_FORBIDDEN"

    # Uppercase .PDF allowed cleanly
    upper_resp = client.get("/api/v1/documents/DOC-UPPERPDF/pdf")
    assert upper_resp.status_code == 200
    assert upper_resp.content.startswith(b"%PDF")

    # Symlink escape test (when OS allows symlink creation)
    symlink_path = corpus_dir / "infosys" / "escape_link.pdf"
    outside_target = tmp_path / "secret_outside.pdf"
    try:
        symlink_path.symlink_to(outside_target)
    except OSError:
        pytest.skip("OS policy does not permit unprivileged symlink creation in test environment.")

    conn = open_connection(db_path)
    try:
        insert_source_document(
            conn,
            document_id="DOC-SYMLINK",
            company_id="comp_infy",
            source_organisation="NSE",
            source_url="https://example.org/link.pdf",
            original_filename="escape_link.pdf",
            document_type=DocumentType.QUARTERLY_FINANCIAL_RESULTS,
            published_at="2026-10-23",
            retrieved_at="2026-12-19T10:00:00Z",
            financial_year="FY2027",
            reporting_period="FY2027-Q2",
            reporting_basis_scope="BOTH",
            sha256_hash="e" * 64,
            storage_rel_path="infosys/escape_link.pdf",
            page_count=1,
            ingestion_status="EXTRACTED",
        )
        conn.commit()
    finally:
        conn.close()

    sym_resp = client.get("/api/v1/documents/DOC-SYMLINK/pdf")
    assert sym_resp.status_code == 403
    assert sym_resp.json()["error"]["code"] == "DOCUMENT_PATH_FORBIDDEN"
