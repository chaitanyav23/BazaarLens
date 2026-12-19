// Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
// Shared TypeScript domain and API contracts mirroring the T3 FastAPI schemas.

export type EpistemicClass =
  | "VERIFIED_FACT"
  | "CALCULATED_METRIC"
  | "MODEL_INTERPRETATION"
  | "UNRESOLVED_UNCERTAINTY";

export type ReportingBasis = "CONSOLIDATED" | "STANDALONE";

export type ExecutionMode = "LLM_SYNTHESIS" | "DETERMINISTIC_ONLY";

export type UserRole = "ADMIN" | "ANALYST" | "VIEWER";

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

export interface ApiErrorShape {
  error: {
    code: string;
    message: string;
  };
}

export interface AuthUser {
  user_id: string;
  username: string;
  display_name: string;
  role: UserRole;
}

export interface LoginResponse {
  user: AuthUser;
  csrf_token: string;
  expires_at: string;
}

export interface MeResponse {
  user: AuthUser;
  session_id: string;
  expires_at: string;
}

export interface CompanySummary {
  company_id: string;
  legal_name: string;
  nse_symbol: string | null;
  bse_scrip_code: string | null;
  isin: string | null;
  sector: string | null;
  fy_end_month: number;
  default_reporting_basis: ReportingBasis;
  available_periods: string[];
  extracted_documents_count: number;
  quarantined_documents_count: number;
}

export interface SourceDocumentSummary {
  document_id: string;
  company_id: string;
  source_organisation: string;
  source_url: string;
  original_filename: string;
  document_type: DocumentType | string;
  published_at: string;
  financial_year: string;
  reporting_period: string;
  reporting_basis_scope: string;
  document_version: string;
  page_count: number;
  ingestion_status: string;
  lifecycle_status: string;
}

export interface PdfReference {
  document_id: string;
  original_filename: string;
  page_number: number;
  page_count: number;
  section_role: string | null;
  section_heading: string | null;
  verbatim_quote: string | null;
  bbox: number[] | null;
  label: string;
  source_organisation: string | null;
  source_url: string | null;
  published_at: string | null;
  document_lifecycle_status: string;
  pdf_url: string;
  page_render_url: string;
}

export interface CalculationInputDetail {
  input_role: string;
  fact_id: string;
  metric_code: string;
  reporting_period: string;
  accounting_standard: string;
  display_value_crores: string;
  document_id: string;
  original_filename: string;
  page_number: number;
}

export interface CalculationDetail {
  calc_id: string;
  calc_metric_code: string;
  formula_lineage_id: string | null;
  formula_version: string;
  calc_revision: number;
  lifecycle_status: string;
  accounting_basis: string;
  reporting_period: string;
  comparison_period: string | null;
  formula_expression: string;
  metric_definition_note: string;
  computation_status: string;
  output_value: string | null;
  output_unit: string;
  inputs: CalculationInputDetail[];
}

export interface FactDetail {
  fact_id: string;
  metric_code: string;
  source_metric_label: string;
  reporting_period: string;
  accounting_standard: string;
  reporting_basis: string;
  raw_value_text: string;
  raw_unit: string;
  display_value_crores: string;
  validation_status: string;
}

export interface HydratedEvidenceLink {
  link_id: string;
  anchor_type: "FINANCIAL_FACT" | "CALCULATED_METRIC" | "EVIDENCE_SPAN";
  support_role: string;
  basis_match_status: string;
  span_id: string | null;
  fact_id: string | null;
  calc_id: string | null;
  fact_detail: FactDetail | null;
  calculation_detail: CalculationDetail | null;
  pdf_references: PdfReference[];
}

export interface HydratedReferencedNumber {
  anchor_id: string;
  label: string;
  value_text: string;
  unit: string;
  reporting_period: string;
}

export interface HydratedClaim {
  claim_id: string;
  brief_section: string;
  display_order: number;
  epistemic_class: EpistemicClass | string;
  fact_attribution_kind: string | null;
  narrative_verdict: string | null;
  verdict_provenance: string | null;
  claim_text: string;
  deterministic_check_status: string;
  semantic_review_status: string;
  referenced_numbers: HydratedReferencedNumber[];
  evidence_gap_type: string | null;
  verification_notes: string | null;
  evidence_links: HydratedEvidenceLink[];
}

export interface ResearchRunSummaryItem {
  run_id: string;
  company_id: string;
  reporting_basis: ReportingBasis | string;
  focus_period: string;
  query_text: string;
  execution_mode: ExecutionMode | string;
  prompt_version: string;
  llm_provider: string;
  llm_model_id: string;
  run_status: string;
  input_tokens: number | null;
  output_tokens: number | null;
  latency_ms: number | null;
  error_summary: string | null;
  created_at: string;
  claims_count: number;
}

export interface ResearchRunDetail {
  run_id: string;
  company_id: string;
  reporting_basis: ReportingBasis;
  focus_period: string;
  query_text: string;
  execution_mode: string;
  prompt_version: string;
  selected_doc_ids: string[];
  llm_provider: string;
  llm_model_id: string;
  run_status: string;
  input_tokens: number | null;
  output_tokens: number | null;
  latency_ms: number | null;
  error_summary: string | null;
  created_at: string;
  counts: {
    total: number;
    passed: number;
    downgraded: number;
    rejected_policy: number;
  };
  corpus_coverage: {
    total_registered_documents: number;
    extracted_documents_count: number;
    quarantined_documents_count: number;
    covered_reporting_periods: string[];
  };
  claims: HydratedClaim[];
}

export interface CreateResearchRunPayload {
  company_id: string;
  query_text: string;
  reporting_basis: ReportingBasis;
  focus_period: string | null;
  execution_mode: ExecutionMode;
}
