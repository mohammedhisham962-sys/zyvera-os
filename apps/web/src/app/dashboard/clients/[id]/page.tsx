'use client';

import * as React from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import {
  ArrowLeft,
  Building2,
  CheckCircle2,
  Copy,
  FolderKanban,
  MailPlus,
  Pencil,
  Power,
  Trash2,
  UserPlus,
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
  InvitationCreatedDto,
  InvitationDto,
  MembershipDetailDto,
  OrganizationSummaryDto,
  ProjectDto,
  Role,
} from '@/lib/api';

const ALL_ROLES: Role[] = [
  'SUPER_ADMIN',
  'ADMIN',
  'PROJECT_MANAGER',
  'DEVELOPER',
  'QA_ENGINEER',
  'SECURITY_ENGINEER',
  'CLIENT_ADMIN',
  'CLIENT_MEMBER',
];

const CLIENT_ROLES: Role[] = ['CLIENT_ADMIN', 'CLIENT_MEMBER'];

function statusBadgeVariant(status: string) {
  if (status === 'active' || status === 'accepted') return 'success';
  if (status === 'suspended' || status === 'pending') return 'warning';
  return 'neutral';
}

export default function ClientOrganizationDetailPage() {
  const params = useParams<{ id: string }>();
  const orgId = params.id;
  const { user, memberships, hasAnyRole } = useAuth();

  const isSuperAdmin = hasAnyRole(['SUPER_ADMIN']);
  const isAdmin = hasAnyRole(['ADMIN']);
  const isAgencyAdmin = isSuperAdmin || isAdmin;
  const directMembership = memberships.find((m) => m.organization_id === orgId);
  const canManageMembers =
    isAgencyAdmin || directMembership?.role === 'CLIENT_ADMIN';

  const assignableRoles: Role[] = isSuperAdmin
    ? ALL_ROLES
    : isAdmin
      ? ALL_ROLES.filter((r) => r !== 'SUPER_ADMIN')
      : CLIENT_ROLES;

  const [org, setOrg] = React.useState<OrganizationSummaryDto | null>(null);
  const [members, setMembers] = React.useState<MembershipDetailDto[]>([]);
  const [invitations, setInvitations] = React.useState<InvitationDto[]>([]);
  const [projects, setProjects] = React.useState<ProjectDto[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [actionError, setActionError] = React.useState<string | null>(null);
  const [reloadTick, setReloadTick] = React.useState(0);

  // Edit Organization modal
  const [editOpen, setEditOpen] = React.useState(false);
  const [editName, setEditName] = React.useState('');
  const [editSlug, setEditSlug] = React.useState('');
  const [savingOrg, setSavingOrg] = React.useState(false);

  // Add/Invite Member modal
  const [memberModalOpen, setMemberModalOpen] = React.useState(false);
  const [memberMode, setMemberMode] = React.useState<'invite' | 'existing'>('invite');
  const [targetEmail, setTargetEmail] = React.useState('');
  const [targetFullName, setTargetFullName] = React.useState('');
  const [targetRole, setTargetRole] = React.useState<Role>('CLIENT_ADMIN');
  const [submittingMember, setSubmittingMember] = React.useState(false);
  const [memberModalError, setMemberModalError] = React.useState<string | null>(null);
  const [devSetupPath, setDevSetupPath] = React.useState<string | null>(null);
  const [copiedPath, setCopiedPath] = React.useState(false);

  React.useEffect(() => {
    let cancelled = false;

    async function fetchDetail() {
      try {
        const [orgRes, projRes] = await Promise.all([
          fetch(`/api/organizations/${orgId}`, { cache: 'no-store' }),
          fetch(`/api/organizations/${orgId}/projects`, { cache: 'no-store' }),
        ]);

        if (cancelled) return;
        if (!orgRes.ok) {
          const errBody = (await orgRes.json().catch(() => null)) as { detail?: string } | null;
          setError(errBody?.detail ?? 'Access denied or organization not found.');
          return;
        }

        const orgData = (await orgRes.json()) as OrganizationSummaryDto;
        if (cancelled) return;
        setError(null);
        setOrg(orgData);
        setEditName(orgData.name);
        setEditSlug(orgData.slug);

        if (projRes.ok) {
          const projData = (await projRes.json()) as ProjectDto[];
          if (!cancelled) setProjects(projData);
        }

        const [memRes, invRes] = await Promise.all([
          fetch(`/api/organizations/${orgId}/memberships`, { cache: 'no-store' }),
          fetch(`/api/organizations/${orgId}/invitations`, { cache: 'no-store' }),
        ]);
        if (cancelled) return;
        if (memRes.ok) {
          setMembers((await memRes.json()) as MembershipDetailDto[]);
        }
        if (invRes.ok) {
          setInvitations((await invRes.json()) as InvitationDto[]);
        }
      } catch {
        if (!cancelled) {
          setError('Unable to load organization details.');
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    void fetchDetail();
    return () => {
      cancelled = true;
    };
  }, [orgId, reloadTick]);

  const reloadDetail = () => setReloadTick((n) => n + 1);

  const handleSaveOrg = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setActionError(null);
    setSavingOrg(true);
    try {
      const res = await fetch(`/api/organizations/${orgId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: editName.trim(),
          slug: editSlug.trim().toLowerCase(),
        }),
      });
      const body = (await res.json().catch(() => null)) as
        | OrganizationSummaryDto
        | { detail?: string }
        | null;
      if (!res.ok) {
        setActionError(
          (body && 'detail' in body ? body.detail : null) ?? 'Failed to update organization.'
        );
        return;
      }
      setEditOpen(false);
      reloadDetail();
    } finally {
      setSavingOrg(false);
    }
  };

  const handleToggleStatus = async () => {
    if (!org) return;
    setActionError(null);
    const endpoint = org.status === 'suspended' ? 'activate' : 'suspend';
    const res = await fetch(`/api/organizations/${orgId}/${endpoint}`, {
      method: 'POST',
    });
    if (!res.ok) {
      const body = (await res.json().catch(() => null)) as { detail?: string } | null;
      setActionError(body?.detail ?? 'Unable to update organization status.');
      return;
    }
    reloadDetail();
  };

  const handleMemberSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setMemberModalError(null);
    setDevSetupPath(null);
    setSubmittingMember(true);

    try {
      if (memberMode === 'invite') {
        const res = await fetch(`/api/organizations/${orgId}/invitations`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            email: targetEmail.trim().toLowerCase(),
            full_name: targetFullName.trim() || undefined,
            role: targetRole,
          }),
        });
        const body = (await res.json().catch(() => null)) as
          | InvitationCreatedDto
          | { detail?: string }
          | null;
        if (!res.ok) {
          setMemberModalError(
            (body && 'detail' in body ? body.detail : null) ?? 'Failed to create invitation.'
          );
          return;
        }
        if (body && 'dev_setup_path' in body && body.dev_setup_path) {
          setDevSetupPath(body.dev_setup_path);
        } else {
          setMemberModalOpen(false);
        }
        setTargetEmail('');
        setTargetFullName('');
        reloadDetail();
      } else {
        const res = await fetch(`/api/organizations/${orgId}/memberships`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            email: targetEmail.trim().toLowerCase(),
            role: targetRole,
          }),
        });
        const body = (await res.json().catch(() => null)) as { detail?: string } | null;
        if (!res.ok) {
          setMemberModalError(body?.detail ?? 'Failed to add member.');
          return;
        }
        setMemberModalOpen(false);
        setTargetEmail('');
        reloadDetail();
      }
    } finally {
      setSubmittingMember(false);
    }
  };

  const handleRoleChange = async (membershipId: string, newRole: string) => {
    setActionError(null);
    const res = await fetch(
      `/api/organizations/${orgId}/memberships/${membershipId}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ role: newRole }),
      }
    );
    if (!res.ok) {
      const body = (await res.json().catch(() => null)) as { detail?: string } | null;
      setActionError(body?.detail ?? 'Failed to update member role.');
      return;
    }
    reloadDetail();
  };

  const handleRemoveMember = async (membershipId: string) => {
    setActionError(null);
    const res = await fetch(
      `/api/organizations/${orgId}/memberships/${membershipId}`,
      { method: 'DELETE' }
    );
    if (!res.ok) {
      const body = (await res.json().catch(() => null)) as { detail?: string } | null;
      setActionError(body?.detail ?? 'Failed to remove member.');
      return;
    }
    reloadDetail();
  };

  const handleRevokeInvite = async (invitationId: string) => {
    setActionError(null);
    const res = await fetch(
      `/api/organizations/${orgId}/invitations/${invitationId}`,
      { method: 'DELETE' }
    );
    if (!res.ok) {
      const body = (await res.json().catch(() => null)) as { detail?: string } | null;
      setActionError(body?.detail ?? 'Failed to revoke invitation.');
      return;
    }
    reloadDetail();
  };

  if (loading) {
    return <LoadingState label="Loading organization workspace..." />;
  }

  if (error || !org) {
    return (
      <div className="space-y-6">
        <Link
          href="/dashboard/clients"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#9670E8] hover:text-[#8158DC]"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Organizations
        </Link>
        <EmptyState
          icon={<Building2 className="h-5 w-5" />}
          title="Organization unavailable"
          description={error ?? 'You do not have permission to view this organization.'}
        />
      </div>
    );
  }

  return (
    <div className="space-y-8">
      <div className="space-y-4">
        <Link
          href="/dashboard/clients"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#9670E8] hover:text-[#8158DC]"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Clients
        </Link>

        <PageHeader
          eyebrow={`Organization / ${org.slug}`}
          title={org.name}
          description="Organization details, member access control, onboarding invitations, and scoped projects."
          actions={
            <div className="flex flex-wrap items-center gap-2.5">
              <Badge variant={statusBadgeVariant(org.status)} dot>
                {org.status}
              </Badge>
              {isAgencyAdmin && (
                <>
                  <Button
                    variant="outline"
                    size="sm"
                    leftIcon={<Pencil className="h-3.5 w-3.5" />}
                    onClick={() => setEditOpen(true)}
                  >
                    Edit
                  </Button>
                  <Button
                    variant={org.status === 'suspended' ? 'secondary' : 'danger'}
                    size="sm"
                    leftIcon={<Power className="h-3.5 w-3.5" />}
                    onClick={handleToggleStatus}
                  >
                    {org.status === 'suspended' ? 'Activate' : 'Suspend'}
                  </Button>
                </>
              )}
              {canManageMembers && (
                <Button
                  variant="primary"
                  size="sm"
                  leftIcon={<UserPlus className="h-3.5 w-3.5" />}
                  onClick={() => {
                    setDevSetupPath(null);
                    setMemberModalError(null);
                    setMemberModalOpen(true);
                  }}
                >
                  Add / Invite Member
                </Button>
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
      <div className="grid grid-cols-1 gap-5 sm:grid-cols-3">
        <Card tone="subtle">
          <CardHeader>
            <CardDescription>Slug Identifier</CardDescription>
            <CardTitle className="text-lg">/{org.slug}</CardTitle>
          </CardHeader>
        </Card>
        <Card tone="subtle">
          <CardHeader>
            <CardDescription>Members</CardDescription>
            <CardTitle className="text-lg">{org.member_count}</CardTitle>
          </CardHeader>
        </Card>
        <Card tone="subtle">
          <CardHeader>
            <CardDescription>Projects</CardDescription>
            <CardTitle className="text-lg">{org.project_count}</CardTitle>
          </CardHeader>
        </Card>
      </div>

      {/* Members Table */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Users className="h-4 w-4 text-[#9670E8]" />
              <span>Members</span>
            </CardTitle>
            <CardDescription>
              Role-based access assignments scoped strictly to this organization.
            </CardDescription>
          </div>
        </CardHeader>
        <CardContent>
          {members.length === 0 ? (
            <EmptyState
              icon={<Users className="h-5 w-5" />}
              title="No members yet"
              description="Invite a Client Admin or add an existing user to grant workspace access."
            />
          ) : (
            <div className="divide-y divide-[#E6DFFF] rounded-xl border border-[#E6DFFF] bg-white">
              {members.map((member) => {
                const isSelf = member.user_id === user.id;
                const roleValue = member.role as Role;
                const canModifyRow =
                  canManageMembers &&
                  !isSelf &&
                  (isSuperAdmin ||
                    (isAdmin && roleValue !== 'SUPER_ADMIN') ||
                    (directMembership?.role === 'CLIENT_ADMIN' &&
                      CLIENT_ROLES.includes(roleValue)));

                return (
                  <div
                    key={member.id}
                    className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <p className="text-sm font-semibold text-[#17152C] truncate">
                          {member.user_full_name}
                        </p>
                        {isSelf && <Badge variant="lavender">You</Badge>}
                      </div>
                      <p className="text-xs text-[#787392] truncate">
                        {member.user_email}
                      </p>
                    </div>

                    <div className="flex items-center gap-2.5">
                      {canModifyRow ? (
                        <select
                          aria-label={`Role for ${member.user_email}`}
                          value={member.role}
                          onChange={(e) =>
                            void handleRoleChange(member.id, e.target.value)
                          }
                          className="h-9 rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] px-3 text-xs font-semibold text-[#17152C] focus:border-[#9670E8] focus:outline-none"
                        >
                          {assignableRoles.map((r) => (
                            <option key={r} value={r}>
                              {r}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <Badge variant="default">{member.role}</Badge>
                      )}

                      {canModifyRow && (
                        <Button
                          variant="ghost"
                          size="sm"
                          aria-label={`Remove ${member.user_email}`}
                          onClick={() => void handleRemoveMember(member.id)}
                        >
                          <Trash2 className="h-4 w-4 text-[#B91C1C]" />
                        </Button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Invitations */}
      {canManageMembers && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <MailPlus className="h-4 w-4 text-[#9670E8]" />
              <span>Onboarding Invitations</span>
            </CardTitle>
            <CardDescription>
              Single-use hashed invitations (tokens are never displayed again after creation).
            </CardDescription>
          </CardHeader>
          <CardContent>
            {invitations.length === 0 ? (
              <p className="text-sm text-[#787392]">
                No invitations have been created for this organization yet.
              </p>
            ) : (
              <div className="divide-y divide-[#E6DFFF] rounded-xl border border-[#E6DFFF]">
                {invitations.map((inv) => (
                  <div
                    key={inv.id}
                    className="flex flex-col gap-2 p-4 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div>
                      <p className="text-sm font-semibold text-[#17152C]">
                        {inv.email}
                      </p>
                      <p className="text-xs text-[#787392]">
                        Role: {inv.role} • Expires{' '}
                        {new Date(inv.expires_at).toLocaleDateString()}
                      </p>
                    </div>
                    <div className="flex items-center gap-2.5">
                      <Badge variant={statusBadgeVariant(inv.status)} dot>
                        {inv.status}
                      </Badge>
                      {inv.status === 'pending' && (
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => void handleRevokeInvite(inv.id)}
                        >
                          Revoke
                        </Button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* Projects */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <FolderKanban className="h-4 w-4 text-[#9670E8]" />
            <span>Organization Projects</span>
          </CardTitle>
        </CardHeader>
        <CardContent>
          {projects.length === 0 ? (
            <EmptyState
              icon={<FolderKanban className="h-5 w-5" />}
              title="No projects in this organization"
              description="Projects created within this organization will appear here."
            />
          ) : (
            <div className="divide-y divide-[#E6DFFF] rounded-xl border border-[#E6DFFF]">
              {projects.map((project) => (
                <div
                  key={project.id}
                  className="flex items-center justify-between p-4"
                >
                  <div>
                    <p className="text-sm font-semibold text-[#17152C]">
                      {project.name}
                    </p>
                    {project.repository_url && (
                      <p className="text-xs text-[#787392]">
                        {project.repository_url}
                      </p>
                    )}
                  </div>
                  <Badge variant="lavender">{project.status}</Badge>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Edit Organization Modal */}
      <Modal
        open={editOpen}
        onClose={() => setEditOpen(false)}
        title="Update Organization"
        footer={
          <>
            <Button variant="ghost" onClick={() => setEditOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              form="edit-org-form"
              variant="primary"
              loading={savingOrg}
            >
              Save Changes
            </Button>
          </>
        }
      >
        <form id="edit-org-form" onSubmit={handleSaveOrg} className="space-y-4">
          <Input
            label="Organization Name"
            value={editName}
            onChange={(e) => setEditName(e.target.value)}
            required
          />
          <Input
            label="Slug"
            value={editSlug}
            onChange={(e) => setEditSlug(e.target.value)}
            required
          />
        </form>
      </Modal>

      {/* Add / Invite Member Modal */}
      <Modal
        open={memberModalOpen}
        onClose={() => setMemberModalOpen(false)}
        title="Add or Invite Organization Member"
        description="Invite a new user via secure single-use setup link, or attach an existing account."
        footer={
          <>
            <Button variant="ghost" onClick={() => setMemberModalOpen(false)}>
              Close
            </Button>
            <Button
              type="submit"
              form="member-modal-form"
              variant="primary"
              loading={submittingMember}
            >
              {memberMode === 'invite' ? 'Generate Invite' : 'Add Member'}
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <div className="flex gap-2 rounded-xl bg-[#FAF9FF] p-1 border border-[#E6DFFF]">
            <Button
              size="sm"
              variant={memberMode === 'invite' ? 'secondary' : 'ghost'}
              className="flex-1"
              onClick={() => setMemberMode('invite')}
            >
              Invite New User
            </Button>
            <Button
              size="sm"
              variant={memberMode === 'existing' ? 'secondary' : 'ghost'}
              className="flex-1"
              onClick={() => setMemberMode('existing')}
            >
              Add Existing User
            </Button>
          </div>

          <form id="member-modal-form" onSubmit={handleMemberSubmit} className="space-y-4">
            <Input
              label="Email Address"
              type="email"
              placeholder="admin@clientcompany.com"
              value={targetEmail}
              onChange={(e) => setTargetEmail(e.target.value)}
              required
            />

            {memberMode === 'invite' && (
              <Input
                label="Full Name (Optional)"
                placeholder="Jordan Patel"
                value={targetFullName}
                onChange={(e) => setTargetFullName(e.target.value)}
              />
            )}

            <div className="space-y-1.5">
              <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                Role
              </label>
              <select
                value={targetRole}
                onChange={(e) => setTargetRole(e.target.value as Role)}
                className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3.5 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
              >
                {assignableRoles.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
            </div>

            {memberModalError && (
              <p className="text-xs font-medium text-[#B91C1C]" role="alert">
                {memberModalError}
              </p>
            )}
          </form>

          {devSetupPath && (
            <div className="rounded-xl border border-[#C7AEFF] bg-[#EDE6FF]/60 p-3.5 space-y-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-[#17152C]">
                <CheckCircle2 className="h-4 w-4 text-[#047857]" />
                <span>Development Onboarding Link (Single-Use)</span>
              </div>
              <p className="text-[11px] text-[#4C4866] break-all font-mono">
                {devSetupPath}
              </p>
              <Button
                size="sm"
                variant="outline"
                leftIcon={<Copy className="h-3.5 w-3.5" />}
                onClick={() => {
                  const full = `${window.location.origin}${devSetupPath}`;
                  void navigator.clipboard.writeText(full);
                  setCopiedPath(true);
                }}
              >
                {copiedPath ? 'Copied URL' : 'Copy Setup URL'}
              </Button>
            </div>
          )}
        </div>
      </Modal>
    </div>
  );
}
