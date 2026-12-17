# ADR-003: Scoped 5-Metric `Decimal` Financial Engine and Operating-Profit Definition Preservation

- **Status:** Accepted
- **Date:** 2026-12-17
- **Related Documents:** [PRD.md](../../product/PRD.md) · [evidence-model.md](../../data/evidence-model.md)

## Context
Indian listed companies vary in reporting units (`₹ Crores` vs. `₹ Lakhs`), reporting basis (`Consolidated` vs. `Standalone`), and operating profitability disclosure (for example, Infosys reports *Operating profit* directly on its statement face, whereas many Ind AS Schedule III Division II Industrial/EPC filings do not print a face "EBITDA" subtotal). Banking/NBFC companies use an entirely separate Schedule III Division III structure.

## Decision
1. Scope `v0.1` strictly to **non-BFSI corporations** (deferring Banking/NBFC templates per [ADR-008](./ADR-008-opportunistic-xbrl-and-multi-provider-failover.md)).
2. Restrict the `v0.1` deterministic financial engine to **five clearly specified measures** computed using Python `decimal.Decimal` (never `float` and never LLM arithmetic):
   - **Revenue** (*Revenue from operations*, preserving exact source wording).
   - **EBITDA or a precisely defined Operating-Profit measure** — never assumed to be directly disclosed or uniformly defined. Directly reported measures are stored in `financial_facts` (`VERIFIED_FACT`) with `source_metric_label`; derived measures computed from reported statutory lines are stored in `calculated_metrics` (`CALCULATED_METRIC`) with explicit `metric_definition_note`, `formula_expression`, and `calculated_metric_inputs`.
   - **PAT** (preserving attribution label).
   - **Operating Margin (%)** (`CALCULATED_METRIC`).
   - **YoY and QoQ comparisons** (`%` and `bps`), computed **only** where comparable periods with matching `reporting_basis` and metric definition exist.
3. Enforce strict database and calculation partitioning between `CONSOLIDATED` and `STANDALONE` figures.

## Alternatives Considered
- **Broad 15+ Ratio Suite in `v0.1`:** Cut during founder scope review to deliver one reliable, thoroughly verified vertical slice by 24–25 December 2026.
- **Treating EBITDA as a Uniform Statutory Field:** Rejected because Ind AS Schedule III does not mandate a uniform face EBITDA line across companies.

## Consequences
- **Positive:** High accounting fidelity across Infosys and Larsen & Toubro, zero LLM arithmetic errors, and transparent formula traceability.
- **Trade-offs:** Balance-sheet and cash-flow ratios are deferred to post-submission iterations.
