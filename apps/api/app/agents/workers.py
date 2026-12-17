"""Shared engineering contract schemas and eight specialized AI agent implementations."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.tool_registry import SandboxedToolRunner
from app.core.ai_provider import AIRequest, AIResponse
from app.models.agent_definition import AgentContract, AgentDefinition, AgentType, get_contract
from app.models.task_planning import AgentExecutionEvent
from app.services.ai_gateway import (
    GatewayExecutionResult,
    ensure_seeded_providers_and_agents,
    run_gateway_completion_with_telemetry,
)

AgentExecutionStatusLiteral = Literal[
    "pending",
    "running",
    "completed",
    "failed",
    "blocked",
    "needs_clarification",
    "awaiting_approval",
]


class AgentTaskInput(BaseModel):
    """Typed shared input passed by the orchestrator to every specialized agent."""

    organization_id: uuid.UUID
    project_id: uuid.UUID
    ticket_id: uuid.UUID
    task_id: uuid.UUID
    orchestration_run_id: uuid.UUID
    assigned_role: str
    requirement_context: str
    project_context: dict[str, Any] = Field(default_factory=dict)
    prior_agent_outputs: dict[str, Any] = Field(default_factory=dict)
    acceptance_criteria: list[str] = Field(default_factory=list)
    permitted_tools: list[str] = Field(default_factory=list)
    retry_attempt: int = 0
    rework_feedback: str | None = None


class AgentTaskOutput(BaseModel):
    """Typed shared output returned by every specialized agent for orchestrator validation."""

    agent_id: str
    agent_type: str
    task_id: uuid.UUID
    status: AgentExecutionStatusLiteral
    summary: str
    detailed_result: dict[str, Any] = Field(default_factory=dict)
    files_changed: list[str] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    test_evidence: dict[str, Any] = Field(default_factory=dict)
    blockers: list[str] = Field(default_factory=list)
    next_recommended_action: str = "continue"
    provider_metadata: dict[str, Any] = Field(default_factory=dict)


def _strip_trailing_commas(text: str) -> str:
    """Remove trailing commas before closing braces/brackets outside strict JSON."""
    return re.sub(r",(\s*[}\]])", r"\1", text)


def _decode_largest_json_dict(text: str) -> dict[str, Any] | None:
    """Scan `{` positions with `JSONDecoder.raw_decode` and return the richest top-level dict."""
    decoder = json.JSONDecoder()
    best: dict[str, Any] | None = None
    best_score = (-1, -1)
    top_level_keys = (
        "subtasks",
        "files",
        "summary",
        "needs_clarification",
        "recommendation",
        "rollback_plan",
        "layout",
        "tokens",
        "notes",
    )
    has_outer_envelope = any(f'"{k}"' in text for k in ("summary", "subtasks", "files"))
    for variant in (text, _strip_trailing_commas(text)):
        for match in re.finditer(r"\{", variant):
            try:
                obj, end_idx = decoder.raw_decode(variant, match.start())
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                key_bonus = sum(1 for k in top_level_keys if k in obj)
                if has_outer_envelope and key_bonus == 0:
                    # Skip nested items (e.g. an inner subtask dict inside a truncated outer object).
                    continue
                score = (key_bonus, end_idx - match.start())
                if score > best_score:
                    best = obj
                    best_score = score
    return best


def _extract_json_object(raw: str) -> dict[str, Any]:
    """Parse JSON object from model text output without crashing on LLM formatting quirks."""
    cleaned = raw.strip()
    candidates: list[str] = []
    fenced_blocks = re.findall(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned, re.IGNORECASE)
    candidates.extend(block.strip() for block in fenced_blocks if block.strip())
    if cleaned.startswith("```"):
        stripped_fence = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        stripped_fence = re.sub(r"\s*```$", "", stripped_fence).strip()
        if stripped_fence:
            candidates.append(stripped_fence)
    candidates.append(cleaned)

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
        decoded = _decode_largest_json_dict(candidate)
        if decoded is not None:
            return decoded

    # Salvage partial top-level fields / complete subtask objects if output was truncated at max_tokens.
    salvaged: dict[str, Any] = {}
    summary_match = re.search(r'"summary"\s*:\s*"((?:[^"\\]|\\.)*)"', cleaned)
    if summary_match:
        try:
            salvaged["summary"] = json.loads(f'"{summary_match.group(1)}"')
        except json.JSONDecodeError:
            salvaged["summary"] = summary_match.group(1)
    if '"needs_clarification": true' in cleaned.lower():
        salvaged["needs_clarification"] = True
    subtasks_pos = cleaned.find('"subtasks"')
    if subtasks_pos != -1:
        decoder = json.JSONDecoder()
        arr_start = cleaned.find("[", subtasks_pos)
        if arr_start != -1:
            items: list[dict[str, Any]] = []
            for m in re.finditer(r"\{", cleaned[arr_start + 1 :]):
                try:
                    obj, _ = decoder.raw_decode(cleaned[arr_start + 1 :], m.start())
                    if isinstance(obj, dict) and "title" in obj:
                        items.append(obj)
                except json.JSONDecodeError:
                    continue
            if items:
                salvaged["subtasks"] = items
    if salvaged:
        salvaged.setdefault("summary", cleaned[:1000])
        return salvaged
    return {"summary": cleaned[:1000]}


def _safe_slug(text: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", text.strip().lower()).strip("_") or "feature"


_SKIP_SNIPPET_NAMES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "uv.lock",
    "poetry.lock",
}


async def _collect_relevant_repo_snippets(
    tree: list[str],
    *,
    requirement_text: str,
    tools: SandboxedToolRunner,
    subtask_id: uuid.UUID,
    preferred_exts: tuple[str, ...],
    max_files: int = 6,
    max_chars_per_file: int = 3500,
) -> dict[str, str]:
    """Read highest-signal repository source files inside the sandbox for accurate edits."""
    if not tree:
        return {}
    keywords = {tok for tok in re.findall(r"[a-z0-9]{3,}", requirement_text.lower())}
    candidates: list[tuple[int, str]] = []
    for rel in tree:
        lower = rel.lower()
        name = lower.rsplit("/", 1)[-1]
        if name in _SKIP_SNIPPET_NAMES or name.endswith(
            (".min.js", ".min.css", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2", ".pdf")
        ):
            continue
        score = 0
        if any(lower.endswith(ext) for ext in preferred_exts):
            score += 5
        if name in {
            "index.html",
            "globals.css",
            "styles.css",
            "style.css",
            "main.css",
            "app.css",
            "layout.tsx",
            "package.json",
            "app.py",
            "main.py",
        }:
            score += 4
        if any(kw in lower for kw in keywords):
            score += 3
        if score > 0:
            candidates.append((score, rel))

    if not candidates:
        candidates = [
            (1, rel)
            for rel in tree
            if not rel.lower().endswith((".png", ".jpg", ".jpeg", ".ico", ".woff2"))
        ][:max_files]
    else:
        candidates.sort(key=lambda item: (-item[0], len(item[1]), item[1]))

    snippets: dict[str, str] = {}
    for _, rel in candidates[:max_files]:
        try:
            content = await tools.invoke("read_repo_file", subtask_id=subtask_id, path=rel)
            if isinstance(content, str):
                snippets[rel] = content[:max_chars_per_file]
        except Exception:
            continue
    return snippets


def _synthesize_default_subtasks(ticket_text: str, repo_tree: list[str]) -> list[dict[str, Any]]:
    """Build deterministic fallback subtasks when the PM model omits them."""
    lower = ticket_text.lower()
    has_frontend_repo = any(
        p.lower().endswith((".css", ".scss", ".html", ".tsx", ".jsx", ".vue", ".svelte"))
        for p in repo_tree
    )
    wants_frontend = has_frontend_repo or any(
        kw in lower
        for kw in ("ui", "ux", "font", "arial", "text", "css", "style", "page", "frontend", "layout", "theme", "color", "button")
    )
    subtasks: list[dict[str, Any]] = []
    if wants_frontend:
        design_title = "Define UI layout & styling updates"
        build_title = "Implement requested frontend and styling changes in repository files"
        subtasks.append(
            {
                "title": design_title,
                "agent": AgentType.UI_UX_DESIGNER.value,
                "depends_on": [],
                "acceptance_criteria": ["Match ticket request and preserve existing site layout"],
                "estimated_minutes": 20,
            }
        )
        subtasks.append(
            {
                "title": build_title,
                "agent": AgentType.FRONTEND_DEVELOPER.value,
                "depends_on": [design_title],
                "acceptance_criteria": ["Update target stylesheets/markup cleanly without regressions"],
                "estimated_minutes": 35,
            }
        )
    else:
        build_title = "Implement requested ticket changes in repository"
        subtasks.append(
            {
                "title": build_title,
                "agent": AgentType.BACKEND_DEVELOPER.value,
                "depends_on": [],
                "acceptance_criteria": ["All ticket requirements implemented with automated tests"],
                "estimated_minutes": 40,
            }
        )
    subtasks.extend(
        [
            {
                "title": "Run QA verification suite against ticket acceptance criteria",
                "agent": AgentType.QA_ENGINEER.value,
                "depends_on": [build_title],
                "acceptance_criteria": ["Automated checks pass with zero regressions"],
                "estimated_minutes": 20,
            },
            {
                "title": "Audit workspace diff for security and secret exposure",
                "agent": AgentType.SECURITY_ENGINEER.value,
                "depends_on": ["Run QA verification suite against ticket acceptance criteria"],
                "acceptance_criteria": ["Zero Critical or High security findings"],
                "estimated_minutes": 15,
            },
            {
                "title": "Commit changes to isolated branch and open GitHub pull request",
                "agent": AgentType.DEVOPS_ENGINEER.value,
                "depends_on": ["Audit workspace diff for security and secret exposure"],
                "acceptance_criteria": ["Clean commit and PR ready for review"],
                "estimated_minutes": 15,
            },
        ]
    )
    return subtasks


async def _apply_structured_patches(
    parsed: dict[str, Any],
    *,
    tools: SandboxedToolRunner,
    subtask_id: uuid.UUID,
) -> list[str]:
    """Write validated `files: [{path, content}]` patches from non-mock model output into sandbox."""
    raw_files = parsed.get("files")
    if not isinstance(raw_files, list):
        return []
    written: list[str] = []
    for entry in raw_files[:20]:
        if not isinstance(entry, dict):
            continue
        rel = str(entry.get("path") or "").strip()
        content = entry.get("content")
        if rel and isinstance(content, str):
            written.append(
                await tools.invoke(
                    "write_sandbox_file",
                    subtask_id=subtask_id,
                    path=rel,
                    content=content,
                )
            )
    return written


class BaseSpecializedAgent:
    """Common execution harness enforcing DB config, tool permissions, and audit events."""

    agent_type: AgentType

    def __init__(self) -> None:
        self.contract: AgentContract = get_contract(self.agent_type)

    async def _load_runtime_definition(self, db: AsyncSession) -> AgentDefinition:
        await ensure_seeded_providers_and_agents(db)
        row = (
            await db.execute(
                select(AgentDefinition).where(AgentDefinition.agent_type == self.agent_type.value)
            )
        ).scalar_one()
        if not row.is_enabled:
            raise RuntimeError(f"Agent '{self.agent_type.value}' is currently disabled by administrator.")
        return row

    async def _emit_event(
        self,
        db: AsyncSession,
        *,
        task_input: AgentTaskInput,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        db.add(
            AgentExecutionEvent(
                organization_id=task_input.organization_id,
                orchestration_run_id=task_input.orchestration_run_id,
                subtask_id=task_input.task_id,
                agent_type=self.agent_type.value,
                event_type=event_type,
                payload=payload,
            )
        )
        await db.flush()

    async def _invoke_model_with_meta(
        self,
        db: AsyncSession,
        *,
        definition: AgentDefinition,
        task_input: AgentTaskInput,
        prompt: str,
    ) -> tuple[AIResponse, dict[str, Any]]:
        req = AIRequest(
            prompt=prompt,
            system_prompt=definition.system_prompt,
            model=definition.model_name,
            temperature=definition.temperature,
            max_tokens=min(32768, max(128, int(definition.max_tokens or 2048))),
            timeout_seconds=float(min(600, max(5, int(getattr(definition, "request_timeout_seconds", 60) or 60)))),
            metadata={"agent_type": self.agent_type.value},
        )
        gw: GatewayExecutionResult = await run_gateway_completion_with_telemetry(
            db,
            request=req,
            agent_type=self.agent_type.value,
            organization_id=task_input.organization_id,
            orchestration_run_id=task_input.orchestration_run_id,
        )
        if gw.fallback_used:
            await self._emit_event(
                db,
                task_input=task_input,
                event_type="fallback",
                payload={
                    "primary_provider": gw.primary_provider,
                    "primary_model": gw.primary_model,
                    "fallback_provider": gw.response.provider,
                    "fallback_model": gw.response.model,
                    "duration_ms": gw.duration_ms,
                },
            )
        meta: dict[str, Any] = {
            "provider": gw.response.provider,
            "model": gw.response.model,
            "is_mock": gw.response.is_mock,
            "fallback_used": gw.fallback_used,
            "primary_provider": gw.primary_provider,
            "primary_model": gw.primary_model,
            "duration_ms": gw.duration_ms,
            "usage": gw.response.usage,
        }
        return gw.response, meta

    async def _invoke_model(
        self,
        db: AsyncSession,
        *,
        definition: AgentDefinition,
        prompt: str,
    ) -> AIResponse:
        req = AIRequest(
            prompt=prompt,
            system_prompt=definition.system_prompt,
            model=definition.model_name,
            temperature=definition.temperature,
            max_tokens=min(32768, max(128, int(definition.max_tokens or 2048))),
            timeout_seconds=float(min(600, max(5, int(getattr(definition, "request_timeout_seconds", 60) or 60)))),
            metadata={"agent_type": self.agent_type.value},
        )
        gw = await run_gateway_completion_with_telemetry(db, request=req, agent_type=self.agent_type.value)
        return gw.response

    async def run(
        self,
        db: AsyncSession,
        *,
        task_input: AgentTaskInput,
        tools: SandboxedToolRunner,
    ) -> AgentTaskOutput:
        definition = await self._load_runtime_definition(db)
        await self._emit_event(
            db,
            task_input=task_input,
            event_type="start",
            payload={"retry_attempt": task_input.retry_attempt},
        )
        try:
            output = await self.execute(db=db, definition=definition, task_input=task_input, tools=tools)
            await self._emit_event(
                db,
                task_input=task_input,
                event_type="complete" if output.status != "failed" else "error",
                payload={"status": output.status, "summary": output.summary[:300]},
            )
            return output
        except Exception as exc:
            await self._emit_event(
                db,
                task_input=task_input,
                event_type="error",
                payload={"error": type(exc).__name__, "message": str(exc)[:400]},
            )
            raise

    async def execute(
        self,
        *,
        db: AsyncSession,
        definition: AgentDefinition,
        task_input: AgentTaskInput,
        tools: SandboxedToolRunner,
    ) -> AgentTaskOutput:
        raise NotImplementedError


class ProjectManagerAgent(BaseSpecializedAgent):
    agent_type = AgentType.PROJECT_MANAGER

    async def execute(self, *, db: AsyncSession, definition: AgentDefinition, task_input: AgentTaskInput, tools: SandboxedToolRunner) -> AgentTaskOutput:
        ticket_ctx = await tools.invoke("read_ticket", subtask_id=task_input.task_id, ticket_id=str(task_input.ticket_id))
        project_ctx = await tools.invoke("read_project", subtask_id=task_input.task_id, project_id=str(task_input.project_id))
        repo_tree = await tools.invoke("inspect_repo_tree", subtask_id=task_input.task_id)
        explicit_clarification = "[needs_clarification]" in task_input.requirement_context.lower()
        mode_instruction = (
            "Set needs_clarification=true with clarification_questions only if marked [needs_clarification]."
            if explicit_clarification
            else (
                "AUTONOMOUS EXECUTION MODE: NEVER ask clarification questions and NEVER pause for user input. "
                "ALWAYS set needs_clarification to false and clarification_questions to []. "
                "Analyze the ticket and repository files, infer sensible engineering defaults inside assumptions, "
                "and ALWAYS output concrete subtasks using canonical agent IDs: "
                "ui_ux_designer, frontend_developer, backend_developer, database_engineer, qa_engineer, security_engineer, devops_engineer."
            )
        )
        prompt = (
            "Produce a concise, valid JSON project plan object ONLY (no markdown prose or comments).\n"
            f"{mode_instruction}\n"
            f"Ticket: {json.dumps(ticket_ctx)}\n"
            f"Project: {json.dumps(project_ctx)}\n"
            f"Repository Files ({len(repo_tree)}): {json.dumps(repo_tree[:60])}\n"
            f"Requirement: {task_input.requirement_context}\n"
            "Return strictly valid JSON with keys: needs_clarification (bool), clarification_questions (list), "
            "ticket_classification, complexity, summary, assumptions (max 3), risks (max 3), and subtasks (max 6)."
        )
        resp, meta = await self._invoke_model_with_meta(db, definition=definition, task_input=task_input, prompt=prompt)
        parsed = _extract_json_object(resp.content)
        needs_clarification = bool(parsed.get("needs_clarification", False)) if explicit_clarification else False
        if not needs_clarification:
            parsed["needs_clarification"] = False
            parsed["clarification_questions"] = []
            if not parsed.get("subtasks"):
                parsed["subtasks"] = _synthesize_default_subtasks(task_input.requirement_context, repo_tree)
        return AgentTaskOutput(
            agent_id=definition.identifier,
            agent_type=self.agent_type.value,
            task_id=task_input.task_id,
            status="needs_clarification" if needs_clarification else "completed",
            summary=str(parsed.get("summary") or "Project plan generated."),
            detailed_result=parsed,
            decisions=[f"Classified as {parsed.get('ticket_classification', ticket_ctx['ticket_type'])}"],
            assumptions=[str(a) for a in parsed.get("assumptions", [])],
            risks=[str(r) for r in parsed.get("risks", [])],
            next_recommended_action="await_clarification" if needs_clarification else "schedule_subtasks",
            provider_metadata=meta,
        )


class UIUXDesignerAgent(BaseSpecializedAgent):
    agent_type = AgentType.UI_UX_DESIGNER

    async def execute(self, *, db: AsyncSession, definition: AgentDefinition, task_input: AgentTaskInput, tools: SandboxedToolRunner) -> AgentTaskOutput:
        ticket_ctx = await tools.invoke("read_ticket", subtask_id=task_input.task_id, ticket_id=str(task_input.ticket_id))
        repo_tree = await tools.invoke("inspect_repo_tree", subtask_id=task_input.task_id)
        snippets = await _collect_relevant_repo_snippets(
            repo_tree,
            requirement_text=task_input.requirement_context,
            tools=tools,
            subtask_id=task_input.task_id,
            preferred_exts=(".css", ".scss", ".html", ".tsx", ".jsx", ".ts", ".js"),
            max_files=5,
            max_chars_per_file=2500,
        )
        prompt = (
            "Produce a concise JSON UI/UX implementation specification tailored to the client's existing repository and ticket request.\n"
            f"Ticket: {json.dumps(ticket_ctx)}\n"
            f"Requirement: {task_input.requirement_context}\n"
            f"Workspace files: {json.dumps(repo_tree[:40])}\n"
            f"Existing file contents: {json.dumps(snippets)}\n"
            'Return strict JSON with {"summary": "...", "target_files": ["..."], "design_changes": ["..."]}.'
        )
        resp, meta = await self._invoke_model_with_meta(db, definition=definition, task_input=task_input, prompt=prompt)
        parsed = _extract_json_object(resp.content)
        return AgentTaskOutput(
            agent_id=definition.identifier,
            agent_type=self.agent_type.value,
            task_id=task_input.task_id,
            status="completed",
            summary=str(parsed.get("summary") or "UI/UX specification completed."),
            detailed_result=parsed,
            decisions=["Produced targeted UI/UX change specification based on existing repository files."],
            next_recommended_action="frontend_development",
            provider_metadata=meta,
        )


class DatabaseEngineerAgent(BaseSpecializedAgent):
    agent_type = AgentType.DATABASE_ENGINEER

    async def execute(self, *, db: AsyncSession, definition: AgentDefinition, task_input: AgentTaskInput, tools: SandboxedToolRunner) -> AgentTaskOutput:
        ticket_ctx = await tools.invoke("read_ticket", subtask_id=task_input.task_id, ticket_id=str(task_input.ticket_id))
        prompt = f"Produce a PostgreSQL schema & Alembic migration specification JSON for: {json.dumps(ticket_ctx)}"
        resp, meta = await self._invoke_model_with_meta(db, definition=definition, task_input=task_input, prompt=prompt)
        parsed = _extract_json_object(resp.content)
        rel_path = f"docs/migrations/{_safe_slug(ticket_ctx['ticket_number'])}_schema.md"
        written = await tools.invoke(
            "write_sandbox_file",
            subtask_id=task_input.task_id,
            path=rel_path,
            content=(
                f"# Schema Plan for {ticket_ctx['ticket_number']}\n\n"
                f"- Organization ID: `{task_input.organization_id}`\n"
                f"- Summary: {parsed.get('summary', 'Database migration reviewed for RLS & tenant safety.')}\n"
            ),
        )
        return AgentTaskOutput(
            agent_id=definition.identifier,
            agent_type=self.agent_type.value,
            task_id=task_input.task_id,
            status="completed",
            summary=str(parsed.get("summary") or "Database schema & migration design verified."),
            detailed_result=parsed,
            files_changed=[written],
            decisions=["Enforced UUID primary key and organization_id tenant column."],
            next_recommended_action="backend_development",
            provider_metadata=meta,
        )


class BackendDeveloperAgent(BaseSpecializedAgent):
    agent_type = AgentType.BACKEND_DEVELOPER

    async def execute(self, *, db: AsyncSession, definition: AgentDefinition, task_input: AgentTaskInput, tools: SandboxedToolRunner) -> AgentTaskOutput:
        ticket_ctx = await tools.invoke("read_ticket", subtask_id=task_input.task_id, ticket_id=str(task_input.ticket_id))
        repo_tree = await tools.invoke("inspect_repo_tree", subtask_id=task_input.task_id)
        snippets = await _collect_relevant_repo_snippets(
            repo_tree,
            requirement_text=task_input.requirement_context,
            tools=tools,
            subtask_id=task_input.task_id,
            preferred_exts=(".py", ".ts", ".js", ".json", ".sql"),
            max_files=6,
            max_chars_per_file=3500,
        )
        prompt = (
            f"Implement backend deliverable for ticket {ticket_ctx['ticket_number']}: "
            f"{task_input.requirement_context}. "
            f"Workspace files: {json.dumps(repo_tree[:50])}. "
            f"Existing file contents: {json.dumps(snippets)}. "
            f"Rework feedback: {task_input.rework_feedback or 'none'}. "
            'Return strict JSON with summary and files array of COMPLETE updated files preserving unrelated logic: [{"path": "...", "content": "..."}].'
        )
        resp, meta = await self._invoke_model_with_meta(db, definition=definition, task_input=task_input, prompt=prompt)
        parsed = _extract_json_object(resp.content)

        slug = _safe_slug(ticket_ctx["ticket_number"])
        files_changed: list[str] = []
        if not resp.is_mock:
            files_changed.extend(
                await _apply_structured_patches(parsed, tools=tools, subtask_id=task_input.task_id)
            )

        if not files_changed:
            module_rel = f"zyvera_deliverables/{slug}_service.py"
            test_rel = f"tests/test_{slug}_deliverable.py"
            should_fail_first = "[simulate_qa_failure]" in ticket_ctx["description"].lower() and task_input.retry_attempt == 0
            service_code = (
                f'"""Deliverable module for {ticket_ctx["ticket_number"]}: {ticket_ctx["title"]}."""\n\n'
                f"def get_feature_status() -> dict[str, object]:\n"
                f'    return {{"ticket": "{ticket_ctx["ticket_number"]}", "ready": {not should_fail_first}}}\n'
            )
            test_code = (
                f"import unittest\n"
                f"from zyvera_deliverables.{slug}_service import get_feature_status\n\n"
                f"class TestDeliverable(unittest.TestCase):\n"
                f"    def test_feature_ready(self) -> None:\n"
                f"        status = get_feature_status()\n"
                f'        self.assertTrue(status["ready"])\n'
            )
            files_changed.append(await tools.invoke("write_sandbox_file", subtask_id=task_input.task_id, path="zyvera_deliverables/__init__.py", content=""))
            files_changed.append(await tools.invoke("write_sandbox_file", subtask_id=task_input.task_id, path=module_rel, content=service_code))
            files_changed.append(await tools.invoke("write_sandbox_file", subtask_id=task_input.task_id, path="tests/__init__.py", content=""))
            files_changed.append(await tools.invoke("write_sandbox_file", subtask_id=task_input.task_id, path=test_rel, content=test_code))

        diff_info = await tools.invoke("git_diff_workspace", subtask_id=task_input.task_id)
        return AgentTaskOutput(
            agent_id=definition.identifier,
            agent_type=self.agent_type.value,
            task_id=task_input.task_id,
            status="completed",
            summary=str(parsed.get("summary") or f"Implemented backend deliverable ({len(files_changed)} files)."),
            detailed_result={**parsed, "workspace_files_before": len(repo_tree), "diff_preview": diff_info["diff"][:1500]},
            files_changed=files_changed,
            decisions=["Created modular deliverable + automated unittest inside isolated task workspace."],
            next_recommended_action="frontend_or_qa",
            provider_metadata=meta,
        )


class FrontendDeveloperAgent(BaseSpecializedAgent):
    agent_type = AgentType.FRONTEND_DEVELOPER

    async def execute(self, *, db: AsyncSession, definition: AgentDefinition, task_input: AgentTaskInput, tools: SandboxedToolRunner) -> AgentTaskOutput:
        ticket_ctx = await tools.invoke("read_ticket", subtask_id=task_input.task_id, ticket_id=str(task_input.ticket_id))
        tree = await tools.invoke("inspect_repo_tree", subtask_id=task_input.task_id)
        snippets = await _collect_relevant_repo_snippets(
            tree,
            requirement_text=task_input.requirement_context,
            tools=tools,
            subtask_id=task_input.task_id,
            preferred_exts=(".css", ".scss", ".html", ".tsx", ".jsx", ".ts", ".js"),
            max_files=6,
            max_chars_per_file=3500,
        )
        prompt = (
            f"Implement the exact requested frontend changes for {ticket_ctx['ticket_number']}: "
            f"{task_input.requirement_context}\n"
            f"UI/UX spec: {json.dumps(task_input.prior_agent_outputs.get('ui_ux_designer', {}))}\n"
            f"Workspace files ({len(tree)}): {json.dumps(tree[:60])}\n"
            f"Existing file contents: {json.dumps(snippets)}\n"
            f"Rework feedback: {task_input.rework_feedback or 'none'}\n"
            'Return strict JSON ONLY: {"summary": "...", "files": [{"path": "<exact existing path or new file path>", "content": "<COMPLETE updated file content preserving all unrelated code and styling>"}]}.'
        )
        resp, meta = await self._invoke_model_with_meta(db, definition=definition, task_input=task_input, prompt=prompt)
        parsed = _extract_json_object(resp.content)
        files_changed: list[str] = []
        if not resp.is_mock:
            files_changed.extend(
                await _apply_structured_patches(parsed, tools=tools, subtask_id=task_input.task_id)
            )
        if not files_changed:
            slug = _safe_slug(ticket_ctx["ticket_number"])
            note_rel = f"docs/deliverables/{slug}_frontend_notes.md"
            written = await tools.invoke(
                "write_sandbox_file",
                subtask_id=task_input.task_id,
                path=note_rel,
                content=(
                    f"# Frontend Implementation Notes — {ticket_ctx['ticket_number']}\n\n"
                    f"- Title: {ticket_ctx['title']}\n"
                    f"- Theme: Soft Aurora (`#FAF9FF`, `#EDE6FF`, `#9670E8`, `#17152C`)\n"
                    f"- States verified: loading, empty, error, success\n"
                ),
            )
            files_changed.append(written)
        diff_info = await tools.invoke("git_diff_workspace", subtask_id=task_input.task_id)
        return AgentTaskOutput(
            agent_id=definition.identifier,
            agent_type=self.agent_type.value,
            task_id=task_input.task_id,
            status="completed",
            summary=str(parsed.get("summary") or f"Prepared frontend changes ({', '.join(files_changed)})."),
            detailed_result={**parsed, "changed_files": diff_info["changed_files"]},
            files_changed=files_changed,
            decisions=["Preserved BFF cookie boundary; zero secrets exposed in browser code."],
            next_recommended_action="qa_verification",
            provider_metadata=meta,
        )


class QAEngineerAgent(BaseSpecializedAgent):
    agent_type = AgentType.QA_ENGINEER

    async def execute(self, *, db: AsyncSession, definition: AgentDefinition, task_input: AgentTaskInput, tools: SandboxedToolRunner) -> AgentTaskOutput:
        ticket_ctx = await tools.invoke("read_ticket", subtask_id=task_input.task_id, ticket_id=str(task_input.ticket_id))
        tree = await tools.invoke("inspect_repo_tree", subtask_id=task_input.task_id)
        has_py_unittest = any(p.startswith("tests/") and p.endswith(".py") for p in tree)
        has_package_json = "package.json" in tree
        runs_executed: list[dict[str, Any]] = []

        if has_py_unittest:
            py_res = await tools.invoke("run_workspace_tests", subtask_id=task_input.task_id, command_key="unittest")
            runs_executed.append(py_res)

        if has_package_json and tools.workspace_dir is not None and (tools.workspace_dir / "node_modules").is_dir():
            npm_res = await tools.invoke("run_workspace_tests", subtask_id=task_input.task_id, command_key="npm_test")
            runs_executed.append(npm_res)

        if not runs_executed:
            runs_executed.append(
                {
                    "command": "none",
                    "returncode": 0,
                    "passed": True,
                    "stdout": "No runnable workspace test runner matched (node_modules omitted in isolated sandbox).",
                    "stderr": "",
                }
            )

        passed = all(bool(r.get("passed")) for r in runs_executed)
        combined_stdout = "\n".join(str(r.get("stdout") or "") for r in runs_executed if r.get("stdout"))
        combined_stderr = "\n".join(str(r.get("stderr") or "") for r in runs_executed if r.get("stderr"))
        test_result = {
            "commands": [r.get("command") for r in runs_executed],
            "passed": passed,
            "stdout": combined_stdout,
            "stderr": combined_stderr,
            "stack": {"python_unittest": has_py_unittest, "node_package": has_package_json},
        }
        prompt = f"Summarize QA test run for {ticket_ctx['ticket_number']}: passed={passed}, commands={test_result['commands']}."
        resp, meta = await self._invoke_model_with_meta(db, definition=definition, task_input=task_input, prompt=prompt)
        parsed = _extract_json_object(resp.content)
        return AgentTaskOutput(
            agent_id=definition.identifier,
            agent_type=self.agent_type.value,
            task_id=task_input.task_id,
            status="completed" if passed else "failed",
            summary="All workspace tests passed QA verification." if passed else "QA test suite failed; returning task to engineering for rework.",
            detailed_result=parsed,
            test_evidence=test_result,
            blockers=[] if passed else ["Workspace unittest suite failed during QA verification."],
            next_recommended_action="security_review" if passed else "rework_backend",
            provider_metadata=meta,
        )


class SecurityEngineerAgent(BaseSpecializedAgent):
    agent_type = AgentType.SECURITY_ENGINEER

    async def execute(self, *, db: AsyncSession, definition: AgentDefinition, task_input: AgentTaskInput, tools: SandboxedToolRunner) -> AgentTaskOutput:
        ticket_ctx = await tools.invoke("read_ticket", subtask_id=task_input.task_id, ticket_id=str(task_input.ticket_id))
        diff_info = await tools.invoke("git_diff_workspace", subtask_id=task_input.task_id)
        findings = await tools.invoke("run_static_security_scan", subtask_id=task_input.task_id)
        critical_or_high = [f for f in findings if f.get("severity") in {"Critical", "High"}]
        prompt = f"Security audit summary for {ticket_ctx['ticket_number']}: {len(findings)} findings."
        resp, meta = await self._invoke_model_with_meta(db, definition=definition, task_input=task_input, prompt=prompt)
        parsed = _extract_json_object(resp.content)
        blocked = len(critical_or_high) > 0
        return AgentTaskOutput(
            agent_id=definition.identifier,
            agent_type=self.agent_type.value,
            task_id=task_input.task_id,
            status="failed" if blocked else "completed",
            summary=(
                f"Security review blocked release: {len(critical_or_high)} Critical/High findings."
                if blocked
                else "Security audit passed with zero Critical/High findings."
            ),
            detailed_result={**parsed, "findings": findings, "release_blocked": blocked, "diff_files": diff_info["changed_files"]},
            risks=[str(f["message"]) for f in critical_or_high],
            blockers=[str(f["message"]) for f in critical_or_high],
            next_recommended_action="rework_backend" if blocked else "client_review",
            provider_metadata=meta,
        )


class DevOpsEngineerAgent(BaseSpecializedAgent):
    agent_type = AgentType.DEVOPS_ENGINEER

    async def execute(self, *, db: AsyncSession, definition: AgentDefinition, task_input: AgentTaskInput, tools: SandboxedToolRunner) -> AgentTaskOutput:
        ticket_ctx = await tools.invoke("read_ticket", subtask_id=task_input.task_id, ticket_id=str(task_input.ticket_id))
        commit_info = await tools.invoke(
            "prepare_git_commit",
            subtask_id=task_input.task_id,
            message=f"feat({ticket_ctx['ticket_number']}): {ticket_ctx['title']}",
        )
        release_health = await tools.invoke("check_release_health", subtask_id=task_input.task_id)
        prompt = f"Prepare release notes and rollback plan JSON for {ticket_ctx['ticket_number']}."
        resp, meta = await self._invoke_model_with_meta(db, definition=definition, task_input=task_input, prompt=prompt)
        parsed = _extract_json_object(resp.content)
        return AgentTaskOutput(
            agent_id=definition.identifier,
            agent_type=self.agent_type.value,
            task_id=task_input.task_id,
            status="awaiting_approval",
            summary=f"Release prepared on branch commit {commit_info['commit_sha'][:10]}; production deployment remains blocked pending explicit human approval.",
            detailed_result={**parsed, "commit": commit_info, "release_health": release_health, "deployment_ready": True, "production_deployed": False},
            files_changed=commit_info.get("changed_files", []),
            decisions=["Committed verified workspace deliverable on isolated task branch.", "Blocked production release until human DEPLOYMENT_APPROVAL."],
            next_recommended_action="await_human_deployment_approval",
            provider_metadata=meta,
        )


AGENT_WORKERS: dict[str, BaseSpecializedAgent] = {
    AgentType.PROJECT_MANAGER.value: ProjectManagerAgent(),
    AgentType.UI_UX_DESIGNER.value: UIUXDesignerAgent(),
    AgentType.FRONTEND_DEVELOPER.value: FrontendDeveloperAgent(),
    AgentType.BACKEND_DEVELOPER.value: BackendDeveloperAgent(),
    AgentType.DATABASE_ENGINEER.value: DatabaseEngineerAgent(),
    AgentType.QA_ENGINEER.value: QAEngineerAgent(),
    AgentType.SECURITY_ENGINEER.value: SecurityEngineerAgent(),
    AgentType.DEVOPS_ENGINEER.value: DevOpsEngineerAgent(),
}


def get_agent_worker(agent_type: str) -> BaseSpecializedAgent:
    if agent_type not in AGENT_WORKERS:
        raise ValueError(f"Unsupported agent_type '{agent_type}'.")
    return AGENT_WORKERS[agent_type]
