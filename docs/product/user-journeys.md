# Bazaar Lens — User Journey Specification

**Document ID:** `BL-UJ-001`
**Version:** `1.1.0` (Revised Post-Founder Review)
**Date:** 17 December 2026
**Companion To:** [PRD.md](./PRD.md) · [architecture.md](../architecture/architecture.md)

---

## 1. Prototype UX Focus

For the 24–25 December 2026 prototype, user journeys are streamlined around **one cohesive primary research flow** across the two approved showcase companies (**Infosys** and **Larsen & Toubro**), supported by transparent error/quarantine handling when disclosures are scanned, incomparable, or ambiguous.

### Visual Epistemic Coding (Consistent Across All Views)
- **`VERIFIED_FACT`** — Direct extracted value or verbatim quote with `[Doc · Page X]` button.
- **`CALCULATED_METRIC`** — Deterministic `Decimal` output with `[fx]` formula and input-fact lineage popover (including any derived EBITDA or Operating Margin).
- **`MODEL_INTERPRETATION`** — Analytical comparison statement linked to `>= 1` fact/calculation and `>= 1` narrative quote.
- **`UNRESOLVED_UNCERTAINTY`** — Explicit callout card explaining missing disclosures, incomparable periods, or unverified claims.

```mermaid
flowchart LR
    J1["1. Select Company"] --> J2["2. Select Primary Documents"]
    J2 --> J3["3. Review Extracted & Normalised Financials"]
    J3 --> J4["4. Compare Metrics & Narrative vs. Numbers"]
    J4 --> J5["5. Read Evidence-Linked Brief"]
    J5 --> J6["6. Inspect Original PDF Page"]
```

---

## 2. Journey 1: Core End-to-End Prototype Research Flow (Essential Submission Slice)

- **Persona:** Arjun (Active Fundamental Investor) / Meera (Independent Researcher) / GIFT IFIH Evaluator
- **Goal:** Move from selecting a company and its primary PDFs to reading a traceable Narrative-vs-Numbers research brief and verifying claims on the original PDF pages.

### Step-by-Step Flow
1. **Company Selection:**
   - User selects **Infosys Ltd** or **Larsen & Toubro Ltd** from the workspace selector.
   - Workspace header displays NSE/BSE tickers, ISIN, fiscal year convention (`Apr–Mar`), active reporting basis (`Consolidated` by default, with `Standalone` toggle), and standardised display unit (`₹ Crores`).
2. **Select Primary Documents:**
   - User views the ingested primary document list for the company (Quarterly Financial Results PDFs, Investor Presentations, and any essential Annual Report sections), showing publication dates, reporting periods (e.g., `Q1 FY26`, `Q2 FY26`, `Q2 FY25`), and ingestion status (`EXTRACTED` vs. `FLAGGED_SCANNED`).
   - User confirms the target focus period and comparison window (or uploads an additional primary PDF if testing live ingestion).
3. **Extract & Normalise Financial Figures (Review Table):**
   - Workspace displays the **Scoped Financial Summary Table** for the selected reporting basis (`CONSOLIDATED` or `STANDALONE`) covering the core metrics:
     - **Revenue** (showing verbatim source label, e.g., *"Revenue from operations"*)
     - **Operating Profit / EBITDA** (explicitly labelled with its exact source definition—e.g., *"Operating profit (Reported, IFRS/Ind AS statement)"* as `VERIFIED_FACT` for Infosys vs. derived `"EBITDA = PBT before exceptional + Finance Costs + D&A"` as `CALCULATED_METRIC` where applicable)
     - **PAT** (showing exact attribution label)
     - **Operating Margin (%)** (`CALCULATED_METRIC`)
     - **YoY & QoQ Changes** (`%` or `bps`, computed deterministically where matching prior periods exist).
   - Hovering or clicking any figure reveals raw extracted text, raw unit (e.g., `₹ Crores` or `₹ Lakhs`), currency, and validation status.
4. **Compare Management Narrative Against Reported Figures:**
   - User views **Narrative-vs-Numbers Comparison Cards** pairing verbatim management commentary from the Investor Presentation (or essential MD&A section) with the corresponding statutory figures and YoY/QoQ deltas.
   - Each card displays a clear verdict badge: `SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONTRADICTED`, or `INSUFFICIENT_EVIDENCE`.
5. **Generate & Read Evidence-Linked Research Brief:**
   - User clicks **"Generate Research Brief"** (or views the persisted verified run for the selected document set).
   - Brief renders four concise sections:
     1. *Financial Snapshot* (`VERIFIED_FACT` + `CALCULATED_METRIC`)
     2. *Narrative-versus-Numbers Findings* (`MODEL_INTERPRETATION` with paired anchors)
     3. *Definition & Scope Notes* (e.g., Consolidated vs. Standalone divergence in L&T, or Operating Profit vs. EBITDA definition)
     4. *Unresolved Uncertainties & Data Gaps* (`UNRESOLVED_UNCERTAINTY`).
6. **Inspect Original PDF Evidence:**
   - User clicks any `[Doc · p.X]` citation chip on a financial cell, formula input, or narrative claim.
   - A **Split-Screen PDF Evidence Drawer** opens the original PDF directly at `Page X`, displaying the verbatim extracted text/row, bounding-box highlight (where coordinates were captured), raw unit header, document SHA-256 prefix, and source metadata.

### Acceptance Criteria
- User can complete the entire flow from company selection to inspecting the exact source PDF page without leaving the workspace.
- Switching `Consolidated` ↔ `Standalone` updates financial figures strictly from matching-basis records and never blends the two.
- Source operating-profit definitions are visible directly on the table and formula popover.

---

## 3. Journey 2: Formula & Operating-Profit Definition Audit

- **Trigger:** Evaluator wants to verify whether "Operating Margin" or "EBITDA" was taken blindly from a presentation slide or computed deterministically from statutory lines.
- **Interaction Flow:**
  1. User clicks the `[fx]` badge next to **Operating Margin (`21.10%`)** or **QoQ Revenue Growth (`+3.2%`)** or a **Derived EBITDA** row.
  2. Lineage popover displays:
     - Exact deterministic formula expression and rounding rule.
     - Each input `financial_fact` with its verbatim source line-item name, raw value, unit, reporting basis, period, and `[Open PDF Page]` link.
  3. Clicking an input fact opens the PDF Evidence Drawer to the exact statutory results table page.
- **Edge Case (Missing or Negative Base Period):** If `Q1 FY25` is not in the selected corpus when viewing `Q1 FY26`, `YoY %` displays `N/A (Missing Comparable Period)` rather than `0%` or an interpolated guess.

---

## 4. Journey 3: Handling Ambiguity, Scanned Filings & Human Verification

- **Trigger:** Real-world filing imperfection—a scanned PDF, a low-confidence table row parse, or a management claim referencing a non-statutory metric (e.g., order book / TCV / constant-currency growth).
- **Interaction Flow:**
  1. **Scanned PDF Quarantine:** If an uploaded or candidate PDF has near-zero extractable digital text on financial pages, the document row is marked `FLAGGED_SCANNED (Quarantined in v0.1 — Digital PDF Required)` and excluded from automated table extraction so corrupted numbers never enter `financial_facts`.
  2. **Low-Confidence Extraction Flag:** If a table row fails basic numeric/subtotal validation, its `validation_status` is set to `NEEDS_HUMAN_REVIEW`. In the UI, it carries a visible review indicator allowing the human researcher to inspect the PDF page side-by-side and confirm or reject the value before relying on it.
  3. **Unsupported / Non-Statutory Narrative Claim:** When an Investor Presentation highlights an operational KPI not reported in statutory quarterly financial tables, the comparison card outputs `INSUFFICIENT_EVIDENCE` / `UNRESOLVED_UNCERTAINTY`, explicitly citing the presentation slide while stating which statutory disclosure is absent.
