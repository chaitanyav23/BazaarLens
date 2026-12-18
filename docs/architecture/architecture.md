# Bazaar Lens — Technical Architecture Specification

**Document ID:** `BL-ARCH-001`
**Version:** `1.3.0` (Updated for FA-3 Schema v5 Storage, Backup & CSRF Architecture)
**Date:** 18 December 2026
**Status:** Active Specification (`BL-01`–`BL-05.3` & `FA-1` Accepted; `FA-3` Schema v5 Code Implemented Pending Real DB Migration Authorisation)
**Companion Documents:** [PRD.md](../product/PRD.md) · [evidence-model.md](../data/evidence-model.md) · [scope-and-exclusions.md](../product/scope-and-exclusions.md)

---

## 1. Architectural Principles (`v0.1` Prototype)

1. **Provenance by Schema Design:** Financial figures and brief claims retain foreign-key links to `source_documents` and `evidence_spans` (`page_number`, verbatim text, and optional bounding box).
2. **Deterministic `Decimal` Arithmetic, Never Assumed Definitions:** Python `decimal.Decimal` computes all financial metrics and period comparisons. The engine never assumes `EBITDA` is uniformly defined or present on a statutory P&L face—preserving verbatim source labels for reported measures and classifying derived figures explicitly as `CALCULATED_METRIC`.
3. **Simple Sequential Workflow over Orchestration Bloat:** The research workflow runs as a direct, synchronous/stepwise Python pipeline service—no autonomous multi-agent swarms, no message brokers, and no complex DAG framework dependencies.
4. **Minimum Viable Persistence (`SQLite + FTS5`):** Only the tables required for the initial 8-step vertical slice are implemented. Vector databases are excluded unless a measured retrieval limitation is demonstrated on the prototype gold dataset.
5. **Single Configured LLM Provider Behind a Thin Interface:** A minimal Python `LLMProvider` protocol keeps business logic vendor-neutral, while `v0.1` implements **only one configured provider adapter** (selected by the founder) plus a deterministic post-generation verifier. Multi-provider adapters and automated failover are deferred.

---

## 2. Simplified System Architecture

```mermaid
flowchart TB
    subgraph Frontend["Frontend — Next.js + TypeScript"]
        WS["Company & Primary Document Selector"]
        FIN["Normalised Financial Table & [fx] Formula Popover"]
        NVN["Narrative-vs-Numbers Comparison Cards & Brief"]
        PDF["PDF.js Original Page Evidence Drawer"]
    end

    subgraph Backend["Backend — FastAPI + Python 3.12"]
        API["FastAPI REST Endpoints (Typed Pydantic Schemas)"]
        ING["Document Triage & Quarantine (PyMuPDF)"]
        EXT["Table & Commentary Extractor (pdfplumber + PyMuPDF)"]
        NORM["Unit, Period & Basis Normaliser"]
        CALC["5-Metric Decimal Comparison Engine"]
        RET["Scoped SQL + SQLite FTS5 Retriever"]
        SYN["Bounded Brief Synthesiser (Thin LLMProvider Interface)"]
        VER["Deterministic Citation & Number Post-Verifier"]
    end

    subgraph LocalStore["Local Zero-Cost Storage"]
        DB[("SQLite (WAL, STRICT, Minimal Schema + FTS5)")]
        FILES[("Local Content-Addressed PDF Store (SHA-256)")]
    end

    subgraph LLM["External Model Endpoint"]
        PROV["Single Configured LLM Provider (Founder Decision)"]
    end

    Frontend <-->|"JSON + Byte-Range PDF"| API
    API --> ING --> EXT --> NORM --> CALC
    API --> RET --> SYN --> VER
    ING --> FILES
    ING --> DB
    EXT --> FILES
    EXT --> DB
    NORM --> DB
    CALC --> DB
    RET --> DB
    VER --> DB
    SYN <-->|"Structured JSON Schema"| PROV
```

---

## 3. Primary End-to-End Prototype Workflow

The architecture directly implements the 8-step prototype workflow:

```mermaid
flowchart LR
    W1["1. Company Selection"] --> W2["2. Select Primary Documents"]
    W2 --> W3["3. Extract Tables & Commentary"]
    W3 --> W4["4. Normalise Financial Figures"]
    W4 --> W5["5. Compare Selected Metrics"]
    W5 --> W6["6. Compare Narrative vs. Figures"]
    W6 --> W7["7. Generate Verified Brief"]
    W7 --> W8["8. Inspect Original PDF Evidence"]
    W2 -.->|"Low Text Density"| Q1(["Quarantine Scanned PDF"])
    W4 -.->|"Low Parse Confidence"| H1(["Human Review Flag"])
```

### Step-by-Step Technical Execution

1. **Company Selection:**
   - Resolves one of the two provisional non-BFSI companies (**Infosys Ltd** or **Larsen & Toubro Ltd**), loading its fiscal calendar (`Apr–Mar`) and active reporting basis (`CONSOLIDATED` default; `STANDALONE` toggle).
2. **Select Primary Documents (with Pre-Flight Triage):**
   - Loads selected primary PDFs across the three supported `v0.1` types: **Quarterly Financial Results**, **Investor Presentations**, and **Selected Annual Report Sections** (only where essential).
   - Computes SHA-256 hash and runs `PyMuPDF` pre-flight character-density triage. Any scanned/image-only PDF is marked `FLAGGED_SCANNED` and quarantined immediately (OCR is deferred beyond `v0.1`).
3. **Extract Financial Tables and Commentary:**
   - **Tables (`pdfplumber` + `PyMuPDF`):** Extracts target P&L / financial result rows, capturing `page_number`, verbatim row label, raw cell value, column date header, unit header, and bounding-box coordinates `[x0, y0, x1, y1]` where reliably available into `evidence_spans`.
   - **Commentary (`PyMuPDF`):** Extracts slide text blocks from Investor Presentations and essential narrative paragraphs into `evidence_spans` indexed directly by `evidence_spans_fts` (`FTS5`).
4. **Normalise Financial Figures:**
   - Parses Indian formatted numbers (`1,42,500`, `(142.50)`), preserves `raw_value_text`, `raw_unit` (`CRORES`, `LAKHS`, `MILLIONS`, `BILLIONS`, `ABSOLUTE`), and `currency` (`INR`), and scales monetary figures deterministically via `Decimal` into `canonical_value_inr` and `display_value_crores`.
   - Normalises period headers into canonical identifiers (`FY2026-Q2`, `FY2026-Q1`, `FY2025-Q2`) and enforces strict separation between `CONSOLIDATED` and `STANDALONE` rows.
   - Maps rows to the scoped reported component set (`REVENUE`, `OPERATING_PROFIT_REPORTED`, `EBITDA_REPORTED`, `PAT`, plus statutory component lines `PBT_BEFORE_EXCEPTIONAL`, `OTHER_INCOME`, `FINANCE_COSTS`, `FINANCE_COSTS_FINANCIAL_SERVICES`, `DEPRECIATION_AMORTISATION` where needed to derive operating profit/EBITDA transparently without assuming a universal formula).
5. **Compare Selected Financial Metrics (Deterministic `Decimal` Engine):**
   - Computes only the scoped `v0.1` metrics for matching `(company_id, reporting_basis)`:
     - **Operating Profit / EBITDA:** Uses reported `VERIFIED_FACT` with verbatim source definition if directly disclosed (e.g., Infosys reported *Operating profit*); otherwise derives a clearly defined `CALCULATED_METRIC` from statutory lines (if all required component lines are verified) or abstains cleanly if definitions cannot be reconciled.
     - **Operating Margin (%):** `(Operating_Profit_or_EBITDA / Revenue) * 100` (`CALCULATED_METRIC`).
     - **YoY & QoQ Comparisons:** Percentage change for `Revenue`, `Operating Profit / EBITDA`, and `PAT`; basis-point (`bps`) change for `Operating Margin`—computed **only** when the exact comparable period (`Q(t-1)` or `Q(t-4)`) exists under the same `reporting_basis` and metric definition, with positive base denominator.
6. **Compare Management Narrative Against Reported Figures:**
   - Retrieves relevant commentary `evidence_spans` from Investor Presentations / essential MD&A via scoped SQL + `FTS5` search alongside the deterministic metrics from Step 5.
   - Evaluates narrative claims focusing on revenue momentum, operating margins, and profitability against reported figures, classifying each comparison as `SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONTRADICTED`, or `INSUFFICIENT_EVIDENCE`.
7. **Generate Evidence-Linked Research Brief (with Deterministic Post-Verification):**
   - Calls the single configured `LLMProvider` adapter using a strict JSON Schema contract requiring explicit `span_id`, `fact_id`, or `calc_id` references for every claim and epistemic classification (`VERIFIED_FACT`, `CALCULATED_METRIC`, `MODEL_INTERPRETATION`, `UNRESOLVED_UNCERTAINTY`).
   - Runs a deterministic Python post-verifier checking: (a) all cited IDs exist for that company and reporting basis, (b) inline numbers match linked facts/calculations within display rounding tolerance (`±0.05` units / `±0.5%`), and (c) no personalised advice or buy/sell language appears. Any claim failing verification is downgraded to `UNRESOLVED_UNCERTAINTY`.
8. **Inspect Original PDF Evidence:**
   - FastAPI streams the local primary PDF to the Next.js client (`PDF.js`), jumping directly to `page_number`, overlaying `bbox_json` when present, and showing raw value, unit, reporting basis, formula lineage, and validation status.

---

### Failure Modes & Human-Verification Checkpoints

| Workflow Step | Realistic Failure Case | System Handling & Human Verification Point |
| :--- | :--- | :--- |
| **Step 2 (Documents)** | Primary filing for a quarter is a scanned image PDF without a reliable digital text layer. | `PyMuPDF` flags `FLAGGED_SCANNED` and quarantines the document. **Human Checkpoint:** Researcher/founder inspects notice and supplies an official digital IR/exchange PDF if available. |
| **Step 3–4 (Extraction & Normalisation)** | Multi-column industrial P&L table (e.g., L&T Consolidated results) wraps line labels or shifts column alignment. | Column parity and basic subtotal checks flag `validation_status = NEEDS_HUMAN_REVIEW`. **Human Checkpoint:** User inspects the extracted row alongside the original PDF page in the UI and confirms or rejects before relying on downstream metrics. |
| **Step 4–5 (Operating Profit / EBITDA)** | Presentation cites "EBITDA margin" including/excluding other income while statutory Reg 33 P&L reports separate expense lines without an EBITDA subtotal. | System never conflates the two: deck statement is anchored as a narrative span, statutory components produce a documented `CALCULATED_METRIC`, and any definition gap is surfaced as `PARTIALLY_SUPPORTED` or `UNRESOLVED_UNCERTAINTY`. |
| **Step 7 (Synthesis)** | LLM cites an invalid ID, misstates QoQ as YoY, or overstates certainty without statutory data. | Deterministic post-verifier catches missing/mismatched anchors and converts the item to `UNRESOLVED_UNCERTAINTY` with an audit note. |

---

## 4. Technical Stack Summary & Simplifications

| Layer | Retained Choice | `v0.1` Prototype Simplification |
| :--- | :--- | :--- |
| **Frontend** | Next.js + TypeScript + `react-pdf` (`PDF.js`) | Single cohesive workspace view + split-screen PDF Evidence Drawer; no auth walls or multi-page dashboard sprawl. |
| **Backend** | FastAPI + Python 3.12 + Pydantic v2 | Direct synchronous/async service calls; zero background task queues (Celery/Redis excluded). |
| **Database & Search** | SQLite (`WAL`, `STRICT`) + `FTS5` | **14 physical `STRICT` relational tables + 1 `FTS5` virtual table** ([evidence-model.md](../data/evidence-model.md)) under Schema v5 (`foreign_keys = ON`, `recursive_triggers = ON`, `busy_timeout = 10000`, `WAL`, `synchronous = NORMAL` verified in `open_connection()`), with WAL-safe `sqlite3.Connection.backup()` verification (`backend/app/db/backup.py`), formula-lineage registry (`BL04_FORMULA_REGISTRY`), Triggers `T1`–`T11`, `change_events` SSE replay/watermark pruning, and explicit `BL_TRUSTED_ORIGINS` CSRF origin & hash-only token/scrypt security foundation (`backend/app/core/security.py`). Single-worker write serialization required; vector DB excluded. |
| **PDF Parsing** | `PyMuPDF` + `pdfplumber` | Primary extraction path for `v0.1`. Opportunistic NSE/BSE XBRL parsing kept as `P1` (deferred past initial submission slice). OCR deferred. |
| **Financial Math** | Python `decimal.Decimal` | Scoped strictly to the 5 core non-BFSI metrics (`Revenue`, `Operating Profit/EBITDA`, `PAT`, `Operating Margin`, `YoY/QoQ`). |
| **LLM Integration** | Thin `LLMProvider` Python Protocol | Implements **one configured provider adapter** initially (pending founder selection). Multi-provider adapters and automated failover deferred. |

---

## 5. Data-Source, Licensing & Corpus Governance

1. **Official Primary Disclosures Only:** Source documents for **Infosys** and **Larsen & Toubro** are obtained exclusively from official NSE filings, BSE filings, or official Company Investor Relations portals—never scraped from third-party aggregators and never obtained by bypassing WAFs or CAPTCHAs.
2. **Provisional Cohort Verification Gate:** Before writing extraction tuning code, the builder verifies digital text-layer availability for the candidate quarterly results and investor presentations of Infosys and L&T. If a suitable digital corpus cannot be established for either company, the blocker is reported to the founder rather than silently substituting another company.
3. **Proprietary Prototype & Asset Hygiene:**
   - The repository and specification are proprietary (**All Rights Reserved**; no open-source licence added).
   - Raw third-party corporate PDFs are stored in gitignored local storage (`data/processed/blobs/`) indexed by a metadata manifest (`data/samples/manifest.json` recording official `source_url`, `published_at`, and `sha256_hash`).
   - All product code and documentation are developed independently without reusing confidential ENAM information, unauthorised proprietary material, or unconfirmed prior repositories/assets.
