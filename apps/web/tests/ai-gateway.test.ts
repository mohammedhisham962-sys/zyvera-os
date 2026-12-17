import assert from 'node:assert/strict';
import { afterEach, describe, it } from 'node:test';
import { ApiClient, ApiError } from '../src/lib/api/client';
import {
  AI_PROVIDER_OPTIONS,
  NVIDIA_ROLE_MODELS,
  credentialsForProvider,
  formatAgentCredentialBadge,
  formatConnectionStatus,
  getProviderLabel,
  validateAgentDraft,
} from '../src/lib/ai-gateway/helpers';
import type { AICredentialDto, AgentDto } from '../src/lib/api/types';

const originalFetch = globalThis.fetch;
const originalApiUrl = process.env.NEXT_PUBLIC_API_URL;

afterEach(() => {
  globalThis.fetch = originalFetch;
  if (originalApiUrl === undefined) {
    delete process.env.NEXT_PUBLIC_API_URL;
  } else {
    process.env.NEXT_PUBLIC_API_URL = originalApiUrl;
  }
});

describe('AI Gateway Helpers', () => {
  it('supports all eight required providers', () => {
    const ids = new Set(AI_PROVIDER_OPTIONS.map((p) => p.value));
    for (const req of [
      'gemini',
      'groq',
      'openai',
      'openrouter',
      'anthropic',
      'ollama',
      'openai_compatible',
      'mock',
    ]) {
      assert.equal(ids.has(req), true, `Missing provider ${req}`);
    }
    assert.equal(getProviderLabel('gemini'), 'Google Gemini');
    assert.equal(getProviderLabel('openai_compatible'), 'Generic OpenAI-Compatible');
  });

  it('maps connection status outcomes consistently', () => {
    assert.deepEqual(formatConnectionStatus('connected'), { label: 'Connected', variant: 'success' });
    assert.deepEqual(formatConnectionStatus('authentication_failed'), {
      label: 'Authentication failed',
      variant: 'danger',
    });
    assert.deepEqual(formatConnectionStatus('model_unavailable'), {
      label: 'Model unavailable',
      variant: 'warning',
    });
    assert.deepEqual(formatConnectionStatus('rate_limited'), {
      label: 'Rate limited',
      variant: 'warning',
    });
    assert.deepEqual(formatConnectionStatus('timeout'), { label: 'Timeout', variant: 'danger' });
    assert.deepEqual(formatConnectionStatus('provider_unavailable'), {
      label: 'Provider unavailable',
      variant: 'danger',
    });
    assert.deepEqual(formatConnectionStatus('invalid_configuration'), {
      label: 'Invalid configuration',
      variant: 'danger',
    });
  });

  it('filters active credentials by provider and formats masked badges safely', () => {
    const creds: AICredentialDto[] = [
      {
        id: 'c1',
        organization_id: null,
        name: 'Gemini Team',
        provider_name: 'gemini',
        sharing_mode: 'shared',
        has_api_key: true,
        key_hint: '...7890',
        custom_base_url: null,
        is_active: true,
        assigned_agents: [],
        created_at: '',
        updated_at: '',
      },
      {
        id: 'c2',
        organization_id: null,
        name: 'Disabled Groq',
        provider_name: 'groq',
        sharing_mode: 'independent',
        has_api_key: true,
        key_hint: '...1111',
        custom_base_url: null,
        is_active: false,
        assigned_agents: [],
        created_at: '',
        updated_at: '',
      },
    ];
    assert.equal(credentialsForProvider(creds, 'gemini').length, 1);
    assert.equal(credentialsForProvider(creds, 'groq').length, 0);

    const agent: AgentDto = {
      id: 'a1',
      agent_type: 'project_manager',
      identifier: 'pm_001',
      name: 'Project Manager',
      version: '1.0.0',
      role_title: 'PM',
      description: 'Desc',
      system_prompt: 'Prompt',
      responsibilities: [],
      is_enabled: true,
      provider_name: 'gemini',
      model_name: 'gemini-2.5-flash',
      credential_id: 'c1',
      credential_name: 'Gemini Team',
      credential_hint: '...7890',
      credential_sharing_mode: 'shared',
      custom_base_url: null,
      temperature: 0.2,
      max_tokens: 2048,
      request_timeout_seconds: 60,
      max_execution_seconds: 90,
      retry_limit: 3,
      fallback_enabled: false,
      fallback_provider_name: null,
      fallback_model_name: null,
      fallback_credential_id: null,
      last_connection_status: 'connected',
      last_connection_tested_at: null,
      last_connection_latency_ms: 120,
      last_connection_error: null,
      allowed_tools: [],
      restricted_tools: [],
      permission_boundaries: [],
      execution_state: 'idle',
      updated_at: '',
    };
    assert.equal(formatAgentCredentialBadge(agent), 'Shared: Gemini Team (...7890)');
  });

  it('validates provider-specific draft constraints and prohibits real-to-mock fallback', () => {
    assert.ok(
      validateAgentDraft({
        provider_name: 'anthropic',
        model_name: 'claude-3-5-haiku-latest',
        custom_base_url: '',
        temperature: 1.5,
        max_tokens: 1024,
        request_timeout_seconds: 60,
        fallback_enabled: false,
        fallback_provider_name: '',
      })
    );
    assert.ok(
      validateAgentDraft({
        provider_name: 'openai_compatible',
        model_name: 'custom-model',
        custom_base_url: '',
        temperature: 0.2,
        max_tokens: 1024,
        request_timeout_seconds: 60,
        fallback_enabled: false,
        fallback_provider_name: '',
      })
    );
    assert.ok(
      validateAgentDraft({
        provider_name: 'groq',
        model_name: 'llama-3.3-70b-versatile',
        custom_base_url: '',
        temperature: 0.2,
        max_tokens: 1024,
        request_timeout_seconds: 60,
        fallback_enabled: true,
        fallback_provider_name: 'mock',
      })
    );
    assert.equal(
      validateAgentDraft({
        provider_name: 'groq',
        model_name: 'llama-3.3-70b-versatile',
        custom_base_url: '',
        temperature: 0.2,
        max_tokens: 2048,
        request_timeout_seconds: 60,
        fallback_enabled: true,
        fallback_provider_name: 'gemini',
      }),
      null
    );
  });

  it('handles credential assignment and permission error normalization through ApiClient', async () => {
    process.env.NEXT_PUBLIC_API_URL = 'http://127.0.0.1:8000';
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      if (String(input).includes('/credentials')) {
        return new Response(JSON.stringify({ detail: 'Insufficient role permissions for this operation.' }), {
          status: 403,
          headers: { 'content-type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({ status: 'connected', latency_ms: 85 }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    }) as typeof fetch;

    const client = new ApiClient();
    const res = await client.post<{ status: string; latency_ms: number }>(
      '/api/v1/agents/backend_developer/test',
      { persist_status: true },
      { token: 'admin_tok' }
    );
    assert.equal(res.status, 'connected');

    const infRes = await client.post<{ status: string; latency_ms: number }>(
      '/api/v1/agents/project_manager/test-inference',
      { prompt: 'Verify contact form plan' },
      { token: 'admin_tok' }
    );
    assert.equal(infRes.status, 'connected');

    await assert.rejects(
      () =>
        client.post(
          '/api/v1/ai-providers/credentials',
          { name: 'X', provider_name: 'groq', api_key: 'gsk_123' },
          { token: 'client_tok' }
        ),
      (err: unknown) => err instanceof ApiError && err.status === 403
    );
  });

  it('includes NVIDIA NIM (Free API) provider and role-specific model presets for all 8 agents', () => {
    const nvidiaOpt = AI_PROVIDER_OPTIONS.find((p) => p.value === 'nvidia');
    assert.ok(nvidiaOpt, 'Missing nvidia provider option');
    assert.equal(nvidiaOpt.defaultBaseUrl, 'https://integrate.api.nvidia.com/v1');
    assert.equal(Object.keys(NVIDIA_ROLE_MODELS).length, 8);
  });
});
