# Bazaar Lens
## Evidence-First Intelligence for India's Capital Markets

**Product Proposal | Young Builders' Program 2.0**

**Product stage:** Active prototype (`BL-01` through `BL-03` completed & accepted; `BL-04` next pending authorisation — see [docs/README.md](./docs/README.md) and [Implementation Backlog](./docs/product/implementation-backlog.md))
**Founder structure:** Individual builder
**Initial market:** Indian public equities
**Primary domain:** AI in Financial Services, WealthTech and Capital Markets

---

## 1. Executive Summary

Bazaar Lens is an AI-powered equity research platform designed to make company research more accessible, structured and verifiable for participants in India's public markets.

It addresses the fragmentation of corporate disclosures, financial statements, investor presentations and management commentary by bringing these sources into a unified research workflow.

Combining document intelligence, financial data extraction, information retrieval and agentic AI, Bazaar Lens identifies material developments, compares management narratives with reported financial performance, and generates structured company research briefs.

Its defining principle is evidence-first intelligence: every important factual insight should be traceable to its original source, with verified facts, calculated metrics, AI-generated interpretations and unresolved uncertainties clearly distinguished.

## 2. Problem Statement

Indian equity research requires investors to navigate multiple disconnected information sources, including stock exchange announcements, annual reports, quarterly results, investor presentations and earnings-call transcripts.

Retail investors and independent researchers must manually collect, interpret, compare and verify this information to understand a company's financial position and material developments.

This process is time-consuming and creates information overload. Existing financial platforms, data aggregators, brokerage reports and AI summarisation tools offer partial solutions, but information often remains fragmented and generated interpretations may lack sufficient financial context or source-level traceability.

Consequently, users struggle to develop a coherent, independently verifiable understanding of listed companies.

## 3. Proposed Solution

Bazaar Lens provides a unified research workspace for Indian listed companies.

Users select a company, access relevant corporate documents and generate structured research briefs. The platform extracts financial information, identifies material developments, compares management commentary against reported performance and presents findings with references to their underlying evidence.

The platform is intended to assist research and interpretation, not to replace investor judgement or provide guaranteed investment outcomes.

## 4. Target Users

**Primary users**
- Retail investors actively researching listed companies.
- Independent equity researchers.
- Financial enthusiasts seeking structured company analysis.

**Potential future users**
- Research analysts.
- Financial advisory and wealth-management organisations.
- Investment research teams.

## 5. Core Product Capabilities

### A. Disclosure Intelligence
Discover and organise corporate announcements, filings and material developments.

### B. Financial Document Intelligence
Extract financial metrics, reporting periods, tables and relevant information from corporate documents.

### C. Company Research Workspace
Bring financial statements, quarterly performance, investor presentations and management commentary together.

### D. Narrative-versus-Numbers Analysis
Compare management statements with reported financial results and identify supported, inconsistent or insufficiently evidenced claims.

### E. Evidence and Provenance
Link important insights to original documents, pages, reporting periods and extracted information.

### F. Agentic Research Workflow
Execute structured research tasks involving document discovery, retrieval, comparison, calculation and report generation.

## 6. Product Differentiation

Bazaar Lens is not intended to be another stock dashboard or generic financial chatbot.

Its differentiation rests on:

1. Evidence-first generation: factual claims retain traceable source references.
2. Financial context: management commentary is examined alongside reported financial performance.
3. Explicit uncertainty: the platform distinguishes verified facts from interpretations and missing evidence.
4. Structured research: a repeatable workflow replaces fragmented manual investigation.
5. Human verification: users can inspect the evidence behind generated findings.

## 7. Technology Approach

The proposed architecture includes:

- Next.js and TypeScript for the web application.
- FastAPI and Python for backend services.
- SQLite for initial structured storage and full-text retrieval.
- PyMuPDF and pdfplumber for document processing.
- Deterministic financial calculations and validation.
- Retrieval-based research over source documents.
- Model-agnostic LLM integration for interpretation and synthesis.
- Bounded agentic workflows for structured research tasks.

The system will prioritise source provenance, reproducibility, data validation and responsible AI use.

## 8. Initial Prototype Scope

The first prototype will support a limited set of Indian listed companies and a carefully selected collection of primary corporate documents.

It will demonstrate:

1. Company selection.
2. Document ingestion and discovery.
3. Financial information extraction.
4. Historical financial comparison.
5. Management narrative analysis.
6. Evidence-linked research brief generation.
7. Source inspection and uncertainty reporting.

Broad market coverage, automated trading, personalised investment recommendations and portfolio management are outside the initial prototype scope.

## 9. Expected Impact

Bazaar Lens aims to reduce the time and effort required for company research, improve access to structured corporate information and make financial analysis more transparent.

For retail investors, it can simplify the investigation of listed companies. For independent researchers, it can reduce repetitive document collection and verification work.

Its longer-term objective is to make rigorous, evidence-backed equity research more accessible through responsible AI.

## 10. Development Roadmap

**Phase 1 — Product foundation:** Problem validation, user journeys, architecture and evidence model.

**Phase 2 — Document intelligence:** Source discovery, PDF processing, financial extraction and provenance.

**Phase 3 — Research intelligence:** Financial comparison, management commentary analysis and evidence-grounded synthesis.

**Phase 4 — Product prototype:** Integrated research workspace and report generation.

**Phase 5 — Validation:** Accuracy evaluation, user feedback, reliability testing and product refinement.

## 11. Success Criteria

The prototype will be evaluated on:

- Accuracy of extracted financial figures.
- Correctness of reporting periods, units and source references.
- Traceability of generated factual claims.
- Quality of narrative-versus-numbers comparisons.
- Ability to identify insufficient or contradictory evidence.
- Reduction in manual research effort.
- Usability and reproducibility of the research workflow.

## 12. Long-Term Vision

Bazaar Lens aims to become an evidence-first intelligence layer for Indian capital markets, enabling users to move from fragmented corporate information to structured, explainable and independently verifiable research.

**The central principle: Every important insight should be explainable, traceable and open to verification.**


## 13. Initial repository structure decided

```text
BazaarLens/
│
├── README.md
├── LICENSE                 # Decide before publishing
├── .gitignore
├── .env.example
├── .python-version
│
├── docs/
│   ├── proposal/
│   │   └── product-proposal.md
│   ├── product/
│   │   ├── PRD.md
│   │   ├── user-journeys.md
│   │   └── scope-and-exclusions.md
│   ├── architecture/
│   │   └── architecture.md
│   ├── data/
│   │   └── evidence-model.md
│   ├── evaluation/
│   │   └── evaluation-plan.md
│   └── decisions/
│       └── ADR/
│
├── frontend/
│
├── backend/
│
├── data/
│   ├── samples/
│   └── processed/
│
├── tests/
│   ├── unit/
│   ├── integration/
│   └── evaluation/
│
└── scripts/
