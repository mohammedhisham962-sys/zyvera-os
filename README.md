# Zyvera OS

**Autonomous AI-Powered Software Development Agency Platform**  
*Built by Zyvera Digital*

---

## Overview

**Zyvera OS** is the multi-tenant operating system powering **Zyvera Digital** as an AI-driven software engineering agency. It unites a public-facing agency showcase, a secure client self-service portal, an internal agency control center, and an autonomous ticket-to-deployment engineering pipeline overseen by mandatory human approval gates.

All four surfaces operate against the same FastAPI control plane and PostgreSQL 17 database with fail-closed PostgreSQL Row-Level Security (`FORCE ROW LEVEL SECURITY`), admin-controlled AI model routing, isolated execution workspaces, durable orchestration checkpointing, and immutable audit logging.

---

## Key Capabilities

- **Public Showcase (`/`):** Communicates Zyvera Digital's software delivery capabilities and links directly into client onboarding (`/register`) and authenticated portals (`/login`, `/dashboard`).
- **Multi-Tenant Client Workspace (`/dashboard`):** Register organizations, invite team members, connect repositories, submit `FEATURE` / `BUG` / `MAINTENANCE` tickets, answer agent clarifications, inspect branches/diffs/PR links, and approve deliverables.
- **Agency Administration & Control Center:** Manage client organizations, review pending client/agency/deployment approvals, configure the 8 specialized AI agents and inference providers, inspect orchestration graphs/checkpoints/failures, and audit platform activity.
- **Zero-Lock-In & Configurable Inference (`₹0` Mandatory Cost):** Operates cleanly on local PostgreSQL 17 + Next.js + FastAPI using the built-in `MockProvider` for deterministic local development or real admin-configured API providers (OpenAI-compatible, Gemini, Anthropic, Groq, OpenRouter, Ollama).

---

## Complete Ticket & Approval Lifecycle (17 Canonical States)

```text
SUBMITTED ──▶ TRIAGE ──┬──▶ AWAITING_CLARIFICATION ──▶ TRIAGE
                       ▼
                    PLANNED ──▶ APPROVED_FOR_DEVELOPMENT ──▶ IN_PROGRESS
                                                                  │
                       ┌──────────────────────────────────────────┘
                       ▼
                  CODE_REVIEW ──▶ TESTING (QA) ──▶ SECURITY_REVIEW
                       ▲               │                  │
                       └──── rework ───┴──── rework ──────┘
                                                          │
                                                          ▼
             CLIENT_REVIEW ──▶ AWAITING_DEPLOYMENT_APPROVAL ──▶ READY_TO_DEPLOY ──▶ DEPLOYED ──▶ COMPLETED
```

Terminal / exception transitions supported with mandatory reason & audit trail: `BLOCKED` (preserves `blocked_from_status`), `REJECTED`, and `CANCELLED`. Production deployment (`AWAITING_DEPLOYMENT_APPROVAL -> READY_TO_DEPLOY -> DEPLOYED`) strictly requires explicit `ADMIN` / `SUPER_ADMIN` human approval.

---

## Eight Specialized AI Engineering Agents

| # | Identifier | Name | Core Responsibility |
| :-: | :--- | :--- | :--- |
| **1** | `project_manager` | **Project Manager Agent** | Triages incoming tickets, detects missing requirements/clarification needs, breaks work into dependency-ordered subtasks, and tracks completion without directly editing code. |
| **2** | `ui_ux_designer` | **UI/UX Designer Agent** | Analyzes visual hierarchy, produces Soft Aurora layout/component/accessibility specifications, and reviews UI acceptance criteria. |
| **3** | `frontend_developer` | **Frontend Developer Agent** | Implements Next.js App Router pages, React components, BFF integrations, loading/error states, and frontend unit checks inside task workspaces. |
| **4** | `backend_developer` | **Backend Developer Agent** | Implements FastAPI endpoints, Pydantic validation, service-layer workflows, integrations, and API integration tests inside task workspaces. |
| **5** | `database_engineer` | **Database Engineer Agent** | Designs SQLAlchemy 2.x models, non-destructive Alembic migrations, indexes, constraints, and multi-tenant isolation checks. |
| **6** | `qa_engineer` | **QA Engineer Agent** | Executes sandboxed test suites and regression checks against acceptance criteria; failing QA routes tasks back to development within bounded retry limits. |
| **7** | `security_engineer` | **Security Engineer Agent** | Performs static security scans (secret leakage, SQLi/XSS/SSRF checks, RBAC/tenant isolation review); unresolved critical/high findings block release. |
| **8** | `devops_engineer` | **DevOps Engineer Agent** | Validates build/migration readiness, prepares Git branches and pull requests via `GitHubAdapter`, produces rollback notes, and stages deployment requests without bypassing human approval gates. |

---

## Implemented Technology Stack

| Layer | Technology |
| :--- | :--- |
| **Frontend & BFF** | Next.js 16 (App Router, Turbopack), React 19, TypeScript, Tailwind CSS 4, Lucide React |
| **Backend Control Plane** | FastAPI (Python 3.13), Pydantic v2, Uvicorn (`SelectorEventLoop` on Windows), PyJWT, bcrypt, Cryptography (Fernet) |
| **Database & Persistence** | PostgreSQL 17 (`psycopg` 3.3 async/sync), SQLAlchemy 2.0, Alembic migrations, `FORCE ROW LEVEL SECURITY` |
| **Orchestration & Checkpointing** | `ZyveraPostgresCheckpointSaver` (`checkpoints` & `checkpoint_writes` tables compatible with LangGraph checkpointer schema, tenant-isolated by `organization_id`) |
| **Inference Gateway** | Admin-configurable `MockProvider`, `OpenAICompatibleProvider` (OpenAI/Groq/OpenRouter/Ollama), `GeminiProvider`, `AnthropicProvider` |
| **Version Control & Execution** | `GitHubAdapter` & `MockGitHubAdapter`, isolated path-contained local Git task workspaces, bounded test runner |
| **Design System** | Soft Aurora + Architectural Minimalism (`#FAF9FF`, `#EDE6FF`, `#C7AEFF`, `#9670E8`, `#17152C`) |

---

## Local Startup Commands (Windows PowerShell)

> **Windows Compatibility Note:** Ensure `POSTGRESQL` (`postgresql-x64-17`) is running. Because pure-Python async `psycopg` requires a selector event loop on Windows, always start Uvicorn with `--loop app.db.session:selector_loop_factory`.

### 1. Apply Database Migrations

```powershell
Set-Location "C:\Users\moham\.gemini\antigravity\scratch\zyvera-os\apps\api"
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic check
```

### 2. Start the FastAPI Backend (`http://127.0.0.1:8000`)

```powershell
Set-Location "C:\Users\moham\.gemini\antigravity\scratch\zyvera-os\apps\api"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --loop app.db.session:selector_loop_factory
```

### 3. Build & Start the Next.js Web Portal (`http://127.0.0.1:3000`)

```powershell
Set-Location "C:\Users\moham\.gemini\antigravity\scratch\zyvera-os\apps\web"
npm run dev
```

*(For production-mode testing, run `npm run build` followed by `npm run start -- -H 127.0.0.1 -p 3000`.)*

---

## Verification Commands

```powershell
# Frontend unit tests, TypeScript check, ESLint, and Next.js build
Set-Location "C:\Users\moham\.gemini\antigravity\scratch\zyvera-os\apps\web"
npm test
npx tsc --noEmit
npm run lint
npm run build

# Backend unit, integration, RLS, orchestration, and E2E suite
Set-Location "C:\Users\moham\.gemini\antigravity\scratch\zyvera-os\apps\api"
.\.venv\Scripts\python.exe -m alembic check
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Documentation Index

- [Complete Architecture, Agents, Checkpointing & Operations Guide](docs/architecture/zyvera-os-complete-architecture.md)
- [Authentication, RBAC, Persistent Revocation & PostgreSQL RLS](docs/architecture/auth-rbac.md)
- [Frontend-Backend Integration & BFF Cookie Architecture](docs/architecture/frontend-backend-integration.md)
