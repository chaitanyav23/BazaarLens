# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Authenticated PDF byte-range serving and PyMuPDF highlighted page-rendering endpoints (G-1)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pymupdf
from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import FileResponse

from app.api.deps import api_error, get_app_settings, get_db_conn, require_authenticated_session
from app.api.queries import get_source_document
from app.core.config import Settings

router = APIRouter(prefix="/documents", tags=["documents"])


def _resolve_verified_pdf_path(
    conn: sqlite3.Connection,
    settings: Settings,
    document_id: str,
) -> tuple[dict[str, Any], Path]:
    doc = get_source_document(conn, document_id)
    if doc is None:
        raise api_error(
            status.HTTP_404_NOT_FOUND,
            "DOCUMENT_NOT_FOUND",
            f"Document {document_id!r} not found.",
        )

    corpus_root = settings.corpus_dir.resolve()
    raw_rel = Path(str(doc["storage_rel_path"]))
    if raw_rel.is_absolute():
        candidate = raw_rel.resolve()
    else:
        repo_root = settings.app_root.resolve()
        c1 = (corpus_root / raw_rel).resolve()
        c2 = (repo_root / raw_rel).resolve()
        # Prefer repo-root-relative path when it matches the corpus layout (e.g. data/processed/corpus/...)
        c1_in = c1.is_relative_to(corpus_root)
        c2_in = c2.is_relative_to(corpus_root)
        if c2_in and c2.is_file():
            candidate = c2
        elif c1_in and c1.is_file():
            candidate = c1
        elif c2_in:
            candidate = c2
        elif c1_in:
            candidate = c1
        else:
            candidate = c1

    try:
        candidate.relative_to(corpus_root)
    except ValueError as exc:
        raise api_error(
            status.HTTP_403_FORBIDDEN,
            "DOCUMENT_PATH_FORBIDDEN",
            "Requested document path escapes configured corpus directory.",
        ) from exc

    if candidate.suffix.lower() != ".pdf":
        raise api_error(
            status.HTTP_403_FORBIDDEN,
            "DOCUMENT_TYPE_FORBIDDEN",
            "Only PDF disclosure documents may be served.",
        )

    if not candidate.is_file():
        raise api_error(
            status.HTTP_404_NOT_FOUND,
            "DOCUMENT_FILE_MISSING",
            f"Source PDF file for document {document_id!r} is unavailable.",
        )
    return doc, candidate


def _parse_bbox_query(raw_bbox: str | None) -> tuple[float, float, float, float] | None:
    if not raw_bbox or not raw_bbox.strip():
        return None
    parts = [p.strip() for p in raw_bbox.split(",")]
    if len(parts) != 4:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_BBOX",
            "bbox query parameter must contain exactly 4 comma-separated floats: x0,y0,x1,y1.",
        )
    try:
        x0, y0, x1, y1 = (float(p) for p in parts)
    except ValueError as exc:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_BBOX",
            "bbox coordinates must be valid numeric values.",
        ) from exc
    if x1 <= x0 or y1 <= y0:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_BBOX",
            "bbox must satisfy x1 > x0 and y1 > y0.",
        )
    return (x0, y0, x1, y1)


@router.get("/{document_id}/pdf")
def serve_document_pdf(
    document_id: str,
    settings: Settings = Depends(get_app_settings),
    conn: sqlite3.Connection = Depends(get_db_conn),
    _session: dict[str, Any] = Depends(require_authenticated_session),
) -> FileResponse:
    doc, pdf_path = _resolve_verified_pdf_path(conn, settings, document_id)
    safe_name = Path(str(doc["original_filename"])).name.replace('"', "")
    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{safe_name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
        },
    )


@router.get("/{document_id}/pages/{page_number}/render")
def render_document_page_png(
    document_id: str,
    page_number: int,
    bbox: str | None = Query(default=None),
    scale: float = Query(default=1.6, ge=0.75, le=2.5),
    settings: Settings = Depends(get_app_settings),
    conn: sqlite3.Connection = Depends(get_db_conn),
    _session: dict[str, Any] = Depends(require_authenticated_session),
) -> Response:
    doc_meta, pdf_path = _resolve_verified_pdf_path(conn, settings, document_id)
    page_count = int(doc_meta["page_count"])
    if page_number < 1 or page_number > page_count:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_PAGE_NUMBER",
            f"page_number must be between 1 and {page_count}; got {page_number}.",
        )
    parsed_bbox = _parse_bbox_query(bbox)

    pdf = pymupdf.open(pdf_path)
    try:
        if page_number > len(pdf):
            raise api_error(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_PAGE_NUMBER",
                f"PDF contains only {len(pdf)} pages.",
            )
        page = pdf[page_number - 1]
        if parsed_bbox is not None:
            rect = pymupdf.Rect(*parsed_bbox)
            page_rect = page.rect
            clipped = rect & page_rect
            if not clipped.is_empty:
                shape = page.new_shape()
                shape.draw_rect(clipped)
                shape.finish(
                    color=(0.85, 0.35, 0.0),
                    fill=(1.0, 0.85, 0.25),
                    fill_opacity=0.28,
                    width=1.8,
                )
                shape.commit()

        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        png_bytes = pix.tobytes("png")
    finally:
        pdf.close()

    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
        },
    )
