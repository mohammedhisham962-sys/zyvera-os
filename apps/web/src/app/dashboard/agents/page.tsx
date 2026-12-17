'use client';

import * as React from 'react';
import { Bot, Cpu, KeyRound, Settings2, ShieldCheck, Wrench } from 'lucide-react';
import { useAuth } from '@/components/auth/AuthContext';
import { AIProviderGatewayManager } from '@/components/settings/AIProviderGatewayManager';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  LoadingState,
  Modal,
  PageHeader,
} from '@/components/ui';
import type { AIProviderDto, AgentDto } from '@/lib/api';

export default function AgentsPage() {
  const { hasAnyRole } = useAuth();
  const isAdmin = hasAnyRole(['SUPER_ADMIN', 'ADMIN']);
  const [adminView, setAdminView] = React.useState<'gateway' | 'specs'>('gateway');

  const [agents, setAgents] = React.useState<AgentDto[]>([]);
  const [providers, setProviders] = React.useState<AIProviderDto[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const [editing, setEditing] = React.useState<AgentDto | null>(null);
  const [promptVal, setPromptVal] = React.useState('');
  const [providerVal, setProviderVal] = React.useState('mock');
  const [modelVal, setModelVal] = React.useState('');
  const [retryVal, setRetryVal] = React.useState('3');
  const [enabledVal, setEnabledVal] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [reloadTick, setReloadTick] = React.useState(0);

  React.useEffect(() => {
    let cancelled = false;
    async function fetchAgents() {
      try {
        const agentsRes = await fetch('/api/agents', { cache: 'no-store' });
        const agentsBody = (await agentsRes.json().catch(() => null)) as AgentDto[] | { detail?: string } | null;
        if (cancelled) return;
        if (!agentsRes.ok || !Array.isArray(agentsBody)) {
          setError('Unable to load specialized agent registry.');
          return;
        }
        setAgents(agentsBody);

        if (isAdmin) {
          const provRes = await fetch('/api/ai-providers', { cache: 'no-store' });
          if (!cancelled && provRes.ok) {
            const provBody = (await provRes.json().catch(() => null)) as AIProviderDto[] | null;
            if (Array.isArray(provBody)) setProviders(provBody);
          }
        }
        setError(null);
      } catch {
        if (!cancelled) setError('Unable to connect to agent registry API.');
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void fetchAgents();
    return () => {
      cancelled = true;
    };
  }, [isAdmin, reloadTick]);

  const openEdit = (agent: AgentDto) => {
    setEditing(agent);
    setPromptVal(agent.system_prompt);
    setProviderVal(agent.provider_name);
    setModelVal(agent.model_name ?? '');
    setRetryVal(String(agent.retry_limit));
    setEnabledVal(agent.is_enabled);
  };

  const handleSave = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!editing) return;
    setSaving(true);
    try {
      const res = await fetch(`/api/agents/${encodeURIComponent(editing.agent_type)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          is_enabled: enabledVal,
          system_prompt: promptVal,
          provider_name: providerVal,
          model_name: modelVal.trim() || null,
          retry_limit: Number(retryVal) || 3,
        }),
      });
      if (!res.ok) {
        const err = (await res.json().catch(() => null)) as { detail?: string } | null;
        setError(err?.detail ?? 'Failed to update agent configuration.');
        return;
      }
      setEditing(null);
      setReloadTick((n) => n + 1);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Autonomous Engineering Workforce"
        title="AI Workforce"
        description="Configure independent API tokens, role-specific AI models, fallback routing, system prompts, and tool boundaries for all eight specialized engineering agents."
        actions={<Badge variant="violet" dot>{agents.length} Registered Agents</Badge>}
      />

      {isAdmin && (
        <div className="flex flex-wrap gap-2 border-b border-[#EDE6FF] pb-3">
          <button
            type="button"
            onClick={() => setAdminView('gateway')}
            className={
              adminView === 'gateway'
                ? 'inline-flex items-center gap-2 rounded-xl border border-[#C7AEFF] bg-[#EDE6FF] px-4 py-2 text-xs font-semibold text-[#17152C] cursor-pointer'
                : 'inline-flex items-center gap-2 rounded-xl border border-transparent px-4 py-2 text-xs font-medium text-[#4C4866] hover:bg-[#FAF9FF] cursor-pointer'
            }
          >
            <KeyRound className="h-3.5 w-3.5 text-[#6B44C9]" />
            <span>Role Models &amp; API Tokens (8 Agents)</span>
          </button>
          <button
            type="button"
            onClick={() => setAdminView('specs')}
            className={
              adminView === 'specs'
                ? 'inline-flex items-center gap-2 rounded-xl border border-[#C7AEFF] bg-[#EDE6FF] px-4 py-2 text-xs font-semibold text-[#17152C] cursor-pointer'
                : 'inline-flex items-center gap-2 rounded-xl border border-transparent px-4 py-2 text-xs font-medium text-[#4C4866] hover:bg-[#FAF9FF] cursor-pointer'
            }
          >
            <Wrench className="h-3.5 w-3.5 text-[#6B44C9]" />
            <span>Role Tool Boundaries &amp; Contracts</span>
          </button>
        </div>
      )}

      {isAdmin && adminView === 'gateway' ? (
        <AIProviderGatewayManager />
      ) : loading ? (
        <LoadingState label="Loading agent registry..." />
      ) : error ? (
        <Card>
          <CardContent className="py-6 text-sm text-[#B91C1C]">{error}</CardContent>
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-4">
          {agents.map((agent) => (
            <Card key={agent.id} className="flex flex-col justify-between">
              <CardHeader>
                <div className="flex items-center justify-between gap-2">
                  <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#EDE6FF] text-[#9670E8]">
                    <Bot className="h-4 w-4" />
                  </div>
                  <Badge variant={agent.is_enabled ? 'success' : 'neutral'} dot>
                    {agent.is_enabled ? 'Enabled' : 'Disabled'}
                  </Badge>
                </div>
                <CardTitle className="pt-3">{agent.name}</CardTitle>
                <p className="text-xs font-medium text-[#9670E8]">{agent.role_title}</p>
                <CardDescription>{agent.description}</CardDescription>
              </CardHeader>

              <CardContent className="space-y-3 text-xs">
                <div className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-3 space-y-1">
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-1 text-[#787392]">
                      <Cpu className="h-3.5 w-3.5" /> Provider
                    </span>
                    <span className="font-semibold text-[#17152C]">
                      {agent.provider_name} / {agent.model_name ?? 'default'}
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-1 text-[#787392]">
                      <KeyRound className="h-3.5 w-3.5" /> API Token
                    </span>
                    <span className="font-mono text-[11px] font-medium text-[#4C4866]">
                      {agent.credential_hint ? `${agent.credential_name ?? 'Key'} (${agent.credential_hint})` : 'Not set'}
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-1 text-[#787392]">
                      <ShieldCheck className="h-3.5 w-3.5" /> Retry / Timeout
                    </span>
                    <span className="font-medium text-[#17152C]">
                      {agent.retry_limit}x · {agent.max_execution_seconds}s
                    </span>
                  </div>
                </div>

                <div>
                  <p className="mb-1 flex items-center gap-1 font-semibold uppercase tracking-wider text-[10px] text-[#787392]">
                    <Wrench className="h-3 w-3" /> Allowed Tools ({agent.allowed_tools.length})
                  </p>
                  <div className="flex flex-wrap gap-1">
                    {agent.allowed_tools.slice(0, 6).map((tool) => (
                      <span
                        key={tool}
                        className="rounded-md border border-[#E6DFFF] bg-[#FAF9FF] px-2 py-0.5 text-[10px] text-[#4C4866]"
                      >
                        {tool}
                      </span>
                    ))}
                  </div>
                </div>

                {isAdmin && (
                  <div className="grid grid-cols-1 gap-2">
                    <Button
                      variant="primary"
                      size="sm"
                      className="w-full"
                      leftIcon={<KeyRound className="h-3.5 w-3.5" />}
                      onClick={() => setAdminView('gateway')}
                    >
                      Configure API Token &amp; Model
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      className="w-full"
                      leftIcon={<Settings2 className="h-3.5 w-3.5" />}
                      onClick={() => openEdit(agent)}
                    >
                      Quick Edit Role Prompt
                    </Button>
                  </div>
                )}
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <Modal
        open={Boolean(editing)}
        onClose={() => setEditing(null)}
        title={editing ? `Configure ${editing.name}` : 'Configure Agent'}
        description="Update agent enablement, system prompt, model provider routing, and retry budget."
      >
        <form onSubmit={handleSave} className="space-y-4">
          <label className="flex items-center gap-2 text-sm font-medium text-[#17152C]">
            <input
              type="checkbox"
              checked={enabledVal}
              onChange={(e) => setEnabledVal(e.target.checked)}
              className="h-4 w-4 rounded border-[#C7AEFF]"
            />
            Agent Enabled in Orchestrator
          </label>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-[#17152C] mb-1">Provider</label>
              <select
                value={providerVal}
                onChange={(e) => setProviderVal(e.target.value)}
                className="w-full rounded-xl border border-[#E6DFFF] bg-white px-3 py-2 text-sm text-[#17152C]"
              >
                {(providers.length > 0
                  ? providers.map((p) => p.provider_name)
                  : ['mock', 'gemini', 'groq', 'openrouter', 'openai', 'anthropic', 'nvidia', 'ollama']
                ).map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            </div>
            <Input
              label="Model Override"
              value={modelVal}
              onChange={(e) => setModelVal(e.target.value)}
              placeholder="e.g. mock-deterministic-v1"
            />
          </div>

          <Input
            label="Retry Limit"
            type="number"
            min={0}
            max={10}
            value={retryVal}
            onChange={(e) => setRetryVal(e.target.value)}
          />

          <div>
            <label className="block text-xs font-semibold text-[#17152C] mb-1">
              System Prompt
            </label>
            <textarea
              rows={5}
              value={promptVal}
              onChange={(e) => setPromptVal(e.target.value)}
              className="w-full rounded-xl border border-[#E6DFFF] bg-white p-3 text-xs text-[#17152C] focus:border-[#9670E8] focus:outline-none"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" onClick={() => setEditing(null)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={saving}>
              Save Configuration
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
