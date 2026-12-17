"""Database-backed AI Gateway, configuration resolver, fallback execution, and 8-agent seeding."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ai_provider import (
    AIProvider,
    AIRequest,
    AIResponse,
    ProviderError,
    ProviderUnavailableError,
    _redact_secrets,
    build_provider_instance,
    validate_provider_base_url,
    validate_provider_parameters,
)
from app.core.config import get_settings
from app.core.vault import decrypt_secret
from app.models.agent_definition import AGENT_CONTRACTS, AgentDefinition
from app.models.ai_config import AIConnectionTest, AICredential, AIProviderConfig, AIUsageMetric

DEFAULT_PROVIDER_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "provider_name": "mock",
        "display_name": "Deterministic Mock Provider",
        "is_enabled": True,
        "is_default": True,
        "default_model": "mock-deterministic-v1",
        "available_models": ["mock-deterministic-v1"],
        "base_url": None,
        "max_requests_per_minute": 1000,
        "last_health_status": "healthy",
    },
    {
        "provider_name": "gemini",
        "display_name": "Google Gemini API",
        "is_enabled": True,
        "is_default": False,
        "default_model": "gemini-2.5-flash",
        "available_models": ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"],
        "base_url": "https://generativelanguage.googleapis.com",
        "max_requests_per_minute": 30,
        "last_health_status": "unconfigured",
    },
    {
        "provider_name": "groq",
        "display_name": "Groq Inference API",
        "is_enabled": True,
        "is_default": False,
        "default_model": "llama-3.3-70b-versatile",
        "available_models": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "qwen/qwen3-32b"],
        "base_url": "https://api.groq.com/openai/v1",
        "max_requests_per_minute": 30,
        "last_health_status": "unconfigured",
    },
    {
        "provider_name": "openrouter",
        "display_name": "OpenRouter Gateway",
        "is_enabled": True,
        "is_default": False,
        "default_model": "meta-llama/llama-3.3-70b-instruct:free",
        "available_models": ["meta-llama/llama-3.3-70b-instruct:free", "anthropic/claude-3.5-sonnet"],
        "base_url": "https://openrouter.ai/api/v1",
        "max_requests_per_minute": 30,
        "last_health_status": "unconfigured",
    },
    {
        "provider_name": "openai",
        "display_name": "OpenAI API",
        "is_enabled": True,
        "is_default": False,
        "default_model": "gpt-4o-mini",
        "available_models": ["gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini"],
        "base_url": "https://api.openai.com/v1",
        "max_requests_per_minute": 30,
        "last_health_status": "unconfigured",
    },
    {
        "provider_name": "anthropic",
        "display_name": "Anthropic Claude API",
        "is_enabled": True,
        "is_default": False,
        "default_model": "claude-3-5-haiku-latest",
        "available_models": ["claude-3-5-haiku-latest", "claude-3-7-sonnet-latest"],
        "base_url": "https://api.anthropic.com/v1",
        "max_requests_per_minute": 20,
        "last_health_status": "unconfigured",
    },
    {
        "provider_name": "nvidia",
        "display_name": "NVIDIA NIM (Free API)",
        "is_enabled": True,
        "is_default": False,
        "default_model": "nvidia/nemotron-3.5-lightning-30b-a3b",
        "available_models": [
            "nvidia/nemotron-3-ultra-550b-a55b",
            "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "qwen/qwen4-35b-a3b",
            "moonshotai/kimi-k3.1-pro",
            "nvidia/nemotron-3.5-lightning-30b-a3b",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
            "minimaxai/minimax-m3.1-flash",
            "z-ai/glm-5.3-flash",
        ],
        "base_url": "https://integrate.api.nvidia.com/v1",
        "max_requests_per_minute": 30,
        "last_health_status": "unconfigured",
    },
    {
        "provider_name": "ollama",
        "display_name": "Ollama Local Runtime",
        "is_enabled": False,
        "is_default": False,
        "default_model": "llama3.2",
        "available_models": ["llama3.2", "qwen2.5-coder:7b", "deepseek-r1:8b"],
        "base_url": "http://localhost:11434",
        "max_requests_per_minute": 60,
        "last_health_status": "unknown",
    },
    {
        "provider_name": "openai_compatible",
        "display_name": "Generic OpenAI-Compatible Endpoint",
        "is_enabled": True,
        "is_default": False,
        "default_model": "gpt-4o-mini",
        "available_models": [],
        "base_url": None,
        "max_requests_per_minute": 30,
        "last_health_status": "unconfigured",
    },
)


@dataclass(frozen=True)
class ResolvedTarget:
    """Concrete resolved provider, model, base URL, and credential reference."""

    provider: AIProvider
    provider_config: AIProviderConfig
    model_name: str
    credential: AICredential | None
    base_url: str | None


@dataclass(frozen=True)
class GatewayExecutionResult:
    """Completion output paired with execution & fallback telemetry."""

    response: AIResponse
    fallback_used: bool
    primary_provider: str
    primary_model: str
    duration_ms: int
    credential_id: uuid.UUID | None


async def ensure_seeded_providers_and_agents(db: AsyncSession) -> None:
    """Idempotently seed default AI provider configurations and all eight agent rows."""
    settings = get_settings()
    is_prod = settings.app_env.lower() == "production"
    existing_providers = {
        row.provider_name
        for row in (await db.execute(select(AIProviderConfig))).scalars().all()
    }
    for spec in DEFAULT_PROVIDER_CATALOG:
        if spec["provider_name"] not in existing_providers:
            row_spec = dict(spec)
            if is_prod and row_spec["provider_name"] == "mock":
                row_spec["is_enabled"] = False
                row_spec["is_default"] = False
                row_spec["last_health_status"] = "disabled_in_production"
            db.add(AIProviderConfig(**row_spec))

    existing_agents = {
        row.agent_type
        for row in (await db.execute(select(AgentDefinition))).scalars().all()
    }
    for agent_type, contract in AGENT_CONTRACTS.items():
        if agent_type.value not in existing_agents:
            db.add(
                AgentDefinition(
                    agent_type=agent_type.value,
                    identifier=contract.identifier,
                    name=contract.name,
                    version=contract.version,
                    description=contract.description,
                    system_prompt=contract.system_prompt,
                    is_enabled=True,
                    provider_name="mock",
                    model_name="mock-deterministic-v1",
                    temperature=0.0,
                    max_tokens=contract.max_tokens,
                    request_timeout_seconds=min(120, contract.max_execution_seconds),
                    max_execution_seconds=contract.max_execution_seconds,
                    retry_limit=contract.retry_limit,
                    allowed_tools=sorted(contract.allowed_tools),
                    restricted_tools=sorted(contract.restricted_tools),
                    permission_boundaries=sorted(p.value for p in contract.permission_boundaries),
                    execution_state=contract.execution_state.value,
                )
            )
    await db.flush()


async def _resolve_target(
    db: AsyncSession,
    *,
    provider_name: str,
    model_name: str | None,
    credential_id: uuid.UUID | None,
    custom_base_url: str | None,
    organization_id: uuid.UUID | None = None,
) -> ResolvedTarget:
    settings = get_settings()
    if provider_name == "mock" and settings.app_env.lower() == "production":
        raise ProviderUnavailableError(
            "Development MockProvider cannot be used in production. Configure a real external AI provider and credential."
        )

    cfg = (
        await db.execute(select(AIProviderConfig).where(AIProviderConfig.provider_name == provider_name))
    ).scalar_one_or_none()
    if cfg is None:
        raise ProviderUnavailableError(f"Unknown AI provider '{provider_name}'.")
    if not cfg.is_enabled:
        raise ProviderUnavailableError(f"AI provider '{cfg.provider_name}' is currently disabled.")

    credential: AICredential | None = None
    api_key: str | None = None
    effective_base_url = custom_base_url or cfg.base_url

    if credential_id is not None:
        credential = (
            await db.execute(select(AICredential).where(AICredential.id == credential_id))
        ).scalar_one_or_none()
        if credential is None:
            raise ProviderUnavailableError("Assigned API credential no longer exists.")
        if not credential.is_active:
            raise ProviderUnavailableError(f"Assigned credential '{credential.name}' is disabled.")
        if credential.provider_name != provider_name:
            raise ProviderUnavailableError(
                f"Credential '{credential.name}' belongs to '{credential.provider_name}', not '{provider_name}'."
            )
        if credential.organization_id is not None and organization_id is not None and credential.organization_id != organization_id:
            raise ProviderUnavailableError("Assigned credential is not authorized for the active organization.")
        api_key = decrypt_secret(credential.encrypted_api_key)
        effective_base_url = custom_base_url or credential.custom_base_url or cfg.base_url
    elif cfg.encrypted_api_key:
        api_key = decrypt_secret(cfg.encrypted_api_key)

    effective_model = (model_name or cfg.default_model or "").strip()
    if not effective_model and provider_name != "mock":
        raise ProviderUnavailableError(f"No model configured for provider '{provider_name}'.")

    validated_base = validate_provider_base_url(
        effective_base_url,
        provider_name=provider_name,
        allow_local_ollama=(provider_name == "ollama"),
    )

    # When an admin explicitly configures an agent or provider to use a non-mock remote API key provider,
    # require explicit credential/key (from credential vault or provider config, never silently falling back to mock).
    provider = build_provider_instance(
        provider_name=cfg.provider_name,
        model=effective_model or "mock-deterministic-v1",
        base_url=validated_base,
        api_key=api_key,
        max_calls_per_minute=cfg.max_requests_per_minute,
        allow_env_fallback=(credential is None),
    )
    return ResolvedTarget(
        provider=provider,
        provider_config=cfg,
        model_name=provider.model,
        credential=credential,
        base_url=validated_base,
    )


async def resolve_agent_configuration(
    db: AsyncSession,
    *,
    agent_type: str | None = None,
    organization_id: uuid.UUID | None = None,
) -> tuple[ResolvedTarget, ResolvedTarget | None, AgentDefinition | None]:
    """Resolve primary and optional fallback targets dynamically from live DB state."""
    await ensure_seeded_providers_and_agents(db)

    agent_row: AgentDefinition | None = None
    if agent_type:
        agent_row = (
            await db.execute(select(AgentDefinition).where(AgentDefinition.agent_type == agent_type))
        ).scalar_one_or_none()
        if agent_row is None:
            raise ProviderUnavailableError(f"Unknown agent definition '{agent_type}'.")
        if not agent_row.is_enabled:
            raise ProviderUnavailableError(f"Agent '{agent_type}' is disabled by administrator.")

        primary = await _resolve_target(
            db,
            provider_name=agent_row.provider_name,
            model_name=agent_row.model_name,
            credential_id=agent_row.credential_id,
            custom_base_url=agent_row.custom_base_url,
            organization_id=organization_id,
        )
        validate_provider_parameters(
            agent_row.provider_name,
            temperature=float(agent_row.temperature or 0.0),
            max_tokens=int(agent_row.max_tokens or 2048),
            timeout_seconds=int(agent_row.request_timeout_seconds or 60),
        )

        # Defer fallback provider/credential validation until primary actually fails
        # so an unrelated fallback disablement never breaks an operational primary provider.
        return primary, None, agent_row

    default_cfg = (
        await db.execute(
            select(AIProviderConfig).where(
                AIProviderConfig.is_default.is_(True),
                AIProviderConfig.is_enabled.is_(True),
            )
        )
    ).scalar_one_or_none()
    provider_name = default_cfg.provider_name if default_cfg is not None else "mock"
    primary = await _resolve_target(
        db,
        provider_name=provider_name,
        model_name=default_cfg.default_model if default_cfg else "mock-deterministic-v1",
        credential_id=None,
        custom_base_url=default_cfg.base_url if default_cfg else None,
        organization_id=organization_id,
    )
    return primary, None, None


async def resolve_provider_for_agent(
    db: AsyncSession,
    *,
    agent_type: str | None = None,
) -> tuple[AIProvider, AIProviderConfig]:
    """Backward-compatible wrapper returning `(provider, provider_config)`."""
    primary, _, _ = await resolve_agent_configuration(db, agent_type=agent_type)
    return primary.provider, primary.provider_config


async def _record_usage_metric(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID | None,
    orchestration_run_id: uuid.UUID | None,
    agent_type: str,
    provider_name: str,
    model_name: str,
    credential_id: uuid.UUID | None,
    success: bool,
    fallback_used: bool,
    primary_provider_name: str | None,
    primary_model_name: str | None,
    duration_ms: int,
    usage: dict[str, int] | None,
    error_message: str | None = None,
) -> None:
    metric = AIUsageMetric(
        organization_id=organization_id,
        orchestration_run_id=orchestration_run_id,
        agent_type=agent_type,
        provider_name=provider_name,
        model_name=model_name,
        credential_id=credential_id,
        success=success,
        fallback_used=fallback_used,
        primary_provider_name=primary_provider_name,
        primary_model_name=primary_model_name,
        duration_ms=max(0, duration_ms),
        prompt_tokens=usage.get("prompt_tokens") if usage else None,
        completion_tokens=usage.get("completion_tokens") if usage else None,
        total_tokens=usage.get("total_tokens") if usage else None,
        error_message=_redact_secrets(error_message)[:500] if error_message else None,
    )
    db.add(metric)
    await db.flush()


async def run_gateway_completion_with_telemetry(
    db: AsyncSession,
    *,
    request: AIRequest,
    agent_type: str | None = None,
    organization_id: uuid.UUID | None = None,
    orchestration_run_id: uuid.UUID | None = None,
) -> GatewayExecutionResult:
    """Invoke active agent model configuration with telemetry and configurable fallback."""
    primary, fallback, agent_row = await resolve_agent_configuration(
        db,
        agent_type=agent_type,
        organization_id=organization_id,
    )
    effective_agent_type = agent_type or str(request.metadata.get("agent_type") or "gateway")
    primary_req = AIRequest(
        prompt=request.prompt,
        system_prompt=request.system_prompt,
        model=primary.model_name,
        temperature=request.temperature,
        max_tokens=request.max_tokens,
        timeout_seconds=float(agent_row.request_timeout_seconds) if agent_row else request.timeout_seconds,
        request_id=request.request_id,
        metadata=request.metadata,
    )

    started = time.perf_counter()
    try:
        response = await primary.provider.complete(primary_req)
        duration_ms = max(1, int((time.perf_counter() - started) * 1000))
        cfg = primary.provider_config
        cfg.usage_requests = int(cfg.usage_requests or 0) + 1
        cfg.usage_tokens = int(cfg.usage_tokens or 0) + int(response.usage.get("total_tokens", 0))
        cfg.last_health_status = "healthy"
        cfg.last_checked_at = datetime.now(UTC)
        await _record_usage_metric(
            db,
            organization_id=organization_id,
            orchestration_run_id=orchestration_run_id,
            agent_type=effective_agent_type,
            provider_name=response.provider,
            model_name=response.model,
            credential_id=primary.credential.id if primary.credential else None,
            success=True,
            fallback_used=False,
            primary_provider_name=primary.provider.name,
            primary_model_name=primary.model_name,
            duration_ms=duration_ms,
            usage=response.usage,
        )
        return GatewayExecutionResult(
            response=response,
            fallback_used=False,
            primary_provider=primary.provider.name,
            primary_model=primary.model_name,
            duration_ms=duration_ms,
            credential_id=primary.credential.id if primary.credential else None,
        )
    except ProviderError as primary_exc:
        primary_ms = max(1, int((time.perf_counter() - started) * 1000))
        primary.provider_config.last_health_status = "error"
        primary.provider_config.last_checked_at = datetime.now(UTC)
        await _record_usage_metric(
            db,
            organization_id=organization_id,
            orchestration_run_id=orchestration_run_id,
            agent_type=effective_agent_type,
            provider_name=primary.provider.name,
            model_name=primary.model_name,
            credential_id=primary.credential.id if primary.credential else None,
            success=False,
            fallback_used=False,
            primary_provider_name=primary.provider.name,
            primary_model_name=primary.model_name,
            duration_ms=primary_ms,
            usage=None,
            error_message=str(primary_exc),
        )

        if not (agent_row and agent_row.fallback_enabled and agent_row.fallback_provider_name):
            raise

        # Guardrail: never allow fallback to silently mask failure with MockProvider when primary was real.
        if primary.provider.name != "mock" and agent_row.fallback_provider_name == "mock":
            raise ProviderUnavailableError(
                f"Primary provider '{primary.provider.name}' failed and silent fallback to MockProvider is prohibited."
            ) from primary_exc

        fallback = await _resolve_target(
            db,
            provider_name=agent_row.fallback_provider_name,
            model_name=agent_row.fallback_model_name,
            credential_id=agent_row.fallback_credential_id,
            custom_base_url=None,
            organization_id=organization_id,
        )

        fb_req = AIRequest(
            prompt=request.prompt,
            system_prompt=request.system_prompt,
            model=fallback.model_name,
            temperature=min(1.0, request.temperature) if fallback.provider.name == "anthropic" else request.temperature,
            max_tokens=request.max_tokens,
            timeout_seconds=float(agent_row.request_timeout_seconds) if agent_row else request.timeout_seconds,
            request_id=request.request_id,
            metadata={**request.metadata, "fallback_from": primary.provider.name},
        )
        fb_started = time.perf_counter()
        try:
            fb_response = await fallback.provider.complete(fb_req)
        except ProviderError as fb_exc:
            fb_ms = max(1, int((time.perf_counter() - fb_started) * 1000))
            await _record_usage_metric(
                db,
                organization_id=organization_id,
                orchestration_run_id=orchestration_run_id,
                agent_type=effective_agent_type,
                provider_name=fallback.provider.name,
                model_name=fallback.model_name,
                credential_id=fallback.credential.id if fallback.credential else None,
                success=False,
                fallback_used=True,
                primary_provider_name=primary.provider.name,
                primary_model_name=primary.model_name,
                duration_ms=fb_ms,
                usage=None,
                error_message=str(fb_exc),
            )
            raise ProviderUnavailableError(
                f"Primary '{primary.provider.name}' failed ({_redact_secrets(str(primary_exc))}) "
                f"and fallback '{fallback.provider.name}' also failed ({_redact_secrets(str(fb_exc))})."
            ) from fb_exc

        fb_ms = max(1, int((time.perf_counter() - fb_started) * 1000))
        fb_cfg = fallback.provider_config
        fb_cfg.usage_requests = int(fb_cfg.usage_requests or 0) + 1
        fb_cfg.usage_tokens = int(fb_cfg.usage_tokens or 0) + int(fb_response.usage.get("total_tokens", 0))
        fb_cfg.last_health_status = "healthy"
        fb_cfg.last_checked_at = datetime.now(UTC)
        await _record_usage_metric(
            db,
            organization_id=organization_id,
            orchestration_run_id=orchestration_run_id,
            agent_type=effective_agent_type,
            provider_name=fb_response.provider,
            model_name=fb_response.model,
            credential_id=fallback.credential.id if fallback.credential else None,
            success=True,
            fallback_used=True,
            primary_provider_name=primary.provider.name,
            primary_model_name=primary.model_name,
            duration_ms=fb_ms,
            usage=fb_response.usage,
        )
        return GatewayExecutionResult(
            response=fb_response,
            fallback_used=True,
            primary_provider=primary.provider.name,
            primary_model=primary.model_name,
            duration_ms=fb_ms,
            credential_id=fallback.credential.id if fallback.credential else None,
        )


async def run_gateway_completion(
    db: AsyncSession,
    *,
    request: AIRequest,
    agent_type: str | None = None,
) -> AIResponse:
    """Invoke the resolved AI provider and record usage telemetry safely."""
    res = await run_gateway_completion_with_telemetry(db, request=request, agent_type=agent_type)
    return res.response


async def run_connection_test_and_record(
    db: AsyncSession,
    *,
    provider_name: str,
    model_name: str | None,
    credential_id: uuid.UUID | None,
    raw_api_key: str | None,
    base_url: str | None,
    timeout_seconds: float,
    tested_by: uuid.UUID | None,
    organization_id: uuid.UUID | None = None,
    agent_type: str | None = None,
    persist_agent_status: bool = False,
) -> AIConnectionTest:
    """Validate config, decrypt credential inside backend, verify genuine model output, and log history."""
    await ensure_seeded_providers_and_agents(db)
    settings = get_settings()
    if provider_name == "mock" and settings.app_env.lower() == "production":
        raise ProviderUnavailableError(
            "Development MockProvider cannot be used in production. Configure a real external AI provider and credential."
        )

    cfg = (
        await db.execute(select(AIProviderConfig).where(AIProviderConfig.provider_name == provider_name))
    ).scalar_one_or_none()

    if cfg is None:
        test_row = AIConnectionTest(
            organization_id=organization_id,
            agent_type=agent_type,
            provider_name=provider_name,
            model_name=model_name,
            credential_id=credential_id,
            status="invalid_configuration",
            latency_ms=0,
            error_message=f"Unknown provider '{provider_name}'.",
            tested_by=tested_by,
        )
        db.add(test_row)
        await db.flush()
        return test_row

    effective_key = raw_api_key.strip() if raw_api_key and raw_api_key.strip() else None
    effective_base = base_url or cfg.base_url
    effective_cred_id = credential_id

    try:
        if effective_key is None and credential_id is not None:
            cred = (
                await db.execute(select(AICredential).where(AICredential.id == credential_id))
            ).scalar_one_or_none()
            if cred is None:
                raise ProviderError("Selected credential does not exist.")
            if not cred.is_active:
                raise ProviderError(f"Selected credential '{cred.name}' is disabled.")
            if cred.provider_name != provider_name:
                raise ProviderError(
                    f"Credential '{cred.name}' belongs to '{cred.provider_name}', not '{provider_name}'."
                )
            effective_key = decrypt_secret(cred.encrypted_api_key)
            if not base_url and cred.custom_base_url:
                effective_base = cred.custom_base_url
        elif effective_key is None and cfg.encrypted_api_key:
            effective_key = decrypt_secret(cfg.encrypted_api_key)

        effective_model = (model_name or cfg.default_model or "").strip()
        if not effective_model and provider_name != "mock":
            raise ProviderError(f"Model ID is required to test provider '{provider_name}'.")

        provider = build_provider_instance(
            provider_name=provider_name,
            model=effective_model or "mock-deterministic-v1",
            base_url=effective_base,
            api_key=effective_key,
            max_calls_per_minute=cfg.max_requests_per_minute,
            allow_env_fallback=(credential_id is None and raw_api_key is None),
        )
        result = await provider.verify_inference(timeout_seconds=timeout_seconds)
    except Exception as exc:  # noqa: BLE001
        result = {
            "provider": provider_name,
            "model": model_name,
            "status": "invalid_configuration",
            "latency_ms": 0,
            "detail": _redact_secrets(str(exc)),
        }

    status_val = str(result.get("status", "provider_unavailable"))
    latency_val = result.get("latency_ms")
    detail_val = _redact_secrets(str(result.get("detail") or ""))[:500]
    tested_model = str(result.get("model") or model_name or cfg.default_model or "") or None

    test_row = AIConnectionTest(
        organization_id=organization_id,
        agent_type=agent_type,
        provider_name=provider_name,
        model_name=tested_model,
        credential_id=effective_cred_id,
        status=status_val,
        latency_ms=int(latency_val) if latency_val is not None else None,
        error_message=None if status_val == "connected" else detail_val,
        tested_by=tested_by,
    )
    db.add(test_row)

    cfg.last_health_status = "healthy" if status_val == "connected" else status_val
    cfg.last_checked_at = datetime.now(UTC)

    if persist_agent_status and agent_type:
        agent_row = (
            await db.execute(select(AgentDefinition).where(AgentDefinition.agent_type == agent_type))
        ).scalar_one_or_none()
        if agent_row is not None:
            agent_row.last_connection_status = status_val
            agent_row.last_connection_tested_at = datetime.now(UTC)
            agent_row.last_connection_latency_ms = test_row.latency_ms
            agent_row.last_connection_error = test_row.error_message

    await db.flush()
    return test_row
