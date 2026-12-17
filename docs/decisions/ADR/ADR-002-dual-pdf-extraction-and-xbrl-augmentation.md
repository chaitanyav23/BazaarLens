# ADR-002: Primary Dual-Engine PDF Extraction and Scanned-PDF Quarantine

- **Status:** Accepted
- **Date:** 2026-12-17
- **Related Documents:** [architecture.md](../../architecture/architecture.md) · [ADR-008](./ADR-008-opportunistic-xbrl-and-multi-provider-failover.md)

## Context
Primary quarterly financial results, investor presentations, and selected annual report sections are distributed as PDFs. Digital vector PDFs allow exact text and coordinate extraction, whereas scanned image PDFs require OCR and risk silent numeric corruption.

## Decision
1. Use **`PyMuPDF` (`fitz`)** for fast pre-flight page character-density triage, slide/commentary block extraction, and coordinate metadata.
2. Use **`pdfplumber`** as the primary financial table extractor on target statement pages, capturing verbatim labels, raw cell text, page numbers, and bounding boxes where available.
3. **Detect and quarantine scanned/image-only PDFs** (`ingestion_status = 'FLAGGED_SCANNED'`) during ingestion in `v0.1`. Do not bundle OCR dependencies into the initial prototype.
4. Keep opportunistic NSE/BSE XBRL parsing as `P1` (**Deferred** per [ADR-008](./ADR-008-opportunistic-xbrl-and-multi-provider-failover.md)); PDF extraction remains the primary path.

## Alternatives Considered
- **Bundling Heavy OCR (`Tesseract` / `PaddleOCR` / Deep Layout Models) in `v0.1`:** Deferred due to install weight, slow CPU runtime, and numeric digit-error risk without manual review tooling.
- **Vision-LLM-Only Table Extraction:** Rejected as primary parser due to cost, latency, and lack of deterministic coordinate grounding.

## Consequences
- **Positive:** Lightweight CPU-only local setup, honest quarantine of unreadable scanned files, and direct page/coordinate support for the PDF Evidence Drawer.
- **Trade-offs:** Requires digital-text primary PDFs for the `v0.1` showcase corpus (enforced by the provisional corpus check gate).
