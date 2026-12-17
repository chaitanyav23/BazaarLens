# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Minimal FastAPI application entry point for BL-02 scaffold.

Extraction, metric engine, and LLM synthesis endpoints are intentionally
deferred to BL-03 through BL-05.
"""

from __future__ import annotations

from fastapi import FastAPI

from app import __version__

app = FastAPI(
    title="Bazaar Lens Prototype API",
    version=__version__,
    description=(
        "Evidence-first document intelligence and factual equity research support "
        "for Indian listed corporations (Proprietary Prototype — All Rights Reserved)."
    ),
)


@app.get("/api/v1/health")
def health_check() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "bazaar-lens-backend",
        "version": __version__,
        "milestone": "BL-02.1",
    }
