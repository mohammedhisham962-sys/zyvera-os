# Authentication, RBAC, Persistent Revocation, and Multi-Tenant Isolation

**Component:** `apps/api` and `apps/web`  
**Status:** Implemented & Verified

---

## 1. Authentication & Session Model

- **Password Security:** Passwords are hashed with `bcrypt` (`rounds=12`) via `app/core/security.py`. `password_hash` and plaintext passwords are never returned by API schemas or logged.
- **Email Normalization:** All emails are stripped and lowercased (`normalize_email`) prior to storage and database lookup.
- **JWT Access Tokens:** Signed using `PyJWT` (`HS256`) with `JWT_SECRET_KEY` (minimum 32 characters; placeholders rejected at startup). Tokens carry `sub`, `jti`, `type="access"`, `iat`, `exp`, and optional `org_id`.
- **Browser Session Security:** `apps/web` stores JWTs strictly in an `HttpOnly`, `SameSite=lax` (and `Secure` in production) cookie named `zyvera_session` managed through Next.js `/api/*` BFF route handlers. Client-side JS never receives raw bearer tokens.
- **CSRF Origin Validation:** `apps/web/src/middleware.ts` enforces same-origin `Origin` and `Sec-Fetch-Site` validation on state-changing `/api/*` browser requests (`POST`, `PUT`, `PATCH`, `DELETE`).
- **Persistent Token Revocation:** `POST /api/v1/auth/logout` persists the token `jti` and `expires_at` into PostgreSQL `revoked_tokens` (`RevokedToken` model) in addition to an in-memory cache (`persist_revoked_token`, `is_jti_revoked`), surviving server restarts.
- **Public Registration Safeguard:** `POST /api/v1/auth/register` creates a new client organization and assigns `CLIENT_ADMIN`. Extra fields such as `role` are rejected (`extra="forbid"`), preventing privilege escalation.

---

## 2. Role-Based Access Control (RBAC)

Backend permissions are enforced in `app/core/rbac.py` and `app/api/deps.py`:

| Role | Scope & Permissions |
| :--- | :--- |
| `SUPER_ADMIN` | Full platform administration across all organizations, including global agent/provider configuration, platform roles, and deployment releases. |
| `ADMIN` | Agency operations across client organizations, agent orchestration triggers, provider/agent tuning, monitoring, and deployment approval (`READY_TO_DEPLOY`, `DEPLOYED`). |
| `PROJECT_MANAGER` | Manage assigned organization projects, repository configs, ticket transitions, and orchestration execution within authorized organizations. |
| `DEVELOPER` | Read authorized projects/tickets; work on engineering stages (`IN_PROGRESS`, `CODE_REVIEW`). |
| `QA_ENGINEER` | Read authorized projects/tickets; verify `TESTING` and flag regressions. |
| `SECURITY_ENGINEER` | Read authorized projects, tickets, workspaces, and audit logs; review `SECURITY_REVIEW` gates. |
| `CLIENT_ADMIN` | Manage own organization's members (`CLIENT_ADMIN`, `CLIENT_MEMBER`), projects, repositories, tickets, clarifications, client deliverable approvals (`CLIENT_REVIEW`), and org audit logs. |
| `CLIENT_MEMBER` | Read own organization's projects and submit/track tickets and clarification responses; cannot manage projects, memberships, or deployment approvals. |

Platform-wide operators also carry `User.platform_role` (`SUPER_ADMIN` or `ADMIN`) so administrative privileges work consistently across organizations without spoofing tenant memberships.

---

## 3. PostgreSQL Row-Level Security (RLS) & Tenant Isolation

Every tenant-owned table enforces fail-closed PostgreSQL RLS (`ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`):
- `organizations` (scoped by `id`)
- `memberships`, `organization_invitations`, `projects`, `project_members`, `project_workflows`, `tickets`, `ticket_comments`, `ticket_transitions`, `ticket_attachments`, `audit_logs`
- `ticket_approvals`, `notifications`
- `orchestration_runs`, `execution_plans`, `subtasks`, `agent_task_assignments`, `agent_execution_events`, `failure_records`, `project_repo_configs`, `task_workspaces`
- `checkpoints`, `checkpoint_writes`

At runtime, `app/db/session.py` exposes transaction-local helpers:
- `set_rls_org_context(db, org_id)` sets `SET LOCAL app.current_org_id = '<uuid>'`.
- `set_rls_bypass(db, True)` sets `SET LOCAL app.bypass_rls = 'on'` only inside verified multi-org directory/admin queries where `principal` membership or global admin role is checked explicitly by Python deps (`resolve_tenant_context`, `require_platform_admin`).
- Without an explicit session setting (`SET LOCAL`), PostgreSQL denies all tenant rows (`current_setting('app.current_org_id', true)` returns empty/null), verified by `test_postgresql_rls_fail_closed_and_org_scoped`.

---

## 4. Approval & Optimistic Concurrency Controls

- **Optimistic Concurrency:** Ticket status transitions accept `expected_version` (`ConflictError` -> `409 Conflict` on stale writes) and lock the row using `.with_for_update(of=Ticket)`.
- **Version-Pinned Approvals:** `TicketApproval` records pin `deliverable_version` and `ticket_version`. Submitting an approval decision with an outdated `expected_deliverable_version` is rejected (`409 Conflict`), and client approval does not bypass the separate `AWAITING_DEPLOYMENT_APPROVAL -> READY_TO_DEPLOY -> DEPLOYED` agency release gate.
- **Audit Logging:** Security, membership, ticket, agent, provider, repository, orchestration, and approval actions are recorded via `record_audit_log` with recursive secret-key filtering.
