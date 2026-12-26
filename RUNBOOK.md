# Bazaar Lens — Developer Operations & Startup Runbook

**Purpose:** Start, verify, troubleshoot, and shut down a local Bazaar Lens backend connected to a Vercel-hosted frontend via Cloudflare Quick Tunnel.

**Topology:**
- Frontend: Vercel (same-origin `/api/:path*` external rewrite)
- Backend: Local Windows host running FastAPI (loopback-only, `--workers 1`)
- Public tunnel: Cloudflare Quick Tunnel (`cloudflared`)
- Storage: Local SQLite Schema v5 (`WAL`, `STRICT`, `FTS5`) + local primary PDF corpus
- LLM: Google Gemini API via backend adapter

---

## 1. Operating Constraints

1. The host machine must remain powered on and awake while the demo is in use.
2. Both FastAPI and `cloudflared` must remain running for backend-dependent routes to work.
3. SQLite and the PDF corpus remain local to the host machine (`data/processed/`).
4. The frontend shell loads independently on Vercel, but login, research runs, and PDF inspection require the local backend and tunnel to be online.
5. Cloudflare Quick Tunnel URLs are ephemeral: when a tunnel restarts with a new hostname, update `BL_BACKEND_ORIGIN` on the frontend host and trigger a production rebuild/redeploy.
6. Never commit `.env`, API keys, passwords, cookies, session tokens, database files, or PDFs.

---

## 2. Prerequisites

| Component | Purpose |
|---|---|
| Python 3.12 virtual environment (`.venv`) | Backend runtime |
| Node.js 22.x | Frontend build/CLI tooling |
| `cloudflared` | Outbound-only Quick Tunnel |
| Configured `.env` (from `.env.example`) | Local runtime settings & Gemini API key |
| Local SQLite DB & corpus PDFs | Persisted evidence under `data/processed/` |

Use `<REPO_ROOT>` below as the path to your local clone of this repository.

---

## 3. Startup Procedure

Open three PowerShell terminals.

### Terminal 1 — Start FastAPI (Loopback-Only, Single Worker)

```powershell
cd "<REPO_ROOT>"

.\.venv\Scripts\python.exe -m uvicorn app.main:app `
  --app-dir backend `
  --host 127.0.0.1 `
  --port 8000 `
  --workers 1 `
  --proxy-headers `
  --forwarded-allow-ips=127.0.0.1
```

Expected output:

```text
Application startup complete.
Uvicorn running on http://127.0.0.1:8000
```

Keep this terminal open. (`--workers 1` is required for SQLite write safety and in-process rate/concurrency guards.)

### Terminal 2 — Start Cloudflare Quick Tunnel

```powershell
cloudflared tunnel --url http://127.0.0.1:8000
```

Copy the generated origin URL (without a trailing slash), e.g.:

```text
https://<tunnel-subdomain>.trycloudflare.com
```

Keep this terminal open.

### Terminal 3 — Verify Local & Tunnel Health

```powershell
# Local backend
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/health" -Method Get

# Public tunnel
Invoke-RestMethod -Uri "https://<tunnel-subdomain>.trycloudflare.com/api/v1/health" -Method Get
```

Expected response:

```json
{
  "status": "ok",
  "service": "bazaar-lens-backend",
  "version": "0.1.0",
  "milestone": "T3"
}
```

---

## 4. Connecting the Frontend Proxy (Only When Tunnel URL Changes)

Next.js external rewrites are compiled at build time (`frontend/next.config.ts`). Whenever the Quick Tunnel origin changes:

1. In your Vercel project environment settings (or via the Vercel CLI), update **Production** `BL_BACKEND_ORIGIN` to the exact new HTTPS tunnel origin with **no trailing slash** and **no `/api/v1` path**:
   ```text
   https://<tunnel-subdomain>.trycloudflare.com
   ```
2. Keep `NEXT_PUBLIC_API_BASE_URL` set to `/` so browser requests stay same-origin.
3. Trigger a fresh production deployment (from `<REPO_ROOT>\frontend`):
   ```powershell
   cd "<REPO_ROOT>\frontend"
   vercel deploy --prod
   ```
4. If the tunnel URL has not changed and the proxy health check succeeds, no env update or redeployment is needed.

### Recommended Production Backend `.env` Settings (Local Host)

Configure these strictly in your untracked local `.env` (never commit secrets):

- `BL_ENV=production` (disables `/docs`, `/redoc`, `/openapi.json`; enables HSTS)
- `BL_COOKIE_SECURE=true`
- `BL_COOKIE_SAMESITE=lax`
- `BL_TRUSTED_ORIGINS=<PRODUCTION_URL>` (exact HTTPS origin, no trailing slash)
- `BL_COOKIE_DOMAIN` *(leave unset for same-origin Vercel rewrites)*
- `BL_LLM_PROVIDER=gemini`
- `BL_LLM_MODEL_ID=gemini-3.5-flash-lite`
- `BL_LLM_API_KEY=<YOUR_GEMINI_API_KEY>`
- `BL_LLM_TIMEOUT_SECONDS=75` (leaves headroom below Cloudflare's 100s response timeout)
- `BL_LLM_MAX_RETRIES=0`

---

## 5. End-to-End Proxy & Application Verification

Verify through your deployed frontend URL `<PRODUCTION_URL>`:

```powershell
Invoke-RestMethod -Uri "<PRODUCTION_URL>/api/v1/health" -Method Get
```

Then open `<PRODUCTION_URL>` in a browser and confirm:
- Login succeeds and displays the expected role.
- Company list and persisted research runs load.
- Evidence chips open PyMuPDF server-rendered highlighted pages and the original PDF.
- Signing out clears the session and `/api/v1/auth/me` returns `401`.

---

## 6. User Account Provisioning

Provision accounts locally using the interactive CLI (passwords are prompted via `getpass`, `>= 12` characters, and stored as salted `scrypt` hashes only):

```powershell
cd "<REPO_ROOT>\backend"

# Administrator account (can run deterministic and LLM synthesis briefs)
..\.venv\Scripts\python.exe -m app.cli.create_admin --username <admin_username> --display-name "<Admin Display Name>" --role ADMIN

# Read-only evaluator account (inspects persisted runs and filings only)
..\.venv\Scripts\python.exe -m app.cli.create_admin --username <viewer_username> --display-name "<Viewer Display Name>" --role VIEWER
```

Never share `ADMIN` credentials with evaluators, and never store passwords in repository files.

---

## 7. Shutdown Procedure

1. Sign out of the application in the browser.
2. Press `Ctrl+C` in Terminal 2 (`cloudflared`).
3. Press `Ctrl+C` in Terminal 1 (`uvicorn`).
4. Close the terminals.

---

## 8. Troubleshooting

| Symptom | Likely Cause | Action |
|---|---|---|
| Frontend loads, API calls fail | Backend or tunnel offline | Check Terminals 1 and 2 |
| Local health check fails | FastAPI startup or `.env` error | Inspect Terminal 1 logs |
| Tunnel health check fails | Tunnel dropped or wrong local port | Restart `cloudflared` on `http://127.0.0.1:8000` |
| Proxy health check fails after restart | Stale `BL_BACKEND_ORIGIN` on frontend | Update `BL_BACKEND_ORIGIN` and redeploy frontend |
| Login returns `403 CSRF_ORIGIN_REJECTED` | `BL_TRUSTED_ORIGINS` mismatch | Match exact `<PRODUCTION_URL>` without trailing slash; restart Uvicorn |
| Research run fails or times out | Upstream Gemini error, quota, or timeout | Inspect backend logs; verify `BL_LLM_TIMEOUT_SECONDS=75` and `BL_LLM_MAX_RETRIES=0` |

---

## 9. Security Precautions

- Keep FastAPI bound strictly to `127.0.0.1`; never expose port `8000` directly to the public internet.
- Never paste API keys, passwords, cookies, session tokens, or CSRF tokens into chat, docs, or screenshots.
- Do not disable CSRF, trusted-origin checks, RBAC, or rate limiting to work around configuration errors.
- Take WAL-safe SQLite backups using `backend/app/db/backup.py` before schema or data maintenance.
- Avoid running WSL2 SQLite in WAL mode over `/mnt/c/`; run natively on Windows NTFS.

**Last reviewed:** 26 December 2026
