# Bazaar Lens — BL-01 Corpus Verification Report

**Document ID:** `BL-CORPUS-001`
**Task:** `BL-01` — Provisional Two-Company Digital Corpus Verification and Manifest (Limited Authorisation)
**Date:** 17 December 2026
**Status:** Completed & Accepted (`BL-01` accepted; subsequently followed by completed & accepted `BL-02`, `BL-02.1`, and `BL-03` — see [Implementation Backlog](../product/implementation-backlog.md))
**Manifest File:** [`../../data/samples/manifest.json`](../../data/samples/manifest.json)
**Local Retention Directory (Gitignored):** `data/processed/corpus/` (excluded via [`.gitignore`](../../.gitignore))

---

## 1. Executive Summary & Company Suitability Verdict

We performed read-only discovery, official primary PDF retrieval, SHA-256 hashing, and programmatic page/table inspection (`PyMuPDF` + `pdfplumber`) across **Infosys Limited** and **Larsen & Toubro Limited**, retaining **13 official primary disclosure PDFs** locally (`5` Infosys filings from NSE's official corporate archive; `8` L&T filings from L&T's official Investor Relations portal) without bypassing any access control or WAF.

| Cohort Role | Company | Verdict | Summary Rationale |
| :--- | :--- | :---: | :--- |
| **1. Primary Vertical Slice** | **Infosys Limited** (`NSE: INFY` / `BSE: 500209`) | **SUITABLE** | Official NSE Board Meeting Outcome packages (`Q2 FY27`, `Q1 FY27`, `Q4 FY26`) and the `FY26 Integrated Annual Report` are directly accessible (`HTTP 200`) and contain **100% native, zero-image digital vector pages** for full Ind AS Standalone P&L, Ind AS Consolidated P&L, IFRS–INR Consolidated P&L, Fact Sheets, and 8-page IFRS–INR Earnings Press Releases (containing verbatim CEO/CFO commentary and explicit numeric revenue/margin guidance). *Caveats:* (a) Early wet-signed Reg 33 summary sheets in the same PDFs carry noisy OCR layers and must be skipped in favour of the native Ind AS / IFRS–INR statement pages; (b) standalone graphical slide decks on `www.infosys.com` are gated by Akamai `HTTP 403` against CLI scripts (optional manual browser save if desired). |
| **2. Second-Company Validation** | **Larsen & Toubro Limited** (`NSE: LT` / `BSE: 500510`) | **SUITABLE (With Documented Adaptations)** | Official L&T Investor Relations portal serves clean, 100% native digital vector PDFs (`HTTP 200`, zero scanned financial pages) across **all three required document types**: Quarterly Financial Results (`Q2 FY27`, `Q1 FY27`, `Q4 FY26`), Analyst/Investor Presentations (`31–45` slides per quarter), and the `FY26 Integrated Annual Report`. *Explicitly Reported Extraction Adaptations:* (1) `pdfplumber` default lattice mode merges borderless sub-rows and must use Y-coordinate text-row splitting; (2) presentations report in **`₹ Billion` (`₹ bn`)** while statutory results report in **`₹ Crore`**; (3) L&T consolidates L&T Finance and explicitly prints its SEBI Reg 52(4) `Operating margin (%)` formula on `p. 3` (Consolidated) and `p. 8` (Standalone). **No company substitution is needed.** |

---

## 2. Candidate Documents: Verified Accessible vs. Merely Identified

In strict compliance with BL-01 audit rules, Section 2.1 lists documents **downloaded and programmatically verified locally**, while Section 2.2 lists documents **identified through official search/portal listings but not downloaded** due to CDN/session restrictions on automated CLI clients.

### 2.1 Category A — Verified Accessible & Programmatically Inspected Official Primary Documents (`13 PDFs`)

All 13 documents below are **official primary disclosures** (issued directly on `nsearchives.nseindia.com/corporate/` or `investors.larsentoubro.com/upload/`). Zero secondary aggregator copies were used.

#### A1. Infosys Limited (`5` Locally Verified Official Primary PDFs)

| Doc ID | Title & Type | Source Org & Official URL | Pub. Date | Reporting Period & Basis | Size & Pages | HTTP & Digital Suitability |
| :--- | :--- | :--- | :---: | :--- | :---: | :--- |
| **`INFY-Q2-FY27-OUTCOME`** | Outcome of Board Meeting: Q2 & H1 FY27 Financial Results, Fact Sheet & Press Release (*Quarterly Results + Release Bundle*) | **NSE Official Archive**<br>`https://nsearchives.nseindia.com/corporate/Infosys_23102026160704_BM_Outcome_Oct232026_1.pdf` | `2026-10-23` | `Q2 FY27` & `H1 FY27` (ended `2026-09-30`; comparative `Q2 FY26`) · **Consolidated & Standalone** (Ind AS & IFRS) | `26,721,438 B` (`25.48 MB`) · `195 p` | `HTTP 200` · **Suitable (Hybrid PDF):** Route to native digital pages (`p. 3–6, 25–32, 85, 127, 162`); skip scanned/OCR sheets (`p. 7–24`). |
| **`INFY-Q1-FY27-OUTCOME`** | Outcome of Board Meeting: Q1 FY27 Financial Results, Fact Sheet & Press Release (*Quarterly Results + Release Bundle*) | **NSE Official Archive**<br>`https://nsearchives.nseindia.com/corporate/Infosys_23072026161911_Outcome23072026V1_1.pdf` | `2026-07-23` | `Q1 FY27` (ended `2026-06-30`; comparative `Q1 FY26`) · **Consolidated & Standalone** | `23,652,813 B` (`22.56 MB`) · `193 p` | `HTTP 200` · **Suitable (Hybrid PDF):** Native digital statements (`p. 128, 161`) & Press Release (`p. 28–35`); provides `Q1 FY27` base for `Q2 FY27` QoQ. |
| **`INFY-Q4-FY26-OUTCOME`** | Outcome of Board Meeting: Q4 & FY26 Audited Results, Fact Sheet & Press Release (*Quarterly Results + Release Bundle*) | **NSE Official Archive**<br>`https://nsearchives.nseindia.com/corporate/Infosys_23042026170027_outcome.pdf` | `2026-04-23` | `Q4 FY26` & `FY26` (ended `2026-03-31`; comparative `Q4 FY25`, `FY25`) · **Consolidated & Standalone** | `43,095,291 B` (`41.10 MB`) · `379 p` | `HTTP 200` · **Suitable (Hybrid PDF):** Native digital Ind AS P&L (`p. 236, 341`) & Press Release (`p. 37–44`) with initial FY27 guidance baseline. |
| **`INFY-FY26-AR`** | Infosys Integrated Annual Report 2025–26 — Revised SE Filing (*Annual Report*) | **NSE Official Archive**<br>`https://nsearchives.nseindia.com/corporate/INFY_30052026200807_SE_Integrated_Annual_Report_2025-26.pdf` | `2026-05-30` | `FY26` (ended `2026-03-31`; comparative `FY25`) · **Consolidated & Standalone** | `8,985,411 B` (`8.57 MB`) · `384 p` | `HTTP 200` · **Suitable (Pure Native Digital):** Full PDF bookmark ToC, native MD&A (`p. 76–90`) and Ind AS statements (`p. 195–384`). |
| **`INFY-Q1-FY27-AUDIT-UDIN`** | Auditors' Report with UDIN — Q1 FY27 (*Results Supplement*) | **NSE Official Archive**<br>`https://nsearchives.nseindia.com/corporate/Infosys_23072026210352_SE_filing_Auditors_report_with_UDIN-July_2026.pdf` | `2026-07-23` | `Q1 FY27` · **Consolidated & Standalone** | `16,741,052 B` (`15.97 MB`) · `25 p` | `HTTP 200` · **Not Suitable for Extraction (Scanned+OCR Duplicate):** Wet-signed scan of Reg 33 tables; retain strictly as a **negative/quarantine test fixture**. |

#### A2. Larsen & Toubro Limited (`8` Locally Verified Official Primary PDFs)

| Doc ID | Title & Type | Source Org & Official URL | Pub. Date | Reporting Period & Basis | Size & Pages | HTTP & Digital Suitability |
| :--- | :--- | :--- | :---: | :--- | :---: | :--- |
| **`LT-Q2-FY27-RESULTS`** | Statement of Unaudited Consolidated & Standalone Financial Results — Q2 & H1 FY27 (*Quarterly Financial Results*) | **L&T Official IR**<br>`https://investors.larsentoubro.com/upload/Quarterly/FY2027QuarterlyLnTResultsSeptember2026.pdf` | `2026-10-27` | `Q2 FY27` (ended `2026-09-30`; includes `Q1 FY27`, `Q2 FY26`, `H1 FY27`, `H1 FY26`, `FY26`) · **Consolidated & Standalone** (`₹ Crore`) | `931,715 B` (`0.89 MB`) · `10 p` | `HTTP 200` · **Suitable (100% Native Digital):** Requires Y-coordinate text-row table parsing (see §4.2). |
| **`LT-Q1-FY27-RESULTS`** | Statement of Unaudited Consolidated & Standalone Financial Results — Q1 FY27 (*Quarterly Financial Results*) | **L&T Official IR**<br>`https://investors.larsentoubro.com/upload/Quarterly/FY2027QuarterlyLTJune2026-website.pdf` | `2026-07-28` | `Q1 FY27` (ended `2026-06-30`; includes `Q4 FY26`, `Q1 FY26`, `FY26`) · **Consolidated & Standalone** (`₹ Crore`) | `499,433 B` (`0.48 MB`) · `7 p` | `HTTP 200` · **Suitable (100% Native Digital):** Requires Y-coordinate text-row table parsing. |
| **`LT-Q4-FY26-RESULTS`** | Statement of Audited Consolidated & Standalone Financial Results — Q4 & FY26 (*Quarterly Financial Results*) | **L&T Official IR**<br>`https://investors.larsentoubro.com/upload/Quarterly/FY2026QuarterlyLTResultMarch2026.pdf` | `2026-05-05` | `Q4 FY26` & `FY26` (ended `2026-03-31`; includes `Q3 FY26`, `Q4 FY25`, `FY25`) · **Consolidated & Standalone** (`₹ Crore`) | `1,007,414 B` (`0.96 MB`) · `10 p` | `HTTP 200` · **Suitable (100% Native Digital):** Requires Y-coordinate text-row table parsing. |
| **`LT-Q2-FY27-ANALYST-PRES`** | Earnings Call (Analyst) Presentation — Q2 / H1 FY27 (*Investor Presentation*) | **L&T Official IR**<br>`https://investors.larsentoubro.com/upload/AnalystPres/FY2027AnalystPresL&T Q2 FY27 Analyst Presentation.pdf` | `2026-10-27` | `Q2 FY27` & `H1 FY27` · **Consolidated Group** (`₹ Billion`) | `4,487,075 B` (`4.28 MB`) · `35 p` | `HTTP 200` · **Suitable (100% Native Digital):** Clean slide text, Revenue-to-EBITDA & EBITDA-to-PAT bridges (`p. 8–9`). |
| **`LT-Q2-FY27-INV-PRES`** | Investor Presentation — Q2 / H1 FY27 (*Investor Presentation*) | **L&T Official IR**<br>`https://investors.larsentoubro.com/upload/InvPres/FY2027InvPresQ2 FY27 Investor Presentation.pdf` | `2026-10-27` | `Q2 FY27` & `H1 FY27` · **Consolidated Group** (`₹ Billion`) | `7,446,521 B` (`7.10 MB`) · `45 p` | `HTTP 200` · **Suitable (Native Digital):** Adds corporate overview (`p. 2–13`) onto the Q2 Analyst deck (`p. 14–45`). |
| **`LT-Q1-FY27-ANALYST-PRES`** | Earnings Call (Analyst) Presentation — Q1 FY27 (*Investor Presentation*) | **L&T Official IR**<br>`https://investors.larsentoubro.com/upload/AnalystPres/FY2027AnalystPresL&T Q1FY27 Analyst Presentation.pdf` | `2026-07-28` | `Q1 FY27` · **Consolidated Group** (`₹ Billion`) | `3,748,312 B` (`3.57 MB`) · `31 p` | `HTTP 200` · **Suitable (100% Native Digital):** Clean slide commentary & Group P&L bridge (`p. 10–11`). |
| **`LT-Q4-FY26-ANALYST-PRES`** | Earnings Call (Analyst) Presentation — Q4 / FY 2025–26 (*Investor Presentation*) | **L&T Official IR**<br>`https://investors.larsentoubro.com/upload/AnalystPres/FY2026AnalystPresL&T Q4FY26 Analyst Presentation.pdf` | `2026-05-05` | `Q4 FY26` & `FY26` · **Consolidated Group** (`₹ Billion`) | `9,088,640 B` (`8.67 MB`) · `45 p` | `HTTP 200` · **Suitable (Native Digital):** Contains FY27 order-inflow, revenue, and margin outlook baseline. |
| **`LT-FY26-AR`** | Integrated Annual Report 2025–26 (*Annual Report*) | **L&T Official IR**<br>`https://investors.larsentoubro.com/upload/AnnualRep/FY2026AnnualRepLNTIARFY2026.pdf` | `2026-05-05` *(Board sign-off; `2026-06-05` AGM)* | `FY26` (ended `2026-03-31`; comparative `FY25`) · **Consolidated & Standalone** (`₹ Crore`) | `42,055,756 B` (`40.11 MB`) · `754 p` | `HTTP 200` · **Suitable (Native Digital):** Embedded PDF bookmark ToC (`MD&A p. 26–171`, `Standalone p. 482`, `Consolidated p. 603`). |

---

### 2.2 Category B — Identified via Official Listings / Search Only (Not Downloaded Programmatically)

The following official resources were confirmed in official search indexes but returned `HTTP 403 Forbidden` (Akamai Edge WAF `Akamai-GRN`) or require interactive browser sessions when requested by non-browser CLI tools. Per compliance rules, no WAF bypass was attempted:

1. **Infosys IR Direct Standalone PDFs & Presentation Portal:**
   - `https://www.infosys.com/investors/reports-filings/quarterly-results/2026-2027/q2/documents/q2-and-h1-fy27-financial-results-auditorsreports.pdf` (*Identified; `HTTP 403` to CLI — identical statutory content already verified via NSE archive `INFY-Q2-FY27-OUTCOME`*).
   - `https://www.infosys.com/investors/reports-filings/quarterly-results/2025-2026/q2/documents/q2-and-h1-fy26-financial-results-auditorsreports.pdf` (*Identified; `HTTP 403` to CLI — `Q2 FY26` comparative figures are already present inside `INFY-Q2-FY27-OUTCOME`*).
   - `https://www.infosys.com/investors/reports-filings/annual-report/annual/documents/infosys-ar-26.pdf` (*Identified; `HTTP 403` to CLI — identical FY26 Integrated Annual Report verified via NSE archive `INFY-FY26-AR`*).
   - `https://www.infosys.com/investors/reports-filings/presentations.html` (*Identified portal for standalone graphical slide presentations; `HTTP 403` to CLI*).
2. **Interactive Exchange Search Portals (Session-Gated Web UIs):**
   - `https://www.nseindia.com/companies-listing/corporate-filings-announcements` and `https://www.bseindia.com/stock-share-price/infosys-ltd/infy/500209/corp-announcements/` (*Interactive portals; direct `nsearchives.nseindia.com/corporate/*.pdf` static archive URLs returned `HTTP 200`*).
3. **Identified Out-of-Scope `v0.1` Filings (Not Downloaded):**
   - Earnings-call transcripts on `nsearchives.nseindia.com` (`Infosys_28102026173824_SE_filing_Earnings_call_transcript.pdf`, `Infosys_28072026202438_SE_filing_Earnings_call_transcript.pdf`) and `investors.larsentoubro.com` (`FY2027AnalysttransL&T Q2FY27 Earnings Call Transcript.pdf`) exist as accessible official PDFs, confirming smooth future extensibility when transcripts are un-deferred post-`v0.1`.

---

## 3. Exact Financial Statement & Narrative Page Map (1-Indexed PDF Pages)

### 3.1 Infosys Limited — Verified Page Locations
| Document ID | Native Fact Sheet | Scanned+OCR Reg 33 Summary (**Skip**) | Native IFRS–INR Press Release & Narrative | Native IFRS–INR Consolidated P&L | Native Ind AS Standalone P&L | Native Ind AS Consolidated P&L |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`INFY-Q2-FY27-OUTCOME`** (`195p`) | `p. 3–6` | `p. 7–24` *(skip)* | `p. 25–32` *(P&L table `p. 31`)* | `p. 85` *(section `p. 83–121`)* | `p. 127` *(BS `p. 126`)* | `p. 162` *(BS `p. 161`, Seg `p. 195`)* |
| **`INFY-Q1-FY27-OUTCOME`** (`193p`) | `p. 8–10` | `p. 11–27` *(skip)* | `p. 28–35` *(P&L table `p. 34`)* | `p. 88` *(approx section)* | `p. 128` | `p. 161` |
| **`INFY-Q4-FY26-OUTCOME`** (`379p`) | `p. 6–11` | `p. 12–36` *(skip)* | `p. 37–44` *(P&L table `p. 43`)* | *Full-year IFRS section* | `p. 236` | `p. 341` |
| **`INFY-FY26-AR`** (`384p`) | — | — | **MD&A:** `p. 76–90` | — | `p. 210` *(section `p. 195–275`)* | `p. 288` *(section `p. 276–384`)* |

### 3.2 Larsen & Toubro Limited — Verified Page Locations
| Document ID | Consolidated P&L | Consolidated Reg 52(4) Ratios & Operating Margin Formula | Consolidated Segments | Standalone P&L | Standalone Reg 52(4) Ratios & Operating Margin | Narrative / Group P&L Bridge Slides |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`LT-Q2-FY27-RESULTS`** (`10p`) | `p. 1` *(BS `p. 2`, CF `p. 4`)* | `p. 3` *(Row 10 + Formula note)* | `p. 5` | `p. 6` *(BS `p. 7`, CF `p. 9`)* | `p. 8` *(Row 10)* | — |
| **`LT-Q1-FY27-RESULTS`** (`7p`) | `p. 1` | `p. 2` *(Row 10 + Notes `p. 3`)* | `p. 4` | `p. 5` | `p. 6` *(Row 10)* | — |
| **`LT-Q4-FY26-RESULTS`** (`10p`) | `p. 1` *(BS `p. 2`, CF `p. 4`)* | `p. 3` *(Row 10 + Formula note)* | `p. 5` | `p. 6` *(BS `p. 7`, CF `p. 9`)* | `p. 8` *(Row 10)* | — |
| **`LT-Q2-FY27-ANALYST-PRES`** (`35p`) | — | — | — | — | — | Highlights `p. 4–7`; **Revenue→EBITDA→PAT Bridge `p. 8–9`**; Segments/Outlook `p. 14–35` |
| **`LT-Q1-FY27-ANALYST-PRES`** (`31p`) | — | — | — | — | — | Highlights `p. 6–9`; **Revenue→EBITDA→PAT Bridge `p. 10–11`**; Segments `p. 16–24` |
| **`LT-Q4-FY26-ANALYST-PRES`** (`45p`) | — | — | — | — | — | Highlights `p. 5–7`; **Revenue→EBITDA→PAT Bridge `p. 8–9`**; FY27 Outlook `p. 24–35` |
| **`LT-FY26-AR`** (`754p`) | `p. 618` *(section `p. 603–739`)* | — | — | `p. 498` *(section `p. 482–602`)* | — | **MD&A:** `p. 26–171` |

---

## 4. Technical Suitability, Accounting Nuances & Extraction Difficulties Found

Programmatic testing with `PyMuPDF` and `pdfplumber` uncovered **six concrete structural findings** that would have caused bugs had `BL-01` been skipped:

### 4.1 Infosys Findings (Primary Vertical Slice)
1. **Hybrid Scanned+OCR vs. Pure Vector Pages Inside the Same NSE PDF:**
   - Pages `7–24` of `INFY-Q2-FY27-OUTCOME` are wet-signed scanned images with an embedded OCR text layer containing corrupted tokens (`"(in if crore)"` instead of `"(in ₹ crore)"`, `"lnfos)6®"`, `"<1J"`).
   - Pages `83–195` (full IFRS–INR and Ind AS Standalone & Consolidated Financial Statements) and Pages `25–32` (IFRS–INR Press Release) have **`imgs = 0` and pure vector typography**.
   - *Design Implication for `BL-03`:* Page router must skip single-full-page-image / OCR-font pages (`imgs == 1` with OCR glyph fonts) when native zero-image statement pages exist in the same bundle.
2. **Borderless Ind AS Tables Require Text-Coordinate Table Strategy:**
   - On Infosys's native Ind AS P&L pages (`p. 127` Standalone, `p. 162` Consolidated), `pdfplumber.extract_tables()` with default line/lattice settings returns `0` tables because Infosys omits cell grid lines, whereas `extract_tables({"vertical_strategy": "text", "horizontal_strategy": "text"})` (and line/word Y-coordinate extraction) cleanly extracts every line item (`Revenue from operations = 49,244`, `Depreciation and amortization expenses = 1,359`, `Finance cost = 115`, `Profit before tax = 11,063`, `Profit for the period = 7,838` in `₹ crore`).
3. **Operating Profit Direct Disclosure vs. Ind AS Component Reconciliation:**
   - On IFRS–INR Consolidated P&L (`p. 31` & `p. 85`), Infosys **directly reports `Operating profit = ₹10,330 crore`** (`VERIFIED_FACT`, yielding `20.98%` / `21.0%` operating margin on `₹49,244 crore` revenue).
   - On Ind AS Consolidated P&L (`p. 162`), expenses are classified by nature without an `"Operating profit"` face subtotal, reconciling identically via `PBT (11,063) + Finance cost (115) - Other income, net (848) = 10,330` (`CALCULATED_METRIC`), while derived Ind AS EBITDA (`Operating profit 10,330 + D&A 1,359 = 11,689`) is distinct. Preserving source labels prevents conflating the two.
4. **Stale Template Running Header on Fact Sheets & Multi-File QoQ Link:**
   - Infosys's Fact Sheet pages (`p. 3–6` of Q2 FY27) carry a leftover running header string `"Consolidated Financial Data - Second Quarter, Fiscal 2023"` in the margin template; period normalisers must read **table column headers** (`Three months ended September 30, 2026`), never page running headers.
   - Because Infosys's Ind AS Condensed Q2 P&L (`p. 162`) prints `Q2 FY27` and `Q2 FY26` (YoY) alongside `H1`, `Q1 FY27` figures for Ind AS **QoQ** comparison come from `INFY-Q1-FY27-OUTCOME` (`p. 161`), which is already retained in our local corpus.

### 4.2 Larsen & Toubro Findings (Explicitly Reported per Section 3)
1. **`pdfplumber` Default Lattice Mode Merges Borderless Sub-Rows:**
   - L&T's Quarterly Results tables (`p. 1` Consolidated, `p. 6` Standalone) draw outer vertical column lines without horizontal lines between sub-items (`1 a) Revenue from operations`, `1 b) Other income`). Default lattice extraction merges adjacent numbers into a single cell (`"78749.94 2306.26"`).
   - *Verified Remedy:* `PyMuPDF` / `pdfplumber` Y-coordinate line extraction (`horizontal_strategy="text"` paired with column X-ranges) separates every row cleanly across all 6 comparative columns (`Q2 FY27: 78,749.94`, `Q1 FY27: 67,941.74`, `Q2 FY26: 67,983.53`, `H1 FY27: 1,46,691.68`, `H1 FY26: 1,31,662.45`, `FY26: 2,85,874.36` `₹ Crore`).
2. **Unit Mismatch Between Presentations (`₹ Billion`) and Statutory Results (`₹ Crore`):**
   - L&T's Analyst and Investor Presentations report in **`₹ Billion` (`₹ bn`, where `1 ₹ bn = 100 ₹ Crore`)**, while L&T's Reg 33 Quarterly Results report in **`₹ Crore`**.
   - *Schema Impact for `BL-02`:* Add `'BILLIONS'` (`scale_multiplier = '1000000000'`) to `financial_facts.raw_unit` in `evidence-model.md` before building `BL-02`.
3. **Inconsistent Rupee Symbol Font Encoding:**
   - Across L&T's native PDFs, the Rupee symbol extracts variously as `₹ Crore`, bare `Crore`, backtick `` ` Crore `` (`LT-Q1-FY27-RESULTS p. 1`), or `I Crore` (`LT-FY26-AR p. 44`). Unit parsers must match `\bcrores?\b` and `\b(?:bn|billions?)\b` without requiring `U+20B9` (`₹`).
4. **Conglomerate Operating-Profit / EBITDA Definition (Consolidated Financial Services Subsidiary):**
   - L&T consolidates **L&T Finance**, so statutory Consolidated P&L (`p. 1`) separates `2(b) Finance cost of financial services business and finance lease activity` (an operating cost) from `2(e) Finance costs` (corporate debt interest).
   - Conveniently, L&T **explicitly reports `10. Operating margin (%)`** under SEBI Reg 52(4) (`p. 3` Consolidated = `8.18%` FY26 / quarter series; `p. 8` Standalone = `5.49%` Q2 FY27 vs `5.31%` Q1 FY27 vs `6.61%` Q2 FY26) AND prints the exact statutory formula at the bottom of `p. 3`:
     $$\text{Operating Margin (\%)} = \frac{\text{Profit before depreciation, interest}^{\wedge}\text{, tax and exceptional items} - \text{Other income}}{\text{Revenue from operations}}$$
     *(where $^{\wedge}$ explicitly states: `"Excluding Finance cost of Financial Services and Finance lease model business"`—matching Slide 8 `"Group P&L Construct: Revenue to EBITDA"` in L&T's Analyst Presentation!).*

---

## 5. Identified Document Gaps & Options

1. **Infosys Standalone Graphical Slide Presentation (`www.infosys.com` HTTP 403 to CLI):**
   - *Gap:* While we have 4 full official L&T slide presentations locally (`LT-Q2-FY27-ANALYST-PRES`, `LT-Q2-FY27-INV-PRES`, `LT-Q1-FY27-ANALYST-PRES`, `LT-Q4-FY26-ANALYST-PRES`), automated CLI download from `www.infosys.com/investors/reports-filings/presentations.html` is blocked by Akamai (`HTTP 403`).
   - *Why It Does Not Block Infosys:* Each retained Infosys NSE Board Meeting Outcome PDF (`Q2 FY27`, `Q1 FY27`, `Q4 FY26`) already contains Infosys's official **8-page native-digital `IFRS – INR Press Release`** (with verbatim CEO & CFO commentary, deal TCV narrative, and explicit numeric FY27 revenue growth & `20%–22%` operating margin guidance) plus the **Fact Sheet** and `FY26 Annual Report MD&A (p. 76–90)`.
   - *Optional Enhancement:* If the founder also wants an Infosys graphical slide deck in the local corpus, the founder can download 1–2 PDFs normally in a standard web browser from `infosys.com/investors/reports-filings/presentations.html` into `data/processed/corpus/infosys/` (plus we will add `'EARNINGS_RELEASE'` or allow `'INVESTOR_PRESENTATION'` / `'QUARTERLY_FINANCIAL_RESULTS'` document-type mapping cleanly in `BL-02`).

---

## 6. Licensing, Access Controls & Git Hygiene

- **Access Controls Respected:** Zero CAPTCHA solving, WAF circumvention, header spoofing, or credential bypassing was attempted. `www.infosys.com` `HTTP 403` responses were respected and documented; official public archive URLs on `nsearchives.nseindia.com` and `investors.larsentoubro.com` served `HTTP 200` directly.
- **No External AI Upload:** No corporate document or excerpt was uploaded to any external AI API during `BL-01`.
- **Copyright & Git Exclusion:** Corporate annual reports, presentations, and exchange filings remain copyright of their respective issuers/exchanges and are retained locally solely for non-commercial prototype verification. [`.gitignore`](../../.gitignore) excludes `data/processed/`, `data/raw_corpus/`, and `*.pdf` so zero third-party PDFs are tracked by Git. Only the metadata and checksum manifest ([`data/samples/manifest.json`](../../data/samples/manifest.json)) resides in the workspace tree.

---

## 7. SHA-256 Checksum Manifest Summary (`13` Locally Retained Files)

All files retrieved on **`2026-12-17` (`14:53:08Z` – `14:54:42Z` UTC)** and verified on disk:

| Doc ID | Local Relative Path (Gitignored) | File Size (Bytes) | Pages | SHA-256 Checksum |
| :--- | :--- | ---: | ---: | :--- |
| `INFY-Q2-FY27-OUTCOME` | `data/processed/corpus/infosys/Infosys_23102026160704_BM_Outcome_Oct232026_1.pdf` | `26,721,438` | `195` | `65e459d2b8bc4ed1e754d15250e209f68db29d06e0b98593c7a023d29b6ef151` |
| `INFY-Q1-FY27-OUTCOME` | `data/processed/corpus/infosys/Infosys_23072026161911_Outcome23072026V1_1.pdf` | `23,652,813` | `193` | `333cc90436c5ca52e2b606733ca66ad4247c7e34b9219f291fbac3d589a46f22` |
| `INFY-Q1-FY27-AUDIT-UDIN` | `data/processed/corpus/infosys/Infosys_23072026210352_SE_filing_Auditors_report_with_UDIN-July_2026.pdf` | `16,741,052` | `25` | `2b349ea69fd84dbe4d676c8a805ac73e4e64e57f7d41768764ee3f9b2eca5b8c` |
| `INFY-Q4-FY26-OUTCOME` | `data/processed/corpus/infosys/Infosys_23042026170027_outcome.pdf` | `43,095,291` | `379` | `44029605c32c3377ecde79f130f7f34f70cbe56b91700e3bb63909e2d208c794` |
| `INFY-FY26-AR` | `data/processed/corpus/infosys/INFY_30052026200807_SE_Integrated_Annual_Report_2025-26.pdf` | `8,985,411` | `384` | `4fc4a071157f446bfc96f71763159122059c9881870e245cb9383069906bf3e8` |
| `LT-Q2-FY27-RESULTS` | `data/processed/corpus/larsen_toubro/FY2027QuarterlyLnTResultsSeptember2026.pdf` | `931,715` | `10` | `dd9f06b475b96ebdf2042c88e59b81687cff732fc8ec694b7c70a97be9117730` |
| `LT-Q1-FY27-RESULTS` | `data/processed/corpus/larsen_toubro/FY2027QuarterlyLTJune2026-website.pdf` | `499,433` | `7` | `a71aadd8b8470e680dde7e455d58595a014344bad7488495f34bd9b2eb5338b3` |
| `LT-Q4-FY26-RESULTS` | `data/processed/corpus/larsen_toubro/FY2026QuarterlyLTResultMarch2026.pdf` | `1,007,414` | `10` | `da180a271aa3f1c819c3f82e52ceafa565889984a082afa1bab9d6219960926e` |
| `LT-Q2-FY27-ANALYST-PRES` | `data/processed/corpus/larsen_toubro/FY2027AnalystPresLandT_Q2_FY27_Analyst_Presentation.pdf` | `4,487,075` | `35` | `635127964c82e4e2be910ef0735aff4df87fa997f86882aece05779317ce3950` |
| `LT-Q2-FY27-INV-PRES` | `data/processed/corpus/larsen_toubro/FY2027InvPresQ2_FY27_Investor_Presentation.pdf` | `7,446,521` | `45` | `eafa28c2b891ce612d83969c4b9d1ac02196a1117cbbbe1ee28c65b591c84d2d` |
| `LT-Q1-FY27-ANALYST-PRES` | `data/processed/corpus/larsen_toubro/FY2027AnalystPresLandT_Q1FY27_Analyst_Presentation.pdf` | `3,748,312` | `31` | `afcf076c4c78a6598a745eefcdd4a501c2e295f5e80b20f3bf45c6372d04525a` |
| `LT-Q4-FY26-ANALYST-PRES` | `data/processed/corpus/larsen_toubro/FY2026AnalystPresLandT_Q4FY26_Analyst_Presentation.pdf` | `9,088,640` | `45` | `27f3b16b7a26418ace4c4369f1d553c1077ef9801df584c87cb18a885b07a1ad` |
| `LT-FY26-AR` | `data/processed/corpus/larsen_toubro/FY2026AnnualRepLNTIARFY2026.pdf` | `42,055,756` | `754` | `e356bc6534fd2afe33bf11ad075a45e437c4ecb643ec2af39f9853f44cefe8a1` |

---

## 8. Prototype Schedule & Schema Impact Assessment (Historical BL-01 Note & Post-BL-03 Reconciliation)

1. **`BL-01` Completed & Accepted (17 December 2026):** Both provisional company corpora (Infosys Ltd and Larsen & Toubro Ltd) were approved by the Founder without company substitution.
2. **Resolution of Schema Proposals in `BL-02` / `BL-02.1`:**
   - `'BILLIONS'` (`10^9` INR) was approved and implemented in `financial_facts.raw_unit`.
   - Rather than adding an `'EARNINGS_RELEASE'` document type or splitting bundled PDFs, Infosys's bundled native-digital `IFRS – INR Press Release` and `Fact Sheet` pages retain their single parent `QUARTERLY_FINANCIAL_RESULTS` `source_documents.document_id` and are classified via the dedicated `evidence_spans.section_role` column (`BUNDLED_PRESS_RELEASE`, `BUNDLED_FACT_SHEET`, etc.).
3. **Resolution of Infosys Extraction in `BL-03`:**
   - `BL-03` implemented `PyMuPDF` hybrid page-level triage plus dual-strategy (`PyMuPDF` coordinates + `pdfplumber` text) extraction over the 5 Infosys PDFs (`4` extracted, `1` scanned auditor/UDIN PDF quarantined).
   - L&T extraction (`BL-07`) has **not** yet been executed and remains pending downstream milestones (`BL-04`–`BL-07`).
