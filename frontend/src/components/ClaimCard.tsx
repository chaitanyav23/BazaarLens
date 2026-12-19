// Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"use client";

import type { HydratedClaim, PdfReference } from "@/lib/types";

interface ClaimCardProps {
  claim: HydratedClaim;
  onOpenEvidence: (ref: PdfReference) => void;
}

function epistemicBadgeClass(epistemic: string): string {
  switch (epistemic) {
    case "VERIFIED_FACT":
      return "badge badge-fact";
    case "CALCULATED_METRIC":
      return "badge badge-calc";
    case "MODEL_INTERPRETATION":
      return "badge badge-interp";
    default:
      return "badge badge-unc";
  }
}

function checkStatusBadgeClass(status: string): string {
  if (status === "DETERMINISTIC_CHECKS_PASSED") return "badge badge-fact";
  if (status === "REJECTED_POLICY_VIOLATION") return "badge badge-err";
  return "badge badge-unc";
}

function humanizeToken(token: string): string {
  return token.replaceAll("_", " ");
}

export function ClaimCard({ claim, onOpenEvidence }: ClaimCardProps) {
  const isNotReviewed = claim.semantic_review_status !== "SEMANTICALLY_REVIEWED";
  const isFailed = claim.deterministic_check_status !== "DETERMINISTIC_CHECKS_PASSED";

  return (
    <article className="claim-card" data-claim-id={claim.claim_id}>
      <div className="claim-header">
        <span className={epistemicBadgeClass(claim.epistemic_class)}>
          {humanizeToken(claim.epistemic_class)}
        </span>

        {claim.fact_attribution_kind && (
          <span className="badge badge-muted">
            {humanizeToken(claim.fact_attribution_kind)}
          </span>
        )}

        <span className={checkStatusBadgeClass(claim.deterministic_check_status)}>
          {humanizeToken(claim.deterministic_check_status)}
        </span>

        <span
          className={isNotReviewed ? "badge badge-unc" : "badge badge-fact"}
          title="Deterministic checks verify anchor existence, numbers, and rules — NOT independent human semantic review."
        >
          Semantic: {humanizeToken(claim.semantic_review_status)}
        </span>

        {claim.narrative_verdict && (
          <span className="badge badge-interp">
            Verdict: {humanizeToken(claim.narrative_verdict)}
            {claim.verdict_provenance ? ` (${humanizeToken(claim.verdict_provenance)})` : ""}
          </span>
        )}

        {claim.evidence_gap_type && (
          <span className="badge badge-unc">
            Gap: {humanizeToken(claim.evidence_gap_type)}
          </span>
        )}
      </div>

      <p style={{ margin: 0, fontSize: "0.95rem", color: "var(--text)" }}>
        {claim.claim_text}
      </p>

      {isFailed && claim.verification_notes && (
        <div className="banner banner-warn" style={{ fontSize: "0.8rem" }}>
          <strong>Deterministic check note:</strong> {claim.verification_notes}
        </div>
      )}

      {claim.referenced_numbers.length > 0 && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.4rem", fontSize: "0.78rem" }}>
          {claim.referenced_numbers.map((num, idx) => (
            <span
              key={`${num.anchor_id}-${idx}`}
              style={{
                background: "var(--surface-subtle)",
                border: "1px solid var(--border)",
                borderRadius: "4px",
                padding: "0.18rem 0.45rem",
                color: "var(--text)",
              }}
            >
              <strong>{num.label}:</strong> {num.value_text} {num.unit} ({num.reporting_period})
            </span>
          ))}
        </div>
      )}

      {claim.evidence_links.length > 0 ? (
        <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
          {claim.evidence_links.map((link) => (
            <div
              key={link.link_id}
              style={{
                background: "#fafbfe",
                border: "1px solid var(--border)",
                borderRadius: "6px",
                padding: "0.55rem 0.7rem",
                display: "flex",
                flexDirection: "column",
                gap: "0.4rem",
              }}
            >
              <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem", alignItems: "center", fontSize: "0.74rem", color: "var(--text-muted)" }}>
                <strong style={{ color: "var(--text)" }}>{humanizeToken(link.anchor_type)}</strong>
                <span>·</span>
                <span>Role: {humanizeToken(link.support_role)}</span>
                <span>·</span>
                <span>Basis: {humanizeToken(link.basis_match_status)}</span>
              </div>

              {link.fact_detail && (
                <div style={{ fontSize: "0.79rem", color: "var(--text)" }}>
                  <strong>{link.fact_detail.metric_code}</strong> ({link.fact_detail.accounting_standard}, {link.fact_detail.reporting_basis}, {link.fact_detail.reporting_period}):{" "}
                  <strong>{link.fact_detail.display_value_crores} INR Cr</strong>{" "}
                  <span style={{ color: "var(--text-muted)" }}>
                    [raw: {link.fact_detail.raw_value_text} {link.fact_detail.raw_unit}]
                  </span>
                </div>
              )}

              {link.calculation_detail && (
                <div style={{ fontSize: "0.79rem", display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                  <div>
                    <strong>{link.calculation_detail.calc_metric_code}</strong>{" "}
                    ({link.calculation_detail.accounting_basis}, {link.calculation_detail.reporting_period}
                    {link.calculation_detail.comparison_period ? ` vs ${link.calculation_detail.comparison_period}` : ""}):{" "}
                    <strong>
                      {link.calculation_detail.output_value ?? "ABSTAINED"} {link.calculation_detail.output_unit}
                    </strong>
                  </div>
                  <div style={{ color: "var(--text-muted)", fontFamily: "ui-monospace, monospace", fontSize: "0.74rem" }}>
                    Formula: {link.calculation_detail.formula_expression} ({link.calculation_detail.formula_version})
                  </div>
                  {link.calculation_detail.inputs.length > 0 && (
                    <div style={{ color: "var(--text-muted)", fontSize: "0.74rem" }}>
                      Inputs:{" "}
                      {link.calculation_detail.inputs
                        .map(
                          (inp) =>
                            `${inp.input_role}=${inp.display_value_crores} Cr (${inp.reporting_period}, p.${inp.page_number})`
                        )
                        .join(" · ")}
                    </div>
                  )}
                </div>
              )}

              {link.pdf_references.length > 0 && (
                <div style={{ display: "flex", flexWrap: "wrap", gap: "0.4rem" }}>
                  {link.pdf_references.map((pref, rIdx) => (
                    <button
                      key={`${pref.document_id}-${pref.page_number}-${rIdx}`}
                      type="button"
                      className="evidence-chip"
                      onClick={() => onOpenEvidence(pref)}
                    >
                      <span>{pref.label}</span>
                      <span style={{ opacity: 0.75 }}>
                        (p.{pref.page_number}/{pref.page_count}
                        {pref.bbox ? " · highlighted" : ""})
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      ) : (
        <div style={{ fontSize: "0.78rem", color: "var(--text-muted)", fontStyle: "italic" }}>
          No linked source evidence anchors attached to this claim.
        </div>
      )}
    </article>
  );
}
