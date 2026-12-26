# Bazaar Lens — Technical Architecture Specification

**Document ID:** `BL-ARCH-001`
**Version:** `1.4.0` (Reconciled for Implemented `T1`–`T3`, Schema v5 & Deployment Topology)
**Date:** 26 December 2026
**Status:** Implemented Prototype Architecture — Infosys Vertical Slice Complete (`BL-01`–`BL-04`, `BL-05`, Schema v5 Migrated, `T1`–`T3` Implemented); L&T Extraction (`BL-07`) & Gold Eval (`BL-08`) Pending
**Companion Documents:** [PRD.md](../product/PRD.md) · [evidence-model.md](../data/evidence-model.md) · [scope-and-exclusions.md](../product/scope-and-exclusions.md) · [RUNBOOK.md](../../RUNBOOK.md)

---

## 1. Architectural Principles (`v0.1` Prototype)

1. **Provenance by Schema Design:** Financial figures and brief claims retain composite foreign-key links to `source_documents` and `evidence_spans` (`page_number`, `section_role`, verbatim text, and optional bounding box).
2. **Deterministic `Decimal` Arithmetic, Never Assumed Definitions:** Python `decimal.Decimal` computes all financial metrics and period comparisons. The engine never assumes `EBITDA` is uniformly defined or present on a statutory P&L face—preserving verbatim source labels for reported measures and classifying derived figures explicitly as `CALCULATED_METRIC`.
3. **Simple Sequential Workflow over Orchestration Bloat:** The research workflow runs as a direct, synchronous Python pipeline service—no autonomous multi-agent swarms, no message brokers, and no external DAG orchestration framework.
4. **Minimum Viable Persistence (`SQLite + FTS5`):** SQLite Schema v5 (`WAL`, `STRICT`, `FTS5`) persists corpus metadata, evidence spans, financial facts, calculated metrics, research runs, auth sessions, and application state without requiring a vector database or paid managed database.
5. **Single Configured LLM Provider Behind a Thin Interface:** A minimal Python `LLMProvider` protocol keeps business logic vendor-neutral. `v0.1` implements **one** configured provider adapter (**Google Gemini REST API**, `gemini-3.5-flash-lite`) plus a deterministic post-generation verifier (`V-01`–`V-07`). Multi-provider adapters and automated failover are deferred.

---

## 2. Implemented System Architecture

```mermaid
flowchart TB
    subgraph Edge["Public Frontend & Tunnel (₹0/mo Demo Topology)"]
        VC["Vercel Hobby — Next.js 15 App + /api/:path* External Rewrite"]
        CF["Cloudflare Quick Tunnel (Outbound-Only HTTPS)"]
    end

    subgraph Frontend["Frontend — Next.js 15 + React 19 + TypeScript"]
        AUTH["LoginForm (scrypt Session + CSRF Sync)"]
        WS["ResearchWorkspace (Company, Basis, Period, Mode, Run History)"]
        BRIEF["ResearchBriefView & ClaimCard (Epistemic + Check Badges)"]
        PDF["PdfEvidenceDrawer (PyMuPDF PNG Highlight + Original PDF)"]
    end

    subgraph Backend["Backend — FastAPI + Python 3.12 (127.0.0.1, --workers 1)"]
        API["FastAPI REST API (Auth, CSRF, RBAC, Rate/Concurrency Guard)"]
        ING["Document Triage & Quarantine (PyMuPDF)"]
        EXT["Table & Commentary Extractor (pdfplumber + PyMuPDF)"]
        NORM["Unit, Period & Basis Normaliser"]
        CALC["BL-04 Deterministic Decimal Engine"]
        RET["Hardened FTS5 & Structured Financial Retriever"]
        SYN["Bounded Synthesis Service (LLMProvider Protocol)"]
        VER["Deterministic Post-Verifier (V-01..V-07)"]
    end

    subgraph LocalStore["Local Windows NTFS Storage"]
        DB[("SQLite Schema v5 (14 STRICT Tables + 1 FTS5, WAL)")]
        FILES[("Local Primary PDF Corpus (SHA-256 Verified)")]
    end

    subgraph LLM["External Model Endpoint"]
        PROV["Google Gemini REST API (gemini-3.5-flash-lite)"]
    end

    Frontend --> VC --> CF --> API
    API --> ING --> EXT --> NORM --> CALC
    API --> RET --> SYN --> VER
    API -->|"PyMuPDF Page PNG + Byte-Range PDF"| FILES
    ING --> FILES
    ING --> DB
    EXT --> DB
    NORM --> DB
    CALC --> DB
    RET --> DB
    VER --> DB
    SYN <-->|"Structured JSON Schema"| PROV
```

---

## 3. End-to-End Prototype Workflow

```mermaid
flowchart LR
    W1["1. Auth Login"] --> W2["2. Select Company, Basis, Period & Mode"]
    W2 --> W3["3. Scoped FTS5 & BL-04 Retrieval"]
    W3 --> W4["4. Gemini Synthesis or Deterministic-Only"]
    W4 --> W5["5. Post-Verifier (V-01..V-07)"]
    W5 --> W6["6. Persist Brief & Badges"]
    W6 --> W7["7. PyMuPDF Highlighted Page & PDF Inspection"]
    W3 -.->|"Missing Period / Incomplete Inputs"| U1(["Abstain as UNRESOLVED_UNCERTAINTY"])
    W5 -.->|"Failed Anchor / Number / Standard Check"| D1(["Downgrade to UNRESOLVED_UNCERTAINTY"])
```

### Technical Execution Stages

1. **Authentication & Authorisation (`T3`):**
   - Verifies passwords using salted `scrypt` hashes; stores only SHA-256 digests of session and CSRF tokens in `sessions`.
   - Protects state-changing endpoints with strict `BL_TRUSTED_ORIGINS` validation (`Origin`/`Referer`) and double-submit `X-CSRF-Token` verification.
   - Enforces `ADMIN` / `ANALYST` / `VIEWER` RBAC (`VIEWER` is read-only) plus in-process LLM rate limiting (`5 runs / 10 min` per user) and concurrency semaphore (`max 1` active Gemini request).
2. **Corpus Ingestion & Triage (`BL-01` / `BL-03`):**
   - Verifies official PDFs against SHA-256 hashes in `data/samples/manifest.json`.
   - Runs `PyMuPDF` page-level hybrid text triage; scanned/image-only PDFs are quarantined (`FLAGGED_SCANNED`, OCR deferred).
   - Infosys (`5` PDFs) is extracted and persisted; L&T (`8` PDFs verified in `BL-01`) extraction remains pending (`BL-07`).
3. **Extraction & Normalisation (`BL-03` / `BL-04`):**
   - Extracts financial tables (`PyMuPDF` coordinates + `pdfplumber` text) and bundled commentary/Fact Sheet/MD&A spans (`evidence_spans` indexed by `evidence_spans_fts`).
   - Preserves `raw_value_text`, `raw_unit` (`CRORES`, `LAKHS`, `MILLIONS`, `BILLIONS`, `ABSOLUTE`), `currency`, `accounting_standard` (`IND_AS` / `IFRS_INR`), and `reporting_basis` (`CONSOLIDATED` / `STANDALONE`), scaling deterministically via `Decimal` into `canonical_value_inr` and `display_value_crores`.
4. **Deterministic Financial Engine (`BL-04`):**
   - Computes metrics strictly within matching `(company_id, reporting_basis)` scope using registry-backed formulas (`formula_lineage_id`, `formula_version`, `calc_revision`) and immutable `ACTIVE`/`SUPERSEDED`/`RETIRED` lifecycle states.
   - Preserves verbatim source labels for reported measures (`VERIFIED_FACT`) and labels derived operating-profit/margin/growth figures as `CALCULATED_METRIC` with complete `calculated_metric_inputs` lineage.
5. **Scoped Retrieval (`BL-05.2` / `BL-05.3`):**
   - Hardened `FTS5` query sanitisation, BM25 ranking, boilerplate suppression, duplicate preservation, partition-bounded context, and strict reporting-basis separation (mismatched statutory statements are excluded from contextual neighbours).
   - Read-only structured financial retrieval routes incomplete calculation provenance to `abstained_metrics` (`UNRESOLVED_UNCERTAINTY`).
6. **Grounded Synthesis & Honest Failure (`T1` / `T2`):**
   - In `LLM_SYNTHESIS` mode, constructs a bounded evidence packet and calls Google Gemini (`gemini-3.5-flash-lite`) via strict JSON Schema validation (`BL_LLM_TIMEOUT_SECONDS=75`, `BL_LLM_MAX_RETRIES=0` recommended behind Cloudflare's 100s timeout).
   - On upstream errors or unconfigured provider, records `FAILED` honestly with secret-redacted `error_summary` rather than substituting silent canned output.
   - In `DETERMINISTIC_ONLY` mode, returns deterministic evidence directly without invoking the LLM.
7. **Deterministic Post-Verifier (`V-01`–`V-07`):**
   - Validates anchor existence, per-anchor numerical matching (including units, negatives, and percentage ranges), accounting-standard separation (`IND_AS` vs. `IFRS_INR` cannot be mixed inside a single `VERIFIED_FACT` claim), epistemic-class compliance, conservative quantitative-prose rules, and non-advisory language redaction.
   - Outputs `DETERMINISTIC_CHECKS_PASSED` or `DETERMINISTIC_CHECKS_FAILED` separately from `semantic_review_status` (`NOT_REVIEWED` until independently reviewed by a human).
8. **Evidence Inspection (`T3` — `G-1`):**
   - FastAPI serves **PyMuPDF server-rendered PNG page images** (`/api/v1/documents/{id}/pages/{page}/render?bbox=...`) with bounding-box highlights drawn directly onto the cited page, plus **authenticated byte-range PDF streaming** (`/api/v1/documents/{id}/pdf`) with strict canonical path-containment, symlink-escape blocking, and `.pdf` suffix enforcement.

---

### Failure Modes & Human-Verification Checkpoints

| Workflow Stage | Failure Mode | System Handling & Human Checkpoint |
| :--- | :--- | :--- |
| **Ingestion** | Scanned/image-only PDF filing | `PyMuPDF` flags `FLAGGED_SCANNED` and quarantines the document (OCR deferred). |
| **Extraction & Engine** | Missing prior period or incomplete input provenance | Engine abstains explicitly (`NOT_COMPARABLE_MISSING_PERIOD` / `abstained_metrics` as `UNRESOLVED_UNCERTAINTY`). |
| **Synthesis (`LLM`)** | Upstream `429`/`5xx`, timeout, or invalid JSON | Honest `FAILED` run status with secret-redacted error summary; previously persisted briefs and financial tables remain accessible. |
| **Verification (`V-01`–`V-07`)** | Mixed standards, unanchored number, or advisory language | Claim downgraded to `UNRESOLVED_UNCERTAINTY` (or policy-rejected) with explicit verification notes; semantic meaning still requires human review. |

---

## 4. Technical Stack Summary

| Layer | Implemented Technology | Key Design Notes |
| :--- | :--- | :--- |
| **Frontend** | Next.js 15, React 19, TypeScript (`postcss@8.5.23` override) | Hosted on Vercel Hobby with build-time HTTPS `/api/:path*` external rewrite (`BL_BACKEND_ORIGIN`) and relative same-origin API base (`NEXT_PUBLIC_API_BASE_URL=/`). |
| **Evidence Viewer** | **PyMuPDF server-rendered PNG + native byte-range PDF** | Superseded earlier `PDF.js`/`react-pdf` plan to avoid client-side coordinate alignment complexity and enforce authenticated server-side path containment. |
| **Backend** | FastAPI, Python 3.12, Pydantic v2, Uvicorn | Single worker (`--workers 1`), bound to `127.0.0.1:8000` behind Cloudflare Quick Tunnel; production mode disables `/docs`, `/redoc`, `/openapi.json` and emits HSTS, CSP, `X-Frame-Options: DENY`, and `nosniff`. |
| **Auth & Security** | `scrypt`, hash-only `HttpOnly` cookies, double-submit CSRF | `ADMIN` / `ANALYST` / `VIEWER` RBAC, `BL_TRUSTED_ORIGINS` allowlist, cross-tab `BroadcastChannel` CSRF sync, per-user LLM limiter (`5/10m`) + semaphore (`max 1`). |
| **Database & Search** | SQLite Schema v5 (`WAL`, `STRICT`) + `FTS5` | **14 physical `STRICT` relational tables + 1 `FTS5` virtual table** ([evidence-model.md](../data/evidence-model.md)), triggers `T1`–`T11`, formula-lineage registry, WAL-safe `sqlite3.Connection.backup()` verification (`backend/app/db/backup.py`). |
| **PDF Parsing** | `PyMuPDF` + `pdfplumber` | Primary extraction path for `v0.1`. XBRL (`P1`) and OCR deferred. |
| **LLM Integration** | Thin `LLMProvider` protocol + Google Gemini REST adapter | Configured with `BL_LLM_PROVIDER=gemini` and `BL_LLM_MODEL_ID=gemini-3.5-flash-lite`; multi-provider adapters and failover deferred. |

---

## 5. Data-Source, Licensing & Corpus Governance

1. **Official Primary Disclosures Only:** Source documents for **Infosys** and **Larsen & Toubro** are obtained exclusively from official NSE filings, BSE filings, or official Company Investor Relations portals—never scraped from third-party aggregators and never obtained by bypassing WAFs or CAPTCHAs.
2. **Corpus Hygiene:** Raw third-party corporate PDFs are stored in gitignored local storage (`data/processed/corpus/`) indexed by the tracked metadata manifest (`data/samples/manifest.json` recording official `source_url`, `published_at`, and `sha256_hash`).
3. **Proprietary Prototype:** The repository and specifications are proprietary (**All Rights Reserved**; no open-source licence added). All code and documentation are developed independently without reusing confidential ENAM information or unauthorised third-party code/assets.
