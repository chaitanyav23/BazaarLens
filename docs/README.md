# Bazaar Lens — Product & Technical Specification Index

**Program:** GIFT IFIH Young Builders' Program 2.0
**Version:** `2.0.0` (Status Reconciled Pre-Submission — 26 December 2026)
**Immediate Target:** YBP 2.0 Demonstrable Prototype Submission (27 December 2026)
**Licensing:** Proprietary Prototype — All Rights Reserved

---

## 1. Current Milestone Status

| Milestone | Scope | Status | Verified Summary |
| :--- | :--- | :---: | :--- |
| **`BL-01`** | Provisional two-company digital corpus verification & SHA-256 manifest | **Completed & Accepted** | Verified `13` official primary PDFs (`5` Infosys, `8` L&T) in [data/corpus-verification-report.md](./data/corpus-verification-report.md) and `data/samples/manifest.json`. |
| **`BL-02` / `BL-02.1`** | Minimal monorepo scaffold, SQLite (`WAL` + `STRICT` + `FTS5`) foundation, `BILLIONS` unit & composite provenance FKs | **Completed & Accepted** | Built initial `9+1` schema, `section_role` column, transactional migration, and unit tests. *(Subsequently expanded to `14+1` under Schema v5 / `FA-3`.)* |
| **`BL-03`** | Infosys PDF ingestion, hybrid triage, financial-table & bundled commentary extraction | **Completed & Accepted** | Processed `5` Infosys PDFs (`1,176` pages): `4` extracted, `1` scanned auditor/UDIN PDF quarantined (`24/25` scanned pages), `571` spans, `128` facts (`128/128` dual-extractor agreement; **`26` Q2 FY27 facts manually verified**; `102` remaining facts pending `BL-08`). |
| **`BL-04`** | Unit/period/basis normaliser & deterministic `Decimal` financial engine | **Completed** | Persisted `152` calculated metrics (`104` computed, `48` missing-period abstentions) and `428` input-provenance links on Infosys; **5/5 identical idempotency runs**; strict `Ind AS`/`IFRS` and `CONSOLIDATED`/`STANDALONE` separation. |
| **`BL-05` (`BL-05.1`–`BL-05.3`, `FA-1`, `FA-3`, `T1`, `T2`)** | Schema v5 (`14+1`), hardened `FTS5` & financial retrieval, `LLMProvider` + Gemini adapter, deterministic post-verifier `V-01`–`V-07` | **Completed (Infosys)** | Migrated persistent SQLite DB to Schema v5 (`14` physical `STRICT` tables + `1` `FTS5` virtual table, triggers `T1`–`T11`, WAL-safe backup/restore); implemented Gemini REST adapter (`gemini-3.5-flash-lite`), honest-failure semantics, and verifier `V-01`–`V-07` separating deterministic checks from `NOT_REVIEWED` human semantic review. |
| **`BL-06` (`T3.1`–`T3.8`)** | Authenticated Next.js 15 workspace, PyMuPDF evidence viewer, security hardening & Vercel proxy | **Completed (Infosys)** | Implemented `scrypt` + hash-only `HttpOnly` sessions, double-submit CSRF, `ADMIN`/`ANALYST`/`VIEWER` RBAC, rate/concurrency guards (`5/10m`, `max 1`), **PyMuPDF server-rendered highlighted pages + byte-range original PDF access** (not `PDF.js`), Vercel same-origin `/api/:path*` rewrite, and PostCSS `8.5.23` fix (`0` npm vulnerabilities). |
| **`BL-07`** | Second company onboarding & extraction (Larsen & Toubro) | **Pending** | Official L&T corpus verified in `BL-01`; extraction and engine validation not yet executed. |
| **`BL-08`** | Formal two-company gold dataset (`BL-Gold-v0.1`) & acceptance evaluation | **Pending** | Formal scoring across remaining `102` Infosys facts, L&T, Slice C page/verdict checks, and Slice D negative controls not yet completed. |
| **`BL-D01` – `BL-D05`** | Live UI upload, XBRL (`P1`), multi-provider failover, expanded ratios/transcripts, OCR & BFSI | **Deferred** | Post-`v0.1` roadmap items. |

---

## 2. Specification & Verification Package

| # | Deliverable | Relative Path | Scope Summary |
| :-: | :--- | :--- | :--- |
| **1** | **Product Requirements Document (PRD)** | [product/PRD.md](./product/PRD.md) | 2 non-BFSI companies (Infosys implemented; L&T pending), 3 primary document types, 5 core metrics, 4-tier epistemic taxonomy. |
| **2** | **Scope Boundaries & Exclusions** | [product/scope-and-exclusions.md](./product/scope-and-exclusions.md) | Prototype vs. deferred `P1` features, non-advisory regulatory qualification, and clean-room independence governance. |
| **3** | **User Journey Specification** | [product/user-journeys.md](./product/user-journeys.md) | Historical 8-step UX design reference (note: current `T3` implementation uses PyMuPDF server-rendered evidence pages rather than `PDF.js`). |
| **4** | **Technical Architecture** | [architecture/architecture.md](./architecture/architecture.md) | Implemented sequential pipeline, `PyMuPDF` + `pdfplumber` extraction, `Decimal` engine, Gemini `LLMProvider` + `V-01`–`V-07` verifier, auth/CSRF/RBAC, PyMuPDF evidence drawer, and Vercel/Quick Tunnel topology. |
| **5** | **Data & Evidence Model** | [data/evidence-model.md](./data/evidence-model.md) | SQLite Schema v5 (`14` physical relational `STRICT` tables + `1` `FTS5` virtual table, `WAL`), composite provenance FKs, `section_role`, formula lineage, and terminal-state immutability triggers. |
| **6** | **BL-01 Corpus Verification Report** | [data/corpus-verification-report.md](./data/corpus-verification-report.md) | Historical point-in-time inventory of the 13 verified official primary PDFs and SHA-256 checksums (Infosys and L&T). |
| **7** | **Evaluation Plan & BL-03 Sample** | [evaluation/evaluation-plan.md](./evaluation/evaluation-plan.md) · [evaluation/bl03-infosys-extraction-sample.md](./evaluation/bl03-infosys-extraction-sample.md) | Two-company gold dataset plan (`BL-Gold-v0.1`), 7 evaluation dimensions with current measured vs. pending status, and the manually verified 26-fact Infosys Q2 FY27 sample. |
| **8** | **Implementation Backlog** | [product/implementation-backlog.md](./product/implementation-backlog.md) | Vertical-slice milestone tracker (`BL-01`–`BL-06` completed on Infosys; `BL-07`–`BL-08` pending; `BL-D01`–`BL-D05` deferred). |
| **9** | **Risk Register** | [product/risk-register.md](./product/risk-register.md) | Active prototype, extraction, epistemic, single-LLM, local-host uptime, regulatory, and IP/licensing risks. |
| **10** | **Architecture Decision Records** | [decisions/ADR/README.md](./decisions/ADR/README.md) | Historical ADR index (`ADR-001`–`ADR-007` Accepted, `ADR-008` Deferred) with current-state reconciliation notes. |

---

## 3. Current Prototype Status & Submission Gate

The **Infosys vertical slice** is implemented end-to-end across `BL-01`–`BL-04`, `BL-05` (`Schema v5` + retrieval + Gemini adapter + `V-01`–`V-07`), and `T3` (authenticated Next.js workspace, PyMuPDF highlighted evidence viewer, Vercel proxy), backed by `116` automated test functions across `19` test files.

**Remaining open items (explicitly outside the completed Infosys slice):**
- **Larsen & Toubro onboarding (`BL-07`)** — Pending.
- **Formal two-company gold evaluation (`BL-Gold-v0.1`, `BL-08`)** — Pending (only `26` Q2 FY27 Infosys facts manually verified so far).
- **Human semantic review** — Deterministic checks (`V-01`–`V-07`) do not replace human semantic verification (`semantic_review_status = NOT_REVIEWED`).
- **Cloud-hosted backend** — Live demo backend runs locally behind a Cloudflare Quick Tunnel (see [../RUNBOOK.md](../RUNBOOK.md)).
