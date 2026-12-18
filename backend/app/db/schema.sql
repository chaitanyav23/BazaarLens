-- Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
-- Bazaar Lens v0.1 Minimal SQLite Schema (BL-05 / v4: WAL + STRICT + FTS5 + Composite Provenance FKs + Research Verification Contracts)
-- Physical table count: 9 physical STRICT relational tables + 1 FTS5 virtual table.
-- Reference: docs/data/evidence-model.md

-- 1. Companies (Scoped to Non-BFSI Corporations in v0.1)
CREATE TABLE IF NOT EXISTS companies (
    company_id              TEXT PRIMARY KEY,
    legal_name              TEXT NOT NULL,
    isin                    TEXT NOT NULL UNIQUE,
    nse_symbol              TEXT UNIQUE,
    bse_scrip_code          TEXT UNIQUE,
    sector                  TEXT NOT NULL,
    fy_end_month            INTEGER NOT NULL DEFAULT 3 CHECK (fy_end_month BETWEEN 1 AND 12),
    default_reporting_basis TEXT NOT NULL DEFAULT 'CONSOLIDATED'
                            CHECK (default_reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
    created_at              TEXT NOT NULL
) STRICT;

-- 2. Primary Source Documents (3 Supported Types in v0.1; bundled sections retain parent document_id)
CREATE TABLE IF NOT EXISTS source_documents (
    document_id             TEXT PRIMARY KEY,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    source_organisation     TEXT NOT NULL
                            CHECK (source_organisation IN ('NSE', 'BSE', 'COMPANY_IR', 'USER_UPLOAD')),
    source_url              TEXT NOT NULL,
    original_filename       TEXT NOT NULL,
    document_type           TEXT NOT NULL
                            CHECK (document_type IN (
                                'QUARTERLY_FINANCIAL_RESULTS',
                                'INVESTOR_PRESENTATION',
                                'ANNUAL_REPORT_SECTION'
                            )),
    published_at            TEXT NOT NULL,
    retrieved_at            TEXT NOT NULL,
    financial_year          TEXT NOT NULL,
    reporting_period        TEXT NOT NULL,
    reporting_basis_scope   TEXT NOT NULL
                            CHECK (reporting_basis_scope IN ('CONSOLIDATED', 'STANDALONE', 'BOTH', 'NARRATIVE')),
    document_version        TEXT NOT NULL DEFAULT 'v1',
    sha256_hash             TEXT NOT NULL UNIQUE,
    storage_rel_path        TEXT NOT NULL,
    page_count              INTEGER NOT NULL CHECK (page_count >= 1),
    ingestion_status        TEXT NOT NULL
                            CHECK (ingestion_status IN ('INGESTED', 'EXTRACTED', 'FLAGGED_SCANNED', 'FAILED')),
    status_notes            TEXT,
    UNIQUE (document_id, company_id)
) STRICT;

CREATE INDEX IF NOT EXISTS idx_source_docs_company_period
    ON source_documents(company_id, reporting_period, document_type);

-- 3. Evidence Spans (Direct Provenance Anchor + Dedicated section_role + Composite Company/Doc FK)
CREATE TABLE IF NOT EXISTS evidence_spans (
    span_rowid              INTEGER PRIMARY KEY AUTOINCREMENT,
    span_id                 TEXT NOT NULL UNIQUE,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    document_id             TEXT NOT NULL REFERENCES source_documents(document_id) ON DELETE RESTRICT,
    page_number             INTEGER NOT NULL CHECK (page_number >= 1),
    span_kind               TEXT NOT NULL
                            CHECK (span_kind IN ('TABLE_CELL', 'TABLE_ROW', 'COMMENTARY_BLOCK', 'FOOTNOTE')),
    section_role            TEXT NOT NULL DEFAULT 'UNCLASSIFIED'
                            CHECK (section_role IN (
                                'STATUTORY_FINANCIAL_STATEMENT',
                                'BUNDLED_PRESS_RELEASE',
                                'BUNDLED_FACT_SHEET',
                                'PRESENTATION_SLIDE',
                                'ANNUAL_REPORT_MDA',
                                'FOOTNOTE_OR_NOTE',
                                'UNCLASSIFIED'
                            )),
    section_heading         TEXT,
    bbox_json               TEXT,
    table_row_idx           INTEGER,
    table_col_idx           INTEGER,
    verbatim_quote          TEXT NOT NULL,
    extraction_method       TEXT NOT NULL,
    created_at              TEXT NOT NULL,
    UNIQUE (span_id, document_id, company_id),
    FOREIGN KEY (document_id, company_id)
        REFERENCES source_documents(document_id, company_id) ON DELETE RESTRICT
) STRICT;

CREATE INDEX IF NOT EXISTS idx_spans_doc_page
    ON evidence_spans(document_id, page_number);

CREATE INDEX IF NOT EXISTS idx_spans_company_role
    ON evidence_spans(company_id, section_role);

CREATE UNIQUE INDEX IF NOT EXISTS idx_spans_id_company
    ON evidence_spans(span_id, company_id);

-- External-Content FTS5 Virtual Table Directly Over evidence_spans
CREATE VIRTUAL TABLE IF NOT EXISTS evidence_spans_fts USING fts5(
    section_heading,
    verbatim_quote,
    content='evidence_spans',
    content_rowid='span_rowid',
    tokenize='unicode61 remove_diacritics 2'
);

-- Standard External-Content FTS5 Synchronisation Triggers
CREATE TRIGGER IF NOT EXISTS trg_evidence_spans_fts_ai
AFTER INSERT ON evidence_spans BEGIN
    INSERT INTO evidence_spans_fts(rowid, section_heading, verbatim_quote)
    VALUES (new.span_rowid, new.section_heading, new.verbatim_quote);
END;

CREATE TRIGGER IF NOT EXISTS trg_evidence_spans_fts_ad
AFTER DELETE ON evidence_spans BEGIN
    INSERT INTO evidence_spans_fts(evidence_spans_fts, rowid, section_heading, verbatim_quote)
    VALUES ('delete', old.span_rowid, old.section_heading, old.verbatim_quote);
END;

CREATE TRIGGER IF NOT EXISTS trg_evidence_spans_fts_au
AFTER UPDATE ON evidence_spans BEGIN
    INSERT INTO evidence_spans_fts(evidence_spans_fts, rowid, section_heading, verbatim_quote)
    VALUES ('delete', old.span_rowid, old.section_heading, old.verbatim_quote);
    INSERT INTO evidence_spans_fts(rowid, section_heading, verbatim_quote)
    VALUES (new.span_rowid, new.section_heading, new.verbatim_quote);
END;

-- 4. Financial Facts (Reported Source Components Only + Composite Provenance FKs)
CREATE TABLE IF NOT EXISTS financial_facts (
    fact_id                 TEXT PRIMARY KEY,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    document_id             TEXT NOT NULL REFERENCES source_documents(document_id) ON DELETE RESTRICT,
    evidence_span_id        TEXT NOT NULL REFERENCES evidence_spans(span_id) ON DELETE RESTRICT,
    metric_code             TEXT NOT NULL
                            CHECK (metric_code IN (
                                'REVENUE',
                                'OPERATING_PROFIT_REPORTED',
                                'EBITDA_REPORTED',
                                'PBT_BEFORE_EXCEPTIONAL',
                                'OTHER_INCOME',
                                'FINANCE_COSTS',
                                'FINANCE_COSTS_FINANCIAL_SERVICES',
                                'DEPRECIATION_AMORTISATION',
                                'PAT'
                            )),
    source_metric_label     TEXT NOT NULL,
    accounting_standard     TEXT NOT NULL
                            CHECK (accounting_standard IN ('IND_AS', 'IFRS_INR')),
    reporting_basis         TEXT NOT NULL
                            CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
    financial_year          TEXT NOT NULL,
    reporting_period        TEXT NOT NULL,
    period_type             TEXT NOT NULL CHECK (period_type IN ('Q', 'FY')),
    period_end              TEXT NOT NULL,
    raw_value_text          TEXT NOT NULL,
    currency                TEXT NOT NULL DEFAULT 'INR',
    raw_unit                TEXT NOT NULL
                            CHECK (raw_unit IN ('CRORES', 'LAKHS', 'MILLIONS', 'BILLIONS', 'THOUSANDS', 'ABSOLUTE')),
    scale_multiplier        TEXT NOT NULL,
    canonical_value_inr     TEXT NOT NULL,
    display_value_crores    TEXT NOT NULL,
    extraction_method       TEXT NOT NULL,
    validation_status       TEXT NOT NULL
                            CHECK (validation_status IN ('AUTO_VALIDATED', 'NEEDS_HUMAN_REVIEW', 'HUMAN_VERIFIED', 'REJECTED')),
    validation_notes        TEXT,
    created_at              TEXT NOT NULL,
    UNIQUE (fact_id, company_id, reporting_basis),
    FOREIGN KEY (document_id, company_id)
        REFERENCES source_documents(document_id, company_id) ON DELETE RESTRICT,
    FOREIGN KEY (evidence_span_id, document_id, company_id)
        REFERENCES evidence_spans(span_id, document_id, company_id) ON DELETE RESTRICT
) STRICT;

CREATE INDEX IF NOT EXISTS idx_facts_series
    ON financial_facts(company_id, reporting_basis, metric_code, reporting_period);

CREATE INDEX IF NOT EXISTS idx_facts_series_std
    ON financial_facts(company_id, reporting_basis, accounting_standard, metric_code, reporting_period);

CREATE UNIQUE INDEX IF NOT EXISTS idx_facts_id_company
    ON financial_facts(fact_id, company_id);

-- 5. Deterministic Calculated Metrics
CREATE TABLE IF NOT EXISTS calculated_metrics (
    calc_id                 TEXT PRIMARY KEY,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    reporting_basis         TEXT NOT NULL CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
    accounting_basis        TEXT NOT NULL CHECK (accounting_basis IN ('IFRS_INR', 'IND_AS', 'CROSS_STANDARD')),
    calc_metric_code        TEXT NOT NULL
                            CHECK (calc_metric_code IN (
                                'EBITDA_DERIVED',
                                'OPERATING_PROFIT_DERIVED',
                                'OPERATING_MARGIN_PCT',
                                'REVENUE_YOY_PCT',
                                'REVENUE_QOQ_PCT',
                                'OP_PROFIT_YOY_PCT',
                                'OP_PROFIT_QOQ_PCT',
                                'PAT_YOY_PCT',
                                'PAT_QOQ_PCT',
                                'OP_MARGIN_YOY_BPS',
                                'OP_MARGIN_QOQ_BPS'
                            )),
    formula_version         TEXT NOT NULL,
    metric_definition_note  TEXT NOT NULL,
    reporting_period        TEXT NOT NULL,
    comparison_period       TEXT,
    formula_expression      TEXT NOT NULL,
    computation_status      TEXT NOT NULL
                            CHECK (computation_status IN (
                                'COMPUTED',
                                'NOT_COMPARABLE_MISSING_PERIOD',
                                'NOT_APPLICABLE_NON_POSITIVE_BASE',
                                'DEFINITION_MISMATCH',
                                'CONFLICTING_INPUTS',
                                'UNVALIDATED_INPUT'
                            )),
    output_value            TEXT,
    output_unit             TEXT NOT NULL CHECK (output_unit IN ('INR_CRORES', 'PERCENT', 'BPS')),
    computed_at             TEXT NOT NULL,
    UNIQUE (calc_id, company_id, reporting_basis)
) STRICT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_calc_metrics_identity
    ON calculated_metrics(
        company_id,
        reporting_basis,
        accounting_basis,
        calc_metric_code,
        formula_version,
        reporting_period,
        COALESCE(comparison_period, '')
    );

CREATE UNIQUE INDEX IF NOT EXISTS idx_calcs_id_company
    ON calculated_metrics(calc_id, company_id);

-- 6. Transitive Provenance Links for Calculated Metrics
CREATE TABLE IF NOT EXISTS calculated_metric_inputs (
    calc_id                 TEXT NOT NULL REFERENCES calculated_metrics(calc_id) ON DELETE RESTRICT,
    input_role              TEXT NOT NULL,
    fact_id                 TEXT NOT NULL REFERENCES financial_facts(fact_id) ON DELETE RESTRICT,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    reporting_basis         TEXT NOT NULL CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
    PRIMARY KEY (calc_id, input_role),
    FOREIGN KEY (calc_id, company_id, reporting_basis)
        REFERENCES calculated_metrics(calc_id, company_id, reporting_basis) ON DELETE RESTRICT,
    FOREIGN KEY (fact_id, company_id, reporting_basis)
        REFERENCES financial_facts(fact_id, company_id, reporting_basis) ON DELETE RESTRICT
) STRICT;

-- 7. Research Brief Synthesis Runs
CREATE TABLE IF NOT EXISTS research_runs (
    run_id                  TEXT PRIMARY KEY,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    reporting_basis         TEXT NOT NULL CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
    focus_period            TEXT NOT NULL,
    query_text              TEXT NOT NULL,
    execution_mode          TEXT NOT NULL
                            CHECK (execution_mode IN (
                                'LLM_SYNTHESIS',
                                'DETERMINISTIC_ONLY',
                                'DETERMINISTIC_FALLBACK'
                            )),
    prompt_version          TEXT NOT NULL,
    selected_doc_ids_json   TEXT NOT NULL,
    llm_provider            TEXT NOT NULL,
    llm_model_id            TEXT NOT NULL,
    run_status              TEXT NOT NULL
                            CHECK (run_status IN (
                                'COMPLETED_CHECKS_PASSED',
                                'COMPLETED_WITH_DOWNGRADES',
                                'COMPLETED_DETERMINISTIC_ONLY',
                                'COMPLETED_DETERMINISTIC_FALLBACK',
                                'FAILED'
                            )),
    input_tokens            INTEGER,
    output_tokens           INTEGER,
    latency_ms              INTEGER,
    error_summary           TEXT,
    created_at              TEXT NOT NULL,
    UNIQUE (run_id, company_id)
) STRICT;

CREATE INDEX IF NOT EXISTS idx_research_runs_company_created
    ON research_runs(company_id, created_at DESC);

-- 8. Generated Claims (Separates Mechanical Check Status from Independent Semantic Review)
CREATE TABLE IF NOT EXISTS generated_claims (
    claim_id                    TEXT PRIMARY KEY,
    run_id                      TEXT NOT NULL REFERENCES research_runs(run_id) ON DELETE RESTRICT,
    company_id                  TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    brief_section               TEXT NOT NULL
                                CHECK (brief_section IN (
                                    'FINANCIAL_SNAPSHOT',
                                    'NARRATIVE_VS_NUMBERS',
                                    'DEFINITION_AND_SCOPE_NOTES',
                                    'UNRESOLVED_UNCERTAINTIES'
                                )),
    display_order               INTEGER NOT NULL,
    epistemic_class             TEXT NOT NULL
                                CHECK (epistemic_class IN (
                                    'VERIFIED_FACT',
                                    'CALCULATED_METRIC',
                                    'MODEL_INTERPRETATION',
                                    'UNRESOLVED_UNCERTAINTY'
                                )),
    fact_attribution_kind       TEXT
                                CHECK (fact_attribution_kind IS NULL OR fact_attribution_kind IN (
                                    'STATUTORY_FINANCIAL_FACT',
                                    'SOURCE_ATTRIBUTED_MANAGEMENT_STATEMENT'
                                )),
    narrative_verdict           TEXT
                                CHECK (narrative_verdict IS NULL OR narrative_verdict IN (
                                    'SUPPORTED',
                                    'PARTIALLY_SUPPORTED',
                                    'CONTRADICTED',
                                    'INSUFFICIENT_EVIDENCE'
                                )),
    verdict_provenance          TEXT
                                CHECK (verdict_provenance IS NULL OR verdict_provenance IN (
                                    'MODEL_ASSESSED',
                                    'DETERMINISTIC_SYSTEM',
                                    'HUMAN_REVIEWED'
                                )),
    claim_text                  TEXT NOT NULL,
    deterministic_check_status  TEXT NOT NULL
                                CHECK (deterministic_check_status IN (
                                    'DETERMINISTIC_CHECKS_PASSED',
                                    'DETERMINISTIC_CHECKS_FAILED',
                                    'REJECTED_POLICY_VIOLATION'
                                )),
    semantic_review_status      TEXT NOT NULL DEFAULT 'NOT_REVIEWED'
                                CHECK (semantic_review_status IN (
                                    'NOT_REVIEWED',
                                    'SEMANTICALLY_REVIEWED'
                                )),
    referenced_numbers_json     TEXT,
    evidence_gap_type           TEXT
                                CHECK (evidence_gap_type IS NULL OR evidence_gap_type IN (
                                    'NO_EVIDENCE_FOUND_IN_CURRENT_CORPUS',
                                    'EVIDENCE_NOT_EXTRACTED_IN_V01_SCOPE',
                                    'DOCUMENT_QUARANTINED_SCANNED',
                                    'METRIC_NOT_REPORTED_IN_INSPECTED_DOCUMENTS',
                                    'ABSENT_FROM_STRUCTURED_FINANCIAL_RECORDS'
                                )),
    verification_notes          TEXT,
    CHECK ((narrative_verdict IS NULL) = (verdict_provenance IS NULL)),
    CHECK (
        (epistemic_class = 'VERIFIED_FACT' AND fact_attribution_kind IS NOT NULL)
        OR (epistemic_class != 'VERIFIED_FACT' AND fact_attribution_kind IS NULL)
    ),
    UNIQUE (claim_id, company_id),
    FOREIGN KEY (run_id, company_id)
        REFERENCES research_runs(run_id, company_id) ON DELETE RESTRICT
) STRICT;

CREATE INDEX IF NOT EXISTS idx_generated_claims_run_order
    ON generated_claims(run_id, brief_section, display_order);

-- 9. Claim Evidence Links (Single-Anchor XOR + Composite Company Provenance FKs)
CREATE TABLE IF NOT EXISTS claim_evidence_links (
    link_id                 TEXT PRIMARY KEY,
    claim_id                TEXT NOT NULL REFERENCES generated_claims(claim_id) ON DELETE RESTRICT,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    support_role            TEXT NOT NULL
                            CHECK (support_role IN (
                                'MANAGEMENT_NARRATIVE',
                                'REPORTED_FACT',
                                'SUPPORTING_CALCULATION',
                                'FOOTNOTE_CONTEXT'
                            )),
    basis_match_status      TEXT NOT NULL
                            CHECK (basis_match_status IN (
                                'MATCHES_RUN_BASIS',
                                'CROSS_SCOPE_CONTEXT_ONLY'
                            )),
    span_id                 TEXT REFERENCES evidence_spans(span_id) ON DELETE RESTRICT,
    fact_id                 TEXT REFERENCES financial_facts(fact_id) ON DELETE RESTRICT,
    calc_id                 TEXT REFERENCES calculated_metrics(calc_id) ON DELETE RESTRICT,
    CHECK (((span_id IS NOT NULL) + (fact_id IS NOT NULL) + (calc_id IS NOT NULL)) = 1),
    FOREIGN KEY (claim_id, company_id)
        REFERENCES generated_claims(claim_id, company_id) ON DELETE RESTRICT,
    FOREIGN KEY (span_id, company_id)
        REFERENCES evidence_spans(span_id, company_id) ON DELETE RESTRICT,
    FOREIGN KEY (fact_id, company_id)
        REFERENCES financial_facts(fact_id, company_id) ON DELETE RESTRICT,
    FOREIGN KEY (calc_id, company_id)
        REFERENCES calculated_metrics(calc_id, company_id) ON DELETE RESTRICT
) STRICT;

CREATE INDEX IF NOT EXISTS idx_claim_links_claim
    ON claim_evidence_links(claim_id);
