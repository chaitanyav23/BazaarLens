# Bazaar Lens — BL-03 Manual Verification Sample (Infosys Q2 FY27)

**Document ID:** `BL-EVAL-BL03-INFY-Q2FY27`
**Milestone Status:** `BL-03` **Completed & Accepted** (17 December 2026)
**Date:** 17 December 2026
**Source Filing:** `INFY-Q2-FY27-OUTCOME` (`Infosys_23102026160704_BM_Outcome_Oct232026_1.pdf`, published `2026-10-23`, `195 pages`, SHA-256 `65e459d2b8bc4ed1e754d15250e209f68db29d06e0b98593c7a023d29b6ef151`)
**Verification Method:** Visual inspection of rendered 150-DPI PNG images of the original source PDF pages (`p. 25`, `p. 85`, `p. 127`, `p. 162`) compared directly against persisted `BL-03` SQLite extraction records (not merely against alternative text dumps).

---

## 1. Manually Verified Financial Extraction Sample (`26` Extracted Facts on `p. 85`, `p. 127`, `p. 162`)

All values in original PDF unit **`₹ crore` (`CRORES`, `INR`)**. No derived calculations were executed during `BL-03`.

| # | Basis | Metric Code | Source Row Label (Verbatim) | Period (`Q` Scope) | Original PDF Page & Visual Ground Truth | Extracted `raw_value_text` | Normalised `display_value_crores` | Method & Status | Manual Match |
| :-: | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :--- | :---: |
| 1 | `CONSOLIDATED` | `OPERATING_PROFIT_REPORTED` | `Operating profit` *(IFRS–INR; after D&A, not EBITDA)* | `FY2027-Q2` | `p. 85` · `10,330` | `10,330` | `10330` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 2 | `CONSOLIDATED` | `OPERATING_PROFIT_REPORTED` | `Operating profit` *(IFRS–INR)* | `FY2026-Q2` | `p. 85` · `9,353` | `9,353` | `9353` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 3 | `CONSOLIDATED` | `REVENUE` | `Revenue from operations` | `FY2027-Q2` | `p. 162` · `49,244` | `49,244` | `49244` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 4 | `CONSOLIDATED` | `REVENUE` | `Revenue from operations` | `FY2026-Q2` | `p. 162` · `44,490` | `44,490` | `44490` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 5 | `CONSOLIDATED` | `OTHER_INCOME` | `Other income, net` | `FY2027-Q2` | `p. 162` · `848` | `848` | `848` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 6 | `CONSOLIDATED` | `OTHER_INCOME` | `Other income, net` | `FY2026-Q2` | `p. 162` · `982` | `982` | `982` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 7 | `CONSOLIDATED` | `DEPRECIATION_AMORTISATION` | `Depreciation and amortization expenses` | `FY2027-Q2` | `p. 162` · `1,359` | `1,359` | `1359` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 8 | `CONSOLIDATED` | `DEPRECIATION_AMORTISATION` | `Depreciation and amortization expenses` | `FY2026-Q2` | `p. 162` · `1,182` | `1,182` | `1182` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 9 | `CONSOLIDATED` | `FINANCE_COSTS` | `Finance cost` | `FY2027-Q2` | `p. 162` · `115` | `115` | `115` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 10 | `CONSOLIDATED` | `FINANCE_COSTS` | `Finance cost` | `FY2026-Q2` | `p. 162` · `106` | `106` | `106` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 11 | `CONSOLIDATED` | `PBT_BEFORE_EXCEPTIONAL` | `Profit before tax` *(no exceptional items in Q2)* | `FY2027-Q2` | `p. 162` · `11,063` | `11,063` | `11063` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 12 | `CONSOLIDATED` | `PBT_BEFORE_EXCEPTIONAL` | `Profit before tax` | `FY2026-Q2` | `p. 162` · `10,229` | `10,229` | `10229` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 13 | `CONSOLIDATED` | `PAT` | `Profit for the period` *(Total Consolidated PAT; Owners = `7,823`, NCI = `15`)* | `FY2027-Q2` | `p. 162` · `7,838` | `7,838` | `7838` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 14 | `CONSOLIDATED` | `PAT` | `Profit for the period` *(Owners = `7,364`, NCI = `11`)* | `FY2026-Q2` | `p. 162` · `7,375` | `7,375` | `7375` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 15 | `STANDALONE` | `REVENUE` | `Revenue from operations` | `FY2027-Q2` | `p. 127` · `40,719` | `40,719` | `40719` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 16 | `STANDALONE` | `REVENUE` | `Revenue from operations` | `FY2026-Q2` | `p. 127` · `36,907` | `36,907` | `36907` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 17 | `STANDALONE` | `OTHER_INCOME` | `Other income, net` | `FY2027-Q2` | `p. 127` · `1,702` | `1,702` | `1702` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 18 | `STANDALONE` | `OTHER_INCOME` | `Other income, net` | `FY2026-Q2` | `p. 127` · `2,268` | `2,268` | `2268` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 19 | `STANDALONE` | `DEPRECIATION_AMORTISATION` | `Depreciation and amortization expenses` | `FY2027-Q2` | `p. 127` · `662` | `662` | `662` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 20 | `STANDALONE` | `DEPRECIATION_AMORTISATION` | `Depreciation and amortization expenses` | `FY2026-Q2` | `p. 127` · `595` | `595` | `595` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 21 | `STANDALONE` | `FINANCE_COSTS` | `Finance cost` | `FY2027-Q2` | `p. 127` · `58` | `58` | `58` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 22 | `STANDALONE` | `FINANCE_COSTS` | `Finance cost` | `FY2026-Q2` | `p. 127` · `52` | `52` | `52` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 23 | `STANDALONE` | `PBT_BEFORE_EXCEPTIONAL` | `Profit before tax` | `FY2027-Q2` | `p. 127` · `10,905` | `10,905` | `10905` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 24 | `STANDALONE` | `PBT_BEFORE_EXCEPTIONAL` | `Profit before tax` | `FY2026-Q2` | `p. 127` · `10,469` | `10,469` | `10469` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 25 | `STANDALONE` | `PAT` | `Profit for the period` | `FY2027-Q2` | `p. 127` · `7,893` | `7,893` | `7893` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |
| 26 | `STANDALONE` | `PAT` | `Profit for the period` | `FY2026-Q2` | `p. 127` · `7,759` | `7,759` | `7759` | `pymupdf-coords+pdfplumber-text-v1` · `AUTO_VALIDATED` | **EXACT** |

---

## 2. Precision vs. Coverage Reported Separately (Manual Q2 FY27 Audit)

- **Measured Precision on Manually Verified Q2 FY27 Sample:** **`26 / 26` (`100.0%` exact value, unit, period, basis, and page match)** across the 26 extracted facts visually checked against rendered source PDF pages `p. 85`, `p. 127`, and `p. 162`. *(Note: This `100%` precision figure applies strictly to this manually verified 26-fact Q2 FY27 sample—not claimed universally across unverified filings or other companies.)*
- **Measured Coverage Within `v0.1` Scoped Q/FY Statutory Metrics on Q2 FY27:** **`26 / 26` (`100.0%`)** of applicable `v0.1` `Q`-period reported component cells on `p. 85`, `p. 127`, and `p. 162` (`Operating profit` is not printed on the Ind AS Standalone face, so Standalone has 6 rows × 2 quarters = 12 facts; Consolidated Ind AS has 6 rows × 2 quarters = 12 facts; Consolidated IFRS–INR adds `Operating profit` × 2 quarters = 2 facts).
- **Explicitly Excluded Out-of-Scope Columns on Those Same Pages (Coverage Boundary):**
  - `Six months ended September 30, 2026` and `Six months ended September 30, 2025` (`H1`, `26` additional cells across `p. 85`, `p. 127`, `p. 162`) were **intentionally skipped** (`SKIPPED_OUT_OF_SCOPE_PERIOD_COLUMN` warning logged) because `financial_facts.period_type` in `v0.1` is constrained to `('Q', 'FY')`.
  - Non-target P&L rows (`Employee benefit expenses`, `Cost of sales`, `EPS`, `OCI`, `Profit attributable to Owners vs. NCI`) remain preserved verbatim in full-page PDF provenance and are intentionally outside the scoped `BL-02.1` `metric_code` list.

---

## 3. Visually Verified Q2 FY27 Bundled Press Release Commentary Sample (`p. 25`)

Visually verified against rendered PNG of `p. 25` (`IFRS – INR Press Release, Page 1 of 8`, stored under parent `document_id = 'INFY-Q2-FY27-OUTCOME'` with `section_role = 'BUNDLED_PRESS_RELEASE'`):
- Headline banner: *"FY 27 revenue guidance revised to 1%-2% and margin guidance retained at 20%-22%"*
- Lead summary: *"delivered $5,145 million in Q2 revenues, year on year growth of 1.5% and sequential growth of 1.2% in constant currency. Operating margin was stable at 21.0%."*
- CEO Salil Parekh quote: *"We had strong large deals of $5.2 billion, including a mega deal of over $2 billion..."*
- CFO Jayesh Sanghrajka quote: *"We delivered operating margins of 21.0% in Q2 amidst heightened volatility..."*
- **Key highlights:** *"Reported revenues at ₹49,244 crore, growth of 10.7% YoY"*, *"Operating margin was stable at 21.0%"*.

---

## 4. BL-03 Milestone Summary & Recorded Known Limitations

Across the full `BL-03` Infosys run (`5` Infosys PDFs, `1,176` pages total): `4` documents were extracted (`INFY-Q2-FY27-OUTCOME`, `INFY-Q1-FY27-OUTCOME`, `INFY-Q4-FY26-OUTCOME`, `INFY-FY26-AR`), `1` scanned auditor/UDIN PDF was quarantined, `571` `evidence_spans` and `128` `financial_facts` were persisted (`128/128` passed dual-extractor agreement), `29` unit and integration tests passed, `0` calculated metrics were produced, and `0` L&T extraction was performed.

**Known Limitations (`BL-03`):**
1. **`H1` Six-Month Columns Excluded:** `H1` six-month financial columns were excluded from structured `financial_facts` because `v0.1` supports only `Q` and `FY` periods (logged via `SKIPPED_OUT_OF_SCOPE_PERIOD_COLUMN` warnings).
2. **Total Consolidated `PAT` Scope:** Consolidated `PAT` represents total consolidated profit for the period (`Profit for the period`), not exclusively profit attributable to owners of the company.
3. **Fact Sheet Content Kept as Spans Only:** Bundled Fact Sheet numerical content is preserved as `BUNDLED_FACT_SHEET` `evidence_spans` rather than structured `financial_facts`.
4. **Manual Verification Boundary (`26` vs. `102` Facts):** Dual-extractor agreement (`128/128`) is an automated cross-check, **not** manual verification. Only the `26` Q2 FY27 facts in Section 1 above were manually verified against rendered source PDF pages; the remaining `102` facts (`Q1 FY27`, `Q4 FY26`, `FY26 AR`) remain pending formal evaluation under `BL-08`.
5. **Scanned Auditor/UDIN PDF Quarantined:** `INFY-Q1-FY27-AUDIT-UDIN` (`24/25` scanned/OCR pages) remains quarantined (`FLAGGED_SCANNED`, `0` facts/spans extracted).
