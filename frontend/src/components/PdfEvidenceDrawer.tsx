// Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"use client";

import { useEffect, useState } from "react";
import { ApiClientError, fetchAuthenticatedBlobUrl } from "@/lib/api";
import type { PdfReference } from "@/lib/types";

interface PdfEvidenceDrawerProps {
  evidence: PdfReference | null;
  onClose: () => void;
}

export function PdfEvidenceDrawer({ evidence, onClose }: PdfEvidenceDrawerProps) {
  const [pageNumber, setPageNumber] = useState(1);
  const [mode, setMode] = useState<"rendered" | "pdf">("rendered");
  const [showHighlight, setShowHighlight] = useState(true);
  const [imageUrl, setImageUrl] = useState<string | null>(null);
  const [pdfBlobUrl, setPdfBlobUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!evidence) return;
    setPageNumber(evidence.page_number);
    setMode("rendered");
    setShowHighlight(Boolean(evidence.bbox));
    setImageUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return null;
    });
    setPdfBlobUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return null;
    });
    setError(null);
  }, [evidence]);

  useEffect(() => {
    if (!evidence || mode !== "rendered") return;
    let active = true;
    const isCitedPage = pageNumber === evidence.page_number;
    const bboxParam =
      showHighlight && isCitedPage && evidence.bbox
        ? `?bbox=${encodeURIComponent(evidence.bbox.map((v) => v.toFixed(2)).join(","))}`
        : "";
    const path = `/api/v1/documents/${encodeURIComponent(evidence.document_id)}/pages/${pageNumber}/render${bboxParam}`;

    setLoading(true);
    setError(null);
    fetchAuthenticatedBlobUrl(path)
      .then((url) => {
        if (!active) {
          URL.revokeObjectURL(url);
          return;
        }
        setImageUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev);
          return url;
        });
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof ApiClientError ? err.message : "Failed to render PDF page.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [evidence, mode, pageNumber, showHighlight]);

  useEffect(() => {
    if (!evidence || mode !== "pdf" || pdfBlobUrl) return;
    let active = true;
    const path = `/api/v1/documents/${encodeURIComponent(evidence.document_id)}/pdf`;
    setLoading(true);
    setError(null);
    fetchAuthenticatedBlobUrl(path)
      .then((url) => {
        if (!active) {
          URL.revokeObjectURL(url);
          return;
        }
        setPdfBlobUrl(url);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof ApiClientError ? err.message : "Failed to load original PDF.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [evidence, mode, pdfBlobUrl]);

  useEffect(() => {
    return () => {
      if (imageUrl) URL.revokeObjectURL(imageUrl);
      if (pdfBlobUrl) URL.revokeObjectURL(pdfBlobUrl);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!evidence) return null;

  return (
    <div className="drawer-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-label="PDF Evidence Inspector">
      <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-header">
          <div style={{ minWidth: 0 }}>
            <div style={{ fontSize: "0.72rem", textTransform: "uppercase", letterSpacing: "0.03em", color: "var(--text-muted)", fontWeight: 700 }}>
              Original Filing Evidence Inspector (PyMuPDF Server Render)
            </div>
            <h2 style={{ margin: "0.2rem 0", fontSize: "1rem", overflowWrap: "anywhere" }}>
              {evidence.original_filename}
            </h2>
            <div style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>
              {evidence.label} · Page {pageNumber} of {evidence.page_count}
              {evidence.section_role ? ` · ${evidence.section_role}` : ""}
            </div>
          </div>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
        </div>

        <div className="drawer-body">
          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem", alignItems: "center", justifyContent: "space-between" }}>
            <div style={{ display: "flex", gap: "0.35rem" }}>
              <button
                type="button"
                className={`btn ${mode === "rendered" ? "btn-primary" : "btn-secondary"}`}
                onClick={() => setMode("rendered")}
              >
                Highlighted Page
              </button>
              <button
                type="button"
                className={`btn ${mode === "pdf" ? "btn-primary" : "btn-secondary"}`}
                onClick={() => setMode("pdf")}
              >
                Original PDF
              </button>
            </div>

            <div style={{ display: "flex", gap: "0.35rem", alignItems: "center" }}>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={pageNumber <= 1}
                onClick={() => setPageNumber((p) => Math.max(1, p - 1))}
              >
                Prev
              </button>
              <span style={{ fontSize: "0.8rem", minWidth: "68px", textAlign: "center" }}>
                p.{pageNumber}/{evidence.page_count}
              </span>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={pageNumber >= evidence.page_count}
                onClick={() => setPageNumber((p) => Math.min(evidence.page_count, p + 1))}
              >
                Next
              </button>
              {pageNumber !== evidence.page_number && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setPageNumber(evidence.page_number)}
                >
                  Jump to p.{evidence.page_number}
                </button>
              )}
            </div>
          </div>

          {mode === "rendered" && evidence.bbox && pageNumber === evidence.page_number && (
            <label style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem", fontSize: "0.8rem", color: "var(--text-muted)" }}>
              <input
                type="checkbox"
                checked={showHighlight}
                onChange={(e) => setShowHighlight(e.target.checked)}
              />
              Show extracted evidence bounding-box highlight
            </label>
          )}

          {evidence.verbatim_quote && (
            <div style={{ background: "#fffbeb", border: "1px solid #fcd34d", borderRadius: "6px", padding: "0.6rem 0.75rem", fontSize: "0.8rem" }}>
              <strong>Extracted verbatim quote (p.{evidence.page_number}):</strong>{" "}
              <span style={{ whiteSpace: "pre-wrap" }}>{evidence.verbatim_quote}</span>
            </div>
          )}

          {error && (
            <div className="banner banner-err" role="alert">
              {error}
            </div>
          )}

          {loading && (
            <div className="banner banner-info">Loading filing page {pageNumber}…</div>
          )}

          {mode === "rendered" && imageUrl && !loading && (
            <div style={{ border: "1px solid var(--border-strong)", borderRadius: "6px", overflow: "auto", background: "#e2e8f0" }}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={imageUrl}
                alt={`Rendered page ${pageNumber} of ${evidence.original_filename}`}
                style={{ display: "block", width: "100%", height: "auto" }}
              />
            </div>
          )}

          {mode === "pdf" && pdfBlobUrl && !loading && (
            <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
              <div style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>
                Viewing unaltered original PDF.{" "}
                <a href={`${pdfBlobUrl}#page=${pageNumber}`} target="_blank" rel="noopener noreferrer">
                  Open in new tab
                </a>
              </div>
              <iframe
                title={`Original PDF ${evidence.original_filename}`}
                src={`${pdfBlobUrl}#page=${pageNumber}`}
                style={{ width: "100%", height: "68vh", border: "1px solid var(--border-strong)", borderRadius: "6px" }}
              />
            </div>
          )}

          <div style={{ fontSize: "0.75rem", color: "var(--text-muted)", borderTop: "1px solid var(--border)", paddingTop: "0.6rem" }}>
            Source: {evidence.source_organisation || "Official disclosure"}
            {evidence.published_at ? ` · Published: ${evidence.published_at}` : ""}
            {evidence.source_url && (
              <>
                {" · "}
                <a href={evidence.source_url} target="_blank" rel="noopener noreferrer">
                  Official URL
                </a>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
