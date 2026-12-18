-- Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
-- Bazaar Lens SQLite Schema (FA-3 / v5: WAL + STRICT + FTS5 + Formula Lineage + Lifecycle Governance + Event Log)
-- Physical table count: 14 physical STRICT relational tables + 1 FTS5 virtual table.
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
    row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
) STRICT;

-- 2. Primary Source Documents (Lifecycle-governed + composite parent identity)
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
    lifecycle_status        TEXT NOT NULL DEFAULT 'ACTIVE'
                            CHECK (lifecycle_status IN ('ACTIVE', 'ARCHIVED', 'SUPERSEDED')),
    superseded_by_document_id TEXT,
    status_notes            TEXT,
    row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK (
        (
            lifecycle_status = 'SUPERSEDED'
            AND superseded_by_document_id IS NOT NULL
            AND superseded_by_document_id != document_id
        )
        OR (
            lifecycle_status != 'SUPERSEDED'
            AND superseded_by_document_id IS NULL
        )
    ),
    UNIQUE (document_id, company_id),
    FOREIGN KEY (superseded_by_document_id, company_id)
        REFERENCES source_documents(document_id, company_id) ON DELETE RESTRICT
) STRICT;

CREATE INDEX IF NOT EXISTS idx_source_docs_company_period
    ON source_documents(company_id, reporting_period, document_type);

CREATE INDEX IF NOT EXISTS idx_source_docs_company_lifecycle
    ON source_documents(company_id, lifecycle_status);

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

-- 4. Financial Facts (Reported Source Components Only + Strict Accounting Standard + Composite Provenance FKs)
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
    row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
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

-- 5. Deterministic Calculated Metrics (Formula Lineage + Revision + Terminal Immutability + Deferred Semantic Supersession FK)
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
    formula_lineage_id      TEXT NOT NULL CHECK (length(trim(formula_lineage_id)) > 0),
    formula_version         TEXT NOT NULL,
    calc_revision           INTEGER NOT NULL DEFAULT 1 CHECK (calc_revision >= 1),
    metric_definition_note  TEXT NOT NULL,
    reporting_period        TEXT NOT NULL,
    comparison_period       TEXT,
    comparison_period_key   TEXT NOT NULL DEFAULT '' CHECK (comparison_period_key = COALESCE(comparison_period, '')),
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
    lifecycle_status        TEXT NOT NULL DEFAULT 'ACTIVE'
                            CHECK (lifecycle_status IN ('ACTIVE', 'SUPERSEDED', 'RETIRED')),
    superseded_at           TEXT,
    superseded_by_calc_id   TEXT,
    retired_at              TEXT,
    retirement_reason       TEXT
                            CHECK (retirement_reason IS NULL OR retirement_reason IN (
                                'SOURCE_DOCUMENT_ARCHIVED',
                                'SOURCE_DOCUMENT_SUPERSEDED',
                                'FORMULA_LINEAGE_DEPRECATED',
                                'SUPERSEDED_WITHOUT_REPLACEMENT',
                                'MANUAL_ADMIN_RETIREMENT'
                            )),
    CHECK (
        (
            lifecycle_status = 'ACTIVE'
            AND superseded_at IS NULL
            AND superseded_by_calc_id IS NULL
            AND retired_at IS NULL
            AND retirement_reason IS NULL
        )
        OR (
            lifecycle_status = 'SUPERSEDED'
            AND superseded_at IS NOT NULL
            AND superseded_by_calc_id IS NOT NULL
            AND superseded_by_calc_id != calc_id
            AND retired_at IS NULL
            AND retirement_reason IS NULL
        )
        OR (
            lifecycle_status = 'RETIRED'
            AND superseded_at IS NULL
            AND superseded_by_calc_id IS NULL
            AND retired_at IS NOT NULL
            AND retirement_reason IS NOT NULL
        )
    ),
    UNIQUE (calc_id, company_id, reporting_basis),
    UNIQUE (
        calc_id,
        company_id,
        reporting_basis,
        accounting_basis,
        calc_metric_code,
        formula_lineage_id,
        reporting_period,
        comparison_period_key
    ),
    FOREIGN KEY (
        superseded_by_calc_id,
        company_id,
        reporting_basis,
        accounting_basis,
        calc_metric_code,
        formula_lineage_id,
        reporting_period,
        comparison_period_key
    ) REFERENCES calculated_metrics(
        calc_id,
        company_id,
        reporting_basis,
        accounting_basis,
        calc_metric_code,
        formula_lineage_id,
        reporting_period,
        comparison_period_key
    ) ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED
) STRICT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_calc_metrics_active_lineage
    ON calculated_metrics(
        company_id,
        reporting_basis,
        accounting_basis,
        calc_metric_code,
        formula_lineage_id,
        reporting_period,
        comparison_period_key
    )
    WHERE lifecycle_status = 'ACTIVE';

CREATE UNIQUE INDEX IF NOT EXISTS idx_calc_metrics_lineage_revision
    ON calculated_metrics(
        company_id,
        reporting_basis,
        accounting_basis,
        calc_metric_code,
        formula_lineage_id,
        reporting_period,
        comparison_period_key,
        calc_revision
    );

CREATE UNIQUE INDEX IF NOT EXISTS idx_calcs_id_company
    ON calculated_metrics(calc_id, company_id);

CREATE INDEX IF NOT EXISTS idx_calc_metrics_superseded_by
    ON calculated_metrics(superseded_by_calc_id)
    WHERE superseded_by_calc_id IS NOT NULL;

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

-- Triggers T1-T11: Calculation Terminal Immutability, Supersession Integrity & REPLACE Protection
-- T1: Reject any UPDATE on an already-terminal (SUPERSEDED or RETIRED) row
CREATE TRIGGER IF NOT EXISTS trg_calc_metrics_terminal_no_update
BEFORE UPDATE ON calculated_metrics
WHEN OLD.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
BEGIN
    SELECT RAISE(ABORT, 'Terminal calculated_metrics rows (SUPERSEDED or RETIRED) are immutable');
END;

-- T2: Reject DELETE of any terminal row
CREATE TRIGGER IF NOT EXISTS trg_calc_metrics_terminal_no_delete
BEFORE DELETE ON calculated_metrics
WHEN OLD.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
BEGIN
    SELECT RAISE(ABORT, 'Terminal calculated_metrics rows (SUPERSEDED or RETIRED) cannot be deleted');
END;

-- T3: Reject mutating any semantic/value/identity field when transitioning ACTIVE -> SUPERSEDED or RETIRED
CREATE TRIGGER IF NOT EXISTS trg_calc_metrics_no_mutation_on_terminal_transition
BEFORE UPDATE ON calculated_metrics
WHEN OLD.lifecycle_status = 'ACTIVE'
  AND NEW.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
  AND (
      NEW.calc_id != OLD.calc_id
      OR NEW.company_id != OLD.company_id
      OR NEW.reporting_basis != OLD.reporting_basis
      OR NEW.accounting_basis != OLD.accounting_basis
      OR NEW.calc_metric_code != OLD.calc_metric_code
      OR NEW.formula_lineage_id != OLD.formula_lineage_id
      OR NEW.formula_version != OLD.formula_version
      OR NEW.calc_revision != OLD.calc_revision
      OR NEW.metric_definition_note != OLD.metric_definition_note
      OR NEW.reporting_period != OLD.reporting_period
      OR NEW.comparison_period IS NOT OLD.comparison_period
      OR NEW.comparison_period_key != OLD.comparison_period_key
      OR NEW.formula_expression != OLD.formula_expression
      OR NEW.computation_status != OLD.computation_status
      OR NEW.output_value IS NOT OLD.output_value
      OR NEW.output_unit != OLD.output_unit
      OR NEW.computed_at != OLD.computed_at
  )
BEGIN
    SELECT RAISE(ABORT, 'Cannot mutate calculation fields while transitioning to SUPERSEDED or RETIRED');
END;

-- T4: Reject inserting a row directly into a terminal state
CREATE TRIGGER IF NOT EXISTS trg_calc_metrics_no_direct_terminal_insert
BEFORE INSERT ON calculated_metrics
WHEN NEW.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
BEGIN
    SELECT RAISE(ABORT, 'New calculated_metrics rows must be inserted as ACTIVE');
END;

-- T5: Validate replacement row inserted after Step 1 supersession update
CREATE TRIGGER IF NOT EXISTS trg_calc_metrics_supersession_replacement_valid
AFTER INSERT ON calculated_metrics
WHEN EXISTS (
    SELECT 1 FROM calculated_metrics AS old_row
    WHERE old_row.superseded_by_calc_id = NEW.calc_id
      AND (NEW.lifecycle_status != 'ACTIVE' OR NEW.calc_revision <= old_row.calc_revision)
)
BEGIN
    SELECT RAISE(ABORT, 'Superseding calculated_metrics replacement must be ACTIVE with strictly higher calc_revision');
END;

-- T6: Validate replacement row if it already exists at Step 1 supersession update
CREATE TRIGGER IF NOT EXISTS trg_calc_metrics_supersession_target_check
AFTER UPDATE OF lifecycle_status, superseded_by_calc_id ON calculated_metrics
WHEN NEW.lifecycle_status = 'SUPERSEDED'
  AND EXISTS (
      SELECT 1 FROM calculated_metrics AS repl
      WHERE repl.calc_id = NEW.superseded_by_calc_id
        AND (repl.lifecycle_status != 'ACTIVE' OR repl.calc_revision <= NEW.calc_revision)
  )
BEGIN
    SELECT RAISE(ABORT, 'Superseding calculated_metrics target must be ACTIVE with strictly higher calc_revision');
END;

-- T7: Reject INSERT (including INSERT OR REPLACE) of calculated_metric_inputs for terminal calculations
CREATE TRIGGER IF NOT EXISTS trg_calc_inputs_no_insert_on_terminal
BEFORE INSERT ON calculated_metric_inputs
WHEN EXISTS (
    SELECT 1 FROM calculated_metrics AS cm
    WHERE cm.calc_id = NEW.calc_id
      AND cm.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
)
BEGIN
    SELECT RAISE(ABORT, 'Cannot insert inputs for a terminal (SUPERSEDED or RETIRED) calculated metric');
END;

-- T8: Reject UPDATE of calculated_metric_inputs belonging to terminal calculations
CREATE TRIGGER IF NOT EXISTS trg_calc_inputs_no_update_on_terminal
BEFORE UPDATE ON calculated_metric_inputs
WHEN EXISTS (
    SELECT 1 FROM calculated_metrics AS cm
    WHERE (cm.calc_id = OLD.calc_id OR cm.calc_id = NEW.calc_id)
      AND cm.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
)
BEGIN
    SELECT RAISE(ABORT, 'Cannot update inputs for a terminal (SUPERSEDED or RETIRED) calculated metric');
END;

-- T9: Reject DELETE of calculated_metric_inputs belonging to terminal calculations
CREATE TRIGGER IF NOT EXISTS trg_calc_inputs_no_delete_on_terminal
BEFORE DELETE ON calculated_metric_inputs
WHEN EXISTS (
    SELECT 1 FROM calculated_metrics AS cm
    WHERE cm.calc_id = OLD.calc_id
      AND cm.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
)
BEGIN
    SELECT RAISE(ABORT, 'Cannot delete inputs for a terminal (SUPERSEDED or RETIRED) calculated metric');
END;

-- T10: Protect terminal calculated_metrics rows against INSERT OR REPLACE / REPLACE INTO
CREATE TRIGGER IF NOT EXISTS trg_calc_metrics_no_replace_terminal
BEFORE INSERT ON calculated_metrics
WHEN EXISTS (
    SELECT 1 FROM calculated_metrics AS existing
    WHERE existing.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
      AND (
          existing.calc_id = NEW.calc_id
          OR (
              existing.company_id = NEW.company_id
              AND existing.reporting_basis = NEW.reporting_basis
              AND existing.accounting_basis = NEW.accounting_basis
              AND existing.calc_metric_code = NEW.calc_metric_code
              AND existing.formula_lineage_id = NEW.formula_lineage_id
              AND existing.reporting_period = NEW.reporting_period
              AND existing.comparison_period_key = NEW.comparison_period_key
              AND existing.calc_revision = NEW.calc_revision
          )
      )
)
BEGIN
    SELECT RAISE(ABORT, 'Prohibited: cannot INSERT OR REPLACE an existing SUPERSEDED or RETIRED calculated_metrics row');
END;

-- T11: Protect terminal calculated_metrics rows against UPDATE OR REPLACE conflicts
CREATE TRIGGER IF NOT EXISTS trg_calc_metrics_no_update_or_replace_terminal
BEFORE UPDATE ON calculated_metrics
WHEN EXISTS (
    SELECT 1 FROM calculated_metrics AS existing
    WHERE existing.rowid != OLD.rowid
      AND existing.lifecycle_status IN ('SUPERSEDED', 'RETIRED')
      AND (
          existing.calc_id = NEW.calc_id
          OR (
              existing.company_id = NEW.company_id
              AND existing.reporting_basis = NEW.reporting_basis
              AND existing.accounting_basis = NEW.accounting_basis
              AND existing.calc_metric_code = NEW.calc_metric_code
              AND existing.formula_lineage_id = NEW.formula_lineage_id
              AND existing.reporting_period = NEW.reporting_period
              AND existing.comparison_period_key = NEW.comparison_period_key
              AND existing.calc_revision = NEW.calc_revision
          )
      )
)
BEGIN
    SELECT RAISE(ABORT, 'Prohibited: cannot UPDATE OR REPLACE into an existing SUPERSEDED or RETIRED calculated_metrics row');
END;

-- 7. Research Brief Synthesis Runs (FA-4 Honest-Failure Semantics)
CREATE TABLE IF NOT EXISTS research_runs (
    run_id                  TEXT PRIMARY KEY,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    reporting_basis         TEXT NOT NULL CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
    focus_period            TEXT NOT NULL,
    query_text              TEXT NOT NULL,
    execution_mode          TEXT NOT NULL
                            CHECK (execution_mode IN (
                                'LLM_SYNTHESIS',
                                'DETERMINISTIC_ONLY'
                            )),
    prompt_version          TEXT NOT NULL,
    selected_doc_ids_json   TEXT NOT NULL CHECK (json_valid(selected_doc_ids_json)),
    llm_provider            TEXT NOT NULL,
    llm_model_id            TEXT NOT NULL,
    run_status              TEXT NOT NULL
                            CHECK (run_status IN (
                                'COMPLETED_CHECKS_PASSED',
                                'COMPLETED_WITH_DOWNGRADES',
                                'COMPLETED_DETERMINISTIC_ONLY',
                                'FAILED'
                            )),
    input_tokens            INTEGER,
    output_tokens           INTEGER,
    latency_ms              INTEGER,
    error_summary           TEXT,
    initiated_by_user_id    TEXT REFERENCES users(user_id) ON DELETE SET NULL,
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

-- 10. Users (LAN Authentication Principals)
CREATE TABLE IF NOT EXISTS users (
    user_id                 TEXT PRIMARY KEY,
    username                TEXT NOT NULL UNIQUE CHECK (length(trim(username)) >= 3),
    display_name            TEXT NOT NULL,
    role                    TEXT NOT NULL CHECK (role IN ('ADMIN', 'ANALYST', 'VIEWER')),
    password_hash           TEXT NOT NULL,
    is_active               INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL
) STRICT;

-- 11. Sessions (Hash-Only Session & CSRF Token Persistence)
CREATE TABLE IF NOT EXISTS sessions (
    session_id              TEXT PRIMARY KEY,
    user_id                 TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    token_sha256            TEXT NOT NULL UNIQUE CHECK (length(token_sha256) = 64),
    csrf_token_sha256       TEXT NOT NULL CHECK (length(csrf_token_sha256) = 64),
    created_at              TEXT NOT NULL,
    expires_at              TEXT NOT NULL,
    last_seen_at            TEXT NOT NULL,
    revoked_at              TEXT,
    user_agent              TEXT,
    client_ip               TEXT
) STRICT;

CREATE INDEX IF NOT EXISTS idx_sessions_user_active
    ON sessions(user_id, revoked_at, expires_at);

-- 12. Processing Jobs (Long-Running Ingestion, Recalculation & Synthesis State)
CREATE TABLE IF NOT EXISTS processing_jobs (
    job_id                  TEXT PRIMARY KEY,
    job_type                TEXT NOT NULL
                            CHECK (job_type IN (
                                'PDF_INGESTION',
                                'FINANCIAL_RECALCULATION',
                                'RESEARCH_SYNTHESIS',
                                'DOCUMENT_ARCHIVE_CASCADE',
                                'DATABASE_BACKUP'
                            )),
    company_id              TEXT REFERENCES companies(company_id) ON DELETE RESTRICT,
    document_id             TEXT REFERENCES source_documents(document_id) ON DELETE RESTRICT,
    initiated_by_user_id    TEXT REFERENCES users(user_id) ON DELETE SET NULL,
    status                  TEXT NOT NULL
                            CHECK (status IN (
                                'QUEUED',
                                'RUNNING',
                                'SUCCEEDED',
                                'FAILED',
                                'CANCELLED',
                                'INTERRUPTED_BY_RESTART'
                            )),
    progress_pct            INTEGER NOT NULL DEFAULT 0 CHECK (progress_pct BETWEEN 0 AND 100),
    payload_json            TEXT NOT NULL CHECK (json_valid(payload_json)),
    result_summary_json     TEXT CHECK (result_summary_json IS NULL OR json_valid(result_summary_json)),
    error_summary           TEXT,
    row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    created_at              TEXT NOT NULL,
    started_at              TEXT,
    finished_at             TEXT,
    updated_at              TEXT NOT NULL,
    FOREIGN KEY (document_id, company_id)
        REFERENCES source_documents(document_id, company_id) ON DELETE RESTRICT
) STRICT;

CREATE INDEX IF NOT EXISTS idx_processing_jobs_status_created
    ON processing_jobs(status, created_at DESC);

-- 13. Application Settings & System Watermarks (system.* protected by repository write guard)
CREATE TABLE IF NOT EXISTS app_settings (
    setting_key             TEXT PRIMARY KEY CHECK (length(trim(setting_key)) > 0),
    value_json              TEXT NOT NULL CHECK (json_valid(value_json)),
    description             TEXT,
    updated_by_user_id      TEXT REFERENCES users(user_id) ON DELETE SET NULL,
    row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    updated_at              TEXT NOT NULL
) STRICT;

INSERT OR IGNORE INTO app_settings (
    setting_key,
    value_json,
    description,
    updated_by_user_id,
    row_version,
    updated_at
) VALUES (
    'system.change_events_watermark',
    '{"min_available_event_id": 0, "pruned_through_event_id": 0, "total_pruned": 0, "last_pruned_at": null}',
    'System-managed watermark for change_events retention pruning and SSE resync detection.',
    NULL,
    1,
    '1970-01-01T00:00:00Z'
);

-- 14. Change Events (Bounded <= 4096-byte JSON Payload Log for Multi-Device SSE Sync)
CREATE TABLE IF NOT EXISTS change_events (
    event_id                INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type              TEXT NOT NULL CHECK (length(trim(event_type)) > 0),
    entity_type             TEXT NOT NULL
                            CHECK (entity_type IN (
                                'COMPANY',
                                'SOURCE_DOCUMENT',
                                'FINANCIAL_FACT',
                                'CALCULATED_METRIC',
                                'RESEARCH_RUN',
                                'PROCESSING_JOB',
                                'APP_SETTING',
                                'SYSTEM'
                            )),
    entity_id               TEXT NOT NULL,
    company_id              TEXT REFERENCES companies(company_id) ON DELETE RESTRICT,
    actor_user_id           TEXT REFERENCES users(user_id) ON DELETE SET NULL,
    payload_json            TEXT NOT NULL
                            CHECK (json_valid(payload_json) AND length(CAST(payload_json AS BLOB)) <= 4096),
    created_at              TEXT NOT NULL
) STRICT;

CREATE INDEX IF NOT EXISTS idx_change_events_company_event
    ON change_events(company_id, event_id);

CREATE INDEX IF NOT EXISTS idx_change_events_created
    ON change_events(created_at);
