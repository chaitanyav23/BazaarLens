# Bazaar Lens — Deployment & Startup Runbook

**Purpose:** Start, operate, verify and shut down the ₹0/month Bazaar Lens production demo.

**Deployment architecture:**
- Frontend: Vercel Hobby
- Backend: Local Windows machine running FastAPI
- Public backend connectivity: Cloudflare Quick Tunnel
- Database: Local SQLite
- Research corpus: Local PDFs
- LLM: Google Gemini API through the backend

**Production URL:** https://bazaar-lens-delta.vercel.app

---

## 1. Important operating constraints

1. The Windows machine must remain powered on and awake while the demo is in use.
2. The FastAPI backend and Cloudflare Tunnel must both remain running.
3. SQLite and the research corpus remain on the local machine.
4. The public frontend can load even when the backend is offline, but backend-dependent features will not work.
5. Cloudflare Quick Tunnel URLs are temporary. A new URL requires updating the Vercel production environment variable and redeploying.
6. Never commit `.env`, API keys, passwords, cookies, session tokens or Vercel credentials.

## 2. Prerequisites

Verify that the following are available:

| Component | Purpose |
|---|---|
| Python virtual environment (`.venv`) | Backend runtime |
| Node.js 22.x | Frontend/Vercel tooling |
| Vercel CLI | Production deployment |
| `cloudflared` | Quick Tunnel |
| Gemini API key | Research synthesis |

Repository location:

```powershell
C:\Users\cavlc\OneDrive\Desktop\^^\BazaarLens
```

## 3. Cold startup after restarting Windows

Open three separate PowerShell terminals.

### Terminal 1 — Start FastAPI

Navigate to the repository root:

```powershell
cd "C:\Users\cavlc\OneDrive\Desktop\^^\BazaarLens"
```

Start the backend:

```powershell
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

Keep this terminal open.

### Terminal 2 — Start Cloudflare Quick Tunnel

Open another PowerShell terminal:

```powershell
cloudflared tunnel --url http://127.0.0.1:8000
```

Wait for Cloudflare to provide a URL resembling:

```text
https://example-name.trycloudflare.com
```

Record the URL. Do not close this terminal.

### Terminal 3 — Verify connectivity

First, test the local backend:

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/health" -Method Get
```

Expected response should identify:

- Status: `ok`
- Service: `bazaar-lens-backend`
- Version: `0.1.0`
- Milestone: `T3`

Next, test the public tunnel, replacing the example URL:

```powershell
Invoke-RestMethod -Uri "https://YOUR-TUNNEL-URL.trycloudflare.com/api/v1/health" -Method Get
```

The response should again report `ok`.

## 4. Connect Vercel to the tunnel

Compare the current tunnel URL with the production environment variable:

`BL_BACKEND_ORIGIN`

In the Vercel dashboard:

1. Open the `bazaar-lens` project.
2. Navigate to Settings → Environment Variables.
3. Find `BL_BACKEND_ORIGIN`.
4. Check its Production value against the current Cloudflare URL.
5. If the URL has changed, update the value to the new tunnel origin, without a trailing slash.
6. Preserve `NEXT_PUBLIC_API_BASE_URL` as `/`.
7. Save the change.

Do not modify unrelated environment variables.

### Redeploy only when required

If `BL_BACKEND_ORIGIN` changed, open a PowerShell terminal:

```powershell
cd "C:\Users\cavlc\OneDrive\Desktop\^^\BazaarLens\frontend"
```

Deploy:

```powershell
vercel deploy --prod
```

Wait for the deployment to complete successfully.

If the tunnel URL has not changed and the existing deployment is working, an unnecessary redeployment is not required.

## 5. Production health verification

Test the Vercel-to-backend connection:

```powershell
vercel curl https://bazaar-lens-delta.vercel.app/api/v1/health
```

Expected result: the same successful backend health response.

Then open:

https://bazaar-lens-delta.vercel.app

Verify:

- The application loads.
- Login works.
- The expected role is displayed.
- The company list loads.
- Persisted research runs load.
- Evidence PDFs can be opened.

Keep the FastAPI and Cloudflare terminals running throughout the demo.

## 6. User accounts and access

The current demo has two accounts:

| Account | Role | Permissions |
|---|---|---|
| Founder Admin | ADMIN | Research execution and workspace access |
| YBP 2.0 Evaluator | VIEWER | Inspect persisted research runs and filings |

Actual usernames:

- ADMIN: `your_admin_username`
- VIEWER: `your_viewer_username`

Passwords are not stored in this document. Use the passwords established during account creation.

Never share ADMIN credentials with evaluators.

## 7. Shutdown procedure

When finished:

1. Sign out of the application.
2. Stop the Cloudflare Tunnel with `Ctrl+C` in Terminal 2.
3. Stop FastAPI with `Ctrl+C` in Terminal 1.
4. Close the remaining terminals.

The Vercel frontend remains deployed, but backend-dependent functionality will be unavailable until the local services are restarted.

## 8. Troubleshooting

| Symptom | Likely cause | Action |
|---|---|---|
| Frontend loads but API fails | Backend or tunnel is offline | Check both terminals |
| Local health check fails | FastAPI failed to start | Inspect Terminal 1 |
| Tunnel health check fails | Tunnel disconnected or backend unavailable | Restart and retest |
| Vercel health check fails | Incorrect or outdated backend origin | Check `BL_BACKEND_ORIGIN` |
| Frontend shows old backend errors after tunnel restart | Vercel rewrite still points to old tunnel | Update production variable and redeploy |
| Login fails | Backend or session issue | Check backend availability and browser session |
| Research fails | Backend, Gemini configuration or corpus issue | Inspect backend logs |

## 9. Security precautions

- Never expose port 8000 directly to the public internet.
- Keep FastAPI bound to `127.0.0.1`.
- Do not share the Cloudflare tunnel URL unnecessarily.
- Never paste API keys, passwords, cookies or CSRF tokens into chat or screenshots.
- Do not disable CSRF, CORS, role checks or Vercel protection to resolve an error.
- Preserve existing SQLite backups.
- Do not modify frozen application artifacts as part of routine startup.

## 10. Deployment architecture reminder

```text
Browser
   |
   v
Vercel Production Frontend
   |
   v
Next.js API Rewrite
   |
   v
Cloudflare Quick Tunnel
   |
   v
Local FastAPI Backend
   |
   +---- SQLite Database
   |
   +---- Local Research Corpus
   |
   +---- Google Gemini API
```

**Operational rule:** Start local services → verify local health → verify tunnel health → verify Vercel proxy → open the application.

**Last reviewed:** 20 December 2026

