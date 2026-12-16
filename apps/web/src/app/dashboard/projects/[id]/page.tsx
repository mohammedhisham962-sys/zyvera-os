'use client';

import * as React from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import {
  Archive,
  ArrowLeft,
  Building2,
  ExternalLink,
  FolderKanban,
  GitBranch,
  Layers,
  Pencil,
  RotateCcw,
  Trash2,
  UserCheck,
  UserPlus,
  Users,
} from 'lucide-react';
import { useAuth } from '@/components/auth/AuthContext';
import { ProjectRepositoryPanel } from '@/components/projects/ProjectRepositoryPanel';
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
  ProjectDetailDto,
  ProjectMemberRole,
  RepositoryProvider,
} from '@/lib/api';

const ALL_PROJECT_ROLES: ProjectMemberRole[] = [
  'project_manager',
  'developer',
  'qa_engineer',
  'security_engineer',
  'client_stakeholder',
  'contributor',
];

const CLIENT_ASSIGNABLE_PROJECT_ROLES: ProjectMemberRole[] = [
  'client_stakeholder',
  'contributor',
];

export default function ProjectDetailPage() {
  const params = useParams<{ id: string }>();
  const projectId = params.id;
  const { user, memberships, hasAnyRole } = useAuth();

  const [project, setProject] = React.useState<ProjectDetailDto | null>(null);
  const [orgMembers, setOrgMembers] = React.useState<MembershipDetailDto[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [actionError, setActionError] = React.useState<string | null>(null);
  const [reloadTick, setReloadTick] = React.useState(0);

  // Edit Project Modal
  const [editOpen, setEditOpen] = React.useState(false);
  const [editName, setEditName] = React.useState('');
  const [editKey, setEditKey] = React.useState('');
  const [editDesc, setEditDesc] = React.useState('');
  const [editProvider, setEditProvider] = React.useState<RepositoryProvider>('github');
  const [editRepoUrl, setEditRepoUrl] = React.useState('');
  const [editBranch, setEditBranch] = React.useState('main');
  const [editStack, setEditStack] = React.useState('');
  const [editManagerId, setEditManagerId] = React.useState('');
  const [saving, setSaving] = React.useState(false);
  const [editError, setEditError] = React.useState<string | null>(null);

  // Assign Member Modal
  const [assignOpen, setAssignOpen] = React.useState(false);
  const [assignUserId, setAssignUserId] = React.useState('');
  const [assignRole, setAssignRole] = React.useState<ProjectMemberRole>('contributor');
  const [assigning, setAssigning] = React.useState(false);
  const [assignError, setAssignError] = React.useState<string | null>(null);

  React.useEffect(() => {
    let cancelled = false;

    async function fetchDetail() {
      try {
        const res = await fetch(`/api/projects/${projectId}`, { cache: 'no-store' });
        const body = (await res.json().catch(() => null)) as
          | ProjectDetailDto
          | { detail?: string }
          | null;

        if (cancelled) return;
        if (!res.ok) {
          setError(
            (body && 'detail' in body ? body.detail : null) ??
              'Project not found or access denied.'
          );
          return;
        }

        const data = body as ProjectDetailDto;
        setError(null);
        setProject(data);
        setEditName(data.name);
        setEditKey(data.project_key);
        setEditDesc(data.description ?? '');
        setEditProvider((data.repository_provider as RepositoryProvider) ?? 'github');
        setEditRepoUrl(data.repository_url ?? '');
        setEditBranch(data.default_branch);
        setEditStack(data.technology_stack.join(', '));
        setEditManagerId(data.project_manager_id ?? '');

        const memRes = await fetch(
          `/api/organizations/${data.organization_id}/memberships`,
          { cache: 'no-store' }
        );
        if (!cancelled && memRes.ok) {
          setOrgMembers((await memRes.json()) as MembershipDetailDto[]);
        }
      } catch {
        if (!cancelled) setError('Unable to load project details.');
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void fetchDetail();
    return () => {
      cancelled = true;
    };
  }, [projectId, reloadTick]);

  const reload = () => setReloadTick((n) => n + 1);

  if (loading) {
    return <LoadingState label="Loading project workspace..." />;
  }

  if (error || !project) {
    return (
      <div className="space-y-6">
        <Link
          href="/dashboard/projects"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#9670E8] hover:text-[#8158DC]"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Projects
        </Link>
        <EmptyState
          icon={<FolderKanban className="h-5 w-5" />}
          title="Project unavailable"
          description={error ?? 'You do not have permission to view this project.'}
        />
      </div>
    );
  }

  const isAgencyAdmin = hasAnyRole(['SUPER_ADMIN', 'ADMIN']);
  const directOrgRole =
    user.platform_role ??
    memberships.find((m) => m.organization_id === project.organization_id)
      ?.role;
  const canEditProject =
    isAgencyAdmin ||
    directOrgRole === 'PROJECT_MANAGER' ||
    directOrgRole === 'CLIENT_ADMIN';
  const assignableProjectRoles =
    isAgencyAdmin || directOrgRole === 'PROJECT_MANAGER'
      ? ALL_PROJECT_ROLES
      : CLIENT_ASSIGNABLE_PROJECT_ROLES;

  const handleSaveProject = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setEditError(null);
    setSaving(true);
    try {
      const res = await fetch(
        `/api/organizations/${project.organization_id}/projects/${project.id}`,
        {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: editName.trim(),
            project_key: editKey.trim().toUpperCase(),
            description: editDesc.trim() || null,
            repository_provider: editProvider,
            repository_url: editRepoUrl.trim() || null,
            default_branch: editBranch.trim() || 'main',
            technology_stack: editStack
              .split(',')
              .map((s) => s.trim())
              .filter(Boolean),
            project_manager_id: editManagerId || null,
          }),
        }
      );
      const body = (await res.json().catch(() => null)) as { detail?: string } | null;
      if (!res.ok) {
        setEditError(body?.detail ?? 'Failed to update project.');
        return;
      }
      setEditOpen(false);
      reload();
    } finally {
      setSaving(false);
    }
  };

  const handleArchiveToggle = async () => {
    setActionError(null);
    const action = project.status === 'archived' ? 'reactivate' : 'archive';
    const res = await fetch(
      `/api/organizations/${project.organization_id}/projects/${project.id}/${action}`,
      { method: 'POST' }
    );
    if (!res.ok) {
      const body = (await res.json().catch(() => null)) as { detail?: string } | null;
      setActionError(body?.detail ?? `Failed to ${action} project.`);
      return;
    }
    reload();
  };

  const handleAssignMember = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setAssignError(null);
    if (!assignUserId) {
      setAssignError('Select an organization member to assign.');
      return;
    }
    setAssigning(true);
    try {
      const res = await fetch(
        `/api/organizations/${project.organization_id}/projects/${project.id}/members`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            user_id: assignUserId,
            project_role: assignRole,
          }),
        }
      );
      const body = (await res.json().catch(() => null)) as { detail?: string } | null;
      if (!res.ok) {
        setAssignError(body?.detail ?? 'Failed to assign project member.');
        return;
      }
      setAssignOpen(false);
      setAssignUserId('');
      reload();
    } finally {
      setAssigning(false);
    }
  };

  const handleRemoveMember = async (memberId: string) => {
    setActionError(null);
    const res = await fetch(
      `/api/organizations/${project.organization_id}/projects/${project.id}/members/${memberId}`,
      { method: 'DELETE' }
    );
    if (!res.ok) {
      const body = (await res.json().catch(() => null)) as { detail?: string } | null;
      setActionError(body?.detail ?? 'Failed to remove project member.');
      return;
    }
    reload();
  };

  const safeRepoHref =
    project.repository_url && project.repository_url.startsWith('https://')
      ? project.repository_url
      : null;

  return (
    <div className="space-y-8">
      <div className="space-y-4">
        <Link
          href="/dashboard/projects"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#9670E8] hover:text-[#8158DC]"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Projects
        </Link>

        <PageHeader
          eyebrow={`Project / ${project.project_key}`}
          title={project.name}
          description={project.description ?? 'No project description provided yet.'}
          actions={
            <div className="flex flex-wrap items-center gap-2.5">
              <Badge variant={project.status === 'active' ? 'success' : 'neutral'} dot>
                {project.status}
              </Badge>
              {project.status === 'active' && (
                <Link href={`/dashboard/tickets?project_id=${project.id}&create=1`}>
                  <Button variant="primary" size="sm">
                    Create Ticket
                  </Button>
                </Link>
              )}
              <Link href={`/dashboard/tickets?project_id=${project.id}`}>
                <Button variant="outline" size="sm">
                  View Tickets
                </Button>
              </Link>
              {canEditProject && (
                <>
                  <Button
                    variant="outline"
                    size="sm"
                    leftIcon={<Pencil className="h-3.5 w-3.5" />}
                    onClick={() => {
                      setEditError(null);
                      setEditOpen(true);
                    }}
                  >
                    Edit Project
                  </Button>
                  <Button
                    variant={project.status === 'archived' ? 'secondary' : 'danger'}
                    size="sm"
                    leftIcon={
                      project.status === 'archived' ? (
                        <RotateCcw className="h-3.5 w-3.5" />
                      ) : (
                        <Archive className="h-3.5 w-3.5" />
                      )
                    }
                    onClick={handleArchiveToggle}
                  >
                    {project.status === 'archived' ? 'Reactivate' : 'Archive'}
                  </Button>
                </>
              )}
            </div>
          }
        />
      </div>

      {actionError && (
        <div
          role="alert"
          className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-sm font-medium text-[#B91C1C]"
        >
          {actionError}
        </div>
      )}

      {/* Overview Cards */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Building2 className="h-4 w-4 text-[#9670E8]" />
              <span>Project Information</span>
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-xs text-[#4C4866]">
            <div className="flex items-center justify-between">
              <span>Organization</span>
              <Link
                href={`/dashboard/clients/${project.organization_id}`}
                className="font-semibold text-[#9670E8] hover:text-[#8158DC]"
              >
                {project.organization_name ?? project.organization_id}
              </Link>
            </div>
            <div className="flex items-center justify-between">
              <span>Project Key</span>
              <Badge variant="lavender">{project.project_key}</Badge>
            </div>
            <div className="flex items-center justify-between">
              <span>Created</span>
              <span>{new Date(project.created_at).toLocaleDateString()}</span>
            </div>
            <div className="flex items-center justify-between">
              <span>Updated</span>
              <span>{new Date(project.updated_at).toLocaleDateString()}</span>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <GitBranch className="h-4 w-4 text-[#9670E8]" />
              <span>Repository Metadata</span>
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-xs text-[#4C4866]">
            <div className="flex items-center justify-between">
              <span>Provider</span>
              <Badge variant="neutral">
                {project.repository_provider ?? 'github'}
              </Badge>
            </div>
            <div className="flex items-center justify-between">
              <span>Default Branch</span>
              <span className="font-mono font-semibold text-[#17152C]">
                {project.default_branch}
              </span>
            </div>
            <div>
              <p className="mb-1 text-[#787392]">Repository URL</p>
              {safeRepoHref ? (
                <a
                  href={safeRepoHref}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 font-medium text-[#9670E8] hover:text-[#8158DC] break-all"
                >
                  <span>{safeRepoHref}</span>
                  <ExternalLink className="h-3.5 w-3.5 shrink-0" />
                </a>
              ) : (
                <span className="text-[#787392]">Not linked</span>
              )}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Layers className="h-4 w-4 text-[#9670E8]" />
              <span>Technology Stack</span>
            </CardTitle>
          </CardHeader>
          <CardContent>
            {project.technology_stack.length === 0 ? (
              <p className="text-xs text-[#787392]">No technologies listed yet.</p>
            ) : (
              <div className="flex flex-wrap gap-2">
                {project.technology_stack.map((tech) => (
                  <Badge key={tech} variant="lavender">
                    {tech}
                  </Badge>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      <ProjectRepositoryPanel
        organizationId={project.organization_id}
        projectId={project.id}
        canEdit={canEditProject}
        defaultBranch={project.default_branch}
      />

      {/* Project Manager & Team Members */}
      <Card>
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Users className="h-4 w-4 text-[#9670E8]" />
              <span>Project Manager &amp; Team Members</span>
            </CardTitle>
            <CardDescription className="flex items-center gap-2 pt-1">
              <UserCheck className="h-3.5 w-3.5 text-[#9670E8]" />
              <span>
                Project Manager:{' '}
                <strong className="text-[#17152C]">
                  {project.project_manager_name ?? 'Unassigned'}
                </strong>
                {project.project_manager_email
                  ? ` (${project.project_manager_email})`
                  : ''}
              </span>
            </CardDescription>
          </div>

          {canEditProject && (
            <Button
              variant="primary"
              size="sm"
              leftIcon={<UserPlus className="h-3.5 w-3.5" />}
              onClick={() => {
                setAssignError(null);
                setAssignOpen(true);
              }}
            >
              Assign Member
            </Button>
          )}
        </CardHeader>

        <CardContent>
          {project.members.length === 0 ? (
            <EmptyState
              icon={<Users className="h-5 w-5" />}
              title="No team members assigned"
              description="Assign organization members to define project responsibilities."
            />
          ) : (
            <div className="divide-y divide-[#E6DFFF] rounded-xl border border-[#E6DFFF]">
              {project.members.map((member) => (
                <div
                  key={member.id}
                  className="flex items-center justify-between gap-3 p-4"
                >
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-[#17152C] truncate">
                      {member.user_full_name}
                    </p>
                    <p className="text-xs text-[#787392] truncate">
                      {member.user_email}
                    </p>
                  </div>
                  <div className="flex items-center gap-2.5">
                    <Badge variant="default">{member.project_role}</Badge>
                    {canEditProject && (
                      <Button
                        variant="ghost"
                        size="sm"
                        aria-label={`Remove ${member.user_email} from project`}
                        onClick={() => void handleRemoveMember(member.id)}
                      >
                        <Trash2 className="h-4 w-4 text-[#B91C1C]" />
                      </Button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Edit Project Modal */}
      <Modal
        open={editOpen}
        onClose={() => setEditOpen(false)}
        title="Edit Project"
        className="max-w-xl"
        footer={
          <>
            <Button variant="ghost" onClick={() => setEditOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              form="edit-project-form"
              variant="primary"
              loading={saving}
            >
              Save Changes
            </Button>
          </>
        }
      >
        <form id="edit-project-form" onSubmit={handleSaveProject} className="space-y-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="sm:col-span-2">
              <Input
                label="Project Name"
                value={editName}
                onChange={(e) => setEditName(e.target.value)}
                required
              />
            </div>
            <Input
              label="Project Key"
              value={editKey}
              onChange={(e) => setEditKey(e.target.value.toUpperCase())}
              required
            />
          </div>
          <Input
            label="Description"
            value={editDesc}
            onChange={(e) => setEditDesc(e.target.value)}
          />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                Repository Provider
              </label>
              <select
                value={editProvider}
                onChange={(e) => setEditProvider(e.target.value as RepositoryProvider)}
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
              value={editBranch}
              onChange={(e) => setEditBranch(e.target.value)}
              required
            />
          </div>
          <Input
            label="Repository URL (HTTPS)"
            value={editRepoUrl}
            onChange={(e) => setEditRepoUrl(e.target.value)}
          />
          <Input
            label="Technology Stack (Comma-Separated)"
            value={editStack}
            onChange={(e) => setEditStack(e.target.value)}
          />
          {orgMembers.length > 0 && (
            <div className="space-y-1.5">
              <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                Project Manager
              </label>
              <select
                value={editManagerId}
                onChange={(e) => setEditManagerId(e.target.value)}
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
          {editError && (
            <p className="text-xs font-medium text-[#B91C1C]" role="alert">
              {editError}
            </p>
          )}
        </form>
      </Modal>

      {/* Assign Member Modal */}
      <Modal
        open={assignOpen}
        onClose={() => setAssignOpen(false)}
        title="Assign Team Member"
        description="Only active members of this organization can be assigned to the project."
        footer={
          <>
            <Button variant="ghost" onClick={() => setAssignOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              form="assign-member-form"
              variant="primary"
              loading={assigning}
            >
              Assign Member
            </Button>
          </>
        }
      >
        <form id="assign-member-form" onSubmit={handleAssignMember} className="space-y-4">
          <div className="space-y-1.5">
            <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
              Organization Member
            </label>
            <select
              value={assignUserId}
              onChange={(e) => setAssignUserId(e.target.value)}
              className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3.5 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
              required
            >
              <option value="">Select member...</option>
              {orgMembers.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.user_full_name} ({m.user_email})
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1.5">
            <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
              Project Role
            </label>
            <select
              value={assignRole}
              onChange={(e) => setAssignRole(e.target.value as ProjectMemberRole)}
              className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3.5 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
            >
              {assignableProjectRoles.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </div>
          {assignError && (
            <p className="text-xs font-medium text-[#B91C1C]" role="alert">
              {assignError}
            </p>
          )}
        </form>
      </Modal>
    </div>
  );
}
