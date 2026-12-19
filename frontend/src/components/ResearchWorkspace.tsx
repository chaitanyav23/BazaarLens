// Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  ApiClientError,
  createResearchRun,
  ensureCsrfToken,
  fetchCompanies,
  fetchDocuments,
  fetchMe,
  fetchResearchRunDetail,
  fetchResearchRuns,
  logout,
} from "@/lib/api";
import type {
  AuthUser,
  CompanySummary,
  ExecutionMode,
  PdfReference,
  ReportingBasis,
  ResearchRunDetail,
  ResearchRunSummaryItem,
  SourceDocumentSummary,
} from "@/lib/types";
import { LoginForm } from "./LoginForm";
import { PdfEvidenceDrawer } from "./PdfEvidenceDrawer";
import { ResearchBriefView } from "./ResearchBriefView";

export function ResearchWorkspace() {
  const [authChecked, setAuthChecked] = useState(false);
  const [user, setUser] = useState<AuthUser | null>(null);

  const [companies, setCompanies] = useState<CompanySummary[]>([]);
  const [selectedCompanyId, setSelectedCompanyId] = useState<string>("");
  const [documents, setDocuments] = useState<SourceDocumentSummary[]>([]);
  const [runs, setRuns] = useState<ResearchRunSummaryItem[]>([]);
  const [activeRun, setActiveRun] = useState<ResearchRunDetail | null>(null);
  const [activeEvidence, setActiveEvidence] = useState<PdfReference | null>(null);

  const [reportingBasis, setReportingBasis] = useState<ReportingBasis>("CONSOLIDATED");
  const [focusPeriod, setFocusPeriod] = useState<string>("FY2027-Q2");
  const [executionMode, setExecutionMode] = useState<ExecutionMode>("LLM_SYNTHESIS");
  const [queryText, setQueryText] = useState<string>(
    "How did Infosys perform in Q2 FY27 compared with Q2 FY26 in terms of revenue, operating profit, and PAT, and what does management's commentary indicate about the quarter?"
  );

  const [loadingWorkspace, setLoadingWorkspace] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [loadingRun, setLoadingRun] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadCompanyData = useCallback(async (companyId: string) => {
    setLoadingWorkspace(true);
    setError(null);
    try {
      const [docs, runList] = await Promise.all([
        fetchDocuments(companyId),
        fetchResearchRuns(companyId),
      ]);
      setDocuments(docs);
      setRuns(runList);
      if (runList.length > 0) {
        const latestCompleted =
          runList.find((r) => r.run_status === "COMPLETED_CHECKS_PASSED") || runList[0];
        const detail = await fetchResearchRunDetail(latestCompleted.run_id);
        setActiveRun(detail);
      } else {
        setActiveRun(null);
      }
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 401) {
        setUser(null);
      } else {
        setError(err instanceof ApiClientError ? err.message : "Failed to load company data.");
      }
    } finally {
      setLoadingWorkspace(false);
    }
  }, []);

  const bootstrapSession = useCallback(async () => {
    setLoadingWorkspace(true);
    try {
      const me = await fetchMe();
      setUser(me.user);
      await ensureCsrfToken();
      const compList = await fetchCompanies();
      setCompanies(compList);
      if (compList.length > 0) {
        const first = compList[0];
        setSelectedCompanyId(first.company_id);
        setReportingBasis(first.default_reporting_basis);
        if (first.available_periods.includes("FY2027-Q2")) {
          setFocusPeriod("FY2027-Q2");
        } else if (first.available_periods.length > 0) {
          setFocusPeriod(first.available_periods[0]);
        }
        await loadCompanyData(first.company_id);
      }
    } catch (err) {
      if (!(err instanceof ApiClientError && err.status === 401)) {
        setError(err instanceof ApiClientError ? err.message : "Backend unavailable.");
      }
      setUser(null);
    } finally {
      setAuthChecked(true);
      setLoadingWorkspace(false);
    }
  }, [loadCompanyData]);

  useEffect(() => {
    void bootstrapSession();
  }, [bootstrapSession]);

  async function handleLoginSuccess(loggedInUser: AuthUser) {
    setUser(loggedInUser);
    setError(null);
    await bootstrapSession();
  }

  async function handleLogout() {
    setError(null);
    try {
      await logout();
    } finally {
      setUser(null);
      setActiveRun(null);
      setActiveEvidence(null);
      setRuns([]);
    }
  }

  async function handleSelectRun(runId: string) {
    setLoadingRun(true);
    setError(null);
    try {
      const detail = await fetchResearchRunDetail(runId);
      setActiveRun(detail);
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 401) {
        setUser(null);
      } else {
        setError(err instanceof ApiClientError ? err.message : "Failed to load research run.");
      }
    } finally {
      setLoadingRun(false);
    }
  }

  async function handleRunSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!selectedCompanyId || !queryText.trim()) return;
    setSubmitting(true);
    setError(null);
    try {
      const detail = await createResearchRun({
        company_id: selectedCompanyId,
        query_text: queryText.trim(),
        reporting_basis: reportingBasis,
        focus_period: focusPeriod || null,
        execution_mode: executionMode,
      });
      setActiveRun(detail);
      const updatedRuns = await fetchResearchRuns(selectedCompanyId);
      setRuns(updatedRuns);
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 401) {
        setUser(null);
      } else {
        setError(err instanceof ApiClientError ? err.message : "Research run submission failed.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  if (!authChecked) {
    return (
      <div className="login-shell">
        <div className="login-card" style={{ textAlign: "center" }}>
          <p style={{ margin: 0, color: "var(--text-muted)" }}>Checking session…</p>
        </div>
      </div>
    );
  }

  if (!user) {
    return <LoginForm onSuccess={handleLoginSuccess} />;
  }

  const selectedCompany = companies.find((c) => c.company_id === selectedCompanyId) || null;
  const canExecuteResearch = user.role === "ADMIN" || user.role === "ANALYST";

  return (
    <div>
      <header className="topbar">
        <div className="topbar-brand">
          <h1>Bazaar Lens</h1>
          <span className="topbar-tag">Evidence-First Research</span>
        </div>
        <div className="topbar-user">
          <span>
            {user.display_name}{" "}
            <span className="topbar-tag" style={{ marginLeft: "0.25rem" }}>
              {user.role}
            </span>
          </span>
          <button type="button" className="btn btn-ghost-dark" onClick={handleLogout}>
            Sign out
          </button>
        </div>
      </header>

      <div className="workspace-shell">
        <aside className="sidebar">
          <div className="field-group">
            <label htmlFor="bl-company">Company</label>
            <select
              id="bl-company"
              className="select"
              value={selectedCompanyId}
              onChange={(e) => {
                const cid = e.target.value;
                setSelectedCompanyId(cid);
                void loadCompanyData(cid);
              }}
            >
              {companies.map((c) => (
                <option key={c.company_id} value={c.company_id}>
                  {c.legal_name} ({c.nse_symbol || c.company_id})
                </option>
              ))}
            </select>
          </div>

          {selectedCompany && (
            <div style={{ fontSize: "0.76rem", color: "var(--text-muted)", background: "var(--surface-subtle)", padding: "0.55rem 0.65rem", borderRadius: "6px" }}>
              <div><strong>Sector:</strong> {selectedCompany.sector || "—"}</div>
              <div>
                <strong>Corpus:</strong> {selectedCompany.extracted_documents_count} extracted ·{" "}
                {selectedCompany.quarantined_documents_count} quarantined
              </div>
              <div>
                <strong>Documents:</strong>{" "}
                {documents.map((d) => `${d.reporting_period} (${d.ingestion_status})`).slice(0, 5).join(", ")}
              </div>
            </div>
          )}

          <div style={{ display: "flex", flexDirection: "column", gap: "0.45rem" }}>
            <div style={{ fontSize: "0.76rem", fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.03em", color: "var(--text-muted)" }}>
              Persisted Research Runs ({runs.length})
            </div>
            {runs.length === 0 ? (
              <div style={{ fontSize: "0.8rem", color: "var(--text-muted)" }}>
                No research runs persisted yet.
              </div>
            ) : (
              runs.map((r) => (
                <button
                  key={r.run_id}
                  type="button"
                  className={`run-item ${activeRun?.run_id === r.run_id ? "run-item-active" : ""}`}
                  onClick={() => void handleSelectRun(r.run_id)}
                >
                  <span className="run-item-query">{r.query_text}</span>
                  <span className="run-item-meta">
                    <span>{r.focus_period} · {r.reporting_basis}</span>
                    <span>
                      {r.run_status === "COMPLETED_CHECKS_PASSED"
                        ? "Passed"
                        : r.run_status === "COMPLETED_WITH_DOWNGRADES"
                        ? "Downgrades"
                        : r.run_status === "COMPLETED_DETERMINISTIC_ONLY"
                        ? "Deterministic"
                        : "Failed"}
                    </span>
                  </span>
                </button>
              ))
            )}
          </div>
        </aside>

        <main className="main-panel">
          {error && (
            <div className="banner banner-err" role="alert">
              {error}
            </div>
          )}

          <section className="card">
            <form onSubmit={handleRunSubmit} style={{ display: "flex", flexDirection: "column", gap: "0.85rem" }}>
              <div className="form-grid">
                <div className="field-group">
                  <label htmlFor="bl-basis">Reporting Basis</label>
                  <select
                    id="bl-basis"
                    className="select"
                    value={reportingBasis}
                    onChange={(e) => setReportingBasis(e.target.value as ReportingBasis)}
                  >
                    <option value="CONSOLIDATED">CONSOLIDATED</option>
                    <option value="STANDALONE">STANDALONE</option>
                  </select>
                </div>

                <div className="field-group">
                  <label htmlFor="bl-period">Focus Period</label>
                  <select
                    id="bl-period"
                    className="select"
                    value={focusPeriod}
                    onChange={(e) => setFocusPeriod(e.target.value)}
                  >
                    {(selectedCompany?.available_periods || ["FY2027-Q2"]).map((p) => (
                      <option key={p} value={p}>
                        {p}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="field-group">
                  <label htmlFor="bl-mode">Execution Mode</label>
                  <select
                    id="bl-mode"
                    className="select"
                    value={executionMode}
                    onChange={(e) => setExecutionMode(e.target.value as ExecutionMode)}
                  >
                    <option value="LLM_SYNTHESIS">LLM Synthesis (Gemini + V-01..V-07)</option>
                    <option value="DETERMINISTIC_ONLY">Deterministic Only (No LLM)</option>
                  </select>
                </div>
              </div>

              <div className="field-group">
                <label htmlFor="bl-query">Research Question</label>
                <textarea
                  id="bl-query"
                  className="textarea"
                  value={queryText}
                  onChange={(e) => setQueryText(e.target.value)}
                  required
                  minLength={3}
                  disabled={submitting || !canExecuteResearch}
                />
              </div>

              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
                <span style={{ fontSize: "0.76rem", color: "var(--text-muted)" }}>
                  {canExecuteResearch
                    ? "Deterministic checks validate anchors and figures; LLM outputs are marked NOT_REVIEWED for human semantic review."
                    : "Your VIEWER role can inspect persisted runs and filings, but cannot execute new research runs."}
                </span>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={submitting || !canExecuteResearch || !selectedCompanyId}
                >
                  {submitting ? "Running research workflow…" : "Run Research Brief"}
                </button>
              </div>
            </form>
          </section>

          {(loadingWorkspace || loadingRun) && (
            <div className="banner banner-info">Loading research data…</div>
          )}

          {activeRun ? (
            <ResearchBriefView
              run={activeRun}
              onOpenEvidence={(pref) => setActiveEvidence(pref)}
            />
          ) : (
            !loadingWorkspace && (
              <div className="card" style={{ color: "var(--text-muted)", fontSize: "0.9rem" }}>
                Select a persisted research run from the sidebar or submit a new question above.
              </div>
            )
          )}
        </main>
      </div>

      <PdfEvidenceDrawer
        evidence={activeEvidence}
        onClose={() => setActiveEvidence(null)}
      />
    </div>
  );
}
