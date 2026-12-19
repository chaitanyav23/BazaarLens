// Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"use client";

import type { HydratedClaim, PdfReference, ResearchRunDetail } from "@/lib/types";
import { ClaimCard } from "./ClaimCard";

interface ResearchBriefViewProps {
  run: ResearchRunDetail;
  onOpenEvidence: (ref: PdfReference) => void;
}

const SECTION_ORDER = [
  "FINANCIAL_SNAPSHOT",
  "NARRATIVE_VS_NUMBERS",
  "DEFINITION_AND_SCOPE_NOTES",
  "UNRESOLVED_UNCERTAINTIES",
];

function sectionTitle(code: string): string {
  switch (code) {
    case "FINANCIAL_SNAPSHOT":
      return "Financial Snapshot";
    case "NARRATIVE_VS_NUMBERS":
      return "Narrative vs. Reported Numbers";
    case "DEFINITION_AND_SCOPE_NOTES":
      return "Definition & Scope Notes";
    case "UNRESOLVED_UNCERTAINTIES":
      return "Unresolved Uncertainties & Gaps";
    default:
      return code.replaceAll("_", " ");
  }
}

function runStatusBanner(run: ResearchRunDetail) {
  switch (run.run_status) {
    case "COMPLETED_CHECKS_PASSED":
      return (
        <div className="banner banner-info">
          <strong>Deterministic verification passed:</strong> All {run.counts.passed}{" "}
          claims passed automated checks V-01..V-07.{" "}
          <strong>Human semantic review status is NOT_REVIEWED.</strong>
        </div>
      );
    case "COMPLETED_WITH_DOWNGRADES":
      return (
        <div className="banner banner-warn">
          <strong>Completed with downgrades:</strong> {run.counts.passed} passed,{" "}
          {run.counts.downgraded} downgraded to UNRESOLVED_UNCERTAINTY,{" "}
          {run.counts.rejected_policy} policy-rejected. Review individual claim notes below.
        </div>
      );
    case "COMPLETED_DETERMINISTIC_ONLY":
      return (
        <div className="banner banner-info">
          <strong>Deterministic-only mode:</strong> No LLM synthesis was invoked. Figures
          and gaps come directly from SQLite BL-04 records.
        </div>
      );
    default:
      return (
        <div className="banner banner-err" role="alert">
          <strong>Research run failed:</strong>{" "}
          {run.error_summary || "No verified claims could be generated for this request."}
        </div>
      );
  }
}

export function ResearchBriefView({ run, onOpenEvidence }: ResearchBriefViewProps) {
  const grouped = new Map<string, HydratedClaim[]>();
  for (const claim of run.claims) {
    const bucket = grouped.get(claim.brief_section) || [];
    bucket.push(claim);
    grouped.set(claim.brief_section, bucket);
  }

  const orderedSections = [
    ...SECTION_ORDER.filter((s) => grouped.has(s)),
    ...Array.from(grouped.keys()).filter((s) => !SECTION_ORDER.includes(s)),
  ];

  return (
    <section className="card" style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
      <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem" }}>
        <div>
          <h2 style={{ margin: 0, fontSize: "1.12rem" }}>{run.query_text}</h2>
          <div style={{ marginTop: "0.3rem", fontSize: "0.78rem", color: "var(--text-muted)", display: "flex", flexWrap: "wrap", gap: "0.5rem" }}>
            <span>Run: <code>{run.run_id}</code></span>
            <span>·</span>
            <span>Basis: <strong>{run.reporting_basis}</strong></span>
            <span>·</span>
            <span>Focus: <strong>{run.focus_period}</strong></span>
            <span>·</span>
            <span>Provider: {run.llm_provider} / {run.llm_model_id}</span>
            <span>·</span>
            <span>Prompt: {run.prompt_version}</span>
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: "0.4rem", flexWrap: "wrap" }}>
          <span className="badge badge-muted">
            {run.corpus_coverage.extracted_documents_count} extracted ·{" "}
            {run.corpus_coverage.quarantined_documents_count} quarantined
          </span>
          {run.input_tokens != null && run.output_tokens != null && (
            <span className="badge badge-muted">
              {run.input_tokens}/{run.output_tokens} tok
              {run.latency_ms != null ? ` · ${(run.latency_ms / 1000).toFixed(1)}s` : ""}
            </span>
          )}
        </div>
      </div>

      {runStatusBanner(run)}

      {run.claims.length === 0 ? (
        <div className="banner banner-warn">
          No claims were persisted for this run.{" "}
          {run.run_status === "FAILED"
            ? "Check the failure summary above and retry when the upstream model is available."
            : "No matching evidence was found in the current corpus for this query."}
        </div>
      ) : (
        orderedSections.map((sec) => {
          const secClaims = (grouped.get(sec) || []).sort(
            (a, b) => a.display_order - b.display_order
          );
          return (
            <div key={sec} style={{ display: "flex", flexDirection: "column", gap: "0.65rem" }}>
              <h3
                style={{
                  margin: 0,
                  fontSize: "0.82rem",
                  textTransform: "uppercase",
                  letterSpacing: "0.04em",
                  color: "var(--text-muted)",
                  borderBottom: "1px solid var(--border)",
                  paddingBottom: "0.3rem",
                }}
              >
                {sectionTitle(sec)} ({secClaims.length})
              </h3>
              {secClaims.map((claim) => (
                <ClaimCard key={claim.claim_id} claim={claim} onOpenEvidence={onOpenEvidence} />
              ))}
            </div>
          );
        })
      )}
    </section>
  );
}
