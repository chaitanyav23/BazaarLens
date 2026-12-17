# Bazaar Lens — Data and Evidence Model Specification

**Document ID:** `BL-DATA-001`
**Version:** `1.2.0` (BL-02.1 — Minimal 9-Table `STRICT` Schema + Composite Provenance FKs)
**Date:** 17 December 2026
**Status:** Active Data & Evidence Model (Implemented & Migrated in `BL-02.1`; Populated for Infosys in `BL-03`)
**Companion Documents:** [architecture.md](../architecture/architecture.md) · [PRD.md](../product/PRD.md)

---

## 1. Design Goal: Minimum Schema with Unbroken Provenance

For the 24–25 December 2026 prototype, the database schema is stripped down to the **minimum 9 physical relational `STRICT` tables (+ 1 `FTS5` virtual table)** required to execute the primary 8-step workflow while enforcing four structural rules:

1. **No Orphaned or Cross-Contaminated Financial Facts:** `evidence_spans` enforces a composite `FOREIGN KEY (document_id, company_id)` against `source_documents(document_id, company_id)`, and `financial_facts` enforces both `FOREIGN KEY (document_id, company_id)` and `FOREIGN KEY (evidence_span_id, document_id, company_id)` against `evidence_spans(span_id, document_id, company_id)` (`ON DELETE RESTRICT`). SQLite structurally rejects any cross-company or cross-document provenance mismatch even under direct SQL writes.
2. **Dedicated Section-Level Classification:** `evidence_spans.section_role` stores constrained section roles (`STATUTORY_FINANCIAL_STATEMENT`, `BUNDLED_PRESS_RELEASE`, `BUNDLED_FACT_SHEET`, `PRESENTATION_SLIDE`, `ANNUAL_REPORT_MDA`, `FOOTNOTE_OR_NOTE`, `UNCLASSIFIED` default) while `evidence_spans.section_heading` stores the clean human-readable heading—allowing bundled filings (such as Infosys NSE Board Meeting Outcome PDFs) to retain a single authoritative `source_documents.document_id` and enabling SQL-level `section_role` filtering before `LIMIT`/`OFFSET`.
3. **Explicit Source Definition & Transitive Calculation Lineage:** `financial_facts` records verbatim `source_metric_label` and reported source components (including `OTHER_INCOME` and `FINANCE_COSTS_FINANCIAL_SERVICES`) without assuming a universal EBITDA formula. `calculated_metrics` links via `calculated_metric_inputs` to the exact underlying `financial_facts` rows used in any derived operating profit/EBITDA, operating margin, or YoY/QoQ comparison.
4. **Four-Tier Epistemic Claim Binding:** Every row in `generated_claims` carries an explicit `epistemic_class` (`VERIFIED_FACT`, `CALCULATED_METRIC`, `MODEL_INTERPRETATION`, `UNRESOLVED_UNCERTAINTY`) and links via `claim_evidence_links` to supporting spans, facts, or calculations.

---

## 2. Lean Entity-Relationship Diagram (`v0.1`)

```mermaid
erDiagram
    COMPANIES ||--o{ SOURCE_DOCUMENTS : "has filings"
    COMPANIES ||--o{ FINANCIAL_FACTS : "reports"
    COMPANIES ||--o{ CALCULATED_METRICS : "has computed"
    COMPANIES ||--o{ RESEARCH_RUNS : "analysed in"

    SOURCE_DOCUMENTS ||--o{ EVIDENCE_SPANS : "contains page spans"
    EVIDENCE_SPANS ||--o{ FINANCIAL_FACTS : "proves fact"

    FINANCIAL_FACTS ||--o{ CALCULATED_METRIC_INPUTS : "input to"
    CALCULATED_METRICS ||--|{ CALCULATED_METRIC_INPUTS : "derived from"

    RESEARCH_RUNS ||--|{ GENERATED_CLAIMS : "outputs"
    GENERATED_CLAIMS ||--o{ CLAIM_EVIDENCE_LINKS : "cites"
    EVIDENCE_SPANS ||--o{ CLAIM_EVIDENCE_LINKS : "narrative or table span"
    FINANCIAL_FACTS ||--o{ CLAIM_EVIDENCE_LINKS : "verified fact"
    CALCULATED_METRICS ||--o{ CLAIM_EVIDENCE_LINKS : "calculated metric"
```

*(Removed from `v0.1` to reduce solo-builder complexity: separate `document_pages` table, duplicate `retrieval_chunks` table, standalone `management_claims` table, XBRL cross-link columns, and multi-hop restatement chains. Management commentary is stored directly in `evidence_spans` with `span_kind = 'COMMENTARY_BLOCK'` and indexed directly by `evidence_spans_fts`.)*

---

## 3. Provenance Attribute Traceability

| Required Provenance Field | Table & Column(s) |
| :--- | :--- |
| **Company identity & ticker** | `companies`: `company_id`, `legal_name`, `isin`, `nse_symbol`, `bse_scrip_code` |
| **Source organisation & source URL** | `source_documents`: `source_organisation`, `source_url` |
| **Document type & publication date** | `source_documents`: `document_type`, `published_at` |
| **Reporting period & financial year** | `source_documents` & `financial_facts`: `reporting_period`, `financial_year`, `period_type`, `period_end` |
| **Document version & retrieval timestamp** | `source_documents`: `document_version`, `retrieved_at`, `sha256_hash` |
| **Page number & source location** | `evidence_spans`: `page_number`, `section_role`, `section_heading`, `bbox_json`, `table_row_idx`, `table_col_idx`, `verbatim_quote` |
| **Extracted value, unit, currency & basis** | `financial_facts`: `raw_value_text`, `raw_unit`, `currency`, `canonical_value_inr`, `display_value_crores`, `reporting_basis`, `source_metric_label` |
| **Extraction method & validation status** | `financial_facts`: `extraction_method`, `validation_status`, `validation_notes` |
| **Generated claim & evidence references** | `generated_claims` (`epistemic_class`, `narrative_verdict`, `claim_text`) + `claim_evidence_links` (`span_id`, `fact_id`, `calc_id`) |

---

## 4. SQLite (`WAL` + `STRICT`) + `FTS5` Schema (`v0.1`)

Connection initialisation pragma contract:
```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA synchronous = NORMAL;
```

### 4.1 Core Tables (`9 Physical STRICT Relational Tables + 1 FTS5 Virtual Table`)

```sql
-- 1. Companies (Scoped to Non-BFSI Corporations in v0.1)
CREATE TABLE companies (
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

-- 2. Primary Source Documents (3 Supported Types in v0.1)
CREATE TABLE source_documents (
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
    published_at            TEXT NOT NULL,                  -- ISO-8601 publication date
    retrieved_at            TEXT NOT NULL,                  -- ISO-8601 UTC retrieval timestamp
    financial_year          TEXT NOT NULL,                  -- e.g., 'FY2026'
    reporting_period        TEXT NOT NULL,                  -- e.g., 'FY2026-Q2', 'FY2025-FY'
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

CREATE INDEX idx_source_docs_company_period ON source_documents(company_id, reporting_period, document_type);

-- 3. Evidence Spans (Direct Provenance Anchor + External Content for FTS5)
CREATE TABLE evidence_spans (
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
    section_heading         TEXT,                           -- Clean human-readable table title or slide heading
    bbox_json               TEXT,                           -- Optional JSON '[x0, y0, x1, y1]' in PDF points
    table_row_idx           INTEGER,
    table_col_idx           INTEGER,
    verbatim_quote          TEXT NOT NULL,                  -- Exact extracted text/row content
    extraction_method       TEXT NOT NULL,                  -- e.g., 'pdfplumber-table-v1', 'pymupdf-text-v1'
    created_at              TEXT NOT NULL,
    UNIQUE (span_id, document_id, company_id),
    FOREIGN KEY (document_id, company_id)
        REFERENCES source_documents(document_id, company_id) ON DELETE RESTRICT
) STRICT;

CREATE INDEX idx_spans_doc_page ON evidence_spans(document_id, page_number);
CREATE INDEX idx_spans_company_role ON evidence_spans(company_id, section_role);

-- External-Content FTS5 Index Directly Over evidence_spans
CREATE VIRTUAL TABLE evidence_spans_fts USING fts5(
    section_heading,
    verbatim_quote,
    content='evidence_spans',
    content_rowid='span_rowid',
    tokenize='unicode61 remove_diacritics 2'
);

-- Standard External-Content FTS5 Synchronisation Triggers
CREATE TRIGGER trg_evidence_spans_fts_ai
AFTER INSERT ON evidence_spans BEGIN
    INSERT INTO evidence_spans_fts(rowid, section_heading, verbatim_quote)
    VALUES (new.span_rowid, new.section_heading, new.verbatim_quote);
END;

CREATE TRIGGER trg_evidence_spans_fts_ad
AFTER DELETE ON evidence_spans BEGIN
    INSERT INTO evidence_spans_fts(evidence_spans_fts, rowid, section_heading, verbatim_quote)
    VALUES ('delete', old.span_rowid, old.section_heading, old.verbatim_quote);
END;

CREATE TRIGGER trg_evidence_spans_fts_au
AFTER UPDATE ON evidence_spans BEGIN
    INSERT INTO evidence_spans_fts(evidence_spans_fts, rowid, section_heading, verbatim_quote)
    VALUES ('delete', old.span_rowid, old.section_heading, old.verbatim_quote);
    INSERT INTO evidence_spans_fts(rowid, section_heading, verbatim_quote)
    VALUES (new.span_rowid, new.section_heading, new.verbatim_quote);
END;

-- 4. Financial Facts (Reported Primary Figures Only)
CREATE TABLE financial_facts (
    fact_id                 TEXT PRIMARY KEY,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    document_id             TEXT NOT NULL REFERENCES source_documents(document_id) ON DELETE RESTRICT,
    evidence_span_id        TEXT NOT NULL REFERENCES evidence_spans(span_id) ON DELETE RESTRICT,

    -- Scoped v0.1 Reported Source Metric Codes + Exact Verbatim Source Label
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
    source_metric_label     TEXT NOT NULL,                  -- Exact wording in PDF, e.g., 'Revenue from operations' or 'Operating profit'
    reporting_basis         TEXT NOT NULL
                            CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),

    -- Period Metadata
    financial_year          TEXT NOT NULL,                  -- e.g., 'FY2026'
    reporting_period        TEXT NOT NULL,                  -- e.g., 'FY2026-Q2'
    period_type             TEXT NOT NULL CHECK (period_type IN ('Q', 'FY')),
    period_end              TEXT NOT NULL,                  -- ISO-8601 date, e.g., '2025-09-30'

    -- Value, Unit & Currency (Decimal Stored as Exact String)
    raw_value_text          TEXT NOT NULL,
    currency                TEXT NOT NULL DEFAULT 'INR',
    raw_unit                TEXT NOT NULL
                            CHECK (raw_unit IN ('CRORES', 'LAKHS', 'MILLIONS', 'BILLIONS', 'ABSOLUTE')),
    scale_multiplier        TEXT NOT NULL,                  -- Decimal string ('1000000000' BILLIONS, '10000000' CRORES, '100000' LAKHS)
    canonical_value_inr     TEXT NOT NULL,                  -- Exact Decimal string in INR
    display_value_crores    TEXT NOT NULL,                  -- Exact Decimal string in INR Crores

    -- Extraction & Validation Provenance
    extraction_method       TEXT NOT NULL,
    validation_status       TEXT NOT NULL
                            CHECK (validation_status IN ('AUTO_VALIDATED', 'NEEDS_HUMAN_REVIEW', 'HUMAN_VERIFIED', 'REJECTED')),
    validation_notes        TEXT,
    created_at              TEXT NOT NULL,
    FOREIGN KEY (document_id, company_id)
        REFERENCES source_documents(document_id, company_id) ON DELETE RESTRICT,
    FOREIGN KEY (evidence_span_id, document_id, company_id)
        REFERENCES evidence_spans(span_id, document_id, company_id) ON DELETE RESTRICT
) STRICT;

CREATE INDEX idx_facts_series ON financial_facts(company_id, reporting_basis, metric_code, reporting_period);

-- 5. Deterministic Calculated Metrics (Derived EBITDA/OpProfit, Operating Margin, YoY, QoQ)
CREATE TABLE calculated_metrics (
    calc_id                 TEXT PRIMARY KEY,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    reporting_basis         TEXT NOT NULL CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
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
    metric_definition_note  TEXT NOT NULL,                  -- Explicit definition of numerator/denominator used
    reporting_period        TEXT NOT NULL,
    comparison_period       TEXT,                           -- Populated for YoY / QoQ comparisons
    formula_expression      TEXT NOT NULL,
    computation_status      TEXT NOT NULL
                            CHECK (computation_status IN (
                                'COMPUTED',
                                'NOT_COMPARABLE_MISSING_PERIOD',
                                'NOT_APPLICABLE_NON_POSITIVE_BASE',
                                'DEFINITION_MISMATCH'
                            )),
    output_value            TEXT,                           -- Exact Decimal string when status = 'COMPUTED'
    output_unit             TEXT NOT NULL CHECK (output_unit IN ('INR_CRORES', 'PERCENT', 'BPS')),
    computed_at             TEXT NOT NULL
) STRICT;

-- 6. Transitive Provenance Links for Calculated Metrics
CREATE TABLE calculated_metric_inputs (
    calc_id                 TEXT NOT NULL REFERENCES calculated_metrics(calc_id) ON DELETE RESTRICT,
    input_role              TEXT NOT NULL,                  -- e.g., 'numerator', 'denominator', 'current_period', 'prior_period'
    fact_id                 TEXT NOT NULL REFERENCES financial_facts(fact_id) ON DELETE RESTRICT,
    PRIMARY KEY (calc_id, input_role)
) STRICT;

-- 7. Research Brief Synthesis Runs
CREATE TABLE research_runs (
    run_id                  TEXT PRIMARY KEY,
    company_id              TEXT NOT NULL REFERENCES companies(company_id) ON DELETE RESTRICT,
    reporting_basis         TEXT NOT NULL CHECK (reporting_basis IN ('CONSOLIDATED', 'STANDALONE')),
    focus_period            TEXT NOT NULL,
    selected_doc_ids_json   TEXT NOT NULL,                  -- JSON array of source_documents included
    llm_provider            TEXT NOT NULL,
    llm_model_id            TEXT NOT NULL,
    run_status              TEXT NOT NULL
                            CHECK (run_status IN ('COMPLETED_VERIFIED', 'COMPLETED_WITH_DOWNGRADES', 'FAILED')),
    created_at              TEXT NOT NULL
) STRICT;

-- 8. Generated Claims
CREATE TABLE generated_claims (
    claim_id                TEXT PRIMARY KEY,
    run_id                  TEXT NOT NULL REFERENCES research_runs(run_id) ON DELETE RESTRICT,
    brief_section           TEXT NOT NULL
                            CHECK (brief_section IN (
                                'FINANCIAL_SNAPSHOT',
                                'NARRATIVE_VS_NUMBERS',
                                'DEFINITION_AND_SCOPE_NOTES',
                                'UNRESOLVED_UNCERTAINTIES'
                            )),
    display_order           INTEGER NOT NULL,
    epistemic_class         TEXT NOT NULL
                            CHECK (epistemic_class IN (
                                'VERIFIED_FACT',
                                'CALCULATED_METRIC',
                                'MODEL_INTERPRETATION',
                                'UNRESOLVED_UNCERTAINTY'
                            )),
    narrative_verdict       TEXT
                            CHECK (narrative_verdict IS NULL OR narrative_verdict IN (
                                'SUPPORTED',
                                'PARTIALLY_SUPPORTED',
                                'CONTRADICTED',
                                'INSUFFICIENT_EVIDENCE'
                            )),
    claim_text              TEXT NOT NULL,
    verification_status     TEXT NOT NULL
                            CHECK (verification_status IN ('VERIFIED', 'DOWNGRADED_TO_UNCERTAINTY')),
    verification_notes      TEXT
) STRICT;

-- 9. Claim Evidence Links
CREATE TABLE claim_evidence_links (
    link_id                 TEXT PRIMARY KEY,
    claim_id                TEXT NOT NULL REFERENCES generated_claims(claim_id) ON DELETE RESTRICT,
    support_role            TEXT NOT NULL
                            CHECK (support_role IN (
                                'MANAGEMENT_NARRATIVE',
                                'REPORTED_FACT',
                                'SUPPORTING_CALCULATION',
                                'FOOTNOTE_CONTEXT'
                            )),
    span_id                 TEXT REFERENCES evidence_spans(span_id) ON DELETE RESTRICT,
    fact_id                 TEXT REFERENCES financial_facts(fact_id) ON DELETE RESTRICT,
    calc_id                 TEXT REFERENCES calculated_metrics(calc_id) ON DELETE RESTRICT,
    CHECK (span_id IS NOT NULL OR fact_id IS NOT NULL OR calc_id IS NOT NULL)
) STRICT;
```

---

## 5. Deferred Post-`v0.1` Schema Extensions

To keep the December prototype lean, the following schema structures are intentionally **deferred** until after the initial vertical slice is validated:
- `xbrl_evidence_span_id` and XBRL taxonomy mapping columns (`P1`).
- Automated `supersedes_fact_id` / `supersedes_document_id` restatement version graphs (in `v0.1`, comparative figures extracted from the active filing retain exact document provenance so the user sees which filing reported them).
- Banking/NBFC Schedule III Division III metric enumerations (`NII`, `NIM`, `GNPA`, `NNPA`).

---

## 6. Schema Versioning & `BL-02 → BL-02.1` Migration Approach

Schema versions are tracked natively via SQLite's `PRAGMA user_version` (`CURRENT_SCHEMA_VERSION = 2` for `BL-02.1`), avoiding any extra metadata tables and preserving the exact **9 physical `STRICT` relational tables + 1 `FTS5` virtual table** footprint.

- **Fresh Database:** `init_schema(conn)` applies `backend/app/db/schema.sql` directly and stamps `PRAGMA user_version = 2`.
- **Existing `BL-02` Database (`user_version = 0`):** Because SQLite `ALTER TABLE` cannot add composite `UNIQUE`/`FOREIGN KEY` constraints or modify `CHECK` constraints in place, `backend/app/db/migrations.py` (`migrate_bl02_to_bl02_1`) executes an atomic table-rebuild transaction over `source_documents`, `evidence_spans`, and `financial_facts`:
  1. Extracts any legacy `BL-02` bracket-prefixed `section_heading` into `section_role` + clean human-readable `section_heading`; any unprefixed or `NULL` legacy heading is assigned `section_role = 'UNCLASSIFIED'` (never silently defaulted to `'STATUTORY_FINANCIAL_STATEMENT'`).
  2. Rebuilds `evidence_spans_fts` and its three sync triggers (`trg_evidence_spans_fts_ai/ad/au`).
  3. Runs `PRAGMA foreign_key_check` prior to `COMMIT`; any pre-existing cross-company or cross-document provenance violation aborts and rolls back atomically.
