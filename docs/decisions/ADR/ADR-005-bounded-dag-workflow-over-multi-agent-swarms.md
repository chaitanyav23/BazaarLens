# ADR-005: Simple Sequential Bounded Workflow over Multi-Agent Orchestration

- **Status:** Accepted
- **Date:** 2026-12-17
- **Related Documents:** [architecture.md](../../architecture/architecture.md)

## Context
The prototype must execute an 8-step research flow from company and document selection through extraction, normalisation, deterministic comparison, narrative comparison, brief generation, and PDF inspection within a tight solo-builder schedule.

## Decision
Implement the research workflow as a **direct, sequential Python pipeline service** with typed Pydantic inputs/outputs and persisted SQLite records—without autonomous multi-agent swarms, conversational agent loops, or heavy workflow-engine frameworks.

## Alternatives Considered
- **Autonomous Multi-Agent Frameworks (e.g., CrewAI / AutoGen):** Rejected due to token overhead, latency, non-determinism, provenance loss across agent chat turns, and unnecessary complexity.
- **Distributed Queue / Event-Driven Orchestration:** Rejected as over-engineering for a two-company local prototype.

## Consequences
- **Positive:** Easy to debug, fast to implement by a solo builder, predictable execution cost, and straightforward step-by-step testing.
- **Trade-offs:** Synchronous/single-process execution is designed for small curated document batches rather than high-concurrency batch ingestion.
