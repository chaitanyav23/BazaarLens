# Bazaar Lens — Solo-Builder Prototype Implementation Backlog

**Document ID:** `BL-PLAN-001`
**Version:** `1.2.0` (Reconciled Post-`BL-03` — 17 December 2026)
**Current Date:** 17 December 2026
**Target Milestone:** Application-Ready Demonstrable Prototype (~24–25 December 2026)
**Current Execution State:** `BL-01`, `BL-02 / BL-02.1`, and `BL-03` **Completed & Accepted** · Next: **`BL-04` Pending Planning & Explicit Implementation Authorisation**
**Builder Capacity:** 1 Solo Builder (`~7` calendar days available once approved = **`~5.5 to 6.5` effective builder-days**)

---

## 1. Honest Schedule Assessment & Why the Prior Backlog Was Cut

The initial specification estimated `~19.5 builder-days` (`P0`) plus `4.0 builder-days` (`P1`). **A 19.5 builder-day backlog cannot safely be completed by one builder between 18 December and 24–25 December 2026.** Attempting broad 4-company coverage, 11+ database tables, full balance-sheet/cash-flow ratios, transcripts, restatement graphs, and XBRL parsing within one week would likely leave the project half-integrated and fragile at submission time.

To make a high-integrity working prototype achievable by **24–25 December 2026**, the plan is restructured around **one complete vertical slice first**:
1. **Days 1–4 (`3.5–4.0 days`):** Stand up the minimal 9 physical relational tables + 1 `FTS5` virtual table schema and get **Company 1 (Infosys)** working *completely end-to-end*—from PDF selection through table/slide extraction, 5-metric `Decimal` comparison, Narrative-vs-Numbers brief synthesis, post-verification, and original PDF page inspection in Next.js.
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
| **`BL-04`** | Unit/period/basis normaliser & 5-metric `Decimal` financial engine | **Next Pending Milestone** *(awaiting planning & authorisation)* |
| **`BL-05` – `BL-08`** | Retriever/LLM/verifier, Next.js UI, L&T onboarding, gold evaluation | **Pending** *(not started)* |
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
- **Execution Status:** **Next Pending Milestone (Not Started — Subject to Separate Planning & Explicit Implementation Authorisation)**
- **Submission Status:** **Essential for Application Submission**
- **Dependency:** `BL-03` (completed) + explicit Founder planning review & implementation authorisation.
- **Deliverable:** Period/basis normaliser and deterministic `Decimal` calculator populating `calculated_metrics` and `calculated_metric_inputs` for the 5 scoped metrics (`Revenue`, `Operating Profit / Derived EBITDA`, `PAT`, `Operating Margin`, `YoY & QoQ`).
- **Acceptance Criteria:** Preserves verbatim source operating-profit labels; prohibits `CONSOLIDATED`/`STANDALONE` mixing; flags malformed/unreconciled rows as `NEEDS_HUMAN_REVIEW`; produces identical outputs across repeated runs.
- **Estimated Effort:** `1.0 day` (`8 hours`) — *Planned / Pending*

#### `BL-05`: Scoped `FTS5` Retriever, Single-Provider LLM Synthesiser & Deterministic Post-Verifier
- **Execution Status:** **Pending (Not Started)**
- **Submission Status:** **Essential for Application Submission**
- **Dependency:** `BL-04` + Founder decision on the single initial LLM provider.
- **Deliverable:** Scoped SQL + `FTS5` narrative retriever, thin `LLMProvider` interface with **one** configured provider adapter generating Narrative-vs-Numbers comparisons and the 4-section brief, and the deterministic Python post-verifier enforcing valid anchor IDs, inline number matching, 4-tier epistemic tags, and non-advisory compliance (auto-downgrading unverified items to `UNRESOLVED_UNCERTAINTY`).
- **Acceptance Criteria:** Generates a persisted, verified `research_runs` brief on Infosys; unit tests confirm invalid citation IDs, mutated numbers, and buy/sell phrases are caught deterministically without live LLM dependency.
- **Estimated Effort:** `1.0 day` (`8 hours`)

---

### Phase C — Vertical Slice Frontend & Second Company Onboarding (Target: 21–22 Dec)

#### `BL-06`: Next.js Research Workspace & Split-Screen `PDF.js` Evidence Inspector
- **Execution Status:** **Pending (Not Started)**
- **Submission Status:** **Essential for Application Submission**
- **Dependency:** `BL-04`, `BL-05`.
- **Deliverable:** Web workspace supporting company & document selection, `Consolidated`/`Standalone` toggle, normalised 5-metric financial table with `[fx]` formula/definition lineage popover, Narrative-vs-Numbers cards, epistemic badges, human-review warning indicators, and split-screen `PDF.js` drawer opening the original PDF directly to `page_number` alongside verbatim span metadata. *(Note: Cell bounding-box overlay rendered where coordinates exist; guaranteed fallback is exact page jump + verbatim extracted text display).*
- **Acceptance Criteria:** Complete 8-step user flow works end-to-end in browser on Infosys; clicking any fact, formula input, or narrative quote opens the exact source PDF page; tables and PDF drawer keep working even if the LLM endpoint is disabled.
- **Estimated Effort:** `1.25 days` (`10 hours`)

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

## 3. Critical Path Rollup & Honest Schedule Risks

- **Completed Essential Effort (`BL-01` through `BL-03`):** **`2.0 builder-days` (`16 planned hours`)** — completed and accepted on 17 December 2026.
- **Remaining Essential Effort (`BL-04` through `BL-08`):** **`4.0 builder-days` (`32 focused hours`)** *(of `6.0 builder-days` total planned vertical-slice path)*.
- **Calendar Fit (18 Dec → 24/25 Dec 2026 = `7–8` days):** Leaves `~3.0` days of schedule headroom/buffer for `BL-04`–`BL-08`, *provided* scope discipline is maintained and L&T table extraction (`BL-07`) stays tightly scoped.
- **Key Schedule Risks to Watch Daily:**
  1. **L&T Table Layout Irregularity (`BL-07`):** Industrial conglomerate Reg 33 PDFs often feature dense multi-column headers and segment tables (`BL-01` confirmed borderless sub-rows and `₹ Crore` vs. `₹ bn` presentation shifts). *Mitigation:* Extract only the statutory Consolidated and Standalone P&L face tables needed for the 5 core metrics; route unaligned rows to `NEEDS_HUMAN_REVIEW` rather than spending 2 days writing brittle regex heuristics.
  2. **`PDF.js` Bounding-Box Alignment Time-Sink (`BL-06`):** PDF coordinate systems (bottom-left vs. top-left origin) can consume disproportionate frontend debugging hours. *Mitigation:* Enforce a hard 2-hour timebox on SVG bbox overlay; **page-level jump (`page_number`) + verbatim extracted row card** is the mandatory baseline requirement, with bbox highlight as progressive enhancement.
  3. **Corpus Availability Blocker (`BL-01`):** *Retired (`BL-01` completed & accepted across all 13 PDFs; scanned Infosys auditor/UDIN filing quarantined cleanly in `BL-03`).*
