# ADR-001: Minimal SQLite (`WAL` + `STRICT`) and `FTS5` Storage and Retrieval

- **Status:** Accepted
- **Date:** 2026-12-17
- **Related Documents:** [evidence-model.md](../../data/evidence-model.md) · [architecture.md](../../architecture/architecture.md)

## Context
The December 2026 solo-builder prototype requires strict relational provenance between primary disclosures, extracted financial figures, deterministic calculations, and generated brief claims, plus text search over investor presentations and financial notes—with zero paid runtime infrastructure.

## Decision
1. Use **SQLite** (`PRAGMA journal_mode = WAL`, `PRAGMA foreign_keys = ON`, `STRICT` tables) implementing **only the minimum 9 physical relational tables + 1 `FTS5` virtual table** required for the primary prototype workflow.
2. Index `evidence_spans` directly via an external-content **SQLite `FTS5`** virtual table (`evidence_spans_fts`) rather than maintaining duplicate chunk tables.
3. Exclude vector databases and embedding pipelines unless evaluation against the prototype gold dataset demonstrates a concrete lexical retrieval failure that cannot be solved via scoped SQL + `FTS5`.

## Alternatives Considered
- **Managed Cloud PostgreSQL + Vector DB SaaS:** Rejected due to paid infrastructure risk, external latency, and operational overhead unnecessary for a two-company prototype.
- **11+ Table Enterprise Schema Upfront:** Simplified after founder review to keep solo-builder implementation achievable by 24–25 December 2026.

## Consequences
- **Positive:** Zero cloud cost, fast local queries, enforced relational provenance, and minimal ORM/repository boilerplate.
- **Trade-offs:** Single-writer concurrency limit (acceptable for single-user prototype) and lexical-first retrieval requiring clear term matching.
