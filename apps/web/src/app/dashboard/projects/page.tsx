'use client';

import * as React from 'react';
import Link from 'next/link';
import {
  ArrowRight,
  Building2,
  FolderKanban,
  GitBranch,
  Layers,
  Plus,
  Search,
  UserCheck,
  Users,
} from 'lucide-react';
import { useAuth } from '@/components/auth/AuthContext';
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
  PageHeader,
} from '@/components/ui';
import type {
  MembershipDetailDto,
  OrganizationSummaryDto,
  ProjectDto,
  RepositoryProvider,
} from '@/lib/api';

type ProjectStatusFilter = 'all' | 'active' | 'archived';

function projectStatusVariant(status: string) {
  return status === 'active' ? 'success' : 'neutral';
}

export default function ProjectsPage() {
  const { memberships, hasAnyRole } = useAuth();
  const isAgencyAdmin = hasAnyRole(['SUPER_ADMIN', 'ADMIN']);
  const canCreateProject = hasAnyRole([
    'SUPER_ADMIN',
    'ADMIN',
    'PROJECT_MANAGER',
    'CLIENT_ADMIN',
  ]);

  const [projects, setProjects] = React.useState<ProjectDto[]>([]);
  const [organizations, setOrganizations] = React.useState<OrganizationSummaryDto[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const [search, setSearch] = React.useState('');
  const [statusFilter, setStatusFilter] = React.useState<ProjectStatusFilter>('all');
  const [orgFilter, setOrgFilter] = React.useState<string>('');
  const [techFilter, setTechFilter] = React.useState<string>('');
  const [reloadTick, setReloadTick] = React.useState(0);

  // Create Project Modal state
  const [createOpen, setCreateOpen] = React.useState(false);
  const [selectedOrgId, setSelectedOrgId] = React.useState<string>(
    memberships[0]?.organization_id ?? ''
  );
  const [orgMembers, setOrgMembers] = React.useState<MembershipDetailDto[]>([]);
  const [name, setName] = React.useState('');
  const [projectKey, setProjectKey] = React.useState('');
  const [description, setDescription] = React.useState('');
  const [repoProvider, setRepoProvider] = React.useState<RepositoryProvider>('github');
  const [repoUrl, setRepoUrl] = React.useState('');
  const [defaultBranch, setDefaultBranch] = React.useState('main');
  const [techStackInput, setTechStackInput] = React.useState('');
  const [managerId, setManagerId] = React.useState('');
  const [creating, setCreating] = React.useState(false);
  const [createError, setCreateError] = React.useState<string | null>(null);

  // Fetch organizations list for agency admins (filter + create selector)
  React.useEffect(() => {
    if (!isAgencyAdmin) return;
    let cancelled = false;
    async function loadOrgs() {
      try {
        const res = await fetch('/api/organizations', { cache: 'no-store' });
        if (!res.ok || cancelled) return;
        const data = (await res.json()) as OrganizationSummaryDto[];
        if (!cancelled && Array.isArray(data)) {
          setOrganizations(data);
        }
      } catch {
        // Non-blocking for project listing
      }
    }
    void loadOrgs();
    return () => {
      cancelled = true;
    };
  }, [isAgencyAdmin]);

  // Fetch projects list
  React.useEffect(() => {
    let cancelled = false;

    async function fetchProjects() {
      try {
        const params = new URLSearchParams();
        if (search.trim()) params.set('search', search.trim());
        if (statusFilter !== 'all') params.set('status', statusFilter);
        if (orgFilter) params.set('organization_id', orgFilter);
        if (techFilter.trim()) params.set('technology', techFilter.trim());
        const qs = params.toString();

        const res = await fetch(qs ? `/api/projects?${qs}` : '/api/projects', {
          cache: 'no-store',
        });
        const body = (await res.json().catch(() => null)) as
          | ProjectDto[]
          | { detail?: string }
          | null;

        if (cancelled) return;
        if (!res.ok) {
          const detail =
            body && !Array.isArray(body) ? body.detail : 'Unable to load projects.';
          setError(detail ?? 'Unable to load projects.');
          return;
        }

        setError(null);
        setProjects(Array.isArray(body) ? body : []);
      } catch {
        if (!cancelled) {
          setError('Unable to reach the project service.');
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    void fetchProjects();
    return () => {
      cancelled = true;
    };
  }, [search, statusFilter, orgFilter, techFilter, reloadTick]);

  // Fetch org members when Create modal organization changes
  React.useEffect(() => {
    if (!createOpen || !selectedOrgId) return;
    let cancelled = false;

    async function loadMembers() {
      try {
        const res = await fetch(
          `/api/organizations/${selectedOrgId}/memberships`,
          { cache: 'no-store' }
        );
        if (!res.ok || cancelled) return;
        const data = (await res.json()) as MembershipDetailDto[];
        if (!cancelled && Array.isArray(data)) {
          setOrgMembers(data);
        }
      } catch {
        if (!cancelled) setOrgMembers([]);
      }
    }

    void loadMembers();
    return () => {
      cancelled = true;
    };
  }, [createOpen, selectedOrgId]);

  const openCreateModal = () => {
    setCreateError(null);
    if (!selectedOrgId) {
      const firstOrg = organizations[0]?.id ?? memberships[0]?.organization_id ?? '';
      setSelectedOrgId(firstOrg);
    }
    setCreateOpen(true);
  };

  const handleCreateProject = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setCreateError(null);

    if (!selectedOrgId) {
      setCreateError('Please select a target organization.');
      return;
    }
    if (name.trim().length < 2) {
      setCreateError('Project name must be at least 2 characters.');
      return;
    }

    const techStack = techStackInput
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);

    setCreating(true);
    try {
      const payload: Record<string, unknown> = {
        name: name.trim(),
        repository_provider: repoProvider,
        default_branch: defaultBranch.trim() || 'main',
        technology_stack: techStack,
      };
      if (projectKey.trim()) payload.project_key = projectKey.trim().toUpperCase();
      if (description.trim()) payload.description = description.trim();
      if (repoUrl.trim()) payload.repository_url = repoUrl.trim();
      if (managerId) payload.project_manager_id = managerId;

      const res = await fetch(`/api/organizations/${selectedOrgId}/projects`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const body = (await res.json().catch(() => null)) as
        | ProjectDto
        | { detail?: string }
        | null;

      if (!res.ok) {
        setCreateError(
          (body && 'detail' in body ? body.detail : null) ?? 'Failed to create project.'
        );
        return;
      }

      setCreateOpen(false);
      setName('');
      setProjectKey('');
      setDescription('');
      setRepoUrl('');
      setDefaultBranch('main');
      setTechStackInput('');
      setManagerId('');
      setReloadTick((n) => n + 1);
    } catch {
      setCreateError('Unable to reach the project service.');
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Engineering Portfolio"
        title="Projects"
        description="Organization-scoped software initiatives, repository metadata, technology stacks, and delivery teams."
        actions={
          canCreateProject ? (
            <Button
              variant="primary"
              leftIcon={<Plus className="h-4 w-4" />}
              onClick={openCreateModal}
            >
              Create Project
            </Button>
          ) : undefined
        }
      />

      {/* Search & Filters */}
      <Card className="p-4">
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-12 lg:items-center">
          <div className="lg:col-span-4">
            <Input
              placeholder="Search by name, key, or description..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              leftIcon={<Search className="h-4 w-4" />}
              aria-label="Search projects"
            />
          </div>

          <div className="lg:col-span-3">
            <Input
              placeholder="Filter by technology (e.g. FastAPI)"
              value={techFilter}
              onChange={(e) => setTechFilter(e.target.value)}
              leftIcon={<Layers className="h-4 w-4" />}
              aria-label="Filter by technology"
            />
          </div>

          {isAgencyAdmin && (
            <div className="lg:col-span-3">
              <select
                aria-label="Filter by organization"
                value={orgFilter}
                onChange={(e) => setOrgFilter(e.target.value)}
                className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
              >
                <option value="">All Organizations</option>
                {organizations.map((org) => (
                  <option key={org.id} value={org.id}>
                    {org.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className="lg:col-span-2 flex items-center justify-end gap-1.5">
            {(['all', 'active', 'archived'] as const).map((statusKey) => (
              <Button
                key={statusKey}
                size="sm"
                variant={statusFilter === statusKey ? 'secondary' : 'ghost'}
                onClick={() => setStatusFilter(statusKey)}
              >
                {statusKey.charAt(0).toUpperCase() + statusKey.slice(1)}
              </Button>
            ))}
          </div>
        </div>
      </Card>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-sm font-medium text-[#B91C1C]"
        >
          {error}
        </div>
      )}

      {loading ? (
        <LoadingState label="Loading projects..." />
      ) : projects.length === 0 ? (
        <EmptyState
          icon={<FolderKanban className="h-5 w-5" />}
          title="No projects found"
          description="Create a project inside an active organization or adjust your search and filter criteria."
          action={
            canCreateProject ? (
              <Button
                variant="primary"
                leftIcon={<Plus className="h-4 w-4" />}
                onClick={openCreateModal}
              >
                Create Project
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-3">
          {projects.map((project) => (
            <Card key={project.id} className="flex flex-col justify-between">
              <CardHeader>
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-2">
                      <Badge variant="lavender">{project.project_key}</Badge>
                      <Badge variant={projectStatusVariant(project.status)} dot>
                        {project.status}
                      </Badge>
                    </div>
                    <CardTitle className="pt-1 truncate">{project.name}</CardTitle>
                    {project.organization_name && (
                      <p className="inline-flex items-center gap-1.5 text-xs text-[#787392]">
                        <Building2 className="h-3.5 w-3.5 text-[#9670E8]" />
                        <span>{project.organization_name}</span>
                      </p>
                    )}
                  </div>
                </div>
                {project.description && (
                  <CardDescription className="line-clamp-2 pt-1">
                    {project.description}
                  </CardDescription>
                )}
              </CardHeader>

              <CardContent className="space-y-4">
                {project.technology_stack.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {project.technology_stack.slice(0, 4).map((tech) => (
                      <Badge key={tech} variant="neutral">
                        {tech}
                      </Badge>
                    ))}
                  </div>
                )}

                <div className="space-y-1.5 rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-3 text-xs text-[#4C4866]">
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-1.5">
                      <GitBranch className="h-3.5 w-3.5 text-[#9670E8]" />
                      {project.repository_provider ?? 'github'} / {project.default_branch}
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Users className="h-3.5 w-3.5 text-[#9670E8]" />
                      {project.member_count}
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 truncate">
                    <UserCheck className="h-3.5 w-3.5 shrink-0 text-[#9670E8]" />
                    <span className="truncate">
                      PM: {project.project_manager_name ?? 'Unassigned'}
                    </span>
                  </div>
                </div>

                <Link href={`/dashboard/projects/${project.id}`} className="block">
                  <Button
                    variant="outline"
                    className="w-full"
                    rightIcon={<ArrowRight className="h-4 w-4" />}
                  >
                    Open Project
                  </Button>
                </Link>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {/* Create Project Modal */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Create Project"
        description="Register a project and validated repository metadata within an organization."
        className="max-w-xl"
        footer={
          <>
            <Button variant="ghost" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              form="create-project-form"
              variant="primary"
              loading={creating}
            >
              Create Project
            </Button>
          </>
        }
      >
        <form id="create-project-form" onSubmit={handleCreateProject} className="space-y-4">
          {isAgencyAdmin && (
            <div className="space-y-1.5">
              <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                Client Organization
              </label>
              <select
                value={selectedOrgId}
                onChange={(e) => {
                  setSelectedOrgId(e.target.value);
                  setManagerId('');
                }}
                className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3.5 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
                required
              >
                <option value="">Select organization...</option>
                {organizations
                  .filter((o) => o.status === 'active')
                  .map((org) => (
                    <option key={org.id} value={org.id}>
                      {org.name}
                    </option>
                  ))}
              </select>
            </div>
          )}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="sm:col-span-2">
              <Input
                label="Project Name"
                placeholder="Customer Portal Web"
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
              />
            </div>
            <Input
              label="Project Key"
              placeholder="PORTAL"
              value={projectKey}
              onChange={(e) => setProjectKey(e.target.value.toUpperCase())}
            />
          </div>

          <Input
            label="Description"
            placeholder="Brief engineering scope and deliverables..."
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                Repository Provider
              </label>
              <select
                value={repoProvider}
                onChange={(e) => setRepoProvider(e.target.value as RepositoryProvider)}
                className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3.5 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
              >
                <option value="github">GitHub</option>
                <option value="gitlab">GitLab</option>
                <option value="bitbucket">Bitbucket</option>
                <option value="custom">Custom HTTPS</option>
              </select>
            </div>
            <Input
              label="Default Branch"
              placeholder="main"
              value={defaultBranch}
              onChange={(e) => setDefaultBranch(e.target.value)}
            />
          </div>

          <Input
            label="Repository URL (HTTPS Only)"
            placeholder="https://github.com/org/repo"
            helperText="Validated metadata only — never embed credentials or private host URLs."
            value={repoUrl}
            onChange={(e) => setRepoUrl(e.target.value)}
          />

          <Input
            label="Technology Stack (Comma-Separated)"
            placeholder="Next.js, TypeScript, FastAPI, PostgreSQL"
            value={techStackInput}
            onChange={(e) => setTechStackInput(e.target.value)}
          />

          {orgMembers.length > 0 && (
            <div className="space-y-1.5">
              <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                Project Manager (Optional)
              </label>
              <select
                value={managerId}
                onChange={(e) => setManagerId(e.target.value)}
                className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3.5 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
              >
                <option value="">Unassigned</option>
                {orgMembers.map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.user_full_name} ({m.role})
                  </option>
                ))}
              </select>
            </div>
          )}

          {createError && (
            <p className="text-xs font-medium text-[#B91C1C]" role="alert">
              {createError}
            </p>
          )}
        </form>
      </Modal>
    </div>
  );
}
