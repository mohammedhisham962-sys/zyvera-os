import type { AICredentialDto, AgentDto } from '@/lib/api/types';

export interface ProviderOption {
  value: string;
  label: string;
  requiresApiKey: boolean;
  defaultBaseUrl: string;
}

export const AI_PROVIDER_OPTIONS: ProviderOption[] = [
  { value: 'gemini', label: 'Google Gemini', requiresApiKey: true, defaultBaseUrl: 'https://generativelanguage.googleapis.com' },
  { value: 'groq', label: 'Groq', requiresApiKey: true, defaultBaseUrl: 'https://api.groq.com/openai/v1' },
  { value: 'openai', label: 'OpenAI', requiresApiKey: true, defaultBaseUrl: 'https://api.openai.com/v1' },
  { value: 'openrouter', label: 'OpenRouter', requiresApiKey: true, defaultBaseUrl: 'https://openrouter.ai/api/v1' },
  { value: 'anthropic', label: 'Anthropic', requiresApiKey: true, defaultBaseUrl: 'https://api.anthropic.com/v1' },
  { value: 'nvidia', label: 'NVIDIA NIM (Free API)', requiresApiKey: true, defaultBaseUrl: 'https://integrate.api.nvidia.com/v1' },
  { value: 'ollama', label: 'Ollama (Local)', requiresApiKey: false, defaultBaseUrl: 'http://localhost:11434' },
  { value: 'openai_compatible', label: 'Generic OpenAI-Compatible', requiresApiKey: false, defaultBaseUrl: '' },
  { value: 'mock', label: 'Deterministic Mock (Dev/Test)', requiresApiKey: false, defaultBaseUrl: '' },
];

export const NVIDIA_ROLE_MODELS: Record<string, string> = {
  project_manager: 'nvidia/nemotron-3-ultra-550b-a55b',
  ui_ux_designer: 'nvidia/nemotron-3.5-super-vl-120b-a12b',
  frontend_developer: 'qwen/qwen4-35b-a3b',
  backend_developer: 'moonshotai/kimi-k3.1-pro',
  database_engineer: 'nvidia/nemotron-3-ultra-550b-a55b',
  qa_engineer: 'nvidia/nemotron-3.5-lightning-30b-a3b',
  security_engineer: 'nvidia/nemotron-3-nano-omni-30b-a3b-reasoning',
  devops_engineer: 'minimaxai/minimax-m3.1-flash',
};

export type StatusBadgeVariant = 'success' | 'danger' | 'warning' | 'neutral' | 'violet';

export function formatConnectionStatus(status: string): {
  label: string;
  variant: StatusBadgeVariant;
} {
  switch (status) {
    case 'connected':
    case 'healthy':
      return { label: 'Connected', variant: 'success' };
    case 'authentication_failed':
    case 'unauthorized':
      return { label: 'Authentication failed', variant: 'danger' };
    case 'model_unavailable':
      return { label: 'Model unavailable', variant: 'warning' };
    case 'rate_limited':
      return { label: 'Rate limited', variant: 'warning' };
    case 'timeout':
      return { label: 'Timeout', variant: 'danger' };
    case 'provider_unavailable':
    case 'unreachable':
    case 'error':
      return { label: 'Provider unavailable', variant: 'danger' };
    case 'invalid_configuration':
      return { label: 'Invalid configuration', variant: 'danger' };
    case 'configured':
      return { label: 'Configured (untested)', variant: 'violet' };
    default:
      return { label: 'Not tested', variant: 'neutral' };
  }
}

export function getProviderLabel(providerName: string): string {
  return AI_PROVIDER_OPTIONS.find((p) => p.value === providerName)?.label ?? providerName;
}

export function credentialsForProvider(
  credentials: AICredentialDto[],
  providerName: string
): AICredentialDto[] {
  return credentials.filter((c) => c.provider_name === providerName && c.is_active);
}

export function formatAgentCredentialBadge(agent: AgentDto): string {
  if (agent.credential_name && agent.credential_hint) {
    const scope = agent.credential_sharing_mode === 'shared' ? 'Shared' : 'Independent';
    return `${scope}: ${agent.credential_name} (${agent.credential_hint})`;
  }
  if (agent.credential_hint) {
    return `Encrypted (${agent.credential_hint})`;
  }
  if (agent.provider_name === 'mock') {
    return 'No key required (Mock)';
  }
  if (agent.provider_name === 'ollama') {
    return 'Local endpoint (optional key)';
  }
  return 'Provider default / unassigned';
}

export function validateAgentDraft(draft: {
  provider_name: string;
  model_name: string;
  custom_base_url: string;
  temperature: number;
  max_tokens: number;
  request_timeout_seconds: number;
  fallback_enabled: boolean;
  fallback_provider_name: string;
}): string | null {
  if (draft.provider_name !== 'mock' && !draft.model_name.trim()) {
    return 'Enter or select a target model ID for this provider.';
  }
  if (draft.provider_name === 'openai_compatible' && !draft.custom_base_url.trim()) {
    return 'Generic OpenAI-compatible endpoints require a custom HTTPS base URL.';
  }
  if (draft.provider_name === 'anthropic' && (draft.temperature < 0 || draft.temperature > 1)) {
    return 'Anthropic models require temperature between 0.0 and 1.0.';
  }
  if (draft.temperature < 0 || draft.temperature > 2) {
    return 'Temperature must be between 0.0 and 2.0.';
  }
  if (draft.max_tokens < 64 || draft.max_tokens > 32768) {
    return 'Max tokens must be between 64 and 32768.';
  }
  if (draft.request_timeout_seconds < 5 || draft.request_timeout_seconds > 600) {
    return 'Request timeout must be between 5 and 600 seconds.';
  }
  if (draft.fallback_enabled) {
    if (!draft.fallback_provider_name.trim()) {
      return 'Select a fallback provider or disable fallback.';
    }
    if (draft.provider_name !== 'mock' && draft.fallback_provider_name === 'mock') {
      return 'Real configured providers cannot silently fall back to MockProvider.';
    }
  }
  return null;
}
