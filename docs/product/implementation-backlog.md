# Bazaar Lens — Solo-Builder Prototype Implementation Backlog

**Document ID:** `BL-PLAN-001`
**Version:** `1.3.0` (Reconciled Pre-Submission — 26 December 2026)
**Current Date:** 26 December 2026
**Target Milestone:** YBP 2.0 Demonstrable Prototype Submission (27 December 2026)
**Current Execution State:** `BL-01` through `BL-06` (`T1`–`T3`, Schema v5) **Completed on Infosys Vertical Slice** · **`BL-07` (L&T) & `BL-08` (`BL-Gold-v0.1`) Pending**
**Builder Capacity:** 1 Solo Builder

---

## 1. Honest Schedule Assessment & Why the Prior Backlog Was Cut

The initial specification estimated `~19.5 builder-days` (`P0`) plus `4.0 builder-days` (`P1`). **A 19.5 builder-day backlog cannot safely be completed by one builder between 18 December and 24–25 December 2026.** Attempting broad 4-company coverage, 11+ database tables, full balance-sheet/cash-flow ratios, transcripts, restatement graphs, and XBRL parsing within one week would likely leave the project half-integrated and fragile at submission time.

To make a high-integrity working prototype achievable by **24–25 December 2026**, the plan is restructured around **one complete vertical slice first**:
1. **Days 1–4 (`3.5–4.0 days`):** Stand up the lean SQLite `WAL` + `STRICT` + `FTS5` schema (initially `9+1` tables in `BL-02`, expanded to `14+1` in Schema v5 / `FA-3`) and get **Company 1 (Infosys)** working *completely end-to-end*—from PDF selection through extraction, deterministic `Decimal` comparison, Narrative-vs-Numbers brief synthesis, post-verification, and original PDF page inspection in Next.js. *(Completed through `T3`.)*
2. **Day 5 (`1.0 day`):** Onboard **Company 2 (Larsen & Toubro)** through the exact same pipeline to validate Consolidated-vs-Standalone separation and industrial operating-profit definitions (not just hardcoded single-company parsing).
3. **Day 6 (`1.0 day`):** Run the two-company gold dataset evaluation (`BL-Gold-v0.1`), fix revealed edge cases, and freeze the demo workspace (`Total Essential Effort = 5.5–6.0 builder-days`, leaving **~1.0 calendar day contingency buffer** before 24–25 December).

---

## 2. Sequenced Implementation Backlog & Current Milestone Status

Every task specifies **Execution Status**, **Dependency**, **Deliverable**, **Acceptance Criteria**, **Estimated Effort**, and **Submission Status** (`Essential for Application Submission` vs. `Deferred`).

| Milestone | Summary | Execution Status |
| :--- | :--- | :---: |
| **`BL-01`** | Two-company digital corpus verification & SHA-256 manifest | **Completed & Accepted** |
| **`BL-02` / `BL-02.1`** | Minimal monorepo scaffold, 9+1 SQLite `STRICT`/`FTS5` schema, `section_role` & composite FKs | **Completed & Accepted** |
| **`BL-03`** | Infosys PDF ingestion, hybrid page triage, table & commentary extraction | **Completed & Accepted** |
| **`BL-04`** | Unit/period/basis normaliser & deterministic `Decimal` financial engine | **Completed** *(152 metrics, 428 links, 5/5 idempotency)* |
| **`BL-05`** | Schema v5 (`14+1`), `FTS5`/financial retrieval, Gemini adapter (`T1`) & verifier `V-01`–`V-07` (`T2`) | **Completed (Infosys)** |
| **`BL-06`** | Authenticated Next.js 15 workspace, PyMuPDF evidence viewer & Vercel proxy (`T3`) | **Completed (Infosys)** |
| **`BL-07`** | Larsen & Toubro onboarding & cross-company extraction validation | **Pending** *(not started)* |
| **`BL-08`** | Formal two-company gold dataset (`BL-Gold-v0.1`) & evaluation report | **Pending** *(not started)* |
| **`BL-D01` – `BL-D05`** | Live UI upload, XBRL (`P1`), multi-provider failover, expanded scope, OCR/BFSI | **Deferred** |

### Phase A — Corpus Check & Minimal Foundation

#### `BL-01`: Provisional Two-Company Digital Corpus Verification & Manifest
- **Execution Status:** **Completed & Accepted** (17 December 2026)
- **Submission Status:** **Essential for Application Submission**
- **Dependency:** Founder approval to begin Phase A.
- **Deliverable:** [`data/samples/manifest.json`](../../data/samples/manifest.json) and [corpus-verification-report.md](../data/corpus-verification-report.md) cataloguing `13` verified official primary PDFs (`5` Infosys NSE filings, `8` L&T IR filings) with SHA-256 checksums and page maps.
- **Acceptance Criteria:** Every selected PDF opens cleanly in `PyMuPDF` with extractable digital text on target financial statement pages; no silent company substitution. *(Verified and accepted.)*
- **Estimated Effort:** `0.5 day` (`4 hours`) — *Completed*

#### `BL-02` / `BL-02.1`: Minimal Monorepo Scaffold & 9-Table SQLite + `FTS5` Database
- **Execution Status:** **Completed & Accepted** (`BL-02` + corrective `BL-02.1`, 17 December 2026)
- **Submission Status:** **Essential for Application Submission**
- **Dependency:** `BL-01`.
- **Deliverable:** `backend/` (FastAPI, Python 3.12, SQLite `WAL` + `STRICT` + `FTS5` schema with `9` physical relational tables + `1` `FTS5` virtual table from [evidence-model.md](../data/evidence-model.md), `BILLIONS` monetary unit support, dedicated `section_role` column, composite provenance FKs, and atomic migration) and `frontend/` (minimal Next.js + TypeScript shell) with proprietary *All Rights Reserved* headers and `.gitignore` excluding raw third-party PDFs.
- **Acceptance Criteria:** SQLite schema initialises and migrates cleanly; automated unit tests verify foreign-key enforcement, composite provenance rejection via direct SQL, `FTS5` SQL pre-LIMIT filtering, and `Decimal` unit handling (`20/20` unit tests passing). *(Verified and accepted.)*
- **Estimated Effort:** `0.5 day` (`4 hours`) — *Completed*

---

### Phase B — Vertical Slice Backend on Company 1 (Infosys)

#### `BL-03`: Infosys PDF Ingestion, Scanned-PDF Quarantine & Table/Commentary Extraction
- **Execution Status:** **Completed & Accepted** (17 December 2026)
- **Submission Status:** **Essential for Application Submission**
- **Dependency:** `BL-01`, `BL-02 / BL-02.1`.
- **Deliverable:** Manifest SHA-256 verifier, `PyMuPDF` page-level hybrid triage (`FLAGGED_SCANNED` quarantine), dual-strategy (`PyMuPDF` coordinates + `pdfplumber` text) financial-table extractor, bundled Press Release / Fact Sheet / MD&A commentary extractor, and [bl03-infosys-extraction-sample.md](../evaluation/bl03-infosys-extraction-sample.md).
- **Verified Outcomes:**
  - Processed `5` Infosys PDFs (`1,176` total pages): `4` documents extracted (`INFY-Q2-FY27-OUTCOME`, `INFY-Q1-FY27-OUTCOME`, `INFY-Q4-FY26-OUTCOME`, `INFY-FY26-AR`) and `1` scanned auditor/UDIN PDF (`INFY-Q1-FY27-AUDIT-UDIN`, `24/25` scanned pages) quarantined.
  - Persisted `571` `evidence_spans` and `128` `financial_facts`; `128/128` facts passed dual-extractor agreement (`AUTO_VALIDATED`).
  - `26` Q2 FY27 facts were manually verified against rendered source PDF pages (`p. 85`, `p. 127`, `p. 162`).
  - `29/29` unit and integration tests passed; all `13` original corpus PDFs matched `manifest.json` byte sizes and SHA-256 hashes; `0` calculated metrics produced; `0` L&T extraction performed.
- **Recorded Known Limitations (`BL-03`):**
  1. `H1` six-month financial columns were excluded from structured `financial_facts` because `v0.1` supports only `Q` and `FY` periods.
  2. Consolidated `PAT` represents total consolidated profit for the period (`Profit for the period`), not exclusively profit attributable to owners of the company.
  3. Fact Sheet numerical content is preserved as `BUNDLED_FACT_SHEET` `evidence_spans` rather than structured `financial_facts`.
  4. Only the `26` Q2 FY27 facts were manually verified in the `BL-03` sample; the remaining `102` facts (`128` total minus `26`) passed dual-extractor agreement and remain pending formal evaluation under `BL-08`.
  5. The scanned auditor/UDIN PDF (`INFY-Q1-FY27-AUDIT-UDIN`) remains quarantined (`FLAGGED_SCANNED`, `0` facts/spans extracted).
- **Estimated Effort:** `1.0 day` (`8 hours`) — *Completed*

#### `BL-04`: Unit/Period/Basis Normaliser & 5-Metric `Decimal` Financial Engine
- **Execution Status:** **Completed & Accepted**
- **Submission Status:** **Essential for Application Submission**
- **Dependency:** `BL-03` (completed).
- **Deliverable:** Deterministic `Decimal` engine (`backend/app/engine/`) populating `calculated_metrics` and `calculated_metric_inputs` with strict `IND_AS` vs. `IFRS_INR` and `CONSOLIDATED` vs. `STANDALONE` separation.
- **Verified Outcomes:** `152` calculated metrics (`104` computed, `48` missing-period abstentions), `428` input-provenance links, **5/5 identical consecutive idempotency runs**, and strict required `accounting_standard` enforcement.
- **Estimated Effort:** `1.0 day` (`8 hours`) — *Completed*

#### `BL-05`: Scoped `FTS5` Retriever, Single-Provider LLM Synthesiser & Deterministic Post-Verifier
- **Execution Status:** **Completed on Infosys (`BL-05.1`–`BL-05.3`, `FA-1`, `FA-3` Schema v5, `T1`, `T2/T2.1/T2.1.1`)**
- **Submission Status:** **Essential for Application Submission**
- **Dependency:** `BL-04`.
- **Deliverable:** Schema v5 migration (`14` physical `STRICT` tables + `1` `FTS5` virtual table, triggers `T1`–`T11`, WAL-safe backup/restore), hardened `FTS5` retrieval, read-only structured financial retrieval, thin `LLMProvider` protocol + Google Gemini REST adapter (`gemini-3.5-flash-lite`), honest-failure semantics, and deterministic post-verifier `V-01`–`V-07` separating `DETERMINISTIC_CHECKS_PASSED`/`FAILED` from `NOT_REVIEWED` human semantic review.
- **Verified Outcomes:** Live Infosys research runs persisted end-to-end with zero downgraded claims on the `T2.1.1` verification run; unit & integration tests passing.
- **Estimated Effort:** `1.0 day` (`8 hours`) — *Completed*

---

### Phase C — Vertical Slice Frontend & Second Company Onboarding

#### `BL-06`: Next.js Research Workspace & Split-Screen PyMuPDF Evidence Inspector (`T3.1`–`T3.8`)
- **Execution Status:** **Completed on Infosys** *(historical `PDF.js` plan superseded by server-side PyMuPDF rendering)*
- **Submission Status:** **Essential for Application Submission**
- **Dependency:** `BL-04`, `BL-05`.
- **Deliverable:** Authenticated Next.js 15 workspace (`scrypt` + hash-only `HttpOnly` sessions, double-submit CSRF with cross-tab sync, `ADMIN`/`ANALYST`/`VIEWER` RBAC, rate/concurrency guards `5/10m` & `max 1`), epistemic & semantic-review badges, **PyMuPDF server-rendered highlighted evidence pages + authenticated byte-range original PDF access**, Vercel same-origin `/api/:path*` external rewrite proxy, and PostCSS `8.5.23` security override (`0` npm vulnerabilities).
- **Acceptance Criteria:** Complete end-to-end Infosys flow works in browser through production headers and auth controls. *(Verified locally and via production proxy smoke tests.)*
- **Estimated Effort:** `1.25 days` (`10 hours`) — *Completed*

#### `BL-07`: Second Company Onboarding & Cross-Company Hardening (Larsen & Toubro)
- **Execution Status:** **Pending (Not Started)**
- **Submission Status:** **Essential for Application Submission**
- **Dependency:** `BL-01`, `BL-06`.
- **Deliverable:** Ingestion, table extraction, Consolidated-vs-Standalone verification, operating-profit/EBITDA derivation or mapping, and verified Narrative-vs-Numbers brief generation for **Larsen & Toubro Ltd** without breaking Infosys tests.
- **Acceptance Criteria:** Both Infosys and L&T load cleanly in the UI with accurate `Consolidated` vs. `Standalone` separation, explicit operating-profit definitions, and working page-level PDF provenance.
- **Estimated Effort:** `0.75 day` (`6 hours`)

---

### Phase D — Gold Dataset Evaluation & Submission Freeze (Target: 23–24 Dec)

#### `BL-08`: Two-Company Gold Dataset (`BL-Gold-v0.1`) & Acceptance Evaluation Report
- **Execution Status:** **Pending (Not Started)**
- **Submission Status:** **Essential for Application Submission**
- **Dependency:** `BL-07`.
- **Deliverable:** Manually verified `data/samples/gold_v01.json` across Infosys and L&T + automated evaluation script (`tests/evaluation/` & `scripts/run_gold_eval.py`) producing an honest measured scorecard against all 7 dimensions in [evaluation-plan.md](../evaluation/evaluation-plan.md).
- **Acceptance Criteria:** Automated test suite executes cleanly and records actual measured metrics beside desired targets; critical bugs uncovered on the gold slice are resolved before submission freeze.
- **Estimated Effort:** `0.5 day` (`4 hours`)

---

### Deferred Backlog Items (Post-25 December / Not Required for Initial Submission)

| Task ID | Item | Submission Status | Dependency | Deliverable & Acceptance Criteria (When Resumed) | Est. Effort |
| :--- | :--- | :---: | :--- | :--- | :---: |
| `BL-D01` | **Live UI PDF Upload & Interactive Cell-Override Editor** | **Deferred** (Stretch only if `BL-01`–`BL-08` finish early) | `BL-06` | Browser drag-and-drop PDF upload modal + UI form to edit `NEEDS_HUMAN_REVIEW` rows (CLI ingestion + read-only UI review flag covers `v0.1` submission). | `0.75 day` |
| `BL-D02` | **Opportunistic NSE/BSE Ind AS XBRL XML Parser (`P1`)** | **Deferred** | `BL-04` | XML parser cross-checking Reg 33 PDF numbers against official XBRL tags (`ADR-008`). | `1.0 day` |
| `BL-D03` | **Secondary LLM Provider Adapters & Failover Router** | **Deferred** | `BL-05` | Additional `LLMProvider` implementations + automatic retry failover (`ADR-008`). | `0.75 day` |
| `BL-D04` | **Expanded Ratios, Transcripts, Restatements & Cohort Expansion** | **Deferred** | `BL-08` | Balance-sheet/cash-flow metrics, concall transcripts, automated restatement chains, and additional companies. | `4.0+ days` |
| `BL-D05` | **Scanned-PDF OCR & Banking/NBFC Templates** | **Deferred** | Post-`v0.1` | OCR queue for `FLAGGED_SCANNED` filings and Ind AS Schedule III Division III templates (`ADR-008`). | `5.0+ days` |

---

## 3. Critical Path Rollup & Current Status

- **Completed Essential Milestones (`BL-01` through `BL-06`, including `FA-1`, `FA-3` Schema v5, `T1`–`T3`):** Complete end-to-end **Infosys vertical slice** implemented and backed by `116` automated test functions across `19` test files.
- **Remaining Pending Essential Milestones (`BL-07` & `BL-08`):** Larsen & Toubro onboarding (`0.75 day`) and formal two-company `BL-Gold-v0.1` evaluation (`0.5 day`).
- **Key Operational & Schedule Risks:**
  1. **L&T Table Layout Irregularity (`BL-07`):** Industrial conglomerate Reg 33 PDFs often feature dense multi-column headers and segment tables (`BL-01` confirmed borderless sub-rows and `₹ Crore` vs. `₹ bn` presentation shifts). *Mitigation:* Extract only the statutory Consolidated and Standalone P&L face tables needed for the core metrics; route unaligned rows to `NEEDS_HUMAN_REVIEW`.
  2. **Coordinate-Overlay Risk (`BL-06`):** *Retired* — replaced client-side `PDF.js` bbox alignment with server-side **PyMuPDF** page rendering and rectangle highlights (`G-1`).
  3. **Corpus Availability Blocker (`BL-01`):** *Retired* (`BL-01` verified all 13 PDFs; scanned Infosys auditor/UDIN filing quarantined cleanly in `BL-03`).
  4. **Local-Host Demo Availability:** The public demo backend runs locally behind a Cloudflare Quick Tunnel; host sleep or tunnel restarts temporarily interrupt API calls (see [RUNBOOK.md](../../RUNBOOK.md)).
