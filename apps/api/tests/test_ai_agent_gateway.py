"""Comprehensive backend tests for the 8-Agent AI Provider Gateway, Credential Vault, SSRF, Fallback, and Telemetry."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.ai_provider import AIRequest, ProviderModelNotFoundError, ProviderUnavailableError
from app.core.config import get_settings
from app.core.rbac import Role
from app.core.security import hash_password, token_revocation_store
from app.core.vault import decrypt_secret, encrypt_secret
from app.db.session import get_db, set_rls_bypass, set_rls_org_context
from app.main import create_app
from app.models import (
    AIConnectionTest,
    AICredential,
    AIProviderConfig,
    AIUsageMetric,
    AgentDefinition,
    AuditLog,
    Membership,
    Organization,
    User,
)
from app.services.ai_gateway import (
    ensure_seeded_providers_and_agents,
    resolve_agent_configuration,
    run_gateway_completion_with_telemetry,
)


@pytest.fixture
async def gateway_ctx():
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    # Snapshot pre-test AIProviderConfig and AgentDefinition states so test runs never clobber user config
    async with session_factory() as snap_db:
        await set_rls_bypass(snap_db, True)
        await ensure_seeded_providers_and_agents(snap_db)
        await snap_db.commit()
        orig_agents = {
            row.agent_type: {
                "is_enabled": row.is_enabled,
                "provider_name": row.provider_name,
                "model_name": row.model_name,
                "credential_id": row.credential_id,
                "custom_base_url": row.custom_base_url,
                "temperature": row.temperature,
                "max_tokens": row.max_tokens,
                "request_timeout_seconds": row.request_timeout_seconds,
                "retry_limit": row.retry_limit,
                "fallback_enabled": row.fallback_enabled,
                "fallback_provider_name": row.fallback_provider_name,
                "fallback_model_name": row.fallback_model_name,
                "fallback_credential_id": row.fallback_credential_id,
                "last_connection_status": row.last_connection_status,
                "last_connection_tested_at": row.last_connection_tested_at,
                "last_connection_latency_ms": row.last_connection_latency_ms,
                "last_connection_error": row.last_connection_error,
            }
            for row in (await snap_db.execute(select(AgentDefinition))).scalars().all()
        }
        orig_providers = {
            row.provider_name: {
                "is_enabled": row.is_enabled,
                "is_default": row.is_default,
                "default_model": row.default_model,
                "base_url": row.base_url,
                "encrypted_api_key": row.encrypted_api_key,
                "key_hint": row.key_hint,
                "last_health_status": row.last_health_status,
            }
            for row in (await snap_db.execute(select(AIProviderConfig))).scalars().all()
        }

    org_ids: list[uuid.UUID] = []
    user_ids: list[uuid.UUID] = []
    cred_ids: list[uuid.UUID] = []
    app = create_app()

    async def override_get_db():
        async with session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = override_get_db
    token_revocation_store.clear()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        yield {
            "client": client,
            "session_factory": session_factory,
            "org_ids": org_ids,
            "user_ids": user_ids,
            "cred_ids": cred_ids,
        }

    token_revocation_store.clear()
    app.dependency_overrides.clear()

    async with session_factory() as cleanup:
        await set_rls_bypass(cleanup, True)
        # Restore agents & providers cleanly first before deleting credentials
        for row in (await cleanup.execute(select(AgentDefinition))).scalars().all():
            snap = orig_agents.get(row.agent_type)
            if snap:
                for k, v in snap.items():
                    setattr(row, k, v)
        for row in (await cleanup.execute(select(AIProviderConfig))).scalars().all():
            snap = orig_providers.get(row.provider_name)
            if snap:
                for k, v in snap.items():
                    setattr(row, k, v)
        await cleanup.flush()

        if org_ids:
            await cleanup.execute(delete(AIUsageMetric).where(AIUsageMetric.organization_id.in_(org_ids)))
            await cleanup.execute(delete(AIConnectionTest).where(AIConnectionTest.organization_id.in_(org_ids)))
            await cleanup.execute(delete(AICredential).where(AICredential.organization_id.in_(org_ids)))
            await cleanup.execute(delete(AuditLog).where(AuditLog.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Membership).where(Membership.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Organization).where(Organization.id.in_(org_ids)))
        if cred_ids:
            await cleanup.execute(delete(AIConnectionTest).where(AIConnectionTest.credential_id.in_(cred_ids)))
            await cleanup.execute(delete(AIUsageMetric).where(AIUsageMetric.credential_id.in_(cred_ids)))
            await cleanup.execute(delete(AICredential).where(AICredential.id.in_(cred_ids)))
        if user_ids:
            await cleanup.execute(delete(AIUsageMetric).where(AIUsageMetric.agent_type.is_not(None), AIUsageMetric.organization_id.is_(None)))
            await cleanup.execute(delete(AIConnectionTest).where(AIConnectionTest.tested_by.in_(user_ids)))
            await cleanup.execute(delete(Membership).where(Membership.user_id.in_(user_ids)))
            await cleanup.execute(delete(User).where(User.id.in_(user_ids)))
        await cleanup.commit()

    await engine.dispose()


async def _make_user(
    ctx: dict,
    *,
    role: Role,
    org_name: str | None = None,
    org_id: uuid.UUID | None = None,
    platform_role: str | None = None,
) -> tuple[uuid.UUID, uuid.UUID, str]:
    uid = uuid.uuid4().hex[:8]
    email = f"gw.{role.value.lower()}.{uid}@example.com"
    pw = f"GatewayPass!{uid}"
    async with ctx["session_factory"]() as db:
        await set_rls_bypass(db, True)
        if org_id is None:
            org = Organization(name=org_name or f"Gateway Org {uid}", slug=f"gw-org-{uid}", status="active")
            db.add(org)
            await db.flush()
            org_id = org.id
            ctx["org_ids"].append(org_id)
        user = User(
            email=email,
            full_name=f"GW {role.value}",
            password_hash=hash_password(pw),
            platform_role=platform_role,
            is_active=True,
            is_verified=True,
        )
        db.add(user)
        await db.flush()
        ctx["user_ids"].append(user.id)
        db.add(Membership(organization_id=org_id, user_id=user.id, role=role.value))
        await db.commit()

    login = await ctx["client"].post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200
    return org_id, user.id, login.json()["access_token"]


async def test_independent_and_shared_credentials_rbac_ssrf_and_persistence(gateway_ctx: dict) -> None:
    client = gateway_ctx["client"]
    org_a, _, admin_tok = await _make_user(gateway_ctx, role=Role.ADMIN, org_name="Org Alpha")
    org_b, _, client_admin_tok = await _make_user(gateway_ctx, role=Role.CLIENT_ADMIN, org_name="Org Beta")
    _, _, dev_tok = await _make_user(gateway_ctx, role=Role.DEVELOPER, org_id=org_a)

    # RBAC: CLIENT_ADMIN and DEVELOPER cannot read/modify gateway credentials, overview, or patch agents
    for unauthorized_tok in (client_admin_tok, dev_tok):
        assert (await client.get("/api/v1/ai-providers/overview", headers={"Authorization": f"Bearer {unauthorized_tok}"})).status_code == 403
        assert (await client.get("/api/v1/ai-providers/credentials", headers={"Authorization": f"Bearer {unauthorized_tok}"})).status_code == 403
        assert (
            await client.patch(
                "/api/v1/agents/project_manager",
                headers={"Authorization": f"Bearer {unauthorized_tok}"},
                json={"model_name": "hacked-model"},
            )
        ).status_code == 403

    # SSRF Protection: reject HTTP remote URLs, loopback/private/metadata destinations, and embedded creds
    for bad_url in (
        "http://api.openai.com/v1",
        "https://127.0.0.1:8000/v1",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.4/v1",
        "https://metadata.google.internal/v1",
        "https://user:pass@api.groq.com/openai/v1",
    ):
        res_bad = await client.patch(
            "/api/v1/agents/backend_developer",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"provider_name": "openai_compatible", "custom_base_url": bad_url},
        )
        assert res_bad.status_code == 400, f"SSRF URL was unexpectedly accepted: {bad_url}"

    # Local Ollama endpoint allowed when explicitly set by admin
    res_ollama = await client.patch(
        "/api/v1/agents/database_engineer",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "provider_name": "ollama",
            "model_name": "qwen2.5-coder:7b",
            "custom_base_url": "http://localhost:11434",
            "temperature": 0.1,
            "max_tokens": 2048,
            "request_timeout_seconds": 90,
        },
    )
    assert res_ollama.status_code == 200
    assert res_ollama.json()["custom_base_url"] == "http://localhost:11434"

    # Shared credential: create Gemini key assigned to Project Manager & UI/UX Designer
    shared_secret = "AIzaSyTestSharedGeminiSecretKey1234567890"
    create_shared = await client.post(
        "/api/v1/ai-providers/credentials",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "organization_id": str(org_a),
            "name": "Gemini Team Shared Key",
            "provider_name": "gemini",
            "sharing_mode": "shared",
            "api_key": shared_secret,
            "assigned_agent_types": ["project_manager", "ui_ux_designer"],
        },
    )
    assert create_shared.status_code == 201
    shared_data = create_shared.json()
    shared_id = uuid.UUID(shared_data["id"])
    gateway_ctx["cred_ids"].append(shared_id)
    assert shared_secret not in create_shared.text
    assert shared_data["key_hint"] == "...7890"
    assert len(shared_data["assigned_agents"]) == 2

    # Independent credential: create Groq key assigned to Frontend Developer
    indep_secret = "gsk_independent_groq_secret_value_5544"
    create_indep = await client.post(
        "/api/v1/ai-providers/credentials",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "organization_id": str(org_a),
            "name": "Frontend Independent Groq",
            "provider_name": "groq",
            "sharing_mode": "independent",
            "api_key": indep_secret,
            "assigned_agent_types": ["frontend_developer"],
        },
    )
    assert create_indep.status_code == 201
    indep_id = uuid.UUID(create_indep.json()["id"])
    gateway_ctx["cred_ids"].append(indep_id)
    assert indep_secret not in create_indep.text

    # Independent credential cannot be assigned to a second agent
    conflict_assign = await client.patch(
        "/api/v1/agents/qa_engineer",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"provider_name": "groq", "credential_id": str(indep_id)},
    )
    assert conflict_assign.status_code == 409

    # Replace independent key & check Fernet encryption + audit log without raw secret
    replacement_secret = "gsk_rotated_groq_secret_value_9988"
    replaced = await client.patch(
        f"/api/v1/ai-providers/credentials/{indep_id}",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"api_key": replacement_secret},
    )
    assert replaced.status_code == 200
    assert replaced.json()["key_hint"] == "...9988"
    assert replacement_secret not in replaced.text

    async with gateway_ctx["session_factory"]() as db:
        await set_rls_bypass(db, True)
        cred_row = (await db.execute(select(AICredential).where(AICredential.id == indep_id))).scalar_one()
        assert cred_row.encrypted_api_key is not None
        assert replacement_secret not in cred_row.encrypted_api_key
        assert decrypt_secret(cred_row.encrypted_api_key) == replacement_secret

        # PostgreSQL RLS isolation: Org B cannot read Org A's org-scoped credential
        await set_rls_org_context(db, org_b)
        cross_read = (await db.execute(select(AICredential).where(AICredential.id == indep_id))).scalar_one_or_none()
        assert cross_read is None

        # Cross-org resolver check rejects Org A credential when executed for Org B
        await set_rls_bypass(db, True)
        with pytest.raises(ProviderUnavailableError):
            await resolve_agent_configuration(db, agent_type="frontend_developer", organization_id=org_b)

    # Deleting shared credential without confirm_unassign warns (409); confirm_unassign=true deletes & unassigns
    del_warn = await client.delete(
        f"/api/v1/ai-providers/credentials/{shared_id}",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert del_warn.status_code == 409
    assert "Project Manager" in del_warn.json()["detail"]

    del_ok = await client.delete(
        f"/api/v1/ai-providers/credentials/{shared_id}?confirm_unassign=true",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert del_ok.status_code == 200
    assert set(del_ok.json()["unassigned_agents"]) == {"project_manager", "ui_ux_designer"}

    # Overview counts reflect active configuration
    ov_res = await client.get("/api/v1/ai-providers/overview", headers={"Authorization": f"Bearer {admin_tok}"})
    assert ov_res.status_code == 200
    assert ov_res.json()["total_agents"] == 8


async def test_connection_testing_model_listing_fallback_and_eight_agent_execution(
    gateway_ctx: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = gateway_ctx["client"]
    org_id, _, super_tok = await _make_user(
        gateway_ctx, role=Role.SUPER_ADMIN, org_name="Org Execution", platform_role=Role.SUPER_ADMIN.value
    )

    # Intercept httpx calls deterministically to validate real adapter paths, auth failures, empty-200 rejection, timeouts & fallback
    original_get = httpx.AsyncClient.get
    original_post = httpx.AsyncClient.post
    behavior: dict[str, Any] = {"mode": "healthy"}

    async def fake_get(self, url, *args, **kwargs):
        url_str = str(url)
        if url_str.startswith("/") or url_str.startswith("http://testserver"):
            return await original_get(self, url, *args, **kwargs)
        req = httpx.Request("GET", url_str)
        if "api.groq.com/openai/v1/models" in url_str:
            return httpx.Response(
                200,
                request=req,
                json={"data": [{"id": "llama-3.3-70b-versatile"}, {"id": "qwen-qwq-32b"}]},
            )
        if "generativelanguage.googleapis.com" in url_str:
            return httpx.Response(
                200,
                request=req,
                json={"models": [{"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]}]},
            )
        return httpx.Response(404, request=req, json={"error": "not found"})

    async def fake_post(self, url, *args, **kwargs):
        url_str = str(url)
        if url_str.startswith("/") or url_str.startswith("http://testserver"):
            return await original_post(self, url, *args, **kwargs)
        req = httpx.Request("POST", url_str)
        mode = behavior["mode"]

        if "api.groq.com" in url_str:
            if mode == "invalid_key":
                return httpx.Response(401, request=req, json={"error": "invalid_api_key"})
            if mode == "empty_200":
                return httpx.Response(200, request=req, json={"choices": [{"message": {"content": "   "}}]})
            if mode == "timeout":
                raise httpx.ReadTimeout("Timed out", request=req)
            if mode == "primary_down":
                return httpx.Response(503, request=req, json={"error": "service unavailable"})
            body = kwargs.get("json") or {}
            return httpx.Response(
                200,
                request=req,
                json={
                    "choices": [{"message": {"content": f"OK via Groq {body.get('model')}"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                },
            )

        if "generativelanguage.googleapis.com" in url_str:
            return httpx.Response(
                200,
                request=req,
                json={
                    "candidates": [{"content": {"parts": [{"text": "OK via Gemini fallback"}]}}],
                    "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 6, "totalTokenCount": 15},
                },
            )

        if "api.anthropic.com" in url_str:
            return httpx.Response(
                200,
                request=req,
                json={
                    "content": [{"text": "OK via Anthropic"}],
                    "usage": {"input_tokens": 8, "output_tokens": 4},
                },
            )

        if "openrouter.ai" in url_str or "api.openai.com" in url_str or "llm.example.com" in url_str or "localhost:11434" in url_str:
            return httpx.Response(
                200,
                request=req,
                json={
                    "choices": [{"message": {"content": '{"summary": "Completed via OpenAI-compatible adapter"}'}}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
                },
            )

        return httpx.Response(500, request=req, json={"error": "unexpected url"})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    # Create Groq credential and test dynamic model listing + connection verification states
    groq_cred = await client.post(
        "/api/v1/ai-providers/credentials",
        headers={"Authorization": f"Bearer {super_tok}"},
        json={
            "organization_id": str(org_id),
            "name": "Groq Execution Key",
            "provider_name": "groq",
            "sharing_mode": "shared",
            "api_key": "gsk_live_test_token_1111",
        },
    )
    assert groq_cred.status_code == 201
    groq_cred_id = groq_cred.json()["id"]
    gateway_ctx["cred_ids"].append(uuid.UUID(groq_cred_id))

    gemini_cred = await client.post(
        "/api/v1/ai-providers/credentials",
        headers={"Authorization": f"Bearer {super_tok}"},
        json={
            "organization_id": str(org_id),
            "name": "Gemini Fallback Key",
            "provider_name": "gemini",
            "sharing_mode": "shared",
            "api_key": "AIzaSyFallbackTestKey2222",
        },
    )
    assert gemini_cred.status_code == 201
    gemini_cred_id = gemini_cred.json()["id"]
    gateway_ctx["cred_ids"].append(uuid.UUID(gemini_cred_id))

    # Dynamic model discovery
    models_res = await client.get(
        f"/api/v1/ai-providers/groq/models?credential_id={groq_cred_id}",
        headers={"Authorization": f"Bearer {super_tok}"},
    )
    assert models_res.status_code == 200
    assert models_res.json()["source"] == "live_api"
    assert "llama-3.3-70b-versatile" in models_res.json()["models"]

    # Configure Backend Developer with Groq primary + Gemini fallback
    cfg_be = await client.patch(
        "/api/v1/agents/backend_developer",
        headers={"Authorization": f"Bearer {super_tok}"},
        json={
            "provider_name": "groq",
            "model_name": "custom-groq-coder-70b",
            "credential_id": groq_cred_id,
            "fallback_enabled": True,
            "fallback_provider_name": "gemini",
            "fallback_model_name": "gemini-2.5-flash",
            "fallback_credential_id": gemini_cred_id,
        },
    )
    assert cfg_be.status_code == 200

    # Test Connection outcomes: connected, authentication_failed, model_unavailable (empty 200), timeout
    behavior["mode"] = "healthy"
    r_ok = await client.post("/api/v1/agents/backend_developer/test", headers={"Authorization": f"Bearer {super_tok}"})
    assert r_ok.status_code == 200
    assert r_ok.json()["status"] == "connected"

    behavior["mode"] = "invalid_key"
    r_auth = await client.post("/api/v1/agents/backend_developer/test", headers={"Authorization": f"Bearer {super_tok}"})
    assert r_auth.status_code == 200
    assert r_auth.json()["status"] == "authentication_failed"

    behavior["mode"] = "empty_200"
    r_empty = await client.post("/api/v1/agents/backend_developer/test", headers={"Authorization": f"Bearer {super_tok}"})
    assert r_empty.status_code == 200
    assert r_empty.json()["status"] == "model_unavailable"

    behavior["mode"] = "timeout"
    r_to = await client.post("/api/v1/agents/backend_developer/test", headers={"Authorization": f"Bearer {super_tok}"})
    assert r_to.status_code == 200
    assert r_to.json()["status"] == "timeout"

    # Real Fallback Execution test when primary fails
    behavior["mode"] = "primary_down"
    async with gateway_ctx["session_factory"]() as db:
        await set_rls_bypass(db, True)
        fb_exec = await run_gateway_completion_with_telemetry(
            db,
            request=AIRequest(prompt="Execute task check", metadata={"agent_type": "backend_developer"}),
            agent_type="backend_developer",
            organization_id=org_id,
        )
        await db.commit()
        assert fb_exec.fallback_used is True
        assert fb_exec.primary_provider == "groq"
        assert fb_exec.response.provider == "gemini"
        assert fb_exec.response.model == "gemini-2.5-flash"

    # Disable fallback & verify primary failure NEVER falls back silently to MockProvider
    await client.patch(
        "/api/v1/agents/backend_developer",
        headers={"Authorization": f"Bearer {super_tok}"},
        json={"clear_fallback": True},
    )
    async with gateway_ctx["session_factory"]() as db:
        await set_rls_bypass(db, True)
        with pytest.raises(ProviderUnavailableError):
            await run_gateway_completion_with_telemetry(
                db,
                request=AIRequest(prompt="Execute without fallback", metadata={"agent_type": "backend_developer"}),
                agent_type="backend_developer",
                organization_id=org_id,
            )

    # Configure all 8 agents with distinct providers & models (including OpenRouter, Anthropic, OpenAI, Ollama, OpenAI-compatible, Gemini, Groq, Mock)
    behavior["mode"] = "healthy"
    # Create provider-matching credentials inline per specialized agent to confirm independent routing across all 8
    assignments = [
        ("project_manager", "gemini", "gemini-2.5-pro", gemini_cred_id, None, None),
        ("ui_ux_designer", "anthropic", "claude-3-7-sonnet-latest", None, "sk-ant-test-key-3333", None),
        ("frontend_developer", "groq", "llama-3.3-70b-versatile", groq_cred_id, None, None),
        ("backend_developer", "openai", "gpt-4.1", None, "sk-openai-test-key-4444", None),
        ("database_engineer", "ollama", "qwen2.5-coder:7b", None, None, "http://localhost:11434"),
        ("qa_engineer", "openrouter", "meta-llama/llama-3.3-70b-instruct:free", None, "sk-or-test-key-5555", None),
        ("security_engineer", "openai_compatible", "custom-sec-llama", None, "sk-comp-test-key-6666", "https://llm.example.com/v1"),
        ("devops_engineer", "mock", "mock-deterministic-v1", None, None, None),
    ]
    for agent_type, prov, model_id, cid, inline_key, base_url in assignments:
        body: dict[str, Any] = {"provider_name": prov, "model_name": model_id}
        if cid:
            body["credential_id"] = cid
        elif inline_key:
            body["inline_api_key"] = inline_key
            body["inline_sharing_mode"] = "independent"
        else:
            body["clear_credential"] = True
        if base_url:
            body["custom_base_url"] = base_url
        res = await client.patch(
            f"/api/v1/agents/{agent_type}",
            headers={"Authorization": f"Bearer {super_tok}"},
            json=body,
        )
        assert res.status_code == 200, f"Failed configuring {agent_type}: {res.text}"
        if res.json().get("credential_id"):
            gateway_ctx["cred_ids"].append(uuid.UUID(res.json()["credential_id"]))

    # Execute all 8 agents cleanly and verify each uses its assigned provider & model immediately without restart
    async with gateway_ctx["session_factory"]() as db:
        await set_rls_bypass(db, True)
        for agent_type, expected_prov, expected_model, _, _, _ in assignments:
            gw_res = await run_gateway_completion_with_telemetry(
                db,
                request=AIRequest(prompt=f"Task prompt for {agent_type}", metadata={"agent_type": agent_type}),
                agent_type=agent_type,
                organization_id=org_id,
            )
            assert gw_res.response.provider == expected_prov
            assert gw_res.response.model == expected_model
        await db.commit()

    # Usage & history endpoints reflect all recorded telemetry cleanly without leaking secrets
    usage_res = await client.get("/api/v1/ai-providers/usage", headers={"Authorization": f"Bearer {super_tok}"})
    assert usage_res.status_code == 200
    assert len(usage_res.json()["recent"]) >= 9
    assert "sk-ant-test-key" not in usage_res.text
    assert "gsk_live_test_token" not in usage_res.text

    hist_res = await client.get("/api/v1/ai-providers/connection-tests", headers={"Authorization": f"Bearer {super_tok}"})
    assert hist_res.status_code == 200
    statuses = {h["status"] for h in hist_res.json()}
    assert {"connected", "authentication_failed", "model_unavailable", "timeout"}.issubset(statuses)


async def test_phase8_to_12_failures_malformed_dynamic_platform_role_and_production_guards(
    gateway_ctx: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = gateway_ctx["client"]
    # Dual role: platform_role SUPER_ADMIN + CLIENT_ADMIN membership (tenant membership preserved!)
    org_id, _, platform_owner_tok = await _make_user(
        gateway_ctx,
        role=Role.CLIENT_ADMIN,
        org_name="Platform Owner Org",
        platform_role=Role.SUPER_ADMIN.value,
    )
    _, _, ordinary_cadmin_tok = await _make_user(
        gateway_ctx, role=Role.CLIENT_ADMIN, org_name="Ordinary Client Org", platform_role=None
    )

    # /auth/me exposes platform_role explicitly for UI gating while ordinary CLIENT_ADMIN gets 403
    me_res = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {platform_owner_tok}"})
    assert me_res.status_code == 200
    assert me_res.json()["user"]["platform_role"] == Role.SUPER_ADMIN.value
    assert (
        await client.get("/api/v1/ai-providers/overview", headers={"Authorization": f"Bearer {platform_owner_tok}"})
    ).status_code == 200
    assert (
        await client.get("/api/v1/ai-providers/overview", headers={"Authorization": f"Bearer {ordinary_cadmin_tok}"})
    ).status_code == 403

    original_get = httpx.AsyncClient.get
    original_post = httpx.AsyncClient.post
    state = {"groq_mode": "ok", "gemini_mode": "ok"}

    async def fake_get(self, url, *args, **kwargs):
        url_str = str(url)
        if url_str.startswith("/") or url_str.startswith("http://testserver"):
            return await original_get(self, url, *args, **kwargs)
        return httpx.Response(200, request=httpx.Request("GET", url_str), json={"data": []})

    async def fake_post(self, url, *args, **kwargs):
        url_str = str(url)
        if url_str.startswith("/") or url_str.startswith("http://testserver"):
            return await original_post(self, url, *args, **kwargs)
        req = httpx.Request("POST", url_str)
        if "api.groq.com" in url_str:
            gm = state["groq_mode"]
            if gm == "malformed_list":
                return httpx.Response(200, request=req, json=["not", "an", "object"])
            if gm == "rate_limit":
                return httpx.Response(429, request=req, json={"error": "rate_limit"})
            if gm == "unavailable":
                return httpx.Response(503, request=req, json={"error": "down"})
            body = kwargs.get("json") or {}
            return httpx.Response(
                200,
                request=req,
                json={"choices": [{"message": {"content": f"Answer for {body.get('model')}"}}], "usage": {"total_tokens": 11}},
            )
        if "generativelanguage.googleapis.com" in url_str:
            if state["gemini_mode"] == "unavailable":
                return httpx.Response(503, request=req, json={"error": "fallback down"})
            return httpx.Response(
                200,
                request=req,
                json={"candidates": [{"content": {"parts": [{"text": "Gemini fallback response"}]}}]},
            )
        return httpx.Response(500, request=req, json={"error": "unexpected"})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    cr = await client.post(
        "/api/v1/ai-providers/credentials",
        headers={"Authorization": f"Bearer {platform_owner_tok}"},
        json={
            "organization_id": str(org_id),
            "name": "Phase8 Groq Key",
            "provider_name": "groq",
            "sharing_mode": "shared",
            "api_key": "gsk_phase8_test_key_4422",
        },
    )
    assert cr.status_code == 201
    groq_cid = cr.json()["id"]
    gateway_ctx["cred_ids"].append(uuid.UUID(groq_cid))

    fb_cr = await client.post(
        "/api/v1/ai-providers/credentials",
        headers={"Authorization": f"Bearer {platform_owner_tok}"},
        json={
            "organization_id": str(org_id),
            "name": "Phase8 Gemini Key",
            "provider_name": "gemini",
            "sharing_mode": "shared",
            "api_key": "AIzaSyPhase8GeminiKey8899",
        },
    )
    assert fb_cr.status_code == 201
    gem_cid = fb_cr.json()["id"]
    gateway_ctx["cred_ids"].append(uuid.UUID(gem_cid))

    # Configure project_manager with Groq + Gemini fallback
    upd = await client.patch(
        "/api/v1/agents/project_manager",
        headers={"Authorization": f"Bearer {platform_owner_tok}"},
        json={
            "provider_name": "groq",
            "model_name": "llama-3.3-70b-versatile",
            "credential_id": groq_cid,
            "temperature": 0.3,
            "max_tokens": 1200,
            "request_timeout_seconds": 45,
            "fallback_enabled": True,
            "fallback_provider_name": "gemini",
            "fallback_model_name": "gemini-2.5-flash",
            "fallback_credential_id": gem_cid,
        },
    )
    assert upd.status_code == 200

    # Phase 9 Dynamic config + test-inference endpoint + last_inference telemetry on GET /agents
    state["groq_mode"] = "ok"
    inf1 = await client.post(
        "/api/v1/agents/project_manager/test-inference",
        headers={"Authorization": f"Bearer {platform_owner_tok}"},
        json={"prompt": "Create a short implementation plan for a simple contact form."},
    )
    assert inf1.status_code == 200
    assert inf1.json()["success"] is True
    assert inf1.json()["model_name"] == "llama-3.3-70b-versatile"
    assert inf1.json()["is_mock"] is False

    # Change model dynamically & verify next call uses new model immediately without restart
    upd2 = await client.patch(
        "/api/v1/agents/project_manager",
        headers={"Authorization": f"Bearer {platform_owner_tok}"},
        json={"model_name": "qwen/qwen3-32b"},
    )
    assert upd2.status_code == 200
    inf2 = await client.post(
        "/api/v1/agents/project_manager/test-inference",
        headers={"Authorization": f"Bearer {platform_owner_tok}"},
    )
    assert inf2.status_code == 200 and inf2.json()["model_name"] == "qwen/qwen3-32b"

    ag_after = await client.get("/api/v1/agents", headers={"Authorization": f"Bearer {platform_owner_tok}"})
    pm_after = next(a for a in ag_after.json() if a["agent_type"] == "project_manager")
    assert pm_after["last_inference_model"] == "qwen/qwen3-32b"
    assert pm_after["last_inference_at"] is not None

    # Healthy primary still succeeds even if fallback provider is disabled (lazy fallback check!)
    await client.patch(
        "/api/v1/ai-providers/gemini",
        headers={"Authorization": f"Bearer {platform_owner_tok}"},
        json={"is_enabled": False},
    )
    inf_healthy = await client.post(
        "/api/v1/agents/project_manager/test-inference",
        headers={"Authorization": f"Bearer {platform_owner_tok}"},
    )
    assert inf_healthy.status_code == 200 and inf_healthy.json()["success"] is True

    # Disabled fallback rejects failover cleanly when primary fails
    state["groq_mode"] = "unavailable"
    inf_fb_disabled = await client.post(
        "/api/v1/agents/project_manager/test-inference",
        headers={"Authorization": f"Bearer {platform_owner_tok}"},
    )
    assert inf_fb_disabled.status_code == 200
    assert inf_fb_disabled.json()["success"] is False

    # Re-enable Gemini & test explicit fallback FAILURE (both primary and fallback fail 503)
    await client.patch(
        "/api/v1/ai-providers/gemini",
        headers={"Authorization": f"Bearer {platform_owner_tok}"},
        json={"is_enabled": True},
    )
    state["gemini_mode"] = "unavailable"
    inf_both_fail = await client.post(
        "/api/v1/agents/project_manager/test-inference",
        headers={"Authorization": f"Bearer {platform_owner_tok}"},
    )
    assert inf_both_fail.status_code == 200
    assert inf_both_fail.json()["success"] is False
    assert "failed" in inf_both_fail.json()["error_message"].lower()

    # Disable fallback to isolate Phase 8 malformed payload & 429 rate-limit tests
    await client.patch(
        "/api/v1/agents/project_manager",
        headers={"Authorization": f"Bearer {platform_owner_tok}"},
        json={"clear_fallback": True},
    )
    state["groq_mode"] = "malformed_list"
    tc_mal = await client.post(
        "/api/v1/agents/project_manager/test",
        headers={"Authorization": f"Bearer {platform_owner_tok}"},
    )
    assert tc_mal.status_code == 200
    assert tc_mal.json()["status"] == "model_unavailable"

    state["groq_mode"] = "rate_limit"
    tc_429 = await client.post(
        "/api/v1/agents/project_manager/test",
        headers={"Authorization": f"Bearer {platform_owner_tok}"},
    )
    assert tc_429.status_code == 200
    assert tc_429.json()["status"] == "rate_limited"

    # Phase 12 Production readiness guards: MockProvider blocked & Vault fail-closed without key
    from types import SimpleNamespace

    prod_settings = SimpleNamespace(
        app_env="production",
        master_encryption_key=None,
        zyvera_vault_key=None,
        jwt_secret_key="dev_only_fallback_secret_value_not_for_prod",
    )
    monkeypatch.setattr("app.core.vault.get_settings", lambda: prod_settings)
    with pytest.raises(RuntimeError):
        encrypt_secret("sk-prod-test-fail-closed")

    monkeypatch.setattr("app.services.ai_gateway.get_settings", lambda: prod_settings)
    async with gateway_ctx["session_factory"]() as db:
        await set_rls_bypass(db, True)
        with pytest.raises(ProviderUnavailableError):
            await resolve_agent_configuration(db, agent_type="devops_engineer", organization_id=org_id)
