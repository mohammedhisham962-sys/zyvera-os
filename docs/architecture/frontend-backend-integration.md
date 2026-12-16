# Frontend & Backend Integration Architecture

**Component:** `apps/web` ↔ `apps/api`  
**Phase:** Phase 1 — Step 8

---

## 1. Integration & Cookie Strategy

Zyvera OS uses a **Next.js Server-Side BFF (Backend-for-Frontend)** pattern so JWT access tokens are never stored in `localStorage`, `sessionStorage`, or readable browser JavaScript:

```text
Browser Form (/login, /register)
   │  same-origin POST /api/auth/login (or /register)
   ▼
Next.js Route Handler (Server Runtime)
   │  uses ApiClient + NEXT_PUBLIC_API_URL
   │  POST /api/v1/auth/login -> FastAPI
   │  receives { access_token, expires_in, user, organization, memberships }
   │  sets HttpOnly, SameSite=Lax, Secure (prod) cookie: `zyvera_access_token`
   │  strips `access_token` from response JSON
   ▼
Protected Page Request (/dashboard/*)
   │  DashboardLayout Server Component calls validateServerSession()
   │  reads `zyvera_access_token` via `cookies()`
   │  calls FastAPI GET /api/v1/auth/me with `Authorization: Bearer <token>`
   ├─► 200 OK: renders AuthProvider + DashboardShell
   └─► Missing / 401 / 403 / Backend Unavailable: redirects to /login
```

### Why No FastAPI Auth Changes Were Required
FastAPI already returns `{ access_token, expires_in, user, organization, memberships }` on `/login` and `/register`, and validates `Authorization: Bearer <token>` with `jti` revocation on `/me` and `/logout`. Keeping FastAPI stateless Bearer-based while Next.js manages the `HttpOnly` cookie session keeps the API clean for future CLI/webhook clients while protecting browser sessions from XSS token theft.

---

## 2. Reusable API Client (`apps/web/src/lib/api/`)

- [config.ts](file:///C:/Users/moham/.gemini/antigravity/scratch/zyvera-os/apps/web/src/lib/api/config.ts): Validates and resolves `NEXT_PUBLIC_API_URL`.
- [client.ts](file:///C:/Users/moham/.gemini/antigravity/scratch/zyvera-os/apps/web/src/lib/api/client.ts): Provides `get`, `post`, `patch`, `delete`, configurable request timeouts (`AbortController`), and typed `ApiError`, `ApiTimeoutError`, and `ApiUnavailableError` classes.
- [types.ts](file:///C:/Users/moham/.gemini/antigravity/scratch/zyvera-os/apps/web/src/lib/api/types.ts): Shared TypeScript contracts matching FastAPI schemas.

---

## 3. Environment Variables

### Frontend (`apps/web/.env.local`)
See [apps/web/.env.local.example](file:///C:/Users/moham/.gemini/antigravity/scratch/zyvera-os/apps/web/.env.local.example):
```env
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
```

### Backend (`apps/api/.env`)
- `CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000` (wildcard `*` rejected by `Settings`).
- `APP_ENV=development` (in `production`, docs/redoc are disabled and frontend sets `Secure` cookie flag).

---

## 4. Local Development Commands

### Start FastAPI Backend
```powershell
cd C:\Users\moham\.gemini\antigravity\scratch\zyvera-os\apps\api
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
```

### Start Next.js Frontend
```powershell
cd C:\Users\moham\.gemini\antigravity\scratch\zyvera-os\apps\web
npm run dev
```

### Run Verification Suites
```powershell
# Frontend unit tests, typecheck, lint, and production build
cd C:\Users\moham\.gemini\antigravity\scratch\zyvera-os\apps\web
npm test
npx tsc --noEmit
npm run lint
npm run build

# Backend + live Next.js/FastAPI E2E integration tests
cd C:\Users\moham\.gemini\antigravity\scratch\zyvera-os\apps\api
.\.venv\Scripts\pytest.exe -v
```
