'use client';

import * as React from 'react';
import {
  Activity,
  AlertTriangle,
  Bot,
  Briefcase,
  CheckCircle2,
  CloudCog,
  Code2,
  Cpu,
  Database,
  FlaskConical,
  KeyRound,
  Layers,
  Lock,
  Palette,
  Pencil,
  Plus,
  RefreshCw,
  Server,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  Zap,
} from 'lucide-react';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  EmptyState,
  Input,
  LoadingState,
  Modal,
} from '@/components/ui';
import {
  AI_PROVIDER_OPTIONS,
  NVIDIA_ROLE_MODELS,
  credentialsForProvider,
  formatAgentCredentialBadge,
  formatConnectionStatus,
  getProviderLabel,
  validateAgentDraft,
} from '@/lib/ai-gateway/helpers';
import type {
  AIConnectionTestDto,
  AICredentialDto,
  AIGatewayOverviewDto,
  AIProviderDto,
  AIProviderModelsDto,
  AIUsageResponseDto,
  AgentDto,
  AgentInferenceTestDto,
} from '@/lib/api/types';

function AgentIcon({ agentType }: { agentType: string }) {
  switch (agentType) {
    case 'project_manager':
      return <Briefcase className="h-4 w-4" />;
    case 'ui_ux_designer':
      return <Palette className="h-4 w-4" />;
    case 'frontend_developer':
      return <Layers className="h-4 w-4" />;
    case 'backend_developer':
      return <Server className="h-4 w-4" />;
    case 'database_engineer':
      return <Database className="h-4 w-4" />;
    case 'qa_engineer':
      return <FlaskConical className="h-4 w-4" />;
    case 'security_engineer':
      return <ShieldCheck className="h-4 w-4" />;
    case 'devops_engineer':
      return <CloudCog className="h-4 w-4" />;
    default:
      return <Bot className="h-4 w-4" />;
  }
}

type ActiveTab = 'agents' | 'credentials' | 'history' | 'usage';

export function AIProviderGatewayManager() {
  const [tab, setTab] = React.useState<ActiveTab>('agents');
  const [loading, setLoading] = React.useState(true);
  const [banner, setBanner] = React.useState<{ type: 'success' | 'error'; text: string } | null>(null);

  const [overview, setOverview] = React.useState<AIGatewayOverviewDto | null>(null);
  const [agents, setAgents] = React.useState<AgentDto[]>([]);
  const [providers, setProviders] = React.useState<AIProviderDto[]>([]);
  const [credentials, setCredentials] = React.useState<AICredentialDto[]>([]);
  const [history, setHistory] = React.useState<AIConnectionTestDto[]>([]);
  const [usage, setUsage] = React.useState<AIUsageResponseDto | null>(null);
  const [testingAgent, setTestingAgent] = React.useState<string | null>(null);

  // Agent configuration modal state
  const [editingAgent, setEditingAgent] = React.useState<AgentDto | null>(null);
  const [agEnabled, setAgEnabled] = React.useState(true);
  const [agProvider, setAgProvider] = React.useState('mock');
  const [agModel, setAgModel] = React.useState('');
  const [agCredMode, setAgCredMode] = React.useState<'existing' | 'new_independent' | 'new_shared' | 'none'>('none');
  const [agCredId, setAgCredId] = React.useState('');
  const [agInlineKey, setAgInlineKey] = React.useState('');
  const [agInlineCredName, setAgInlineCredName] = React.useState('');
  const [agBaseUrl, setAgBaseUrl] = React.useState('');
  const [agTemp, setAgTemp] = React.useState('0');
  const [agMaxTokens, setAgMaxTokens] = React.useState('2048');
  const [agTimeout, setAgTimeout] = React.useState('60');
  const [agRetryLimit, setAgRetryLimit] = React.useState('3');
  const [agFallbackEnabled, setAgFallbackEnabled] = React.useState(false);
  const [agFallbackProvider, setAgFallbackProvider] = React.useState('');
  const [agFallbackModel, setAgFallbackModel] = React.useState('');
  const [agFallbackCredId, setAgFallbackCredId] = React.useState('');
  const [agSystemPrompt, setAgSystemPrompt] = React.useState('');
  const [fetchedModels, setFetchedModels] = React.useState<string[]>([]);
  const [modelsDetail, setModelsDetail] = React.useState<string | null>(null);
  const [fetchingModels, setFetchingModels] = React.useState(false);
  const [draftTestResult, setDraftTestResult] = React.useState<AIConnectionTestDto | null>(null);
  const [testingDraft, setTestingDraft] = React.useState(false);
  const [inferenceResult, setInferenceResult] = React.useState<AgentInferenceTestDto | null>(null);
  const [testingInference, setTestingInference] = React.useState(false);
  const [savingAgent, setSavingAgent] = React.useState(false);
  const [agentFormError, setAgentFormError] = React.useState<string | null>(null);

  // Credential vault create/edit modal state
  const [credModalOpen, setCredModalOpen] = React.useState(false);
  const [editingCred, setEditingCred] = React.useState<AICredentialDto | null>(null);
  const [credName, setCredName] = React.useState('');
  const [credProvider, setCredProvider] = React.useState('gemini');
  const [credMode, setCredMode] = React.useState<'shared' | 'independent'>('shared');
  const [credApiKey, setCredApiKey] = React.useState('');
  const [credBaseUrl, setCredBaseUrl] = React.useState('');
  const [credActive, setCredActive] = React.useState(true);
  const [credAssignedAgents, setCredAssignedAgents] = React.useState<string[]>([]);
  const [savingCred, setSavingCred] = React.useState(false);
  const [credFormError, setCredFormError] = React.useState<string | null>(null);

  // Credential delete confirmation modal
  const [deletingCred, setDeletingCred] = React.useState<AICredentialDto | null>(null);
  const [deletingBusy, setDeletingBusy] = React.useState(false);
  const [applyingNvidiaPreset, setApplyingNvidiaPreset] = React.useState(false);

  const [reloadTick, setReloadTick] = React.useState(0);

  const loadGatewayData = React.useCallback(() => {
    setReloadTick((n) => n + 1);
  }, []);

  React.useEffect(() => {
    let cancelled = false;
    async function fetchAll() {
      try {
        const [ovRes, agRes, prRes, crRes, hiRes, usRes] = await Promise.all([
          fetch('/api/ai-providers/overview', { cache: 'no-store' }),
          fetch('/api/agents', { cache: 'no-store' }),
          fetch('/api/ai-providers', { cache: 'no-store' }),
          fetch('/api/ai-providers/credentials', { cache: 'no-store' }),
          fetch('/api/ai-providers/connection-tests?limit=30', { cache: 'no-store' }),
          fetch('/api/ai-providers/usage?limit=30', { cache: 'no-store' }),
        ]);
        if (cancelled) return;

        if (ovRes.ok) setOverview((await ovRes.json()) as AIGatewayOverviewDto);
        if (agRes.ok) {
          const list = (await agRes.json()) as AgentDto[];
          if (Array.isArray(list)) setAgents(list);
        }
        if (prRes.ok) {
          const list = (await prRes.json()) as AIProviderDto[];
          if (Array.isArray(list)) setProviders(list);
        }
        if (crRes.ok) {
          const list = (await crRes.json()) as AICredentialDto[];
          if (Array.isArray(list)) setCredentials(list);
        }
        if (hiRes.ok) {
          const list = (await hiRes.json()) as AIConnectionTestDto[];
          if (Array.isArray(list)) setHistory(list);
        }
        if (usRes.ok) setUsage((await usRes.json()) as AIUsageResponseDto);
      } catch {
        if (!cancelled) {
          setBanner({ type: 'error', text: 'Failed to load AI Provider Gateway configuration.' });
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void fetchAll();
    return () => {
      cancelled = true;
    };
  }, [reloadTick]);

  const openAgentEditor = (agent: AgentDto) => {
    setEditingAgent(agent);
    setAgEnabled(agent.is_enabled);
    setAgProvider(agent.provider_name);
    setAgModel(agent.model_name ?? '');
    setAgBaseUrl(agent.custom_base_url ?? '');
    setAgTemp(String(agent.temperature ?? 0));
    setAgMaxTokens(String(agent.max_tokens ?? 2048));
    setAgTimeout(String(agent.request_timeout_seconds ?? 60));
    setAgRetryLimit(String(agent.retry_limit ?? 3));
    setAgFallbackEnabled(Boolean(agent.fallback_enabled));
    setAgFallbackProvider(agent.fallback_provider_name ?? '');
    setAgFallbackModel(agent.fallback_model_name ?? '');
    setAgFallbackCredId(agent.fallback_credential_id ?? '');
    setAgSystemPrompt(agent.system_prompt ?? '');
    setAgInlineKey('');
    setAgInlineCredName('');
    if (agent.credential_id) {
      setAgCredMode('existing');
      setAgCredId(agent.credential_id);
    } else {
      setAgCredMode('none');
      setAgCredId('');
    }
    const provCatalog = providers.find((p) => p.provider_name === agent.provider_name);
    setFetchedModels(provCatalog?.available_models ?? []);
    setModelsDetail(null);
    setDraftTestResult(null);
    setInferenceResult(null);
    setAgentFormError(null);
  };

  const handleAgentProviderChange = (nextProvider: string) => {
    setAgProvider(nextProvider);
    const provCatalog = providers.find((p) => p.provider_name === nextProvider);
    setFetchedModels(provCatalog?.available_models ?? []);
    const nvidiaRoleDefault =
      nextProvider === 'nvidia' && editingAgent
        ? NVIDIA_ROLE_MODELS[editingAgent.agent_type]
        : undefined;
    setAgModel(nvidiaRoleDefault ?? provCatalog?.default_model ?? '');
    setAgBaseUrl('');
    const matchingCreds = credentialsForProvider(credentials, nextProvider);
    if (matchingCreds.length > 0) {
      setAgCredMode('existing');
      setAgCredId(matchingCreds[0].id);
    } else {
      setAgCredMode(nextProvider === 'mock' || nextProvider === 'ollama' ? 'none' : 'new_independent');
      setAgCredId('');
    }
    setDraftTestResult(null);
  };

  const handleFetchModels = async () => {
    setFetchingModels(true);
    setModelsDetail(null);
    try {
      const qs = new URLSearchParams();
      if (agCredMode === 'existing' && agCredId) qs.set('credential_id', agCredId);
      if (agBaseUrl.trim()) qs.set('base_url', agBaseUrl.trim());
      const res = await fetch(
        `/api/ai-providers/${encodeURIComponent(agProvider)}/models${qs.toString() ? `?${qs.toString()}` : ''}`,
        { cache: 'no-store' }
      );
      const data = (await res.json()) as AIProviderModelsDto & { detail?: string };
      if (!res.ok) {
        setModelsDetail(data.detail ?? 'Failed to retrieve model list.');
        return;
      }
      setFetchedModels(data.models ?? []);
      setModelsDetail(`${data.source === 'live_api' ? 'Live API' : 'Catalog'}: ${data.detail}`);
    } catch {
      setModelsDetail('Network error fetching models.');
    } finally {
      setFetchingModels(false);
    }
  };

  const handleTestDraftConnection = async () => {
    if (!editingAgent) return;
    setTestingDraft(true);
    setDraftTestResult(null);
    setAgentFormError(null);
    try {
      const payload: Record<string, unknown> = {
        provider_name: agProvider,
        model_name: agModel.trim() || null,
        custom_base_url: agBaseUrl.trim() || null,
        request_timeout_seconds: Number(agTimeout) || 15,
        persist_status: false,
      };
      if (agCredMode === 'existing' && agCredId) {
        payload.credential_id = agCredId;
      } else if ((agCredMode === 'new_independent' || agCredMode === 'new_shared') && agInlineKey.trim()) {
        payload.api_key = agInlineKey.trim();
      }
      const res = await fetch(`/api/agents/${encodeURIComponent(editingAgent.agent_type)}/test`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = (await res.json()) as AIConnectionTestDto & { detail?: string };
      if (!res.ok) {
        setAgentFormError(data.detail ?? 'Connection test failed.');
        return;
      }
      setDraftTestResult(data);
      await loadGatewayData();
    } catch {
      setAgentFormError('Unable to reach backend to run connection test.');
    } finally {
      setTestingDraft(false);
    }
  };

  const handleTestSavedInference = async () => {
    if (!editingAgent) return;
    setTestingInference(true);
    setInferenceResult(null);
    setAgentFormError(null);
    try {
      const res = await fetch(
        `/api/agents/${encodeURIComponent(editingAgent.agent_type)}/test-inference`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            prompt:
              'Create a brief 3-bullet readiness verification note for this Zyvera OS role.',
          }),
        }
      );
      const data = (await res.json()) as AgentInferenceTestDto & { detail?: string };
      if (!res.ok) {
        setAgentFormError(data.detail ?? 'Inference test failed.');
        return;
      }
      setInferenceResult(data);
      loadGatewayData();
    } catch {
      setAgentFormError('Unable to reach backend to run inference test.');
    } finally {
      setTestingInference(false);
    }
  };

  const handleTestSavedAgent = async (agent: AgentDto) => {
    setTestingAgent(agent.agent_type);
    setBanner(null);
    try {
      const res = await fetch(`/api/agents/${encodeURIComponent(agent.agent_type)}/test`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ persist_status: true }),
      });
      const data = (await res.json()) as AIConnectionTestDto & { detail?: string };
      if (!res.ok) {
        setBanner({ type: 'error', text: `${agent.name}: ${data.detail ?? 'Connection test failed.'}` });
        return;
      }
      const statusMeta = formatConnectionStatus(data.status);
      setBanner({
        type: data.status === 'connected' ? 'success' : 'error',
        text: `${agent.name} (${getProviderLabel(data.provider_name)} / ${data.model_name ?? 'default'}): ${statusMeta.label}${data.latency_ms ? ` · ${data.latency_ms}ms` : ''}${data.error_message ? ` — ${data.error_message}` : ''}`,
      });
      await loadGatewayData();
    } finally {
      setTestingAgent(null);
    }
  };

  const handleApplyNvidiaRolePreset = async (credId: string) => {
    setApplyingNvidiaPreset(true);
    setBanner(null);
    try {
      const results = await Promise.all(
        agents.map((ag) =>
          fetch(`/api/agents/${encodeURIComponent(ag.agent_type)}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              provider_name: 'nvidia',
              model_name: NVIDIA_ROLE_MODELS[ag.agent_type] ?? 'nvidia/nemotron-3.5-lightning-30b-a3b',
              credential_id: credId,
            }),
          })
        )
      );
      const failed = results.find((r) => !r.ok);
      if (failed) {
        const body = (await failed.json().catch(() => null)) as { detail?: string } | null;
        setBanner({ type: 'error', text: body?.detail ?? 'Failed to assign NVIDIA NIM preset to one or more agents.' });
        return;
      }
      setBanner({
        type: 'success',
        text: 'Assigned role-matched NVIDIA NIM Free models and credential to all 8 agents.',
      });
      await loadGatewayData();
    } catch {
      setBanner({ type: 'error', text: 'Network error applying NVIDIA NIM preset.' });
    } finally {
      setApplyingNvidiaPreset(false);
    }
  };

  const handleSaveAgent = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!editingAgent) return;
    setAgentFormError(null);

    const validationError = validateAgentDraft({
      provider_name: agProvider,
      model_name: agModel,
      custom_base_url: agBaseUrl,
      temperature: Number(agTemp),
      max_tokens: Number(agMaxTokens),
      request_timeout_seconds: Number(agTimeout),
      fallback_enabled: agFallbackEnabled,
      fallback_provider_name: agFallbackProvider,
    });
    if (validationError) {
      setAgentFormError(validationError);
      return;
    }

    setSavingAgent(true);
    try {
      const payload: Record<string, unknown> = {
        is_enabled: agEnabled,
        provider_name: agProvider,
        model_name: agModel.trim() || null,
        custom_base_url: agBaseUrl.trim() || null,
        temperature: Number(agTemp),
        max_tokens: Number(agMaxTokens),
        request_timeout_seconds: Number(agTimeout),
        retry_limit: Number(agRetryLimit),
      };
      if (agSystemPrompt.trim().length >= 20) {
        payload.system_prompt = agSystemPrompt.trim();
      }

      if (agCredMode === 'none') {
        payload.clear_credential = true;
      } else if (agCredMode === 'existing' && agCredId) {
        payload.credential_id = agCredId;
      } else if (agCredMode === 'new_independent' || agCredMode === 'new_shared') {
        if (!agInlineKey.trim()) {
          setAgentFormError('Enter an API key or choose an existing credential.');
          setSavingAgent(false);
          return;
        }
        payload.inline_api_key = agInlineKey.trim();
        payload.inline_sharing_mode = agCredMode === 'new_shared' ? 'shared' : 'independent';
        if (agInlineCredName.trim()) payload.inline_credential_name = agInlineCredName.trim();
      }

      if (agFallbackEnabled && agFallbackProvider) {
        payload.fallback_enabled = true;
        payload.fallback_provider_name = agFallbackProvider;
        payload.fallback_model_name = agFallbackModel.trim() || null;
        if (agFallbackCredId) payload.fallback_credential_id = agFallbackCredId;
      } else {
        payload.clear_fallback = true;
      }

      const res = await fetch(`/api/agents/${encodeURIComponent(editingAgent.agent_type)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const body = (await res.json().catch(() => null)) as { detail?: string } | null;
      if (!res.ok) {
        setAgentFormError(body?.detail ?? 'Failed to save agent configuration.');
        return;
      }
      const agentName = editingAgent.name;
      setEditingAgent(null);
      setAgInlineKey('');
      setBanner({ type: 'success', text: `Saved ${agentName} configuration (${getProviderLabel(agProvider)} / ${agModel || 'default'}). Takes effect immediately.` });
      await loadGatewayData();
    } finally {
      setSavingAgent(false);
    }
  };

  const openCreateCredential = () => {
    setEditingCred(null);
    setCredName('');
    setCredProvider('gemini');
    setCredMode('shared');
    setCredApiKey('');
    setCredBaseUrl('');
    setCredActive(true);
    setCredAssignedAgents([]);
    setCredFormError(null);
    setCredModalOpen(true);
  };

  const openEditCredential = (cred: AICredentialDto) => {
    setEditingCred(cred);
    setCredName(cred.name);
    setCredProvider(cred.provider_name);
    setCredMode(cred.sharing_mode === 'independent' ? 'independent' : 'shared');
    setCredApiKey('');
    setCredBaseUrl(cred.custom_base_url ?? '');
    setCredActive(cred.is_active);
    setCredAssignedAgents(cred.assigned_agents.map((a) => a.agent_type));
    setCredFormError(null);
    setCredModalOpen(true);
  };

  const toggleCredAgent = (agentType: string) => {
    if (credMode === 'independent') {
      setCredAssignedAgents((prev) => (prev.includes(agentType) ? [] : [agentType]));
      return;
    }
    setCredAssignedAgents((prev) =>
      prev.includes(agentType) ? prev.filter((a) => a !== agentType) : [...prev, agentType]
    );
  };

  const handleSaveCredential = async (event: React.FormEvent) => {
    event.preventDefault();
    setCredFormError(null);
    if (!credName.trim()) {
      setCredFormError('Credential name is required.');
      return;
    }
    if (!editingCred && credProvider !== 'ollama' && !credApiKey.trim()) {
      setCredFormError('API key is required when creating a credential.');
      return;
    }
    if (credMode === 'independent' && credAssignedAgents.length > 1) {
      setCredFormError('Independent credentials can be assigned to at most one agent.');
      return;
    }

    setSavingCred(true);
    try {
      const url = editingCred
        ? `/api/ai-providers/credentials/${encodeURIComponent(editingCred.id)}`
        : '/api/ai-providers/credentials';
      const method = editingCred ? 'PATCH' : 'POST';
      const payload: Record<string, unknown> = editingCred
        ? {
            name: credName.trim(),
            sharing_mode: credMode,
            custom_base_url: credBaseUrl.trim() || null,
            is_active: credActive,
            assigned_agent_types: credAssignedAgents,
            ...(credApiKey.trim() ? { api_key: credApiKey.trim() } : {}),
          }
        : {
            name: credName.trim(),
            provider_name: credProvider,
            sharing_mode: credMode,
            api_key: credApiKey.trim() || null,
            custom_base_url: credBaseUrl.trim() || null,
            is_active: credActive,
            assigned_agent_types: credAssignedAgents,
          };

      const res = await fetch(url, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const body = (await res.json().catch(() => null)) as { detail?: string } | null;
      if (!res.ok) {
        setCredFormError(body?.detail ?? 'Failed to save credential.');
        return;
      }
      setCredModalOpen(false);
      setCredApiKey('');
      setBanner({
        type: 'success',
        text: editingCred
          ? `Updated encrypted credential '${credName.trim()}'.`
          : `Created encrypted credential '${credName.trim()}' (${credMode}).`,
      });
      await loadGatewayData();
    } finally {
      setSavingCred(false);
    }
  };

  const confirmDeleteCredential = async () => {
    if (!deletingCred) return;
    setDeletingBusy(true);
    try {
      const res = await fetch(
        `/api/ai-providers/credentials/${encodeURIComponent(deletingCred.id)}?confirm_unassign=true`,
        { method: 'DELETE' }
      );
      const body = (await res.json().catch(() => null)) as { detail?: string; unassigned_agents?: string[] } | null;
      if (!res.ok) {
        setBanner({ type: 'error', text: body?.detail ?? 'Failed to delete credential.' });
        return;
      }
      setBanner({
        type: 'success',
        text: `Deleted credential '${deletingCred.name}'${
          body?.unassigned_agents?.length ? ` (unassigned ${body.unassigned_agents.length} agent(s))` : ''
        }.`,
      });
      setDeletingCred(null);
      await loadGatewayData();
    } finally {
      setDeletingBusy(false);
    }
  };

  if (loading) {
    return <LoadingState label="Loading AI Provider Gateway..." />;
  }

  return (
    <Card className="border-[#C7AEFF]/70 shadow-[0_12px_32px_rgba(150,112,232,0.08)]">
      <CardHeader className="border-b border-[#EDE6FF] bg-gradient-to-r from-[#FAF9FF] via-white to-[#EDE6FF]/50">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#9670E8] text-white shadow-sm">
              <Cpu className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <CardTitle>AI Provider Gateway &amp; Eight-Agent Routing</CardTitle>
                <Badge variant="violet">Admin Only</Badge>
              </div>
              <CardDescription className="mt-0.5">
                Independently assign providers, Fernet-encrypted credentials (independent or shared), models, timeouts, and fallbacks across all eight engineering agents without restarting.
              </CardDescription>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" leftIcon={<RefreshCw className="h-3.5 w-3.5" />} onClick={() => void loadGatewayData()}>
              Refresh
            </Button>
            <Button variant="primary" size="sm" leftIcon={<Plus className="h-3.5 w-3.5" />} onClick={openCreateCredential}>
              Add Credential
            </Button>
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-6 pt-6">
        {banner && (
          <div
            className={
              banner.type === 'success'
                ? 'flex items-center justify-between rounded-xl border border-[#A7F3D0] bg-[#ECFDF5] px-4 py-3 text-xs font-medium text-[#047857]'
                : 'flex items-center justify-between rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs font-medium text-[#B91C1C]'
            }
          >
            <span>{banner.text}</span>
            <button type="button" onClick={() => setBanner(null)} className="ml-3 underline cursor-pointer">
              Dismiss
            </button>
          </div>
        )}

        {/* Section A: Overview KPIs */}
        {overview && (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <div className="rounded-2xl border border-[#E6DFFF] bg-[#FAF9FF] p-3.5">
              <p className="text-[11px] font-medium text-[#787392]">Configured Agents</p>
              <p className="mt-1 text-xl font-bold text-[#17152C]">
                {overview.enabled_agents} / {overview.total_agents}
              </p>
            </div>
            <div className="rounded-2xl border border-[#E6DFFF] bg-[#FAF9FF] p-3.5">
              <p className="text-[11px] font-medium text-[#787392]">Active Connections</p>
              <p className="mt-1 text-xl font-bold text-[#047857]">{overview.active_connections}</p>
            </div>
            <div className="rounded-2xl border border-[#E6DFFF] bg-[#FAF9FF] p-3.5">
              <p className="text-[11px] font-medium text-[#787392]">Failed Connections</p>
              <p className="mt-1 text-xl font-bold text-[#B91C1C]">{overview.failed_connections}</p>
            </div>
            <div className="rounded-2xl border border-[#E6DFFF] bg-[#FAF9FF] p-3.5">
              <p className="text-[11px] font-medium text-[#787392]">Shared Cred Agents</p>
              <p className="mt-1 text-xl font-bold text-[#6B44C9]">{overview.agents_using_shared_credentials}</p>
            </div>
            <div className="rounded-2xl border border-[#E6DFFF] bg-[#FAF9FF] p-3.5">
              <p className="text-[11px] font-medium text-[#787392]">Configured Models</p>
              <p className="mt-1 text-xl font-bold text-[#17152C]">{overview.total_configured_models}</p>
            </div>
          </div>
        )}

        {/* Navigation Sub-tabs */}
        <div className="flex flex-wrap gap-2 border-b border-[#EDE6FF] pb-3">
          {(
            [
              { id: 'agents', label: '8 Agent Cards', count: agents.length },
              { id: 'credentials', label: 'Credential Vault', count: credentials.length },
              { id: 'history', label: 'Connection History', count: history.length },
              { id: 'usage', label: 'Usage & Fallbacks', count: usage?.recent.length ?? 0 },
            ] as const
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={
                tab === item.id
                  ? 'inline-flex items-center gap-2 rounded-xl border border-[#C7AEFF] bg-[#EDE6FF] px-3.5 py-2 text-xs font-semibold text-[#17152C] cursor-pointer'
                  : 'inline-flex items-center gap-2 rounded-xl border border-transparent px-3.5 py-2 text-xs font-medium text-[#4C4866] hover:bg-[#FAF9FF] cursor-pointer'
              }
            >
              <span>{item.label}</span>
              <span className="rounded-full bg-white/80 px-2 py-0.5 text-[10px] font-bold text-[#6B44C9]">
                {item.count}
              </span>
            </button>
          ))}
        </div>

        {/* Section B: Eight Individual Agent Configuration Cards */}
        {tab === 'agents' && (() => {
          const sharedNvidiaCreds = credentialsForProvider(credentials, 'nvidia');
          return (
          <div className="space-y-4">
            {sharedNvidiaCreds.length > 0 ? (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#C7AEFF] bg-[#EDE6FF]/45 px-4 py-3 text-xs text-[#17152C]">
                <span>
                  Active <strong>NVIDIA NIM (Free)</strong> credential detected ({sharedNvidiaCreds[0].name}). You can assign role-matched NVIDIA models to all 8 agents in one click or customize each card individually.
                </span>
                <Button
                  type="button"
                  size="sm"
                  variant="primary"
                  loading={applyingNvidiaPreset}
                  leftIcon={<Sparkles className="h-3.5 w-3.5" />}
                  onClick={() => void handleApplyNvidiaRolePreset(sharedNvidiaCreds[0].id)}
                >
                  Apply NVIDIA Role Models to All 8
                </Button>
              </div>
            ) : null}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
            {agents.map((agent) => {
              const statusMeta = formatConnectionStatus(agent.last_connection_status);
              return (
                <div
                  key={agent.id}
                  className="flex flex-col justify-between rounded-2xl border border-[#E6DFFF] bg-[#FAF9FF] p-4 space-y-3 transition-shadow hover:shadow-sm"
                >
                  <div className="space-y-2.5">
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2.5">
                        <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#EDE6FF] text-[#6B44C9]">
                          <AgentIcon agentType={agent.agent_type} />
                        </div>
                        <div>
                          <h3 className="text-sm font-bold text-[#17152C]">{agent.name}</h3>
                          <p className="text-[11px] font-medium text-[#6B44C9] truncate max-w-[165px]" title={agent.role_title}>
                            {agent.role_title}
                          </p>
                          <p className="text-[10px] text-[#787392]">{agent.identifier}</p>
                        </div>
                      </div>
                      <Badge variant={agent.is_enabled ? 'success' : 'neutral'} dot>
                        {agent.is_enabled ? 'Active' : 'Paused'}
                      </Badge>
                    </div>

                    <div className="rounded-xl border border-[#E6DFFF] bg-white p-3 space-y-1.5 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[#787392]">Provider</span>
                        <span className="font-semibold text-[#17152C]">
                          {getProviderLabel(agent.provider_name)}
                        </span>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[#787392]">Model</span>
                        <span className="font-mono text-[11px] font-medium text-[#17152C] truncate max-w-[160px]" title={agent.model_name ?? ''}>
                          {agent.model_name ?? 'default'}
                        </span>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[#787392]">Credential</span>
                        <span className="text-[11px] font-medium text-[#4C4866] truncate max-w-[165px]" title={formatAgentCredentialBadge(agent)}>
                          {formatAgentCredentialBadge(agent)}
                        </span>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[#787392]">Params</span>
                        <span className="text-[11px] text-[#4C4866]">
                          T={agent.temperature} · {agent.max_tokens}t · {agent.request_timeout_seconds}s
                        </span>
                      </div>
                      {agent.fallback_enabled && agent.fallback_provider_name && (
                        <div className="flex items-center justify-between gap-2 pt-1 border-t border-[#F4F3F8]">
                          <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-[#6B44C9]">
                            <Zap className="h-3 w-3" /> Fallback
                          </span>
                          <span className="text-[11px] font-medium text-[#17152C] truncate max-w-[160px]">
                            {getProviderLabel(agent.fallback_provider_name)} / {agent.fallback_model_name ?? 'default'}
                          </span>
                        </div>
                      )}
                    </div>

                    <div className="space-y-1 text-[11px]">
                      <div className="flex items-center justify-between gap-2">
                        <Badge variant={statusMeta.variant} dot>
                          {statusMeta.label}
                        </Badge>
                        <span className="text-[#787392]">
                          {agent.last_connection_tested_at
                            ? `${agent.last_connection_latency_ms ?? 0}ms · ${new Date(agent.last_connection_tested_at).toLocaleTimeString()}`
                            : 'Never tested'}
                        </span>
                      </div>
                      <p className="text-[10px] text-[#787392] truncate">
                        Last inference:{' '}
                        {agent.last_inference_at
                          ? `${agent.last_inference_provider ?? ''}/${agent.last_inference_model ?? ''} · ${new Date(agent.last_inference_at).toLocaleTimeString()}`
                          : 'None recorded yet'}
                      </p>
                    </div>
                  </div>

                  <div className="flex gap-2 pt-1">
                    <Button
                      variant="outline"
                      size="sm"
                      className="flex-1"
                      leftIcon={<Pencil className="h-3 w-3" />}
                      onClick={() => openAgentEditor(agent)}
                    >
                      Edit
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      loading={testingAgent === agent.agent_type}
                      leftIcon={<Activity className="h-3 w-3" />}
                      onClick={() => void handleTestSavedAgent(agent)}
                    >
                      Test
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
          </div>
          );
        })()}

        {/* Section D: Credential Vault (Independent & Shared Credentials) */}
        {tab === 'credentials' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#EDE6FF] bg-[#FAF9FF] p-3.5 text-xs text-[#4C4866]">
              <div className="flex items-center gap-2">
                <Lock className="h-4 w-4 text-[#6B44C9]" />
                <span>
                  All API keys are encrypted at rest with Fernet and masked permanently after save (`...XXXX`). Choose <strong>Independent</strong> for 1:1 agent keys or <strong>Shared</strong> to reuse one credential across multiple agents using the same provider.
                </span>
              </div>
              <Button variant="primary" size="sm" leftIcon={<Plus className="h-3.5 w-3.5" />} onClick={openCreateCredential}>
                New Credential
              </Button>
            </div>

            {credentials.length === 0 ? (
              <EmptyState
                icon={<KeyRound className="h-5 w-5" />}
                title="No vaulted API credentials yet"
                description="Create an independent credential for a single agent or a shared credential reusable across multiple agents on the same provider."
                action={
                  <Button variant="primary" size="sm" onClick={openCreateCredential}>
                    Create First Credential
                  </Button>
                }
              />
            ) : (
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                {credentials.map((cred) => (
                  <div
                    key={cred.id}
                    className="rounded-2xl border border-[#E6DFFF] bg-white p-4 space-y-3"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-bold text-sm text-[#17152C]">{cred.name}</span>
                          <Badge variant={cred.sharing_mode === 'shared' ? 'violet' : 'lavender'}>
                            {cred.sharing_mode === 'shared' ? 'Shared' : 'Independent'}
                          </Badge>
                          <Badge variant={cred.is_active ? 'success' : 'neutral'}>
                            {cred.is_active ? 'Active' : 'Disabled'}
                          </Badge>
                        </div>
                        <p className="mt-1 text-xs text-[#787392]">
                          Provider: <strong className="text-[#17152C]">{getProviderLabel(cred.provider_name)}</strong> · Secret:{' '}
                          <span className="font-mono">{cred.key_hint ?? 'none'}</span>
                        </p>
                      </div>
                      <div className="flex gap-1.5">
                        <Button variant="outline" size="sm" onClick={() => openEditCredential(cred)}>
                          Edit / Share
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          leftIcon={<Trash2 className="h-3.5 w-3.5 text-[#B91C1C]" />}
                          onClick={() => setDeletingCred(cred)}
                        >
                          Delete
                        </Button>
                      </div>
                    </div>

                    <div className="rounded-xl border border-[#F4F3F8] bg-[#FAF9FF] p-3">
                      <p className="text-[11px] font-semibold text-[#4C4866] mb-1.5">
                        Assigned Agents ({cred.assigned_agents.length})
                      </p>
                      {cred.assigned_agents.length === 0 ? (
                        <p className="text-xs text-[#787392]">Not currently assigned to any agent.</p>
                      ) : (
                        <div className="flex flex-wrap gap-1.5">
                          {cred.assigned_agents.map((ref) => (
                            <Badge key={ref.agent_type} variant="default">
                              {ref.name}
                            </Badge>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Connection Test History */}
        {tab === 'history' && (
          <div className="space-y-3">
            {history.length === 0 ? (
              <EmptyState
                icon={<Activity className="h-5 w-5" />}
                title="No connection tests recorded yet"
                description="Run Test Connection on any agent card or inside the configuration editor to verify live provider output."
              />
            ) : (
              <div className="overflow-x-auto rounded-2xl border border-[#E6DFFF] bg-white">
                <table className="min-w-full divide-y divide-[#EDE6FF] text-xs">
                  <thead className="bg-[#FAF9FF] text-left font-semibold text-[#4C4866]">
                    <tr>
                      <th className="px-4 py-3">Tested At</th>
                      <th className="px-4 py-3">Agent</th>
                      <th className="px-4 py-3">Provider / Model</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3">Latency</th>
                      <th className="px-4 py-3">Detail</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#F4F3F8]">
                    {history.map((item) => {
                      const statusMeta = formatConnectionStatus(item.status);
                      return (
                        <tr key={item.id} className="hover:bg-[#FAF9FF]">
                          <td className="px-4 py-2.5 text-[#787392] whitespace-nowrap">
                            {new Date(item.tested_at).toLocaleString()}
                          </td>
                          <td className="px-4 py-2.5 font-medium text-[#17152C]">
                            {item.agent_type ?? 'Provider Check'}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[11px] text-[#4C4866]">
                            {item.provider_name} / {item.model_name ?? 'default'}
                          </td>
                          <td className="px-4 py-2.5">
                            <Badge variant={statusMeta.variant} dot>{statusMeta.label}</Badge>
                          </td>
                          <td className="px-4 py-2.5 text-[#4C4866]">
                            {item.latency_ms !== null ? `${item.latency_ms}ms` : '—'}
                          </td>
                          <td className="px-4 py-2.5 text-[#787392] max-w-xs truncate">
                            {item.error_message ?? 'Verified model inference response'}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {/* Execution Usage & Fallbacks */}
        {tab === 'usage' && (
          <div className="space-y-4">
            {!usage || usage.recent.length === 0 ? (
              <EmptyState
                icon={<Sparkles className="h-5 w-5" />}
                title="No model execution telemetry yet"
                description="Run an orchestration ticket workflow to record per-agent provider executions, token counts, latency, and fallback events."
              />
            ) : (
              <>
                <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                  {usage.summary.map((s) => (
                    <div
                      key={`${s.agent_type}-${s.provider_name}-${s.model_name}`}
                      className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-3.5 text-xs space-y-1"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-bold text-[#17152C]">{s.agent_type}</span>
                        {s.fallback_count > 0 && (
                          <Badge variant="warning">{s.fallback_count} fallback(s)</Badge>
                        )}
                      </div>
                      <p className="font-mono text-[11px] text-[#6B44C9]">
                        {s.provider_name} / {s.model_name}
                      </p>
                      <p className="text-[#787392]">
                        {s.calls} runs · {s.total_tokens} tokens · avg {s.avg_duration_ms}ms
                      </p>
                    </div>
                  ))}
                </div>

                <div className="overflow-x-auto rounded-2xl border border-[#E6DFFF] bg-white">
                  <table className="min-w-full divide-y divide-[#EDE6FF] text-xs">
                    <thead className="bg-[#FAF9FF] text-left font-semibold text-[#4C4866]">
                      <tr>
                        <th className="px-4 py-3">Timestamp</th>
                        <th className="px-4 py-3">Agent</th>
                        <th className="px-4 py-3">Executed Model</th>
                        <th className="px-4 py-3">Routing</th>
                        <th className="px-4 py-3">Duration / Tokens</th>
                        <th className="px-4 py-3">Outcome</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#F4F3F8]">
                      {usage.recent.map((row) => (
                        <tr key={row.id} className="hover:bg-[#FAF9FF]">
                          <td className="px-4 py-2.5 text-[#787392] whitespace-nowrap">
                            {new Date(row.executed_at).toLocaleString()}
                          </td>
                          <td className="px-4 py-2.5 font-medium text-[#17152C]">{row.agent_type}</td>
                          <td className="px-4 py-2.5 font-mono text-[11px] text-[#4C4866]">
                            {row.provider_name} / {row.model_name}
                          </td>
                          <td className="px-4 py-2.5">
                            {row.fallback_used ? (
                              <Badge variant="warning">
                                Fallback ({row.primary_provider_name} → {row.provider_name})
                              </Badge>
                            ) : (
                              <Badge variant="neutral">Primary</Badge>
                            )}
                          </td>
                          <td className="px-4 py-2.5 text-[#4C4866]">
                            {row.duration_ms}ms · {row.total_tokens ?? 0} tokens
                          </td>
                          <td className="px-4 py-2.5">
                            {row.success ? (
                              <Badge variant="success" dot>Success</Badge>
                            ) : (
                              <Badge variant="danger" dot>{row.error_message ?? 'Failed'}</Badge>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
        )}
      </CardContent>

      {/* Section C: Independent Agent Configuration Modal */}
      <Modal
        open={Boolean(editingAgent)}
        onClose={() => setEditingAgent(null)}
        title={editingAgent ? `Configure ${editingAgent.name}` : 'Configure Agent'}
        description="Assign an independent provider, API credential, custom model ID, tuning parameters, and fallback policy."
        className="max-w-2xl max-h-[90vh] overflow-y-auto"
      >
        <form onSubmit={handleSaveAgent} className="space-y-4">
          {agentFormError && (
            <div className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-3 py-2 text-xs font-medium text-[#B91C1C]">
              {agentFormError}
            </div>
          )}

          {draftTestResult && (
            <div
              className={
                draftTestResult.status === 'connected'
                  ? 'flex items-center gap-2 rounded-xl border border-[#A7F3D0] bg-[#ECFDF5] px-3 py-2 text-xs text-[#047857]'
                  : 'flex items-center gap-2 rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-3 py-2 text-xs text-[#B91C1C]'
              }
            >
              {draftTestResult.status === 'connected' ? (
                <CheckCircle2 className="h-4 w-4 shrink-0" />
              ) : (
                <ShieldAlert className="h-4 w-4 shrink-0" />
              )}
              <span>
                Test Result: <strong>{formatConnectionStatus(draftTestResult.status).label}</strong>
                {draftTestResult.latency_ms !== null ? ` (${draftTestResult.latency_ms}ms)` : ''}
                {draftTestResult.error_message ? ` — ${draftTestResult.error_message}` : ''}
              </span>
            </div>
          )}

          {inferenceResult && (
            <div
              className={
                inferenceResult.success
                  ? 'rounded-xl border border-[#C7AEFF] bg-[#EDE6FF]/45 p-3 text-xs text-[#17152C] space-y-1.5'
                  : 'rounded-xl border border-[#FECACA] bg-[#FEF2F2] p-3 text-xs text-[#B91C1C] space-y-1'
              }
            >
              <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
                <span>
                  {inferenceResult.success
                    ? `Inference OK (${inferenceResult.provider_name} / ${inferenceResult.model_name})`
                    : `Inference Failed (${inferenceResult.provider_name})`}
                </span>
                <span className="text-[11px]">
                  {inferenceResult.duration_ms}ms · {inferenceResult.is_mock ? 'Mock' : 'External API'}
                  {inferenceResult.fallback_used ? ' · Fallback used' : ''}
                </span>
              </div>
              {inferenceResult.output_preview && (
                <p className="rounded-lg border border-[#E6DFFF] bg-white p-2 font-mono text-[11px] text-[#4C4866] whitespace-pre-wrap">
                  {inferenceResult.output_preview}
                </p>
              )}
              {inferenceResult.error_message && <p>{inferenceResult.error_message}</p>}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] px-3.5 py-2.5">
            <label className="flex items-center gap-2 text-xs font-semibold text-[#17152C]">
              <input
                type="checkbox"
                checked={agEnabled}
                onChange={(e) => setAgEnabled(e.target.checked)}
                className="h-4 w-4"
              />
              Enable agent execution in central orchestrator
            </label>
            <div className="flex gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                loading={testingDraft}
                leftIcon={<Activity className="h-3.5 w-3.5" />}
                onClick={() => void handleTestDraftConnection()}
              >
                Test Connection
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                loading={testingInference}
                leftIcon={<Sparkles className="h-3.5 w-3.5" />}
                onClick={() => void handleTestSavedInference()}
              >
                Test Inference
              </Button>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-[#17152C] mb-1">Primary AI Provider</label>
              <select
                value={agProvider}
                onChange={(e) => handleAgentProviderChange(e.target.value)}
                className="w-full rounded-xl border border-[#E6DFFF] bg-white px-3 py-2 text-xs text-[#17152C]"
              >
                {AI_PROVIDER_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="block text-xs font-semibold text-[#17152C]">Model ID (Custom or Fetched)</label>
                <button
                  type="button"
                  onClick={() => void handleFetchModels()}
                  disabled={fetchingModels}
                  className="text-[11px] font-semibold text-[#6B44C9] hover:underline cursor-pointer"
                >
                  {fetchingModels ? 'Fetching...' : 'Fetch Models'}
                </button>
              </div>
              <input
                list="agent-model-suggestions"
                value={agModel}
                onChange={(e) => setAgModel(e.target.value)}
                placeholder="e.g. llama-3.3-70b-versatile or custom ID"
                className="w-full rounded-xl border border-[#E6DFFF] bg-white px-3 py-2 text-xs font-mono text-[#17152C]"
              />
              <datalist id="agent-model-suggestions">
                {fetchedModels.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
              {modelsDetail && <p className="mt-1 text-[10px] text-[#787392]">{modelsDetail}</p>}
            </div>
          </div>

          <div className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-3.5 space-y-3">
            <label className="block text-xs font-semibold text-[#17152C]">API Credential Mode</label>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 text-[11px]">
              {(
                [
                  { id: 'existing', label: 'Vaulted Credential' },
                  { id: 'new_independent', label: 'New Independent Key' },
                  { id: 'new_shared', label: 'New Shared Key' },
                  { id: 'none', label: 'Provider Default / None' },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => setAgCredMode(opt.id)}
                  className={
                    agCredMode === opt.id
                      ? 'rounded-lg border border-[#9670E8] bg-[#EDE6FF] px-2.5 py-2 font-semibold text-[#17152C] cursor-pointer'
                      : 'rounded-lg border border-[#E6DFFF] bg-white px-2.5 py-2 text-[#4C4866] cursor-pointer'
                  }
                >
                  {opt.label}
                </button>
              ))}
            </div>

            {agCredMode === 'existing' && (
              <div>
                <label className="block text-[11px] font-medium text-[#4C4866] mb-1">
                  Select Credential ({getProviderLabel(agProvider)})
                </label>
                <select
                  value={agCredId}
                  onChange={(e) => setAgCredId(e.target.value)}
                  className="w-full rounded-xl border border-[#E6DFFF] bg-white px-3 py-2 text-xs text-[#17152C]"
                >
                  <option value="">-- Choose vaulted credential --</option>
                  {credentialsForProvider(credentials, agProvider).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} ({c.sharing_mode}, {c.key_hint ?? 'no-key'})
                    </option>
                  ))}
                </select>
              </div>
            )}

            {(agCredMode === 'new_independent' || agCredMode === 'new_shared') && (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <Input
                  label="Credential Label"
                  value={agInlineCredName}
                  onChange={(e) => setAgInlineCredName(e.target.value)}
                  placeholder={`${editingAgent?.name ?? 'Agent'} ${getProviderLabel(agProvider)} Key`}
                />
                <Input
                  label="API Key (Encrypted at rest, never shown again)"
                  type="password"
                  value={agInlineKey}
                  onChange={(e) => setAgInlineKey(e.target.value)}
                  placeholder="Enter API key"
                />
              </div>
            )}
          </div>

          <Input
            label="Custom Base URL (Optional — HTTPS required for remote; http://localhost allowed for Ollama)"
            value={agBaseUrl}
            onChange={(e) => setAgBaseUrl(e.target.value)}
            placeholder={
              AI_PROVIDER_OPTIONS.find((p) => p.value === agProvider)?.defaultBaseUrl ||
              'https://your-openai-compatible-gateway.example.com/v1'
            }
          />

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Input
              label="Temperature"
              type="number"
              step="0.1"
              min={0}
              max={agProvider === 'anthropic' ? 1 : 2}
              value={agTemp}
              onChange={(e) => setAgTemp(e.target.value)}
            />
            <Input
              label="Max Tokens"
              type="number"
              min={64}
              max={32768}
              value={agMaxTokens}
              onChange={(e) => setAgMaxTokens(e.target.value)}
            />
            <Input
              label="Timeout (sec)"
              type="number"
              min={5}
              max={600}
              value={agTimeout}
              onChange={(e) => setAgTimeout(e.target.value)}
            />
            <Input
              label="Retries"
              type="number"
              min={0}
              max={10}
              value={agRetryLimit}
              onChange={(e) => setAgRetryLimit(e.target.value)}
            />
          </div>

          <div className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-3.5 space-y-3">
            <label className="flex items-center gap-2 text-xs font-semibold text-[#17152C]">
              <input
                type="checkbox"
                checked={agFallbackEnabled}
                onChange={(e) => setAgFallbackEnabled(e.target.checked)}
                className="h-4 w-4"
              />
              Enable automatic fallback when primary provider fails
            </label>

            {agFallbackEnabled && (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div>
                  <label className="block text-[11px] font-medium text-[#4C4866] mb-1">
                    Fallback Provider
                  </label>
                  <select
                    value={agFallbackProvider}
                    onChange={(e) => setAgFallbackProvider(e.target.value)}
                    className="w-full rounded-xl border border-[#E6DFFF] bg-white px-2.5 py-2 text-xs text-[#17152C]"
                  >
                    <option value="">-- Select fallback --</option>
                    {AI_PROVIDER_OPTIONS.filter((p) =>
                      agProvider === 'mock' ? true : p.value !== 'mock'
                    ).map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
                <Input
                  label="Fallback Model ID"
                  value={agFallbackModel}
                  onChange={(e) => setAgFallbackModel(e.target.value)}
                  placeholder="e.g. gemini-2.5-flash"
                />
                <div>
                  <label className="block text-[11px] font-medium text-[#4C4866] mb-1">
                    Fallback Credential
                  </label>
                  <select
                    value={agFallbackCredId}
                    onChange={(e) => setAgFallbackCredId(e.target.value)}
                    className="w-full rounded-xl border border-[#E6DFFF] bg-white px-2.5 py-2 text-xs text-[#17152C]"
                  >
                    <option value="">Provider default</option>
                    {credentialsForProvider(credentials, agFallbackProvider).map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name} ({c.key_hint ?? 'key'})
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            )}
          </div>

            <div className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-3.5 space-y-1.5">
              <label className="block text-xs font-semibold text-[#17152C]">
                Role Specialization Instructions (System Prompt)
              </label>
              <textarea
                rows={4}
                value={agSystemPrompt}
                onChange={(e) => setAgSystemPrompt(e.target.value)}
                placeholder="Role-specific engineering behavior, boundaries, and output expectations (min 20 characters)..."
                className="w-full rounded-xl border border-[#E6DFFF] bg-white p-3 text-xs text-[#17152C] focus:border-[#9670E8] focus:outline-none"
              />
            </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" onClick={() => setEditingAgent(null)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={savingAgent} leftIcon={<Code2 className="h-3.5 w-3.5" />}>
              Save Configuration
            </Button>
          </div>
        </form>
      </Modal>

      {/* Credential Create / Edit / Share Modal */}
      <Modal
        open={credModalOpen}
        onClose={() => setCredModalOpen(false)}
        title={editingCred ? `Edit Credential: ${editingCred.name}` : 'Add API Credential'}
        description="Store encrypted independent (1-agent) or shared (multi-agent) credentials without duplicating plaintext keys."
        className="max-w-xl"
      >
        <form onSubmit={handleSaveCredential} className="space-y-4">
          {credFormError && (
            <div className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-3 py-2 text-xs font-medium text-[#B91C1C]">
              {credFormError}
            </div>
          )}

          <Input
            label="Credential Name"
            value={credName}
            onChange={(e) => setCredName(e.target.value)}
            placeholder="e.g. Gemini Agency Shared Key"
          />

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-[#17152C] mb-1">Provider</label>
              <select
                value={credProvider}
                disabled={Boolean(editingCred)}
                onChange={(e) => {
                  setCredProvider(e.target.value);
                  setCredAssignedAgents([]);
                }}
                className="w-full rounded-xl border border-[#E6DFFF] bg-white px-3 py-2 text-xs text-[#17152C] disabled:bg-[#F4F3F8]"
              >
                {AI_PROVIDER_OPTIONS.filter((p) => p.value !== 'mock').map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-[#17152C] mb-1">Sharing Mode</label>
              <select
                value={credMode}
                onChange={(e) => {
                  const mode = e.target.value === 'independent' ? 'independent' : 'shared';
                  setCredMode(mode);
                  if (mode === 'independent' && credAssignedAgents.length > 1) {
                    setCredAssignedAgents(credAssignedAgents.slice(0, 1));
                  }
                }}
                className="w-full rounded-xl border border-[#E6DFFF] bg-white px-3 py-2 text-xs text-[#17152C]"
              >
                <option value="shared">Shared across selected agents</option>
                <option value="independent">Independent (single agent only)</option>
              </select>
            </div>
          </div>

          <Input
            label={
              editingCred
                ? `Replace API Key (Current: ${editingCred.key_hint ?? 'none'} — leave blank to keep)`
                : 'API Key (Encrypted at rest; never displayed again)'
            }
            type="password"
            value={credApiKey}
            onChange={(e) => setCredApiKey(e.target.value)}
            placeholder="Enter secret API key"
          />

          <Input
            label="Custom Base URL (Optional)"
            value={credBaseUrl}
            onChange={(e) => setCredBaseUrl(e.target.value)}
            placeholder="https://..."
          />

          <label className="flex items-center gap-2 text-xs font-medium text-[#17152C]">
            <input
              type="checkbox"
              checked={credActive}
              onChange={(e) => setCredActive(e.target.checked)}
              className="h-4 w-4"
            />
            Credential Active
          </label>

          <div className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-3 space-y-2">
            <p className="text-xs font-semibold text-[#17152C]">
              Assign to Agents ({credMode === 'independent' ? 'select up to 1' : 'select any matching agents'})
            </p>
            <div className="grid grid-cols-2 gap-2">
              {agents.map((agent) => {
                const checked = credAssignedAgents.includes(agent.agent_type);
                return (
                  <label
                    key={agent.agent_type}
                    className="flex items-center gap-2 rounded-lg border border-[#E6DFFF] bg-white px-2.5 py-2 text-xs text-[#17152C] cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleCredAgent(agent.agent_type)}
                    />
                    <span className="truncate">{agent.name}</span>
                  </label>
                );
              })}
            </div>
          </div>

            <div className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-3.5 space-y-1.5">
              <label className="block text-xs font-semibold text-[#17152C]">
                Role Specialization Instructions (System Prompt)
              </label>
              <textarea
                rows={4}
                value={agSystemPrompt}
                onChange={(e) => setAgSystemPrompt(e.target.value)}
                placeholder="Role-specific engineering behavior, boundaries, and output expectations (min 20 characters)..."
                className="w-full rounded-xl border border-[#E6DFFF] bg-white p-3 text-xs text-[#17152C] focus:border-[#9670E8] focus:outline-none"
              />
            </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" onClick={() => setCredModalOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={savingCred}>
              {editingCred ? 'Update Credential' : 'Create Credential'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Delete Shared Credential Warning Modal */}
      <Modal
        open={Boolean(deletingCred)}
        onClose={() => setDeletingCred(null)}
        title="Delete Encrypted Credential"
        description="Confirm removal of this API key from the Zyvera Fernet vault."
      >
        {deletingCred && (
          <div className="space-y-4">
            <div className="flex items-start gap-2.5 rounded-xl border border-[#FDE68A] bg-[#FFFBEB] p-3.5 text-xs text-[#B45309]">
              <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
              <div>
                <p className="font-semibold">
                  You are deleting <strong>{deletingCred.name}</strong> ({deletingCred.key_hint ?? 'no hint'}).
                </p>
                {deletingCred.assigned_agents.length > 0 ? (
                  <p className="mt-1">
                    Warning: The following agents currently reference this credential and will be unassigned:{' '}
                    <strong>{deletingCred.assigned_agents.map((a) => a.name).join(', ')}</strong>.
                  </p>
                ) : (
                  <p className="mt-1">No agents currently reference this credential.</p>
                )}
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setDeletingCred(null)}>
                Cancel
              </Button>
              <Button variant="primary" loading={deletingBusy} onClick={() => void confirmDeleteCredential()}>
                Confirm Delete
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </Card>
  );
}
