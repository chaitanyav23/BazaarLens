# Bazaar Lens

**Evidence-first equity research workspace for Indian listed companies.**

Bazaar Lens transforms primary corporate disclosures into structured, provenance-linked research briefs—comparing management commentary against deterministic financial calculations while explicitly distinguishing verified facts, calculated metrics, model-generated interpretations, and unresolved uncertainties.

- **Program:** GIFT IFIH Young Builders' Program 2.0 (Individual Builder)
- **Live Prototype:** [https://bazaar-lens-delta.vercel.app](https://bazaar-lens-delta.vercel.app)
  > **Availability note:** The Next.js frontend is hosted continuously on Vercel Hobby, while the FastAPI backend, SQLite database, and local PDF corpus run on the developer's Windows machine via a Cloudflare Quick Tunnel. The UI shell always loads, but login, persisted research runs, and PDF inspection require the local backend and tunnel to be online. Read-only evaluator (`VIEWER`) access credentials are shared separately via the submission materials.
- **Demo Video:** *[Demo Video — Link to be added before submission]*
- **Repository Description:** Evidence-first equity research prototype for Indian listed companies with deterministic financial calculations, source-level PDF provenance, and verification-gated LLM synthesis.
- **License:** Proprietary Prototype — **All Rights Reserved**

---

## 1. Problem & Solution

**Problem:** Equity research in India requires manually reconciling disconnected primary disclosures—quarterly financial results, bundled press releases, Fact Sheets, and annual report MD&A—while watching for unit shifts (`₹ Crores`, `₹ Lakhs`, `₹ Millions`, `₹ Billions`), `Consolidated` vs. `Standalone` mixing, accounting-standard differences (`Ind AS` vs. `IFRS`), and unsubstantiated narrative claims.

**Solution:** Bazaar Lens enforces an evidence-first architecture:
- **Zero LLM arithmetic:** Financial metrics and period comparisons are computed deterministically in Python `Decimal`.
- **Unbroken provenance:** Every fact, calculation input, and narrative citation links to a specific source document, page number, section role, and bounding-box region where captured.
- **Explicit epistemic boundaries:** Every claim is tagged as `VERIFIED_FACT`, `CALCULATED_METRIC`, `MODEL_INTERPRETATION`, or `UNRESOLVED_UNCERTAINTY`, with automated deterministic verification separated from human semantic review.

---

## 2. Implemented End-to-End Product Workflow

1. **Authenticated Access:** User signs in via `scrypt`-backed session authentication (`HttpOnly` cookie + double-submit CSRF + role checks: `ADMIN`, `ANALYST`, `VIEWER`).
2. **Research Setup:** User selects the onboarded company (**Infosys Ltd**), reporting basis (`CONSOLIDATED` or `STANDALONE`), focus period, execution mode (`LLM_SYNTHESIS` or `DETERMINISTIC_ONLY`), and research question.
3. **Scoped Evidence Retrieval:** Backend queries SQLite `FTS5` commentary spans (with partition-bounded context and boilerplate suppression) alongside structured `BL-04` financial facts and calculated metrics under strict reporting-basis separation.
4. **Brief Generation:** In `LLM_SYNTHESIS` mode, a single configured Google Gemini adapter produces a structured draft brief anchored to supplied IDs. In `DETERMINISTIC_ONLY` mode, no LLM call is made.
5. **Deterministic Post-Verification (`V-01`–`V-07`):** A Python verifier validates anchor existence, per-anchor numerical fidelity, accounting-standard separation, epistemic tags, conservative quantitative-prose rules, and non-advisory language—downgrading failed claims to `UNRESOLVED_UNCERTAINTY` rather than presenting unverified text as fact.
6. **Persistence & Review:** Verified runs are stored in SQLite (Schema v5) and rendered in four structured sections with visible epistemic, deterministic-check, and human semantic-review badges.
7. **Original PDF Evidence Inspection:** Clicking any citation opens the **PyMuPDF server-rendered page image** with bounding-box highlights (where coordinates exist) plus authenticated byte-range access to the unaltered original PDF.

---

## 3. Current Implemented Capabilities (`Infosys` Vertical Slice)

- **Corpus Verification & Quarantine (`BL-01`, `BL-03`):** Official SHA-256 manifest verification across 13 primary PDFs (`5` Infosys NSE filings, `8` L&T IR filings); hybrid page triage with automatic scanned-PDF quarantine (`FLAGGED_SCANNED`, OCR deferred); dual-strategy (`PyMuPDF` + `pdfplumber`) extraction for Infosys.
- **Database & Provenance Foundation (`BL-02`, `BL-02.1`, `FA-1`, `FA-3`):** SQLite Schema v5 (`WAL`, `STRICT`, `FTS5`, `user_version = 5`) with **14 physical `STRICT` relational tables + 1 `FTS5` virtual table**, composite company/document provenance foreign keys, formula-lineage registry, terminal-state immutability triggers (`T1`–`T11`), and WAL-safe online backup/restore helpers.
- **Deterministic Financial Engine (`BL-04`):** `Decimal` calculations preserving verbatim source labels, strict `Ind AS` vs. `IFRS` and `CONSOLIDATED` vs. `STANDALONE` separation, explicit `missing-period` abstentions, and input-level provenance links.
- **Retrieval & Grounded Synthesis (`BL-05.1`–`BL-05.3`, `T1`, `T2/T2.1/T2.1.1`):** Hardened `FTS5` retrieval, read-only structured financial retrieval, provider-agnostic `LLMProvider` protocol with Google Gemini REST adapter (`gemini-3.5-flash-lite`), honest-failure semantics (`FAILED` without silent mock fallback), and deterministic verifier `V-01`–`V-07`.
- **Authenticated Web Workspace (`T3.1`–`T3.8`):** Next.js 15 + FastAPI workspace with `scrypt` password hashing, hash-only session tokens, double-submit CSRF with cross-tab sync, trusted-origin validation, `ADMIN`/`ANALYST`/`VIEWER` RBAC, per-user LLM rate limiting (`5 runs / 10 min`) + concurrency semaphore (`max 1`), PyMuPDF highlighted page rendering, byte-range PDF streaming, and same-origin Vercel API rewrite proxy.

*Note: Arbitrary company onboarding, continuous automated filing discovery, and live browser PDF uploads are **not** implemented in this prototype.*

---

## 4. Architecture Overview

```text
Browser (HTTPS, Same-Origin Cookies + CSRF)
  │
  ▼
Vercel Hobby (Next.js 15 Frontend + /api/:path* External Rewrite Proxy)
  │
  ▼
Cloudflare Quick Tunnel (Outbound-Only Encrypted Tunnel)
  │
  ▼
Local Windows Host — FastAPI (--host 127.0.0.1, --workers 1)
  ├─ SQLite Schema v5 (14 STRICT Tables + 1 FTS5 Virtual Table, WAL)
  ├─ Local Primary PDF Corpus (gitignored SHA-256-verified filings)
  └─ Outbound HTTPS → Google Gemini API (gemini-3.5-flash-lite)
```

### Repository Structure

```text
BazaarLens/
├── README.md                        # Evaluator-facing overview & setup
├── RUNBOOK.md                       # Local startup, tunnel & shutdown guide
├── .env.example                     # Safe placeholder environment template
├── .python-version                  # Python 3.12 pin
├── backend/
│   ├── pyproject.toml               # Backend dependencies & pytest config
│   └── app/
│       ├── main.py                  # FastAPI app factory, headers & error handlers
│       ├── core/                    # Config, security, units, section roles, formula registry
│       ├── db/                      # Schema v5 DDL, migrations, WAL backup, auth & core repos
│       ├── ingestion/               # Manifest SHA-256 verifier & scanned-PDF triage
│       ├── extraction/              # Dual-strategy table & bundled commentary extractors
│       ├── engine/                  # Frozen BL-04 deterministic Decimal engine
│       ├── retrieval/               # Hardened FTS5 & structured financial retrievers
│       ├── llm/                     # LLMProvider protocol & Gemini REST adapter
│       ├── research/                # Evidence packet builder, service & V-01..V-07 verifier
│       ├── api/                     # Auth, companies, research & PyMuPDF document endpoints
│       └── cli/                     # Local interactive user provisioning CLI
├── frontend/
│   ├── next.config.ts               # Build-time HTTPS /api/:path* rewrite & tracing root
│   ├── package.json / package-lock.json
│   └── src/
│       ├── app/                     # Next.js App Router shell & styles
│       ├── components/              # LoginForm, ResearchWorkspace, ResearchBriefView, ClaimCard, PdfEvidenceDrawer
│       └── lib/                     # Typed API client (relative/same-origin CSRF) & domain types
├── data/
│   └── samples/manifest.json        # Official source URLs, metadata & SHA-256 checksums
├── docs/                            # Product, architecture, data, ADR & evaluation specifications
└── tests/
    ├── unit/                        # 99 unit tests across migrations, engine, retrieval, LLM & verifier
    └── integration/                 # 17 integration tests (BL-03, BL-04, BL-05, T3 API/auth/PDF)
```

Detailed specifications live in [docs/README.md](./docs/README.md) and operational steps in [RUNBOOK.md](./RUNBOOK.md).

---

## 5. Evidence & Claim Classification Approach

| Epistemic Class | Meaning | Verification Status |
| :--- | :--- | :--- |
| **`VERIFIED_FACT`** | Direct figure from a statutory table or source-attributed verbatim management statement (proving *what the source stated*, not independent external truth). | Automated checks validate anchor, unit, basis, and value. |
| **`CALCULATED_METRIC`** | Output of a deterministic Python `Decimal` formula with persisted input-fact lineage (`calculated_metric_inputs`). | Reproducible formula & complete input links enforced. |
| **`MODEL_INTERPRETATION`** | LLM-generated analytical comparison synthesizing supplied evidence anchors. | Checked structurally by `V-01`–`V-07`; **human semantic review remains required (`NOT_REVIEWED`)**. |
| **`UNRESOLVED_UNCERTAINTY`** | Missing comparison periods, incomplete provenance, unreconciled disclosures, or claims downgraded by deterministic post-verification. | Surfaced explicitly instead of guessing. |

**Important distinction:** Passing deterministic verification (`DETERMINISTIC_CHECKS_PASSED`) proves citation existence, numerical consistency, accounting-standard fidelity, and non-advisory policy compliance. It does **not** constitute independent semantic verification (`SEMANTICALLY_REVIEWED`).

---

## 6. Current Prototype Limitations

1. **Single complete vertical slice:** **Infosys Ltd** is the complete demonstrated end-to-end vertical slice. **Larsen & Toubro (`BL-07`)** filings are manifest-verified in `BL-01`, but extraction and onboarding remain pending.
2. **Incomplete gold evaluation:** Formal two-company gold evaluation (`BL-Gold-v0.1`, `BL-08`) remains pending. Only **26 Q2 FY27 Infosys facts** have been manually verified against rendered source PDF pages.
3. **Deterministic ≠ semantic verification:** `V-01`–`V-07` do not replace independent human semantic review of natural-language conclusions.
4. **Human review required for AI interpretations:** `MODEL_INTERPRETATION` claims and non-advisory research briefs support human analysis; they are not investment advice, buy/sell ratings, or target prices.
5. **No automated onboarding or live discovery:** Arbitrary company onboarding, continuous exchange filing discovery, and live UI PDF uploads (`BL-D01`) remain roadmap work.
6. **Local-host backend dependency:** The live public demo's backend, SQLite database, and PDF corpus reside on the developer's local Windows machine behind a Cloudflare Quick Tunnel.
7. **Deferred capabilities:** Scanned-PDF OCR, Banking/NBFC accounting templates, XBRL cross-checking, and multi-provider LLM failover are deferred beyond `v0.1`.

---

## 7. Honest Validation Results

| Verification Layer | Measured Result |
| :--- | :--- |
| **Corpus Verification (`BL-01`)** | `13` official primary PDFs verified by SHA-256 (`5` Infosys NSE filings, `8` L&T IR filings); raw PDFs kept gitignored locally. |
| **Infosys Extraction (`BL-03`)** | `5` PDFs (`1,176` pages): `4` extracted, `1` scanned auditor/UDIN PDF quarantined (`24/25` scanned pages); `571` evidence spans; `128` financial facts (`128/128` dual-extractor agreement; **`26` Q2 FY27 facts manually verified** against rendered PDF pages; remaining `102` facts pending formal `BL-08` evaluation). |
| **Deterministic Engine (`BL-04`)** | `152` calculated metrics (`104` computed, `48` missing-period abstentions), `428` input-provenance links, **5/5 identical consecutive idempotency runs**. |
| **Automated Test Suite** | `19` test files containing **`116` test functions** (`99` unit + `17` integration) covering schema migrations `v1→v5`, composite provenance FKs, `BL-03` extraction, `BL-04` calculations, `BL-05` retrieval, `T1` Gemini provider, `T2` verifier `V-01`–`V-07`, and `T3` auth/CSRF/rate-limiting/PDF endpoints. |
| **Frontend Security Audit** | Next.js `15.5.31` with targeted `postcss@8.5.23` override; `npm audit` reports **`0 vulnerabilities`**. |
| **Formal Two-Company Gold Eval (`BL-08`)** | **Pending** (not yet measured). |

---

## 8. Technology Stack

- **Frontend:** Next.js 15, React 19, TypeScript (hosted on Vercel Hobby with build-time `/api/:path*` external rewrite)
- **Backend:** FastAPI, Python 3.12, Pydantic v2, Uvicorn (`--workers 1`)
- **Storage & Search:** SQLite Schema v5 (`WAL`, `STRICT`, 14 physical tables + 1 `FTS5` virtual table)
- **Document Processing:** PyMuPDF (text triage, extraction & server-side highlighted PNG rendering) + `pdfplumber` (table extraction)
- **LLM Integration:** Thin `LLMProvider` protocol with Google Gemini REST adapter (`gemini-3.5-flash-lite`)
- **Security:** `scrypt` password hashing, hash-only `HttpOnly` session cookies, double-submit CSRF + trusted-origin validation, `ADMIN`/`ANALYST`/`VIEWER` RBAC, per-user LLM rate limiting (`5/10 min`), and concurrency guard (`max 1`)

---

## 9. Future Roadmap

- **`BL-07`:** Larsen & Toubro extraction and onboarding (validating Consolidated vs. Standalone industrial disclosures).
- **`BL-08`:** Formal two-company gold dataset evaluation (`BL-Gold-v0.1`) across extraction, units, basis isolation, citations, calculations, narrative verdicts, and abstentions.
- **`BL-D01`–`BL-D05`:** Live UI PDF upload & review editing, opportunistic NSE/BSE XBRL cross-checks, secondary LLM adapters, expanded financial ratios/transcripts, OCR for scanned PDFs, and BFSI templates.
- **Deployment Hardening:** Migration from local Windows + Quick Tunnel to an always-on cloud host with managed persistent storage and off-host scheduled backups.

---

## 10. Local Setup & Verification

1. **Configure environment (never commit `.env`):**
   ```powershell
   Copy-Item .env.example .env
   # Set BL_LLM_API_KEY and required local settings in .env
   ```
2. **Backend tests (no live Gemini calls required):**
   ```powershell
   cd backend
   ..\.venv\Scripts\python.exe -m pytest -q ../tests/unit ../tests/integration
   ```
3. **Frontend typecheck & build:**
   ```powershell
   cd frontend
   npm ci
   npm run typecheck
   npm run build
   ```
4. **Provision local accounts & run services:** See [RUNBOOK.md](./RUNBOOK.md) for loopback-only FastAPI startup, Cloudflare Quick Tunnel, health verification, and shutdown steps. *(Note: Local PDF corpus files are excluded from Git for copyright hygiene; see `data/samples/manifest.json` and [docs/data/corpus-verification-report.md](./docs/data/corpus-verification-report.md) for official primary filing URLs and SHA-256 hashes.)*

---

## 11. Licensing & Proprietary Notice

**Copyright © 2026 Bazaar Lens. All Rights Reserved.**

This repository is a proprietary prototype. No open-source licence is granted; copying, redistribution, modification, or commercial use requires explicit prior written permission from the founder. Third-party corporate disclosure PDFs remain the property of their respective issuers and are excluded from version control.
