# ADR-006: Thin Model-Agnostic LLM Interface (Single Initial Provider) and Post-Verifier

- **Status:** Accepted
- **Date:** 2026-12-17
- **Related Documents:** [architecture.md](../../architecture/architecture.md) · [ADR-008](./ADR-008-opportunistic-xbrl-and-multi-provider-failover.md)

## Context
Narrative-vs-Numbers synthesis requires structured LLM generation without hard-coding vendor SDK calls throughout domain services, yet building and testing multiple LLM adapters and failover infrastructure before 24–25 December 2026 adds unnecessary solo-builder scope.

## Decision
1. Define a **thin model-agnostic Python interface** (`LLMProvider.generate_structured(...)`) in the backend so domain logic remains decoupled from any specific vendor SDK.
2. Implement **only one configured LLM provider adapter** in `v0.1`. Exact provider and model selection remains an explicit **Founder Decision** following credential, quota, and availability verification.
3. Defer secondary provider adapters and automated multi-provider fallback infrastructure ([ADR-008](./ADR-008-opportunistic-xbrl-and-multi-provider-failover.md)).
4. Do not pre-train or fine-tune models.
5. Gate all LLM outputs through a deterministic Python post-verifier checking anchor ID existence, inline numeric consistency against `financial_facts` / `calculated_metrics`, and absence of personalised investment advice or trade recommendations.

## Alternatives Considered
- **Multi-Provider Adapter Suite + Automated Failover Router in `v0.1`:** Deferred after founder review to keep focus on the single vertical slice.
- **Direct Vendor SDK Calls Scattered Across Services:** Rejected because a ~50-line protocol interface preserves clean separation at negligible effort.

## Consequences
- **Positive:** Minimal implementation effort while avoiding vendor lock-in and enforcing programmatic verification on generated claims.
- **Trade-offs:** Live brief synthesis during demo depends on the single configured provider (mitigated by persisting verified `research_runs` in SQLite and keeping financial tables/PDF viewer operational offline).
