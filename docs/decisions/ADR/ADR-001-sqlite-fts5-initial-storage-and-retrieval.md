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
- **Trade-offs:** Single-writer concurrency limit (acceptable for single-user / single-worker deployment) and lexical-first retrieval requiring clear term matching.

---

## Amendment — FA-3 / Schema v5 (2026-12-18)
- **Status:** Accepted Architecture Amendment (Schema v5 implemented; production database migration awaits separate founder authorisation)
- **Summary of Amendment:**
  1. Expand the SQLite storage model to **14 physical `STRICT` relational tables + 1 `FTS5` virtual table** (`schema.sql` / `user_version = 5`), preserving all `BL-02.1`–`BL-05.1` evidence and provenance invariants while adding `users`, `sessions`, `processing_jobs`, `app_settings`, and `change_events`.
  2. Enforce mandatory connection initialization settings via `open_connection()`: `PRAGMA foreign_keys = ON`, `PRAGMA recursive_triggers = ON`, `PRAGMA busy_timeout = 10000`, `PRAGMA journal_mode = WAL` (file-backed DBs), and `PRAGMA synchronous = NORMAL`—verified by read-back and fail-safe connection closing (`DatabaseConfigurationError`).
  3. Separate `formula_lineage_id`, `formula_version`, and `calc_revision` on `calculated_metrics`, govern `ACTIVE` / `SUPERSEDED` / `RETIRED` calculation lifecycles via composite deferred semantic supersession FKs (`comparison_period_key`) and Triggers `T1`–`T11` (blocking `INSERT OR REPLACE` / `REPLACE INTO` / `UPDATE OR REPLACE`), and retire `DETERMINISTIC_FALLBACK` / `COMPLETED_DETERMINISTIC_FALLBACK` statuses (FA-4).
  4. Require WAL-safe online backups via `sqlite3.Connection.backup()` (`backend/app/db/backup.py`) verified with `PRAGMA integrity_check` and `PRAGMA foreign_key_check` before on-disk `v4 -> v5` migrations, alongside a persistent `system.change_events_watermark` setting and `change_events` replay / `resync_required` detection for multi-device synchronization under single-worker write serialization.
