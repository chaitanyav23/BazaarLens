// Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
// Shared TypeScript domain contracts mirroring the BL-02.1 SQLite STRICT schema.

export type EpistemicClass =
  | "VERIFIED_FACT"
  | "CALCULATED_METRIC"
  | "MODEL_INTERPRETATION"
  | "UNRESOLVED_UNCERTAINTY";

export type ReportingBasis = "CONSOLIDATED" | "STANDALONE";

export type RawMonetaryUnit =
  | "CRORES"
  | "LAKHS"
  | "MILLIONS"
  | "BILLIONS"
  | "ABSOLUTE";

export type DocumentType =
  | "QUARTERLY_FINANCIAL_RESULTS"
  | "INVESTOR_PRESENTATION"
  | "ANNUAL_REPORT_SECTION";

export type BundledSectionRole =
  | "STATUTORY_FINANCIAL_STATEMENT"
  | "BUNDLED_PRESS_RELEASE"
  | "BUNDLED_FACT_SHEET"
  | "PRESENTATION_SLIDE"
  | "ANNUAL_REPORT_MDA"
  | "FOOTNOTE_OR_NOTE"
  | "UNCLASSIFIED";

export type FinancialMetricCode =
  | "REVENUE"
  | "OPERATING_PROFIT_REPORTED"
  | "EBITDA_REPORTED"
  | "PBT_BEFORE_EXCEPTIONAL"
  | "OTHER_INCOME"
  | "FINANCE_COSTS"
  | "FINANCE_COSTS_FINANCIAL_SERVICES"
  | "DEPRECIATION_AMORTISATION"
  | "PAT";

export type SpanKind =
  | "TABLE_CELL"
  | "TABLE_ROW"
  | "COMMENTARY_BLOCK"
  | "FOOTNOTE";

export interface EvidenceSpanRecord {
  span_id: string;
  company_id: string;
  document_id: string;
  page_number: number;
  span_kind: SpanKind;
  section_role: BundledSectionRole;
  section_heading: string | null;
  verbatim_quote: string;
}
