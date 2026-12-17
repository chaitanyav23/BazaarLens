# Bazaar Lens — Architecture Decision Records (ADR Index)

This directory records architectural decisions for the Bazaar Lens prototype (`v0.1`). Each ADR carries one of four formal statuses: `Accepted`, `Proposed`, `Deferred`, or `Superseded`.

| ADR ID | Title | Status | Summary |
| :--- | :--- | :---: | :--- |
| [ADR-001](./ADR-001-sqlite-fts5-initial-storage-and-retrieval.md) | Minimal SQLite (`WAL` + `STRICT`) and `FTS5` Storage & Retrieval | **Accepted** | Implement only the minimal 9 physical relational tables + 1 `FTS5` virtual table; exclude vector DBs unless justified by a measured retrieval limitation. |
| [ADR-002](./ADR-002-dual-pdf-extraction-and-xbrl-augmentation.md) | Primary Dual-Engine PDF Extraction & Scanned-PDF Quarantine | **Accepted** | Use `PyMuPDF` + `pdfplumber` on digital PDFs; detect and quarantine scanned/image-only PDFs (`FLAGGED_SCANNED`) in `v0.1`. |
| [ADR-003](./ADR-003-deterministic-decimal-financial-engine.md) | Scoped 5-Metric `Decimal` Engine & Operating-Profit Definition Preservation | **Accepted** | Compute the 5 non-BFSI core metrics in Python `Decimal`; never assume EBITDA is uniformly disclosed; distinguish reported facts from derived calculations. |
| [ADR-004](./ADR-004-immutable-provenance-and-epistemic-taxonomy.md) | Schema-Enforced Provenance Links & Four-Tier Epistemic Taxonomy | **Accepted** | Preserve `VERIFIED_FACT`, `CALCULATED_METRIC`, `MODEL_INTERPRETATION`, and `UNRESOLVED_UNCERTAINTY` backed by `ON DELETE RESTRICT` foreign keys. |
| [ADR-005](./ADR-005-bounded-dag-workflow-over-multi-agent-swarms.md) | Simple Sequential Bounded Workflow over Multi-Agent Orchestration | **Accepted** | Execute the 8-step research flow as a direct sequential Python service with zero autonomous multi-agent swarms or orchestration bloat. |
| [ADR-006](./ADR-006-model-agnostic-llm-gateway-and-post-verifier.md) | Thin Model-Agnostic Interface (Single Initial Provider) & Post-Verifier | **Accepted** | Retain a thin `LLMProvider` interface implementing **one** configured provider initially (vendor selection pending founder decision) + deterministic post-verifier. |
| [ADR-007](./ADR-007-compliant-official-disclosure-sourcing-and-local-cache.md) | Two-Company Official Disclosure Corpus & Proprietary Licensing | **Accepted** | Scope `v0.1` to Infosys and L&T (provisional pending digital PDF check; no silent substitution) under an *All Rights Reserved* proprietary posture. |
| [ADR-008](./ADR-008-opportunistic-xbrl-and-multi-provider-failover.md) | Opportunistic XBRL Parsing, Multi-Provider Failover, OCR & BFSI Templates | **Deferred** | Defer `P1` XBRL parsing, secondary LLM adapters/failover, scanned-PDF OCR, and Banking/NBFC templates past the 24–25 Dec 2026 submission slice. |
