"""Configurable AI model provider abstraction and adapters for Zyvera OS.

All providers act as stateless bounded planners/generators. API keys are never
included in prompts, responses, or audit events, and mock outputs are always
explicitly flagged with `is_mock=True`.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import socket
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.config import get_settings


class ProviderError(RuntimeError):
    """Raised when a provider cannot satisfy a request."""


class ProviderUnavailableError(ProviderError):
    """Raised when the configured provider backend is unreachable or unconfigured."""


class ProviderQuotaError(ProviderError):
    """Raised when a provider's configured rate limit or call budget is exhausted."""


class ProviderAuthenticationError(ProviderError):
    """Raised when upstream rejects API credentials (401/403)."""


class ProviderModelNotFoundError(ProviderError):
    """Raised when requested model ID is missing or returns empty output."""


class ProviderTimeoutError(ProviderError):
    """Raised when a provider request exceeds its configured timeout."""


SUPPORTED_PROVIDERS = frozenset(
    {
        "mock",
        "gemini",
        "groq",
        "openai",
        "openrouter",
        "anthropic",
        "nvidia",
        "ollama",
        "openai_compatible",
    }
)

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def _is_disallowed_remote_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_provider_base_url(
    url: str | None,
    *,
    provider_name: str,
    allow_local_ollama: bool = True,
) -> str | None:
    """Validate provider endpoint URL against SSRF, private IP, metadata, and scheme rules."""
    if url is None:
        return None
    cleaned = url.strip().rstrip("/")
    if not cleaned:
        return None

    try:
        parsed = urlparse(cleaned)
    except ValueError as exc:
        raise ProviderError("Invalid provider base URL syntax.") from exc

    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").strip().lower()
    if not host or parsed.username or parsed.password:
        raise ProviderError("Provider base URL must specify a valid hostname without embedded credentials.")

    if provider_name == "ollama":
        if not allow_local_ollama:
            raise ProviderError("Local Ollama endpoint requires explicit administrator configuration.")
        if host in _LOOPBACK_HOSTS:
            if scheme not in {"http", "https"}:
                raise ProviderError("Local Ollama endpoint must use http:// or https:// on localhost.")
            return cleaned
        if scheme != "https":
            raise ProviderError("Remote Ollama endpoints must use HTTPS.")
    else:
        if scheme != "https":
            raise ProviderError(
                f"Provider '{provider_name}' requires an HTTPS endpoint URL (HTTP is disabled for remote providers)."
            )
        if host in _LOOPBACK_HOSTS:
            raise ProviderError(f"Loopback addresses are blocked for remote provider '{provider_name}'.")

    if host.endswith((".local", ".internal", ".localhost")):
        raise ProviderError(f"Internal hostname '{host}' is not permitted for provider URLs.")

    # Validate literal IP addresses directly.
    try:
        ip_literal = ipaddress.ip_address(host)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_disallowed_remote_ip(ip_literal):
            raise ProviderError(f"Private, loopback, or metadata IP '{host}' is blocked by SSRF policy.")
        return cleaned

    # Best-effort DNS check if resolvable locally (rejects DNS rebinding to RFC1918/metadata/loopback).
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if scheme == "https" else 80), proto=socket.IPPROTO_TCP)
        for info in infos:
            sock_ip = str(info[4][0]).split("%")[0]
            ip_obj = ipaddress.ip_address(sock_ip)
            if _is_disallowed_remote_ip(ip_obj):
                raise ProviderError(f"Resolved IP address for '{host}' is private or metadata-reserved.")
    except OSError:
        # Offline environments / unit tests may not have DNS resolution; literal/hostname checks already ran.
        pass

    return cleaned


def validate_provider_parameters(
    provider_name: str,
    *,
    temperature: float,
    max_tokens: int,
    timeout_seconds: int,
) -> None:
    """Validate parameter bounds and provider-specific capabilities."""
    if provider_name == "anthropic" and not 0.0 <= temperature <= 1.0:
        raise ProviderError("Anthropic models require temperature between 0.0 and 1.0.")
    if not 0.0 <= temperature <= 2.0:
        raise ProviderError("Temperature must be between 0.0 and 2.0.")
    if max_tokens < 64 or max_tokens > 32768:
        raise ProviderError("max_tokens must be between 64 and 32768.")
    if timeout_seconds < 5 or timeout_seconds > 600:
        raise ProviderError("request_timeout_seconds must be between 5 and 600.")


_CREDENTIAL_TOKEN_RE = re.compile(
    r"(?i)\b(api[_-]?key|secret[_-]?key|access[_-]?token|authorization|password)\s*[:=]\s*\S+"
)
_SECRETS_SCRUB_RE = re.compile(
    r"(sk-[A-Za-z0-9\-_]{10,}|ghp_[A-Za-z0-9]{15,}|AIza[A-Za-z0-9\-_]{20,}|gsk_[A-Za-z0-9]{15,}|or-[A-Za-z0-9\-_]{15,}|Bearer\s+[A-Za-z0-9\-_\.]{10,})"
)


def _redact_secrets(text: str) -> str:
    """Redact credential-shaped substrings from prompt text."""
    text = _CREDENTIAL_TOKEN_RE.sub("<REDACTED_CREDENTIAL>", text)
    text = _SECRETS_SCRUB_RE.sub("<REDACTED_SECRET>", text)
    return text


def _fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class AIRequest:
    """Single bounded inference request safe to serialize into audit trails."""

    prompt: str
    system_prompt: str | None = None
    model: str | None = None
    temperature: float = 0.0
    max_tokens: int = 1024
    timeout_seconds: float = 30.0
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.prompt or not self.prompt.strip():
            raise ProviderError("prompt must be non-empty")
        if self.max_tokens < 1 or self.max_tokens > 32768:
            raise ProviderError("max_tokens must be between 1 and 32768")
        if not 0.0 <= self.temperature <= 2.0:
            raise ProviderError("temperature must be between 0 and 2")
        object.__setattr__(self, "prompt", _redact_secrets(self.prompt))
        if self.system_prompt:
            object.__setattr__(self, "system_prompt", _redact_secrets(self.system_prompt))


@dataclass(frozen=True)
class AIResponse:
    """Provider completion response with provenance metadata."""

    content: str
    provider: str
    model: str
    request_id: str
    is_mock: bool = False
    usage: dict[str, int] = field(default_factory=dict)


class AIProvider(ABC):
    """Abstract base class for stateless AI model providers."""

    def __init__(
        self,
        name: str,
        model: str,
        *,
        max_calls_per_minute: int = 30,
        is_mock: bool = False,
    ) -> None:
        self.name = name
        self.model = model
        self.max_calls_per_minute = max_calls_per_minute
        self.is_mock = is_mock
        self._call_count = 0

    @abstractmethod
    async def complete(self, request: AIRequest) -> AIResponse:
        """Execute one bounded completion request."""

    @abstractmethod
    async def health_check(self) -> dict[str, Any]:
        """Verify provider configuration and reachability without leaking secrets."""

    async def list_models(self) -> list[str]:
        """Retrieve available model identifiers dynamically when supported."""
        return [self.model] if self.model else []

    async def verify_inference(self, *, timeout_seconds: float = 15.0) -> dict[str, Any]:
        """Execute a minimal real completion call and validate non-empty model output."""
        started = time.perf_counter()
        try:
            resp = await self.complete(
                AIRequest(
                    prompt="Connection check: respond with OK.",
                    system_prompt="You are a concise verification responder. Reply with OK.",
                    model=self.model,
                    temperature=0.0,
                    max_tokens=512,
                    timeout_seconds=timeout_seconds,
                    metadata={"connection_test": True},
                )
            )
            latency_ms = max(1, int((time.perf_counter() - started) * 1000))
            if not resp.content or not resp.content.strip():
                return {
                    "provider": self.name,
                    "model": self.model,
                    "status": "model_unavailable",
                    "latency_ms": latency_ms,
                    "is_mock": self.is_mock,
                    "detail": "Model returned an empty response payload.",
                }
            return {
                "provider": self.name,
                "model": resp.model or self.model,
                "status": "connected",
                "latency_ms": latency_ms,
                "is_mock": resp.is_mock,
                "detail": "Connected and verified non-empty model inference.",
            }
        except ProviderAuthenticationError as exc:
            latency_ms = max(1, int((time.perf_counter() - started) * 1000))
            return {
                "provider": self.name,
                "model": self.model,
                "status": "authentication_failed",
                "latency_ms": latency_ms,
                "is_mock": self.is_mock,
                "detail": _redact_secrets(str(exc)),
            }
        except ProviderModelNotFoundError as exc:
            latency_ms = max(1, int((time.perf_counter() - started) * 1000))
            return {
                "provider": self.name,
                "model": self.model,
                "status": "model_unavailable",
                "latency_ms": latency_ms,
                "is_mock": self.is_mock,
                "detail": _redact_secrets(str(exc)),
            }
        except ProviderQuotaError as exc:
            latency_ms = max(1, int((time.perf_counter() - started) * 1000))
            return {
                "provider": self.name,
                "model": self.model,
                "status": "rate_limited",
                "latency_ms": latency_ms,
                "is_mock": self.is_mock,
                "detail": _redact_secrets(str(exc)),
            }
        except ProviderTimeoutError as exc:
            latency_ms = max(1, int((time.perf_counter() - started) * 1000))
            return {
                "provider": self.name,
                "model": self.model,
                "status": "timeout",
                "latency_ms": latency_ms,
                "is_mock": self.is_mock,
                "detail": _redact_secrets(str(exc)),
            }
        except ProviderUnavailableError as exc:
            latency_ms = max(1, int((time.perf_counter() - started) * 1000))
            return {
                "provider": self.name,
                "model": self.model,
                "status": "provider_unavailable",
                "latency_ms": latency_ms,
                "is_mock": self.is_mock,
                "detail": _redact_secrets(str(exc)),
            }
        except ProviderError as exc:
            latency_ms = max(1, int((time.perf_counter() - started) * 1000))
            return {
                "provider": self.name,
                "model": self.model,
                "status": "invalid_configuration",
                "latency_ms": latency_ms,
                "is_mock": self.is_mock,
                "detail": _redact_secrets(str(exc)),
            }

    def record_call(self) -> None:
        self._call_count += 1


class MockProvider(AIProvider):
    """Deterministic zero-cost local provider for development and automated tests."""

    def __init__(self, model: str = "mock-deterministic-v1") -> None:
        super().__init__(name="mock", model=model, max_calls_per_minute=1000, is_mock=True)

    async def health_check(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "model": self.model,
            "status": "healthy",
            "is_mock": True,
            "detail": "Deterministic local mock provider ready (zero external cost).",
        }

    async def complete(self, request: AIRequest) -> AIResponse:
        prompt = request.prompt
        prompt_lower = prompt.lower()
        agent_role = str(request.metadata.get("agent_type", "")).lower()
        fingerprint = _fingerprint(prompt + (request.system_prompt or ""))

        if agent_role == "project_manager" or "produce a json project plan" in prompt_lower:
            needs_clarif = "[needs_clarification]" in prompt_lower or "ambiguous:" in prompt_lower
            if needs_clarif:
                payload: dict[str, Any] = {
                    "needs_clarification": True,
                    "clarification_questions": [
                        "Please confirm the acceptance criteria, target user role, and target environment for this change."
                    ],
                    "ticket_classification": "FEATURE",
                    "complexity": "MEDIUM",
                    "summary": "Clarification required before engineering subtasks can start.",
                    "assumptions": [],
                    "risks": ["Incomplete acceptance criteria"],
                    "subtasks": [],
                }
            else:
                include_ui = any(k in prompt_lower for k in ("ui", "page", "dashboard", "design", "modal", "form", "feature"))
                include_db = any(k in prompt_lower for k in ("database", "schema", "migration", "table", "model", "column"))
                subtasks: list[dict[str, Any]] = []
                if include_ui:
                    subtasks.append(
                        {
                            "title": "Produce UI/UX implementation specification",
                            "agent": "ui_ux_designer",
                            "depends_on": [],
                            "estimated_minutes": 30,
                            "acceptance_criteria": [
                                "Define Soft Aurora responsive layout and loading/empty/error states"
                            ],
                        }
                    )
                if include_db:
                    subtasks.append(
                        {
                            "title": "Design schema and Alembic migration plan",
                            "agent": "database_engineer",
                            "depends_on": [],
                            "estimated_minutes": 45,
                            "acceptance_criteria": [
                                "Ensure organization_id isolation and reversible Alembic migration"
                            ],
                        }
                    )
                be_deps = ["Design schema and Alembic migration plan"] if include_db else []
                subtasks.append(
                    {
                        "title": "Implement backend API and tenant validation",
                        "agent": "backend_developer",
                        "depends_on": be_deps,
                        "estimated_minutes": 90,
                        "acceptance_criteria": [
                            "Enforce RBAC, Pydantic validation, and organization isolation"
                        ],
                    }
                )
                fe_deps = ["Produce UI/UX implementation specification"] if include_ui else []
                fe_deps.append("Implement backend API and tenant validation")
                subtasks.append(
                    {
                        "title": "Implement frontend interface and integration",
                        "agent": "frontend_developer",
                        "depends_on": fe_deps,
                        "estimated_minutes": 90,
                        "acceptance_criteria": [
                            "Connect UI to BFF API route with loading and error handling"
                        ],
                    }
                )
                subtasks.append(
                    {
                        "title": "Execute QA verification and regression checks",
                        "agent": "qa_engineer",
                        "depends_on": ["Implement frontend interface and integration"],
                        "estimated_minutes": 45,
                        "acceptance_criteria": ["Verify unit/integration tests pass with zero failures"],
                    }
                )
                subtasks.append(
                    {
                        "title": "Audit diff for OWASP and tenant isolation compliance",
                        "agent": "security_engineer",
                        "depends_on": ["Execute QA verification and regression checks"],
                        "estimated_minutes": 30,
                        "acceptance_criteria": ["No Critical or High severity findings"],
                    }
                )
                subtasks.append(
                    {
                        "title": "Prepare release branch, PR summary, and rollback plan",
                        "agent": "devops_engineer",
                        "depends_on": ["Audit diff for OWASP and tenant isolation compliance"],
                        "estimated_minutes": 25,
                        "acceptance_criteria": ["Prepare git branch, commit, and deployment readiness report"],
                    }
                )
                payload = {
                    "needs_clarification": False,
                    "clarification_questions": [],
                    "ticket_classification": "BUG" if "bug" in prompt_lower or "fix" in prompt_lower else "FEATURE",
                    "complexity": "MEDIUM",
                    "summary": "Structured multi-agent engineering plan prepared via deterministic mock planner.",
                    "assumptions": ["Existing organization isolation and RBAC policies apply."],
                    "risks": ["Requires QA and Security verification prior to client review."],
                    "subtasks": subtasks,
                }
            content = json.dumps(payload, indent=2)
        elif agent_role == "ui_ux_designer":
            content = json.dumps(
                {
                    "summary": "Soft Aurora UI/UX design specification prepared.",
                    "layout": "Architectural grid header + two-column workspace card layout",
                    "tokens": {"bg": "#FAF9FF", "surface": "#EDE6FF", "accent": "#9670E8", "text": "#17152C"},
                    "states": ["loading", "empty", "error", "success"],
                    "accessibility": ["WCAG AA contrast", "ARIA modal labels", "Keyboard focus rings"],
                },
                indent=2,
            )
        elif agent_role in {"frontend_developer", "backend_developer", "database_engineer"}:
            content = json.dumps(
                {
                    "summary": f"{agent_role} engineering change summary prepared for isolated task workspace.",
                    "notes": "Changes scoped strictly to task workspace; awaiting QA & Security verification.",
                    "fingerprint": fingerprint,
                },
                indent=2,
            )
        elif agent_role == "qa_engineer":
            content = json.dumps(
                {
                    "summary": "QA verification report generated from real workspace test execution.",
                    "recommendation": "pass",
                    "fingerprint": fingerprint,
                },
                indent=2,
            )
        elif agent_role == "security_engineer":
            content = json.dumps(
                {
                    "summary": "Security diff audit and policy review completed.",
                    "recommendation": "approve_for_client_review",
                    "fingerprint": fingerprint,
                },
                indent=2,
            )
        elif agent_role == "devops_engineer":
            content = json.dumps(
                {
                    "summary": "Release package and rollback checklist prepared; awaiting explicit human deployment authorization.",
                    "rollback_plan": "Revert task branch merge commit and run alembic downgrade -1 if schema changed.",
                    "fingerprint": fingerprint,
                },
                indent=2,
            )
        else:
            content = json.dumps(
                {
                    "needs_clarification": False,
                    "summary": "Deterministic mock response completed.",
                    "fingerprint": fingerprint,
                },
                indent=2,
            )

        self.record_call()
        return AIResponse(
            content=content,
            provider=self.name,
            model=request.model or self.model,
            request_id=request.request_id,
            is_mock=True,
            usage={
                "prompt_tokens": max(1, len(prompt.split())),
                "completion_tokens": max(1, len(content.split())),
                "total_tokens": max(2, len(prompt.split()) + len(content.split())),
            },
        )


class OpenAICompatibleProvider(AIProvider):
    """Adapter for OpenAI-compatible APIs (OpenAI, Groq, OpenRouter, Ollama, generic endpoints)."""

    def __init__(
        self,
        *,
        name: str,
        model: str,
        base_url: str,
        api_key: str | None,
        requires_api_key: bool = True,
        max_calls_per_minute: int = 30,
    ) -> None:
        super().__init__(name=name, model=model, max_calls_per_minute=max_calls_per_minute, is_mock=False)
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._requires_api_key = requires_api_key

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}

    async def list_models(self) -> list[str]:
        if self._requires_api_key and not self._api_key:
            raise ProviderError(f"Provider '{self.name}' requires an API key to list models.")
        headers = self._auth_headers()
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(f"{self.base_url}/models", headers=headers)
                if res.status_code in {401, 403}:
                    raise ProviderAuthenticationError(f"Credentials rejected by '{self.name}' ({res.status_code}).")
                if res.status_code == 200:
                    payload = res.json()
                    data = payload.get("data") if isinstance(payload, dict) else None
                    if isinstance(data, list):
                        models = [str(m.get("id")) for m in data if isinstance(m, dict) and m.get("id")]
                        if models:
                            return sorted(dict.fromkeys(models))
                if self.name == "ollama":
                    ollama_root = self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url
                    tags_res = await client.get(f"{ollama_root}/api/tags")
                    if tags_res.status_code == 200:
                        models_list = tags_res.json().get("models") or []
                        return [str(m.get("name")) for m in models_list if isinstance(m, dict) and m.get("name")]
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(f"Listing models timed out for '{self.name}'.") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(f"Unable to reach '{self.name}' for model listing.") from exc
        return []

    async def health_check(self) -> dict[str, Any]:
        if self._requires_api_key and not self._api_key:
            return {
                "provider": self.name,
                "model": self.model,
                "status": "unconfigured",
                "is_mock": False,
                "detail": "API key is not configured.",
            }
        headers = self._auth_headers()
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                res = await client.get(f"{self.base_url}/models", headers=headers)
            if res.status_code in {401, 403}:
                return {"provider": self.name, "model": self.model, "status": "authentication_failed", "is_mock": False, "detail": f"Credentials rejected ({res.status_code})."}
            if res.status_code >= 500:
                return {"provider": self.name, "model": self.model, "status": "provider_unavailable", "is_mock": False, "detail": f"Upstream status {res.status_code}."}
            return {"provider": self.name, "model": self.model, "status": "healthy" if res.status_code < 400 else "provider_unavailable", "is_mock": False, "detail": f"HTTP {res.status_code} reachable."}
        except httpx.TimeoutException:
            return {"provider": self.name, "model": self.model, "status": "timeout", "is_mock": False, "detail": "Timeout reaching provider."}
        except httpx.HTTPError as exc:
            return {"provider": self.name, "model": self.model, "status": "provider_unavailable", "is_mock": False, "detail": type(exc).__name__}

    async def complete(self, request: AIRequest) -> AIResponse:
        if self._requires_api_key and not self._api_key:
            raise ProviderError(f"Provider '{self.name}' requires an API key.")
        model_id = request.model or self.model
        messages: list[dict[str, str]] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.append({"role": "user", "content": request.prompt})
        headers = {"Content-Type": "application/json", **self._auth_headers()}

        try:
            async with httpx.AsyncClient(timeout=request.timeout_seconds) as client:
                res = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json={
                        "model": model_id,
                        "messages": messages,
                        "temperature": request.temperature,
                        "max_tokens": request.max_tokens,
                    },
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(f"Provider '{self.name}' timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(f"Provider '{self.name}' unreachable: {type(exc).__name__}") from exc

        if res.status_code in {401, 403}:
            raise ProviderAuthenticationError(f"Provider '{self.name}' rejected credentials ({res.status_code}).")
        if res.status_code == 404:
            detail = _redact_secrets(res.text or "").strip()[:180]
            raise ProviderModelNotFoundError(
                f"Model '{model_id}' not found on provider '{self.name}'{f': {detail}' if detail else '.'}"
            )
        if res.status_code == 429:
            raise ProviderQuotaError(f"Provider '{self.name}' rate limit exceeded.")
        if res.status_code == 400:
            detail = _redact_secrets(res.text or "").strip()[:180]
            raise ProviderModelNotFoundError(
                f"Provider '{self.name}' rejected model or parameters (400){f': {detail}' if detail else '.'}"
            )
        if res.status_code >= 400:
            raise ProviderUnavailableError(f"Provider '{self.name}' returned HTTP {res.status_code}.")

        try:
            data = res.json()
            if not isinstance(data, dict):
                raise ProviderModelNotFoundError(f"Provider '{self.name}' returned malformed non-object payload.")
            choices = data.get("choices") or []
            if not choices or not isinstance(choices, list):
                raise ProviderModelNotFoundError(f"Provider '{self.name}' returned no completion choices.")
            msg = choices[0].get("message") if isinstance(choices[0], dict) else None
            content_val = msg.get("content") if isinstance(msg, dict) else None
            if (not content_val or not str(content_val).strip()) and isinstance(msg, dict):
                content_val = msg.get("reasoning_content") or msg.get("reasoning")
            if not content_val or not str(content_val).strip():
                raise ProviderModelNotFoundError(f"Provider '{self.name}' returned empty completion content.")
            content = str(content_val)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ProviderModelNotFoundError(f"Provider '{self.name}' returned an invalid completion payload.") from exc

        usage = data.get("usage") or {}
        self.record_call()
        return AIResponse(
            content=content,
            provider=self.name,
            model=model_id,
            request_id=request.request_id,
            is_mock=False,
            usage={
                "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                "completion_tokens": int(usage.get("completion_tokens", 0)),
                "total_tokens": int(usage.get("total_tokens", 0)),
            },
        )


class GeminiProvider(AIProvider):
    """Adapter for Google Gemini Developer API (REST)."""

    def __init__(
        self,
        *,
        model: str = "gemini-2.5-flash",
        api_key: str | None = None,
        base_url: str | None = None,
        max_calls_per_minute: int = 15,
    ) -> None:
        super().__init__(name="gemini", model=model, max_calls_per_minute=max_calls_per_minute, is_mock=False)
        self._api_key = api_key
        self.base_url = (base_url or "https://generativelanguage.googleapis.com").rstrip("/")

    async def list_models(self) -> list[str]:
        if not self._api_key:
            raise ProviderError("Gemini requires an API key to list models.")
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(
                    f"{self.base_url}/v1beta/models",
                    headers={"x-goog-api-key": self._api_key},
                )
            if res.status_code in {401, 403}:
                raise ProviderAuthenticationError("Gemini credentials rejected.")
            if res.status_code >= 400:
                raise ProviderUnavailableError(f"Gemini returned HTTP {res.status_code}.")
            items = res.json().get("models") or []
            out: list[str] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                methods = item.get("supportedGenerationMethods") or []
                if methods and "generateContent" not in methods:
                    continue
                name = str(item.get("name") or "").removeprefix("models/")
                if name:
                    out.append(name)
            return sorted(dict.fromkeys(out))
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Gemini model listing timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError("Unable to reach Gemini API.") from exc

    async def health_check(self) -> dict[str, Any]:
        if not self._api_key:
            return {"provider": self.name, "model": self.model, "status": "unconfigured", "is_mock": False, "detail": "GEMINI_API_KEY not set."}
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                res = await client.get(
                    f"{self.base_url}/v1beta/models",
                    headers={"x-goog-api-key": self._api_key},
                )
            if res.status_code in {401, 403}:
                return {"provider": self.name, "model": self.model, "status": "authentication_failed", "is_mock": False, "detail": "Gemini key rejected."}
            return {
                "provider": self.name,
                "model": self.model,
                "status": "healthy" if res.status_code < 400 else "provider_unavailable",
                "is_mock": False,
                "detail": f"HTTP {res.status_code}",
            }
        except httpx.TimeoutException:
            return {"provider": self.name, "model": self.model, "status": "timeout", "is_mock": False, "detail": "Timeout reaching Gemini API."}
        except httpx.HTTPError as exc:
            return {"provider": self.name, "model": self.model, "status": "provider_unavailable", "is_mock": False, "detail": type(exc).__name__}

    async def complete(self, request: AIRequest) -> AIResponse:
        if not self._api_key:
            raise ProviderError("Gemini provider requires an API key.")
        model_id = request.model or self.model
        body: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": request.prompt}]}],
            "generationConfig": {"temperature": request.temperature, "maxOutputTokens": request.max_tokens},
        }
        if request.system_prompt:
            body["systemInstruction"] = {"parts": [{"text": request.system_prompt}]}
        try:
            async with httpx.AsyncClient(timeout=request.timeout_seconds) as client:
                res = await client.post(
                    f"{self.base_url}/v1beta/models/{model_id}:generateContent",
                    headers={"x-goog-api-key": self._api_key, "Content-Type": "application/json"},
                    json=body,
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Gemini request timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(f"Gemini unreachable: {type(exc).__name__}") from exc
        if res.status_code in {401, 403}:
            raise ProviderAuthenticationError(f"Gemini rejected credentials ({res.status_code}).")
        if res.status_code == 404:
            raise ProviderModelNotFoundError(f"Gemini model '{model_id}' not found.")
        if res.status_code == 429:
            raise ProviderQuotaError("Gemini rate limit exceeded.")
        if res.status_code >= 400:
            raise ProviderUnavailableError(f"Gemini returned HTTP {res.status_code}.")
        try:
            data = res.json()
            if not isinstance(data, dict):
                raise ProviderModelNotFoundError("Gemini returned malformed non-object payload.")
            text = str(data["candidates"][0]["content"]["parts"][0]["text"])
            if not text.strip():
                raise ProviderModelNotFoundError("Gemini returned empty response text.")
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ProviderModelNotFoundError("Gemini returned an invalid or empty candidate payload.") from exc
        meta = data.get("usageMetadata") or {}
        self.record_call()
        return AIResponse(
            content=text,
            provider=self.name,
            model=model_id,
            request_id=request.request_id,
            is_mock=False,
            usage={
                "prompt_tokens": int(meta.get("promptTokenCount", 0)),
                "completion_tokens": int(meta.get("candidatesTokenCount", 0)),
                "total_tokens": int(meta.get("totalTokenCount", 0)),
            },
        )


class AnthropicProvider(AIProvider):
    """Adapter for Anthropic Messages API."""

    def __init__(
        self,
        *,
        model: str = "claude-3-5-haiku-latest",
        api_key: str | None = None,
        base_url: str | None = None,
        max_calls_per_minute: int = 20,
    ) -> None:
        super().__init__(name="anthropic", model=model, max_calls_per_minute=max_calls_per_minute, is_mock=False)
        self._api_key = api_key
        base = (base_url or "https://api.anthropic.com/v1").rstrip("/")
        if not base.endswith("/v1"):
            base = f"{base}/v1"
        self.base_url = base

    async def list_models(self) -> list[str]:
        if not self._api_key:
            raise ProviderError("Anthropic requires an API key to list models.")
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(
                    f"{self.base_url}/models",
                    headers={"x-api-key": self._api_key, "anthropic-version": "2023-06-01"},
                )
            if res.status_code in {401, 403}:
                raise ProviderAuthenticationError("Anthropic credentials rejected.")
            if res.status_code >= 400:
                raise ProviderUnavailableError(f"Anthropic returned HTTP {res.status_code}.")
            items = res.json().get("data") or []
            return sorted(dict.fromkeys(str(i.get("id")) for i in items if isinstance(i, dict) and i.get("id")))
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Anthropic model listing timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError("Unable to reach Anthropic API.") from exc

    async def health_check(self) -> dict[str, Any]:
        if not self._api_key:
            return {"provider": self.name, "model": self.model, "status": "unconfigured", "is_mock": False, "detail": "ANTHROPIC_API_KEY not set."}
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                res = await client.get(
                    f"{self.base_url}/models",
                    headers={"x-api-key": self._api_key, "anthropic-version": "2023-06-01"},
                )
            if res.status_code in {401, 403}:
                return {"provider": self.name, "model": self.model, "status": "authentication_failed", "is_mock": False, "detail": "Anthropic API key rejected."}
            return {
                "provider": self.name,
                "model": self.model,
                "status": "healthy" if res.status_code < 400 else "provider_unavailable",
                "is_mock": False,
                "detail": f"HTTP {res.status_code}",
            }
        except httpx.TimeoutException:
            return {"provider": self.name, "model": self.model, "status": "timeout", "is_mock": False, "detail": "Timeout reaching Anthropic."}
        except httpx.HTTPError as exc:
            return {"provider": self.name, "model": self.model, "status": "provider_unavailable", "is_mock": False, "detail": type(exc).__name__}

    async def complete(self, request: AIRequest) -> AIResponse:
        if not self._api_key:
            raise ProviderError("Anthropic provider requires an API key.")
        model_id = request.model or self.model
        body: dict[str, Any] = {
            "model": model_id,
            "max_tokens": request.max_tokens,
            "temperature": min(1.0, max(0.0, request.temperature)),
            "messages": [{"role": "user", "content": request.prompt}],
        }
        if request.system_prompt:
            body["system"] = request.system_prompt
        try:
            async with httpx.AsyncClient(timeout=request.timeout_seconds) as client:
                res = await client.post(
                    f"{self.base_url}/messages",
                    headers={
                        "x-api-key": self._api_key,
                        "anthropic-version": "2023-06-01",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Anthropic request timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(f"Anthropic unreachable: {type(exc).__name__}") from exc
        if res.status_code in {401, 403}:
            raise ProviderAuthenticationError(f"Anthropic rejected credentials ({res.status_code}).")
        if res.status_code == 404:
            raise ProviderModelNotFoundError(f"Anthropic model '{model_id}' not found.")
        if res.status_code == 429:
            raise ProviderQuotaError("Anthropic rate limit exceeded.")
        if res.status_code >= 400:
            raise ProviderUnavailableError(f"Anthropic returned HTTP {res.status_code}.")
        try:
            data = res.json()
            if not isinstance(data, dict):
                raise ProviderModelNotFoundError("Anthropic returned malformed non-object payload.")
            text = str(data["content"][0]["text"])
            if not text.strip():
                raise ProviderModelNotFoundError("Anthropic returned empty response content.")
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ProviderModelNotFoundError("Anthropic returned an invalid message payload.") from exc
        usage = data.get("usage") or {}
        self.record_call()
        return AIResponse(
            content=text,
            provider=self.name,
            model=model_id,
            request_id=request.request_id,
            is_mock=False,
            usage={
                "prompt_tokens": int(usage.get("input_tokens", 0)),
                "completion_tokens": int(usage.get("output_tokens", 0)),
                "total_tokens": int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0)),
            },
        )


class ProviderRegistry:
    """In-process provider registry seeded with MockProvider by default."""

    def __init__(self) -> None:
        self._providers: dict[str, AIProvider] = {}
        self._default_name = "mock"

    def register(self, provider: AIProvider, *, default: bool = False) -> None:
        self._providers[provider.name] = provider
        if default:
            self._default_name = provider.name

    def get(self, name: str | None = None) -> AIProvider:
        key = name or self._default_name
        if key not in self._providers:
            raise ProviderError(f"Unknown AI provider '{key}'.")
        return self._providers[key]

    @property
    def default_name(self) -> str:
        return self._default_name

    def list_names(self) -> list[str]:
        return sorted(self._providers.keys())


provider_registry = ProviderRegistry()
provider_registry.register(MockProvider(), default=True)


def build_provider_instance(
    *,
    provider_name: str,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    max_calls_per_minute: int = 30,
    allow_env_fallback: bool = True,
) -> AIProvider:
    """Instantiate the concrete AIProvider adapter for `provider_name` with SSRF URL validation."""
    settings = get_settings()
    name = provider_name.strip().lower()
    if name == "mock":
        return MockProvider(model=model or "mock-deterministic-v1")

    validated_url = validate_provider_base_url(
        base_url,
        provider_name=name,
        allow_local_ollama=(name == "ollama"),
    )

    if name == "gemini":
        return GeminiProvider(
            model=model or "gemini-2.5-flash",
            api_key=api_key if not allow_env_fallback else (api_key or settings.gemini_api_key),
            base_url=validated_url,
            max_calls_per_minute=max_calls_per_minute,
        )
    if name == "groq":
        return OpenAICompatibleProvider(
            name="groq",
            model=model or "llama-3.3-70b-versatile",
            base_url=validated_url or "https://api.groq.com/openai/v1",
            api_key=api_key if not allow_env_fallback else (api_key or settings.groq_api_key),
            max_calls_per_minute=max_calls_per_minute,
        )
    if name == "openai":
        return OpenAICompatibleProvider(
            name="openai",
            model=model or "gpt-4o-mini",
            base_url=validated_url or "https://api.openai.com/v1",
            api_key=api_key if not allow_env_fallback else (api_key or settings.openai_api_key),
            max_calls_per_minute=max_calls_per_minute,
        )
    if name == "openrouter":
        return OpenAICompatibleProvider(
            name="openrouter",
            model=model or "meta-llama/llama-3.3-70b-instruct:free",
            base_url=validated_url or "https://openrouter.ai/api/v1",
            api_key=api_key if not allow_env_fallback else (api_key or settings.openrouter_api_key),
            max_calls_per_minute=max_calls_per_minute,
        )
    if name == "anthropic":
        return AnthropicProvider(
            model=model or "claude-3-5-haiku-latest",
            api_key=api_key if not allow_env_fallback else (api_key or settings.anthropic_api_key),
            base_url=validated_url,
            max_calls_per_minute=max_calls_per_minute,
        )
    if name == "nvidia":
        return OpenAICompatibleProvider(
            name="nvidia",
            model=model or "nvidia/nemotron-3.5-lightning-30b-a3b",
            base_url=validated_url or "https://integrate.api.nvidia.com/v1",
            api_key=api_key if not allow_env_fallback else (api_key or settings.nvidia_api_key),
            max_calls_per_minute=max_calls_per_minute,
        )
    if name == "ollama":
        raw_ollama = validated_url or validate_provider_base_url(
            settings.ollama_base_url, provider_name="ollama", allow_local_ollama=True
        ) or "http://localhost:11434"
        ollama_v1 = raw_ollama if raw_ollama.endswith("/v1") else f"{raw_ollama}/v1"
        return OpenAICompatibleProvider(
            name="ollama",
            model=model or "llama3.2",
            base_url=ollama_v1,
            api_key=api_key,
            requires_api_key=False,
            max_calls_per_minute=max_calls_per_minute,
        )
    if name == "openai_compatible":
        effective_url = validated_url or validate_provider_base_url(
            settings.openai_compatible_base_url,
            provider_name="openai_compatible",
            allow_local_ollama=False,
        )
        if not effective_url:
            raise ProviderError("Generic OpenAI-compatible provider requires an HTTPS base_url.")
        effective_key = api_key if not allow_env_fallback else (api_key or settings.openai_compatible_api_key)
        return OpenAICompatibleProvider(
            name="openai_compatible",
            model=model or "gpt-4o-mini",
            base_url=effective_url,
            api_key=effective_key,
            requires_api_key=bool(effective_key),
            max_calls_per_minute=max_calls_per_minute,
        )
    raise ProviderError(f"Unsupported AI provider '{provider_name}'.")
