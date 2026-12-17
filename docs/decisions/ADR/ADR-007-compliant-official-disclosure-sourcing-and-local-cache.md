# ADR-007: Two-Company Official Disclosure Corpus, Proprietary Licensing, and Clean-Room Governance

- **Status:** Accepted
- **Date:** 2026-12-17
- **Related Documents:** [PRD.md](../../product/PRD.md) · [scope-and-exclusions.md](../../product/scope-and-exclusions.md)

## Context
A trustworthy December prototype requires real primary disclosures from Indian listed companies without fragile live scraping, WAF/CAPTCHA circumvention, copyright redistribution issues, or scope overreach across too many companies.

## Decision
1. **Two-Company Provisional Cohort:** Scope the `v0.1` showcase corpus to **Infosys Limited** (IT exporter) and **Larsen & Toubro Limited** (industrial conglomerate), restricted to Quarterly Financial Results, Investor Presentations, and essential Annual Report sections.
2. **No Silent Substitution Rule:** Treat both companies as **provisional** until primary digital PDF availability is verified. If a clean, readable digital disclosure set cannot be established for either company, report the blocker to the founder rather than silently substituting another company.
3. **Compliant Official Sourcing:** Obtain documents exclusively from official NSE, BSE, or Company IR disclosures (plus manual local file upload support), keeping raw PDFs in gitignored local storage referenced by a SHA-256 metadata manifest.
4. **Proprietary Licensing:** Adopt **All Rights Reserved** for the initial prototype; do not add an open-source licence.
5. **Independence & Clean-Room Governance:** Maintain an independent specification and codebase; do not reuse confidential ENAM information, unauthorised proprietary material, or unconfirmed prior repositories/assets (including `FINN`), while permitting standard open-source frameworks and public documentation.

## Alternatives Considered
- **Four-Company Cohort in `v0.1`:** Reduced to two companies during founder review to double quality and depth within the 24–25 December 2026 window.
- **Open-Source Repository Licence at Prototype Stage:** Rejected by founder decision in favour of *All Rights Reserved*.

## Consequences
- **Positive:** Realistic annotation and verification workload for a solo builder, strong architectural contrast between IT services and industrial conglomerate disclosures, and clear IP/compliance posture.
- **Trade-offs:** Narrower sector breadth in `v0.1`, which is explicitly communicated as a prototype boundary.
