"""Unit tests verifying resilient JSON extraction from real external LLM outputs."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.agents.orchestrator import _coerce_str_list, _normalize_agent_type, _safe_estimated_minutes
from app.agents.workers import (
    AgentTaskInput,
    ProjectManagerAgent,
    _collect_relevant_repo_snippets,
    _extract_json_object,
    _synthesize_default_subtasks,
)
from app.core.ai_provider import AIResponse


class _StubTools:
    def __init__(self, files: dict[str, str]) -> None:
        self.files = files

    async def invoke(self, tool_id: str, **kwargs):
        if tool_id == "read_ticket":
            return {"ticket_number": "ZVRTST1-2", "title": "Changing text type", "ticket_type": "FEATURE"}
        if tool_id == "read_project":
            return {"name": "zeleris", "project_key": "ZVRTST1"}
        if tool_id == "inspect_repo_tree":
            return list(self.files.keys())
        if tool_id == "read_repo_file":
            return self.files[kwargs["path"]]
        raise KeyError(tool_id)


@pytest.mark.asyncio
async def test_pm_never_pauses_without_explicit_marker_and_collects_snippets(monkeypatch: pytest.MonkeyPatch) -> None:
    agent = ProjectManagerAgent()

    async def _fake_load(self, _db):
        return SimpleNamespace(identifier="pm_001")

    async def _fake_invoke(self, _db, *, definition, task_input, prompt):
        return (
            AIResponse(
                request_id="req-test-1",
                content='{"needs_clarification": true, "clarification_questions": ["Which font?"], "summary": "Needs font details"}',
                provider="nvidia",
                model="test-model",
                is_mock=False,
            ),
            {"provider": "nvidia", "model": "test-model"},
        )

    monkeypatch.setattr(ProjectManagerAgent, "_load_runtime_definition", _fake_load)
    monkeypatch.setattr(ProjectManagerAgent, "_invoke_model_with_meta", _fake_invoke)

    tools = _StubTools(
        {
            "README.md": "# Zeleris",
            "src/styles.css": "body { font-family: Inter; }",
            "logo.png": "binary",
        }
    )
    out = await agent.execute(
        db=None,  # type: ignore[arg-type]
        definition=SimpleNamespace(identifier="pm_001"),  # type: ignore[arg-type]
        task_input=AgentTaskInput(
            organization_id=uuid.uuid4(),
            project_id=uuid.uuid4(),
            ticket_id=uuid.uuid4(),
            task_id=uuid.uuid4(),
            orchestration_run_id=uuid.uuid4(),
            assigned_role="project_manager",
            requirement_context="changing text type: change the text type of it to fully arial",
        ),
        tools=tools,  # type: ignore[arg-type]
    )
    assert out.status == "completed"
    assert out.detailed_result["needs_clarification"] is False
    assert out.detailed_result["clarification_questions"] == []
    assert any(st["agent"] == "frontend_developer" for st in out.detailed_result["subtasks"])

    snippets = await _collect_relevant_repo_snippets(
        list(tools.files.keys()),
        requirement_text="change text font to arial",
        tools=tools,  # type: ignore[arg-type]
        subtask_id=uuid.uuid4(),
        preferred_exts=(".css", ".html"),
    )
    assert "src/styles.css" in snippets
    assert "logo.png" not in snippets
    assert len(_synthesize_default_subtasks("update backend api", ["app.py"])) == 4


def test_orchestrator_normalizes_real_llm_subtask_fields() -> None:
    assert _normalize_agent_type("Frontend Developer") == "frontend_developer"
    assert _normalize_agent_type("UI/UX Designer") == "ui_ux_designer"
    assert _normalize_agent_type("ui/ux") == "ui_ux_designer"
    assert _normalize_agent_type("QA") == "qa_engineer"
    assert _normalize_agent_type("Database Engineer") == "database_engineer"
    assert _normalize_agent_type("unknown-role") == "backend_developer"

    assert _safe_estimated_minutes("30 mins") == 30
    assert _safe_estimated_minutes(None) == 45
    assert _safe_estimated_minutes("1") == 5
    assert _coerce_str_list("Step 1") == ["Step 1"]
    assert _coerce_str_list(["A", "", None, "B"]) == ["A", "B"]


def test_extract_json_object_handles_fences_prose_commas_and_truncation() -> None:
    # 1. Fenced JSON followed by prose containing curly braces (previously broke greedy regex)
    raw_with_trailing_braces = (
        "Here is your plan:\n```json\n"
        '{"summary": "Update font family to Arial", "needs_clarification": false, "subtasks": [{"title": "Update CSS", "agent": "frontend_developer"}]}\n'
        "```\nNote: keep `{body}` font tokens clean."
    )
    parsed = _extract_json_object(raw_with_trailing_braces)
    assert parsed["summary"] == "Update font family to Arial"
    assert len(parsed["subtasks"]) == 1

    # 2. Trailing commas inside JSON
    raw_trailing_comma = '{"summary": "Clean trailing commas", "risks": ["minor",],}'
    parsed2 = _extract_json_object(raw_trailing_comma)
    assert parsed2["summary"] == "Clean trailing commas"
    assert parsed2["risks"] == ["minor"]

    # 3. Truncated mid-response at max_tokens should salvage summary & complete subtasks without raising
    raw_truncated = (
        '{"summary": "Arial typography migration", "needs_clarification": false, '
        '"subtasks": [{"title": "Update globals.css", "agent": "frontend_developer"}, {"title": "Broken'
    )
    parsed3 = _extract_json_object(raw_truncated)
    assert parsed3["summary"] == "Arial typography migration"
    assert parsed3["subtasks"][0]["title"] == "Update globals.css"

    # 4. Completely malformed non-JSON text returns fallback summary without crashing
    parsed4 = _extract_json_object('{"summary": unquoted, line 149 error {broken')
    assert "summary" in parsed4
