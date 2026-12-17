# ADR-004: Schema-Enforced Provenance Links and Four-Tier Epistemic Taxonomy

- **Status:** Accepted
- **Date:** 2026-12-17
- **Related Documents:** [evidence-model.md](../../data/evidence-model.md) · [PRD.md](../../product/PRD.md)

## Context
Bazaar Lens's core differentiator is preserving source-level provenance (`company`, `source_url`, `document_type`, `reporting_period`, `page_number`, `raw_value_text`, `raw_unit`, `currency`, `reporting_basis`) and distinguishing primary facts from derived metrics, model interpretations, and unresolved ambiguities.

## Decision
1. Enforce `NOT NULL` foreign keys with `ON DELETE RESTRICT` from `financial_facts` to `source_documents` and `evidence_spans`, and from `calculated_metric_inputs` to `financial_facts`.
2. Classify every generated research brief item into the four-tier epistemic taxonomy:
   - `VERIFIED_FACT`
   - `CALCULATED_METRIC`
   - `MODEL_INTERPRETATION`
   - `UNRESOLVED_UNCERTAINTY`
3. Require `claim_evidence_links` records for `VERIFIED_FACT`, `CALCULATED_METRIC`, and `MODEL_INTERPRETATION` claims; automatically downgrade unverified or insufficiently evidenced claims to `UNRESOLVED_UNCERTAINTY`.

## Alternatives Considered
- **Unstructured Markdown Prose with Free-Text Footnotes:** Rejected because citations cannot be deterministically validated against SQLite rows or linked reliably to exact PDF pages.

## Consequences
- **Positive:** Preserves unbroken source lineage from UI claim to original PDF page and makes missing or ambiguous evidence explicit rather than hidden.
- **Trade-offs:** Requires structured JSON output contracts between the backend synthesiser, verifier, and frontend UI.
