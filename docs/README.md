# Bazaar Lens — Product & Technical Specification Index

**Program:** GIFT IFIH Young Builders' Program 2.0
**Version:** `1.2.0` (Status Reconciled Post-`BL-03` — 17 December 2026)
**Immediate Target:** Demonstrable Application Prototype (~24–25 December 2026)
**Licensing:** Proprietary Prototype — All Rights Reserved

---

## 1. Current Milestone Status

| Milestone | Scope | Status | Verified Summary |
| :--- | :--- | :---: | :--- |
| **`BL-01`** | Provisional two-company digital corpus verification & SHA-256 manifest | **Completed & Accepted** | Verified `13` official primary PDFs (`5` Infosys, `8` L&T) in [data/corpus-verification-report.md](./data/corpus-verification-report.md) and `data/samples/manifest.json`. |
| **`BL-02` / `BL-02.1`** | Minimal monorepo scaffold, 9+1 SQLite (`WAL` + `STRICT` + `FTS5`) schema, `BILLIONS` unit & composite provenance FKs | **Completed & Accepted** | Implemented 9 physical `STRICT` relational tables + 1 `FTS5` virtual table, `section_role` column, transactional migration, and `20/20` unit tests. |
| **`BL-03`** | Infosys PDF ingestion, hybrid triage, financial-table & bundled commentary extraction | **Completed & Accepted** | Processed `5` Infosys PDFs (`1,176` pages): `4` extracted, `1` scanned auditor/UDIN PDF quarantined, `571` spans, `128` facts (`128/128` dual-extractor agreement; `26` Q2 FY27 facts manually verified against PDF pages; `102` remaining facts pending `BL-08`), `29/29` tests passing, `0` calculated metrics, `0` L&T extraction. |
| **`BL-04`** | Unit/period/basis normaliser & 5-metric `Decimal` financial engine | **Next Pending Milestone** | Subject to separate planning and explicit Founder implementation authorisation. |
| **`BL-05` – `BL-08`** | Scoped retriever, single-provider LLM synthesiser & verifier, Next.js workspace, L&T onboarding, gold evaluation | **Pending** | Dependent on `BL-04` and Founder LLM provider selection (`BL-05`). |
| **`BL-D01` – `BL-D05`** | Live UI upload, XBRL (`P1`), multi-provider failover, expanded ratios/transcripts, OCR & BFSI | **Deferred** | Post-25 December / post-`v0.1` iterations. |

---

## 2. Specification & Verification Package

| # | Deliverable | Relative Path | Scope Summary |
| :-: | :--- | :--- | :--- |
| **1** | **Product Requirements Document (PRD)** | [product/PRD.md](./product/PRD.md) | 2 non-BFSI companies (Infosys, L&T), 3 primary document types, 5 core metrics (preserving source operating-profit definitions), 4-tier epistemic taxonomy. |
| **2** | **Scope Boundaries & Exclusions** | [product/scope-and-exclusions.md](./product/scope-and-exclusions.md) | Prototype vs. deferred `P1` features, non-advisory regulatory qualification, and clean-room/ENAM/prior-asset independence governance. |
| **3** | **User Journey Specification** | [product/user-journeys.md](./product/user-journeys.md) | Streamlined 8-step core research flow, formula/definition lineage inspection, scanned-PDF quarantine, and uncertainty handling. |
| **4** | **Technical Architecture** | [architecture/architecture.md](./architecture/architecture.md) | Sequential Python workflow, `PyMuPDF` + `pdfplumber` primary extraction, `Decimal` engine, single-provider `LLMProvider` interface + post-verifier, `PDF.js` evidence drawer. |
| **5** | **Data & Evidence Model** | [data/evidence-model.md](./data/evidence-model.md) | Lean 9 physical relational `STRICT` tables + 1 `FTS5` virtual table SQLite (`WAL`) schema enforcing composite provenance FKs, `section_role`, and explicit source metric definitions. |
| **6** | **BL-01 Corpus Verification Report** | [data/corpus-verification-report.md](./data/corpus-verification-report.md) | Verified official primary PDF inventory, page maps, structural caveats, and SHA-256 checksum summary across Infosys and L&T. |
| **7** | **Evaluation Plan & BL-03 Sample** | [evaluation/evaluation-plan.md](./evaluation/evaluation-plan.md) · [evaluation/bl03-infosys-extraction-sample.md](./evaluation/bl03-infosys-extraction-sample.md) | Two-company gold dataset plan (`BL-Gold-v0.1`), 7 testable dimensions, and manually verified 26-fact Infosys Q2 FY27 sample with known limitations. |
| **8** | **Implementation Backlog** | [product/implementation-backlog.md](./product/implementation-backlog.md) | Solo-builder vertical-slice schedule (`BL-01`–`BL-03` completed; `BL-04`–`BL-08` pending) + deferred items (`BL-D01`–`BL-D05`). |
| **9** | **Risk Register** | [product/risk-register.md](./product/risk-register.md) | Schedule compression risks, corpus & extraction risks, operating-profit definition risks, single-LLM outage resilience, and legal/IP hygiene. |
| **10** | **Architecture Decision Records** | [decisions/ADR/README.md](./decisions/ADR/README.md) | `ADR-001` through `ADR-007` marked **Accepted**; `ADR-008` (XBRL `P1`, multi-provider failover, OCR, BFSI) marked **Deferred**. |

---

## 3. Active Implementation Gate

`BL-01`, `BL-02 / BL-02.1`, and `BL-03` are complete and accepted. **`BL-04` is the next pending milestone** and requires separate planning and explicit Founder implementation authorisation (plus Founder selection of the single initial LLM provider prior to `BL-05` in [product/PRD.md §6](./product/PRD.md#6-remaining-decisions-requiring-founder-approval)). No commits, pushes, deployments, or `BL-04+` work may proceed without explicit approval.
