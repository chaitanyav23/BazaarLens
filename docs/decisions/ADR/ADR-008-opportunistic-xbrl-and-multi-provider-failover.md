# ADR-008: Deferral of Opportunistic XBRL, Multi-Provider Failover, OCR, and BFSI Templates

- **Status:** Deferred
- **Date:** 2026-12-17
- **Related Documents:** [scope-and-exclusions.md](../../product/scope-and-exclusions.md) · [implementation-backlog.md](../../product/implementation-backlog.md)

## Context
Several valuable capabilities—opportunistic NSE/BSE Ind AS XBRL XML parsing, multi-provider LLM adapters with automated fallback, OCR for scanned image PDFs, earnings-call transcript ingestion, and Banking/NBFC financial statement templates—compete directly with delivering one end-to-end verified vertical slice by 24–25 December 2026.

## Decision
Mark the following items **Deferred** (`P1` / post-submission iterations) until the core 2-company PDF vertical slice passes acceptance tests:
1. **Opportunistic NSE/BSE Ind AS XBRL Parsing (`P1`):** Deferred until `PyMuPDF` + `pdfplumber` PDF extraction and page-level provenance UI are complete.
2. **Additional LLM Provider Adapters & Automated Failover:** Deferred behind the thin `LLMProvider` interface ([ADR-006](./ADR-006-model-agnostic-llm-gateway-and-post-verifier.md)).
3. **Scanned-PDF OCR Pipeline:** Deferred; `v0.1` detects and quarantines scanned PDFs ([ADR-002](./ADR-002-dual-pdf-extraction-and-xbrl-augmentation.md)).
4. **Banking & NBFC (Schedule III Division III) Templates:** Deferred; `v0.1` supports non-BFSI corporations ([ADR-003](./ADR-003-deterministic-decimal-financial-engine.md)).
5. **Vector / Embedding Search:** Deferred unless measured retrieval evaluation on the gold dataset demonstrates an FTS5 limitation ([ADR-001](./ADR-001-sqlite-fts5-initial-storage-and-retrieval.md)).

## Alternatives Considered
- **Including XBRL, Multi-Provider Failover, and 4 Companies in Critical Path:** Rejected because a ~19.5 builder-day scope cannot safely be completed by one builder between 17 December and 24–25 December 2026 without sacrificing reliability.

## Consequences
- **Positive:** Protects the 24–25 December 2026 application deadline by cutting ~13 builder-days of non-essential breadth while keeping clean extension points.
- **Trade-offs:** Scanned filings and BFSI tickers remain unsupported in `v0.1`.
