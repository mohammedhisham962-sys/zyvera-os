"""Unit tests verifying resilient JSON extraction from real external LLM outputs."""

from __future__ import annotations

from app.agents.workers import _extract_json_object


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
