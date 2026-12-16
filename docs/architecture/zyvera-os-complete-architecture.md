# Zyvera OS — Complete System Architecture & Operations Guide

**Product:** Zyvera OS (Zyvera Digital)  
**Target Environment:** Local Windows 11 + Native PostgreSQL 17 (`₹0` Mandatory Cost)  
**Revision Status:** Alembic head `54ad5e3ecfe3`

---

## 1. Repository Structure

```text
zyvera-os/
├── apps/
│   ├── web/                       # Next.js 16 (App Router), React 19, Tailwind CSS 4, BFF proxy & CSRF middleware
│   │   ├── src/app/
│   │   │   ├── page.tsx           # Public Zyvera Digital website
│   │   │   ├── login/, register/, accept-invite/
│   │   │   ├── dashboard/         # Overview, Clients, Projects (+ Repo), Tickets (+ Board & Orchestration), Agents, Orchestration, Approvals, Settings
│   │   │   └── api/               # Next.js HttpOnly BFF proxy endpoints (never exposes JWTs to JS)
│   │   ├── src/components/        # Design system UI kit, TopNav notifications, EditTicketModal, TicketOrchestrationPanel, ProjectRepositoryPanel
│   │   └── src/lib/               # Typed ApiClient, DTO types, HttpOnly session BFF helpers
│   └── api/                       # FastAPI 2.x control plane, SQLAlchemy 2.0, Alembic, LangGraph-compatible orchestrator
│       ├── alembic/versions/      # Database migrations (latest: 54ad5e3ecfe3)
│       ├── app/agents/            # Tool registry, 8 specialized worker contracts, checkpoint saver, orchestrator
│       ├── app/api/v1/            # REST routes: auth, organizations, projects, tickets, approvals, notifications, agents, ai_providers, orchestration, workspaces, monitoring
│       ├── app/core/              # Config, bcrypt/JWT/revocation, RBAC, Fernet vault, AI provider gateway, 17-stage workflow state machine
│       ├── app/models/            # All PostgreSQL ORM models (tenant-scoped with RLS)
│       ├── app/services/          # Audit log, notifications, ticket workflow, GitHub adapter, workspace execution engine, AI gateway
│       └── tests/                 # 49 automated tests (DB/RLS, Auth/RBAC, Orgs, Projects, Tickets, Workflow, Approvals, Agents/Orchestrator, E2E)
├── packages/shared/               # Reserved monorepo shared contracts
├── infrastructure/database/       # Database initialization scripts
└── docs/architecture/             # Architecture, RBAC, BFF integration, and operations documentation
```

---

## 2. Database Schema & Persistence

Managed by Alembic (`apps/api/alembic.ini`) using `DATABASE_SYNC_URL`:
- **Core Tenant & Work Entities:** `organizations`, `users` (`platform_role`), `memberships`, `organization_invitations`, `projects`, `project_members`, `project_workflows`, `tickets`, `ticket_comments`, `ticket_transitions`, `ticket_attachments`, `audit_logs`, `revoked_tokens`.
- **Approvals & Notifications:** `ticket_approvals` (version-pinned deliverable review gates), `notifications`, `notification_preferences`.
- **AI Agents & Gateway:** `agent_definitions` (8 seeded specialized agent contracts, prompts, tool allow/deny lists, model routing), `ai_provider_configs` (Fernet-encrypted credentials, RPM/token telemetry, health status).
- **Orchestration & Checkpointing:** `orchestration_runs`, `execution_plans`, `subtasks`, `agent_task_assignments`, `agent_execution_events`, `failure_records`, `checkpoints`, `checkpoint_writes`.
- **Workspaces & Repository Connections:** `project_repo_configs` (encrypted GitHub PAT / local git path / mock mode), `task_workspaces` (isolated branch, file changes, commit SHA, PR metadata, test output).

`alembic/env.py` configures `include_object` so runtime `checkpoints` and `checkpoint_writes` tables stay intact during schema diffs.

---

## 3. Eight Specialized AI Agents & Tool Security

All 8 agents share `AgentContract`, `AgentTaskInput`, and `AgentTaskOutput` schemas (`apps/api/app/agents/workers.py`) and execute through `SandboxedToolRunner` (`apps/api/app/agents/tool_registry.py`):

1. `project_manager`: Ticket triage, clarification detection, subtask dependency planning. *(Read/plan tools only; cannot modify source code or authorize deploys.)*
2. `ui_ux_designer`: Design specification using Soft Aurora design tokens, layout hierarchy, and accessibility rules.
3. `frontend_developer`: Path-restricted file edits under `apps/web` inside the isolated task workspace + `run_project_tests`.
4. `backend_developer`: Path-restricted file edits under `apps/api` inside the isolated task workspace + `run_project_tests`.
5. `database_engineer`: Schema/migration verification and isolation checks (`read_repo_file`, `list_repo_tree`, `create_task_branch`).
6. `qa_engineer`: Executes `run_project_tests` and `search_repo_code`; failing QA returns the task to the responsible developer agent within configured `max_retries` (default 3).
7. `security_engineer`: Runs `run_static_security_scan` and diff/RBAC inspection; blocks downstream release on unresolved critical/high findings.
8. `devops_engineer`: Stages branches/commits/PRs via `GitHubAdapter` or `MockGitHubAdapter`, validates readiness, and writes rollback notes. *Never authorizes production deployment.*

---

## 4. Central Orchestrator & Checkpointing Engine

Implemented in `apps/api/app/agents/orchestrator.py` and `apps/api/app/agents/checkpoint.py`:
- **Graph Topology:** `analyze_ticket -> [clarification_pause | plan_tasks] -> design_ui -> implement_work -> qa_verify -> [rework loop | security_review] -> devops_prepare -> await_client_approval`.
- **Durable State:** Every node writes tenant-scoped checkpoints (`organization_id`, `thread_id`, `checkpoint_id`, `parent_checkpoint_id`, state payload, pending writes) into PostgreSQL `checkpoints` and `checkpoint_writes`. Interrupted clarification workflows resume safely via `POST /api/v1/organizations/{org_id}/orchestration/runs/{run_id}/resume`.
- **Windows Host Honesty Notice:** Native `langgraph.graph` imports `ormsgpack` (a compiled `.pyd` binary blocked on some locked-down Windows hosts with Application Control Policy). `is_native_langgraph_available()` inspects import availability live; when blocked, Zyvera OS transparently sets `engine_mode="langgraph_compatible_fallback"` and reports the exact native import reason on `/api/v1/orchestration/engine-status`, `/api/v1/monitoring/overview`, and the UI Control Center without misrepresenting execution mode.

---

## 5. AI Provider Gateway & Vault

- **Encryption:** Provider keys and GitHub tokens are encrypted at rest via `app/core/vault.py` (`cryptography.fernet.Fernet`, derived deterministically when `ZYVERA_VAULT_KEY` is omitted in dev, or directly configured in production via `ZYVERA_VAULT_KEY`). Keys are never returned in API responses (`has_api_key` + `key_hint` only).
- **Providers (`app/core/ai_provider.py`):**
  - `MockProvider` (`provider_name="mock"`): Always enabled for zero-cost local development; explicitly tags responses `is_mock=True`.
  - `OpenAICompatibleProvider` (`openai`, `groq`, `openrouter`, `ollama`): Supports custom `base_url` (including free local Ollama) via `httpx`.
  - `GeminiProvider` & `AnthropicProvider`: Configurable from `/dashboard/settings` by `ADMIN` / `SUPER_ADMIN` using user-supplied keys.

---

## 6. Execution Workspaces & GitHub Integration

Implemented in `apps/api/app/services/workspace_engine.py` and `apps/api/app/services/github_adapter.py`:
- **Isolation Without Docker:** Task runs execute in workspace directories (`TaskWorkspaceEngine`) with strict path normalization preventing directory traversal (`..`) outside the repository root, reading only non-secret files and running bounded allowlisted commands (`pytest`, `npm test`, `tsc`, `eslint`, `alembic check`) under configurable timeouts.
- **GitHub Adapter Modes:**
  - `auth_mode="mock"`: `MockGitHubAdapter` generates deterministic simulated PR numbers/URLs flagged clearly as mock.
  - `auth_mode="pat"` / `"github_app"`: `GitHubAdapter` executes authenticated REST calls against `https://api.github.com` (branch ref creation, file blob commits, pull requests).

---

## 7. Environment Configuration Reference

### Backend (`apps/api/.env` — never committed)
- `DATABASE_URL=postgresql+psycopg://zyvera_app:<PASSWORD>@127.0.0.1:5432/zyvera_os`
- `DATABASE_SYNC_URL=postgresql+psycopg://zyvera_app:<PASSWORD>@127.0.0.1:5432/zyvera_os`
- `JWT_SECRET_KEY=<at-least-32-character-random-secret>`
- `ZYVERA_VAULT_KEY=<optional-fernet-base64-key>`
- `CORS_ORIGINS=["http://127.0.0.1:3000","http://localhost:3000"]`
- `POSTGRES_LIBPQ_BIN=C:\Program Files\PostgreSQL\17\bin`
- `ENVIRONMENT=development`

### Frontend (`apps/web/.env.local` — never committed)
- `NEXT_PUBLIC_API_URL=http://127.0.0.1:8000`
- `NODE_ENV=development` (use `production` when serving TLS in deployment so session cookies carry `Secure`)

---

## 8. Troubleshooting (Windows 11)

1. **`psycopg` Async Error (`ProactorEventLoop cannot run psycopg async`):**  
   Start Uvicorn with `--loop app.db.session:selector_loop_factory`.
2. **Windows Application Control Blocking `.exe` Venv Wrappers or Native `.pyd` Wheels:**  
   Always execute tools through `.\.venv\Scripts\python.exe -m <module>` (e.g., `-m alembic`, `-m pytest`, `-m uvicorn`), and keep `postgresql+psycopg://` (pure-Python `psycopg` 3 + signed PostgreSQL 17 `libpq.dll`) rather than unsigned C extensions (`asyncpg`, `psycopg_binary`).
3. **`alembic check` Detects Extra `checkpoints` / `checkpoint_writes` Changes:**  
   Managed via `include_object` in `apps/api/alembic/env.py`; do not drop those tables.

---

## 9. Production-Readiness Checklist (Pre-Deployment)

Before pointing Zyvera OS at any remote environment:
1. Set unique high-entropy `JWT_SECRET_KEY`, explicit `ZYVERA_VAULT_KEY`, and strict production `CORS_ORIGINS` (HTTPS origins only).
2. Run Next.js with `NODE_ENV=production` over TLS so `zyvera_session` carries `Secure` + `HttpOnly` + `SameSite=lax`.
3. Migrate `apps/web/src/middleware.ts` to Next.js 16 `proxy.ts` convention when ready (currently functional, emits deprecation notice at build time).
4. Configure real GitHub PAT/App tokens per project and real AI provider credentials in the Admin Gateway (`/dashboard/settings`) if moving beyond `MockProvider` / `MockGitHubAdapter`.
5. Keep human deployment approval enforced on `/dashboard/approvals` (`ADMIN` / `SUPER_ADMIN`).
