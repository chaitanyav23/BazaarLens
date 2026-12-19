// Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
// Typed API client with credentialed session cookies and double-submit CSRF tokens.

import type {
  ApiErrorShape,
  CompanySummary,
  CreateResearchRunPayload,
  LoginResponse,
  MeResponse,
  ResearchRunDetail,
  ResearchRunSummaryItem,
  SourceDocumentSummary,
} from "./types";

const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000"
)
  .trim()
  .replace(/\/$/, "");

const CSRF_STORAGE_KEY = "bl_csrf_token";
const CSRF_COOKIE_NAME = "bl_csrf";
const CSRF_CHANNEL_NAME = "bl_csrf_sync";

let csrfChannel: BroadcastChannel | null = null;

function getCsrfChannel(): BroadcastChannel | null {
  if (typeof window === "undefined" || typeof BroadcastChannel === "undefined") {
    return null;
  }
  if (!csrfChannel) {
    csrfChannel = new BroadcastChannel(CSRF_CHANNEL_NAME);
    csrfChannel.addEventListener("message", (event: MessageEvent) => {
      const data = event.data as { type?: string; token?: string | null } | null;
      if (data?.type === "csrf_updated") {
        if (typeof data.token === "string" && data.token.length > 0) {
          window.sessionStorage.setItem(CSRF_STORAGE_KEY, data.token);
        } else {
          window.sessionStorage.removeItem(CSRF_STORAGE_KEY);
        }
      }
    });
  }
  return csrfChannel;
}

function broadcastCsrfToken(token: string | null): void {
  try {
    getCsrfChannel()?.postMessage({ type: "csrf_updated", token });
  } catch {
    // Best-effort cross-tab sync; backend double-submit validation remains authoritative.
  }
}

export function readCsrfCookie(): string | null {
  if (typeof document === "undefined" || !document.cookie) return null;
  const parts = document.cookie.split(";");
  for (const part of parts) {
    const trimmed = part.trim();
    const prefix = `${CSRF_COOKIE_NAME}=`;
    if (trimmed.startsWith(prefix)) {
      const raw = trimmed.slice(prefix.length).trim();
      return raw ? decodeURIComponent(raw) : null;
    }
  }
  return null;
}

export class ApiClientError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export function getStoredCsrfToken(): string | null {
  if (typeof window === "undefined") return null;
  getCsrfChannel();
  const fromCookie = readCsrfCookie();
  if (fromCookie) {
    window.sessionStorage.setItem(CSRF_STORAGE_KEY, fromCookie);
    return fromCookie;
  }
  return window.sessionStorage.getItem(CSRF_STORAGE_KEY);
}

export function setStoredCsrfToken(token: string | null, broadcast = true): void {
  if (typeof window === "undefined") return;
  if (token) {
    window.sessionStorage.setItem(CSRF_STORAGE_KEY, token);
  } else {
    window.sessionStorage.removeItem(CSRF_STORAGE_KEY);
  }
  if (broadcast) {
    broadcastCsrfToken(token);
  }
}

async function parseErrorResponse(resp: Response): Promise<ApiClientError> {
  try {
    const body = (await resp.json()) as Partial<ApiErrorShape>;
    if (body.error?.code && body.error?.message) {
      return new ApiClientError(resp.status, body.error.code, body.error.message);
    }
  } catch {
    // Non-JSON error body
  }
  return new ApiClientError(
    resp.status,
    `HTTP_${resp.status}`,
    resp.statusText || "Request failed."
  );
}

async function rotateCsrfToken(): Promise<string> {
  const rotated = await requestJson<{ csrf_token: string }>("/api/v1/auth/csrf/rotate", {
    method: "POST",
  });
  setStoredCsrfToken(rotated.csrf_token);
  return rotated.csrf_token;
}

async function requestJson<T>(
  path: string,
  options: RequestInit & { timeoutMs?: number; requireCsrf?: boolean } = {},
  hasRetriedCsrf = false
): Promise<T> {
  const { timeoutMs = 30000, requireCsrf = false, headers: rawHeaders, ...rest } = options;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  const headers = new Headers(rawHeaders);
  if (rest.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (requireCsrf) {
    const csrf = getStoredCsrfToken();
    if (csrf) {
      headers.set("X-CSRF-Token", csrf);
    }
  }

  try {
    const resp = await fetch(`${API_BASE}${path}`, {
      ...rest,
      headers,
      credentials: "include",
      signal: controller.signal,
    });
    if (!resp.ok) {
      const apiErr = await parseErrorResponse(resp);
      // Safe single retry ONLY when rejected pre-handler with CSRF_TOKEN_INVALID
      // so state-changing endpoints like POST /research/runs can never execute twice.
      if (
        requireCsrf &&
        !hasRetriedCsrf &&
        apiErr.status === 403 &&
        apiErr.code === "CSRF_TOKEN_INVALID"
      ) {
        clearTimeout(timer);
        await rotateCsrfToken();
        return requestJson<T>(path, options, true);
      }
      throw apiErr;
    }
    return (await resp.json()) as T;
  } catch (err) {
    if (err instanceof ApiClientError) throw err;
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiClientError(408, "REQUEST_TIMEOUT", "The request timed out.");
    }
    throw new ApiClientError(
      0,
      "NETWORK_ERROR",
      "Could not reach the Bazaar Lens backend API. Ensure the server is running."
    );
  } finally {
    clearTimeout(timer);
  }
}

export async function login(username: string, password: string): Promise<LoginResponse> {
  const data = await requestJson<LoginResponse>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
  setStoredCsrfToken(data.csrf_token);
  return data;
}

export async function fetchMe(): Promise<MeResponse> {
  return requestJson<MeResponse>("/api/v1/auth/me", { method: "GET" });
}

export async function ensureCsrfToken(): Promise<string> {
  const existing = getStoredCsrfToken();
  if (existing) return existing;
  return rotateCsrfToken();
}

export async function logout(): Promise<void> {
  try {
    await ensureCsrfToken();
    await requestJson<{ status: string }>("/api/v1/auth/logout", {
      method: "POST",
      requireCsrf: true,
    });
  } finally {
    setStoredCsrfToken(null);
  }
}

export async function fetchCompanies(): Promise<CompanySummary[]> {
  const res = await requestJson<{ companies: CompanySummary[] }>("/api/v1/companies");
  return res.companies;
}

export async function fetchDocuments(companyId: string): Promise<SourceDocumentSummary[]> {
  const res = await requestJson<{ documents: SourceDocumentSummary[] }>(
    `/api/v1/companies/${encodeURIComponent(companyId)}/documents`
  );
  return res.documents;
}

export async function fetchResearchRuns(companyId: string): Promise<ResearchRunSummaryItem[]> {
  const res = await requestJson<{ runs: ResearchRunSummaryItem[] }>(
    `/api/v1/research/runs?company_id=${encodeURIComponent(companyId)}&limit=30`
  );
  return res.runs;
}

export async function fetchResearchRunDetail(runId: string): Promise<ResearchRunDetail> {
  return requestJson<ResearchRunDetail>(`/api/v1/research/runs/${encodeURIComponent(runId)}`);
}

export async function createResearchRun(
  payload: CreateResearchRunPayload
): Promise<ResearchRunDetail> {
  await ensureCsrfToken();
  return requestJson<ResearchRunDetail>("/api/v1/research/runs", {
    method: "POST",
    body: JSON.stringify(payload),
    requireCsrf: true,
    timeoutMs: 110000,
  });
}

export async function fetchAuthenticatedBlobUrl(relativeApiPath: string): Promise<string> {
  const resp = await fetch(`${API_BASE}${relativeApiPath}`, {
    method: "GET",
    credentials: "include",
  });
  if (!resp.ok) {
    throw await parseErrorResponse(resp);
  }
  const blob = await resp.blob();
  return URL.createObjectURL(blob);
}

export function buildAbsoluteApiUrl(relativeApiPath: string): string {
  return `${API_BASE}${relativeApiPath}`;
}
