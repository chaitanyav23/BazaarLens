# Bazaar Lens — Evaluation Strategy and Acceptance Plan

**Document ID:** `BL-EVAL-001`
**Version:** `1.3.0` (Status Reconciled Pre-Submission — 26 December 2026)
**Date:** 26 December 2026
**Status:** Active Evaluation Plan (`BL-03` Sample + `BL-04` Idempotency + `T2`/`T3` Automated Suites Verified on Infosys; Full Two-Company `BL-Gold-v0.1` Pending `BL-08`)
**Companion Documents:** [PRD.md](../product/PRD.md) · [architecture.md](../architecture/architecture.md) · [evidence-model.md](../data/evidence-model.md)

---

## 1. Evaluation Principles

1. **Testable Acceptance Criteria over Universal Claims:** This plan replaces unsubstantiated universal ("100% guaranteed") statements with concrete, reproducible test assertions evaluated on a defined dataset.
2. **Strict Separation of Desired Targets vs. Measured Results:** All metrics explicitly separate **Desired `v0.1` Acceptance Target** from **Current Measured Result**. Preliminary `BL-03` extraction measurements are limited strictly to the manually verified `26`-fact Infosys Q2 FY27 sample ([bl03-infosys-extraction-sample.md](./bl03-infosys-extraction-sample.md)); dual-extractor agreement on the remaining `102` Infosys facts is **not** counted as manual ground-truth verification, and full two-company `BL-Gold-v0.1` metrics remain pending `BL-08`.
3. **Sized for a Solo Builder:** The gold dataset is scoped specifically to the two approved showcase companies (**Infosys Ltd** and **Larsen & Toubro Ltd**) so every ground-truth figure and page number can be manually verified against primary PDFs within the December build window.

---

## 2. Two-Company Gold Dataset (`BL-Gold-v0.1`)

`BL-01` verified primary digital PDF corpora for **Infosys Ltd** and **Larsen & Toubro Ltd**, and `BL-03` completed Infosys extraction (`128` facts persisted; `26` Q2 FY27 facts manually verified in [bl03-infosys-extraction-sample.md](./bl03-infosys-extraction-sample.md); `102` remaining facts pending formal `BL-08` evaluation; L&T extraction pending `BL-07`). Under `BL-08`, the builder will complete and double-check the compact two-company ground-truth file (`data/samples/gold_v01.json`) directly from the source PDFs:

| Gold Slice | Scope (`2` Showcase Companies) | Planned Sample Size | Purpose |
| :--- | :--- | :--- | :--- |
| **Slice A — Financial Cells** | 3–4 comparable quarters per company across `CONSOLIDATED` and `STANDALONE` tables (`Revenue`, reported `Operating Profit`/`EBITDA` or statutory component lines, `PAT`) | **48–64 verified cells** (`~24–32` per company) | Evaluates extraction accuracy, unit/period/currency parsing, and Consolidated vs. Standalone separation. |
| **Slice B — Deterministic Calculations** | Hand-calculated `Operating Margin (%)`, derived `Operating Profit/EBITDA` (where applicable), `YoY`, and `QoQ` deltas (including missing-period edge cases) | **24–32 verified metric outputs** | Evaluates `Decimal` formula accuracy and run-to-run calculation reproducibility. |
| **Slice C — Narrative-vs-Numbers Pairs** | Verbatim commentary spans from Investor Presentations / essential MD&A paired against statutory periods | **10–12 verified claim pairs** (`5–6` per company) | Evaluates narrative comparison verdicts (`SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONTRADICTED`, `INSUFFICIENT_EVIDENCE`) and citation fidelity. |
| **Slice D — Negative & Abstention Fixtures** | Corrupted anchor IDs, mutated inline numbers, non-statutory presentation KPIs lacking Reg 33 tables, scanned-page fixture, and advisory prompt traps | **10–12 negative test fixtures** | Evaluates unsupported-claim abstention, post-verifier downgrade logic, and scanned-PDF quarantine. |

---

## 3. Evaluation Dimensions, Test Procedures & Acceptance Criteria

| # | Dimension | Test Metric Definition | Desired `v0.1` Target ( Benchmark Gate ) | Current Measured Result |
| :-: | :--- | :--- | :--- | :---: |
| **1** | **Financial Extraction Accuracy** | Proportion of Slice A cells (`AUTO_VALIDATED`) whose extracted numeric value and sign match the manually verified PDF value, plus verification that unparsed/malformed rows are flagged `NEEDS_HUMAN_REVIEW` rather than silently accepted. | **`>= 95%`** exact match on `AUTO_VALIDATED` gold cells; **`0`** silent corruptions passing validation checks | **Preliminary (`BL-03` Infosys Q2 FY27 sample only):** `26/26` manually verified (`128/128` dual-extractor agreement; `102` remaining Infosys facts & all L&T cells pending `BL-08`) |
| **2** | **Unit & Reporting-Period Correctness** | Proportion of Slice A records matching gold `(raw_unit, currency, reporting_period, financial_year, display_value_crores)` after normalisation. | **`>= 98%`** on Slice A gold records | **Preliminary (`BL-03` Infosys Q2 FY27 sample only):** `26/26` verified (`H1` columns excluded by `v0.1` `Q`/`FY` scope; remaining `102` Infosys facts & L&T `₹ bn` pending `BL-04`/`BL-07`/`BL-08`) |
| **3** | **Consolidated vs. Standalone Separation** | Automated query and comparison test verifying zero `STANDALONE` facts appear in `CONSOLIDATED` series (and vice versa) across Slice A & Slice B. | **`0` cross-basis contamination cases** across all gold queries and calculations | **Partial (Infosys + automated tests):** `0` cross-basis leaks in `BL-03` Q2 FY27 sample, composite FK SQL tests, `BL-04` engine, and `BL-05.2`/`BL-05.3` retrieval tests; L&T & full `BL-Gold-v0.1` pending `BL-07`/`BL-08` |
| **4** | **Citation & Source-Page Correctness** | (a) Proportion of `claim_evidence_links` resolving to existing SQLite rows for the active company; (b) proportion of cited `evidence_spans` whose recorded `page_number` and `verbatim_quote` match the actual source PDF page on Slice C runs. | **`0` dangling database IDs** in verified briefs; **`>= 95%`** exact PDF `page_number` match on Slice C | **Partial (`T2`/`T3` automated + Schema v5):** `0` dangling IDs enforced by composite FKs and verified in `test_t2_research_verifier.py` & `test_t3_api.py`; formal Slice C manual page-audit scoring pending `BL-08` |
| **5** | **Calculation Reproducibility** | Executing the `Decimal` metric engine 5 consecutive times on Slice A inputs and comparing output strings (`output_value`, `computation_status`, `calculated_metric_inputs`) against Slice B hand calculations. | **5/5 identical runs** (`0` run-to-run variance) and exact match with Slice B expected values within defined rounding (`2 d.p.` / whole `bps`) | **Measured on Infosys (`BL-04`):** `152` calculated metrics (`104` computed, `48` missing-period abstentions), `428` input links, **5/5 identical consecutive runs** (`0` drift); L&T Slice B pending `BL-07`/`BL-08` |
| **6** | **Narrative Comparison Quality** | Agreement between system verdicts and human-labelled gold verdicts on Slice C (`10–12` pairs), plus absence of critical polarity inversions (marking a clearly `CONTRADICTED` claim as `SUPPORTED`). | **`>= 80%`** verdict agreement (`>= 9/11` or `10/12` pairs) and **`0` `CONTRADICTED → SUPPORTED` inversions** on Slice C | **Not Yet Measured (Formal Slice C pending `BL-08`):** Live Infosys synthesis runs pass deterministic checks (`V-01`–`V-07`), while `semantic_review_status` remains explicitly `NOT_REVIEWED` pending independent human review |
| **7** | **Unsupported-Claim Abstention** | Proportion of Slice D negative fixtures (missing statutory disclosure, mutated inline number, invalid citation ID, or investment-advice prompt) that are either downgraded to `UNRESOLVED_UNCERTAINTY` / `INSUFFICIENT_EVIDENCE` or blocked by the post-verifier. | **All structural negative fixtures (`invalid ID`, `number mismatch`, `advisory keyword`) caught**; **`>= 85%`** abstention on missing-evidence narrative fixtures | **Partial (`BL-03`/`BL-04`/`T2`/`T3` automated):** Scanned auditor/UDIN PDF quarantined (`24/25` pages), `48` missing-period abstentions persisted, and verifier `V-01`–`V-07` negative tests passing; formal two-company Slice D scoring pending `BL-08` |

---

## 4. Detailed Verification Methods

### 4.1 Financial Extraction, Units, Periods & Basis (`Dimensions 1–3`)
- **Automated Test (`tests/evaluation/test_extraction_and_normalisation.py`):**
  - Runs `PyMuPDF` + `pdfplumber` extraction and normalisation on the local primary PDFs for Infosys and L&T.
  - Compares `(metric_code, source_metric_label, reporting_basis, reporting_period, raw_unit, currency, display_value_crores)` against `gold_v01.json` Slice A.
  - Explicitly verifies that Infosys's directly reported *Operating profit* is stored as `VERIFIED_FACT` with its verbatim source label, while any derived operating-profit/EBITDA measure for L&T is stored as `CALCULATED_METRIC` rather than mislabelled as a reported statutory line.
  - Asserts that attempting to compute a YoY or QoQ delta across mismatched `reporting_basis` (`CONSOLIDATED` vs `STANDALONE`) raises a domain error.

### 4.2 Calculation Reproducibility (`Dimension 5`)
- **Automated Test (`tests/evaluation/test_calculation_reproducibility.py`):**
  - Loads Slice A facts into an in-memory SQLite instance and executes the `Decimal` comparison engine multiple times.
  - Verifies identical `output_value` strings, identical `calculated_metric_inputs` lineage rows, and clean `NOT_COMPARABLE_MISSING_PERIOD` status when a prior quarter is omitted.

### 4.3 Citation, Page Correctness, Narrative Quality & Abstention (`Dimensions 4, 6, 7`)
- **Verifier Unit Test (`tests/evaluation/test_post_verifier.py` — LLM-Independent):**
  - Feeds Slice D synthetic payloads into the Stage 7 deterministic post-verifier to prove deterministic catching of invalid `span_id`/`fact_id` references, inline numeric drift beyond rounding tolerance, and prohibited recommendation terms.
- **End-to-End Brief Evaluation (`scripts/run_gold_eval.py` — Uses Configured LLM Provider):**
  - Executes narrative comparison and brief generation over Infosys and L&T Slice C inputs.
  - Logs a human-auditable Markdown/JSON scorecard (`data/processed/eval_report_v01.md`) recording actual **Measured Results** beside each **Desired `v0.1` Target** prior to application submission.
