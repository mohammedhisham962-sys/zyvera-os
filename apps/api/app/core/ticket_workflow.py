"""Canonical ticket workflow definitions shared by schemas, services, and orchestrator.

This module is intentionally pure: it contains the single source of truth for
all Section 16 ticket lifecycle statuses, the strict state transition graph,
role allow-lists, and per-project workflow configuration parsing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.core.rbac import Role

TICKET_STATUSES: tuple[str, ...] = (
    "SUBMITTED",
    "TRIAGE",
    "AWAITING_CLARIFICATION",
    "PLANNED",
    "APPROVED_FOR_DEVELOPMENT",
    "IN_PROGRESS",
    "CODE_REVIEW",
    "TESTING",
    "SECURITY_REVIEW",
    "CLIENT_REVIEW",
    "AWAITING_DEPLOYMENT_APPROVAL",
    "READY_TO_DEPLOY",
    "DEPLOYED",
    "COMPLETED",
    "REJECTED",
    "BLOCKED",
    "CANCELLED",
)

ACTIVE_STATUSES: frozenset[str] = frozenset(
    {
        "SUBMITTED",
        "TRIAGE",
        "AWAITING_CLARIFICATION",
        "PLANNED",
        "APPROVED_FOR_DEVELOPMENT",
        "IN_PROGRESS",
        "CODE_REVIEW",
        "TESTING",
        "SECURITY_REVIEW",
        "CLIENT_REVIEW",
        "AWAITING_DEPLOYMENT_APPROVAL",
        "READY_TO_DEPLOY",
        "DEPLOYED",
    }
)

TERMINAL_STATUSES: frozenset[str] = frozenset({"COMPLETED", "CANCELLED"})

# Canonical static transition graph. BLOCKED and CANCELLED are dynamic.
STATIC_TRANSITIONS: dict[str, frozenset[str]] = {
    "SUBMITTED": frozenset({"TRIAGE"}),
    "TRIAGE": frozenset({"AWAITING_CLARIFICATION", "PLANNED", "REJECTED"}),
    "AWAITING_CLARIFICATION": frozenset({"TRIAGE"}),
    "PLANNED": frozenset({"APPROVED_FOR_DEVELOPMENT", "REJECTED"}),
    "APPROVED_FOR_DEVELOPMENT": frozenset({"IN_PROGRESS"}),
    "IN_PROGRESS": frozenset({"CODE_REVIEW"}),
    "CODE_REVIEW": frozenset({"IN_PROGRESS", "TESTING"}),
    "TESTING": frozenset({"IN_PROGRESS", "SECURITY_REVIEW"}),
    "SECURITY_REVIEW": frozenset({"IN_PROGRESS", "CLIENT_REVIEW"}),
    "CLIENT_REVIEW": frozenset({"IN_PROGRESS", "AWAITING_DEPLOYMENT_APPROVAL", "REJECTED"}),
    "AWAITING_DEPLOYMENT_APPROVAL": frozenset({"READY_TO_DEPLOY", "REJECTED"}),
    "READY_TO_DEPLOY": frozenset({"DEPLOYED"}),
    "DEPLOYED": frozenset({"COMPLETED"}),
    "REJECTED": frozenset({"TRIAGE"}),
    "COMPLETED": frozenset(),
    "CANCELLED": frozenset(),
}

STATIC_TRANSITION_PAIRS: frozenset[tuple[str, str]] = frozenset(
    (source, target)
    for source, targets in STATIC_TRANSITIONS.items()
    for target in targets
)

# Transitions strictly limited to platform/agency administrators (production release gate).
DEPLOYMENT_GATE_TRANSITIONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("AWAITING_DEPLOYMENT_APPROVAL", "READY_TO_DEPLOY"),
        ("READY_TO_DEPLOY", "DEPLOYED"),
    }
)

DEPLOYMENT_AUTHORIZED_ROLES: frozenset[Role] = frozenset(
    {Role.SUPER_ADMIN, Role.ADMIN}
)

# Additional roles permitted for a transition. Holders of Permission.TICKET_MANAGE
# (ADMIN, PROJECT_MANAGER, SUPER_ADMIN) are permitted except on DEPLOYMENT_GATE_TRANSITIONS.
TRANSITION_ROLE_ALLOWLIST: dict[tuple[str, str], frozenset[Role]] = {
    ("SUBMITTED", "TRIAGE"): frozenset(),
    ("TRIAGE", "AWAITING_CLARIFICATION"): frozenset(
        {Role.DEVELOPER, Role.QA_ENGINEER, Role.SECURITY_ENGINEER}
    ),
    ("TRIAGE", "PLANNED"): frozenset(),
    ("TRIAGE", "REJECTED"): frozenset(),
    ("AWAITING_CLARIFICATION", "TRIAGE"): frozenset(
        {Role.CLIENT_ADMIN, Role.CLIENT_MEMBER}
    ),
    ("PLANNED", "APPROVED_FOR_DEVELOPMENT"): frozenset({Role.CLIENT_ADMIN}),
    ("PLANNED", "REJECTED"): frozenset({Role.CLIENT_ADMIN}),
    ("APPROVED_FOR_DEVELOPMENT", "IN_PROGRESS"): frozenset({Role.DEVELOPER}),
    ("IN_PROGRESS", "CODE_REVIEW"): frozenset({Role.DEVELOPER}),
    ("CODE_REVIEW", "IN_PROGRESS"): frozenset({Role.DEVELOPER}),
    ("CODE_REVIEW", "TESTING"): frozenset({Role.QA_ENGINEER, Role.SECURITY_ENGINEER}),
    ("TESTING", "IN_PROGRESS"): frozenset({Role.QA_ENGINEER}),
    ("TESTING", "SECURITY_REVIEW"): frozenset({Role.QA_ENGINEER}),
    ("SECURITY_REVIEW", "IN_PROGRESS"): frozenset({Role.SECURITY_ENGINEER}),
    ("SECURITY_REVIEW", "CLIENT_REVIEW"): frozenset({Role.SECURITY_ENGINEER}),
    ("CLIENT_REVIEW", "IN_PROGRESS"): frozenset(
        {Role.CLIENT_ADMIN, Role.CLIENT_MEMBER}
    ),
    ("CLIENT_REVIEW", "AWAITING_DEPLOYMENT_APPROVAL"): frozenset(
        {Role.CLIENT_ADMIN, Role.CLIENT_MEMBER}
    ),
    ("CLIENT_REVIEW", "REJECTED"): frozenset({Role.CLIENT_ADMIN}),
    ("AWAITING_DEPLOYMENT_APPROVAL", "READY_TO_DEPLOY"): DEPLOYMENT_AUTHORIZED_ROLES,
    ("AWAITING_DEPLOYMENT_APPROVAL", "REJECTED"): frozenset(),
    ("READY_TO_DEPLOY", "DEPLOYED"): DEPLOYMENT_AUTHORIZED_ROLES,
    ("DEPLOYED", "COMPLETED"): frozenset(),
    ("REJECTED", "TRIAGE"): frozenset(),
}

# Engineering roles allowed to block/unblock tickets (managers bypass).
BLOCKED_TRANSITION_ROLES: frozenset[Role] = frozenset(
    {Role.DEVELOPER, Role.QA_ENGINEER, Role.SECURITY_ENGINEER}
)

# Client roles may cancel tickets that have not started engineering work yet.
CLIENT_CANCELLABLE_STATUSES: frozenset[str] = frozenset(
    {"SUBMITTED", "TRIAGE", "AWAITING_CLARIFICATION", "PLANNED", "APPROVED_FOR_DEVELOPMENT"}
)

# Transitions that always require an explanatory reason regardless of project config.
DEFAULT_REASON_REQUIRED: frozenset[tuple[str, str]] = frozenset(
    {
        ("TRIAGE", "AWAITING_CLARIFICATION"),
        ("AWAITING_CLARIFICATION", "TRIAGE"),
        ("TRIAGE", "REJECTED"),
        ("PLANNED", "REJECTED"),
        ("CLIENT_REVIEW", "REJECTED"),
        ("AWAITING_DEPLOYMENT_APPROVAL", "REJECTED"),
        ("REJECTED", "TRIAGE"),
    }
)

MAX_REASON_LENGTH = 2000


@dataclass(frozen=True)
class WorkflowRules:
    """Validated per-project workflow restrictions."""

    disabled_transitions: frozenset[tuple[str, str]] = frozenset()
    required_reasons: frozenset[tuple[str, str]] = frozenset()
    blocking_enabled: bool = True
    cancellation_enabled: bool = True

    def is_disabled(self, source: str, target: str) -> bool:
        return (source, target) in self.disabled_transitions

    def requires_reason(self, source: str, target: str) -> bool:
        if target in {"BLOCKED", "CANCELLED"} or source == "BLOCKED":
            return True
        if (source, target) in DEFAULT_REASON_REQUIRED:
            return True
        return (source, target) in self.required_reasons


def _parse_transition_pair(raw: Any) -> tuple[str, str] | None:
    if not isinstance(raw, dict):
        return None
    source = raw.get("from")
    target = raw.get("to")
    if not isinstance(source, str) or not isinstance(target, str):
        return None
    source = source.strip().upper()
    target = target.strip().upper()
    if (source, target) not in STATIC_TRANSITION_PAIRS:
        return None
    return source, target


def workflow_rules_from_raw(raw: Any) -> WorkflowRules:
    """Parse persisted project rules defensively, ignoring unsafe entries."""
    if not isinstance(raw, dict):
        return WorkflowRules()

    disabled = {
        pair
        for item in (raw.get("disabled_transitions") or [])
        if (pair := _parse_transition_pair(item)) is not None
    }
    required = {
        pair
        for item in (raw.get("required_reasons") or [])
        if (pair := _parse_transition_pair(item)) is not None
    }
    return WorkflowRules(
        disabled_transitions=frozenset(disabled - required),
        required_reasons=frozenset(required),
        blocking_enabled=raw.get("blocking_enabled", True) is not False,
        cancellation_enabled=raw.get("cancellation_enabled", True) is not False,
    )


def validate_workflow_rule_pairs(
    disabled: list[tuple[str, str]],
    required: list[tuple[str, str]],
) -> None:
    """Reject workflow configuration that could create unsafe transitions."""
    if len(disabled) != len(set(disabled)):
        raise ValueError("disabled_transitions contains duplicate rules.")
    if len(required) != len(set(required)):
        raise ValueError("required_reasons contains duplicate rules.")
    for source, target in disabled + required:
        if (source, target) not in STATIC_TRANSITION_PAIRS:
            raise ValueError(
                f"Transition {source} -> {target} is not part of the canonical workflow."
            )
        if source == "BLOCKED":
            raise ValueError("Blocked tickets must always be allowed to unblock.")
    overlap = set(disabled) & set(required)
    if overlap:
        source, target = sorted(overlap)[0]
        raise ValueError(
            f"Transition {source} -> {target} cannot be both disabled and reason-required."
        )


def serialize_workflow_rules(rules: WorkflowRules) -> dict[str, Any]:
    """Serialize rules into the JSONB storage format."""
    return {
        "disabled_transitions": [
            {"from": source, "to": target}
            for source, target in sorted(rules.disabled_transitions)
        ],
        "required_reasons": [
            {"from": source, "to": target}
            for source, target in sorted(rules.required_reasons)
        ],
        "blocking_enabled": rules.blocking_enabled,
        "cancellation_enabled": rules.cancellation_enabled,
    }
