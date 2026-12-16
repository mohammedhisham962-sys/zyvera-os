'use client';

import * as React from 'react';
import {
  CheckCircle2,
  FolderGit2,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
} from '@/components/ui';
import type { RepoConfigDto } from '@/lib/api';

interface ProjectRepositoryPanelProps {
  organizationId: string;
  projectId: string;
  canEdit: boolean;
  defaultBranch: string;
}

export function ProjectRepositoryPanel({
  organizationId,
  projectId,
  canEdit,
  defaultBranch,
}: Readonly<ProjectRepositoryPanelProps>) {
  const [config, setConfig] = React.useState<RepoConfigDto | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [verifying, setVerifying] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [verifyNote, setVerifyNote] = React.useState<string | null>(null);

  const [provider, setProvider] = React.useState<'github' | 'gitlab' | 'bitbucket' | 'custom'>('github');
  const [repoOwner, setRepoOwner] = React.useState('');
  const [repoName, setRepoName] = React.useState('');
  const [localRepoPath, setLocalRepoPath] = React.useState('');
  const [branch, setBranch] = React.useState(defaultBranch || 'main');
  const [authMode, setAuthMode] = React.useState<'mock' | 'pat' | 'github_app'>('mock');
  const [accessToken, setAccessToken] = React.useState('');
  const [clearToken, setClearToken] = React.useState(false);
  const [reloadTick, setReloadTick] = React.useState(0);

  React.useEffect(() => {
    let cancelled = false;
    async function fetchConfig() {
      try {
        const res = await fetch(
          `/api/organizations/${encodeURIComponent(organizationId)}/projects/${encodeURIComponent(projectId)}/repository`,
          { cache: 'no-store' }
        );
        if (!res.ok || cancelled) return;
        const data = (await res.json()) as RepoConfigDto;
        if (cancelled) return;
        setConfig(data);
        setProvider(
          (data.provider as 'github' | 'gitlab' | 'bitbucket' | 'custom') || 'github'
        );
        setRepoOwner(data.repo_owner ?? '');
        setRepoName(data.repo_name ?? '');
        setLocalRepoPath(data.local_repo_path ?? '');
        setBranch(data.default_branch || defaultBranch || 'main');
        setAuthMode((data.auth_mode as 'mock' | 'pat' | 'github_app') || 'mock');
      } catch {
        if (!cancelled) setError('Unable to load repository adapter configuration.');
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void fetchConfig();
    return () => {
      cancelled = true;
    };
  }, [organizationId, projectId, defaultBranch, reloadTick]);

  const handleSave = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setVerifyNote(null);
    setSaving(true);
    try {
      const res = await fetch(
        `/api/organizations/${encodeURIComponent(organizationId)}/projects/${encodeURIComponent(projectId)}/repository`,
        {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            provider,
            repo_owner: repoOwner.trim() || null,
            repo_name: repoName.trim() || null,
            local_repo_path: localRepoPath.trim() || null,
            default_branch: branch.trim() || 'main',
            auth_mode: authMode,
            access_token: accessToken.trim() || null,
            clear_token: clearToken,
          }),
        }
      );
      const body = (await res.json().catch(() => null)) as
        | RepoConfigDto
        | { detail?: string }
        | null;
      if (!res.ok) {
        setError(
          (body && 'detail' in body ? body.detail : null) ??
            'Failed to save repository connection.'
        );
        return;
      }
      setConfig(body as RepoConfigDto);
      setAccessToken('');
      setClearToken(false);
      setVerifyNote('Repository adapter configuration saved.');
    } catch {
      setError('Unable to save repository configuration.');
    } finally {
      setSaving(false);
    }
  };

  const handleVerify = async () => {
    setError(null);
    setVerifyNote(null);
    setVerifying(true);
    try {
      const res = await fetch(
        `/api/organizations/${encodeURIComponent(organizationId)}/projects/${encodeURIComponent(projectId)}/repository/verify`,
        { method: 'POST' }
      );
      const body = (await res.json().catch(() => null)) as
        | {
            status?: string;
            is_mock?: boolean;
            full_name?: string;
            local_repo_path?: string;
            detail?: string;
          }
        | null;
      if (!res.ok) {
        setError(body?.detail ?? 'Repository verification failed.');
        return;
      }
      setVerifyNote(
        body?.is_mock
          ? `Mock adapter verified (${body.full_name ?? 'simulated'}) — configure a token or local git directory for real operations.`
          : `Verified (${body?.status ?? 'ok'}): ${body?.full_name ?? body?.local_repo_path ?? 'ready'}`
      );
      setReloadTick((n) => n + 1);
    } catch {
      setError('Unable to reach repository verification endpoint.');
    } finally {
      setVerifying(false);
    }
  };

  const statusBadgeVariant = (status?: string) => {
    if (status === 'verified' || status === 'local_verified') return 'success';
    if (status === 'mock_verified') return 'warning';
    if (status === 'unreachable') return 'danger';
    return 'neutral';
  };

  return (
    <Card>
      <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <CardTitle className="flex items-center gap-2">
            <FolderGit2 className="h-4 w-4 text-[#9670E8]" />
            <span>GitHub &amp; Sandboxed Workspace Connection</span>
          </CardTitle>
          <CardDescription>
            Connect a GitHub repository (with encrypted PAT) or an isolated local Git path for autonomous agent branches and PRs.
          </CardDescription>
        </div>
        {config && (
          <div className="flex items-center gap-2">
            <Badge variant={statusBadgeVariant(config.last_status)}>
              {config.last_status}
            </Badge>
            <Button
              variant="outline"
              size="sm"
              loading={verifying}
              onClick={() => void handleVerify()}
              leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
            >
              Verify Connection
            </Button>
          </div>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        {error && (
          <div
            role="alert"
            className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs font-medium text-[#B91C1C]"
          >
            {error}
          </div>
        )}
        {verifyNote && (
          <div className="flex items-start gap-2 rounded-xl border border-[#C7AEFF] bg-[#FAF9FF] px-4 py-3 text-xs text-[#17152C]">
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#9670E8]" />
            <span>{verifyNote}</span>
          </div>
        )}

        {loading ? (
          <p className="text-xs text-[#787392]">Loading repository configuration...</p>
        ) : canEdit ? (
          <form onSubmit={handleSave} className="space-y-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
              <div className="space-y-1.5">
                <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                  Provider
                </label>
                <select
                  value={provider}
                  onChange={(e) =>
                    setProvider(e.target.value as 'github' | 'gitlab' | 'bitbucket' | 'custom')
                  }
                  className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
                >
                  <option value="github">GitHub</option>
                  <option value="gitlab">GitLab</option>
                  <option value="bitbucket">Bitbucket</option>
                  <option value="custom">Custom HTTPS</option>
                </select>
              </div>
              <div className="space-y-1.5">
                <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                  Adapter Auth Mode
                </label>
                <select
                  value={authMode}
                  onChange={(e) =>
                    setAuthMode(e.target.value as 'mock' | 'pat' | 'github_app')
                  }
                  className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
                >
                  <option value="mock">Mock Adapter (Local Development)</option>
                  <option value="pat">GitHub PAT (Encrypted Vault)</option>
                  <option value="github_app">GitHub Installation Token (Bearer)</option>
                </select>
              </div>
              <Input
                label="GitHub Owner / Org"
                value={repoOwner}
                onChange={(e) => setRepoOwner(e.target.value)}
                placeholder="zyvera-digital"
              />
              <Input
                label="Repository Name"
                value={repoName}
                onChange={(e) => setRepoName(e.target.value)}
                placeholder="client-app"
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="sm:col-span-2">
                <Input
                  label="Controlled Local Git Repo Path (Optional)"
                  value={localRepoPath}
                  onChange={(e) => setLocalRepoPath(e.target.value)}
                  placeholder="C:\Users\...\isolated-client-repo"
                />
              </div>
              <Input
                label="Base Branch"
                value={branch}
                onChange={(e) => setBranch(e.target.value)}
                placeholder="main"
              />
            </div>

            {authMode !== 'mock' && (
              <div className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-3.5 space-y-2.5">
                <div className="flex items-center justify-between text-xs text-[#4C4866]">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-[#17152C]">
                    <ShieldCheck className="h-3.5 w-3.5 text-[#9670E8]" />
                    Credential Vault
                  </span>
                  <span>
                    {config?.has_token
                      ? `Stored token (${config.token_hint ?? '••••'})`
                      : 'No token stored'}
                  </span>
                </div>
                <Input
                  label="Update Access Token (Stored Encrypted, Never Returned)"
                  type="password"
                  value={accessToken}
                  onChange={(e) => setAccessToken(e.target.value)}
                  placeholder="ghp_... (leave blank to keep existing)"
                />
                {config?.has_token && (
                  <label className="flex items-center gap-2 text-xs text-[#4C4866]">
                    <input
                      type="checkbox"
                      checked={clearToken}
                      onChange={(e) => setClearToken(e.target.checked)}
                    />
                    Clear stored repository token on save
                  </label>
                )}
              </div>
            )}

            <div className="flex justify-end">
              <Button type="submit" variant="primary" size="sm" loading={saving}>
                Save Repository Adapter
              </Button>
            </div>
          </form>
        ) : (
          <div className="grid grid-cols-1 gap-3 text-xs text-[#4C4866] sm:grid-cols-3">
            <div>
              <p className="text-[#787392]">Auth Mode</p>
              <p className="font-semibold text-[#17152C]">{config?.auth_mode ?? 'mock'}</p>
            </div>
            <div>
              <p className="text-[#787392]">Target Repository</p>
              <p className="font-semibold text-[#17152C]">
                {config?.repo_owner && config?.repo_name
                  ? `${config.repo_owner}/${config.repo_name}`
                  : 'Not configured'}
              </p>
            </div>
            <div>
              <p className="text-[#787392]">Last Verified</p>
              <p className="font-semibold text-[#17152C]">
                {config?.last_verified_at
                  ? new Date(config.last_verified_at).toLocaleString()
                  : 'Never'}
              </p>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
