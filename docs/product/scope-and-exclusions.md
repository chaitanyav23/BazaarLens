# Bazaar Lens — Scope Boundaries and Explicit Exclusions

**Document ID:** `BL-SCOPE-001`
**Version:** `1.1.0` (Revised Post-Founder Review)
**Date:** 17 December 2026
**Companion To:** [PRD.md](./PRD.md)

---

## 1. Purpose

This document defines the strict scope boundary for the **24–25 December 2026 Application Prototype (`v0.1`)**, distinguishes features deferred to `P1` / post-submission iterations, and records permanent product, legal, and independence constraints.

---

## 2. Tiered Scope Matrix

| Dimension | `v0.1` Application Prototype (Target: 24–25 Dec 2026) | Deferred (`P1` / Post-Submission Iteration) | Explicitly Excluded |
| :--- | :--- | :--- | :--- |
| **Company Cohort** | **2 non-BFSI companies:** Infosys Ltd & Larsen & Toubro Ltd (`BL-01` digital corpus verified & accepted; no silent substitution) | Expansion to 4–10 companies; Banking & NBFC (Ind AS Schedule III Div III) templates | Unlisted private companies, non-Indian equities, crypto/commodities |
| **Document Types** | 1. Quarterly Financial Results PDFs<br>2. Investor Presentations<br>3. Selected Annual Report sections (*only where essential*) | Opportunistic NSE/BSE XBRL XML parsing (`P1`), Earnings-Call Transcripts, Press Releases, full 400-page Annual Report footnote indexing | Social media (X/Reddit/Telegram), unverified blogs, unauthorized sell-side broker reports |
| **Scanned PDFs** | Automatic pre-flight detection & quarantine (`FLAGGED_SCANNED`); user notified | OCR pipeline for legacy/scanned image filings | Silent best-effort guessing over unreadable scanned tables |
| **Deterministic Metrics** | **5 core metrics only:**<br>1. Revenue<br>2. EBITDA or explicitly defined Operating Profit<br>3. PAT<br>4. Operating Margin<br>5. YoY & QoQ deltas (where comparable) | Balance-sheet leverage ratios, cash-conversion ratios, multi-year CAGRs, segment-level ratio trees, automatic restatement version chains | Stock price predictions, DCF target prices, technical chart indicators (RSI, MACD) |
| **Storage & Search** | Lean SQLite (`WAL` + `STRICT`) minimal schema + `FTS5` lexical search + local SHA-256 PDF store | PostgreSQL migration, vector/embedding reranker (only if justified by measured retrieval gaps) | Paid managed vector databases or paid cloud runtime dependencies |
| **LLM Integration** | Thin `LLMProvider` interface with **one configured provider adapter** + deterministic post-verifier | Additional provider adapters, automated multi-provider failover, batch background queues | Custom pre-training, model fine-tuning, autonomous multi-agent swarms |
| **Licensing** | **All Rights Reserved** (proprietary initial prototype) | Commercial/open-source licensing review prior to any public release | Premature open-source licence adoption |

---

## 3. Legal, Regulatory, and Independence Boundaries

### 3.1 Non-Advisory Research Support & Regulatory Posture
- The Bazaar Lens prototype is designed strictly for **document intelligence and factual equity research support**—organising primary corporate disclosures, performing transparent arithmetic on reported figures, and highlighting consistency or gaps between management commentary and financial statements.
- The system **must not** generate personalised investment advice, portfolio suitability assessments, buy/sell/hold recommendations, target share prices, or automated trade execution signals.
- **Important Legal Qualification:** UI disclaimers and non-advisory prompts alone do not determine legal or regulatory classification. Any future public deployment or commercial offering will undergo separate professional legal and regulatory assessment (including under applicable SEBI regulations).

### 3.2 Engineering Independence & Clean-Room Governance
- **Independent Specification & Implementation:** Bazaar Lens maintains its own independent product architecture, schema design, prompts, and implementation tailored to this specification.
- **Confidential & Proprietary Material Restriction:** No confidential ENAM information or unauthorised third-party proprietary material may be used, referenced, or incorporated.
- **Prior Asset Restriction:** Prior repositories, codebases, or assets (including `FINN` or other earlier projects) must not be inspected, copied, or reused unless and until ownership and licensing rights are formally confirmed.
- **Permissible Foundations:** Publicly available open-source frameworks (such as Next.js, FastAPI, SQLite, PyMuPDF, pdfplumber), public technical documentation, public accounting standards, and official public corporate disclosures remain fully permissible under their respective terms and licences.
