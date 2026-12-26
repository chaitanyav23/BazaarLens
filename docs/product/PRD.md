# Bazaar Lens — Product Requirements Document (PRD)

**Document ID:** `BL-PRD-001`
**Version:** `1.3.0` (Status Reconciled Pre-Submission — 26 December 2026)
**Date:** 26 December 2026
**Status:** Infosys Vertical Slice Implemented (`BL-01`–`BL-06` / `T1`–`T3`, Schema v5); L&T Extraction (`BL-07`) & Gold Evaluation (`BL-08`) Pending
**Program Context:** GIFT IFIH Young Builders' Program 2.0
**Immediate Milestone:** Application-Ready Demonstrable Prototype (~24–25 December 2026)
**License Posture:** Proprietary Prototype — All Rights Reserved

---

## 1. Product Vision & Prototype Objective

### 1.1 Executive Thesis
Bazaar Lens is an **evidence-first equity research platform** for Indian listed companies. It transforms fragmented primary corporate disclosures—quarterly financial results, investor presentations, and essential annual report sections—into structured, source-verifiable research.

### 1.2 Immediate Target: Demonstrable Prototype (`v0.1`), Not Production MVP
The immediate engineering objective is a **working, judge-verifiable prototype** ready for the GIFT IFIH Young Builders' Program 2.0 application window (~24–25 December 2026), built by a solo founder. Broad market coverage, automated feed ingestion, and production multi-tenancy are intentionally deferred in favour of **one rigorous, end-to-end vertical slice** where provenance, unit fidelity, and narrative-versus-numbers comparisons work reliably on real filings.

### 1.3 Core Differentiator & Four-Tier Epistemic Taxonomy
Bazaar Lens compares management narratives against reported statutory performance while enforcing explicit **Epistemic Separation**. Every analytical output block is tagged with one of four classes:

| Epistemic Tier | Definition | Trust Basis | Example |
| :--- | :--- | :--- | :--- |
| **`VERIFIED_FACT`** | Direct figure or verbatim statement extracted from an ingested primary filing with document, reporting period, and page provenance. | Primary Disclosure + Validated Extraction | *"Consolidated Revenue from Operations for Q2 FY26 was ₹40,986 Crore (Source: Infosys Q2 FY26 Quarterly Results PDF, p. 1)."* |
| **`CALCULATED_METRIC`** | Output of a documented, deterministic Python `Decimal` formula applied to two or more `VERIFIED_FACT` records (including derived EBITDA where not reported on the statutory face). | Deterministic Formula + Explicit Input Fact Lineage | *"Consolidated Operating Margin was 21.10% (computed as Reported Operating Profit ₹8,649 Cr / Revenue ₹40,986 Cr)."* |
| **`MODEL_INTERPRETATION`** | Structured synthesis comparing management commentary against `VERIFIED_FACT` and `CALCULATED_METRIC` anchors, citing every underlying record. | Constrained LLM Synthesis + Post-Generation Verifier | *"Management's presentation commentary highlighting resilient operating margins aligns directionally (`SUPPORTED`) with the 21.10% statutory operating margin (+10 bps QoQ)."* |
| **`UNRESOLVED_UNCERTAINTY`** | Explicitly surfaced ambiguity, missing comparable period, definition mismatch between deck KPIs and statutory lines, or low-confidence parse requiring human inspection. | Automated Abstention / Verification Gate | *"Presentation Slide 8 cites 'large-deal TCV momentum', which is an operational booking metric not reconciled in statutory Reg 33 financial tables."* |

---

## 2. User Personas & Jobs-to-be-Done

### 2.1 Primary Personas
1. **Arjun — Active Fundamental Retail Investor:** Researches 10–20 Indian equities on weekends; needs primary quarterly numbers and management presentation claims aligned side-by-side with one-click PDF page proof rather than unverified summaries.
2. **Meera — Independent Equity Researcher / Writer:** Spends excessive time transcribing PDF tables, checking `₹ Lakhs` vs. `₹ Crores` units, separating Standalone from Consolidated tables, and tracking exact page citations.
3. **Rohan — Finance Student / Early-Career Analyst:** Learning primary-source fundamental analysis on Indian companies and needs transparent formulas and direct links back to statutory filings.

*Out-of-Target Anti-Personas:* Intraday/F&O traders, tip-seekers looking for stock picks or target prices, and quantitative funds requiring bulk tick feeds.

### 2.2 Core Jobs-to-be-Done (Prototype Focus)
- **JTBD-01 (Unified Primary Context):** View a company's quarterly financial results, investor presentations, and essential annual report excerpts aligned by fiscal period in one workspace.
- **JTBD-02 (Exact Unit, Scope & Definition Preservation):** Compare financial figures across periods without unit (`Lakhs`/`Crores`), reporting-basis (`Consolidated`/`Standalone`), or operating-profit definition confusion.
- **JTBD-03 (Narrative-vs-Numbers Verification):** Compare management's qualitative claims and operating commentary directly against reported statutory figures for matching periods.
- **JTBD-04 (One-Click Source Inspection):** Open the exact source PDF page behind any displayed figure, formula input, or management quote, and clearly see when evidence is insufficient.

---

## 3. Primary End-to-End Prototype Workflow

The prototype implements one focused 8-step user and system workflow (detailed technically in [architecture.md](../architecture/architecture.md) and interactively in [user-journeys.md](./user-journeys.md)):

```text
Company selection
  → Select primary documents
    → Extract financial tables and commentary
      → Normalise financial figures
        → Compare selected financial metrics
          → Compare management narrative against reported figures
            → Generate evidence-linked research brief
              → Inspect original PDF evidence
```

---

## 4. Scoped Prototype Requirements (`v0.1`)

### 4.1 Showcase Company Cohort (2 Non-BFSI Companies)
The prototype cohort is narrowed to **two non-BFSI Indian listed corporations** representing contrasting disclosure structures (`BL-01` verified primary digital PDF availability for both companies; `BL-03` completed Infosys ingestion & extraction; L&T extraction is scheduled for `BL-07`):

1. **Infosys Limited (`INFY` / `500209`) — IT Services Exporter:**
   - Tests clean digital disclosures, explicit revenue/margin commentary in bundled IFRS–INR press releases & Fact Sheets (`BL-01`/`BL-03`), and direct statutory reporting of **Operating Profit** (rather than a statutory face "EBITDA" line).
2. **Larsen & Toubro Limited (`LT` / `500510`) — Industrial & EPC Conglomerate:**
   - Tests sharp **Consolidated vs. Standalone** divergence, complex multi-segment industrial operations, and qualitative order/margin narrative vs. statutory consolidated P&L lines (pending `BL-07`).

> **Corpus Verification Rule (`BL-01` Completed & Accepted):** Primary digital PDF availability was verified and approved in `BL-01` ([corpus-verification-report.md](../data/corpus-verification-report.md)) without substituting either company. Both cohorts remain locked for `v0.1`.

### 4.2 Initial Document Types (`v0.1`)
Restricted strictly to three primary disclosure types:
1. **Quarterly Financial Results** (SEBI Reg 33 Outcome of Board Meeting / Statutory Financial Results PDFs).
2. **Investor Presentations** (Quarterly earnings decks / official IR presentations).
3. **Selected Annual Report Sections** (*only where essential* for baseline full-year comparison or accounting definition context, e.g., Consolidated P&L and MD&A overview).

*(Deferred beyond `v0.1`: Earnings-call transcripts, general Reg 30 corporate announcements, press releases, and opportunistic NSE/BSE XBRL parsing (`P1`).)*

### 4.3 Initial Deterministic Financial Metrics (`v0.1`)
Restricted strictly to five core non-BFSI measures (Banking/NBFC accounting templates are deferred beyond `v0.1`):

| # | Metric | Accounting & Epistemic Rule |
| :-: | :--- | :--- |
| **1** | **Revenue** | Statutory *Revenue from Operations* (preserving exact source line-item wording, e.g., *"Revenue from operations"* vs. *"Income from operations"*). Stored as `VERIFIED_FACT`. |
| **2** | **EBITDA or Defined Operating-Profit Measure** | **Never assumed to be directly disclosed or uniformly defined.** (a) If the company directly reports *Operating Profit* or *EBITDA* in a primary table, store as `VERIFIED_FACT` alongside its verbatim source label/definition. (b) If derived from statutory Ind AS P&L lines (e.g., `Profit before exceptional items and tax + Finance costs + Depreciation & amortisation`), store strictly as `CALCULATED_METRIC` with full formula and input fact references. |
| **3** | **PAT (Profit After Tax)** | Statutory *Net Profit / Profit for the period* (explicitly recording whether Total Consolidated PAT or PAT Attributable to Owners of the Parent so series remain consistent). Stored as `VERIFIED_FACT`. |
| **4** | **Operating Margin (%)** | `Operating Profit (or EBITDA) / Revenue from Operations × 100`, explicitly recording which operating-profit numerator definition was used. Stored as `CALCULATED_METRIC` (unless comparing against a management-reported margin, which is labelled with its source). |
| **5** | **YoY & QoQ Comparisons** | Deterministic percentage growth (for Revenue, Operating Profit/EBITDA, PAT) and basis-point (`bps`) change (for Operating Margin) **only where comparable periods with matching reporting basis and definition exist**; otherwise marked `NOT_COMPARABLE` / `UNRESOLVED_UNCERTAINTY`. |

### 4.4 Core Functional Requirements
- **`FR-01` (Company & Document Selection):** Select an onboarded company and inspect ingested primary PDFs by period and reporting basis (manifest/CLI ingestion in `v0.1`; live browser PDF upload is deferred to `BL-D01`).
- **`FR-02` (Scanned PDF Quarantine):** Detect scanned/image-only PDFs during ingestion (`PyMuPDF` character-density check) and quarantine them cleanly (`FLAGGED_SCANNED`) rather than emitting unreliable parses. OCR is deferred.
- **`FR-03` (Provenance-Preserving Extraction):** Extract financial statement rows and presentation commentary blocks while preserving `document_id`, `page_number`, bounding-box/table location where available, verbatim text, and extraction method.
- **`FR-04` (Exact Normalisation):** Preserve raw extracted strings while normalising monetary units (`₹ Crores`, `₹ Lakhs`, `₹ Millions`, `₹ Billions`, `Absolute ₹` → canonical INR + `₹ Crore` display), currency (`INR` vs. foreign currency mentions), fiscal period (`FY26-Q2`, etc.), and reporting basis (`CONSOLIDATED` vs. `STANDALONE`—never mixed).
- **`FR-05` (Deterministic `Decimal` Comparison):** Compute the 5 scoped metrics in Python `decimal.Decimal` with reproducible input-fact lineage.
- **`FR-06` (Narrative-vs-Numbers Analysis):** Pair management claims from Investor Presentations / essential MD&A excerpts against matching-period statutory facts and calculated metrics, assigning an evidence-linked verdict (`SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONTRADICTED`, `INSUFFICIENT_EVIDENCE`).
- **`FR-07` (Verified Research Brief):** Generate a structured brief via the configured Google Gemini adapter behind a thin model-agnostic `LLMProvider` interface, gated by the deterministic post-verifier (`V-01`–`V-07`) that validates anchor IDs, per-anchor numbers, accounting-standard separation, and non-advisory rules—separating `DETERMINISTIC_CHECKS_PASSED`/`FAILED` from human semantic review (`NOT_REVIEWED`).
- **`FR-08` (Original PDF Evidence Inspector):** Allow the user to click any cited fact, calculated metric input, or management quote to open a **PyMuPDF server-rendered highlighted page** and authenticated byte-range original PDF alongside raw extracted metadata (`interactive cell-override editing` is deferred to `BL-D01`).

---

## 5. Non-Functional & Governance Requirements

| ID | Category | Measurable Specification |
| :--- | :--- | :--- |
| **`NFR-01`** | **Provenance Completeness** | Database foreign-key constraints require every persisted `financial_facts` row to reference an existing `source_documents` row and `evidence_spans` row (`page_number >= 1`). |
| **`NFR-02`** | **Calculation Reproducibility** | Re-running the deterministic `Decimal` calculation engine on unchanged `financial_facts` inputs yields identical metric outputs across runs (`0` numeric drift). |
| **`NFR-03`** | **Zero Paid Runtime Infra** | Runs locally on a standard developer laptop using Next.js, FastAPI, local SQLite + FTS5, local file storage, and one configured LLM API/endpoint. |
| **`NFR-04`** | **Graceful LLM Isolation** | If the configured LLM endpoint is unavailable, extracted financial tables, deterministic YoY/QoQ/margin comparisons, FTS5 search, and PDF page viewing remain functional. |
| **`NFR-05`** | **Non-Advisory Product Posture** | Prototype outputs strictly support **document intelligence and factual research**—never personalised investment advice, buy/sell/hold ratings, price targets, or trade execution. *(Note: UI disclaimers alone do not establish regulatory status; any future commercial offering will undergo separate legal and regulatory assessment.)* |
| **`NFR-06`** | **IP & Clean-Room Hygiene** | Proprietary prototype (*All Rights Reserved*). Maintains an independent specification and codebase without reusing confidential ENAM information, unauthorised proprietary material, or prior project code/assets whose ownership/licensing is unconfirmed. Public frameworks, documentation, and properly licensed open-source packages are permitted. |

*(Full inclusion/exclusion tables are detailed in [scope-and-exclusions.md](./scope-and-exclusions.md).)*

---

## 6. Milestone Approvals & Remaining Decisions Requiring Founder Approval

**Resolved & Implemented Decisions:**
1. **Revised Prototype Scope & Two-Company Corpus (`BL-01`):** Approved and accepted (`13` official primary PDFs verified for Infosys and Larsen & Toubro; Infosys bundled IFRS–INR Press Releases, Fact Sheets, and FY26 AR MD&A approved as initial narrative corpus).
2. **Foundation Schema & Infosys Ingestion/Extraction (`BL-02`, `BL-02.1`, `BL-03`):** Completed and accepted (`BILLIONS` unit, dedicated `section_role` column, composite provenance FKs, and Infosys extraction with `26` Q2 FY27 facts manually verified).
3. **Deterministic Engine & Schema v5 (`BL-04`, `FA-1`, `FA-3`):** Completed and migrated (`152` calculated metrics, `428` input links, 5-run idempotency, `14` physical `STRICT` tables + `1` `FTS5` virtual table, WAL-safe online backup).
4. **LLM Provider Selection & Grounded Synthesis (`BL-05`, `T1`, `T2/T2.1/T2.1.1`):** Google Gemini REST adapter (`gemini-3.5-flash-lite`) implemented behind `LLMProvider`, paired with hardened `FTS5`/financial retrieval, honest-failure semantics, and deterministic post-verifier `V-01`–`V-07`.
5. **Authenticated Workspace & Evidence Inspector (`T3.1`–`T3.8`):** Implemented session + `scrypt` + double-submit CSRF + RBAC auth, PyMuPDF server-rendered highlighted pages + byte-range PDF streaming (superseding `PDF.js`), Vercel same-origin `/api/:path*` rewrite proxy, and PostCSS `8.5.23` fix.

**Remaining Open Items:**
1. **Larsen & Toubro Onboarding (`BL-07`):** Extraction, deterministic engine run, and cross-company validation pending.
2. **Formal Two-Company Gold Evaluation (`BL-08`):** `BL-Gold-v0.1` scoring across the remaining `102` Infosys facts, L&T, Slice C page/verdict checks, and Slice D negative controls pending.
3. **Cloud-Hosted Backend:** Migration beyond the local Windows + Cloudflare Quick Tunnel demo setup (post-submission roadmap).
