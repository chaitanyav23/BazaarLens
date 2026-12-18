# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Reproducible CLI runner executing BL-03 ingestion + BL-04 calculation engine for Infosys."""

from __future__ import annotations

import json
from pathlib import Path

from app.core.config import load_settings
from app.db.connection import init_schema, open_connection
from app.engine.service import run_financial_engine_for_company
from app.extraction.pipeline import run_infosys_bl03_pipeline
from app.ingestion.manifest import INFOSYS_COMPANY_ID


def run_infosys_bl03_to_bl04(
    *,
    repo_root: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, object]:
    """Initialize SQLite DB, run idempotent BL-03 extraction, then persist BL-04 calculations."""
    root = (repo_root or Path(__file__).resolve().parents[3]).resolve()
    settings = load_settings(root)
    target_db = (db_path or settings.sqlite_db_path).resolve()

    conn = open_connection(target_db)
    try:
        init_schema(conn)
        bl03_report = run_infosys_bl03_pipeline(
            conn,
            root,
            root / "data" / "samples" / "manifest.json",
        )
        bl04_summary = run_financial_engine_for_company(conn, company_id=INFOSYS_COMPANY_ID)
        return {
            "db_path": str(target_db),
            "company_id": INFOSYS_COMPANY_ID,
            "bl03_documents_processed": bl03_report.documents_processed,
            "bl03_documents_quarantined": bl03_report.documents_quarantined,
            "bl03_documents_skipped_duplicate": bl03_report.documents_skipped_duplicate,
            "bl03_persisted_spans": int(
                conn.execute("SELECT COUNT(*) FROM evidence_spans").fetchone()[0]
            ),
            "bl03_persisted_facts": int(
                conn.execute("SELECT COUNT(*) FROM financial_facts").fetchone()[0]
            ),
            "bl04_periods_evaluated": bl04_summary.periods_evaluated,
            "bl04_metrics_total": len(bl04_summary.calculated_metrics),
            "bl04_metrics_computed": bl04_summary.metrics_computed,
            "bl04_metrics_abstained": bl04_summary.metrics_abstained,
            "bl04_metrics_by_status": bl04_summary.metrics_by_status,
        }
    finally:
        conn.close()


def main() -> None:
    payload = run_infosys_bl03_to_bl04()
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
