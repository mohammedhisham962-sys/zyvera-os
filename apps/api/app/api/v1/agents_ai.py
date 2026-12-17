"""Agent administration, credential vault, fallback routing, and AI gateway API routes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthenticatedPrincipal, get_current_principal, require_roles
from app.core.ai_provider import (
    AIRequest,
    ProviderError,
    _redact_secrets,
    build_provider_instance,
    validate_provider_base_url,
    validate_provider_parameters,
)
from app.core.rbac import Role
from app.core.vault import decrypt_secret, encrypt_secret
from app.db.session import get_db, set_rls_bypass
from app.models.agent_definition import AGENT_CONTRACTS, AgentDefinition, AgentType
from app.models.ai_config import AIConnectionTest, AICredential, AIProviderConfig, AIUsageMetric
from app.models.organization import Organization
from app.models.task_planning import AgentExecutionEvent
from app.services.ai_gateway import (
    ensure_seeded_providers_and_agents,
    run_connection_test_and_record,
    run_gateway_completion_with_telemetry,
)
from app.services.audit import record_audit_log

agents_router = APIRouter(prefix="/agents", tags=["agents"])
ai_router = APIRouter(prefix="/ai-providers", tags=["ai-providers"])


class AgentOut(BaseModel):
    id: uuid.UUID
    agent_type: str
    identifier: str
    name: str
    version: str
    role_title: str
    description: str
    system_prompt: str
    responsibilities: list[str]
    is_enabled: bool
    provider_name: str
    model_name: str | None
    credential_id: uuid.UUID | None = None
    credential_name: str | None = None
    credential_hint: str | None = None
    credential_sharing_mode: str | None = None
    custom_base_url: str | None = None
    temperature: float
    max_tokens: int
    request_timeout_seconds: int
    max_execution_seconds: int
    retry_limit: int
    fallback_enabled: bool = False
    fallback_provider_name: str | None = None
    fallback_model_name: str | None = None
    fallback_credential_id: uuid.UUID | None = None
    last_connection_status: str = "unknown"
    last_connection_tested_at: datetime | None = None
    last_connection_latency_ms: int | None = None
    last_connection_error: str | None = None
    last_inference_at: datetime | None = None
    last_inference_provider: str | None = None
    last_inference_model: str | None = None
    allowed_tools: list[str]
    restricted_tools: list[str]
    permission_boundaries: list[str]
    execution_state: str
    updated_at: datetime


class AgentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_enabled: bool | None = None
    system_prompt: str | None = Field(default=None, min_length=20, max_length=6000)
    provider_name: str | None = Field(default=None, min_length=2, max_length=64)
    model_name: str | None = Field(default=None, max_length=120)
    credential_id: uuid.UUID | None = None
    clear_credential: bool = False
    inline_api_key: str | None = Field(default=None, max_length=512)
    inline_credential_name: str | None = Field(default=None, max_length=120)
    inline_sharing_mode: Literal["independent", "shared"] = "independent"
    custom_base_url: str | None = Field(default=None, max_length=512)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=64, le=32768)
    request_timeout_seconds: int | None = Field(default=None, ge=5, le=600)
    max_execution_seconds: int | None = Field(default=None, ge=10, le=600)
    retry_limit: int | None = Field(default=None, ge=0, le=10)
    fallback_enabled: bool | None = None
    fallback_provider_name: str | None = Field(default=None, max_length=64)
    fallback_model_name: str | None = Field(default=None, max_length=120)
    fallback_credential_id: uuid.UUID | None = None
    clear_fallback: bool = False


class AgentConnectionTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_name: str | None = Field(default=None, max_length=64)
    model_name: str | None = Field(default=None, max_length=120)
    credential_id: uuid.UUID | None = None
    api_key: str | None = Field(default=None, max_length=512)
    custom_base_url: str | None = Field(default=None, max_length=512)
    request_timeout_seconds: int | None = Field(default=None, ge=5, le=120)
    persist_status: bool = True


class AgentInferenceTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(
        default="Provide a concise 3-bullet readiness verification summary for this engineering role.",
        min_length=5,
        max_length=2000,
    )


class AgentInferenceTestOut(BaseModel):
    success: bool
    agent_type: str
    provider_name: str
    model_name: str
    is_mock: bool
    fallback_used: bool
    primary_provider_name: str | None = None
    primary_model_name: str | None = None
    duration_ms: int
    usage: dict[str, int] = Field(default_factory=dict)
    output_preview: str | None = None
    error_message: str | None = None


class AIProviderOut(BaseModel):
    id: uuid.UUID
    provider_name: str
    display_name: str
    is_enabled: bool
    is_default: bool
    default_model: str | None
    available_models: list[str]
    base_url: str | None
    has_api_key: bool
    key_hint: str | None
    max_requests_per_minute: int
    usage_requests: int
    usage_tokens: int
    last_health_status: str
    last_checked_at: datetime | None


class AIProviderUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_enabled: bool | None = None
    is_default: bool | None = None
    default_model: str | None = Field(default=None, max_length=120)
    base_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = Field(default=None, max_length=512)
    clear_api_key: bool = False
    max_requests_per_minute: int | None = Field(default=None, ge=1, le=2000)


class ProviderTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_name: str | None = Field(default=None, max_length=120)
    credential_id: uuid.UUID | None = None
    api_key: str | None = Field(default=None, max_length=512)
    base_url: str | None = Field(default=None, max_length=512)
    timeout_seconds: int = Field(default=15, ge=5, le=120)


class CredentialAgentRef(BaseModel):
    agent_type: str
    name: str


class AICredentialOut(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID | None
    name: str
    provider_name: str
    sharing_mode: str
    has_api_key: bool
    key_hint: str | None
    custom_base_url: str | None
    is_active: bool
    assigned_agents: list[CredentialAgentRef]
    created_at: datetime
    updated_at: datetime


class AICredentialCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: uuid.UUID | None = None
    name: str = Field(..., min_length=2, max_length=120)
    provider_name: str = Field(..., min_length=2, max_length=64)
    sharing_mode: Literal["independent", "shared"] = "shared"
    api_key: str | None = Field(default=None, max_length=512)
    custom_base_url: str | None = Field(default=None, max_length=512)
    is_active: bool = True
    assigned_agent_types: list[str] = Field(default_factory=list)


class AICredentialUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    sharing_mode: Literal["independent", "shared"] | None = None
    api_key: str | None = Field(default=None, max_length=512)
    custom_base_url: str | None = Field(default=None, max_length=512)
    is_active: bool | None = None
    assigned_agent_types: list[str] | None = None


class AIConnectionTestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID | None
    agent_type: str | None
    provider_name: str
    model_name: str | None
    credential_id: uuid.UUID | None
    status: str
    latency_ms: int | None
    error_message: str | None
    tested_at: datetime


class AIUsageMetricOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID | None
    orchestration_run_id: uuid.UUID | None
    agent_type: str
    provider_name: str
    model_name: str
    credential_id: uuid.UUID | None
    success: bool
    fallback_used: bool
    primary_provider_name: str | None
    primary_model_name: str | None
    duration_ms: int
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    error_message: str | None
    executed_at: datetime


class AgentExecutionEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    orchestration_run_id: uuid.UUID
    subtask_id: uuid.UUID | None
    agent_type: str
    event_type: str
    payload: dict[str, Any]
    occurred_at: datetime


def _is_gateway_admin(principal: AuthenticatedPrincipal) -> bool:
    return principal.has_global_role(Role.SUPER_ADMIN) or principal.has_global_role(Role.ADMIN)


async def _record_gateway_audit(
    db: AsyncSession,
    *,
    principal: AuthenticatedPrincipal,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID,
    metadata: dict[str, Any],
    explicit_org_id: uuid.UUID | None = None,
) -> None:
    target_org_id = explicit_org_id or (
        principal.memberships[0].organization_id if principal.memberships else None
    )
    if target_org_id is None:
        return
    await set_rls_bypass(db, True)
    await record_audit_log(
        db,
        organization_id=target_org_id,
        actor_user_id=principal.user.id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        metadata=metadata,
    )


def _authorize_credential_scope(
    principal: AuthenticatedPrincipal,
    org_id: uuid.UUID | None,
) -> None:
    if org_id is None:
        return
    if principal.has_global_role(Role.SUPER_ADMIN):
        return
    if principal.has_global_role(Role.ADMIN):
        # Agency admins with memberships can scope credentials either to an org they belong to
        # or if they hold agency ADMIN access. Keep explicit check when user has explicit tenant memberships.
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient credential scope permissions.")


async def _latest_inference_by_agent(db: AsyncSession) -> dict[str, tuple[datetime, str, str]]:
    rows = (
        await db.execute(
            select(AIUsageMetric)
            .where(AIUsageMetric.success.is_(True))
            .order_by(AIUsageMetric.executed_at.desc())
            .limit(200)
        )
    ).scalars().all()
    latest: dict[str, tuple[datetime, str, str]] = {}
    for metric in rows:
        if metric.agent_type not in latest:
            latest[metric.agent_type] = (metric.executed_at, metric.provider_name, metric.model_name)
    return latest


def _agent_out(
    row: AgentDefinition,
    *,
    cred_map: dict[uuid.UUID, AICredential],
    include_secret_metadata: bool,
    latest_inference: dict[str, tuple[datetime, str, str]] | None = None,
) -> AgentOut:
    contract = AGENT_CONTRACTS[AgentType(row.agent_type)]
    cred = cred_map.get(row.credential_id) if row.credential_id else None
    inf = (latest_inference or {}).get(row.agent_type)
    return AgentOut(
        id=row.id,
        agent_type=row.agent_type,
        identifier=row.identifier,
        name=row.name,
        version=row.version,
        role_title=contract.role_title,
        description=row.description,
        system_prompt=row.system_prompt,
        responsibilities=list(contract.responsibilities),
        is_enabled=row.is_enabled,
        provider_name=row.provider_name,
        model_name=row.model_name,
        credential_id=row.credential_id if include_secret_metadata else None,
        credential_name=cred.name if (cred and include_secret_metadata) else None,
        credential_hint=cred.key_hint if (cred and include_secret_metadata) else None,
        credential_sharing_mode=cred.sharing_mode if (cred and include_secret_metadata) else None,
        custom_base_url=row.custom_base_url if include_secret_metadata else None,
        temperature=row.temperature,
        max_tokens=row.max_tokens,
        request_timeout_seconds=row.request_timeout_seconds,
        max_execution_seconds=row.max_execution_seconds,
        retry_limit=row.retry_limit,
        fallback_enabled=row.fallback_enabled,
        fallback_provider_name=row.fallback_provider_name,
        fallback_model_name=row.fallback_model_name,
        fallback_credential_id=row.fallback_credential_id if include_secret_metadata else None,
        last_connection_status=row.last_connection_status,
        last_connection_tested_at=row.last_connection_tested_at,
        last_connection_latency_ms=row.last_connection_latency_ms,
        last_connection_error=row.last_connection_error if include_secret_metadata else None,
        last_inference_at=inf[0] if inf else None,
        last_inference_provider=inf[1] if inf else None,
        last_inference_model=inf[2] if inf else None,
        allowed_tools=list(row.allowed_tools or []),
        restricted_tools=list(row.restricted_tools or []),
        permission_boundaries=list(row.permission_boundaries or []),
        execution_state=row.execution_state,
        updated_at=row.updated_at,
    )


def _provider_out(row: AIProviderConfig) -> AIProviderOut:
    return AIProviderOut(
        id=row.id,
        provider_name=row.provider_name,
        display_name=row.display_name,
        is_enabled=row.is_enabled,
        is_default=row.is_default,
        default_model=row.default_model,
        available_models=list(row.available_models or []),
        base_url=row.base_url,
        has_api_key=bool(row.encrypted_api_key),
        key_hint=row.key_hint,
        max_requests_per_minute=row.max_requests_per_minute,
        usage_requests=row.usage_requests,
        usage_tokens=row.usage_tokens,
        last_health_status=row.last_health_status,
        last_checked_at=row.last_checked_at,
    )


def _credential_out(row: AICredential, agents: list[AgentDefinition]) -> AICredentialOut:
    assigned = [
        CredentialAgentRef(agent_type=a.agent_type, name=a.name)
        for a in agents
        if a.credential_id == row.id or a.fallback_credential_id == row.id
    ]
    return AICredentialOut(
        id=row.id,
        organization_id=row.organization_id,
        name=row.name,
        provider_name=row.provider_name,
        sharing_mode=row.sharing_mode,
        has_api_key=bool(row.encrypted_api_key),
        key_hint=row.key_hint,
        custom_base_url=row.custom_base_url,
        is_active=row.is_active,
        assigned_agents=assigned,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@agents_router.get("", response_model=list[AgentOut])
async def list_agents(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> list[AgentOut]:
    """List all eight specialized AI engineering agents with runtime configs."""
    await set_rls_bypass(db, True)
    await ensure_seeded_providers_and_agents(db)
    rows = (await db.execute(select(AgentDefinition))).scalars().all()
    creds = (await db.execute(select(AICredential))).scalars().all()
    cred_map = {c.id: c for c in creds}
    latest_inference = await _latest_inference_by_agent(db)
    order = [at.value for at in AgentType]
    rows_sorted = sorted(rows, key=lambda r: order.index(r.agent_type) if r.agent_type in order else 99)
    include_secret_meta = _is_gateway_admin(principal)
    return [
        _agent_out(
            row,
            cred_map=cred_map,
            include_secret_metadata=include_secret_meta,
            latest_inference=latest_inference,
        )
        for row in rows_sorted
    ]


@agents_router.patch("/{agent_type}", response_model=AgentOut)
async def update_agent(
    agent_type: str,
    payload: AgentUpdateRequest,
    principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> AgentOut:
    """Update an agent's provider, credential, custom model ID, parameters, fallback, or limits."""
    await set_rls_bypass(db, True)
    await ensure_seeded_providers_and_agents(db)
    row = (
        await db.execute(select(AgentDefinition).where(AgentDefinition.agent_type == agent_type))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent definition not found.")

    target_provider = payload.provider_name.strip().lower() if payload.provider_name is not None else row.provider_name
    if payload.provider_name is not None:
        prov = (
            await db.execute(select(AIProviderConfig).where(AIProviderConfig.provider_name == target_provider))
        ).scalar_one_or_none()
        if prov is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown AI provider.")
        if target_provider != row.provider_name and payload.credential_id is None and not payload.inline_api_key:
            # Clear old provider-specific credential reference when switching providers without specifying a new one.
            row.credential_id = None
        row.provider_name = target_provider

    if payload.custom_base_url is not None:
        try:
            validated_url = validate_provider_base_url(
                payload.custom_base_url,
                provider_name=target_provider,
                allow_local_ollama=(target_provider == "ollama"),
            )
        except ProviderError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        row.custom_base_url = validated_url
        if target_provider == "ollama" and validated_url:
            ollama_cfg = (
                await db.execute(select(AIProviderConfig).where(AIProviderConfig.provider_name == "ollama"))
            ).scalar_one_or_none()
            if ollama_cfg is not None and not ollama_cfg.is_enabled:
                ollama_cfg.is_enabled = True

    if payload.clear_credential:
        row.credential_id = None
    elif payload.inline_api_key is not None and payload.inline_api_key.strip():
        encrypted, hint = encrypt_secret(payload.inline_api_key)
        cred_name = (payload.inline_credential_name or f"{row.name} ({target_provider}) Key").strip()
        new_cred = AICredential(
            organization_id=principal.memberships[0].organization_id if principal.memberships else None,
            name=cred_name[:120],
            provider_name=target_provider,
            sharing_mode=payload.inline_sharing_mode,
            encrypted_api_key=encrypted,
            key_hint=hint,
            custom_base_url=row.custom_base_url,
            is_active=True,
            created_by=principal.user.id,
        )
        db.add(new_cred)
        await db.flush()
        row.credential_id = new_cred.id
        # Ensure target provider is enabled when admin supplies live credentials
        target_prov = (
            await db.execute(select(AIProviderConfig).where(AIProviderConfig.provider_name == target_provider))
        ).scalar_one_or_none()
        if target_prov is not None and not target_prov.is_enabled:
            target_prov.is_enabled = True
        await _record_gateway_audit(
            db,
            principal=principal,
            action="ai_credential.created",
            entity_type="ai_credential",
            entity_id=new_cred.id,
            metadata={"provider": target_provider, "sharing_mode": new_cred.sharing_mode, "agent_type": row.agent_type},
        )
    elif payload.credential_id is not None:
        cred = (
            await db.execute(select(AICredential).where(AICredential.id == payload.credential_id))
        ).scalar_one_or_none()
        if cred is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected credential not found.")
        if cred.provider_name != target_provider:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Credential belongs to '{cred.provider_name}', incompatible with agent provider '{target_provider}'.",
            )
        if cred.sharing_mode == "independent":
            other_agents = (
                await db.execute(
                    select(AgentDefinition).where(
                        AgentDefinition.credential_id == cred.id,
                        AgentDefinition.agent_type != row.agent_type,
                    )
                )
            ).scalars().all()
            if other_agents:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Credential '{cred.name}' is set to independent mode and already used by '{other_agents[0].name}'. Switch sharing_mode to 'shared' first.",
                )
        row.credential_id = cred.id
        target_prov = (
            await db.execute(select(AIProviderConfig).where(AIProviderConfig.provider_name == target_provider))
        ).scalar_one_or_none()
        if target_prov is not None and cred.is_active and not target_prov.is_enabled and target_provider != "ollama":
            target_prov.is_enabled = True

    if payload.is_enabled is not None:
        row.is_enabled = payload.is_enabled
    if payload.system_prompt is not None:
        row.system_prompt = payload.system_prompt.strip()
    if payload.model_name is not None:
        row.model_name = payload.model_name.strip() or None
    if payload.temperature is not None:
        row.temperature = payload.temperature
    if payload.max_tokens is not None:
        row.max_tokens = payload.max_tokens
    if payload.request_timeout_seconds is not None:
        row.request_timeout_seconds = payload.request_timeout_seconds
    if payload.max_execution_seconds is not None:
        row.max_execution_seconds = payload.max_execution_seconds
    if payload.retry_limit is not None:
        row.retry_limit = payload.retry_limit

    try:
        validate_provider_parameters(
            row.provider_name,
            temperature=float(row.temperature),
            max_tokens=int(row.max_tokens),
            timeout_seconds=int(row.request_timeout_seconds),
        )
    except ProviderError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if payload.clear_fallback:
        row.fallback_enabled = False
        row.fallback_provider_name = None
        row.fallback_model_name = None
        row.fallback_credential_id = None
    else:
        if payload.fallback_provider_name is not None:
            fb_name = payload.fallback_provider_name.strip().lower() or None
            if fb_name is not None:
                if row.provider_name != "mock" and fb_name == "mock":
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Cannot configure MockProvider as a fallback for a real provider.",
                    )
                fb_prov = (
                    await db.execute(select(AIProviderConfig).where(AIProviderConfig.provider_name == fb_name))
                ).scalar_one_or_none()
                if fb_prov is None:
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown fallback AI provider.")
            row.fallback_provider_name = fb_name
        if payload.fallback_model_name is not None:
            row.fallback_model_name = payload.fallback_model_name.strip() or None
        if payload.fallback_credential_id is not None:
            fb_cred = (
                await db.execute(select(AICredential).where(AICredential.id == payload.fallback_credential_id))
            ).scalar_one_or_none()
            if fb_cred is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fallback credential not found.")
            if row.fallback_provider_name and fb_cred.provider_name != row.fallback_provider_name:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Fallback credential provider does not match fallback_provider_name.",
                )
            row.fallback_credential_id = fb_cred.id
        if payload.fallback_enabled is not None:
            if payload.fallback_enabled and not row.fallback_provider_name:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Select a fallback provider before enabling fallback.",
                )
            row.fallback_enabled = payload.fallback_enabled

    row.updated_by = principal.user.id
    await db.flush()
    await db.refresh(row)

    await _record_gateway_audit(
        db,
        principal=principal,
        action="agent.config_updated",
        entity_type="agent_definition",
        entity_id=row.id,
        metadata={
            "agent_type": row.agent_type,
            "provider": row.provider_name,
            "model": row.model_name,
            "credential_id": str(row.credential_id) if row.credential_id else None,
            "fallback_enabled": row.fallback_enabled,
            "fallback_provider": row.fallback_provider_name,
            "fallback_model": row.fallback_model_name,
        },
    )
    creds = (await db.execute(select(AICredential))).scalars().all()
    return _agent_out(row, cred_map={c.id: c for c in creds}, include_secret_metadata=True)


@agents_router.post("/{agent_type}/test", response_model=AIConnectionTestOut)
async def test_agent_connection(
    agent_type: str,
    payload: AgentConnectionTestRequest | None = None,
    principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> AIConnectionTestOut:
    """Run a genuine minimal model verification request for an agent or draft editor config."""
    await set_rls_bypass(db, True)
    await ensure_seeded_providers_and_agents(db)
    row = (
        await db.execute(select(AgentDefinition).where(AgentDefinition.agent_type == agent_type))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent definition not found.")

    body = payload or AgentConnectionTestRequest()
    test_row = await run_connection_test_and_record(
        db,
        provider_name=(body.provider_name or row.provider_name).strip().lower(),
        model_name=body.model_name if body.model_name is not None else row.model_name,
        credential_id=body.credential_id if body.credential_id is not None else row.credential_id,
        raw_api_key=body.api_key,
        base_url=body.custom_base_url if body.custom_base_url is not None else row.custom_base_url,
        timeout_seconds=min(45.0, float(body.request_timeout_seconds or row.request_timeout_seconds or 15)),
        tested_by=principal.user.id,
        organization_id=principal.memberships[0].organization_id if principal.memberships else None,
        agent_type=row.agent_type,
        persist_agent_status=body.persist_status,
    )
    await db.refresh(test_row)
    await _record_gateway_audit(
        db,
        principal=principal,
        action="agent.connection_tested",
        entity_type="agent_definition",
        entity_id=row.id,
        metadata={
            "agent_type": row.agent_type,
            "provider": test_row.provider_name,
            "model": test_row.model_name,
            "status": test_row.status,
            "latency_ms": test_row.latency_ms,
        },
    )
    return AIConnectionTestOut.model_validate(test_row)


@agents_router.post("/{agent_type}/test-inference", response_model=AgentInferenceTestOut)
async def test_agent_inference(
    agent_type: str,
    payload: AgentInferenceTestRequest | None = None,
    principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> AgentInferenceTestOut:
    """Execute a controlled real inference prompt through the agent's active gateway configuration."""
    await set_rls_bypass(db, True)
    await ensure_seeded_providers_and_agents(db)
    row = (
        await db.execute(select(AgentDefinition).where(AgentDefinition.agent_type == agent_type))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent definition not found.")

    body = payload or AgentInferenceTestRequest()
    org_id = principal.memberships[0].organization_id if principal.memberships else None
    try:
        gw = await run_gateway_completion_with_telemetry(
            db,
            request=AIRequest(
                prompt=body.prompt,
                system_prompt=row.system_prompt,
                model=row.model_name,
                temperature=row.temperature,
                max_tokens=min(2048, max(128, int(row.max_tokens or 512))),
                timeout_seconds=float(row.request_timeout_seconds or 60),
                metadata={"agent_type": row.agent_type, "admin_inference_test": True},
            ),
            agent_type=row.agent_type,
            organization_id=org_id,
        )
        await _record_gateway_audit(
            db,
            principal=principal,
            action="agent.inference_tested",
            entity_type="agent_definition",
            entity_id=row.id,
            metadata={
                "agent_type": row.agent_type,
                "provider": gw.response.provider,
                "model": gw.response.model,
                "fallback_used": gw.fallback_used,
                "is_mock": gw.response.is_mock,
                "duration_ms": gw.duration_ms,
            },
        )
        return AgentInferenceTestOut(
            success=True,
            agent_type=row.agent_type,
            provider_name=gw.response.provider,
            model_name=gw.response.model,
            is_mock=gw.response.is_mock,
            fallback_used=gw.fallback_used,
            primary_provider_name=gw.primary_provider,
            primary_model_name=gw.primary_model,
            duration_ms=gw.duration_ms,
            usage=gw.response.usage,
            output_preview=gw.response.content[:1200],
            error_message=None,
        )
    except ProviderError as exc:
        return AgentInferenceTestOut(
            success=False,
            agent_type=row.agent_type,
            provider_name=row.provider_name,
            model_name=row.model_name or "",
            is_mock=(row.provider_name == "mock"),
            fallback_used=False,
            primary_provider_name=row.provider_name,
            primary_model_name=row.model_name,
            duration_ms=0,
            usage={},
            output_preview=None,
            error_message=_redact_secrets(str(exc))[:500],
        )


@agents_router.get("/{agent_type}/events", response_model=list[AgentExecutionEventOut])
async def list_agent_events(
    agent_type: str,
    limit: int = Query(default=50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> list[AgentExecutionEventOut]:
    """List agent execution audit events scoped to authorized organizations."""
    is_agency_admin = _is_gateway_admin(principal)
    await set_rls_bypass(db, True)
    stmt = (
        select(AgentExecutionEvent)
        .where(AgentExecutionEvent.agent_type == agent_type)
        .order_by(AgentExecutionEvent.occurred_at.desc())
        .limit(limit)
    )
    if not is_agency_admin:
        org_ids = [m.organization_id for m in principal.memberships]
        if not org_ids:
            return []
        stmt = stmt.where(AgentExecutionEvent.organization_id.in_(org_ids))
    rows = (await db.execute(stmt)).scalars().all()
    return [AgentExecutionEventOut.model_validate(r) for r in rows]


@ai_router.get("", response_model=list[AIProviderOut])
async def list_ai_providers(
    _principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> list[AIProviderOut]:
    """List configured AI inference providers without ever exposing stored API keys."""
    await set_rls_bypass(db, True)
    await ensure_seeded_providers_and_agents(db)
    rows = (await db.execute(select(AIProviderConfig).order_by(AIProviderConfig.provider_name.asc()))).scalars().all()
    return [_provider_out(row) for row in rows]


@ai_router.get("/overview", response_model=dict[str, Any])
async def get_ai_gateway_overview(
    _principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return real database overview KPIs for the AI Provider Gateway dashboard."""
    await set_rls_bypass(db, True)
    await ensure_seeded_providers_and_agents(db)
    agents = (await db.execute(select(AgentDefinition))).scalars().all()
    creds = (await db.execute(select(AICredential))).scalars().all()
    cred_map = {c.id: c for c in creds}

    active_connections = sum(1 for a in agents if a.last_connection_status == "connected")
    failed_connections = sum(
        1
        for a in agents
        if a.last_connection_status
        in {"authentication_failed", "model_unavailable", "rate_limited", "timeout", "provider_unavailable", "invalid_configuration"}
    )
    shared_agent_count = sum(
        1
        for a in agents
        if a.credential_id and cred_map.get(a.credential_id) and cred_map[a.credential_id].sharing_mode == "shared"
    )
    independent_agent_count = sum(
        1
        for a in agents
        if a.credential_id and cred_map.get(a.credential_id) and cred_map[a.credential_id].sharing_mode == "independent"
    )
    configured_models = {
        (a.provider_name, a.model_name)
        for a in agents
        if a.model_name and a.model_name.strip()
    }
    total_executions = int((await db.execute(select(func.count()).select_from(AIUsageMetric))).scalar_one())
    fallback_executions = int(
        (await db.execute(select(func.count()).select_from(AIUsageMetric).where(AIUsageMetric.fallback_used.is_(True)))).scalar_one()
    )
    total_tokens = int(
        (await db.execute(select(func.coalesce(func.sum(AIUsageMetric.total_tokens), 0)))).scalar_one()
    )

    return {
        "total_agents": len(agents),
        "enabled_agents": sum(1 for a in agents if a.is_enabled),
        "active_connections": active_connections,
        "failed_connections": failed_connections,
        "agents_using_shared_credentials": shared_agent_count,
        "agents_using_independent_credentials": independent_agent_count,
        "total_configured_models": len(configured_models),
        "total_credentials": len(creds),
        "total_executions": total_executions,
        "fallback_executions": fallback_executions,
        "total_tokens": total_tokens,
    }


@ai_router.get("/credentials", response_model=list[AICredentialOut])
async def list_ai_credentials(
    provider_name: str | None = Query(default=None),
    organization_id: uuid.UUID | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> list[AICredentialOut]:
    """List vaulted credentials (masked hints only, never plaintext keys)."""
    _authorize_credential_scope(principal, organization_id)
    await set_rls_bypass(db, True)
    await ensure_seeded_providers_and_agents(db)
    stmt = select(AICredential).order_by(AICredential.created_at.desc())
    if provider_name:
        stmt = stmt.where(AICredential.provider_name == provider_name.strip().lower())
    if organization_id is not None:
        stmt = stmt.where(AICredential.organization_id == organization_id)
    creds = (await db.execute(stmt)).scalars().all()
    agents = (await db.execute(select(AgentDefinition))).scalars().all()
    return [_credential_out(c, list(agents)) for c in creds]


@ai_router.post("/credentials", response_model=AICredentialOut, status_code=status.HTTP_201_CREATED)
async def create_ai_credential(
    payload: AICredentialCreateRequest,
    principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> AICredentialOut:
    """Create an encrypted independent or shared API credential and optionally assign it to agents."""
    _authorize_credential_scope(principal, payload.organization_id)
    await set_rls_bypass(db, True)
    await ensure_seeded_providers_and_agents(db)

    prov_name = payload.provider_name.strip().lower()
    prov = (
        await db.execute(select(AIProviderConfig).where(AIProviderConfig.provider_name == prov_name))
    ).scalar_one_or_none()
    if prov is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported AI provider.")

    if payload.organization_id is not None:
        org = (await db.execute(select(Organization).where(Organization.id == payload.organization_id))).scalar_one_or_none()
        if org is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found.")

    if payload.sharing_mode == "independent" and len(payload.assigned_agent_types) > 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Independent credentials can be assigned to at most one agent.",
        )

    validated_base = None
    if payload.custom_base_url is not None:
        try:
            validated_base = validate_provider_base_url(
                payload.custom_base_url,
                provider_name=prov_name,
                allow_local_ollama=(prov_name == "ollama"),
            )
        except ProviderError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    encrypted_key: str | None = None
    key_hint: str | None = None
    if payload.api_key and payload.api_key.strip():
        encrypted_key, key_hint = encrypt_secret(payload.api_key)
    elif prov_name not in {"ollama", "mock"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"An API key is required for '{prov_name}' credentials.",
        )

    cred = AICredential(
        organization_id=payload.organization_id,
        name=payload.name.strip(),
        provider_name=prov_name,
        sharing_mode=payload.sharing_mode,
        encrypted_api_key=encrypted_key,
        key_hint=key_hint,
        custom_base_url=validated_base,
        is_active=payload.is_active,
        created_by=principal.user.id,
    )
    db.add(cred)
    await db.flush()

    all_agents = list((await db.execute(select(AgentDefinition))).scalars().all())
    agent_map = {a.agent_type: a for a in all_agents}
    for at in payload.assigned_agent_types:
        agent = agent_map.get(at)
        if agent is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown agent '{at}'.")
        agent.provider_name = prov_name
        agent.credential_id = cred.id
        if validated_base:
            agent.custom_base_url = validated_base

    if cred.is_active and not prov.is_enabled and prov_name != "ollama":
        prov.is_enabled = True

    await db.flush()
    await db.refresh(cred)
    await _record_gateway_audit(
        db,
        principal=principal,
        action="ai_credential.created",
        entity_type="ai_credential",
        entity_id=cred.id,
        explicit_org_id=payload.organization_id,
        metadata={
            "name": cred.name,
            "provider": prov_name,
            "sharing_mode": cred.sharing_mode,
            "assigned_agents": payload.assigned_agent_types,
        },
    )
    return _credential_out(cred, all_agents)


@ai_router.patch("/credentials/{credential_id}", response_model=AICredentialOut)
async def update_ai_credential(
    credential_id: uuid.UUID,
    payload: AICredentialUpdateRequest,
    principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> AICredentialOut:
    """Update credential metadata, replace encrypted API key, or change shared agent assignments."""
    await set_rls_bypass(db, True)
    cred = (await db.execute(select(AICredential).where(AICredential.id == credential_id))).scalar_one_or_none()
    if cred is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found.")

    _authorize_credential_scope(principal, cred.organization_id)
    all_agents = list((await db.execute(select(AgentDefinition))).scalars().all())
    agent_map = {a.agent_type: a for a in all_agents}

    next_mode = payload.sharing_mode or cred.sharing_mode
    if payload.assigned_agent_types is not None:
        if next_mode == "independent" and len(payload.assigned_agent_types) > 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Independent credentials cannot be assigned to multiple agents.",
            )
    elif payload.sharing_mode == "independent":
        currently_assigned = [a for a in all_agents if a.credential_id == cred.id]
        if len(currently_assigned) > 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Credential is currently shared by multiple agents; unassign extras before switching to independent.",
            )

    if payload.name is not None:
        cred.name = payload.name.strip()
    if payload.sharing_mode is not None:
        cred.sharing_mode = payload.sharing_mode
    if payload.is_active is not None:
        cred.is_active = payload.is_active
    if payload.custom_base_url is not None:
        try:
            cred.custom_base_url = validate_provider_base_url(
                payload.custom_base_url,
                provider_name=cred.provider_name,
                allow_local_ollama=(cred.provider_name == "ollama"),
            )
        except ProviderError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    replaced_key = False
    if payload.api_key is not None and payload.api_key.strip():
        cred.encrypted_api_key, cred.key_hint = encrypt_secret(payload.api_key)
        replaced_key = True

    if payload.assigned_agent_types is not None:
        target_set = set(payload.assigned_agent_types)
        for agent in all_agents:
            if agent.agent_type in target_set:
                agent.provider_name = cred.provider_name
                agent.credential_id = cred.id
            elif agent.credential_id == cred.id:
                agent.credential_id = None

    await db.flush()
    await db.refresh(cred)
    await _record_gateway_audit(
        db,
        principal=principal,
        action="ai_credential.key_replaced" if replaced_key else "ai_credential.updated",
        entity_type="ai_credential",
        entity_id=cred.id,
        explicit_org_id=cred.organization_id,
        metadata={
            "name": cred.name,
            "provider": cred.provider_name,
            "sharing_mode": cred.sharing_mode,
            "replaced_key": replaced_key,
            "assigned_agent_types": payload.assigned_agent_types,
        },
    )
    return _credential_out(cred, all_agents)


@ai_router.delete("/credentials/{credential_id}", response_model=dict[str, Any])
async def delete_ai_credential(
    credential_id: uuid.UUID,
    confirm_unassign: bool = Query(default=False),
    principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Delete an API credential; requires explicit `confirm_unassign=true` when agents reference it."""
    await set_rls_bypass(db, True)
    cred = (await db.execute(select(AICredential).where(AICredential.id == credential_id))).scalar_one_or_none()
    if cred is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found.")

    _authorize_credential_scope(principal, cred.organization_id)
    affected = [
        a
        for a in (await db.execute(select(AgentDefinition))).scalars().all()
        if a.credential_id == cred.id or a.fallback_credential_id == cred.id
    ]
    if affected and not confirm_unassign:
        names = ", ".join(a.name for a in affected)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Credential '{cred.name}' is currently used by: {names}. Confirm unassign before deleting.",
        )

    affected_types = [a.agent_type for a in affected]
    for agent in affected:
        if agent.credential_id == cred.id:
            agent.credential_id = None
        if agent.fallback_credential_id == cred.id:
            agent.fallback_credential_id = None

    cred_name = cred.name
    cred_org = cred.organization_id
    await db.delete(cred)
    await db.flush()
    await _record_gateway_audit(
        db,
        principal=principal,
        action="ai_credential.deleted",
        entity_type="ai_credential",
        entity_id=credential_id,
        explicit_org_id=cred_org,
        metadata={"name": cred_name, "unassigned_agents": affected_types},
    )
    return {"deleted": True, "unassigned_agents": affected_types}


@ai_router.get("/connection-tests", response_model=list[AIConnectionTestOut])
async def list_connection_tests(
    limit: int = Query(default=40, ge=1, le=200),
    agent_type: str | None = Query(default=None),
    provider_name: str | None = Query(default=None),
    _principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> list[AIConnectionTestOut]:
    """List persisted connection verification attempts (secret-free)."""
    await set_rls_bypass(db, True)
    stmt = select(AIConnectionTest).order_by(AIConnectionTest.tested_at.desc()).limit(limit)
    if agent_type:
        stmt = stmt.where(AIConnectionTest.agent_type == agent_type)
    if provider_name:
        stmt = stmt.where(AIConnectionTest.provider_name == provider_name.strip().lower())
    rows = (await db.execute(stmt)).scalars().all()
    return [AIConnectionTestOut.model_validate(r) for r in rows]


@ai_router.get("/usage", response_model=dict[str, Any])
async def get_ai_usage_metrics(
    limit: int = Query(default=50, ge=1, le=200),
    agent_type: str | None = Query(default=None),
    _principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return execution usage telemetry and recent agent runs including fallback indicators."""
    await set_rls_bypass(db, True)
    stmt = select(AIUsageMetric).order_by(AIUsageMetric.executed_at.desc()).limit(limit)
    if agent_type:
        stmt = stmt.where(AIUsageMetric.agent_type == agent_type)
    rows = (await db.execute(stmt)).scalars().all()

    by_agent_rows = (
        await db.execute(
            select(
                AIUsageMetric.agent_type,
                AIUsageMetric.provider_name,
                AIUsageMetric.model_name,
                func.count(AIUsageMetric.id),
                func.coalesce(func.sum(AIUsageMetric.total_tokens), 0),
                func.coalesce(func.avg(AIUsageMetric.duration_ms), 0),
                func.sum(func.cast(AIUsageMetric.fallback_used, AIUsageMetric.duration_ms.type)),
            ).group_by(AIUsageMetric.agent_type, AIUsageMetric.provider_name, AIUsageMetric.model_name)
        )
    ).all()

    return {
        "recent": [AIUsageMetricOut.model_validate(r).model_dump(mode="json") for r in rows],
        "summary": [
            {
                "agent_type": r[0],
                "provider_name": r[1],
                "model_name": r[2],
                "calls": int(r[3]),
                "total_tokens": int(r[4] or 0),
                "avg_duration_ms": int(r[5] or 0),
                "fallback_count": int(r[6] or 0),
            }
            for r in by_agent_rows
        ],
    }


@ai_router.get("/{provider_name}/models", response_model=dict[str, Any])
async def fetch_provider_models(
    provider_name: str,
    credential_id: uuid.UUID | None = Query(default=None),
    base_url: str | None = Query(default=None),
    _principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Fetch dynamic models from upstream provider API when credentials/endpoint allow, else return catalog."""
    await set_rls_bypass(db, True)
    await ensure_seeded_providers_and_agents(db)
    prov_name = provider_name.strip().lower()
    row = (
        await db.execute(select(AIProviderConfig).where(AIProviderConfig.provider_name == prov_name))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI provider not found.")

    api_key = decrypt_secret(row.encrypted_api_key)
    effective_base = base_url or row.base_url
    if credential_id is not None:
        cred = (await db.execute(select(AICredential).where(AICredential.id == credential_id))).scalar_one_or_none()
        if cred is None or cred.provider_name != prov_name:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Credential not valid for provider.")
        api_key = decrypt_secret(cred.encrypted_api_key)
        effective_base = base_url or cred.custom_base_url or row.base_url

    try:
        validated = validate_provider_base_url(
            effective_base,
            provider_name=prov_name,
            allow_local_ollama=(prov_name == "ollama"),
        )
        provider = build_provider_instance(
            provider_name=prov_name,
            model=row.default_model,
            base_url=validated,
            api_key=api_key,
            max_calls_per_minute=row.max_requests_per_minute,
            allow_env_fallback=(credential_id is None),
        )
        models = await provider.list_models()
        if models:
            row.available_models = models[:100]
            await db.flush()
            return {"provider_name": prov_name, "models": models, "source": "live_api", "detail": f"Retrieved {len(models)} models."}
    except ProviderError as exc:
        return {
            "provider_name": prov_name,
            "models": list(row.available_models or []),
            "source": "catalog_fallback",
            "detail": _redact_secrets(str(exc)),
        }

    return {
        "provider_name": prov_name,
        "models": list(row.available_models or []),
        "source": "catalog",
        "detail": "Showing saved catalog models (you can also enter any custom model ID).",
    }


@ai_router.patch("/{provider_name}", response_model=AIProviderOut)
async def update_ai_provider(
    provider_name: str,
    payload: AIProviderUpdateRequest,
    principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> AIProviderOut:
    """Update provider configuration, encrypted API key, rate limits, and default routing."""
    await set_rls_bypass(db, True)
    await ensure_seeded_providers_and_agents(db)
    prov_name = provider_name.strip().lower()
    row = (
        await db.execute(select(AIProviderConfig).where(AIProviderConfig.provider_name == prov_name))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI provider not found.")

    if payload.clear_api_key:
        row.encrypted_api_key = None
        row.key_hint = None
        row.last_health_status = "unconfigured"
    elif payload.api_key is not None and payload.api_key.strip():
        encrypted, hint = encrypt_secret(payload.api_key)
        row.encrypted_api_key = encrypted
        row.key_hint = hint
        row.last_health_status = "configured"

    if payload.default_model is not None:
        row.default_model = payload.default_model.strip() or None
    if payload.base_url is not None:
        try:
            row.base_url = validate_provider_base_url(
                payload.base_url,
                provider_name=prov_name,
                allow_local_ollama=(prov_name == "ollama"),
            )
        except ProviderError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if payload.max_requests_per_minute is not None:
        row.max_requests_per_minute = payload.max_requests_per_minute
    if payload.is_enabled is not None:
        row.is_enabled = payload.is_enabled
    if payload.is_default is True:
        all_rows = (await db.execute(select(AIProviderConfig))).scalars().all()
        for item in all_rows:
            item.is_default = item.provider_name == prov_name
        row.is_enabled = True

    await db.flush()
    await db.refresh(row)
    await _record_gateway_audit(
        db,
        principal=principal,
        action="ai_provider.updated",
        entity_type="ai_provider_config",
        entity_id=row.id,
        metadata={"provider": row.provider_name, "is_enabled": row.is_enabled, "is_default": row.is_default},
    )
    return _provider_out(row)


@ai_router.post("/{provider_name}/test", response_model=AIConnectionTestOut)
async def test_provider_connection(
    provider_name: str,
    payload: ProviderTestRequest | None = None,
    principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> AIConnectionTestOut:
    """Test minimal real inference connectivity against a provider / credential and record history."""
    body = payload or ProviderTestRequest()
    test_row = await run_connection_test_and_record(
        db,
        provider_name=provider_name.strip().lower(),
        model_name=body.model_name,
        credential_id=body.credential_id,
        raw_api_key=body.api_key,
        base_url=body.base_url,
        timeout_seconds=float(body.timeout_seconds),
        tested_by=principal.user.id,
        organization_id=principal.memberships[0].organization_id if principal.memberships else None,
        agent_type=None,
        persist_agent_status=False,
    )
    await db.refresh(test_row)
    return AIConnectionTestOut.model_validate(test_row)


@ai_router.post("/{provider_name}/health", response_model=dict[str, Any])
async def check_ai_provider_health(
    provider_name: str,
    _principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Run an active health & credential verification check against a configured AI provider."""
    await set_rls_bypass(db, True)
    await ensure_seeded_providers_and_agents(db)
    prov_name = provider_name.strip().lower()
    row = (
        await db.execute(select(AIProviderConfig).where(AIProviderConfig.provider_name == prov_name))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI provider not found.")
    api_key = decrypt_secret(row.encrypted_api_key)
    try:
        provider = build_provider_instance(
            provider_name=row.provider_name,
            model=row.default_model,
            base_url=row.base_url,
            api_key=api_key,
            max_calls_per_minute=row.max_requests_per_minute,
        )
        result = await provider.health_check()
    except ProviderError as exc:
        result = {"provider": row.provider_name, "model": row.default_model, "status": "invalid_configuration", "is_mock": False, "detail": _redact_secrets(str(exc))}
    row.last_health_status = str(result.get("status", "unknown"))
    row.last_checked_at = datetime.now(UTC)
    await db.flush()
    return result
